"""검증된 최종 답변을 UI/터미널 응답으로 변환한다. DB 쓰기나 LLM 없음."""
from __future__ import annotations
from collections import defaultdict
from copy import deepcopy
from agent.node_agents.final_advice_agent.tools.source_text import safe_public_url
from agent.node_agents.final_advice_agent.tools.result_resolver import resolve_state
from agent.candidates.delivery import display_reviewed_candidate
from agent.node_agents.final_advice_agent.tools.response_builder import server_orders_policy_benefits
from agent.node_agents.search.retrieval_stability import policy_benefit_measure
from .dashboard_builder import build_dashboard
from .review_common import obj,rows
import re


def public_warnings(values):
    # Internal diagnostic identifiers remain available in validated advice / execution logs.
    return list(dict.fromkeys(w for w in values if isinstance(w,str) and w.strip() and not re.fullmatch(r"[A-Z][A-Z0-9_]+(?::[^\n]*)?",w.strip())))


def _independent_search_feedback(state, resolved):
    """Explain missing catalog results independently of the generated prose."""
    searches = [task for task in rows(obj(state.get('execution_plan')).get('tasks'))
                if task.get('agent') in ('product', 'policy')
                and task.get('scenario_id') is None and not task.get('depends_on')]
    if {task['agent'] for task in searches} != {'product', 'policy'}:
        return set(), []

    outcomes = {row['source_task_id']: row['outcome'] for row in resolved.outcomes}
    task_ids = {task['task_id'] for task in searches}
    retained_task_ids = task_ids if any(outcomes.get(tid) != 'found' for tid in task_ids) else set()
    notices = []
    for agent, label in (('product', '금융상품'), ('policy', '청년정책')):
        tasks = [task for task in searches if task['agent'] == agent]
        agent_task_ids = {task['task_id'] for task in tasks}
        statuses = {outcomes.get(tid) for tid in agent_task_ids}
        if 'found' in statuses:
            continue
        has_candidate = any(item['kind'] == 'C' and item['payload']['source_task_id'] in agent_task_ids
                            for item in resolved.items.values())
        if has_candidate:
            continue
        if 'partial' in statuses:
            notice = ('청년정책의 모집 상태나 신청 조건을 추가 확인해야 합니다.' if agent == 'policy'
                      else '금융상품의 공시 상태나 가입 조건을 추가 확인해야 합니다.')
        elif any(task.get('status') == 'failed' for task in tasks):
            notice = f'{label} 검색 중 오류가 발생했습니다.'
        elif 'no_match' in statuses:
            notice = f'조건을 충족하는 {label} 후보를 찾지 못했습니다.'
        elif 'unsupported_scope' in statuses:
            notice = f'요청하신 조건이 현재 {label} 검색 범위에 포함되지 않습니다.'
        else:
            notice = f'{label} 검색 결과를 검증하지 못했습니다.'
        notices.append(notice)
    return retained_task_ids, notices


def _policy_benefit_order(cards):
    groups = defaultdict(list)
    for card in cards:
        if card['agent'] != 'policy' or not (measure := policy_benefit_measure(card)):
            continue
        basis, amount = measure
        region = obj(card['key_attributes'].get('region_match')).get('status')
        key = (basis, card['availability'], card['eligibility'].get('status'), region)
        groups[key].append((card['name'], amount))

    sections = []
    for (basis, *_), candidates in groups.items():
        if len(candidates) < 2:
            continue
        label, cadence, months, kind = basis
        cadence_label = {'monthly':'월', 'yearly':'연', 'once':'일시금', 'KRW/month':'월', 'KRW':'지원금'}[cadence]
        if label == 'matching_contribution':
            heading = f'정부 매칭지원금 · 본인 납입 {kind:,}원 기준'
        else:
            heading = {'published_cap':f'{label} 지원 상한',
                       'expense_reimbursement_cap':f'{label} 실비 지원 상한'}.get(kind, f'{label} 지원액')
        if months is not None:
            heading += f' · {months}개월 기준'
        entries = sorted(candidates, key=lambda candidate: -candidate[1])
        sections.append('\n'.join([heading, *(f'- {name}: {cadence_label} {amount:,}원' for name, amount in entries)]))
    return sections or ['같은 지급 기준으로 비교할 수 있는 정책 한도가 확인되지 않았습니다.']


def render_response(state,*,general=False):
    advice=state.get('final_advice')
    if not isinstance(advice,dict) or advice.get('validation')!='passed':
        raise ValueError('ADVICE_NOT_VALIDATED')
    resolved=resolve_state(state,general=general)
    from agent.candidates.partial_fund import mark_partial_omissions
    from agent.nodes.presentation import enrich_response, product_fact_cards
    mark_partial_omissions(resolved)
    retained_task_ids, search_limits = _independent_search_feedback(state, resolved)
    requested=[]; metrics=[]; comparisons=[]
    for section in advice['sections']:
        requested.extend(rows(section.get('candidate_refs'))); metrics.extend(rows(section.get('metrics')))
        if isinstance(section.get('comparison'),dict):
            cmp=section['comparison']; comparisons.append(deepcopy(cmp))
            for group in rows(cmp.get('groups')):
                requested.extend(c['candidate_ref'] for c in rows(group.get('columns')) if isinstance(c.get('candidate_ref'),dict))
    cards=[]
    answer_cards=[]
    policy_links=[]
    for item in resolved.items.values():
        if item['kind'] != 'C':
            continue
        display, selected_for_answer, original_display = display_reviewed_candidate(
            item, resolved, requested, retained_task_ids)
        if not display:
            continue
        c=item['internal']['candidate']; p=item['payload']; source=item['internal']['source']; elig=obj(c.get('eligibility'))
        # Preserve original conditions and display-ready attributes, not arbitrary source fields.
        card={'ref':deepcopy(p),'scenario_id':source['scenario_id'],'agent':item['internal']['agent'],
              'name':c['name'],'institution_name':c.get('institution_name') or obj(c.get('key_attributes')).get('institution_name'),'category':c.get('product_type') or c.get('policy_category'),
              'eligibility':deepcopy(elig),'availability':c.get('availability'),'as_of':c.get('as_of'),
              'summary_reason':c.get('summary_reason'),'key_attributes':deepcopy(c.get('key_attributes',{})),
              'evidence_refs':deepcopy(c['evidence_refs']),
              'selected_for_answer':selected_for_answer}
        # 검색이 요청된 금리 기준으로 정렬한 경우에만 순위와 기준을 싣는다(화면 표의 대표 금리).
        if item['context'].get('rank_basis'):
            card['rank']=item['context']['rank']; card['rank_basis']=deepcopy(item['context']['rank_basis'])
        for k in ('official_url','application_url'):
            url=safe_public_url(c.get(k))
            if url: card[k]=url
        if original_display:
            answer_cards.append(card)
            if item['context'].get('has_application_url') and card.get('application_url'):
                policy_links.append(f"- {card['name']}: {card['application_url']}")
        cards.append(card)
    dashboard=build_dashboard(resolved,metrics)
    warnings=public_warnings([*search_limits, *advice['warnings']])
    sections = deepcopy(advice['sections'])
    if server_orders_policy_benefits(resolved):
        sections.append({'title': '같은 지급 기준의 정책 혜택 비교',
                         'body': '\n\n'.join(_policy_benefit_order(answer_cards))})
    answer_warnings = warnings
    if not resolved.items and resolved.outcomes:
        displayed_notices = {line for section in sections for line in section['body'].splitlines()}
        answer_warnings = [warning for warning in warnings if warning not in displayed_notices]
    answer='\n\n'.join([advice['summary'],*[s['title']+'\n'+s['body'] for s in sections],
                            *(['정책 신청 링크\n'+'\n'.join(dict.fromkeys(policy_links))] if policy_links else []),
                            *(['주의사항\n'+'\n'.join('- '+w for w in answer_warnings)] if answer_warnings else [])])
    response={'schema_version':'consultation.v1','advice_id':advice['advice_id'],'answer':answer,
            'summary':advice['summary'],'sections':sections,'warnings':warnings,
            'candidate_cards':cards,'product_fact_cards':product_fact_cards(resolved, sections),
            'comparisons':comparisons,'dashboard':dashboard}
    return enrich_response(state,resolved,response)
