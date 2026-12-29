"""Round-2 output contracts: replay only; no API, database, or evaluation edits."""
from __future__ import annotations

from copy import deepcopy
from unittest import TestCase

from agent.nodes.output_guard import validate_advice

from ..agent import prepare_advice, run_final_advice
from ..tools.response_builder import _resolve_token, build_advice
from ..tools.text_display import candidate_comparison_warnings
from .fixtures import ReplayModel, case, policy, state, task


def set_question(state_value, question):
    state_value['messages'] = [{'role': 'user', 'content': question}]
    state_value['intent']['purpose'] = question
    return state_value


def make_draft(body, refs, *, summary='확인된 조건과 결과를 안내합니다.', summary_refs=None):
    draft = {'summary': summary, 'sections': [{'title': '결과', 'body': body, 'refs': list(refs)}], 'warnings': []}
    if summary_refs is not None:
        draft['summary_refs'] = list(summary_refs)
    return draft


def find_input(resolved, role, *, literal=None, source=None):
    return next(k for k, v in resolved.input_conditions.items()
                if v['context']['role'] == role and (literal is None or v['context']['literal'] == literal)
                and (source is None or v['context']['source'] == source))


class InputMeaningTests(TestCase):
    def run_draft(self, state_value, value, *, ok=True):
        before = deepcopy(state_value)
        model = ReplayModel(value)
        drafts = []
        result = run_final_advice(state_value, model=model, draft_sink=drafts.append)
        self.assertEqual(state_value, before)
        self.assertEqual(model.calls, 1)
        if ok:
            self.assertIn(result['status'], ('draft_ready', 'partial'), result['diagnostics'])
            self.assertEqual(len(drafts), 1)
            advice, issues = validate_advice({**state_value, 'final_advice': result['final_advice']}, drafts[0])
            self.assertEqual(issues, [])
            self.assertEqual(advice['validation'], 'passed')
            return advice, drafts[0], result['diagnostics']
        self.assertEqual(result['status'], 'failed', result['diagnostics'])
        self.assertIsNone(result['final_advice'])
        self.assertEqual(drafts, [])
        return result['diagnostics']

    def test_explicit_input_token_is_separate_from_output_inventory(self):
        s = set_question(case('candidate'), '저는 만 31세입니다. 적금 조건을 확인해 주세요.')
        resolved, _, context = prepare_advice(s)
        age = find_input(resolved, 'age', literal='만 31세')
        self.assertNotIn(age, resolved.items)
        self.assertEqual({r['ref'] for r in context['references']}, set(resolved.items))
        self.assertIn(age, {r['ref'] for r in context['input_conditions']})
        advice, _, _ = self.run_draft(s, make_draft(f'[[{age}]]를 조건으로 검토합니다. [[C0001]]', [age, 'C0001']))
        self.assertIn('질문에서 제시한 만 31세', advice['sections'][0]['body'])
        self.assertNotIn(age, str(advice))

    def test_legacy_literal_age_recovered_in_place(self):
        s = set_question(case('candidate'), '저는 만 31세입니다. 적금 조건을 확인해 주세요.')
        advice, canonical, diag = self.run_draft(s, make_draft('만 31세라면 자격 조건을 확인해야 합니다. [[C0001]]', ['C0001']))
        self.assertIn('만 31세', advice['sections'][0]['body'])
        self.assertIn('자격 조건을 확인해야 합니다.', advice['sections'][0]['body'])
        self.assertIn('[[I', canonical['sections'][0]['body'])
        self.assertGreater(diag['draft_recovery'][0]['input_bindings'], 0)

    def test_unknown_age_still_fails(self):
        s = set_question(case('candidate'), '저는 만 31세입니다. 적금 조건을 확인해 주세요.')
        self.run_draft(s, make_draft('만 45세라면 가입 가능합니다.', ['C0001']), ok=False)

    def test_input_only_cannot_replace_result_reference(self):
        s = set_question(case('candidate'), '저는 만 31세입니다. 적금 조건을 확인해 주세요.')
        resolved, _, _ = prepare_advice(s)
        age = find_input(resolved, 'age')
        diag = self.run_draft(s, make_draft(f'[[{age}]]', [age]), ok=False)
        self.assertEqual(diag['code'], 'DRAFT_IGNORED_VERIFIED_REFERENCES')

    def test_input_must_not_be_promoted_to_result(self):
        s = set_question(case('candidate'), '연 6%를 가정하면 어떤 상품을 검토할 수 있나요?')
        resolved, _, _ = prepare_advice(s)
        rate = find_input(resolved, 'rate')
        diag = self.run_draft(s, make_draft(f'실제 적용금리는 [[{rate}]]입니다. [[C0001]]', [rate, 'C0001']), ok=False)
        self.assertEqual(diag['code'], 'INPUT_USED_AS_RESULT')

    def test_scenario_label_with_number_and_guard(self):
        s = set_question(case('scenario'), '연 5% 조건과 연 7% 조건의 결과를 비교해 주세요.')
        s['consultation_id'] = 'input_scope_fixture'
        s['scenario_state']['scenarios'][0]['label'] = '연 5%'
        s['scenario_state']['scenarios'][1]['label'] = '연 7%'
        resolved, original_comparison, _ = prepare_advice(s)
        keys = [k for k, item in resolved.items.items() if item['kind'] == 'M' and item['payload']['name'] == 'projected_net_worth_krw']
        a, b = keys
        advice, _, diag = self.run_draft(s, make_draft(f'연 5%의 경우 [[{a}]]입니다.\n연 7%의 경우 [[{b}]]입니다.', keys))
        self.assertIn('시나리오 연 5%', advice['sections'][0]['body'])
        self.assertIn('시나리오 연 7%', advice['sections'][0]['body'])
        self.assertEqual(advice['sections'][-1]['comparison'], original_comparison)
        self.assertGreaterEqual(diag['draft_recovery'][0]['input_bindings'], 2)

    def test_unreferenced_rate_and_limit_are_removed_from_verified_advice(self):
        claims = (
            "기본금리는 연 99.9%입니다.",
            "기본금리는 오 퍼센트입니다.",
            "기본금리는 삼 점 오 퍼센트입니다.",
            "한도는 987654321원입니다.",
            "한도는 오 원입니다.",
            "한도는 삼백만 원입니다.",
            "한도는 이 원입니다.",
            "기본금리는 이 프로입니다.",
        )
        for claim in claims:
            with self.subTest(claim=claim):
                advice, _, diagnostics = self.run_draft(
                    case('candidate'), make_draft(f'[[C0001]]의 {claim}', ['C0001']),
                )
                body = advice['sections'][0]['body']
                self.assertNotIn(claim, body)
                self.assertIn('가상 적금 1', body)
                self.assertEqual(
                    diagnostics['draft_recovery'][0]['code'],
                    'UNREFERENCED_NUMBER_LINK_OR_TOKEN',
                )

    def test_ordinary_words_starting_with_financial_unit_stay_visible(self):
        phrases = (
            "이 원금은 만기에 돌려받습니다.",
            "이 원리금균등 방식은 일정한 상환액을 적용합니다.",
            "이 원칙을 확인해 주세요.",
            "이 프로모션 조건을 확인하세요.",
            "이 원인이 무엇인지 확인하세요.",
        )
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                draft = make_draft(f'{phrase} [[C0001]]', ['C0001'])
                advice, _, diagnostics = self.run_draft(case('candidate'), draft)
                self.assertIn(phrase, advice['sections'][0]['body'])
                self.assertFalse(diagnostics.get('draft_recovery'))

    def test_personal_eligibility_claim_is_removed_but_candidate_survives(self):
        claim = "고객님은 가입 대상입니다."
        draft = make_draft(f'[[C0001]]에 {claim}', ['C0001'])
        advice, _, diagnostics = self.run_draft(case('candidate'), draft)
        body = advice['sections'][0]['body']
        self.assertNotIn(claim, body)
        self.assertIn('가상 적금 1', body)
        self.assertIn('가입·신청 자격 추가 확인 필요', body)
        self.assertEqual(
            diagnostics['draft_recovery'][0]['code'], 'UNVERIFIED_PERSONAL_ELIGIBILITY',
        )

    def test_explicit_eligibility_condition_and_ordinary_prose_stay_visible(self):
        condition = "소득 조건을 충족하면 고객님은 가입 대상입니다."
        guidance = "이 프로그램의 세부 안내를 확인하세요."
        draft = make_draft(f'{condition} {guidance} [[C0001]]', ['C0001'])
        advice, _, diagnostics = self.run_draft(case('candidate'), draft)
        body = advice['sections'][0]['body']
        self.assertIn(condition, body)
        self.assertIn(guidance, body)
        self.assertFalse(diagnostics.get('draft_recovery'))

    def test_unsupported_loan_claims_are_replaced_by_catalog_scope(self):
        claims = (
            "신용대출 상품을 추천합니다.",
            "주택담보대출 상품에 가입하세요.",
            "검색된 신용대출 상품입니다.",
            "[[C0001]]는 신용대출 상품입니다.",
        )
        for claim in claims:
            with self.subTest(claim=claim):
                draft = make_draft(f'{claim} 확인된 적금 후보는 [[C0001]]입니다.', ['C0001'])
                advice, canonical, diagnostics = self.run_draft(case('candidate'), draft)
                self.assertNotIn(claim, canonical['sections'][0]['body'])
                body = advice['sections'][0]['body']
                self.assertIn('현재 대출 상품 조회 범위는 전세자금대출입니다.', body)
                self.assertIn('확인된 적금 후보는 가상 적금 1', body)
                self.assertNotIn('신용대출 상품입니다', body)
                self.assertEqual(
                    diagnostics['draft_recovery'][0]['code'], 'UNSUPPORTED_LOAN_CATALOG_CLAIM',
                )

    def test_educational_and_hypothetical_loan_text_is_unchanged(self):
        explanations = (
            "신용대출과 전세대출은 용도가 다릅니다.",
            "신용대출 상품은 우리 서비스에서 추천하지 않습니다.",
            "신용대출을 가정한 이자 계산은 실제 상품 가입과 별개입니다.",
            "“신용대출 상품을 추천합니다.”라는 안내는 현재 조회 범위에 맞지 않습니다.",
        )
        draft = make_draft(' '.join((*explanations, '[[C0001]]')), ['C0001'])
        advice, _, diagnostics = self.run_draft(case('candidate'), draft)
        for explanation in explanations:
            self.assertIn(explanation, advice['sections'][0]['body'])
        self.assertFalse(diagnostics.get('draft_recovery'))

    def test_period_and_safe_sentence_survive_damaged_neighbor(self):
        s = set_question(case('fund'), '1년 뒤 예상 순자산을 알려 주세요.')
        value = make_draft('1년 뒤 [[M0001]]입니다. 검증되지 않은 987654321원입니다. 계획을 주기적으로 점검하세요.', ['M0001'])
        advice, canonical, diag = self.run_draft(s, value)
        self.assertIn('1년 뒤', advice['sections'][0]['body'])
        self.assertIn('계획을 주기적으로 점검하세요.', canonical['sections'][0]['body'])
        self.assertNotIn('987654321', str(advice))
        self.assertGreater(diag['draft_recovery'][0]['preserved_fragments'], 0)

    def test_different_requested_period_does_not_relabel_calculation(self):
        s = set_question(case('fund'), '18개월 뒤 예상 순자산을 알려 주세요.')
        advice, _, _ = self.run_draft(s, make_draft('18개월 뒤 [[M0001]]입니다.', ['M0001']))
        body = advice['sections'][0]['body']
        self.assertIn('12개월', body)
        self.assertNotIn('18개월 뒤', body)

    def test_explicit_input_period_cannot_relabel_other_calculation(self):
        s = set_question(case('fund'), '18개월 뒤 예상 순자산을 알려 주세요.')
        resolved, _, _ = prepare_advice(s)
        period = find_input(resolved, 'period', literal='18개월 뒤')
        advice, _, diag = self.run_draft(s, make_draft(f'[[{period}]]: [[M0001]]', [period, 'M0001']))
        self.assertEqual(diag['draft_recovery'][0]['code'], 'INPUT_SCOPE_MISMATCH')
        self.assertIn('12개월', advice['sections'][0]['body'])
        self.assertNotIn('18개월 뒤', advice['sections'][0]['body'])

    def test_fact_target_survives_repair(self):
        s = case('candidate')
        s['intent'].update(operation='new', analysis_mode=None)
        out = s['agent_results']['product']
        out['data']['candidates'] = []
        out['data']['facts'] = [
            {'fact_id': 'fact_a', 'field': 'eligible_member', 'status': 'verified', 'source_kind': 'catalog',
             'value': '개인 고객', 'target_name': '검증 상품 가', 'evidence_ref': 'fixture:fact_a'},
            {'fact_id': 'fact_b', 'field': 'eligible_member', 'status': 'verified', 'source_kind': 'catalog',
             'value': '근로 소득 고객', 'target_name': '검증 상품 나', 'evidence_ref': 'fixture:fact_b'},
        ]
        out['evidence_refs'].extend(['fixture:fact_a', 'fixture:fact_b'])
        advice, _, _ = self.run_draft(s, make_draft('[[F0001]]이며 [[F0002]]입니다. 미확인 987654321원입니다.', ['F0001', 'F0002']))
        body = advice['sections'][0]['body']
        self.assertIn('검증 상품 가 — 가입 대상: 개인 고객', body)
        self.assertIn('검증 상품 나 — 가입 대상: 근로 소득 고객', body)
        self.assertNotIn('987654321', body)

    def test_recorded_product_rates_and_terms_are_not_predictions(self):
        resolved, _, _ = prepare_advice(case('mixed'))
        items = [i for i in resolved.items.values() if i['kind'] == 'M' and i['internal'].get('source_agent') == 'product']
        self.assertTrue(items)
        for item in items:
            self.assertEqual(item['payload']['value_kind'], 'estimated')
            rendered = _resolve_token(item)
            self.assertIn('자료상', rendered)
            self.assertNotIn('추정', rendered)
        policy_item = next(i for i in resolved.items.values() if i['kind'] == 'M' and i['internal'].get('source_agent') == 'policy')
        self.assertIn('실제 지급 미확정', _resolve_token(policy_item))

    def test_domain_caveats_and_separate_status(self):
        s = case('candidate')
        advice, _, _ = self.run_draft(s, make_draft('[[C0001]] / [[C0002]]', ['C0001', 'C0002']))
        body = advice['sections'][0]['body']
        self.assertIn('가입·신청 자격 추가 확인 필요', body)
        self.assertNotIn('판매·모집 상태 확인 필요', body)
        self.assertEqual(sum('실제 개인별 적용금리' in w for w in advice['warnings']), 1)
        self.assertFalse(any('정책' in w for w in advice['warnings'] if '혜택' in w or '합산' in w))
        p = task('policy', 'policy')
        result = policy(p)
        duplicate = deepcopy(result['data']['candidates'][0])
        duplicate.update(candidate_id='policy:other', name='다른 정책')
        result['data']['candidates'].append(duplicate)
        s = state('청년 정책 지원 조건을 비교해 주세요.', [p], [result], mode='candidate_compare')
        advice, _, _ = self.run_draft(s, make_draft('[[C0001]] / [[C0002]]', ['C0001', 'C0002']))
        self.assertIn('신청·모집 상태 확인 필요', advice['sections'][0]['body'])
        self.assertNotIn('판매', advice['sections'][0]['body'])
        self.assertNotIn('최고금리', str(advice['warnings']))
        self.assertNotIn('실제 적용금리', advice['sections'][-1]['body'])
        self.assertFalse(any('금리' in w for w in candidate_comparison_warnings([{'agent': 'policy', 'rows': []}])))

    def test_matching_metric_label_and_particles(self):
        resolved, comparison, _ = prepare_advice(case('fund'))
        value = make_draft('예상 순자산가 [[M0001]]입니다.', ['M0001'])
        advice = build_advice(resolved, value, comparison)
        self.assertIn('예상 순자산이 ', advice['sections'][0]['body'])
        self.assertEqual(advice['sections'][0]['body'].count('예상 순자산'), 1)
        value = make_draft('[[M0001]]를 기준으로 검토합니다.', ['M0001'])
        advice = build_advice(resolved, value, comparison)
        self.assertIn(')을 기준으로', advice['sections'][0]['body'])

    def test_duplicate_bare_result_is_pruned_without_losing_payload(self):
        s = case('fund')
        value = make_draft('계산 조건을 확인합니다.\n- [[M0001]]\n- [[M0001]]', ['M0001'],
                           summary='[[M0001]]입니다.', summary_refs=['M0001'])
        advice, _, _ = self.run_draft(s, value)
        self.assertNotIn('예상 순자산', advice['sections'][0]['body'])
        self.assertIn('계산 조건을 확인합니다.', advice['sections'][0]['body'])
        self.assertTrue(any(m['name'] == 'projected_net_worth_krw' for section in advice['sections'] for m in section.get('metrics', [])))

def test_current_savings_input_does_not_publish_replaced_monthly_ref():
    from ..tools.input_conditions import collect_input_conditions
    from ..tools.result_resolver import Resolved

    resolved = Resolved("월 30만원씩 저축하다가 20만원으로 바꿨어.", {}, [], None)
    resolved.current_monthly_contribution = 200000
    resolved.items["M0001"] = {
        "kind": "M",
        "payload": {"source_task_id": "principal", "source_run_id": "run_principal",
                    "scenario_id": None, "evidence_ref": "calc:principal"},
        "internal": {"alias": "principal", "tool": "calculate_savings_principal"},
    }
    resolved.accepted["principal"] = {
        "run_id": "run_principal", "scenario_id": None,
        "data": {"calculation_evidence": {"calc:principal": {
            "result_alias": "principal", "tool": "calculate_savings_principal",
            "inputs": {"monthly_contribution_krw": 200000, "term_months": 24},
        }}},
    }
    contexts = [row["context"] for row in collect_input_conditions(resolved).values()]
    assert not any("30만원" in row["literal"] for row in contexts)
    assert any(row["field"] == "monthly_contribution_krw" and row["value"] == 200000
               for row in contexts)
    # Without a verified current amount, retain the original reference behavior.
    del resolved.current_monthly_contribution
    assert any("30만원" in row["context"]["literal"]
               for row in collect_input_conditions(resolved).values())


def test_corrected_contribution_without_principal_keeps_other_roles():
    from ..tools.input_conditions import collect_input_conditions
    from ..tools.result_resolver import Resolved

    resolved = Resolved("월 예산 50만원, 월 30만원에서 20만원으로 변경. 3년 이상.", {}, [], None)
    resolved.current_monthly_contribution = 200000
    resolved.current_contribution_quote = "20만원"
    contexts = [item["context"] for item in collect_input_conditions(resolved).values()]
    assert not any("30만원" in c["literal"] for c in contexts)
    assert any("50만원" in c["literal"] for c in contexts)
    assert not any(c["role"] == "period" for c in contexts)
    assert [c["value"] for c in contexts if c["field"] == "question_monthly_amount"] == [200000]
