"""Selected-template extraction metadata, derived from the existing registry.

This is an adapter, not a second registry of financial requirements. Financial
amounts, profile questions, ownership, branch IDs and task plans stay with the
existing validated context/compiler. Only catalogue meaning slots are described.
"""
from agent.supervisor.planning.tasks.info_catalog import ASPECTS, INFO
from agent.supervisor.planning.tasks.lookup_catalog import LOOKUPS

# These refinements describe existing consumers of catalogue slots, not routes.
# The shared wire contract supplies bounds and the existing runtime validates
# actual search, historical identity and scoped calculation semantics.
_SLOT_GUIDANCE = {
    'product_based_calculation': '지정 상품의 완전한 원문 이름과 명시 기관·상품 종류를 보존. 과거 추천 순번은 상품명이 아니며 금리·납입액·기간은 이 슬롯에 쓰지 않는다.',
    'product_eligibility': '본인이 가입할지 묻는 대상의 명시 상품명만. 공개 가입조건 조회와 개인 자격의 차이는 선택 단계에서 이미 확정되었다.',
    'policy_benefit_projection': '지원 효과 계산 대상인 명시 정책명과 실제 결합을 요청한 상품명만. 수혜 여부와 지원금은 추정하지 않는다.',
    'savings_capacity_planning': '사용자가 납입 범위 계산에 더하여 적금 추천을 명시한 때만 product_types에 savings. 단순 저축 여력 질문은 비운다.',
    'public_rate': '사용자가 명시한 상품 종류와 공개 금리 항목만. 시장의 현재 금리나 개인 금리는 추정하지 않는다.',
    'loan_eligibility': '명시된 대출 종류·기관 및 대상만. 한도, DSR, 승인 여부는 이 슬롯에서 산출하지 않는다.',
    'saving_recommendation': '명시된 신규 적금 탐색 조건만. 사용자 소득·납입 계획은 기존 Profile/계산 입력으로 처리한다.',
    'deposit_allocation': '명시된 예금 탐색 조건만. 비상금 및 배분 수치는 기존 Profile/계산 입력으로 처리한다.',
}


def extraction_view(template):
    """Read only selected template's existing semantics and slot instructions."""
    tid = template.id
    spec = INFO.get(tid)
    lookup = LOOKUPS.get(tid)
    agents = spec.agents if spec else (lookup.agent,) if lookup else tuple(
        a for a in template.agents if a in ASPECTS)
    # Some contextual recipes also accept a historical/current named target.
    # For generic recipes do not infer a target from the agent list alone.
    domains = list(dict.fromkeys(agents)) or list(ASPECTS)
    view = {
        'template_id': tid,
        'description': _SLOT_GUIDANCE.get(tid, '선택된 목적에 해당하는 사용자가 명시한 공개 카탈로그 정보만 추출. 요청하지 않은 검색 대상이나 필터를 만들지 않는다.'),
        'fields': {
            'targets': '실제 원문의 상품명·정책명과 명시 기관. 사용자 지정 계약 별칭이나 과거 순번은 카탈로그 이름이 아니다.',
            'product_types': '사용자가 명시한 상품 종류만(deposit/savings/loan). 단순 금융 수치 계산을 검색 의도로 확대하지 않는다.',
            'institution_name': '명시된 금융기관의 원문 이름. 추측하지 않는다.',
            'aspects': '질문에서 실제 요구한 공개 정보 항목의 등록 명칭만.',
            'requested_limit': '명시된 목록 개수 1~3 또는 0(미지정). 다른 금액·기간·순번을 개수로 해석하지 않는다.',
        },
        'catalog_domains': domains,
        'allowed_aspects': sorted({name for domain in domains for name in ASPECTS.get(domain, {})}),
        'missing': '명시되지 않은 슬롯은 빈 배열·빈 문자열·0. 확인되지 않은 정보나 실행 제어 값은 생성하지 않는다.',
    }
    if spec is not None:
        view['lookup_mode'] = spec.mode
        view['fields']['targets'] += (' 목록 검색에서는 반드시 빈 배열.' if spec.mode == 'recommendations'
                                      else ' 특정 명칭 조회·비교의 원문 대상을 보존.')
    if lookup is not None:
        view['explicit_lookup_fields'] = list(lookup.fields)
        view['description'] += ' 명시된 이름/공개 항목에 대한 고정 조회 문법은 서버가 확인한다.'
    return view
