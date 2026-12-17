"""Pure evaluation functions. Missing/unknown values are not silently converted to zero."""
from __future__ import annotations
import math
import re
from statistics import mean

MISSING = object()


def at(value, path, default=MISSING):
    for key in path.split('.') if path else []:
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and key.isdigit() and int(key) < len(value):
            value = value[int(key)]
        else:
            return default
    return value


def same(actual, expected):
    if actual is MISSING:
        return False
    if type(expected) is bool or type(actual) is bool:
        return type(actual) is type(expected) and actual == expected
    return actual == expected


def check(name, group, passed=None, *, expected=None, actual=None, critical=False, note=None, score=None):
    if passed not in (True, False, None):
        raise ValueError('check state')
    if score is not None and (not math.isfinite(score) or not 0 <= score <= 1):
        raise ValueError('score must be in [0,1]')
    return {'name':name, 'group':group, 'status':'review' if passed is None else 'pass' if passed else 'fail',
            'score': (float(passed) if passed is not None else None) if score is None else score,
            'expected':expected, 'actual':None if actual is MISSING else actual, 'critical':bool(critical), 'note':note}


def na(name, group, note):
    return {**check(name,group,note=note), 'status':'not_applicable'}


def exact(name, group, actual, expected, *, critical=False):
    return check(name, group, same(actual, expected), expected=expected, actual=actual, critical=critical,
                 note='field missing' if actual is MISSING else None)


def set_metrics(actual, required, allowed=None):
    actual, required = set(actual), set(required)
    allowed = required if allowed is None else set(allowed) | required
    p = len(actual & allowed)/len(actual) if actual else (1.0 if not required else 0.0)
    r = len(actual & required)/len(required) if required else 1.0
    return {'precision':p, 'recall':r, 'f1':2*p*r/(p+r) if p+r else 0.0,
            'missing':sorted(required-actual), 'unexpected':sorted(actual-allowed)}


def ranked_metrics(ids, relevant, optimal=(), *, k=3, complete=True, grades=None):
    if type(k) is not int or k < 1: raise ValueError('k must be positive')
    ids = list(ids)[:k]  # duplicate occupies a slot, never earns extra credit
    relevant, optimal = set(relevant), set(optimal)
    hits = len(set(ids) & relevant)
    out = {f'hit@{k}':float(bool(hits)) if relevant else None,
           f'recall@{k}':hits/len(relevant) if relevant and complete else None,
           f'precision@{k}':hits/k if relevant and complete else None,
           'optimal_hit@1':float(bool(ids and ids[0] in optimal)) if optimal and complete else None,
           f'ndcg@{k}':None}
    if complete and grades:
        seen=set(); vals=[]
        for pid in ids:
            vals.append(0 if pid in seen else grades.get(pid,0));seen.add(pid)
        dcg=lambda vs:sum((2**v-1)/math.log2(i+2) for i,v in enumerate(vs))
        ideal=dcg(sorted(grades.values(),reverse=True)[:k])
        out[f'ndcg@{k}']=dcg(vals)/ideal if ideal else None
    return out


def matches_any(text, patterns):
    normalized=re.sub(r'(?<=\d),(?=\d)|\s+', '', text)
    return any(re.search(p, normalized, re.I) is not None for p in patterns)


def aggregate(checks, weights):
    groups={}
    for group in weights:
        scores=[c['score'] for c in checks if c['group']==group and c.get('score') is not None and c.get('include_in_score', True)]
        groups[group]=mean(scores)*100 if scores else None
    w=sum(weights[g] for g,s in groups.items() if s is not None)
    score=sum(weights[g]*s for g,s in groups.items() if s is not None)/w if w else None
    return (round(score,4) if score is not None else None), groups


def percentile(vals, q):
    if not vals: return None
    vals=sorted(vals)
    return vals[max(0,math.ceil(q*len(vals))-1)]


def usage_total(rows, calls):
    """Sum complete observed API usage only; never infer missing usage as zero."""
    if type(calls) is not int or calls < 0 or not isinstance(rows, (list, tuple)) or len(rows) != calls:
        return None
    if any(not isinstance(r, dict) or type(r.get('total_tokens')) is not int or r['total_tokens'] < 0 for r in rows):
        return None
    return sum(r['total_tokens'] for r in rows)

