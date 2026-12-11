"""Common golden data. Expected values are never passed to agent adapters."""
from __future__ import annotations
import hashlib
import json
import math
import os
from pathlib import Path
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT.parent
REPO = BACKEND.parent
AGENTS = ('supervisor', 'profile_agent', 'financial_product_agent', 'policy_agent', 'fund_agent', 'final_advice_agent', 'e2e')


def _json_default(value):
    if isinstance(value, (date, datetime, UUID, Path, Decimal)):
        return str(value)
    if hasattr(value, 'model_dump'):
        return value.model_dump(mode='json')
    raise TypeError(f'not JSON serializable: {type(value).__name__}')


def safe_json(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=_json_default, allow_nan=False))


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + uuid4().hex + '.tmp')
    try:
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=_json_default, allow_nan=False) + '\n', encoding='utf-8')
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=_json_default, allow_nan=False).encode()).hexdigest()


def _index(rows, name):
    if not isinstance(rows, list):
        raise ValueError(f'{name}: JSON array required')
    result = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('case_id'), str) or not row['case_id'].strip() or row['case_id'] in result:
            raise ValueError(f'{name}: invalid or duplicate case_id')
        result[row['case_id']] = row
    return result


def load_cases(agent):
    if agent not in AGENTS:
        raise ValueError('unknown agent')
    folder = ROOT / agent / 'golden_set'
    cases, seen = [], set()
    for prefix in ('', 'imported_', 'catalog_'):
        qp, ap = folder / (prefix+'questions.json'), folder / (prefix+'answers.json')
        if prefix and not qp.exists() and not ap.exists():
            continue
        questions, answers = _index(read(qp), qp.name), _index(read(ap), ap.name)
        if questions.keys() != answers.keys():
            raise ValueError(f'{agent}/{prefix}: question/answer case IDs differ')
        for cid, q in questions.items():
            a = answers[cid]
            if cid in seen:
                raise ValueError(f'{agent}: duplicate case {cid}')
            seen.add(cid)
            if not isinstance(q.get('question'), str) or not q['question'].strip() or not isinstance(q.get('input'), dict):
                raise ValueError(f'{cid}: question/input required')
            if q.get('kind') is None or set(q) & {'expected', 'evaluation', 'forbidden'}:
                raise ValueError(f'{cid}: kind required; do not put answers in questions')
            if not isinstance(a.get('expected'), dict):
                raise ValueError(f'{cid}: expected object required')
            if a.get('gold_status') not in {'draft','review_required','approved','frozen','deprecated'}:
                raise ValueError(f'{cid}: invalid gold_status')
            if set(a) & {'question', 'input', 'kind', 'modes'}:
                raise ValueError(f'{cid}: input must stay in questions')
            if not set(q.get('modes', [])) <= {'fixture','live'} or not q.get('modes'):
                raise ValueError(f'{cid}: modes required')
            if a.get('evaluation_as_of'):
                date.fromisoformat(a['evaluation_as_of'])
            cases.append({**q, **a})
    return cases


def load_metrics(agent):
    obj = read(ROOT / agent / 'metrics.json')
    weights = obj.get('weights')
    if not isinstance(weights, dict) or not weights or any(type(v) not in (float,int) or not math.isfinite(v) or v <= 0 for v in weights.values()) or not math.isclose(sum(weights.values()), 100):
        raise ValueError(f'{agent}: weights must sum to 100')
    if type(obj.get('pass_threshold')) not in (float,int) or not 0 <= obj['pass_threshold'] <= 100:
        raise ValueError(f'{agent}: pass_threshold required')
    return obj
