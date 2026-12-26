'''Complete safe pieces of a model-selected calculation using only its source text.'''
from __future__ import annotations

import re
from decimal import Decimal

from agent.consultation.amounts import DURATION, MONEY, parse_money

from .core import Blocked
from agent.consultation.recovery import MATURITY_TOOLS

_INTEREST_WORDS = {'simple': r'단리', 'compound': r'복리'}
_UNKNOWN_INTEREST = re.compile(r'(?:단리|복리)\s*(?:인지|여부|는지는)[^.!?\n]{0,22}(?:모르|몰라|모름|미확인|불명|미정)')
_RATE_UNKNOWN = re.compile(r'(?:중도\s*)?해지\s*(?:이율|금리)(?:은|는|이|가)?\s*(?:아직\s*)?(?:모르|모릅|몰라|모름|미확인|불명)')
_REFUND_REQUEST = re.compile(r'환급(?:금|액)|(?:해지|해약)\s*(?:해서|하면|할\s*때|시)\s*(?:돌려\s*)?받')
_FULL_REDEPOSIT = re.compile(r'환급(?:금|액)(?:은|는|을|를)?\s*(?:전부|전액|모두)(?:를|는|은)?')
_SENTENCE_END = re.compile(r'(?<!\d)\.|\.(?!\d)|[!?;\n]')
_CLAUSE_END = re.compile(r'(?<!\d)\.|\.(?!\d)|[!?;\n]|,(?!\d)')
_RATE = re.compile(r'(?<![\d.])(\d+(?:\.\d+)?\s*%)')
_NEW_SAVINGS = re.compile(r'(?:신규|새로운|새|다른|갈아탈)\s*[^.!?,;\n]{0,40}?적금')
_NEW_PAYMENT = re.compile(
    rf'(?:매달|매월|월|한\s*달에)\s*(?:초|말일|말|첫날|마지막\s*날)?\s*(?P<amount>{MONEY})'
    r'(?!\s*(?:이상|이하|부터|까지|~|또는|혹은))'
)
_SAME_PAYMENT = re.compile(
    r'(?:월\s*납입액|납입금액|납입액|매달\s*내는\s*금액)(?:은|는|을|를|도)?'
    r'\s*(?:그대로|동일하게|같게|같은\s*금액)'
)
_ORIGINAL_TERM = re.compile(rf'({DURATION})\s*(?=중|짜리|약정|계약)')
_REFUND_TOOLS = {'estimate_savings_termination', 'calculate_early_termination'}

# Paying the first instalment on the day the account opens means every instalment
# is deposited at the start of its month (the first one earns the full term).
_OPENING_DAY = r'(?:가입|계약|개설|개시)\s*(?:일|당일|날|(?:하는|한)\s*(?:날|당일))'
# 첫 [회차] [납입금] [50만 원][을] 넣/납입… — only an amount may sit between "첫" and the verb,
# and a negated verb (넣지 않고, 납입하지 말고) is not a payment.
_FIRST_PAYMENT = (
    r'(?:첫|처음|최초)\s*(?:회차?|번째)?\s*(?:납입금|납입액|입금액)?\s*'
    rf'(?:(?:{MONEY})\s*(?:을|를|은|는|씩)?\s*)?'
    r'(?:납입|입금|불입|적립|넣|붓|부어)'
    r'(?!\s*(?:하)?지\s*(?:않|말|못|마))'
)
_PAYMENT_TIMING = re.compile(
    r'(?<![\w])(?:'
    r'(?:매\s*월|매\s*달|월)\s*(?:의\s*)?(?P<when>초|1\s*일|첫\s*날|말일|말|마지막\s*날)'
    r'(?!\s*(?:은|는|이|가)?\s*(?:아니|제외|말고)|고)'
    rf'|(?P<opening>{_FIRST_PAYMENT}\s*(?:은|는|을|도)?\s*(?:(?:적금|통장|상품|계좌)\s*)?{_OPENING_DAY}'
    rf'|(?:(?:적금|통장|상품|계좌)\s*)?{_OPENING_DAY}\s*(?:에|에는|부터)?\s*(?:바로\s*)?{_FIRST_PAYMENT})'
    r'(?!\s*(?:은|는|이|가)?\s*(?:아니|제외|말고|다음|이후|익월|뒤|후))'
    r')'
)
_EXPLICIT_TAX = re.compile(
    r'(?:이자\s*소득세|이자\s*세금|세율|세금)(?:은|는|을|를|:)?\s*(?P<rate>\d+(?:\.\d+)?\s*%)'
    r'(?!\s*(?:또는|혹은|부터|~|∼))'
)
_TAX_FREE_ASSUMPTION = re.compile(r'비과세(?:로|라고)\s*(?:가정|계산)')
_NET_REQUEST = re.compile(r'세후|실수령|세금\s*(?:빼고|뗀|떼고)')
_NO_NET_REQUEST = re.compile(
    r'세전\s*(?:기준으로\s*)?만|'
    r'세후\s*(?:금액|이자|만기액)?\s*(?:은|는|을|를)?\s*'
    r'(?:빼고|제외|필요\s*없|말고|말\s*안|궁금하지\s*않|계산하지\s*(?:말|않)|상관\s*없)'
)


def payment_timing(phrase):
    phrase = phrase.strip()
    match = _PAYMENT_TIMING.fullmatch(phrase)
    if not match:
        # A quoted opening-day clause may keep its verb ending (넣고, 납입할게요).
        match = _PAYMENT_TIMING.match(phrase)
        if not (match and match['opening'] and re.fullmatch(r'[가-힣]{0,6}', phrase[match.end():])):
            return None
    if match['opening']:
        return 'beginning'
    moment = re.sub(r'\s+', '', match['when'])
    return 'beginning' if moment in ('초', '1일', '첫날') else 'end'



def payment_timing_quotes(text):
    return {payment_timing(match.group()): match.group()
            for match in _PAYMENT_TIMING.finditer(text)}


def tax_quotes(texts):
    rates = {}
    for text in texts:
        for match in _EXPLICIT_TAX.finditer(text):
            rate = Decimal(match['rate'].replace('%', '').strip())
            rates.setdefault(rate, match.group())
        if assumption := _TAX_FREE_ASSUMPTION.search(text):
            rates.setdefault(Decimal(0), assumption.group())
    return rates


def ordinary_maturity_options(calls, manager):
    '''Bind timing and tax for a standalone maturity with one set of terms.'''
    tools = [call.get('tool_name') or call['name'] for call in calls]
    maturity = [(name, call) for name, call in zip(tools, calls) if name in MATURITY_TOOLS]
    if (len(maturity) != 1 or manager.candidates or manager.request.get('candidate_scope')
            or manager.request.get('scenario_id') is not None
            or any(name not in {*MATURITY_TOOLS, 'calculate_savings_principal'} for name in tools)):
        return None
    name, selected = maturity[0]
    args = selected.get('arguments')
    if not isinstance(args, dict):
        return None
    user_texts = manager.request.get('source_quotes', (manager.request.get('user_query', ''),))
    if any(re.search(r'비교|각각|갈아타|해지 후', text) for text in user_texts):
        return None

    options = dict(args)
    if name == 'calculate_savings_maturity':
        timings = {moment: quote for text in manager.texts for moment, quote in payment_timing_quotes(text).items()}
        if len(timings) == 1:
            options['contribution_timing'] = {'quote': next(iter(timings.values()))}
        elif len(timings) > 1 or options.get('contribution_timing') in ('beginning', 'end'):
            # Preserve an independently verified reference, but not a bare model assumption.
            options['contribution_timing'] = None

    rates = tax_quotes(manager.texts)
    if len(rates) == 1:
        options['tax_rate_pct'] = {'quote': next(iter(rates.values()))}
    elif len(rates) > 1 or (isinstance(options.get('tax_rate_pct'), dict)
                            and 'quote' in options['tax_rate_pct']):
        options['tax_rate_pct'] = None
    selected['arguments'] = options
    wants_net = any(_NET_REQUEST.search(text) and not _NO_NET_REQUEST.search(text) for text in user_texts)
    return name, wants_net



def stated_interest_methods(text):
    if _UNKNOWN_INTEREST.search(text):
        return set()
    return {mode for mode, word in _INTEREST_WORDS.items()
            if re.search(rf'{word}(?!\s*(?:가|이|는|은)?\s*(?:아니|아닌|아님|제외|적용하지))', text)}


def normalize_maturity_amount_basis(calls, texts):
    for call in calls:
        args = call.get('arguments')
        if (call.get('tool_name') or call['name']) not in MATURITY_TOOLS or not isinstance(args, dict):
            continue
        # Maturity returns gross amounts and adds net amounts when tax is supplied.
        discard = set()
        if args.get('amount_basis') == 'gross':
            discard.add('amount_basis')
        if args.get('tax_rate_pct') == {'quote': '세전'} and any('세전' in text for text in texts):
            discard.add('tax_rate_pct')
        if discard:
            call['arguments'] = {key: value for key, value in args.items() if key not in discard}


def require_stated_interest(calls, texts):
    '''An unreferenced model enum cannot supply the contract's missing interest method.'''
    for call in calls:
        args = call.get('arguments')
        tool = call.get('tool_name') if call['name'] == 'request_missing_inputs' else call['name']
        if tool not in MATURITY_TOOLS or not isinstance(args, dict):
            continue
        mode = args.get('interest_type')
        if not isinstance(mode, str) or mode not in _INTEREST_WORDS:
            continue
        if not any(mode in stated_interest_methods(text) for text in texts):
            call['arguments'] = {key: value for key, value in args.items() if key != 'interest_type'}


def stated_refund_redeposit(texts):
    '''Find unambiguous, explicitly simple terms tied to re-depositing the full refund.'''
    terms = set()
    for text in texts:
        for match in _FULL_REDEPOSIT.finditer(text):
            clause = _CLAUSE_END.split(text[match.end():], maxsplit=1)[0]
            if not re.search(r'예금|예치', clause):
                continue
            rates = _RATE.findall(clause)
            periods = re.findall(DURATION, clause)
            if (len(rates) != 1 or len(periods) != 1 or stated_interest_methods(clause) != {'simple'}
                    or re.search(r'또는|혹은|아니|말고|하지\s*않|넣지|모름|미정|미확인|세후', clause)):
                return None
            terms.add((rates[0], periods[0]))
    return next(iter(terms)) if len(terms) == 1 else None


def keep_unresolved_refund(calls, texts):
    '''Preserve the principal calculation and surface an explicitly unknown refund rate.'''
    if len(calls) >= 32 or any((call.get('tool_name') or call['name']) in _REFUND_TOOLS for call in calls):
        return
    principal = [call.get('arguments') for call in calls if call['name'] == 'calculate_savings_principal']
    if len(principal) != 1 or not isinstance(principal[0], dict):
        return
    matched = [text for text in texts if _RATE_UNKNOWN.search(text) and _REFUND_REQUEST.search(text)]
    if not matched or not {'monthly_contribution_krw', 'term_months'} <= principal[0].keys():
        return
    args = {'monthly_contribution_krw': principal[0]['monthly_contribution_krw'],
            'paid_months': principal[0]['term_months']}
    timings = {m.group() for text in matched for m in re.finditer(r'(?:매월\s*초|매월\s*말|월\s*초|월\s*말)', text)}
    if len(timings) == 1:
        args['contribution_timing'] = {'quote': next(iter(timings))}
    calls.append({'name': 'request_missing_inputs', 'tool_name': 'estimate_savings_termination', 'arguments': args})


def check_switch_contribution(calls, manager):
    """Require evidence for the new instalment and keep valid refund calculations."""
    refunds = [call['arguments'] for call in calls if call['name'] == 'estimate_savings_termination']
    if len(refunds) != 1 or not isinstance(refunds[0], dict):
        return ()
    texts = manager.request.get('source_quotes', (manager.request.get('user_query', ''),))
    switches = [(text, match) for text in texts if re.search(r'해지|해약|갈아타|전환', text)
                for match in _NEW_SAVINGS.finditer(text)]
    if not switches:
        return ()

    def resolve(argument, field):
        try:
            return manager.resolve(argument, field, [])
        except (Blocked, TypeError, ValueError, KeyError):
            return None

    old_amount = resolve(refunds[0].get('monthly_contribution_krw'), 'monthly_contribution_krw')
    original_terms = set()
    original_rates = set()
    new_amounts = set()
    complete_terms = set()
    for text, match in switches:
        before = text[:match.start()]
        for clause in _CLAUSE_END.split(before):
            found = _ORIGINAL_TERM.search(clause) if not re.search(r'환급|예금|재예치', clause) else None
            if found:
                original_terms.add(resolve({'quote': found[1]}, 'term_months'))
            if found or re.search(r'약정\s*(?:금리|이율)?(?:은|는|이|가|:)?\s*(?:연\s*)?[0-9]', clause):
                if len(rates := _RATE.findall(clause)) == 1:
                    original_rates.add(resolve({'quote': rates[0]}, 'annual_rate_pct'))
        after = _SENTENCE_END.split(text[match.end():], maxsplit=1)[0]
        payment_quotes = {value['amount'] for value in _NEW_PAYMENT.finditer(after)}
        new_amounts.update(parse_money(quote) for quote in payment_quotes)
        if _SAME_PAYMENT.search(after):
            new_amounts.add(old_amount)
        rates = _RATE.findall(after)
        periods = re.findall(DURATION, after)
        timing = set(re.findall(r'(?:매달|매월|월)\s*(초|말)', after))
        if (len(payment_quotes) == len(rates) == len(periods) == len(timing) == 1
                and stated_interest_methods(after) == {'simple'}
                and not re.search(r'또는|혹은|말고|하지\s*않|세후|세율|이자소득세', text)):
            complete_terms.add((next(iter(payment_quotes)), rates[0], periods[0], next(iter(timing))))
    new_amount = next(iter(new_amounts)) if len(new_amounts) == 1 else None
    missing_new_amount = new_amount is None
    found_new = False

    for call in calls:
        args = call.get('arguments')
        if call['name'] != 'calculate_savings_maturity' or not isinstance(args, dict):
            continue
        amount = resolve(args.get('monthly_contribution_krw'), 'monthly_contribution_krw')
        period = resolve(args.get('term_months'), 'term_months')
        rate = resolve(args.get('annual_rate_pct'), 'annual_rate_pct')
        if (amount is not None and amount == old_amount and period is not None and original_terms == {period}
                and rate is not None and original_rates == {rate}):
            continue
        if new_amount is not None and amount == new_amount:
            found_new = True
            continue
        # An explicit null prevents a profile amount from filling a different contract.
        call['arguments'] = {**args, 'monthly_contribution_krw': None}
        missing_new_amount = True
    if not missing_new_amount:
        if not found_new and len(complete_terms) == 1 and len(calls) < 32:
            payment, rate, period, timing = next(iter(complete_terms))
            calls.append({'name': 'calculate_savings_maturity', 'arguments': {
                'monthly_contribution_krw': {'quote': payment}, 'annual_rate_pct': {'quote': rate},
                'term_months': {'quote': period}, 'interest_type': 'simple',
                'contribution_timing': 'beginning' if timing == '초' else 'end',
            }})
        return ()
    return ({
        'field': 'monthly_contribution_krw',
        'tool': 'calculate_savings_maturity',
        'reason': '새 적금에 납입할 월 금액을 확인해 주세요.',
        'source': 'input',
    },)
