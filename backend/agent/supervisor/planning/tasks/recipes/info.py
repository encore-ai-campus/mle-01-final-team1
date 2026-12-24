"""Simple information templates: agent and order only (see info_catalog).

Each task carries the purpose, the user's explicit conditions (named targets,
product kinds, asked aspects, count) and nothing about how to search.
"""
from agent.consultation.policy_identity import public_matches
from agent.supervisor.planning.tasks.info_catalog import ASPECTS, INFO, fact_fields

MAX_SAME_NAME = 10

_KIND_LABEL = {'deposit': '예금', 'savings': '적금', 'loan': '대출'}
_GUARD = '공개 자료만 사용하고 개인 자격·적용금리 보장 금지.'


def _slot(facts, key, default):
    row = facts.get(key)
    return row.get('value', default) if isinstance(row, dict) else default


def _target(t):
    row = {'kind': t['domain'] + '_name', 'name': t['name']}
    if t.get('institution_name'):
        row['institution_name'] = t['institution_name']
    return row


def _identified(rows):
    """One name can belong to several policies; look up every record by its ID.

    The name alone finds more than one node and the search then returns nothing.
    """
    out, shared = [], False
    for t in rows:
        ids = public_matches(t['name']) if t['domain'] == 'policy' else []
        if 1 < len(ids) <= MAX_SAME_NAME and len(ids) + len(out) <= MAX_SAME_NAME:
            out.extend({'kind': 'policy_id', 'id': pid} for pid in ids)
            shared = True
        else:
            out.append(_target(t))
    return out, shared


def _label(t):
    return ' '.join(x for x in (t.get('institution_name'), t['name']) if x)


def recipe_info(b, tid, question, facts, *_):
    targets = _slot(facts, 'info_targets', [])
    aspects = _slot(facts, 'info_aspects', [])
    kinds = _slot(facts, 'info_product_types', [])
    institution = _slot(facts, 'info_institution', '')
    limit = _slot(facts, 'info_requested_limit', None)
    asked = f" 요청 항목: {', '.join(aspects)}." if aspects else ''
    kind_text = '·'.join(_KIND_LABEL[k] for k in kinds) or '금융'
    if tid in ('product_lookup', 'policy_lookup', 'info_compare'):
        if not targets:
            b.extra['control_action'] = 'information_target_required'
            return
        for domain in INFO[tid].agents:
            rows = [t for t in targets if t['domain'] == domain]
            if not rows:
                continue
            identified, shared = _identified(rows)
            spec = {'mode': 'facts', 'targets': identified, 'planning': 'agent'}
            fields = fact_fields(domain, aspects)
            if shared:
                # The name stays on every record so each can carry its own label.
                fields = list(dict.fromkeys(['policy_name', *(fields or fact_fields(domain, ASPECTS[domain]))]))
            if fields:
                spec['fact_fields'] = fields
            names = ', '.join(_label(t) for t in rows)
            purpose = '비교할 공개 정보 조회' if tid == 'info_compare' else '공개 정보 조회'
            b.task(f'{domain}_info', domain, f'{names}의 {purpose}.{asked} {_GUARD}', spec=spec)
        if tid == 'info_compare':
            b.checks.append('조회된 공개 사실만 항목별로 비교하고 확인되지 않은 항목은 미확인으로 표시')
    else:
        domain = INFO[tid].agents[0]
        spec = {'mode': 'recommendations', 'planning': 'agent'}
        if kinds:
            spec['product_types'] = list(kinds)
        if limit:
            spec['requested_limit'] = limit
        if tid == 'institution_products':
            objective = f'{institution}의 {kind_text} 상품 목록과 주요 공개 조건 조회(기관명은 사용자 명시 조건).{asked} {_GUARD}'
        elif tid == 'product_search':
            objective = f'사용자가 말한 조건에 맞는 {kind_text} 상품 검색.{asked} {_GUARD}'
        else:
            objective = f'질문 주제에 맞는 정책 검색과 공개 신청 정보 확인.{asked} {_GUARD}'
        b.task(f'{domain}_info', domain, objective, spec=spec)
    b.checks += ['검색어와 검색 방법은 전문 Agent가 결정', '조회 실패를 조건 없음으로 바꾸지 않음', '명시하지 않은 금융계산 수행 금지']
