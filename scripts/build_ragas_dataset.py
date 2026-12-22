"""Build the RAGAS evaluation dataset from the human-reviewed spec.

The spec (data/evaluation/ragas/ragas_spec_v1.json) holds what a reviewer decided per sample:
which golden case it comes from, which entities/rate options ground the answer, and the
reference answer text. This script joins it with the search-agent golden sets and
data/processed to produce reference_contexts and metadata, so the dataset can be rebuilt
after the processed data changes and the diff reviewed.

Usage:
    python scripts/build_ragas_dataset.py            # write dataset + review sheet
    python scripts/build_ragas_dataset.py --check    # fail if written files are out of date
"""
import argparse
import csv
import io
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT_DIR = REPO / 'data/evaluation/ragas'
SPEC = OUT_DIR / 'ragas_spec_v1.json'
DATASET = OUT_DIR / 'ragas_dataset_v1.jsonl'
REVIEW = OUT_DIR / 'ragas_review_v1.csv'
GOLDEN = {
    'product': REPO / 'backend/agent_test/financial_product_agent/golden_set',
    'policy': REPO / 'backend/agent_test/policy_agent/golden_set',
}
DISCLOSURE_MONTH = '202610'


def load_processed(name):
    data = json.loads((REPO / 'data/processed' / f'{name}.json').read_text(encoding='utf-8'))
    return data if isinstance(data, list) else next(v for v in data.values() if isinstance(v, list))


def load_golden(domain):
    base = GOLDEN[domain]
    questions = {x['case_id']: x for x in json.loads((base / 'questions.json').read_text(encoding='utf-8'))}
    answers = {x['case_id']: x for x in json.loads((base / 'answers.json').read_text(encoding='utf-8'))}
    return questions, answers


def clip(text, limit):
    text = ' '.join(str(text or '').split())
    return text if len(text) <= limit else text[:limit] + '…'


class Catalog:
    def __init__(self):
        self.products = {p['product_id']: (kind, p) for kind in ('savings', 'deposit', 'loan')
                         for p in load_processed(f'{kind}_products') if p['disclosure_month'] == DISCLOSURE_MONTH}
        self.rates = {}
        for r in load_processed('savings_rates'):
            self.rates[f"{r['product_id']}:{r['disclosure_month']}:{r['rate_type_code']}:"
                       f"{r['term_months']}:{r['saving_type_code']}"] = r
        for r in load_processed('deposit_rates'):
            self.rates[f"{r['product_id']}:{r['disclosure_month']}:{r['rate_type_code']}:{r['term_months']}"] = r
        for r in load_processed('loan_rates'):
            self.rates[f"{r['product_id']}:{r['disclosure_month']}:{r['rate_type_code']}:{r['repayment_type_code']}"] = r
        self.policies = {p['policy_id']: p for p in load_processed('youth_policy')}

    def product_context(self, product_id, rate_option_ids):
        kind, p = self.products[product_id]
        parts = []
        for rid in rate_option_ids:
            r = self.rates[rid]
            if kind == 'loan':
                avg = f" 평균 {r['average_rate']}%" if r.get('average_rate') is not None else ''
                parts.append(f"{r['rate_type']}·{r['repayment_type']} 최저 {r['min_rate']}% 최고 {r['max_rate']}%{avg}")
            else:
                saving = f" {r['saving_type']}" if kind == 'savings' else ''
                parts.append(f"{r['term_months']}개월 {r['rate_type']}{saving} 기본 {r['base_rate']}% 최고 {r['max_rate']}%")
        info = [f"가입방법 {p.get('join_method')}"]
        if kind == 'loan':
            if p.get('loan_limit_raw'):
                info.append(f"대출한도 {clip(p['loan_limit_raw'], 80)}")
        else:
            info += [f"가입대상 {clip(p.get('eligible_member'), 80)}", f"우대조건 {clip(p.get('special_condition'), 300)}"]
            if p.get('max_limit'):
                info.append(f"한도 {p['max_limit']}")
        return f"[{kind}] {p['institution_name']} {p['product_name']} | " + '; '.join(parts) + ' | ' + ' | '.join(info)

    def policy_context(self, policy_id):
        p = self.policies[policy_id]
        age = f"{p.get('min_age')}~{p.get('max_age')}세" if p.get('age_limit_flag') == 'Y' else '연령 제한 표시 없음'
        period = f"{p.get('application_start_date') or '?'}~{p.get('application_end_date') or '?'}"
        return (f"[policy] {p['policy_name']} | 기관 {p.get('supervising_institution')} | 연령 {age} | "
                f"신청기간 {period} | 혼인 {p.get('marital_status_code')} | 소득 {clip(p.get('income_condition_note'), 100)} | "
                f"지원내용 {clip(p.get('support_content'), 260)} | 참여대상 {clip(p.get('participation_target'), 120)} | "
                f"추가조건 {clip(p.get('additional_application_condition'), 120)}")


def acceptable_ids(expected, domain):
    if domain == 'product':
        return list(expected.get('optimal_ids') or [])
    return [i for i, s in (expected.get('eligibility_status') or {}).items() if s in ('eligible', 'needs_check')]


def build(spec, catalog):
    golden = {d: load_golden(d) for d in GOLDEN}
    rows = []
    for s in spec['samples']:
        cid = s['source_case_id']
        domain = 'product' if cid.startswith('P-') else 'policy'
        questions, answers = golden[domain]
        q, a = questions[cid], answers[cid]
        expected = a['expected']
        status = expected.get('eligibility_status') or {}
        if domain == 'product':
            rate_ids = s['reference_rate_option_ids']
            entity_ids = list(rate_ids)
            contexts = [catalog.product_context(pid, ids) for pid, ids in rate_ids.items()]
        else:
            rate_ids = {}
            entity_ids = s['reference_entity_ids']
            contexts = [catalog.policy_context(pid) for pid in entity_ids]
        note = s.get('review_note', '')
        if s['multi_valid']:
            note = ' / '.join(x for x in (note, '정답 문장의 항목은 예시이며 acceptable_entity_ids 전체가 정답') if x)
        rows.append({
            'sample_id': s['sample_id'], 'source_case_id': cid, 'domain': domain, 'category': q.get('category'),
            'retrieval_path': s['retrieval_path'], 'user_input': q['question'],
            'profile_view': q['input'].get('profile_view'), 'answer_kind': s['answer_kind'],
            'reference': s['reference'], 'reference_contexts': contexts,
            'reference_entity_ids': entity_ids, 'reference_rate_option_ids': rate_ids,
            'gold_eligibility': {i: status.get(i) for i in entity_ids},
            'multi_valid': s['multi_valid'],
            'acceptable_entity_ids': acceptable_ids(expected, domain) if s['multi_valid'] else entity_ids,
            'evaluation_as_of': a.get('evaluation_as_of'), 'data_version': a.get('data_version'),
            'source_note': spec['source_note'], 'review_status': spec['review_status'],
            'reviewer': spec['reviewer'], 'review_note': note,
        })
    return rows


def render(rows):
    dataset = ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows)
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator='\n')
    writer.writerow(['sample_id', 'source_case_id', 'user_input', 'reference', 'reference_contexts',
                     'multi_valid', 'review_note', 'review_status', 'reviewer'])
    for r in rows:
        writer.writerow([r['sample_id'], r['source_case_id'], r['user_input'], r['reference'],
                         '\n'.join(r['reference_contexts']), str(r['multi_valid']).lower(), r['review_note'],
                         r['review_status'], r['reviewer']])
    return dataset, '﻿' + buf.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--check', action='store_true', help='verify files are up to date without writing')
    args = parser.parse_args()
    spec = json.loads(SPEC.read_text(encoding='utf-8'))
    dataset, review = render(build(spec, Catalog()))
    targets = {DATASET: dataset, REVIEW: review}
    if args.check:
        stale = [p for p, text in targets.items() if not p.exists() or p.read_text(encoding='utf-8') != text]
        for p in stale:
            print(f'out of date: {p.relative_to(REPO)}', file=sys.stderr)
        return 1 if stale else 0
    for p, text in targets.items():
        p.write_text(text, encoding='utf-8', newline='\n')
    print(f'wrote {len(spec["samples"])} samples to {DATASET.relative_to(REPO)} and {REVIEW.relative_to(REPO)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
