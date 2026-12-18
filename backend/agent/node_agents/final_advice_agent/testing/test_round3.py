"""Replay and provider-failure regressions for round three (no live API)."""
from __future__ import annotations

from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from agent.nodes.output_guard import validate_advice

from ..agent import prepare_advice, run_final_advice
from ..llm.openai_api import AdviceAPIError, OpenAIAdviceModel
from ..tools.reference_forms import TOKEN, canonical_tokens
from ..tools.tie_display import compact_zero_lines
from ..tools.transport import transport_details
from .fixtures import ReplayModel, case, policy, state, task
from .test_input_and_meaning import find_input, make_draft, set_question


class RoundThreeTests(TestCase):
    def test_transport_fallback_is_guarded_and_single_call(self):
        s = case('fund')
        before = deepcopy(s)
        drafts = []
        class Failing:
            calls = 0
            def invoke(self, *args, **kwargs):
                self.calls += 1
                raise AdviceAPIError('OPENAI_TRANSPORT_ERROR', details={'cause_type': 'TimeoutError'})
        model = Failing()
        result = run_final_advice(s, model=model, draft_sink=drafts.append)
        self.assertEqual(result['status'], 'partial', result['diagnostics'])
        self.assertEqual(result['diagnostics']['composition_mode'], 'transport_fallback')
        self.assertEqual(result['diagnostics']['transport_details'], {'cause_type': 'TimeoutError'})
        self.assertEqual(model.calls, 1)
        self.assertEqual(result['diagnostics']['model_calls'], 1)
        self.assertEqual(s, before)
        self.assertEqual(len(drafts), 1)
        approved, issues = validate_advice({**s, 'final_advice': result['final_advice']}, drafts[0])
        self.assertEqual(issues, [])
        self.assertEqual(approved['validation'], 'passed')
        self.assertTrue(any(sec.get('metrics') for sec in approved['sections']))

    def test_http_status_only_no_secret(self):
        exc = HTTPError('https://example.invalid/secret', 503, 'secret header', None, None)
        details = transport_details(exc, 'connect_or_request')
        self.assertEqual(details['http_status'], 503)
        self.assertNotIn('secret', str(details))
        self.assertNotIn('http', details.get('message', ''))
        err = transport_details(URLError(TimeoutError('secret body')), 'read_response')
        self.assertEqual(err['cause_type'], 'TimeoutError')
        self.assertNotIn('secret', str(err))

    def test_model_adapter_records_safe_network_cause(self):
        with patch('agent.node_agents.final_advice_agent.llm.openai_api.urlopen', side_effect=URLError(TimeoutError('private'))):
            with self.assertRaises(AdviceAPIError) as error:
                OpenAIAdviceModel('fake-test-only', 'fixture').invoke({'question': 'fixture'})
        self.assertEqual(str(error.exception), 'OPENAI_TRANSPORT_ERROR')
        self.assertEqual(error.exception.details['cause_type'], 'TimeoutError')
        self.assertNotIn('private', str(error.exception.details))

    def test_auth_error_not_replaced_by_success(self):
        class Failing:
            def invoke(self, *args, **kwargs):
                raise AdviceAPIError('OPENAI_HTTP_401', details={'http_status': 401})
        result = run_final_advice(case('fund'), model=Failing())
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['diagnostics']['error_details']['http_status'], 401)

    def test_compact_ids_preserve_declarations_and_semantics(self):
        s = set_question(case('fund'), '앞으로 1년 뒤 순자산을 알려주세요.')
        _, _, ctx = prepare_advice(s)
        self.assertTrue(ctx['input_conditions'])
        self.assertTrue(all('value_text' in x and 'source' in x and 'role' in x for x in ctx['input_conditions']))
        self.assertEqual(TOKEN.findall('[[M0001:v]]'), ['M0001'])
        self.assertEqual(canonical_tokens('[[M0001:v]]'), '[[M0001]]')
        drafts = []
        result = run_final_advice(s, model=ReplayModel(make_draft('예상 순자산은 [[M0001:v]]입니다.', ['M0001'])), draft_sink=drafts.append)
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        self.assertEqual(result['final_advice']['sections'][0]['body'].count('예상 순자산'), 1)
        _, issues = validate_advice({**s, 'final_advice': result['final_advice']}, drafts[0])
        self.assertEqual(issues, [])

    def test_compact_input_does_not_become_actual_result(self):
        s = set_question(case('candidate'), '연 6% 조건을 가정해 주세요.')
        resolved, _, _ = prepare_advice(s)
        key = find_input(resolved, 'rate')
        result = run_final_advice(s, model=ReplayModel(make_draft(f'실제 적용금리는 [[{key}:v]]입니다. [[C0001]]', [key, 'C0001'])))
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['diagnostics']['code'], 'INPUT_USED_AS_RESULT')

    def test_compact_unknown_ref_not_accepted(self):
        s = case('fund')
        result = run_final_advice(s, model=ReplayModel(make_draft('[[M9999:v]]', ['M9999'])))
        self.assertEqual(result['status'], 'failed')
        self.assertIsNone(result['final_advice'])

    def test_user_age_not_repeated(self):
        s = set_question(case('candidate'), '저는 만 29세입니다. 적금 조건을 알려주세요.')
        resolved, _, _ = prepare_advice(s)
        key = find_input(resolved, 'age')
        result = run_final_advice(s, model=ReplayModel(make_draft(f'질문에서 제시하신 연령은 [[{key}:v]]입니다. [[C0001]]', [key, 'C0001'])))
        self.assertIn(result['status'], ('draft_ready', 'partial'), result['diagnostics'])
        body = result['final_advice']['sections'][0]['body']
        self.assertIn('만 29세', body)
        self.assertEqual(body.count('질문에서'), 1)

    def test_tied_difference_pruning_preserves_undeclared_and_other_prose(self):
        c = {'status': 'comparable_metrics', 'rows': [{'differences': [
            {'difference_ref': 'D0001', 'value': 0}, {'difference_ref': 'D0002', 'value': 0}]}]}
        text = '동일한 결과입니다.\n- [[D0001]]\n- [[D0002:v]]\n[[D9999]]'
        compact = compact_zero_lines(text, TOKEN, c, ['D0001', 'D0002'])
        self.assertEqual(compact, '동일한 결과입니다.\n[[D9999]]')
        self.assertEqual(compact_zero_lines(text, TOKEN, c, []), text)

    def test_policy_caveats_do_not_use_product_wording(self):
        t = task('policy', 'policy')
        out = policy(t)
        s = state('정책 신청을 확인해 주세요.', [t], [out])
        result = run_final_advice(s, model=ReplayModel(make_draft('[[C0001]]', ['C0001'])))
        self.assertIn(result['status'], ('draft_ready', 'partial'), result['diagnostics'])
        prose = result['final_advice']['sections'][0]['body']
        self.assertIn('지원 자격 추가 확인 필요', prose)
        self.assertIn('신청·모집 상태 확인 필요', prose)
        self.assertNotIn('판매', prose)

    def test_common_metric_with_incompatible_tool_stays_not_comparable(self):
        from ..tools.comparison import _scenario_comparison
        resolved, _, _ = prepare_advice(case('scenario'))
        # Exercise the comparison boundary, not the Fund resolver.
        sid = resolved.scenarios[-1]['id']
        for item in resolved.items.values():
            if item['kind'] == 'M' and item['payload'].get('scenario_id') == sid:
                item['internal']['tool'] = 'unsupported_tool_fixture'
        result = _scenario_comparison(resolved)
        self.assertEqual(result['status'], 'not_comparable')
        self.assertFalse(result['rows'])
        self.assertTrue(any('공통 지표는 있으나' in w for w in result['warnings']))

    def test_all_tied_rows_keep_comparison_and_difference_refs(self):
        s = case('scenario')
        switch = s['agent_results']['switch']['data']
        keep = s['agent_results']['keep']['data']
        for metric in switch['metrics']:
            metric['value'] = keep['metrics'][0]['value']
            switch['calculations'][0]['data'][metric['name']] = metric['value']
        resolved, comparison, _ = prepare_advice(s)
        dkeys = [key for key, item in resolved.items.items() if item['kind'] == 'D']
        self.assertTrue(dkeys)
        body = '동일 조건의 결과를 비교합니다.\n' + '\n'.join(f'- [[{key}]]' for key in dkeys)
        drafts = []
        result = run_final_advice(s, model=ReplayModel(make_draft(body, dkeys)), draft_sink=drafts.append)
        self.assertIn(result['status'], ('draft_ready', 'partial'), result['diagnostics'])
        sections = result['final_advice']['sections']
        self.assertEqual(sections[-1]['comparison'], comparison)
        self.assertTrue(all(d['value'] == 0 for row in comparison['rows'] for d in row['differences']))
        self.assertNotIn('0원', sections[0]['body'])
        self.assertTrue(any('동률' in sec['body'] for sec in sections))
        _, issues = validate_advice({**s, 'final_advice': result['final_advice']}, drafts[0])
        self.assertEqual(issues, [])
