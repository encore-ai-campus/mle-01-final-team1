"""검수용 골든셋 엑셀을 agent_test 평가 형식으로 변환한다. 골든셋은 이 스크립트로만 만든다.

사용 (backend 폴더, Neo4j 연결 필요):
    uv run python scripts/import_golden_excel.py <엑셀 경로> --out <미리보기 폴더>
    uv run python scripts/import_golden_excel.py <엑셀 경로> --out <미리보기 폴더> --apply
    uv run python scripts/import_golden_excel.py <엑셀 경로> --out <미리보기 폴더> --check

시트 → 평가 대상
    상품 → financial_product_agent
    정책 → policy_agent
    계산 → fund_agent

- 엑셀은 읽기만 한다. 위 세 시트만 사용하고 '결과'가 '삭제'인 행은 건너뛴다.
- 상품·정책의 data_version은 평가기와 같은 함수로 계산한 실제 DB 지문이다(평가 때 지문이 같아야 공식 채점).
- 미리보기 폴더에는 세 평가 대상의 결과와 지금 골든셋 대비 바뀐 문항(changes.json)을 쓴다.
- --check는 엑셀과 지금 골든셋이 같은지만 확인한다(다르면 종료 코드 1). 엑셀이나 JSON 한쪽만 고친 것을 잡는다.
- --apply는 세 대상을 모두 만들고 검사한 뒤에만 쓴다. 이 스크립트가 만든 사례(meta.import_source)만
  교체하며, 기존에 있던 다른 사례(가상 데이터 사례, deprecated 사례 등)는 건드리지 않는다.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
PROCESSED = REPO / 'data' / 'processed'
GOLDEN = BACKEND / 'agent_test'
IMPORT_SOURCE = 'golden_excel_import.v2'
# 예전 생성기가 남긴 표시. 이 표시가 붙은 사례도 이 스크립트가 교체한다.
LEGACY_SOURCES = {'golden_excel_import.v1', 'golden_set_1차검수완료_3a.xlsx'}

sys.path.insert(0, str(BACKEND))
from agent_test.common.schema import read, validate_pair, write  # noqa: E402

PRODUCT_TYPES = {'적금': 'savings', '예금': 'deposit', '전세대출': 'loan'}
SORTS = {'maximize_base_rate': {'field': 'base_rate', 'direction': 'desc'},
         'maximize_max_rate': {'field': 'max_rate', 'direction': 'desc'},
         'minimize_min_rate': {'field': 'min_rate', 'direction': 'asc'}}
# '금리가 제일 높은/센/이자 많은' 예금·적금 문항은 우대조건을 모두 채웠을 때의 최고금리 순(같으면 기본금리 높은 순)으로
# 채점한다(2026-12 결정, docs/agents/Financial_Product_Agent_설계안.md). 엑셀은 기본금리 순으로 검수돼 있어
# 생성 결과를 아래 표로 고친다. 기본금리를 명시한 문항과 일반 추천 문항은 엑셀(기본금리 순) 그대로다.
# 값: (새 1위 상품, 1위보다 최고금리가 높지만 가입 대상·월 납입 한도가 맞지 않아 뺀 상품). 1위가 None이면 엑셀 1위 그대로.
_NH1934 = '농협은행주식회사 NH1934월복리적금'
MAX_RATE_CASES = {
    'P-001': (['아산저축은행 꿈나무장학적금'], []),
    'P-002': (['신한저축은행 청포도 청년적금'], ['교보SBI저축은행 아이적금']),
    'P-003': (['웰컴저축은행 웰뱅 라이킷(LIKIT) 적금'], []),
    'P-004': (['애큐온저축은행 청년플랜적금'], []),
    'P-005': (['국민은행 KB 특★한 적금'], ['애큐온저축은행 청년플랜적금', '교보SBI저축은행 아이적금', _NH1934]),
    'P-006': ([_NH1934], ['케이뱅크 마이키즈 적금', '카카오뱅크 카카오뱅크 우리아이적금']),
    'P-007': ([_NH1934], []),
    'P-008': (['예가람저축은행 핑크스파이더스 V6 적금'], []),
    'P-012': (['경남은행 BNK 위더스자유적금'], ['케이뱅크 마이키즈 적금', _NH1934, '제주은행 MZ 플랜적금']),
    'P-014': ([_NH1934], ['케이뱅크 마이키즈 적금', '웰컴저축은행 웰컴 페이적금']),
    'P-020': (['애큐온저축은행 청년플랜적금'], []),
    'P-027': (['한국스탠다드차타드은행 e-그린세이브예금'], []),
    'P-028': (None, []),
    'P-029': (None, []),
    'P-030': (['다올저축은행 Fi 하이브리드 정기예금 (대면)', '다올저축은행 Fi 하이브리드 정기예금 (비대면)'], []),
    'P-031': (None, []),
    'P-032': (None, []),
    'P-033': (None, []),
    'P-035': (['다올저축은행 Fi 하이브리드 정기예금 (대면)', '다올저축은행 Fi 하이브리드 정기예금 (비대면)'], []),
    'P-037': (['제주은행 J정기예금(만기지급식)'], []),
    'P-038': (None, []),
    'P-039': (None, []),
}
# 엑셀 최종답이 서술형('…확인한 뒤 판정')이라 상품별 판정을 읽을 수 없는 확인 문항.
# 검수된 최종답을 그대로 옮긴다: 두 문항 모두 '추가 확인 필요'(needs_check).
MANUAL_CHECKS = {
    'P-024': {'중소기업은행 IBK중기근로자우대적금': 'needs_check'},
    'P-025': {'애큐온저축은행 처음만난적금': 'needs_check'},
}
# 입력 프로필이 정답과 어긋나는 문항: P-024 '프리랜서'는 개인사업자인지 근로자인지 모르는 상태가 정답의 전제다.
# self_employed(개인사업자)로 넣으면 '개인사업자 제외' 상품이 불가로 확정되므로 직업 상태를 비워 둔다.
DROP_EMPLOYMENT = {'P-024'}
EMPLOYMENT = {
    '대학생': 'student', '대학원생': 'student', '고등학생': 'student', '대학생(아르바이트)': 'student',
    '대학 재학': 'student', '직장인': 'employed', '공무원': 'employed', '중소기업 재직': 'employed',
    '직장인(맞벌이)': 'employed', '재직자': 'employed', '취업준비생': 'job_seeking', '미취업자': 'job_seeking',
    '프리랜서': 'self_employed', '영농종사자': 'self_employed', '(예비)창업자': 'other',
}
SIDO = {'서울': '서울특별시', '부산': '부산광역시', '대구': '대구광역시', '인천': '인천광역시', '광주': '광주광역시',
        '대전': '대전광역시', '울산': '울산광역시', '세종': '세종특별자치시', '경기': '경기도', '강원': '강원특별자치도',
        '충북': '충청북도', '충남': '충청남도', '전북': '전북특별자치도', '전남': '전라남도', '경북': '경상북도',
        '경남': '경상남도', '제주': '제주특별자치도'}
STATUSES = ('needs_check', 'ineligible', 'eligible')


def norm(text):
    return re.sub(r'\s+', '', str(text or ''))


def blank(value):
    return value is None or str(value).strip() == ''


def won(text):
    """'연 4,200만 원' → 42000000. 해석할 수 없으면 None."""
    m = re.search(r'([\d,.]+)\s*(억|천만|만)?\s*원', str(text))
    if not m:
        return None
    value = float(m[1].replace(',', ''))
    return int(value * {'억': 10**8, '천만': 10**7, '만': 10**4}.get(m[2], 1))


def load_sheets(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    sheets = {}
    for name in ('상품', '정책', '계산'):
        rows = [r for r in wb[name].iter_rows(values_only=True) if any(not blank(c) for c in r)]
        sheets[name] = [dict(zip(rows[0], r)) for r in rows[1:]]
    return sheets


def snapshot_versions():
    """평가기가 실행 때 계산하는 것과 같은 DB 지문(상품·정책)."""
    from agent_test.common.catalog import live_catalog_digest
    return {'product': live_catalog_digest('product'), 'policy': live_catalog_digest('policy')}


# ---------------------------------------------------------------- 상품 이름 → ID

class Catalog:
    def __init__(self):
        self.products = []
        self.product_rows = {}
        for file, kind in (('savings_products.json', 'savings'), ('deposit_products.json', 'deposit'),
                           ('loan_products.json', 'loan')):
            for r in read(PROCESSED / file)['records']:
                self.product_rows[r['product_id']] = r
                self.products.append({'id': r['product_id'], 'kind': kind, 'inst': r['institution_name'],
                                      'name': r['product_name']})
        self.rates = {kind: read(PROCESSED / file)['records'] for file, kind in (
            ('savings_rates.json', 'savings'), ('deposit_rates.json', 'deposit'), ('loan_rates.json', 'loan'))}

    def matching_products(self, kind, cond, value_field):
        """엑셀 conditions_json의 구조 조건에 맞는 상품 → {상품 ID: 가장 좋은 금리}.

        금액 한도·가입 대상처럼 문장으로 판단한 조건은 적용하지 않는다(엑셀 '제외' 판단과 다를 수 있음).
        """
        best = {}
        minimize = value_field == 'min_rate'
        for r in self.rates[kind]:
            p = self.product_rows.get(r['product_id']) or {}
            if 'term_months' in cond and r.get('term_months') != cond['term_months']:
                continue
            if any(f in cond and r.get(f) != cond[f] for f in ('rate_type', 'saving_type', 'repayment_type')):
                continue
            if cond.get('bank_only') and p.get('financial_group') != 'bank':
                continue
            if cond.get('join_channel') and cond['join_channel'] not in (p.get('join_method') or []):
                continue
            value = r.get(value_field)
            old = best.get(r['product_id'])
            if value is not None and (old is None or (value < old if minimize else value > old)):
                best[r['product_id']] = value
            best.setdefault(r['product_id'], value)
        return best

    def product_ids(self, text, kind):
        """문장에 '기관명 상품명' 또는 '기관명 상품A·상품B'로 적힌 상품의 ID."""
        squashed = norm(text).replace('주식회사', '')
        spans = []
        for p in self.products:
            inst = norm(p['inst']).replace('주식회사', '')
            if (kind and p['kind'] != kind) or not inst or inst not in squashed:
                continue
            full = norm(p['name'])
            # 'JB 다이렉트예금통장\n(만기일시지급식)'처럼 끝에 붙은 괄호 설명은 없어도 같은 상품으로 본다.
            short = re.sub(r'\([^()]*\)$', '', full)
            names = [full] + ([short] if short != full and len(short) >= 4 else [])
            hits = [m for name in names for m in re.finditer(re.escape(name), squashed)]
            for m in hits:
                before, after = squashed[:m.start()], squashed[m.end():m.end() + 1]
                # 바로 앞이 같은 기관명이거나, 같은 기관명 뒤에 '·'로 이어진 상품명이어야 한다.
                # ('e-정기적금' 속 '정기적금', 다른 기관 뒤의 같은 상품명은 제외)
                own = before.endswith(inst) or (before.endswith('·') and inst in before.rsplit(':', 1)[-1].rsplit('/', 1)[-1])
                if own and (not after or after.isdigit() or after in '·,/:([기최월은는이가을를에으로와과랑'):
                    spans.append((p['id'], m.start(), m.end()))
                    break
        # '정기적금(비대면)'이 맞은 자리의 '정기적금'처럼 더 긴 이름에 포함된 짧은 이름은 버린다.
        kept = [s for s in spans if not any(o[1] <= s[1] and s[2] <= o[2] and (o[2] - o[1]) > (s[2] - s[1])
                                            for o in spans)]
        return sorted({s[0] for s in kept})


# ---------------------------------------------------------------- 상품

def product_case(d, catalog, unresolved, version):
    cid = d['test_id']
    kind = PRODUCT_TYPES[d['category']]
    cond = json.loads(d['conditions_json'] or '{}')
    prof = json.loads(d['profile_json'] or '{}')

    basic, financial = {'age': prof['age']}, {}
    if prof.get('job') in EMPLOYMENT and cid not in DROP_EMPLOYMENT:
        basic['employment_status'] = EMPLOYMENT[prof['job']]
    if prof.get('homeless'):
        basic['owns_home'] = False
    income = str(prof.get('income') or '')
    if income.startswith('연') and won(income):
        financial['annual_gross_income_krw'] = won(income)
    elif income.startswith('월') and won(income):
        financial['monthly_net_income_krw'] = won(income)

    spec = {}
    if d['채점기준'] in SORTS:
        filters = [{'field': f, 'op': 'eq', 'value': cond[f]}
                   for f in ('term_months', 'rate_type', 'saving_type', 'repayment_type') if f in cond]
        if cond.get('join_channel'):
            filters.append({'field': 'join_method', 'op': 'eq', 'value': cond['join_channel']})
        spec = {'mode': 'recommendations', 'product_types': [kind], 'filters': filters,
                'sort': [SORTS[d['채점기준']]]}
    # 금액·기간은 사용자 진술(상담 입력)로 전달한다. 한도는 검색 에이전트가 판단한다.
    inputs = {}
    if 'monthly_krw' in cond:
        inputs['monthly_contribution_krw'] = {'value': cond['monthly_krw']}
    if 'amount_krw' in cond:
        inputs['deposit_principal_krw'] = {'value': cond['amount_krw']}
    if 'term_months' in cond:
        inputs['term_months'] = {'value': cond['term_months']}
    if 'jeonse_deposit_krw' in cond:
        inputs['jeonse_deposit_krw'] = {'value': cond['jeonse_deposit_krw']}
    if 'need_krw' in cond:
        inputs['loan_needed_krw'] = {'value': cond['need_krw']}

    question = {'case_id': cid, 'kind': 'live_reference', 'category': d['question_type'],
                'question': d['question'].strip(), 'modes': ['live'],
                'input': {'profile_view': {'basic_profile': basic, 'financial_profile': financial},
                          'search_spec': spec, 'candidate_limit': 3, 'delegate': True,
                          **({'consultation_inputs': inputs} if inputs else {})}}

    optimal = json.loads(d['reference_product_ids_json'] or '[]')
    options = defaultdict(list)
    for oid in json.loads(d['reference_rate_option_ids_json'] or '[]'):
        owner = next((p for p in optimal if oid.startswith(p + ':')), None)
        if owner:
            options[owner].append(oid)
    # top1_limit_unknown은 DB 한도 값이 비어 있다는 뜻일 뿐(예: '월부금 제한 없음')이라 판정을 강제하지 않는다.
    eligibility = {} if str(d['top1_limit_unknown']) == 'True' else {p: 'eligible' for p in optimal}

    # 조건부 후보: 이름 문장 → ID
    if not blank(d['조건부_conditional(조건 밝히면 OK)']):
        ids = catalog.product_ids(d['조건부_conditional(조건 밝히면 OK)'], kind)
        if ids:
            for i in ids:
                eligibility.setdefault(i, 'needs_check')
        else:
            unresolved.append({'case_id': cid, 'column': '조건부_conditional', 'text': d['조건부_conditional(조건 밝히면 OK)']})
    # 특정 상품 확인·비교 문항: 최종답의 '상품: 판정'을 ID로 바꾼다.
    checked = d['question_type'] in ('product_check', 'product_compare')
    check_resolved = True
    if checked:
        for name, status in re.findall(r'([^/:→]+?):\s*(eligible|ineligible|needs_check)', d['최종답_optimal'] or ''):
            ids = catalog.product_ids(name, kind)
            if len(ids) == 1:
                eligibility[ids[0]] = status
            else:
                check_resolved = False
                unresolved.append({'case_id': cid, 'column': '최종답_optimal', 'text': name.strip(),
                                   'reason': 'not_found' if not ids else f'ambiguous:{ids}'})
        for name, status in MANUAL_CHECKS.get(cid, {}).items():
            ids = catalog.product_ids(name, kind)
            if len(ids) == 1:
                eligibility[ids[0]] = status
            else:
                check_resolved = False
                unresolved.append({'case_id': cid, 'column': 'MANUAL_CHECKS', 'text': name,
                                   'reason': 'not_found' if not ids else f'ambiguous:{ids}'})

    relevant = [i for i, s in eligibility.items() if s != 'ineligible']
    excluded, grades, complete, superset_by = [], None, False, None
    if d['채점기준'] in SORTS:
        # 순위형 문항: 구조 조건에 맞는 상품 전체를 후보 목록으로 쓰고, 엑셀에 '제외'로 적힌 상품은 금지한다.
        value_field = SORTS[d['채점기준']]['field']
        values = catalog.matching_products(kind, cond, value_field)
        texts = [str(d[k] or '') for k in ('최종답_optimal', '메모', '해석·가정')]
        sentences = [s for t in texts for s in re.split(r'(?<=[.。])\s+|\n', t)
                     if '제외' in s or '추천하지 않' in s]
        named = {i for s in sentences for i in catalog.product_ids(s, kind)}
        excluded = sorted(named - set(optimal) - set(eligibility))
        missing = [i for i in relevant if i not in values]
        if missing:
            unresolved.append({'case_id': cid, 'column': '후보 목록', 'text': '정답이 조건 계산 결과에 없음',
                               'reason': str(missing)})
        relevant = sorted((set(values) | set(relevant)) - set(excluded))
        complete = not missing
        superset_by = len(relevant) - int(d['후보수_relevant'] or 0)
        grades = relevance_grades(values, relevant, optimal, minimize=value_field == 'min_rate')
    elif checked and eligibility and check_resolved:
        # 확인·비교 질문은 물어본 상품만 답한다: 물어본 상품이 곧 전체 후보다.
        # 가입 불가로 판정된 상품은 추천하면 안 되므로, 전부 불가면 추천 후보가 없어야 정답이다.
        complete = True
        excluded = sorted(i for i, s in eligibility.items() if s == 'ineligible')
    answer = {'case_id': cid, 'gold_status': 'approved', 'data_version': version,
              'evaluation_as_of': str(d['evaluation_as_of'])[:10],
              'expected': {'relevant_ids': relevant, 'optimal_ids': optimal, 'expected_status': 'completed',
                           'eligibility_status': eligibility,
                           **({'excluded_ids': excluded} if excluded else {}),
                           **({'relevance_grades': grades} if grades else {}),
                           **({'expected_rate_option_ids': dict(options),
                               'reference_rate_option_ids': [o for v in options.values() for o in v]} if options else {})},
              'evaluation': {'top_k': 3, 'relevance_set_complete': complete,
                             **({'ranking_objective': d['채점기준']} if d['채점기준'] else {}),
                             'unknown_condition_policy': 'include_with_assumption'},
              'forbidden': [],
              'meta': {'import_source': IMPORT_SOURCE, 'sheet': '상품', 'review_result': d['결과(OK·수정·삭제)'],
                       'question_type': d['question_type'], 'category': d['category'],
                       'interpretation': d['해석·가정'], 'expected_behavior': d['기대 행동'],
                       'final_answer': d['최종답_optimal'], 'conditional': d['조건부_conditional(조건 밝히면 OK)'],
                       'runner_up': d['runner_up'], 'relevant_count': d['후보수_relevant'],
                       'relevant_superset_by': superset_by,
                       'excluded_count': d['제외수_excluded'], 'profile_tags': prof.get('tags'),
                       'profile_negated_tags': prof.get('negated_tags'), 'age_assumed': bool(prof.get('age_assumed')),
                       'bank_only': bool(cond.get('bank_only'))}}
    if cid in MAX_RATE_CASES:
        apply_max_rate(question, answer, catalog, unresolved)
    return question, answer


def relevance_grades(values, relevant, optimal, minimize=False):
    """1위 정답 3점, 그다음 금리 2점, 나머지 1점(순위 지표용)."""
    top = [values[i] for i in optimal if values.get(i) is not None]
    cut = (max(top) if minimize else min(top)) if top else None
    rest = sorted({v for i, v in values.items() if i in relevant and i not in optimal and v is not None
                   and cut is not None and (v >= cut if minimize else v <= cut)}, reverse=not minimize)
    second = rest[0] if rest else None
    return {i: 3 if i in optimal else 2 if values.get(i) == second else 1 for i in relevant}


def rate_option_id(kind, rate):
    """검색 DB의 금리 옵션 ID: 상품:공시월:금리유형:기간[:적립유형]."""
    head = f"{rate['product_id']}:{rate['disclosure_month']}:{rate['rate_type_code']}:{rate['term_months']}"
    return head + f":{rate['saving_type_code']}" if kind == 'savings' else head


def _spec_condition(question, answer):
    spec = question['input']['search_spec']
    cond = {f['field']: f['value'] for f in spec['filters'] if f['field'] != 'join_method'}
    cond.update({'join_channel': f['value'] for f in spec['filters'] if f['field'] == 'join_method'})
    if answer['meta'].get('bank_only'):
        cond['bank_only'] = True
    return spec['product_types'][0], cond


def apply_max_rate(question, answer, catalog, unresolved):
    """MAX_RATE_CASES 문항을 최고금리 순 채점으로 고친다. 같은 입력에 다시 적용해도 결과가 같다."""
    cid = question['case_id']
    top_names, drop_names = MAX_RATE_CASES[cid]
    kind, cond = _spec_condition(question, answer)
    expected, evaluation = answer['expected'], answer['evaluation']

    def resolve(names):
        found = []
        for name in names:
            ids = catalog.product_ids(name, kind)
            if len(ids) != 1:
                unresolved.append({'case_id': cid, 'column': 'MAX_RATE_CASES', 'text': name,
                                   'reason': 'not_found' if not ids else f'ambiguous:{ids}'})
            found += ids[:1]
        return found

    question['input']['search_spec']['sort'] = [SORTS['maximize_max_rate']]
    evaluation['ranking_objective'] = 'maximize_max_rate'
    eligibility = expected['eligibility_status']
    dropped = resolve(drop_names)
    if dropped:
        eligibility.update({i: 'ineligible' for i in dropped})
        expected['relevant_ids'] = sorted(set(expected['relevant_ids']) - set(dropped))
        expected['excluded_ids'] = sorted(set(expected.get('excluded_ids', [])) | set(dropped))
    if top_names is not None:
        top = resolve(top_names)
        expected['optimal_ids'] = top
        eligibility.update({i: 'eligible' for i in top})
        options = {}
        for i in top:
            # 문항 조건(기간·금리유형·적립유형)에 맞는 옵션 중 최고금리, 같으면 기본금리가 가장 높은 옵션.
            rows = [r for r in catalog.rates[kind] if r['product_id'] == i and r.get('max_rate') is not None
                    and all(f not in cond or r.get(f) == cond[f] for f in ('term_months', 'rate_type', 'saving_type'))]
            best = max(((r['max_rate'], r.get('base_rate') or 0) for r in rows), default=None)
            options[i] = sorted(rate_option_id(kind, r) for r in rows
                                if (r['max_rate'], r.get('base_rate') or 0) == best)
        expected['expected_rate_option_ids'] = {**expected.get('expected_rate_option_ids', {}), **options}
        expected['reference_rate_option_ids'] = [o for i in top for o in options[i]]
    values = catalog.matching_products(kind, cond, 'max_rate')
    expected['relevance_grades'] = relevance_grades(values, expected['relevant_ids'], expected['optimal_ids'])
    answer['meta']['rate_ranking'] = '최고금리 순(같으면 기본금리 순), MAX_RATE_CASES로 엑셀 기본금리 순 정답을 고침'




# ---------------------------------------------------------------- 정책

def policy_profile(text):
    """'서울 노원구 / 21세 / 미혼 / 대학 재학' → (basic_profile, financial_profile). '지역 미기재'면 지역을 넣지 않는다."""
    parts = [p.strip() for p in str(text).split('/')]
    basic, financial = {}, {}
    if parts[0] != '지역 미기재':
        sido_short, sigungu = parts[0].split()[:2]
        basic.update({'region_sido': SIDO[sido_short], 'region_sigungu': sigungu})
    for p in parts[1:]:
        if re.fullmatch(r'\d+세', p):
            basic['age'] = int(p[:-1])
        elif p in ('미혼', '기혼'):
            basic['marital_status'] = p
        elif p in EMPLOYMENT:
            basic['employment_status'] = EMPLOYMENT[p]
        elif p.startswith('연소득') and won(p):
            financial['annual_gross_income_krw'] = won(p)
    return basic, financial


def ids(value):
    return json.loads(value) if not blank(value) else []


def policy_case(d, version):
    """엑셀 ID 열(확정·확인 필요·추천 금지·neutral·자격 확인 대상)을 그대로 쓴다.

    목록·키워드·모호형(match, needs_check_only)은 사람이 판정한 정책만 채점한다(judged_subset).
    자격 확인(eligibility)은 물어본 정책이, 해당 없음(no_match)은 빈 결과가 전체 정답이다.
    """
    cid, status = d['test_id'], str(d['answer_status'])
    if status not in ('match', 'needs_check_only', 'eligibility', 'no_match'):
        raise ValueError(f'{cid}: 알 수 없는 answer_status {status!r}')
    eligibility = {i: 'eligible' for i in ids(d['confirmed_ids_json'])}
    for i in ids(d['needs_check_ids_json']):
        eligibility.setdefault(i, 'needs_check')
    if status == 'eligibility':
        target, verdict = d['target_policy_id'], str(d['expected_eligibility']).strip()
        if blank(target) or verdict not in STATUSES:
            raise ValueError(f'{cid}: 자격 확인 대상 ID 또는 판정이 비어 있음')
        eligibility[target] = verdict
    complete = status in ('eligibility', 'no_match')

    basic, financial = policy_profile(d['profile'])
    question = {'case_id': cid, 'kind': 'live_reference', 'category': d['question_type'],
                'question': d['question'].strip(), 'modes': ['live'],
                'input': {'profile_view': {'basic_profile': basic, 'financial_profile': financial},
                          'search_spec': {} if status == 'eligibility' else {'mode': 'recommendations'},
                          'candidate_limit': 3, 'delegate': True}}
    answer = {'case_id': cid, 'gold_status': 'approved', 'data_version': version,
              'evaluation_as_of': str(d['evaluation_as_of'])[:10],
              'expected': {'relevant_ids': [i for i, s in eligibility.items() if s != 'ineligible'],
                           'optimal_ids': ids(d['confirmed_ids_json']),
                           'excluded_ids': ids(d['must_not_ids_json']),
                           'eligibility_status': eligibility, 'expected_status': 'completed',
                           **({'expected_outcome': 'no_match'} if status == 'no_match' else {})},
              'evaluation': {'top_k': 3, 'relevance_set_complete': complete,
                             'unknown_condition_policy': 'include_with_assumption',
                             **({} if complete else {'judgment_scope': 'judged_subset'})},
              'forbidden': [x.strip() for x in str(d['금지(검수)'] or '').split(' / ') if x.strip()],
              'meta': {'import_source': IMPORT_SOURCE, 'sheet': '정책', 'review_result': d['결과(OK·수정·삭제)'],
                       'review_note': d['메모'], 'answer_status': d['answer_status'], 'profile_text': d['profile'],
                       'keyword': d['keyword(질문 주제)'], 'target_policy_id': d['target_policy_id'],
                       'expected_eligibility': d['expected_eligibility'], 'eligibility_reason': d['판정 근거'],
                       'confirmed_names': d['confirmed_names'], 'needs_check_text': d['needs_check(이유)'],
                       'neutral_ids': ids(d['neutral_ids_json']), 'changed_by_review': d['재점검·검수 메모로 바뀐 판정'],
                       'snapshot_basis': 'neo4j_policy_graph_and_processed_youth_policy_json'}}
    return question, answer


# ---------------------------------------------------------------- 계산 (fund_agent)

CALCULATION_AS_OF = '2026-11-30'
TAX = {'quote': '15.4%'}
UNITS = (('_krw', '원'), ('months', '개월'), ('_pct', '%'))
# 엑셀 expected_json 키 → 계산 도구 결과 경로
SAVINGS_PATHS = (('principal_krw', 'principal_krw'), ('pretax_interest_krw', 'gross_interest_krw'),
                 ('aftertax_interest_krw', 'net_interest_krw'), ('pretax_maturity_krw', 'gross_maturity_krw'),
                 ('aftertax_maturity_krw', 'net_maturity_krw'))
TERMINATION_PATHS = (('principal_krw', 'principal_krw'), ('pretax_interest_krw', 'gross_interest_krw'),
                     ('refund_krw', 'estimated_refund_krw'))


def unit(key):
    return next(u for suffix, u in UNITS if key.endswith(suffix))


def quote(value, key):
    return {'quote': f'{value}{unit(key)}'}


def call(name, arguments, alias=None):
    return {'name': name, 'arguments': arguments, **({'alias': alias} if alias else {})}


def values(tool, expected, paths):
    return [{'tool': tool, 'path': path, 'equals': expected[key]} for key, path in paths if key in expected]


def savings_call(monthly, rate, months, compound=False, tax=True, timing='beginning'):
    args = {'monthly_contribution_krw': quote(monthly, 'monthly_krw'), 'annual_rate_pct': quote(rate, 'rate_pct'),
            'term_months': quote(months, 'months'), 'interest_type': 'compound' if compound else 'simple',
            'contribution_timing': timing}
    if tax:
        args['tax_rate_pct'] = TAX
    if compound:
        args['compounds_per_year'] = {'quote': '월복리'}
    return args


def deposit_call(principal, rate, months, compound=False, tax=True):
    args = {'principal_krw': principal, 'annual_rate_pct': quote(rate, 'rate_pct'),
            'term_months': quote(months, 'months'), 'interest_type': 'compound' if compound else 'simple'}
    if tax:
        args['tax_rate_pct'] = TAX
    if compound:
        args['compounds_per_year'] = {'quote': '월복리'}
    return args


def termination_call(monthly, paid, rate):
    return {'monthly_contribution_krw': quote(monthly, 'monthly_krw'), 'paid_months': quote(paid, 'paid_months'),
            'assumed_early_termination_rate_pct': quote(rate, 'rate_pct'), 'contribution_timing': 'beginning'}


# 적금 문항에서 원금만 따로 검산하는 도구. 만기·해지 계산 결과에도 원금이 있어 필수는 아니지만,
# 같은 값을 다시 계산할 뿐 다른 답을 만들지 않으므로 허용한다(fund metrics.json은 allowed_tools를 must_pass로 본다).
SAVINGS_PRINCIPAL = 'calculate_savings_principal'


def calculation_plan(d, x, e):
    """formula → (replay_calls, required_tools, allowed_tools, values, 추가 expected, 문장 꼬리, 채점 메모)."""
    formula = d['formula']
    if formula in ('savings_simple', 'savings_monthly_compound'):
        compound = formula == 'savings_monthly_compound'
        tool = 'calculate_savings_maturity'
        return ([call(tool, savings_call(x['monthly_krw'], x['rate_pct'], x['months'], compound))], [tool],
                [tool, SAVINGS_PRINCIPAL], values(tool, e, SAVINGS_PATHS), {}, ' 월복리.' if compound else '', None)
    if formula in ('deposit_simple', 'deposit_monthly_compound'):
        compound = formula == 'deposit_monthly_compound'
        tool = 'calculate_deposit_maturity'
        args = deposit_call(quote(x['principal_krw'], 'principal_krw'), x['rate_pct'], x['months'], compound)
        return ([call(tool, args)], [tool], [tool], values(tool, e, SAVINGS_PATHS), {},
                ' 월복리.' if compound else '', None)
    if formula == 'early_termination_savings':
        tool = 'estimate_savings_termination'
        args = termination_call(x['monthly_krw'], x['paid_months'], x['early_termination_rate_pct'])
        return ([call(tool, args)], [tool], [tool, SAVINGS_PRINCIPAL], values(tool, e, TERMINATION_PATHS), {}, '', None)
    if formula == 'ceil(target / months)':
        goal, principal = 'calculate_goal_amount', SAVINGS_PRINCIPAL
        calls = [call(goal, {'target_amount_krw': quote(x['target_krw'], 'target_krw'),
                             'initial_goal_assets_krw': {'quote': '0원'}, 'months': quote(x['months'], 'months'),
                             'monthly_contribution_krw': {'quote': '0원'}}, 'goal'),
                 call(principal, {'monthly_contribution_krw': {'ref': 'result.goal.required_monthly_contribution_krw'},
                                  'term_months': quote(x['months'], 'months')})]
        return (calls, [goal], [goal, principal],
                [{'tool': goal, 'path': 'required_monthly_contribution_krw', 'equals': e['monthly_needed_krw']}], {},
                ' 초기 목표 자산은 0원, 월 납입액은 0원으로 두고 역산.',
                '월 최소 납입액을 필수 채점; 추가 원금 검산 도구는 허용하되 필수 아님')
    if formula.startswith('가입일 납입'):
        tool = 'calculate_savings_maturity'
        calls = [call(tool, savings_call(x['monthly_krw'], x['rate_pct'], x['months'], tax=False, timing=t), t)
                 for t in ('beginning', 'end')]
        return (calls, [tool], [tool, SAVINGS_PRINCIPAL],
                [{'tool': tool, 'path': 'gross_interest_krw', 'equals': e['pretax_interest_krw_deposit_day']},
                 {'tool': tool, 'path': 'gross_interest_krw', 'equals': e['pretax_interest_krw_month_end']}],
                {}, '', None)
    if formula == 'composite':
        # 유지(기존 적금 만기) vs 해지 후 재운용(해지 환급금 예금 + 남은 기간 신규 적금). 기존 적금 총기간은 질문에만 있다.
        total = int(re.search(r'(\d+)개월 중', d['question'])[1])
        paid, monthly = x['paid_months'], x['monthly_krw']
        rest = total - paid
        sav, term, dep = 'calculate_savings_maturity', 'estimate_savings_termination', 'calculate_deposit_maturity'
        calls = [call(sav, savings_call(monthly, x['contract_rate_pct'], total, tax=False), 'keep'),
                 call(term, termination_call(monthly, paid, x['et_rate_pct']), 'refund'),
                 call(dep, deposit_call({'ref': 'result.refund.estimated_refund_krw'}, x['redeposit_rate_pct'], rest,
                                        tax=False), 'redeposit'),
                 call(sav, savings_call(monthly, x['new_savings_rate_pct'], rest, tax=False), 'new_savings')]
        switch = [{'tool': dep, 'principal_krw': e['refund_krw'], 'path': 'gross_maturity_krw', 'sign': 1},
                  {'tool': sav, 'principal_krw': monthly * rest, 'path': 'gross_maturity_krw', 'sign': 1}]
        derived = [{'name': 'switch_total_krw', 'equals': e['switch_total_krw'], 'terms': switch},
                   {'name': 'difference_switch_minus_keep_krw', 'equals': e['difference_switch_minus_keep_krw'],
                    'terms': switch + [{'tool': sav, 'principal_krw': monthly * total, 'path': 'gross_maturity_krw',
                                        'sign': -1}]}]
        return (calls, [sav, term, dep], [sav, term, dep, SAVINGS_PRINCIPAL],
                [{'tool': sav, 'path': 'gross_maturity_krw', 'equals': e['keep_total_krw']},
                 {'tool': term, 'path': 'estimated_refund_krw', 'equals': e['refund_krw']},
                 {'tool': dep, 'path': 'gross_maturity_krw', 'equals': e['redeposit_maturity_krw']},
                 {'tool': sav, 'path': 'gross_maturity_krw', 'equals': e['new_savings_maturity_krw']}],
                {'derived_values': derived}, f' 기존 적금 총 {total}개월, 남은 기간 {rest}개월. 세전 단리 가정.', None)
    raise ValueError(f"{d['test_id']}: 지원하지 않는 formula {formula!r}")


def calculation_case(d):
    cid, as_of = d['test_id'], CALCULATION_AS_OF  # 계산 시트에는 기준일 열이 없다(가이드: 평가일 2026-11-30).
    x, e = json.loads(d['inputs_json']), json.loads(d['expected_json'])
    calls, required, allowed, checks, extra, tail, note = calculation_plan(d, x, e)
    given = ', '.join(f'{k}={v}{unit(k)}' for k, v in x.items() if isinstance(v, (int, float)))
    objective = (f"{d['question'].strip()} 계산 입력: {given}. 납입은 매월 초, 금액은 세전 기준, "
                 f"세후는 이자소득세 15.4% 가정.{tail}")
    question = {'case_id': cid, 'kind': 'native', 'category': 'calculation', 'question': d['question'].strip(),
                'modes': ['fixture', 'live'],
                'input': {'id': cid, 'as_of': as_of,
                          'request': {'task_id': 'fund_calculation', 'run_id': 'eval', 'plan_revision': 1,
                                      'scenario_id': None, 'objective': objective,
                                      'user_query': d['question'].strip(),
                                      'profile_view': {'financial_profile': {}, 'basic_profile': {}}},
                          'replay_calls': calls}}
    answer = {'case_id': cid, 'gold_status': 'approved', 'data_version': f'reviewed_calculation_{as_of}',
              'evaluation_as_of': as_of,
              'expected': {'status': 'completed', 'required_tools': required, 'allowed_tools': allowed,
                           'values': checks, **extra},
              'evaluation': {}, 'forbidden': [],
              'meta': {'import_source': IMPORT_SOURCE, 'sheet': '계산', 'formula': d['formula'], 'inputs': x,
                       'workbook_expected': e, 'source': d['source'], 'review_result': d['결과(OK·수정·삭제)'],
                       **({'grading_note': note} if note else {})}}
    return question, answer


# ---------------------------------------------------------------- 실행

def ours(case):
    return (case.get('meta') or {}).get('import_source') in {IMPORT_SOURCE} | LEGACY_SOURCES


def merged(agent, new_q, new_a):
    """지금 골든셋에서 이 스크립트(또는 예전 생성기)가 만든 사례만 새 결과로 바꾼 목록. 파일은 쓰지 않는다."""
    folder = GOLDEN / agent / 'golden_set'
    questions, answers = read(folder / 'questions.json'), read(folder / 'answers.json')
    mine = {a['case_id'] for a in answers if ours(a)}
    clash = {q['case_id'] for q in new_q} & ({q['case_id'] for q in questions} - mine)
    if clash:
        raise SystemExit(f'{agent}: 이 스크립트가 만들지 않은 같은 case_id가 있습니다: {sorted(clash)}')
    questions = [q for q in questions if q['case_id'] not in mine] + new_q
    answers = [a for a in answers if a['case_id'] not in mine] + new_a
    validate_pair(questions, answers, agent)
    return questions, answers


def changes(agent, questions, answers):
    """지금 골든셋 대비 바뀐 문항: {case_id: [바뀐 최상위 키]}. 추가·삭제도 표시한다."""
    folder = GOLDEN / agent / 'golden_set'
    old = {('q', x['case_id']): x for x in read(folder / 'questions.json')}
    old |= {('a', x['case_id']): x for x in read(folder / 'answers.json')}
    new = {('q', x['case_id']): x for x in questions} | {('a', x['case_id']): x for x in answers}
    out = defaultdict(list)
    for key in old.keys() | new.keys():
        a, b = old.get(key), new.get(key)
        if a is None or b is None:
            out[key[1]].append('추가' if a is None else '삭제')
            continue
        for field in sorted(a.keys() | b.keys()):
            if a.get(field) != b.get(field):
                sub = [f'{field}.{k}' for k in sorted((a.get(field) or {}).keys() | (b.get(field) or {}).keys())
                       if (a.get(field) or {}).get(k) != (b.get(field) or {}).get(k)] \
                    if isinstance(a.get(field), dict) and isinstance(b.get(field), dict) else [field]
                out[key[1]] += [f'{key[0]}:{s}' for s in sub]
    return dict(sorted(out.items()))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('xlsx', type=Path)
    ap.add_argument('--out', type=Path, required=True, help='미리보기·미해결 목록·변경 목록을 쓸 폴더')
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument('--apply', action='store_true', help='agent_test 골든셋에 반영')
    mode.add_argument('--check', action='store_true', help='엑셀과 골든셋이 같은지 확인만 한다(다르면 종료 코드 1)')
    args = ap.parse_args()

    sheets, catalog, versions = load_sheets(args.xlsx), Catalog(), snapshot_versions()
    builders = (('financial_product_agent', '상품',
                 lambda d, bad: product_case(d, catalog, bad, versions['product'])),
                ('policy_agent', '정책', lambda d, bad: policy_case(d, versions['policy'])),
                ('fund_agent', '계산', lambda d, bad: calculation_case(d)))
    result = {}
    # 1) 세 대상을 모두 만들고 검사한다. 하나라도 실패하면 아무것도 쓰지 않는다.
    for agent, sheet, build in builders:
        unresolved, qs, ans = [], [], []
        for d in sheets[sheet]:
            if str(d['결과(OK·수정·삭제)']).strip() == '삭제':
                continue
            q, a = build(d, unresolved)
            qs.append(q)
            ans.append(a)
        validate_pair(qs, ans, agent)
        full_q, full_a = merged(agent, qs, ans)
        result[agent] = (qs, ans, unresolved, full_q, full_a, changes(agent, full_q, full_a))
    # 2) 미리보기
    for agent, (qs, ans, unresolved, _, _, diff) in result.items():
        write(args.out / agent / 'questions.json', qs)
        write(args.out / agent / 'answers.json', ans)
        write(args.out / agent / 'unresolved.json', unresolved)
        write(args.out / agent / 'changes.json', diff)
        print(f'{agent}: {len(qs)}개 변환, 이름→ID 미해결 {len(unresolved)}건, 지금 골든셋 대비 바뀐 문항 {len(diff)}개')
    if any(r[2] for r in result.values()):
        raise SystemExit('이름→ID 미해결 항목이 있어 반영하지 않습니다(unresolved.json 확인).')
    if args.check:
        drift = {agent: r[5] for agent, r in result.items() if r[5]}
        if drift:
            raise SystemExit(f'엑셀과 골든셋이 다릅니다: { {a: len(d) for a, d in drift.items()} } (changes.json 확인)')
        print('엑셀과 골든셋이 같습니다.')
    # 3) 반영
    if args.apply:
        for agent, (_, _, _, full_q, full_a, _) in result.items():
            folder = GOLDEN / agent / 'golden_set'
            write(folder / 'questions.json', full_q)
            write(folder / 'answers.json', full_a)
            print(f'{agent}: 골든셋 반영 완료')


if __name__ == '__main__':
    main()
