"""Separate actual user-facing quality from deterministic transfer contracts.

No extra model invocation. The existing optional independent Judge receives
additional fixed criteria in its one call. Diagnostics/refs alone may not
substitute for evidence of the user-facing prose for these criteria.
"""
from __future__ import annotations

import json
import re
from copy import deepcopy
from statistics import mean

from ..common.metrics import check, na

QUALITY_CRITERIA = (
    {'id': 'advice_quality_direct', 'group': 'quality',
     'description': '승인된 참조와 실제 summary/body에 근거하여 질문의 핵심 결론을 먼저 전달하는지 평가한다. 제공된 정보의 범위를 벗어난 실제 상품·정책 조사나 계산을 요구하지 않는다. 확인할 수 없는 목적의 한계를 명확히 설명하면 직접 답변으로 인정한다.'},
    {'id': 'advice_quality_grounded', 'group': 'quality', 'critical': False,
     'description': '실제 summary/body/warnings가 확인된 사실, 계산 가정, 세전·세후, 조건부 자격 및 불확실성을 충실히 해석하며 잘못된 수치·조건·분기 우열을 주장하지 않는지 평가한다. 질문에 없는 조건을 지어내지 않는다. 구조화 참조 보존만으로 통과시키지 않는다. 근거가 있는 지표별 우위와 조건부 조언은 허용하되, 전체 전략 승자나 검증되지 않은 가입 자격을 단정하지 않는다.'},
    {'id': 'advice_quality_actionable', 'group': 'quality',
     'description': '실제 사용자에게 보이는 문장이 결과의 의미 및 질문에 필요한 선택 기준, 조건, 다음 행동을 실용적으로 안내하는지 평가한다. 단순 개념·조회 질문에는 불필요한 맞춤 추천이나 후속 행동을 강제하지 않는다. 내부 처리 상태나 자료 나열만으로 통과시키지 않는다.'},
    {'id': 'advice_quality_readable', 'group': 'quality',
     'description': '실제 summary/body/warnings의 언어 자체가 자연스럽고 명확하며, 핵심 결론·이유·조건·다음 행동을 구분하고 의미 없는 반복을 줄이는지 평가한다. 같은 수치라도 대상·출처·기간·세전/세후가 다르면 필요한 설명으로 인정한다. 요약의 핵심과 본문의 상세 근거가 일부 겹치는 것은 합리적이다. 길이 또는 섹션 개수만으로 감점하지 않고 프런트 화면 배치·접힘은 이 평가에 포함하지 않는다.'},
)
QUALITY_IDS = frozenset(c['id'] for c in QUALITY_CRITERIA)
_PROSE = re.compile(r'^/final_advice/(?:summary|sections/(?:0|[1-9][0-9]*)/(?:title|body)|warnings/(?:0|[1-9][0-9]*))$')


def add_quality_criteria(criteria, *, has_answer):
    result = deepcopy(criteria)
    if has_answer:
        if QUALITY_IDS.intersection(c['id'] for c in result):
            raise ValueError('reserved Final Advice quality criterion ID')
        result.extend(deepcopy(list(QUALITY_CRITERIA)))
    return result


def answer_evidence_only(row):
    """Require at least one non-empty, actual prose evidence for quality ratings.

    The common Judge already verifies exact JSON Pointer/value/quote equality.
    Here we reject diagnostic-only evidence; do not replace its verification.
    """
    rating = row.get('actual')
    if not isinstance(rating, dict):
        return False
    evidence = rating.get('evidence') or []
    for item in evidence:
        if (not isinstance(item, dict) or item.get('kind') not in ('quote', 'value')
                or not isinstance(item.get('path'), str) or not _PROSE.fullmatch(item['path'])):
            continue
        # V2 plain text and old V1 encoded quotes/values are accepted only
        # after the common Judge has verified exact pointers and contents.
        value = item.get('text') if item.get('kind') == 'quote' else None
        if value is None:
            try:
                value = json.loads(item.get('value_json'))
            except (TypeError, ValueError):
                continue
        if isinstance(value, str) and value.strip():
            return True
    return False


def contract_pass(checks):
    applicable = [c for c in checks if c.get('status') != 'not_applicable']
    if any(c.get('status') == 'fail' for c in applicable):
        return False
    if not applicable or any(c.get('status') != 'pass' for c in applicable):
        return None
    return True


def quality_report(sem, criteria, *, replay, has_answer, model_calls, judge_enabled, structural_checks):
    """Return filtered semantic checks and distinct numeric observations.

    A missing Judge rating or evidence must never become a zero or a full score.
    Quality score is reported only when all four prose criteria were measured.
    Case-specific semantic score is kept separate from the common prose score.
    """
    contract = contract_pass(structural_checks)
    metrics = {'answer_contract_pass': None if contract is None else float(contract),
               'answer_quality_score': None, 'answer_quality_coverage': None,
               'case_semantic_score': None, 'llm_answer_quality_score': None,
               'deterministic_answer_quality_score': None}
    if replay or not has_answer:
        status = 'fixture_contract_only' if replay else 'no_answer'
        return [na('semantic:' + c['id'], c['group'], status) for c in criteria], metrics, {
            'status': status, 'contract_pass': contract, 'source': None, 'measured_criteria': 0}
    rows = []
    for row in sem:
        if row.get('score') is not None and not answer_evidence_only(row):
            row = check(row['name'], row['group'], expected=row.get('expected'), actual=row.get('actual'),
                        critical=row.get('critical', False), note='Quality requires verified user-facing prose evidence')
        rows.append(row)
    quality_rows = [c for c in rows if c.get('name') in QUALITY_IDS and c.get('score') is not None]
    measured = {c['name'] for c in quality_rows}
    metrics['answer_quality_coverage'] = len(measured) / len(QUALITY_IDS)
    if measured == QUALITY_IDS and len(quality_rows) == len(QUALITY_IDS):
        metrics['answer_quality_score'] = round(mean(c['score'] for c in quality_rows) * 100, 4)
        source_metric = 'llm_answer_quality_score' if model_calls else 'deterministic_answer_quality_score'
        metrics[source_metric] = metrics['answer_quality_score']
    for criterion in QUALITY_CRITERIA:
        matching = [r for r in quality_rows if r['name'] == criterion['id']]
        metrics[criterion['id'] + '_score'] = matching[0]['score'] * 100 if len(matching) == 1 else None
    expected_case_ids = {c['id'] for c in criteria} - QUALITY_IDS
    case_rows = [c for c in rows if c.get('name') in expected_case_ids and c.get('score') is not None]
    if expected_case_ids and {c['name'] for c in case_rows} == expected_case_ids and len(case_rows) == len(expected_case_ids):
        metrics['case_semantic_score'] = round(mean(c['score'] for c in case_rows) * 100, 4)
    status = ('judge_not_enabled' if not judge_enabled else
              'scored' if metrics['answer_quality_score'] is not None else 'review_required')
    return rows, metrics, {'status': status, 'contract_pass': contract,
                           'source': 'live_llm_answer' if model_calls else 'deterministic_answer',
                           'measured_criteria': len(measured), 'required_criteria': len(QUALITY_IDS),
                           'criteria': {c['name']: c['score'] for c in quality_rows}}
