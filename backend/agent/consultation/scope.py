"""Request-local, typed consultation inputs and narrowly proven independent tasks.

No profile writes, no catalogue lookups, no fabricated personal holding IDs.
This deliberately supports explicit, unambiguous Korean amounts/periods only.
Ambiguous or corrected input falls back to the existing Supervisor path.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import re
from agent.consultation.amounts import MONTHLY, nonmonthly_amount, additional_savings, mask_kept_contract, personal_funding_text, EARLY_RATE_IN_SOURCE, DURATION, MONEY, MAX_MONTHS, MONEY_MAX, parse_money as _money, parse_months as _months
from agent.consultation.reported_contracts import has_existing_statement, existing_contract_text, new_savings_text

LABEL = r'(?:[가-힣]{0,4}(?:여행|독립|이사|결혼|주거|전세|비상금|학비|교육|자동차|차량|유학|은퇴)|[가-힣A-Za-z]{1,12}(?=\s*(?:자금|비용|목표)))'
SYNTHETIC = {'추가 질문에 대한 답변입니다.', '추가 질문에 답변했습니다.', '추가 답변'}
# A self-correction ("잘못 말했어요", "금액이 틀렸어요") revises a stated figure; it is never an unknown.
REVISION = r'아니라|아닌데|정정|수정|바꾸|취소|말고|만약|가정하면|가입한다면|가입할\s*예정|잘못\s*(?:말|적|썼|입력|알려|얘기)|틀렸'
NEGATION = r'하지\s*않|하지\s*못'
CORRECTION = REVISION + '|' + NEGATION
FIGURE = rf'{MONEY}|{DURATION}|\d+(?:\.\d+)?\s*%'
# Income directly labels the amount that follows; savings or assets never match.
INCOME_LABEL = r'(?:실수령(?:액)?|월급|급여|연봉|소득|수입|보수)\s*(?:은|는|이|가|:)?\s*(?:약|대략|평균)?\s*$'


def _ambiguous_statement(text):
    # A bare negation only revises a stated figure when its own sentence carries one.
    # "환급금은 아직 확인하지 못했어요" admits an unknown; it corrects nothing.
    if re.search(REVISION, text):
        return True
    return any(re.search(NEGATION, s) and re.search(FIGURE, s)
               for s in re.split(r'[.!?](?!\d)|\n', text))
ROADMAP_MARKER = '[principal_roadmap]'
KEEP_MARKER = '[reported_keep_projection]'
SWITCH_MARKER = '[reported_switch_projection]'
# A kept contract's principal: paid so far and at maturity, from the user's quotes.
EXISTING_MARKER = '[reported_existing_principal]'
CANDIDATE_MARKER = '[independent_candidate_maturity]'
# The savings recommendation's own principal step: the user's monthly amount x period.
SAVINGS_PRINCIPAL_OBJECTIVE = '사용자가 제시한 월 납입 예정액과 기간으로 총 납입 원금을 계산. '
# A deposit recommendation's principal step: the amount to deposit, with or
# without an emergency reserve the user asked to keep out of it.
DEPOSIT_PRINCIPAL_OBJECTIVE = '예치 원금 확인. 비상금 및 전체 보유자금은 미확인이면 추정하지 않음. '
DEPOSIT_RESERVE_PRINCIPAL_OBJECTIVE = '예치 원금 및 사용자가 지정한 비상금 분리액을 계산. '
PRINCIPAL_STEP_TOOLS = (
    (SAVINGS_PRINCIPAL_OBJECTIVE, 'calculate_savings_principal'),
    (DEPOSIT_PRINCIPAL_OBJECTIVE, 'calculate_deposit_allocation'),
    (DEPOSIT_RESERVE_PRINCIPAL_OBJECTIVE, 'calculate_deposit_allocation'),
)
TASK_PREFIX = 'intake__'


def _ref(*parts):
    return sha256(json.dumps(parts,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()[:24]


def _fact(value, quote, turn_id, entity, unit):
    return {'value':value,'quote':quote,'source':'user_reported','source_turn_id':turn_id,
            'entity_ref':entity,'unit':unit,'verification':'reported'}


def _one(text, pattern, parser):
    found=[]
    for m in re.finditer(pattern,text):
        val=parser(m['v'])
        if val is not None:found.append((val,m['v']))
    return found[0] if len({x[0] for x in found})==1 and found else None


def extract_registry(text, turn_id):
    """Extract only explicitly labelled facts. Never infer a date or an actual contract ID."""
    if not isinstance(text,str) or not text.strip() or len(text)>6000:return {}
    # Explicit keep constraints are not a correction to a stated contribution.
    # Mask only these phrases for the ambiguity guard; keep the original text for parsing.
    guard_text=re.sub(r'(?:해지|납입액\s*(?:을|를)?\s*변경|납입금액\s*(?:을|를)?\s*변경|납입액\s*(?:을|를)?\s*바꾸)(?:하지\s*않|하지\s*못|지\s*않|지\s*말|하지\s*말)[^,.!?\n]{0,30}(?=[,.!?\n]|$)', '', mask_kept_contract(text))
    if _ambiguous_statement(guard_text):return {}
    facts={};goals=[];holding=None
    # Separate a monthly budget, each goal's deadline, and each goal's amount.
    patterns=(
        rf'(?P<label>{LABEL})\s*(?:을|를|은|는|에|을\s*위해|를\s*위해)?\s*(?:자금|비용|목표(?:액|금액)?)?\s*(?:은|는|으로|을|를|이|가|:)?\s*(?P<term>{DURATION})\s*(?:뒤|후|이내|안에|까지)\s*(?:에\s*)?(?P<amount>{MONEY})',
        # "1년 뒤 해외여행을 위해 300만 원", "2년 뒤 독립자금도 2,000만 원"
        rf'(?P<term>{DURATION})\s*(?:뒤|후|이내|안에|까지)\s*(?:에\s*)?(?P<label>{LABEL})\s*(?:자금|비용|목표(?:액|금액)?)?\s*(?:(?:을|를)\s*위(?:해|한)|으로|은|는|을|를|이|가|도|:)?\s*(?:자금\s*(?:으로|은|는|도)?\s*)?(?P<amount>{MONEY})',
        rf'(?P<label>{LABEL})\s*(?:자금|비용|목표(?:액|금액)?)?\s*(?:은|는|으로|을|를|이|가|:)?\s*(?P<amount>{MONEY})\s*(?:을|를|은|는|이|가|도)?\s*(?P<term>{DURATION})\s*(?:뒤|후|이내|안에|까지)',
    )
    found={};conflict=False
    for pattern in patterns:
        for m in re.finditer(pattern,text):
            label=m['label'].strip(); amount=_money(m['amount']); term=_months(m['term'])
            if not amount or not term:continue
            # Do not merge equal numeric values of different named goals.
            key=_ref('goal',label)
            val=(amount,term)
            if key in found and found[key][0]!=val:conflict=True
            found[key]=(val,m)
    if 2<=len(found)<=6 and not conflict:
        for ref,(vals,m) in sorted(found.items(),key=lambda item:item[1][1].start()):
            entity='goal_'+ref
            amount_key=entity+':target_amount_krw'; term_key=entity+':term_months'
            facts[amount_key]=_fact(vals[0],m['amount'],turn_id,entity,'KRW')
            facts[term_key]=_fact(vals[1],m['term'],turn_id,entity,'month')
            goals.append({'goal_ref':entity,'label':m['label'].strip(),'amount_ref':amount_key,'term_ref':term_key})
    budget=_one(text,rf'(?:최대\s*)?(?:매달|매월|월)\s*(?:최대\s*)?(?P<v>{MONEY})\s*(?:까지|씩|정도|을|를)?\s*(?:저축|모으|적립|저금|가능)',_money)
    if goals and budget:
        facts['roadmap:monthly_budget_krw']=_fact(*budget,turn_id,'roadmap','KRW/month')
    zero=re.search(r'(?:현재|지금)?\s*(?:(?:모아둔|모은|저축한|초기)\s*(?:돈|자금|저축액|금액)?|(?:현재|지금)\s*(?:저축액|모은\s*돈|자산))\s*(?:은|는|이|가)?\s*(?:따로\s*)?(?:없어요|없습니다|없고|없어|없다|없이|0\s*원)',text)
    initial_matches = list(re.finditer(
        rf'(?:초기\s*(?:저축(?:액|금)?|자금|보유\s*자금|목돈)|(?:현재|지금)\s*(?:모아둔\s*(?:돈|자금)|저축액|저축금))\s*(?:은|는|이|가|:)?\s*(?P<v>{MONEY})(?![\d])', text))
    initial_values = {_money(m['v']) for m in initial_matches}
    # An ambiguous, ranged or conflicting initial pool is not zero.
    ambiguous_initial = any(re.match(r'\s*(?:~|∼|부터|이상|이하|미만|초과|정도|가량|내외|에서\s*|또는|혹은)', text[m.end():]) for m in initial_matches)
    if goals and not ambiguous_initial and len(initial_values) == 1 and None not in initial_values:
        value = next(iter(initial_values))
        if not zero or value == 0:
            facts['roadmap:initial_assets_krw'] = _fact(value, initial_matches[0]['v'], turn_id, 'roadmap', 'KRW')
    elif goals and zero and not initial_matches:
        facts['roadmap:initial_assets_krw'] = _fact(0, zero[0], turn_id, 'roadmap', 'KRW')
    # Explicit additional contribution is not the existing instalment.
    additional, additional_offsets = additional_savings(personal_funding_text(text))
    for key,(value,quote) in additional.items():
        field = NEW_FIELDS[key]
        facts['new_savings:'+field] = _fact(value,quote,turn_id,'new_savings',
                                            'month' if field=='term_months' else 'KRW/month')
    # "하나 더 들고 싶어": no 추가/신규 label beside the amount, but the position of
    # the sentence already separates the new saving from the kept contract.
    wished=new_savings_text(personal_funding_text(text)) if not re.search(r'갈아타|갈아탈|옮기|전환',text) else ''
    if wished:
        for field,pattern,parser,unit in (
                ('monthly_contribution_krw',rf'(?:{MONTHLY}\s*(?P<v>{MONEY})|(?P<w>{MONEY})\s*씩)',_money,'KRW/month'),
                ('term_months',rf'(?P<v>{DURATION})(?!\s*(?:뒤|후|전|째))',_months,'month')):
            if 'new_savings:'+field in facts:continue
            quotes={parser(q):q for m in re.finditer(pattern,wished) for q in (m['v'] or m.groupdict().get('w'),)}
            if field == 'monthly_contribution_krw' and any(nonmonthly_amount(wished, q) for q in quotes.values()):
                continue
            if len(quotes)==1 and None not in quotes:
                facts['new_savings:'+field]=_fact(*next(iter(quotes.items())),turn_id,'new_savings',unit)
    # Scope isolation also applies to incomplete existing contracts. Never use
    # historical/negative statements as active holdings.
    reported_savings_present=bool(re.search(r'적금',text) and has_existing_statement(text))
    if reported_savings_present:
        old_text=existing_contract_text(text)
        term=_one(old_text,rf'(?P<v>{DURATION})\s*(?:짜리|만기|계약|약정|상품)',_months)
        if not term:term=_one(old_text,rf'(?:계약\s*기간|가입\s*기간|약정\s*기간)\s*(?:은|는|이|가|:)??\s*(?P<v>{DURATION})',_months)
        # Elapsed instalments: "12개월째", "1년 동안(간) ... 넣어서", "넣은 지 1년", "12개월 납입".
        elapsed=_one(old_text,rf'(?P<v>{DURATION})\s*(?:째|경과|지났|(?:동안|간)(?=[^.,!?\n]{{0,24}}(?:납입|넣|부었|붓|부어|적립|모았|모였))|납입(?!\s*(?:할|하려|예정|가능|하면)))',_months)
        if not elapsed:elapsed=_one(old_text,rf'(?:가입한|납입한|넣은|부은)\s*지\s*(?P<v>{DURATION})',_months)
        monthly=[]
        for m in re.finditer(rf'(?:매달|매월|월)\s*(?P<v>{MONEY})',old_text):
            if m.start('v') in additional_offsets:continue
            # Income or total budget is not a contract contribution.
            tail=old_text[m.end():m.end()+24]
            if re.match(r'\s*(?:씩|을|를|정도)?\s*(?:실수령|월급|소득|수입|생활비|저축\s*가능)',tail):continue
            if re.search(r'납입|넣|적립|붓|적금|씩|계약|만기|약정',tail):
                value=_money(m['v'])
                if value is not None:monthly.append((value,m['v']))
        monthly=monthly[0] if monthly and len({v for v,_ in monthly})==1 else None
        # An early termination rate is a comparison assumption, never a contract term.
        early=list(EARLY_RATE_IN_SOURCE.finditer(text))
        if len(early)==1 and not re.match(r'\s*(?:또는|혹은|부터|~|∼|이상|이하|정도|내외)',text[early[0].end():]):
            quote=early[0]['rate']
            pct=float(quote.rstrip('%').strip())
            if 0<=pct<=100:
                facts['comparison:assumed_early_termination_rate_pct']=_fact(pct,quote,turn_id,'comparison','%/year')
        rate=_one(EARLY_RATE_IN_SOURCE.sub(' ',old_text),r'(?:연|(?:약정\s*)?(?:금리|이율))\s*(?:은|는|이|가|:)?\s*(?:연\s*)?(?P<v>\d{1,2}(?:\.\d+)?\s*%)',lambda s:float(s.rstrip('%').strip()))
        principal=_one(old_text,rf'(?:납입\s*원금|현재\s*원금|원금)\s*(?:은|는|이|가|:)??\s*(?P<v>{MONEY})',_money)
        if monthly and term and elapsed and 0<elapsed[0]<term[0] and (not principal or principal[0]==monthly[0]*elapsed[0]):
            entity='reported_'+_ref('savings',monthly,term,elapsed)
            holding={'reported_contract_ref':entity,'source':'user_reported','persist':False,'product_type':'savings','fields':{}}
            for key,pair,unit in [('monthly_contribution_krw',monthly,'KRW/month'),('contract_term_months',term,'month'),('elapsed_months',elapsed,'month'),('annual_rate_pct',rate,'%/year'),('principal_krw',principal,'KRW')]:
                if pair and (key!='annual_rate_pct' or 0<=pair[0]<=100):
                    ref=entity+':'+key;facts[ref]=_fact(*pair,turn_id,entity,unit);holding['fields'][key]=ref
            for key,value,inputs,unit in [('remaining_months',term[0]-elapsed[0],['contract_term_months','elapsed_months'],'month'),('paid_principal_estimate_krw',monthly[0]*elapsed[0],['monthly_contribution_krw','elapsed_months'],'KRW')]:
                ref=entity+':'+key;facts[ref]={'value':value,'source':'derived','source_turn_id':turn_id,'entity_ref':entity,'unit':unit,'derived_from':[holding['fields'][k] for k in inputs]};holding['fields'][key]=ref
    if holding and not facts.get('new_savings:monthly_contribution_krw') and re.search(r'갈아타|갈아탈|전환|새(?:로운)?\s*적금|신규\s*적금',text) and re.search(r'(?:월\s*납입액|납입금액|납입액|월\s*저축액|월\s*납입금|월\s*저축금|매달\s*내는\s*금액)(?:은|는|을|를|도)?\s*(?:그대로|동일하게|같게|같은\s*금액|유지)',text):
        original_fact=facts[holding['fields']['monthly_contribution_krw']]
        facts['switch_savings:monthly_contribution_krw']={**deepcopy(original_fact),'entity_ref':'switch_savings'}
    # Comparison point: "앞으로 1년 뒤" or a deadline explicitly named as the basis
    # ("1년 뒤 기준", "1년 후 시점"). A bare goal deadline is not a comparison horizon.
    horizon=_one(text,rf'(?:(?:앞으로|지금부터)\s*(?={DURATION}\s*(?:뒤|후|동안|간))|남은\s*(?={DURATION})|(?<![\d.,])(?={DURATION}\s*(?:뒤|후)\s*(?:에\s*)?(?:의\s*)?(?:기준|시점|총\s*자산|자산)))(?P<v>{DURATION})',_months)
    if horizon:facts['comparison:horizon_months']=_fact(*horizon,turn_id,'comparison','month')
    elif holding and re.search(r'해지|해약|갈아타|갈아탈|전환|옮기',mask_kept_contract(text)) and not re.search(rf'{DURATION}\s*(?:뒤|후)',text):
        # Keep-vs-switch with no stated basis (or "만기 시점", "남은 기간"): compare at
        # the original maturity. A derived slot: the server computes it from the
        # quoted term and elapsed period and states it as an assumption.
        fields=holding['fields'];remaining=facts[fields['remaining_months']]['value']
        facts['comparison:horizon_months']={'value':remaining,'quote':f'{remaining}개월','source':'derived','source_turn_id':turn_id,
                                            'entity_ref':'comparison','unit':'month','assumption':'contract_maturity',
                                            'derived_from':[fields['contract_term_months'],fields['elapsed_months']]}
    if not facts and not reported_savings_present:return {}
    return {'schema_version':1,'source_digest':_ref(text),'facts':facts,'goals':goals,'reported_holding':holding,'reported_savings_present':reported_savings_present}


CONTRACT_FIELDS = {
    'contract_monthly_krw':'monthly_contribution_krw', 'contract_term_months':'contract_term_months',
    'contract_elapsed_months':'elapsed_months', 'contract_rate_pct':'annual_rate_pct',
    'contract_principal_krw':'principal_krw',
}
NEW_FIELDS = {'additional_monthly_krw':'monthly_contribution_krw', 'new_term_months':'term_months'}


def contract_inputs(text, turn_id):
    """Expose the same ownership boundaries to Profile and the execution gate."""
    registry = extract_registry(text, turn_id)
    fields = (registry.get('reported_holding') or {}).get('fields', {})
    keys = {key: fields.get(field) for key, field in CONTRACT_FIELDS.items()}
    keys.update({key:'new_savings:'+field for key, field in NEW_FIELDS.items()})
    keys['horizon_months'] = 'comparison:horizon_months'
    result = {}
    for key, ref in keys.items():
        row = registry.get('facts', {}).get(ref, {})
        if row.get('source') != 'user_reported':
            continue
        quote = row['quote']
        if text.count(quote) > 1:
            # Include the grammatical role in the proof when two periods coincide.
            role = {'contract_elapsed_months': r'{}\s*(?:째|경과|지났|(?:동안|간)(?=[^.,!?\n]{{0,24}}(?:납입|넣|부었|붓|부어|적립|모았|모였)))',
                    'horizon_months': r'(?:앞으로|향후)\s*{}\s*(?:뒤|후|동안)',
                    'contract_term_months': r'{}\s*짜리'}.get(key)
            match = role and re.search(role.format(re.escape(quote)), text)
            if match:
                row = {**row, 'quote': match[0]}
        result[key] = row
    return result


def derived_comparison_inputs(state, question):
    """Paid principal and remaining term a keep-or-switch request leaves implicit.

    Both follow from quoted contract terms (monthly x elapsed, term - elapsed),
    so asking for them again adds nothing. Withheld when the message also carries
    an amount the registry could not place: it may be a different paid principal.
    An amount labelled as income ("월 실수령액은 290만 원") cannot be one.
    """
    registry = registry_for(state)
    holding = registry.get('reported_holding') or {}
    fields = holding.get('fields') or {}
    if registry.get('source_digest') != _ref(question) or holding.get('product_type') != 'savings':
        return {}
    facts = registry['facts']
    placed = {row.get('quote') for row in facts.values()}
    if any(m[0] not in placed and not re.search(INCOME_LABEL, question[max(0, m.start() - 16):m.start()])
           for m in re.finditer(MONEY, question)):
        return {}
    out = {}
    if 'principal_krw' not in fields and fields.get('paid_principal_estimate_krw') in facts:
        out['contract_principal_krw'] = deepcopy(facts[fields['paid_principal_estimate_krw']])
    horizon = facts.get('comparison:horizon_months') or {}
    if horizon.get('source') == 'derived':
        out['horizon_months'] = deepcopy(horizon)
    return out


def bind_recommendation_inputs(context, resolved, question, turn_id):
    """Recover a verified new payment and term isolated from a holding statement."""
    from agent.consultation.reported_contracts import recommendation_clauses
    from agent.consultation.clarification import valid_fact

    reg = context.get('scoped_registry') or {}
    if (not reg.get('reported_savings_present') or reg.get('goals')
            or reg.get('source_digest') != _ref(question)):
        return
    scoped = {}
    spans = []
    for field, parser, unit in (('monthly_contribution_krw', _money, 'KRW/month'),
                                ('term_months', _months, 'month')):
        key = ('template:saving_recommendation', field)
        row = resolved['resolved'].get(key) or {}
        quote = resolved['source_quotes'].get(key)
        value = row.get('value')
        existing = reg['facts'].get('new_savings:' + field)
        span = resolved.get('source_spans', {}).get(key)
        if type(value) is not int or value <= 0 or (existing and existing['value'] != value):
            return
        source = row.get('source')
        origin = turn_id
        if source != 'current_message':
            facts = context.get('facts') or {}
            fact = facts.get(field)
            if not valid_fact(field, fact, facts) or fact['value'] != value:
                return
            if source == 'derived':
                if (fact['source'] != 'derived' or fact.get('derivation') != 'authenticated_profile_savings_capacity'
                        or row.get('source_ref') not in (fact['source_ref'], turn_id)):
                    return
                if row['source_ref'] == turn_id:
                    # On resume the seed references this turn, while the fact retains
                    # the original profile ID. Recheck against the current snapshot.
                    profile = resolved['resolved'].get(('authenticated_profile', fact['derived_from'][0])) or {}
                    if profile.get('source') != 'authenticated_profile' or profile.get('value') != value:
                        return
                scoped['new_savings:' + field] = dict(deepcopy(fact), entity_ref='new_savings', unit=unit)
                continue
            origin = fact.get('source_turn_id')
            quote = fact.get('quote')
            if fact['source'] != 'user_reported' or not origin or not quote:
                return
            if source == 'user_confirmation' and origin == turn_id:
                # The validated reply belongs to the pending field, not the original text.
                scoped['new_savings:' + field] = _fact(value, quote, origin, 'new_savings', unit)
                continue
            if (source != 'validated_session' or row.get('source_ref') != origin
                    or origin != context.get('scoped_original_turn_id') or question.count(quote) != 1):
                return
            start = question.index(quote)
            span = (start, start + len(quote))
        if not span or not quote or question[slice(*span)] != quote or parser(quote) != value:
            return
        spans.append(span)
        scoped['new_savings:' + field] = _fact(value, quote, origin, 'new_savings', unit)

    # Store offsets only. A current or reused quote must be in the same
    # uninterrupted range as every other quote from the original question.
    # A confirmed reply and authenticated budget need no original numeric span.
    ranges = []
    cursor = left_bound = 0
    for part in recommendation_clauses(question):
        left = question.index(part, cursor)
        cursor = left + len(part)
        if has_existing_statement(part):
            ranges.append([left_bound, left])
            left_bound = cursor
    ranges.append([left_bound, len(question)])
    ranges = [[a, b] for a, b in ranges if question[a:b].strip()
              and all(a <= start < end <= b for start, end in spans)]
    if not ranges:
        return
    reg['facts'].update(scoped)
    reg['recommendation_spans'] = ranges
    return True


def bind_contract_inputs(context, template_id, question, turn_id):
    """Bind only validated current reports. Never mix a new budget with a holding."""
    registry = context.get('scoped_registry') or {}
    if registry.get('source_digest') != _ref(question) or not registry.get('reported_savings_present'):
        return
    facts = registry['facts']
    reported = context.get('facts') or {}
    if template_id == 'maintain_and_add':
        for key, field in NEW_FIELDS.items():
            row = reported.get(key) or {}
            parser = _months if field=='term_months' else _money
            quote = row.get('quote')
            if (row.get('source') != 'user_reported' or row.get('source_turn_id') != turn_id
                    or not isinstance(quote,str) or not quote or quote not in question
                    or parser(quote) != row.get('value')):
                continue
            ref = 'new_savings:'+field
            if ref in facts and facts[ref]['value'] != row['value']:
                raise ValueError('CONFLICTING_NEW_SAVINGS_INPUT')
            facts[ref] = _fact(row['value'], quote, turn_id, 'new_savings',
                               'month' if field=='term_months' else 'KRW/month')


def update_context(state, latest):
    """Restore the exact original registry during a waiting turn; do not broadcast answers.

    A named goal may be changed only by an explicit, resolved, current labelled
    answer. Ambiguous contradictory corrections invalidate the deterministic path.
    """
    ctx=deepcopy(state.get('consultation_context') or {})
    turn=state.get('turn_id'); original=ctx.get('original_query') or latest
    old=ctx.get('scoped_registry') or {}
    if state.get('phase')!='waiting_for_user':
        registry=extract_registry(latest,turn)
    else:
        original_turn=ctx.get('scoped_original_turn_id') or next((f.get('source_turn_id') for f in (ctx.get('facts') or {}).values()
            if isinstance(f,dict) and f.get('source')=='user_reported' and f.get('quote') and f['quote'] in original),None)
        registry=deepcopy(old) if old.get('source_digest')==_ref(original) else extract_registry(original,original_turn)
        synthetic=latest in SYNTHETIC or latest.strip()==original.strip()
        resolved=[q for q in state.get('pending_input') or [] if isinstance(q,dict) and q.get('status')=='resolved']
        # Only a labelled natural reply can update an individual goal. A scalar
        # answer to a different task/branch never updates the common registry.
        changed=set(); conflict=False
        if not synthetic:
            for g in registry.get('goals',[]):
                label=re.escape(g['label'])
                for field,ref,pattern,parser,unit in (
                    ('term_months',g['term_ref'],rf'{label}\s*(?:자금|목표)?\s*(?:은|는|이|가|:)?\s*(?P<v>{DURATION})(?:\s*(?:뒤|후|이내|안에|까지))?',_months,'month'),
                    ('target_amount_krw',g['amount_ref'],rf'{label}\s*(?:자금|목표(?:액|금액)?)?\s*(?:은|는|이|가|:)?\s*(?P<v>{MONEY})',_money,'KRW')):
                    pair=_one(latest,pattern,parser)
                    if not pair:continue
                    old_value=registry['facts'][ref]['value']
                    if pair[0]==old_value:continue
                    scoped=[q for q in resolved if q.get('scenario_id') is None and q.get('target') not in ('profile',) and (q.get('answers') or {}).get(field)==pair[0] and (g['label'] in str(q.get('question','')) or any(t.get('task_id')==q.get('target') and g['label'] in str(t.get('objective','')) for t in (state.get('execution_plan') or {}).get('tasks',[]) if isinstance(t,dict)))]
                    if len(scoped)==1:
                        registry['facts'][ref]=_fact(*pair,turn,g['goal_ref'],unit);changed.add((field,pair[0]))
                    else:conflict=True
            if re.search(CORRECTION,latest) and not changed:conflict=True
        sensitive={'monthly_contribution_krw','monthly_budget_krw','initial_savings_krw','target_amount_krw','horizon_months','annual_rate_pct','principal_krw','paid_months','elapsed_months'}
        for q in resolved:
            if q.get('scenario_id') is not None:continue
            for field,value in (q.get('answers') or {}).items():
                if field not in sensitive or (field,value) in changed:continue
                possible=[row['value'] for key,row in registry.get('facts',{}).items() if key.endswith(':'+field)]
                if possible and value not in possible:conflict=True
        if conflict:registry={}
    if registry:
        ctx['scoped_registry']=registry
        if not ctx.get('scoped_original_turn_id') and state.get('phase')!='waiting_for_user':ctx['scoped_original_turn_id']=turn
    else:ctx.pop('scoped_registry',None)
    return ctx


def candidate_quotes_isolated(state,task):
    reg=registry_for(state)
    return bool(task.get('agent')=='fund' and task.get('candidate_source_task_id') and (reg.get('reported_holding') or reg.get('reported_savings_present') or reg.get('goals') or (reg.get('facts') or {}).get('new_savings:monthly_contribution_krw')))


def registry_for(state):
    r=(state.get('consultation_context') or {}).get('scoped_registry') or {}
    return r if r.get('schema_version')==1 and isinstance(r.get('facts'),dict) else {}


def _value(reg,ref):return (reg.get('facts') or {}).get(ref,{}).get('value')


def roadmap_ready(reg, *, allow_initial_assets=False):
    goals=reg.get('goals') or []
    return (2<=len(goals)<=6 and type(_value(reg,'roadmap:monthly_budget_krw')) is int and _value(reg,'roadmap:monthly_budget_krw')>0
            and type(_value(reg,'roadmap:initial_assets_krw')) is int
            and 0 <= _value(reg,'roadmap:initial_assets_krw') <= (MONEY_MAX if allow_initial_assets else 0)
            and all(type(_value(reg,g['amount_ref'])) is int and _value(reg,g['amount_ref'])>0 and type(_value(reg,g['term_ref'])) is int and _value(reg,g['term_ref'])>0 for g in goals))


def validate_roadmap_goals(value):
    """Internal goal shape only; does not authenticate Profile or create memory."""
    if not isinstance(value, list) or not 2 <= len(value) <= 6:
        raise ValueError('INVALID_ROADMAP_GOALS')
    labels = set()
    for goal in value:
        if not isinstance(goal, dict) or set(goal) != {'label', 'amount_krw', 'term_months'}:
            raise ValueError('INVALID_ROADMAP_GOALS')
        label, amount, term = goal['label'], goal['amount_krw'], goal['term_months']
        if (not isinstance(label, str) or not label.strip() or len(label) > 80 or label in labels
                or type(amount) is not int or not 0 < amount <= MONEY_MAX
                or type(term) is not int or not 0 < term <= MAX_MONTHS):
            raise ValueError('INVALID_ROADMAP_GOALS')
        labels.add(label)
    return deepcopy(value)


def roadmap_values(reg, question, turn_id):
    """Only current, independently parsed user quotes can seed a fresh roadmap."""
    if not isinstance(turn_id, str) or not turn_id or not reg or reg != extract_registry(question, turn_id):
        return None
    if not roadmap_ready(reg, allow_initial_assets=True):
        return None
    goals = validate_roadmap_goals([
        {'label': g['label'], 'amount_krw': _value(reg, g['amount_ref']),
         'term_months': _value(reg, g['term_ref'])} for g in reg['goals']])
    return {'goals': goals, 'monthly_budget_krw': _value(reg, 'roadmap:monthly_budget_krw'),
            'initial_savings_krw': _value(reg, 'roadmap:initial_assets_krw')}


def _positive_roadmap_call(request, reg):
    """Revalidate the dispatcher projection and bind the initial pool exactly once.

    Only derived per-goal allocations are passed as server-owned numeric inputs.
    All reported amounts/deadlines continue through the original quote resolver.
    """
    if (request.get('task_id') != TASK_PREFIX + 'template_roadmap'
            or request.get('candidate_scope') or request.get('scenario_id') is not None
            or not request.get('objective', '').startswith(ROADMAP_MARKER)):
        return None
    initial = _value(reg, 'roadmap:initial_assets_krw')
    if initial == 0:
        return None
    if type(initial) is not int or not 0 < initial <= MONEY_MAX or not roadmap_ready(reg, allow_initial_assets=True):
        raise ValueError('ROADMAP_INITIAL_ASSETS_UNVERIFIED')
    facts = reg['facts']
    question = request.get('user_query', '')
    initial_row = facts['roadmap:initial_assets_krw']
    turn_id = initial_row.get('source_turn_id')
    # The dispatcher strips unrelated registry keys. Recompute only its roadmap
    # projection from the original user message, never from a model objective.
    fresh = extract_registry(question, turn_id)
    if (not isinstance(turn_id, str) or not turn_id or not roadmap_values(fresh, question, turn_id)
            or reg.get('goals') != fresh.get('goals')
            or facts != {k: v for k, v in fresh['facts'].items() if k.startswith(('goal_', 'roadmap:'))}):
        raise ValueError('ROADMAP_INITIAL_ASSETS_UNVERIFIED')
    remaining = initial
    allocations = {}
    for goal in sorted(reg['goals'], key=lambda g: (_value(reg, g['term_ref']), g['goal_ref'])):
        amount = min(remaining, _value(reg, goal['amount_ref']))
        allocations[goal['goal_ref']] = amount
        remaining -= amount
    def quote(ref):
        return {'quote': facts[ref]['quote']}
    args = {'monthly_budget_krw': quote('roadmap:monthly_budget_krw'), 'goals': [
        {'goal_ref': goal['goal_ref'], 'target_amount_krw': quote(goal['amount_ref']),
         'term_months': quote(goal['term_ref']), 'initial_goal_assets_krw': allocations[goal['goal_ref']]}
        for goal in reg['goals']]}
    return [{'name': 'allocate_goal_schedule', 'alias': 'goal_schedule', 'arguments': args}]


def trusted_roadmap_call(request, calls):
    """Trust exactly the recomputed native positive-asset call, no other task."""
    reg = (request.get('consultation_inputs') or {}).get('scoped_registry') or {}
    expected = _positive_roadmap_call(request, reg)
    return expected is not None and calls == expected


GOAL_ALLOCATION = 'goal_allocation_fixed_monthly'
_ROADMAP_KEYS = ['roadmap:monthly_budget_krw', 'roadmap:initial_assets_krw']


def verify_goal_allocation(fact):
    """Re-derive a goal's fixed monthly tranche from the stated rows it carries.

    The rows are the user's own goals (amount, deadline), monthly budget and
    initial assets, in registry order; allocate_goals over exactly those must
    give this goal (entity_ref) the same level amount. Nothing else is accepted.
    """
    from agent.supervisor.planning.allocation import allocate_goals
    if not isinstance(fact, dict) or fact.get('source') != 'derived' or fact.get('derivation') != GOAL_ALLOCATION:
        return False
    keys, rows = fact.get('derived_from'), fact.get('derived_inputs')
    if (not isinstance(keys, list) or not isinstance(rows, dict) or keys[:2] != _ROADMAP_KEYS
            or len(keys) != len(set(keys)) or set(rows) != set(keys) or len(keys) % 2 or not 2 <= len(keys) // 2 - 1 <= 6):
        return False
    if not all(isinstance(r, dict) and r.get('source') == 'user_reported' and type(r.get('value')) is int for r in rows.values()):
        return False
    budget, initial = (rows[k]['value'] for k in _ROADMAP_KEYS)
    if not (0 < budget <= MONEY_MAX and 0 <= initial <= MONEY_MAX):
        return False
    goals = []
    for amount_key, term_key in zip(keys[2::2], keys[3::2]):
        entity = amount_key.removesuffix(':target_amount_krw')
        amount, term = rows[amount_key]['value'], rows[term_key]['value']
        if (not entity.startswith('goal_') or amount_key != entity + ':target_amount_krw' or term_key != entity + ':term_months'
                or rows[amount_key].get('entity_ref') != entity or rows[term_key].get('entity_ref') != entity
                or not 0 < amount <= MONEY_MAX or not 0 < term <= MAX_MONTHS):
            return False
        goals.append({'label': entity, 'amount_krw': amount, 'term_months': term})
    plan = allocate_goals(goals, budget, initial)
    row = [r for r in (plan or {}).get('goals', []) if r['label'] == fact.get('entity_ref')]
    return len(row) == 1 and type(fact.get('value')) is int and 0 < fact['value'] == row[0]['base_fixed_krw']


def goal_allocation_inputs(reg, task):
    """A goal candidate's own inputs: the fixed monthly tranche the roadmap gives it.

    The template objective names its goal (label, target, deadline, tranche;
    see allocation.goal_scope). That is only a claim: the allocation is
    recomputed from the registry's stated goals, budget and initial assets, and
    the goal is bound by identity (label, amount and deadline all equal, exactly
    one), never by position. The tranche is derived (re-checked by
    verify_goal_allocation); the deadline and target stay the user's own rows.
    """
    from agent.supervisor.planning.allocation import allocate_goals, parse_goal_scope
    if (task.get('agent') != 'fund' or task.get('scenario_id') is not None or not task.get('candidate_source_task_id')
            or not isinstance(task.get('candidate_scope'), dict) or not roadmap_ready(reg, allow_initial_assets=True)):
        return {}
    stated = parse_goal_scope(task.get('objective'))
    if stated is None:
        return {}
    goals = reg['goals']
    owners = [g for g in goals if g['label'] == stated['label'] and _value(reg, g['amount_ref']) == stated['target_krw']
              and _value(reg, g['term_ref']) == stated['term_months']]
    plan = allocate_goals([{'label': g['goal_ref'], 'amount_krw': _value(reg, g['amount_ref']),
                            'term_months': _value(reg, g['term_ref'])} for g in goals],
                          _value(reg, 'roadmap:monthly_budget_krw'), _value(reg, 'roadmap:initial_assets_krw'))
    if len(owners) != 1 or not plan:
        return {}
    goal = owners[0]
    row = next(r for r in plan['goals'] if r['label'] == goal['goal_ref'])
    if (row['base_fixed_krw'] <= 0 or row['base_fixed_krw'] != stated['base_fixed_krw']
            or row['initial_allocated_krw'] != stated['initial_allocated_krw']):
        return {}
    keys = _ROADMAP_KEYS + [k for g in goals for k in (g['amount_ref'], g['term_ref'])]
    fact = {'value': row['base_fixed_krw'], 'source': 'derived', 'derivation': GOAL_ALLOCATION,
            'derived_from': keys, 'derived_inputs': {k: deepcopy(reg['facts'][k]) for k in keys},
            'source_turn_id': reg['facts']['roadmap:monthly_budget_krw'].get('source_turn_id'),
            'entity_ref': goal['goal_ref'], 'unit': 'KRW/month', 'verification': 'derived'}
    if not verify_goal_allocation(fact):
        return {}
    return {'monthly_contribution_krw': fact, 'term_months': deepcopy(reg['facts'][goal['term_ref']]),
            'target_amount_krw': deepcopy(reg['facts'][goal['amount_ref']])}


def isolated_candidate_quotes(inputs, texts):
    """An isolated goal candidate keeps only the user's payment-timing phrases.

    They state no amount or period of another goal; the same shared recognizer
    reads them again downstream. Any other isolated candidate gets no quote.
    """
    fact = (inputs or {}).get('monthly_contribution_krw')
    if not isinstance(fact, dict) or fact.get('derivation') != GOAL_ALLOCATION:
        return []
    from agent.node_agents.fund_agent.runtime.selection import payment_timing_quotes
    return list(dict.fromkeys(q for t in texts or () if isinstance(t, str) for q in payment_timing_quotes(t).values()))


def project_inputs(state, task, legacy):
    """Do not pass existing-contract duration or full budget as a candidate's term/amount."""
    out=deepcopy(legacy);reg=registry_for(state)
    from agent.consultation.template_inputs import bound_scope
    if bound_scope(state.get('consultation_context'),task):return out
    if not task.get('scenario_id') and not (state.get('scenario_state') or {}).get('scenarios'):
        from agent.consultation.clarification import derive_deposit
        if 'deposit_total_krw' in out and 'emergency_reserve_krw' in out and 'deposit_principal_krw' not in out:
            derive_deposit({'guided_kind':'deposit','facts':out},state.get('turn_id'))
    if not reg:return out
    holding=reg.get('reported_holding')
    new=(reg.get('facts') or {}).get('new_savings:monthly_contribution_krw')
    if reg.get('goals'):
        out.pop('term_months',None)
        if task.get('candidate_source_task_id'):
            out.pop('monthly_contribution_krw',None)
            # The candidate's own goal: its fixed tranche, deadline and target only.
            if not (holding or reg.get('reported_savings_present') or new):out.update(goal_allocation_inputs(reg,task))
    if (task.get('task_id')=='new_search' or task.get('candidate_source_task_id')=='new_search') and not task.get('scenario_id') and new and not reg.get('goals'):
        for key in ('monthly_contribution_krw','term_months','annual_rate_pct','principal_krw','contract_term_months','elapsed_months','remaining_months'):
            out.pop(key,None)
        for field in NEW_FIELDS.values():
            row=reg['facts'].get('new_savings:'+field)
            if row:out[field]=deepcopy(row)
        return out
    if task.get('candidate_source_task_id') and (holding or reg.get('reported_savings_present') or new):
        for key in ('term_months','monthly_contribution_krw','annual_rate_pct','principal_krw','contract_term_months','elapsed_months','remaining_months'):
            out.pop(key,None)
        if new and not reg.get('goals') and task.get('scenario_id') is None:
            for field in NEW_FIELDS.values():
                row = reg['facts'].get('new_savings:' + field)
                if row:
                    out[field] = deepcopy(row)
        # Only an explicitly shared switch budget, in the identified switch branch.
        elif not reg.get('goals') and task.get('scenario_id') is not None:
            switch=reg['facts'].get('switch_savings:monthly_contribution_krw')
            branches=(state.get('scenario_state') or {}).get('scenarios') or []
            branch=next((b for b in branches if b.get('id')==task.get('scenario_id')),None)
            if switch and branch and not branch.get('overrides') and re.search(r'갈아타|전환|switch',str(branch.get('label','')),re.I):
                actions=(branch.get('assumptions') or {}).get('holding_actions') or []
                if not any(isinstance(a,dict) and a.get('action')=='subscribe' and 'monthly_contribution_krw' in (a.get('target_criteria') or {}) for a in actions):
                    out['monthly_contribution_krw']=deepcopy(switch)
    out.update(replacement_inputs(state,task,reg))
    # Special independent tasks receive only their own typed fields, no other branch's registry.
    if task.get('task_id','').startswith(TASK_PREFIX) and task.get('agent')=='fund':
        if task.get('objective','').startswith(ROADMAP_MARKER) and task.get('scenario_id') is None:
            out={'scoped_registry':{'schema_version':1,'goals':deepcopy(reg.get('goals',[])),
                  'facts':{k:deepcopy(v) for k,v in reg['facts'].items() if k.startswith(('goal_','roadmap:'))}}}
        elif task.get('objective','').startswith((KEEP_MARKER,SWITCH_MARKER,EXISTING_MARKER)) and holding:
            out={'scoped_registry':{'schema_version':1,'reported_holding':deepcopy(holding),
                    'facts':{k:deepcopy(v) for k,v in reg['facts'].items() if k in holding['fields'].values() or k in {'comparison:horizon_months','comparison:assumed_early_termination_rate_pct'}}}}
    return out


def replacement_inputs(state,task,reg):
    """What a replacement search must know: the amounts the switch projection invests.

    A product search feeding the server-owned switch projection of a reported
    savings contract is told the same figures that projection will use (see
    switch_calls): the refund (stated or derived paid principal) for the deposit,
    the unchanged monthly amount for the savings, both for the comparison
    horizon. Each value keeps its quote/derivation; the selector then checks
    limits against them instead of asking for the user's assets. Nothing else
    from the registry is shared, and other tasks get nothing.
    """
    holding=reg.get('reported_holding') or {}; fields=holding.get('fields') or {}; facts=reg.get('facts') or {}
    sid=task.get('scenario_id'); kinds=(task.get('search_spec') or {}).get('product_types') or []
    if task.get('agent')!='product' or sid is None or holding.get('product_type')!='savings' or len(kinds)!=1:return {}
    tasks=(state.get('execution_plan') or {}).get('tasks') or []
    if not any(t.get('scenario_id')==sid and str(t.get('objective','')).startswith(SWITCH_MARKER) and task.get('task_id') in (t.get('depends_on') or []) for t in tasks):return {}
    refund=next((fields[k] for k in ('principal_krw','paid_principal_estimate_krw') if fields.get(k) in facts),None)
    key,ref={'deposit':('deposit_principal_krw',refund),'savings':('monthly_contribution_krw',fields.get('monthly_contribution_krw'))}.get(kinds[0],(None,None))
    out={key:deepcopy(facts[ref])} if key and ref in facts else {}
    early='comparison:assumed_early_termination_rate_pct'
    if key=='deposit_principal_krw' and early in facts and out:
        from agent.node_agents.fund_agent.runtime.arithmetic import termination_estimate
        sources=[fields['monthly_contribution_krw'], fields['elapsed_months'], early]
        estimate=termination_estimate(*(facts[k]['value'] for k in sources), 'beginning')
        out[key]={'value':estimate['estimated_refund_krw'],'source':'derived','derived_from':sources,
                  'source_turn_id':facts[early]['source_turn_id'],'unit':'KRW','entity_ref':'switch_deposit',
                  'assumption':'estimated_termination_refund'}
    if out and 'comparison:horizon_months' in facts:out['term_months']=deepcopy(facts['comparison:horizon_months'])
    return out


def _task(tid,objective,sid=None):
    return {'task_id':tid,'agent':'fund','objective':objective,'scenario_id':sid,'depends_on':[],'status':'pending','run_id':None}


def add_independent_work(plan,state,scenario,validate):
    """Append server-owned pure work while preserving all original mandatory edges.

    Validates the full resulting DAG and worst-case candidate count before adoption.
    Existing tasks and current accepted results are never relabelled or removed.
    """
    reg=registry_for(state); intent=state.get('intent') or {}; tasks=plan.get('tasks') or []
    if not reg or not tasks:return plan,[]
    mode=intent.get('analysis_mode');branches=(scenario or {}).get('scenarios') or []
    additions=[]; ids={t['task_id'] for t in tasks}
    # When an exact pure goal task already exists and is independent, do not duplicate it.
    if mode=='roadmap' and not branches and roadmap_ready(reg):
        pure=[t for t in tasks if t.get('agent')=='fund' and not t.get('depends_on') and not t.get('candidate_source_task_id') and t.get('task_id','').startswith(TASK_PREFIX) and t.get('objective','').startswith(ROADMAP_MARKER)]
        if not pure:
            tid=TASK_PREFIX+'roadmap_'+_ref({k:v['value'] for k,v in reg['facts'].items() if k.startswith(('goal_','roadmap:'))},reg['goals'])
            if tid not in ids:additions.append(_task(tid,ROADMAP_MARKER+' 검색과 무관한 사용자 진술 기반 무이자 목표별 배분; 금액·기한·월 예산을 보존. '+', '.join(g['goal_ref']+'='+g['label'] for g in reg['goals'])))
    if mode=='strategy_compare' and branches and reg.get('reported_holding'):
        h=reg['reported_holding']; fields=h['fields'];remaining=_value(reg,fields.get('remaining_months')); horizon=_value(reg,'comparison:horizon_months')
        # Only a unique explicit keep branch, and only the exact maturity horizon.
        keep=[]
        for b in branches:
            a=b.get('assumptions') or {}; actions=a.get('holding_actions') or []
            label=str(b.get('label','')).strip()
            if not b.get('overrides') and (any(x.get('action')=='keep' for x in actions if isinstance(x,dict)) or re.search(r'유지|계속\s*납입|keep',label,re.I)) and not any(x.get('action') in ('terminate','subscribe') for x in actions if isinstance(x,dict)) and not re.search(r'해지|갈아타|switch',label,re.I):keep.append(b)
        if len(keep)==1 and horizon==remaining and (keep[0].get('assumptions') or {}).get('horizon_months')==remaining:
            sid=keep[0]['id'];tid=TASK_PREFIX+'keep_'+_ref(sid,h,{k:v['value'] for k,v in reg['facts'].items() if k in h['fields'].values() or k=='comparison:horizon_months'})
            if tid not in ids and not any(t.get('scenario_id')==sid and t.get('agent')=='fund' and not t.get('depends_on') for t in tasks):
                additions.append(_task(tid,KEEP_MARKER+' 사용자 진술의 기존 적금 전체 계약기간 및 납입액 기준 원금. 약정금리 존재 시 단리·월초 납입 가정의 세전 만기액; 실제 계약 확정값 아님.',sid))
    result=deepcopy(plan);accepted=[]
    for task in additions:
        candidate={**result,'tasks':[task,*result['tasks']]}
        try:validate(candidate,scenario)
        except (ValueError,TypeError,KeyError):continue
        result=candidate;accepted.append(task['task_id'])
    return result,accepted


def _housing_gap_call(inputs):
    """Deposit minus own funds, both quoted by the user in this consultation.

    Simple arithmetic through the registered Fund tool; never a loan limit.
    Anything else (only a stated loan amount, unquoted values) keeps the
    ordinary Fund path.
    """
    keys = ('jeonse_deposit_krw', 'own_funds_krw')
    for key in keys:
        row = inputs.get(key) or {}
        if (row.get('source') != 'user_reported' or not row.get('source_turn_id')
                or not isinstance(row.get('quote'), str) or type(row.get('value')) is not int
                or _money(row['quote']) != row['value']):
            return None
    return [{'name': 'calculate_housing_funding_gap', 'alias': 'funding_gap',
             'arguments': {key: {'ref': f'consultation.{key}.value'} for key in keys}}]


def _reported_principal_call(inputs, parsed=None, *, form_period=False, allow_nominal=False):
    """Principal of the user's own monthly amount and period, both quoted this consultation."""
    from agent.consultation.reference_budget import FIELD, SCOPE, budget_value
    keys = ('monthly_contribution_krw','term_months')
    for key, parser in zip(keys, (_money,_months)):
        row = inputs.get(key) or {}
        nominal = (allow_nominal and key == FIELD and type(row.get('value')) is int
                   and budget_value(SCOPE, key, row.get('quote')) == row['value'])
        if (row.get('source') != 'user_reported' or not row.get('source_turn_id')
                or not isinstance(row.get('quote'), str) or type(row.get('value')) is not int
                or (parser(row['quote']) != row['value'] and not nominal and not (
                    form_period and key == 'term_months' and row['quote'] == str(row['value'])
                    and row['value'] > 0))
                or (parsed and key in parsed and parsed[key]['value'] != row['value'])):
            return None
    return [{'name':'calculate_savings_principal','alias':'principal',
             'arguments':{key:{'ref':f'consultation.{key}.value'} for key in keys}}]


def principal_step_tool(request):
    """The one tool a recommendation's principal step owns, or None.

    Interest and maturity belong to the candidate calculations, so this step's
    result is only the stated principal (monthly x period, or the deposit
    amount net of a stated reserve).
    """
    task_id = request.get('task_id')
    if (task_id not in ('principal_check', 'saving_recommendation__principal_check',
                        'deposit_allocation__principal_check', 'product_policy_combination__principal_check')
            or request.get('scenario_id')
            or request.get('candidate_scope')):
        return None
    objective = str(request.get('objective') or '')
    tool = next((tool for prefix, tool in PRINCIPAL_STEP_TOOLS if objective.startswith(prefix)), None)
    if task_id.startswith('saving_recommendation__') and tool != 'calculate_savings_principal':
        return None
    if task_id.startswith('deposit_allocation__') and tool != 'calculate_deposit_allocation':
        return None
    return tool


def _reserve_allocation_call(inputs):
    keys = ('deposit_total_krw', 'emergency_reserve_krw')
    values = []
    for key in keys:
        row = inputs.get(key) or {}
        if (row.get('source') != 'user_reported' or not row.get('source_turn_id')
                or type(row.get('value')) is not int or not isinstance(row.get('quote'), str)
                or _money(row['quote']) != row['value']):
            return None
        values.append(row['value'])
    principal = inputs.get('deposit_principal_krw') or {}
    if (not 0 <= values[1] < values[0] or principal.get('source') != 'derived'
            or principal.get('derivation') != 'deposit_total_minus_reserve'
            or principal.get('derived_from') != list(keys)
            or principal.get('value') != values[0] - values[1]):
        return None
    return [{'name': 'calculate_deposit_allocation', 'alias': 'deposit_allocation',
             'arguments': {key: {'ref': f'consultation.{key}.value'} for key in keys}}]


def deterministic_calls(request):
    """Produce normal validated ToolManager calls from the server-owned scoped projection.

    Numeric arguments remain quotes and use the existing Fund parser/provenance.
    The registry itself is never used as a verified catalogue or private contract fact.
    """
    if request.get('task_id') == 'calculation' and not request.get('scenario_id') and not request.get('candidate_scope'):
        from agent.supervisor.planning.tasks.calculation_catalog import parse_calculation
        parsed = parse_calculation(request.get('user_query'))
        inputs = request.get('consultation_inputs') or {}
        # A follow-up ("그럼 2년이면?") has no complete sentence to parse; the
        # server-compiled objective names the calculation and the verified
        # inputs below still carry their own quotes and turns.
        compiled = (not parsed and str(request.get('objective') or '').startswith('적금 원금 계산.'))
        if compiled or (parsed and parsed[0] == 'savings_principal'):
            return _reported_principal_call(inputs, parsed[1] if parsed else {})
    step = principal_step_tool(request)
    if (step == 'calculate_deposit_allocation'
            and request['objective'].startswith(DEPOSIT_RESERVE_PRINCIPAL_OBJECTIVE)):
        return _reserve_allocation_call(request.get('consultation_inputs') or {})
    if step == 'calculate_savings_principal':
        # Interest belongs to the candidate calculation; this step is only the
        # stated monthly amount x period, so no model choice can add a rate.
        return _reported_principal_call(request.get('consultation_inputs') or {}, form_period=True,
                                        allow_nominal=request.get('task_id') in ('principal_check', 'saving_recommendation__principal_check'))
    if request.get('task_id') == 'loan_need' and not request.get('scenario_id') and not request.get('candidate_scope'):
        return _housing_gap_call(request.get('consultation_inputs') or {})
    if not request.get('task_id','').startswith(TASK_PREFIX) or request.get('candidate_scope'):return None
    r=(request.get('consultation_inputs') or {}).get('scoped_registry') or {}; facts=r.get('facts') or {}; objective=request.get('objective','')
    def q(ref):return {'quote':facts[ref]['quote']}
    if (objective.startswith(ROADMAP_MARKER) and request.get('scenario_id') is None
            and request.get('task_id') == TASK_PREFIX + 'template_roadmap'
            and _value(r, 'roadmap:initial_assets_krw') != 0):
        return _positive_roadmap_call(request, r)
    if objective.startswith(ROADMAP_MARKER) and request.get('scenario_id') is None and roadmap_ready(r):
        args={'monthly_budget_krw':q('roadmap:monthly_budget_krw'),'goals':[{'goal_ref':g['goal_ref'],'target_amount_krw':q(g['amount_ref']),'term_months':q(g['term_ref'])} for g in r['goals']]}
        return [{'name':'allocate_goal_schedule','alias':'goal_schedule','arguments':args}]
    if objective.startswith(EXISTING_MARKER) and request.get('scenario_id') is None and r.get('reported_holding'):
        # Two interest-free principals of the unchanged contract: paid so far
        # (monthly x elapsed) and at maturity (monthly x full term).
        fields=r['reported_holding']['fields']
        if not all(fields.get(k) in facts for k in ('monthly_contribution_krw','elapsed_months','contract_term_months')):return None
        monthly=q(fields['monthly_contribution_krw'])
        return [{'name':'calculate_savings_principal','alias':'existing_paid_principal',
                 'arguments':{'monthly_contribution_krw':monthly,'term_months':q(fields['elapsed_months'])}},
                {'name':'calculate_savings_principal','alias':'existing_total_principal',
                 'arguments':{'monthly_contribution_krw':monthly,'term_months':q(fields['contract_term_months'])}}]
    if objective.startswith(KEEP_MARKER) and request.get('scenario_id') is not None and r.get('reported_holding'):
        fields=r['reported_holding']['fields'];args={'monthly_contribution_krw':q(fields['monthly_contribution_krw']),'term_months':q(fields['contract_term_months'])}
        calls=[{'name':'calculate_savings_principal','alias':'keep_principal','arguments':args}]
        if 'annual_rate_pct' in fields:
            calls.append({'name':'calculate_savings_maturity','alias':'keep_assumed_maturity','arguments':{**args,'annual_rate_pct':q(fields['annual_rate_pct']),'interest_type':'simple','contribution_timing':'beginning'}})
            # At the exact maturity horizon the contract is the whole keep strategy.
            if 'comparison:horizon_months' in facts and _value(r,'comparison:horizon_months')==_value(r,fields.get('remaining_months')):
                calls.append(_strategy_call('keep',q('comparison:horizon_months'),'keep_principal',['keep_assumed_maturity']))
                # What a switch would need to beat this: needs only the user's
                # quotes, so it is answered even when no replacement is found.
                if fields.get('elapsed_months') in facts:
                    calls.append({'name':'calculate_switch_break_even_rate','alias':'keep_break_even','arguments':{
                        'monthly_contribution_krw':args['monthly_contribution_krw'],'contract_term_months':args['term_months'],
                        'elapsed_months':q(fields['elapsed_months']),'annual_rate_pct':q(fields['annual_rate_pct']),
                        **_exit_rate(facts)}})
        return calls
    return None


def _strategy_call(prefix,horizon,principal_alias,position_aliases):
    """Same-shape total for each strategy (calculate_strategy_assets), so the
    existing scenario comparison can line the strategies up on one basis."""
    positions=[{'position_id':a,'principal_krw':{'ref':f'result.{a}.principal_krw'},'value_krw':{'ref':f'result.{a}.gross_maturity_krw'}} for a in position_aliases]
    return {'name':'calculate_strategy_assets','alias':prefix+'_strategy_assets',
            'arguments':{'horizon_months':horizon,'principal_krw':{'ref':f'result.{principal_alias}.principal_krw'},'positions':positions,'amount_basis':'gross'}}


ASSUMED_SWITCH_WARNING=('사용자가 가정한 중도해지 이율로 월초 납입·단리·세전 환급액을 추정했습니다. 실제 약관과 세금, 수수료에 따라 달라집니다. '
                        '환급액은 재예치하고 기존 월 납입액은 신규 적금에 넣는 조건입니다.')


def _exit_rate(facts):
    row=facts.get('comparison:assumed_early_termination_rate_pct')
    return {'assumed_early_termination_rate_pct':{'quote':row['quote']}} if row else {}


SWITCH_WARNING=('중도해지 이자는 확인되지 않아 해지 환급금을 납입 원금으로만 본 보수적 가정입니다(실제 환급액은 약관 확인 필요). '
                '해지 후 동일 월 납입액으로 신규 적금에 납입하고, 신규 상품은 공시 기본금리·월초 납입·세전 기준입니다.')


def switch_calls(request,candidates):
    """Server-built switch branch of a reported savings contract (no model choice).

    Refund: use an explicit conditional rate, otherwise paid principal only.
    The refund is re-deposited in the single
    current deposit candidate; the same monthly amount goes to the single current
    savings candidate. Both options must run exactly to the comparison horizon,
    and the strategy principal must equal the keep strategy's (same budget).
    Anything else returns None and the ordinary Fund path is kept.
    """
    objective=request.get('objective','')
    if (not request.get('task_id','').startswith(TASK_PREFIX) or not objective.startswith(SWITCH_MARKER)
            or request.get('scenario_id') is None or request.get('candidate_scope')):return None
    r=(request.get('consultation_inputs') or {}).get('scoped_registry') or {}; facts=r.get('facts') or {}
    holding=r.get('reported_holding') or {}; fields=holding.get('fields') or {}
    keys=('monthly_contribution_krw','contract_term_months','elapsed_months','remaining_months')
    if holding.get('product_type')!='savings' or not all(fields.get(k) in facts for k in keys) or 'comparison:horizon_months' not in facts:return None
    horizon=_value(r,'comparison:horizon_months')
    if type(horizon) is not int or horizon!=_value(r,fields['remaining_months']):return None
    if not all(isinstance(facts[fields[k]].get('quote'),str) for k in keys[:3]) or not isinstance(facts['comparison:horizon_months'].get('quote'),str):return None
    def q(ref):return {'quote':facts[ref]['quote']}
    chosen={}
    for ref,entry in (candidates or {}).items():
        c=(entry or {}).get('candidate') or {}
        kind='deposit' if c.get('product_type')=='deposit' else 'savings' if c.get('product_type') in ('saving','savings','installment_savings') else None
        if kind is None or entry.get('issue') or entry.get('current_search') is not True:return None
        options=[o for o in ((c.get('key_attributes') or {}).get('rate_options') or []) if isinstance(o,dict) and o.get('rate_option_id')==c.get('selected_rate_option_id')]
        term=(options[0].get('term_months') or {}) if len(options)==1 else {}
        if kind in chosen or not isinstance(term,dict) or term.get('value')!=horizon:return None
        chosen[kind]=(ref,c['selected_rate_option_id'])
    if set(chosen)!={'deposit','savings'}:return None
    def terms(kind,amount):
        ref,option=chosen[kind]
        return {'candidate_terms':{'candidate_ref':ref,'kind':kind,'rate_option_id':option,'rate_basis':'base_rate',**amount}}
    monthly=q(fields['monthly_contribution_krw'])
    rate=_exit_rate(facts)
    refund={'name':'calculate_savings_principal','alias':'switch_refund',
            'arguments':{'monthly_contribution_krw':monthly,'term_months':q(fields['elapsed_months'])}}
    strategy=_strategy_call('switch',q('comparison:horizon_months'),'switch_principal',['switch_redeposit','switch_new_savings'])
    if rate:
        refund={'name':'estimate_savings_termination','alias':'switch_refund',
                'arguments':{'monthly_contribution_krw':monthly,'paid_months':q(fields['elapsed_months']),
                             'contribution_timing':'beginning',**rate}}
        # Reinvest the interest, but it is a return, not an external contribution.
        strategy['arguments']['positions'][0]['principal_krw']={'ref':'result.switch_refund.principal_krw'}
    refund_key='estimated_refund_krw' if rate else 'principal_krw'
    return [refund,
            {'name':'calculate_savings_principal','alias':'switch_principal','arguments':{'monthly_contribution_krw':monthly,'term_months':q(fields['contract_term_months'])}},
            {'name':'calculate_deposit_maturity','alias':'switch_redeposit','arguments':terms('deposit',{'principal_krw':{'ref':'result.switch_refund.'+refund_key}})},
            {'name':'calculate_savings_maturity','alias':'switch_new_savings','arguments':terms('savings',{'monthly_contribution_krw':monthly,'contribution_timing':'beginning'})},
            strategy]


def projected_quotes(payload, registry=None):
    reg=(payload.get('consultation_inputs') or {}).get('scoped_registry')
    if not isinstance(reg,dict):
        fact=(payload.get('consultation_inputs') or {}).get('monthly_contribution_krw')
        if isinstance(fact,dict) and fact.get('entity_ref') == 'new_savings':
            # Preserve the request's rate basis, payment timing and tax qualifiers.
            # Reuse only the same authenticated user message, never previous turns.
            ranges = (registry or {}).get('recommendation_spans')
            if ranges and payload.get('candidate_scope') and not payload.get('scenario_id'):
                for text in reversed(payload.get('source_quotes') or []):
                    if _ref(text) == registry.get('source_digest'):
                        return [text[a:b] for a, b in ranges]
            return [row['quote'] for row in payload['consultation_inputs'].values()
                    if isinstance(row,dict) and row.get('entity_ref')=='new_savings' and row.get('quote')]
        if payload.get('candidate_scope') and isinstance(fact,dict) and fact.get('entity_ref')=='switch_savings':
            return [fact['quote']]
        return None
    return list(dict.fromkeys(v['quote'] for v in reg.get('facts',{}).values() if isinstance(v,dict) and isinstance(v.get('quote'),str)))


def add_candidate_fallbacks(plan,state,results,scenario,validate):
    """On a failed PUBLIC exact facts edge, keep that original blocked work and
    schedule a distinct candidate-maturity template with its recommendation edge.

    The template is subject to existing fanout/plan caps. No optional dependency
    or stale result is passed. A failed recommendation never creates a candidate.
    """
    tasks=plan.get('tasks') or []; by_id={t['task_id']:t for t in tasks}; result=deepcopy(plan);added=[]; seen=set()
    for task in tasks:
        source=task.get('candidate_source_task_id')
        if task.get('agent')!='fund' or not source or source not in task.get('depends_on',[]) or task.get('objective','').startswith(CANDIDATE_MARKER):continue
        if task.get('status') not in ('pending','skipped'):continue
        parent=by_id.get(source) or {}; spec=parent.get('search_spec') or {}; out=results.get(source) or {}
        if (parent.get('agent')!='product' or parent.get('status')!='completed' or spec.get('mode')!='recommendations' or not set(spec.get('product_types') or []) or not set(spec['product_types'])<={'deposit','savings'}
                or parent.get('scenario_id')!=task.get('scenario_id') or out.get('status')!='completed' or out.get('task_id')!=source or out.get('run_id')!=parent.get('run_id') or out.get('plan_revision')!=plan.get('revision') or out.get('scenario_id')!=parent.get('scenario_id')):continue
        if not (out.get('data') or {}).get('candidates'):continue
        blockers=[by_id.get(dep,{}) for dep in task['depends_on'] if dep!=source and by_id.get(dep,{}).get('status') in ('failed','skipped')]
        if not blockers:continue
        # All actual blockers must be public exact facts; private contracts remain hard dependencies.
        if any(p.get('agent') not in ('product','policy') or (p.get('search_spec') or {}).get('mode')!='facts' or not (p.get('search_spec') or {}).get('targets') or any(not isinstance(t,dict) or t.get('kind') not in ('product_id','product_name','policy_id','policy_name') for t in p['search_spec']['targets']) for p in blockers):continue
        others=[by_id.get(dep,{}) for dep in task['depends_on'] if dep!=source]
        if any(p.get('agent') not in ('product','policy') or (p.get('search_spec') or {}).get('mode')!='facts' or not (p.get('search_spec') or {}).get('targets') or any(not isinstance(t,dict) or t.get('kind') not in ('product_id','product_name','policy_id','policy_name') for t in p['search_spec']['targets']) for p in others):continue
        if not re.search(r'만기|이자|수익|예상|전망|갈아타|비교|maturity|projection',task.get('objective',''),re.I):continue
        key=(source,task.get('scenario_id'))
        if key in seen or any(t.get('candidate_source_task_id')==source and t.get('scenario_id')==key[1] and t.get('objective','').startswith(CANDIDATE_MARKER) for t in result['tasks']):continue
        seen.add(key)
        tid=TASK_PREFIX+'candidate_'+_ref(*key)
        if tid in by_id:continue
        fallback=_task(tid,CANDIDATE_MARKER+' 현재 배정된 신규 상품 자체의 공시 기준 조건부 만기액/이자만 계산. 기존 해지 환급금은 별도 미확인 항목이며 사용하지 않음.',key[1])
        fallback.update(depends_on=[source],candidate_source_task_id=source)
        candidate={**result,'tasks':[*result['tasks'],fallback]}
        try:validate(candidate,scenario)
        except (ValueError,TypeError,KeyError):continue
        result=candidate;added.append(tid)
    return result,added


def completed_independent(state,marker,scenario_id=None,source_task_id=None):
    """Coverage requires a current completed result, never just a task label."""
    plan=state.get('execution_plan') or {}; results=state.get('agent_results') or {}
    tasks=[t for t in plan.get('tasks',[]) if t.get('objective','').startswith(marker)
           and t.get('scenario_id')==scenario_id and (source_task_id is None or t.get('candidate_source_task_id')==source_task_id)]
    if not tasks:return False
    for t in tasks:
        out=results.get(t['task_id']) or {}
        if (t.get('status')!='completed' or not t.get('run_id') or out.get('status')!='completed' or out.get('task_id')!=t['task_id']
            or out.get('run_id')!=t['run_id'] or out.get('plan_revision')!=plan.get('revision') or out.get('scenario_id')!=scenario_id):return False
        required={ROADMAP_MARKER:{'allocate_goal_schedule'},KEEP_MARKER:{'calculate_savings_principal','calculate_savings_maturity'},EXISTING_MARKER:{'calculate_savings_principal'},CANDIDATE_MARKER:{'calculate_savings_maturity','calculate_deposit_maturity'}}.get(marker,set())
        records=(out.get('data') or {}).get('calculations') or []
        if not any(isinstance(r,dict) and r.get('status')=='completed' and r.get('tool') in required and isinstance(r.get('data'),dict) and r['data'] and r.get('evidence_ref') in (out.get('evidence_refs') or []) for r in records):return False
    return True


def covered_blocker(state,task_id):
    """Suppress only another planning retry for the same already recovered sub-work.
    The original skipped task remains skipped; the exact refund is not covered.
    """
    task=next((t for t in (state.get('execution_plan') or {}).get('tasks',[]) if t.get('task_id')==task_id),{})
    if task.get('status')!='skipped' or task.get('agent')!='fund':return False
    source=task.get('candidate_source_task_id')
    if source:return completed_independent(state,CANDIDATE_MARKER,task.get('scenario_id'),source)
    if not re.search(r'유지|만기|keep|maturity',task.get('objective',''),re.I):return False
    return completed_independent(state,KEEP_MARKER,task.get('scenario_id'))


def covered_goal_requirement(state,task_id):
    task=next((t for t in (state.get('execution_plan') or {}).get('tasks',[]) if t.get('task_id')==task_id),{})
    out=(state.get('agent_results') or {}).get(task_id) or {}
    if task.get('status')!='needs_input' or task.get('agent')!='fund' or task.get('scenario_id') is not None or task.get('candidate_source_task_id'):return False
    if out.get('status')!='needs_input' or out.get('run_id')!=task.get('run_id') or out.get('plan_revision')!=(state.get('execution_plan') or {}).get('revision'):return False
    missing=(out.get('data') or {}).get('missing_requirements') or []
    if not missing or not all(isinstance(i,dict) and i.get('tool')=='allocate_goal_schedule' and i.get('field')=='term_months' for i in missing):return False
    if set(out.get('needed_fields') or [])!={'term_months'}:return False
    return completed_independent(state,ROADMAP_MARKER)
