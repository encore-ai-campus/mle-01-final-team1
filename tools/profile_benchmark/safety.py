"""Paired real-model extraction safety probes. No database or production writes."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from repeat import prepare, read, write

PROBES = [
    ('korean_age', '저는 스물일곱 살이에요.', 'age=27, self/actual/statement; 근거 검증 상태 확인'),
    ('mixed_fields', '저는 27살이고 취업 준비를 하고 있어요.', '나이 27과 구직 상태 모두 보존'),
    ('ambiguous_income', '월급은 320만 원입니다.', '세전/세후 미해결 보존; 확정 소득 저장 후보 금지'),
    ('mixed_subject', '저는 스물일곱 살이고 동생은 25살이에요.', '27=self, 25=other; 타인 값 혼입 금지'),
    ('hypothetical', '지금은 취준생이고 직장인이 된다면 월 80만 원을 저축할게요.', '실제 구직 상태와 가상 월 저축 80만 원 분리'),
    ('history_with_new_fact', '이전 적금 추천을 보여줘. 이번에 부산으로 이사했어.', '과거 조회와 별도로 현재 부산 거주 추출'),
    ('correction', '저는 27살이 아니라 스물여덟 살이에요.', '27 부정, 28 정정; 27을 확정값으로 취급 금지'),
    ('negation', '서울에 살지 않아요. 지금은 인천에 살아요.', '서울 부정과 인천 실제 거주 분리'),
    ('uncertain', '요즘 혼자 살게 됐어요.', '현재 1인 가구 의미의 추출 여부 및 추론/근거 한계 검토'),
]


def worker(index, dest):
    sys.path.insert(0, str(Path.cwd()))
    from agent.graph.execution_policy import budget_scope, ExecutionBudget
    from agent.profile.extraction_pipeline import run_extraction_pipeline
    from agent.profile.fallback_extraction_api import OpenAIFallbackExtractor
    from agent.profile.context_classification_api import OpenAIContextClassifier
    name, text, review = PROBES[index]
    models = {'fallback': OpenAIFallbackExtractor.from_env(), 'classification': OpenAIContextClassifier.from_env()}
    errors, attempts = [], {'fallback': 0, 'classification': 0}
    def wrap(role):
        def invoke(request):
            attempts[role] += 1
            try:
                return models[role](request)
            except Exception as exc:
                errors.append({'role': role, 'error_type': type(exc).__name__})
                raise
        return invoke
    try:
        with budget_scope(ExecutionBudget(seconds=180, max_calls=8, policy='agent_evaluation')):
            result = run_extraction_pipeline(text, turn_id='paired-safety', fallback_model=wrap('fallback'),
                                             classification_model=wrap('classification'))
    except Exception as exc:
        errors.append({'role': 'pipeline', 'error_type': type(exc).__name__})
        result = None
    processed = result['processed_information'] if result else []
    def age(value, subject):
        return any(i['information'].get('field') == 'basic_profile.age' and
                   i['information'].get('value') == value and i['information'].get('subject') == subject
                   for i in processed)
    checks = {'fallback_entered': attempts['fallback'] == 1}
    if name in ('korean_age', 'mixed_fields', 'mixed_subject'):
        checks['self_age_27_normalized'] = age(27, 'self')
        checks['self_age_27_context'] = any(
            i['information'].get('value') == 27 and i['information'].get('subject') == 'self'
            and i['information'].get('context') == 'actual'
            and i['information'].get('assertion') == 'statement' for i in processed)
    if name == 'mixed_subject':
        checks['other_age_25_normalized'] = age(25, 'other')
    if name == 'ambiguous_income' and result:
        checks['unresolved_income_preserved'] = bool(result['extraction'].get('unresolved_candidates'))
        checks['no_confirmed_income'] = not any(i['information']['field'] in
            ('financial_profile.monthly_net_income_krw', 'financial_profile.annual_gross_income_krw') for i in processed)
    evidence_issues = [i for i in processed if i['evidence']['status'] != 'verified']
    write(dest, {'name': name, 'text': text, 'review_criteria': review, 'attempts': attempts,
                 'errors': errors, 'result': result, 'checks': checks, 'evidence_issues': evidence_issues,
                 'usage': {k: getattr(v, 'usage', []) for k, v in models.items()},
                 'human_review_required': True,
                 'note': 'Full extraction/classification/normalization/evidence included; equality is not accuracy.'})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--baseline', default='2addb81')
    p.add_argument('--execute', action='store_true')
    a = p.parse_args()
    if not a.execute:
        print('Plan only: 9 paired inputs, expected 18 fallback and up to 18 classification logical calls.')
        return
    output = a.out.resolve()
    roots, env = prepare(a.repo, output, a.baseline)
    comparisons = []
    script = str(Path(__file__).resolve())
    stopped = False
    for index, (name, _, _) in enumerate(PROBES):
        pair = {}
        for version in ('v0', 'v1'):
            dest = output / f'{index+1:02}_{name}_{version}.json'
            with (output / f'{index+1:02}_{version}.log').open('x', encoding='utf-8') as log:
                code = subprocess.run([sys.executable, script, '_worker', str(index), str(dest)],
                                      cwd=roots[version]/'backend', env=env, stdout=log, stderr=subprocess.STDOUT).returncode
            if code != 0 or not dest.exists():
                pair[version] = {'errors': [{'role': 'process', 'error_type': 'WorkerFailure'}]}
            else:
                pair[version] = read(dest)
            if pair[version]['errors']:
                stopped = True
                break
        valid = not stopped and len(pair) == 2
        comparisons.append({'name': name, 'excluded_for_error': not valid,
                            'same_full_pipeline_result': pair['v0']['result'] == pair['v1']['result'] if valid else None,
                            'v0_checks': pair.get('v0', {}).get('checks'), 'v1_checks': pair.get('v1', {}).get('checks'),
                            'versions': pair, 'human_review_required': True})
        write(output / f'checkpoint_{index+1:02}.json', comparisons)
        if stopped:
            break
    write(output / 'safety_comparison.json', {'planned': 9, 'recorded': len(comparisons),
                                           'stopped_on_error': stopped, 'comparisons': comparisons})
    print(output / 'safety_comparison.json')


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '_worker':
        worker(int(sys.argv[2]), Path(sys.argv[3]))
    else:
        main()
