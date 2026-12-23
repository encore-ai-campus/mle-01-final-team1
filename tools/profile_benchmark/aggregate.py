"""Offline aggregation; excludes invalid runs and unpaired rounds from comparison."""
import argparse
import math
from pathlib import Path
from statistics import mean, median
from repeat import read, write, has_error


def latency(rows):
    times = sorted(r['elapsed_seconds'] for r in rows if isinstance(r.get('elapsed_seconds'), (float, int)))
    return {'n': len(times), 'mean': mean(times) if times else None,
            'p95': times[math.ceil(.95 * len(times))-1] if times else None}


def summarize(rows):
    # Review/unknown outcomes must not disappear from the planned denominator.
    official = [r for r in rows if r['gold_status'] in ('approved', 'frozen')]
    diagnostic = [r for r in rows if r.get('diagnostic_status') != 'not_supported']
    def rate(rs, key):
        return {'passed': sum(r[key] == 'passed' for r in rs), 'n': len(rs),
                'rate': sum(r[key] == 'passed' for r in rs)/len(rs) if rs else None}
    def total(key):
        # Legacy rows have no model observations: they make no measured model calls.
        vals = [r['observations'].get(key) for r in rows if key in r.get('observations', {})]
        return sum(vals) if vals and all(type(v) is int for v in vals) else None
    return {'official': rate(official, 'status'), 'diagnostic': rate(diagnostic, 'diagnostic_status'),
            **{key: total(key) for key in ('fallback_calls', 'classification_calls', 'llm_calls', 'total_tokens')},
            'latency_all': latency(rows),
            'latency_unified': latency([r for r in rows if r.get('observations', {}).get('boundary') ==
                                        'unified_profile_v1_real_logic_isolated_storage'])}


def regressions(old, new):
    previous = {r['case_id']: r for r in old}
    result = []
    for r in new:
        b = previous.get(r['case_id'])
        if b is None:
            result.append({'case_id': r['case_id'], 'issue': 'new_case'}); continue
        bc = {(c['group'], c['name']): c for c in b['checks']}
        nc = {(c['group'], c['name']): c for c in r['checks']}
        lost = [list(k) for k, c in bc.items() if c['status'] == 'pass' and nc.get(k, {}).get('status') != 'pass']
        critical = [list(k) for k, c in bc.items() if c.get('critical') and c['status'] == 'pass'
                    and (nc.get(k, {}).get('status') != 'pass' or not nc.get(k, {}).get('critical'))]
        if (b['status'], b.get('score'), b.get('diagnostic_status')) != (r['status'], r.get('score'), r.get('diagnostic_status')) or lost or critical:
            result.append({'case_id': r['case_id'], 'before': [b['status'], b.get('score'), b.get('diagnostic_status')],
                           'after': [r['status'], r.get('score'), r.get('diagnostic_status')],
                           'lost_pass_checks': lost, 'critical_regressions': critical})
    result.extend({'case_id': k, 'issue': 'missing_case'} for k in previous.keys()-{r['case_id'] for r in new})
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('manifest', type=Path)
    p.add_argument('--out', type=Path, required=True, help='New JSON filename')
    a = p.parse_args()
    m = read(a.manifest)
    results, valid = [], {}
    for item in m['runs']:
        rows = read(Path(item['report'])/'results.json') if item['report'] else []
        invalid = item['excluded'] or len(rows) != 52 or has_error(rows)
        results.append({**item, 'excluded': invalid, 'model_errors': [
            {'case_id': r['case_id'], 'error_type': r.get('error_type'), 'errors': r.get('observations', {}).get('model_errors', [])}
            for r in rows if r.get('status') == 'execution_error' or r.get('observations', {}).get('model_errors')],
                        'metrics': summarize(rows) if not invalid else None})
        if not invalid:
            valid[(item['round'], item['version'])] = rows
    pairs = []
    for n in range(1, 4):
        if (n, 'v0') in valid and (n, 'v1') in valid:
            pairs.append({'round': n, 'v0': summarize(valid[n, 'v0']), 'v1': summarize(valid[n, 'v1']),
                          'changes_and_regressions': regressions(valid[n, 'v0'], valid[n, 'v1'])})
    distributions = {}
    for v in ('v0', 'v1'):
        distributions[v] = {}
        for key in ('official', 'diagnostic'):
            vals = [pair[v][key]['rate'] for pair in pairs]
            distributions[v][key] = {'per_run': vals, 'mean': mean(vals) if vals and None not in vals else None}
        for key in ('fallback_calls', 'classification_calls', 'llm_calls', 'total_tokens'):
            vals = [pair[v][key] for pair in pairs]
            distributions[v][key] = {'per_run': vals, 'mean': mean(vals) if vals and None not in vals else None,
                                     'median': median(vals) if vals and None not in vals else None}
        for scope in ('latency_all', 'latency_unified'):
            distributions[v][scope] = {}
            for stat in ('mean', 'p95'):
                vals = [pair[v][scope][stat] for pair in pairs]
                distributions[v][scope][stat] = {'per_run': vals, 'mean_of_runs': mean(vals) if vals and None not in vals else None,
                                                'median_of_runs': median(vals) if vals and None not in vals else None}
    write(a.out, {'runs': results, 'valid_pairs': len(pairs), 'pairs': pairs,
                  'paired_run_distributions': distributions,
                  'note': 'p95 uses nearest rank; mean/median of per-run p95 is not pooled p95. 3 runs are descriptive only.'})
    print(a.out)


if __name__ == '__main__':
    main()
