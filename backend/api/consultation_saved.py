"""Explicit, owner-scoped consultation bookmarks and plans using existing memories.
No financial profile writes, LLM calls or DDL. Call publish_actions only after
successful response validation and commit, under ConsultationSessions.checkout.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
from json import dumps
from math import isfinite
import logging
from time import monotonic
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from api.auth import get_current_user
from api.consultation_sessions import sessions, SessionError
from services.account_lock import acquire_account_lock

router = APIRouter()
logger = logging.getLogger(__name__)
ORIGIN = 'finpath_consultation_saved_v1'
TTL = 1800
MAX_ACTIONS = 48
MAX_SAVED = 100
PLAN_TOOLS = {
    'calculate_deposit_maturity', 'calculate_savings_maturity',
    'calculate_loan_schedule', 'calculate_policy_benefit',
}
INPUT_FIELDS = ('principal_krw', 'monthly_contribution_krw', 'term_months', 'annual_rate_pct',
                'tax_rate_pct', 'interest_type', 'contribution_timing', 'repayment_method',
                'rate_kind', 'amount_krw', 'payment_count', 'frequency')
METRIC_FIELDS = {'net_maturity_krw', 'gross_maturity_krw', 'net_interest_krw', 'gross_interest_krw',
                 'principal_krw', 'tax_krw', 'total_principal_krw', 'first_month_payment_krw',
                 'last_month_payment_krw', 'total_payment_krw', 'total_interest_krw',
                 'total_cost_krw', 'amount_krw', 'total_benefit_krw', 'monthly_benefit_krw',
                 'total_support_krw', 'monthly_support_krw', 'estimated_refund_krw',
                 'confirmed_refund_krw', 'monthly_contribution_krw', 'term_months',
                 'nominal_benefit_krw', 'cash_support_krw', 'expense_offset_limit_krw', 'restricted_or_noncash_krw'}


def obj(v): return v if isinstance(v, dict) else {}
def rows(v): return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []
def text(v, limit=400): return v[:limit] if isinstance(v, str) else None

def digest(value):
    return sha256(dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def candidate_key(ref):
    values = [obj(ref).get(k) for k in ('source_task_id', 'source_run_id', 'candidate_id')]
    return '/'.join(values) if all(isinstance(v, str) and v and '/' not in v for v in values) else None


def scalar(v):
    return type(v) is int or (type(v) is float and isfinite(v)) or (isinstance(v, str) and len(v) <= 100)


def _metric_value(v):
    if type(v) is int or (type(v) is float and isfinite(v)): return True
    if isinstance(v, str) and 0 < len(v) <= 100:
        from decimal import Decimal, InvalidOperation
        try: return Decimal(v).is_finite()
        except InvalidOperation: return False
    return False


def _cache(session):
    cache = getattr(session, '_saved_consultation_actions', None)
    if cache is None:
        cache = session._saved_consultation_actions = {}
    now = monotonic()
    for key in list(cache):
        if now - cache[key]['created'] >= TTL: del cache[key]
    return cache


def build_actions(response):
    """Only published candidates; exact candidate+calculation+scenario identity.
    No arbitrary client numbers, no copying full state, no aggregation.
    """
    advice_id = response.get('advice_id')
    if not isinstance(advice_id, str) or not advice_id: return []
    dashboard = obj(response.get('dashboard'))
    cards = rows(response.get('candidate_cards'))
    keys = [candidate_key(c.get('ref')) for c in cards]
    actions = []
    for card, key in zip(cards, keys):
        if not key or keys.count(key) != 1 or card.get('agent') not in ('product', 'policy') or not text(card.get('name')):
            continue
        # This is a reference to a recommendation, not proof of ownership or eligibility.
        candidate = {k: text(card.get(k)) for k in ('name', 'institution_name', 'agent', 'category', 'as_of', 'availability')}
        candidate['candidate_id'] = text(obj(card['ref']).get('candidate_id'), 200)
        candidate['scenario_id'] = text(card.get('scenario_id'), 200)
        plans = []
        calculations = rows(dashboard.get('calculations'))
        for calc in calculations:
            cid = calc.get('calculation_id')
            if (not isinstance(cid, str) or not cid or sum(c.get('calculation_id') == cid for c in calculations) != 1
                or calc.get('tool') not in PLAN_TOOLS or calc.get('scenario_id') != card.get('scenario_id')
                or calc.get('candidate_refs') != [key] or calc.get('feasible') is False
                or (isinstance(card.get('dashboard_calculation_ids'), list) and cid not in card['dashboard_calculation_ids'])):
                continue
            # Every saved metric belongs to this exact verified calculation group.
            metrics = []
            for m in rows(dashboard.get('metrics')):
                if (m.get('dashboard_calculation_id') == cid and m.get('scenario_id') == calc.get('scenario_id')
                    and m.get('name') in METRIC_FIELDS and _metric_value(m.get('value'))):
                    metrics.append({k: deepcopy(m.get(k)) for k in ('metric_id', 'name', 'value', 'unit', 'value_kind', 'amount_basis')})
            if not metrics: continue
            inputs = {k: deepcopy(v) for k, v in obj(calc.get('inputs')).items() if k in INPUT_FIELDS and scalar(v)}
            plans.append({'calculation_id': cid, 'tool': calc['tool'], 'label': text(calc.get('label')), 'inputs': inputs,
                          'metrics': metrics[:40], 'as_of': text(calc.get('as_of')), 'value_kind': text(calc.get('value_kind')),
                          'amount_basis': text(calc.get('amount_basis')), 'assumptions': [text(x, 500) for x in (calc.get('assumptions') or [])[:20] if isinstance(x,str)],
                          'warnings': [text(x, 500) for x in (calc.get('warnings') or [])[:20] if isinstance(x,str)]})
        save_ref = 'save_' + digest([advice_id, key])[:32]
        actions.append({'save_ref': save_ref, 'candidate_key': key, 'advice_id': advice_id, 'candidate': candidate, 'plans': plans})
    return actions[:12]


def publish_actions(session, response):
    cache = _cache(session)
    published = []
    for item in build_actions(response):
        cache[item['save_ref']] = {'created': monotonic(), 'item': deepcopy(item)}
        published.append({'save_ref': item['save_ref'], 'candidate_key': item['candidate_key'],
                          'plan_options': [{'calculation_id': p['calculation_id'], 'label': p['label']} for p in item['plans']]})
    while len(cache) > MAX_ACTIONS:
        del cache[min(cache, key=lambda k: cache[k]['created'])]
    response['saved_item_actions'] = published


def make_saved_payload(item, kind, calculation_id=None):
    candidate = deepcopy(item['candidate'])
    payload = {'origin': ORIGIN, 'status': kind, 'candidate': candidate, 'advice_ref': item['advice_id'],
               'as_of': candidate.get('as_of'), 'decision': '관심 등록' if kind == 'interested' else '예정 계획 등록'}
    if kind == 'planned':
        plans = [p for p in item['plans'] if p['calculation_id'] == calculation_id]
        if len(plans) != 1: raise ValueError('INVALID_CALCULATION')
        payload['plan'] = deepcopy(plans[0])
    elif kind != 'interested' or calculation_id is not None:
        raise ValueError('INVALID_ACTION')
    # Candidate id is a source identity; include institution, category and name to
    # avoid merging different products with similar names. Distinct plan conditions
    # are never silently merged (nor summed). Ignore transient calculation ids.
    identity = [candidate.get(k) for k in ('agent', 'category', 'institution_name', 'name', 'candidate_id')]
    plan = payload.get('plan')
    plan_identity = [candidate.get('scenario_id'), plan['tool'], plan['inputs'], plan['as_of'],
                     [{k: m.get(k) for k in ('name', 'value', 'unit', 'value_kind', 'amount_basis')} for m in plan['metrics']]] if plan else None
    source_ref = 'saved_' + digest([kind, identity, plan_identity])
    memory_type = 'user_preference' if kind == 'interested' else 'user_decision'
    label = ' '.join(x for x in (candidate.get('institution_name'), candidate.get('name')) if x)
    # Existing Supervisor Memory retrieval can use the explicit user preference /
    # decision. It must not treat it as a verified contract or current public rate.
    content = (f'관심 상품/정책: {label}. 관심 등록만 했으며 실제 가입·보유·수혜가 아님. 최신 조건 재확인 필요.' if kind == 'interested'
               else f'사용자가 예정 재무계획으로 저장: {label}. 가정에 따른 계획이며 실제 가입·보유·수혜나 현재 잔액이 아님. 현재 조건 재확인 및 재계산 필요.')
    if plan:
        # The existing Memory normalizer strips structured metadata; carry only
        # selected explicit plan inputs in content, clearly marked as assumptions.
        fields = {'principal_krw':'원금(원)', 'monthly_contribution_krw':'월 납입액(원)',
                  'term_months':'기간(개월)', 'annual_rate_pct':'연이율 가정(%)',
                  'tax_rate_pct':'세율 가정(%)', 'amount_krw':'지원금 가정(원)',
                  'payment_count':'지급 횟수'}
        terms = [f'{fields[k]} {v}' for k,v in plan['inputs'].items() if k in fields]
        if terms: content += ' 이전 상담 가정: ' + ', '.join(terms) + '.'
    return {'memory_type': memory_type, 'content': content, 'source_ref': source_ref,
            'target_ref': candidate['candidate_id'], 'metadata': payload}


def _connect():
    import psycopg
    from psycopg.rows import dict_row
    from agent.memory.postgres_memory_service import PostgresMemoryService
    return psycopg.connect(**PostgresMemoryService().connection_config, row_factory=dict_row)


def _public(row):
    return {'id': str(row['memory_id']), **deepcopy(obj(row['metadata'])),
            'created_at': str(row['created_at'])}


def store_saved(user_id, record):
    from psycopg.types.json import Jsonb
    # Owner scoped lock prevents concurrent check-and-insert duplicates. This uses
    # the existing memories table and its supported user_preference/user_decision types.
    with _connect() as conn, conn.cursor() as cur:
        acquire_account_lock(cur, user_id)
        cur.execute("SELECT memory_id, metadata, created_at FROM memories WHERE user_id=%s AND source_ref=%s AND metadata->>'origin'=%s LIMIT 1", (str(user_id), record['source_ref'], ORIGIN))
        existing = cur.fetchone()
        if existing: return _public(existing)
        cur.execute("SELECT count(*) AS n FROM memories WHERE user_id=%s AND metadata->>'origin'=%s", (str(user_id), ORIGIN))
        if cur.fetchone()['n'] >= MAX_SAVED: raise ValueError('SAVED_LIMIT')
        cur.execute('INSERT INTO memories (memory_id,user_id,memory_type,content,source_ref,target_ref,metadata) SELECT %s,%s,%s,%s,%s,%s,%s WHERE EXISTS (SELECT 1 FROM public.users WHERE id::text=%s) RETURNING memory_id,metadata,created_at',
                    (str(uuid4()), str(user_id), record['memory_type'], record['content'], record['source_ref'], record['target_ref'], Jsonb(record['metadata']), str(user_id)))
        inserted = cur.fetchone()
        if inserted is None:
            raise ValueError('ACCOUNT_DELETED')
        return _public(inserted)


def list_saved(user_id):
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT memory_id,metadata,created_at FROM memories WHERE user_id=%s AND metadata->>'origin'=%s ORDER BY created_at DESC, memory_id LIMIT %s", (str(user_id), ORIGIN, MAX_SAVED))
        return [_public(row) for row in cur.fetchall()]


def remove_saved(user_id, memory_id):
    with _connect() as conn, conn.cursor() as cur:
        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', ('finpath_saved:' + str(user_id),))
        cur.execute("DELETE FROM memories WHERE user_id=%s AND memory_id=%s AND metadata->>'origin'=%s", (str(user_id), str(memory_id), ORIGIN))


def owner(user):
    try: return UUID(str(user['user_id']))
    except (KeyError, TypeError, ValueError): raise HTTPException(401, '로그인 정보를 확인해 주세요.') from None


class SaveRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    consultation_id: str = Field(pattern=r'^consultation_[0-9a-f]{32}$')
    save_ref: str = Field(pattern=r'^save_[0-9a-f]{32}$')
    kind: Literal['interested', 'planned']
    calculation_id: str | None = Field(default=None, max_length=200)


class RemoveRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: UUID


@router.post('/saved-items')
def save_item(body: SaveRequest, current_user=Depends(get_current_user)):
    user_id = owner(current_user)
    try:
        with sessions.checkout(str(user_id), body.consultation_id) as session:
            entry = _cache(session).get(body.save_ref)
            if not entry: raise ValueError('ACTION_EXPIRED')
            record = make_saved_payload(entry['item'], body.kind, body.calculation_id)
            return {'item': store_saved(user_id, record)}
    except SessionError:
        raise HTTPException(409, '상담이 만료되었거나 처리 중입니다. 새 상담에서 다시 선택해 주세요.') from None
    except ValueError as exc:
        message = '저장 한도에 도달했습니다. 기존 관심 상품이나 계획을 삭제해 주세요.' if str(exc) == 'SAVED_LIMIT' else '저장 가능한 후보 또는 계산을 다시 확인해 주세요.'
        raise HTTPException(409, message) from None
    except Exception:
        raise HTTPException(503, '기억 저장소에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요.') from None


@router.get('/saved-items')
def get_saved(current_user=Depends(get_current_user)):
    user_id = owner(current_user)
    try: return {'items': list_saved(user_id)}
    except Exception as exc:
        # Exception messages may contain connection details. Log only a bounded
        # exception class and SQLSTATE for diagnostics.
        error_type = type(exc).__name__
        sqlstate = getattr(exc, 'sqlstate', None)
        logger.warning(
            'Saved items lookup failed: type=%s sqlstate=%s',
            error_type if error_type.isidentifier() else 'unknown',
            sqlstate if isinstance(sqlstate, str) and len(sqlstate) == 5 and sqlstate.isalnum() else 'unavailable',
        )
        raise HTTPException(503, '기억 저장소에 연결하지 못했습니다.') from None


@router.post('/saved-items/remove')
def delete_saved(body: RemoveRequest, current_user=Depends(get_current_user)):
    user_id = owner(current_user)
    try:
        remove_saved(user_id, body.id)
        return {'status': 'removed'}
    except Exception: raise HTTPException(503, '저장 항목을 삭제하지 못했습니다.') from None
