"""Common golden data. Expected values are never passed to agent adapters."""
from __future__ import annotations
import hashlib
import json
import math
import os
import re
from pathlib import Path
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT.parent
REPO = BACKEND.parent
REFLECTION_AGENT = 'reflection_agent'
AGENTS = ('supervisor', 'profile_agent', 'financial_product_agent', 'policy_agent', 'fund_agent', REFLECTION_AGENT, 'final_advice_agent', 'e2e')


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


def validate_pair(questions, answers, label):
    """Validate a question/answer pair without changing or exposing the oracle to an agent."""
    qi = _index(questions, f'{label}/questions.json')
    ai = _index(answers, f'{label}/answers.json')
    if qi.keys() != ai.keys():
        raise ValueError(f'{label}: question/answer case IDs differ')
    cases = []
    for cid, q in qi.items():
        a = ai[cid]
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


def _read_pair(folder):
    """Exactly two JSON files per golden_set. Refuse stray legacy data, do not ignore it."""
    folder = Path(folder)
    extras = sorted(p.name for p in folder.glob('*.json')
                    if p.name not in {'questions.json', 'answers.json'})
    if extras:
        raise ValueError(f'{folder}: unexpected golden JSON files {extras}; migrate or move them outside golden_set')
    return read(folder / 'questions.json'), read(folder / 'answers.json')


def golden_folder(agent, golden_set=None):
    """Canonical golden_set, or a named E2E variant kept next to it."""
    if golden_set is None:
        return ROOT / agent / 'golden_set'
    if agent != 'e2e' or not re.fullmatch(r'[a-z0-9_]{1,40}', golden_set):
        raise ValueError('golden set variants are E2E only')
    return ROOT / agent / 'variant_sets' / golden_set


def load_cases(agent, golden_set=None):
    if agent not in AGENTS:
        raise ValueError('unknown agent')
    if agent == REFLECTION_AGENT:
        from ..reflection_agent.suite import registered_cases
        return registered_cases(ROOT / agent)
    questions, answers = _read_pair(golden_folder(agent, golden_set))
    cases = validate_pair(questions, answers, agent)
    if agent == 'final_advice_agent':
        from ..final_advice_agent.gold_validation import validate_v9_cases
        validate_v9_cases(cases)
    return cases


def append_case(folder, question, answer):
    """Append one validated draft to the canonical pair; never replace an existing ID.

    Catalog generation is a local maintenance operation; do not run concurrent writers.
    Restore the original questions file if publishing the answers file fails.
    """
    folder = Path(folder)
    questions, answers = _read_pair(folder)
    validate_pair(questions, answers, str(folder))
    if question.get('case_id') in {r['case_id'] for r in questions}:
        raise ValueError('case_id exists; never overwrite existing gold')
    new_q, new_a = [*questions, question], [*answers, answer]
    new_cases = validate_pair(new_q, new_a, str(folder))
    if folder.name == 'golden_set' and folder.parent.name == 'final_advice_agent':
        from ..final_advice_agent.gold_validation import validate_v9_cases
        validate_v9_cases(new_cases)
    qp, ap = folder / 'questions.json', folder / 'answers.json'
    old_q, old_a = qp.read_bytes(), ap.read_bytes()
    if json.loads(old_q.decode('utf-8-sig')) != questions or json.loads(old_a.decode('utf-8-sig')) != answers:
        raise ValueError('golden pair changed during append; retry with no concurrent writer')
    write(qp, new_q)
    try:
        write(ap, new_a)
    except BaseException:
        tmp = qp.with_name(qp.name + '.' + uuid4().hex + '.tmp')
        try:
            tmp.write_bytes(old_q)
            os.replace(tmp, qp)
        finally:
            tmp.unlink(missing_ok=True)
        raise


def load_metrics(agent):
    if agent == REFLECTION_AGENT:
        from ..reflection_agent.suite import metric_policy
        return metric_policy()
    obj = read(ROOT / agent / 'metrics.json')
    weights = obj.get('weights')
    if not isinstance(weights, dict) or not weights or any(type(v) not in (float,int) or not math.isfinite(v) or v <= 0 for v in weights.values()) or not math.isclose(sum(weights.values()), 100):
        raise ValueError(f'{agent}: weights must sum to 100')
    if type(obj.get('pass_threshold')) not in (float,int) or not 0 <= obj['pass_threshold'] <= 100:
        raise ValueError(f'{agent}: pass_threshold required')
    return obj
