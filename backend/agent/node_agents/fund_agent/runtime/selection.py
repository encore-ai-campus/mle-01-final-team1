'''Complete safe pieces of a model-selected calculation using only its source text.'''
from __future__ import annotations

import re

from agent.consultation.amounts import DURATION
from agent.consultation.recovery import MATURITY_TOOLS

_INTEREST_WORDS = {'simple': r'단리', 'compound': r'복리'}
_UNKNOWN_INTEREST = re.compile(r'(?:단리|복리)\s*(?:인지|여부|는지는)[^.!?\n]{0,22}(?:모르|몰라|모름|미확인|불명|미정)')
_RATE_UNKNOWN = re.compile(r'(?:중도\s*)?해지\s*(?:이율|금리)(?:은|는|이|가)?\s*(?:아직\s*)?(?:모르|몰라|모름|미확인|불명)')
_REFUND_REQUEST = re.compile(r'환급(?:금|액)|해지\s*(?:해서|하면|시)\s*(?:돌려\s*)?받')
_FULL_REDEPOSIT = re.compile(
    r'환급(?:금|액)\s*(?:전부|전액|모두)(?:를|는|를\s*)?'
    r'\s*([^.!?;,\n]{0,70}?(?:예금|예치))'
)
_CLAUSE_END = re.compile(r'(?<!\d)\.|\.(?!\d)|[!?;,\n]')
_RATE = re.compile(r'(?<![\d.])(\d+(?:\.\d+)?\s*%)')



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
        if call['name'] not in MATURITY_TOOLS or not isinstance(args, dict):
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
            rates = _RATE.findall(clause)
            periods = re.findall(DURATION, clause)
            if (len(rates) != 1 or len(periods) != 1 or stated_interest_methods(clause) != {'simple'}
                    or re.search(r'또는|혹은|아니|모름|미정|미확인|세후', clause)):
                return None
            terms.add((rates[0], periods[0]))
    return next(iter(terms)) if len(terms) == 1 else None


def keep_unresolved_refund(calls, texts):
    '''Preserve the principal calculation and surface an explicitly unknown refund rate.'''
    termination = {'estimate_savings_termination', 'calculate_early_termination'}
    if len(calls) >= 32 or any((call.get('tool_name') or call['name']) in termination for call in calls):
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
