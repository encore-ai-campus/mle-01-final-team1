"""Promotion for complete standalone calculations or their validated answers.

No profile/memory I/O; no LLM-based routing; only the existing MainState and
question contracts are used. The caller retains all profile approvals and
previously issued execution-plan/review handling.
"""
from copy import deepcopy
import re
from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS, parse_calculation, valid_calculation
from agent.supervisor.planning.tasks.compiler import compile_template
from agent.supervisor.context.intake import MONEY,DURATION,money,months


def verified_inputs(template_id, source):
    """Calculation inputs already bound to an exact user quote by the server.

    The compact grammar covers one complete sentence. Follow-ups ("그럼 2년이면?")
    and free phrasing carry the same inputs through the verified consultation
    context; each one must still re-parse to its own quote.
    """
    facts=(source.get('consultation_context') or {}).get('facts') or {}
    parsers={'money':money,'months':months}
    found={}
    for field in CALCULATIONS[template_id].fields:
        row=facts.get(field.key)
        parse=parsers.get(field.kind)
        if (parse is None or not isinstance(row,dict) or row.get('source')!='user_reported'
                or not row.get('source_turn_id') or not isinstance(row.get('quote'),str)
                or type(row.get('value')) is not int or parse(row['quote'])!=row['value']):
            continue
        found[field.key]=deepcopy(row)
    return found


def calculation_decision(template_id, question, source, *, answer_checker=None):
    parsed=parse_calculation(question)
    if parsed and parsed[0]!=template_id:return None
    if not parsed:
        # The router chose this calculation; only complete money/period inputs
        # with their own provenance can stand in for the sentence grammar.
        spec=CALCULATIONS.get(template_id)
        if spec is None or any(f.kind not in ('money','months') for f in spec.fields):return None
        known=verified_inputs(template_id,source)
        if not known:return None
        parsed=(template_id,known)
    if source.get('phase') not in {'planning','waiting_for_user'}:return None
    if any(source.get(k) for k in ('execution_plan','scenario_state','agent_results','review_results','basic_profile_changes','financial_profile_changes')):return None
    if (source.get('intent') or {}).get('profile_update_status') in {'waiting','pending'}:return None
    ctx=source.get('consultation_context') or {}
    if ctx.get('historical_advice_ref'):return None
    resume=source.get('phase')=='waiting_for_user'
    # A calculation continuation must be linked to the exact original request.
    if resume and ctx.get('original_query')!=question:return None
    if resume and (source.get('intent') or {}).get('purpose')!=question:return None
    facts=deepcopy(parsed[1]);spec=CALCULATIONS[template_id]
    inherited = False
    if not resume and template_id == 'savings_principal' and set(facts) == {'term_months'}:
        # This grammar requires an explicit "same amount" reference. Only the
        # immediately preceding, verified single-scope principal is eligible.
        from agent.supervisor.context.continuity.session import active_snapshot
        snap = active_snapshot(source) or {}
        key = 'monthly_contribution_krw'
        rows = [r['fact'] for r in snap.get('prior_facts', [])
                if r.get('field') == key and r.get('scope') == 'template:'+template_id]
        if (snap.get('template_ids') == [template_id] and not snap.get('scenarios')
                and len(rows) == 1 and rows[0].get('source') == 'user_reported'
                and rows[0].get('source_turn_id') and isinstance(rows[0].get('quote'),str)
                and type(rows[0].get('value')) is int and money(rows[0]['quote']) == rows[0]['value']
                and key not in (ctx.get('facts') or {})):
            facts[key] = deepcopy(rows[0])
            inherited = True
    missing={f.key for f in spec.fields if f.key not in facts}
    # The original comparison grammar is complete. Never broadcast an answer to
    # two distinct scenario scopes. Corrections are handled by the general path.
    if resume and template_id=='fixed_rate_comparison':return None
    seen=set()
    for row in source.get('pending_input') or []:
        if (not resume or row.get('target')!='supervisor' or row.get('scenario_id') is not None
                or not isinstance(row.get('id'),str) or not isinstance(row.get('fields'),list)
                or len(row['fields'])!=1):return None
        field=row['fields'][0]
        if field not in missing or field in seen:return None
        seen.add(field)
        status=row.get('status')
        if status=='pending':continue
        if status!='resolved' or set(row.get('answers') or {})!={field}:return None
        if answer_checker is None:
            from agent.consultation.context import checked_answer
            answer_checker=checked_answer
        try:value=answer_checker(field,row['answers'][field])
        except (TypeError,ValueError,KeyError):return None
        facts[field]={'value':value,'source':'validated_answer','answer_ref':f'extra_answers.{row["id"]}.{field}'}
    if resume:
        # Avoid treating a new/corrected intent as a continuation merely because
        # a previous answer exists. Real API intake resolves answer IDs first.
        latest=ctx.get('latest_user_message') or ''
        if latest and latest!=question:
            if re.search(r'아니라|아니고|정정|추천|검색|갈아타|해지|저장|등록|다른\s*상품|비교|세후|복리|월초|모르겠|미정|건너뛰',latest):return None
            # A reply may also contain a corrected amount/rate or period. Do not
            # silently preserve the original assumption when it contradicts it.
            for kind,pattern,parse in (('money',MONEY,money),('months',DURATION,months),('rate',r'\d+(?:\.\d+)?\s*%',lambda x:float(x.rstrip('%').strip()))):
                numbers=[parse(m[0]) for m in re.finditer(pattern,latest)]
                known={facts[f.key]['value'] for f in spec.fields if f.kind==kind and f.key in facts}
                if numbers and (None in numbers or not set(numbers)<=known):return None
        if not seen:return None
    if not valid_calculation(template_id,facts):return None
    missing=[f for f in spec.fields if f.key not in facts]
    intent = {
        'purpose': question,
        'operation': 'continue' if resume or inherited or any(
            row.get('source_turn_id') not in (None, source.get('turn_id')) for row in facts.values()) else 'new',
        'supplied_values': {},
    }
    if template_id == 'fixed_rate_comparison':
        intent.update(operation='compare', analysis_mode='strategy_compare')
    if missing:
        return {'kind':'ask_user','reason':'검색 없는 계산에 필요한 입력만 확인','intent':intent,
                'pending_input':[{'question':f'{f.label}을(를) 알려주세요.','fields':[f.key],'target':'supervisor'} for f in missing]}
    if inherited:
        ctx.setdefault('facts', {}).update({key:deepcopy(facts[key]),
            'term_months':{**facts['term_months'], 'source_turn_id':source['turn_id']}})
    draft=compile_template(template_id,question,facts)
    if not draft['execution_plan']['tasks'] or any(t['agent']!='fund' or t.get('depends_on') or 'search_spec' in t for t in draft['execution_plan']['tasks']):return None
    decision={'kind':'submit_plan','reason':'사용자 지정 계산 조건의 Fund 전용 템플릿; 검색 생략','intent':intent,'execution_plan':draft['execution_plan']}
    if draft['scenario_state']:decision['scenario_state']=draft['scenario_state']
    return decision
