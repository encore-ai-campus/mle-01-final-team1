"""Verify proposal consistency only; does not execute Supervisor or grade a model."""
from collections import Counter
from pathlib import Path
import csv
import json
from verify_design import dag, main as verify_base

ROOT = Path(__file__).resolve().parent

def load(name):
    return json.loads((ROOT / name).read_text(encoding='utf-8'))

def index(rows):
    result = {r['id']: r for r in rows}
    assert len(result) == len(rows), 'duplicate registry ID'
    return result

def main():
    verify_base()
    t, s, p, c, summary = map(load, ('templates.json', 'scenarios.json', 'execution_policy.json', 'coverage_cases.json', 'coverage_summary.json'))
    base = index(t['templates'])
    extra = index(t['candidate_templates'])
    sc_base = index(s['scenarios'])
    sc_extra = index(s['candidate_scenarios'])
    assert not (set(base) & set(extra) or set(base) & set(sc_extra) or set(extra) & set(sc_extra))
    assert (len(base), len(extra), len(sc_base), len(sc_extra)) == (47, 4, 16, 3)
    existing_strategy = {k for k, row in sc_base.items() if row['source_mode'] == 'strategy_compare'}
    general = (set(base) - existing_strategy) | set(extra)
    scenarios = sc_base | sc_extra
    allowed_class = {x for row in p['extension_rules'] if row['class'] != 'forbidden_as_leaf' for x in row['template_ids']}
    forbidden_class = {x for row in p['extension_rules'] if row['class'] == 'forbidden_as_leaf' for x in row['template_ids']}
    assert allowed_class <= general and not (allowed_class & forbidden_class)
    assert p['decision_budget']['turn_attempt_max'] == 2
    for name, row in extra.items():
        assert row['activation_status'] == 'candidate_only'
        assert row['fund_source_evidence']['path'] and row['fund_source_evidence']['symbol']
        assert row['promotion_gates'] and row['target_final_advice_strategy']
        assert len(index(row['modes'])) == len(row['modes'])
        dag(row['execution_tasks'])
    for name, row in scenarios.items():
        if name in sc_extra:
            assert row['activation_status'] == 'candidate_only'
            assert row['promotion_gates']
            bs = row['fixed_branch_policy']['branches']
            assert 2 <= len(bs) <= 3
            branches = {b['branch_id'] for b in bs}
            assert len(branches) == len(bs)
            for b in bs:
                assert b['fixed_template_refs']
                assert {x['template_id'] for x in b['fixed_template_refs']} <= general
            for m in row['fixed_branch_policy'].get('recipe_modes', []):
                assert m['fixed_template_id'] in general
        else:
            branches = {b['id'] for b in row['source_branches']}
        proposed = row.get('proposed_variable_allowlist', {})
        if proposed:
            assert set(proposed) == branches
        for bid, opts in proposed.items():
            assert len(set(opts)) == len(opts)
            assert set(opts) <= allowed_class
            assert set(row.get('current_selectable_options', {}).get(bid, [])) <= set(opts)
        for bid, opts in row.get('current_selectable_options', {}).items():
            assert set(opts) <= general
    cases = index(c['cases'])
    for cid, row in cases.items():
        e = row['expected']; sid = e['scenario']; ids = e['template_ids']
        assert sid in set(scenarios) | {'PASS', 'CONTROL'}, cid
        assert set(ids) <= general, cid
        assert 0 <= e['supervisor_llm_attempt_max'] <= 2 and e['planner_calls_after_selection'] == 0, cid
        assert e['assertions'], cid
        if 'variant' in e:
            modes = {x['id'] for tid in ids for x in (base.get(tid, {}).get('coverage_extension_variants', []) + extra.get(tid, {}).get('modes', []))}
            assert e['variant'] in modes, (cid, e['variant'])
        if e.get('extensions'):
            assert e['supervisor_llm_attempt_max'] == 2 and sid in scenarios, cid
            for x in e['extensions']:
                assert x['template_id'] in scenarios[sid]['proposed_variable_allowlist'][x['branch_id']], (cid, x)
        if e['coverage_status'] == 'new_template_candidate':
            assert set(ids) & set(extra), cid
        if e['coverage_status'] == 'new_scenario_candidate':
            assert sid in sc_extra, cid
    with (ROOT/'baseline_115_coverage.csv').open(encoding='utf-8-sig', newline='') as f:
        audit = list(csv.DictReader(f))
    assert len(audit) == len({r['case_id'] for r in audit}) == 115
    assert Counter(r['registry_review'] for r in audit) == {'existing_ids_mapped':105,'control_or_exception':10}
    assert all(not r['unknown_ids'] and not r['invalid_options'] for r in audit)
    assert summary['new_coverage_cases'] == len(cases)
    assert summary['new_coverage_status'] == dict(Counter(r['expected']['coverage_status'] for r in cases.values()))
    assert summary['proposed_unique_total_ids'] == len(base) + len(extra) + len(sc_extra)
    assert summary['proposed_scenario_definition_count'] == len(scenarios)
    with (ROOT/'coverage_cases.csv').open(encoding='utf-8-sig', newline='') as f:
        csv_cases = list(csv.DictReader(f))
    assert len(csv_cases) == len(cases) and {r['id'] for r in csv_cases} == set(cases)
    for r in csv_cases:
        assert r['question'] == cases[r['id']]['question']
    print(f'COVERAGE MANIFEST OK: 115 baseline rows, {len(cases)} new review cases, {len(extra)} template proposals, {len(sc_extra)} scenario proposals.')
    print('Static manifest consistency only; no live model, Profile, Fund, DB, or Graph runtime test executed.')

if __name__ == '__main__':
    main()
