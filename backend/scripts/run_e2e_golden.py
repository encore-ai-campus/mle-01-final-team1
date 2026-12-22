"""API-based, non-mutating E2E golden runner for the Q1-Q9 synthetic accounts.

Run from backend/ with:
    uv run python scripts/run_e2e_golden.py --dry-run
    uv run python scripts/run_e2e_golden.py --run

Requires E2E_SEED_PASSWORD (password of already-created synthetic users).
This does NOT create accounts, approve profile changes, or grade subjective answers.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

DEFAULT_GOLDEN = Path(__file__).resolve().parents[2] / 'data/evaluation/e2e_golden_cases_v2.csv'
RETIRED_V1 = DEFAULT_GOLDEN.parent / 'archive/e2e_v1/e2e_golden_cases.csv'


def read_json_array(raw: str) -> list:
    value = json.loads(raw or '[]')
    if not isinstance(value, list):
        raise ValueError('Expected a JSON list in the golden CSV')
    return value


def post(base: str, endpoint: str, payload: dict, token: str | None, timeout: int) -> tuple[int, dict]:
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    req = Request(base + endpoint, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                  headers=headers, method='POST')
    try:
        with urlopen(req, timeout=timeout) as response:
            body = response.read().decode('utf-8')
            return response.status, json.loads(body)
    except HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            detail = {'detail': 'HTTP request failed'}
        return exc.code, detail


def map_field(field: str, specs: list[dict], calc: dict, case_id: str) -> int | str | None:
    """Only map fields whose meaning is unambiguous from their API keys.

    Unrecognized fields are deliberately not guessed. Add entries here only after
    examining the real API's pending_input field names for that case.
    """
    key = field.lower()
    by_case = {
        'Q1': {
            'monthly_contribution_krw': 500000, 'monthly_savings_krw': 500000,
            'monthly_saving_krw': 500000, 'monthly_saving_amount_krw': 500000,
            'term_months': 24, 'saving_term_months': 24, 'duration_months': 24,
            'initial_savings_krw': 0, 'initial_assets_krw': 0, 'current_savings_krw': 0,
        },
        'Q2': {
            'emergency_reserve_krw': 3000000, 'emergency_fund_krw': 3000000,
            'deposit_principal_krw': 7000000, 'deposit_amount_krw': 7000000,
            'deposit_total_krw': 10000000, 'term_months': 12,
            'deposit_term_months': 12, 'holding_period_months': 12,
        },
        'Q3': {
            'jeonse_deposit_krw': 150000000, 'housing_deposit_krw': 150000000,
            'deposit_amount_krw': 150000000, 'own_funds_krw': 50000000,
            'available_assets_krw': 50000000, 'existing_debt_krw': 0,
            'owns_home': False, 'contract_signed': False,
        },
    }
    if key in by_case.get(case_id, {}):
        return by_case[case_id][key]
    return None


def fields_from_pending(pending: list, case_id: str, calc: dict) -> tuple[dict, list]:
    answers: dict[str, dict[str, int | float | str | bool]] = {}
    unresolved: list[dict] = []
    for q in pending:
        if not isinstance(q, dict) or q.get('status') not in (None, 'pending'):
            continue
        qid = q.get('id')
        fields = q.get('fields') or []
        if not isinstance(qid, str) or not isinstance(fields, list):
            unresolved.append({'question_id': qid, 'reason': 'invalid_pending_schema'})
            continue
        part = {}
        for field in fields:
            if not isinstance(field, str):
                unresolved.append({'question_id': qid, 'field': str(field), 'reason': 'invalid_field'})
                continue
            value = map_field(field, q.get('field_specs') or [], calc, case_id)
            if value is None:
                unresolved.append({'question_id': qid, 'field': field, 'reason': 'unmapped_field',
                                   'question_text': q.get('question', '')})
            else:
                part[field] = value
        if part:
            answers[qid] = part
    return answers, unresolved


def compact_response(response: dict) -> dict:
    public = response.get('response') or {}
    execution = response.get('execution') or {}
    return {
        'consultation_id': response.get('consultation_id'),
        'status': response.get('status'),
        'error_code': response.get('error_code'),
        'answer': public.get('answer'),
        'questions': public.get('questions'),
        'candidate_cards': public.get('candidate_cards'),
        'comparisons': public.get('comparisons'),
        'dashboard': public.get('dashboard'),
        'pending_input': response.get('pending_input'),
        'final_advice_validation': (response.get('final_advice') or {}).get('validation')
            if isinstance(response.get('final_advice'), dict) else None,
        'execution': {
            'elapsed_ms': execution.get('elapsed_ms'), 'llm_calls': execution.get('llm_calls'),
            'tasks': execution.get('tasks'), 'candidate_delivery': execution.get('candidate_delivery'),
            'clarification_origin': execution.get('clarification_origin'),
        },
    }


def run() -> int:
    parser = argparse.ArgumentParser(description='E2E Q1-Q9 golden API runner (no profile writes)')
    parser.add_argument('--golden', type=Path, default=DEFAULT_GOLDEN)
    parser.add_argument('--allow-retired-v1', action='store_true',
                        help='Historical v1 reproduction only; never use for a new baseline')
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--out', type=Path, default=Path('data/evaluation/results'))
    parser.add_argument('--timeout', type=int, default=180)
    parser.add_argument('--only', nargs='*', help='Optional test IDs, e.g. Q1 Q2 or Q5 Q6')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--dry-run', action='store_true', help='Validate CSV; no API calls')
    mode.add_argument('--run', action='store_true', help='Call live API and write results')
    args = parser.parse_args()
    if args.golden.name == RETIRED_V1.name and not args.allow_retired_v1:
        parser.error('E2E v1 is retired. Use the default v2 golden, or --allow-retired-v1 only for historical reproduction.')
    target = urlparse(args.base_url)
    if target.scheme != 'http' or target.hostname not in ('127.0.0.1', 'localhost'):
        parser.error('Default safety restriction: only http://127.0.0.1 or http://localhost supported')
    with args.golden.open('r', encoding='utf-8-sig', newline='') as handle:
        rows = list(csv.DictReader(handle))
    required = ('test_id', 'first_user_message', 'synthetic_account_email',
                'followup_user_messages_json', 'expected_calculations_json', 'session_group')
    if not rows or any(not all(k in r for k in required) for r in rows):
        parser.error('Golden CSV header missing expected columns or contains no rows')
    for row in rows:
        read_json_array(row['followup_user_messages_json'])
        json.loads(row['expected_calculations_json'])
    if args.only:
        selected = set(args.only)
        rows = [r for r in rows if r['test_id'] in selected]
        if 'Q6' in selected and not any(r['test_id'] == 'Q5' for r in rows):
            parser.error('Q6 requires Q5 in the same run; use --only Q5 Q6')
    if not rows:
        parser.error('No matching scenarios')
    print(f'Scenarios: {", ".join(r["test_id"] for r in rows)}')
    if args.dry_run:
        print('DRY RUN PASS: CSV parsed; no account login, API calls, or DB changes')
        return 0

    password = os.environ.get('E2E_SEED_PASSWORD')
    if not password:
        parser.error('E2E_SEED_PASSWORD is not set. Use the password assigned to existing synthetic users.')
    run_stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out_dir = args.out / run_stamp
    out_dir.mkdir(parents=True, exist_ok=False)
    sessions: dict[str, str] = {}
    completed_cases: dict[str, str] = {}
    results: list[dict] = []
    for case in rows:
        cid = case['test_id']
        group = case['session_group'] or cid
        prerequisite = (case.get('depends_on') or '').removesuffix('_same_session')
        if prerequisite and (group not in sessions or completed_cases.get(prerequisite) != group):
            entry = {'test_id': cid, 'status': 'blocked_dependency',
                     'reason': 'prior_case_not_completed_in_same_session', 'depends_on': prerequisite}
            results.append(entry)
            print(f'{cid}: BLOCKED (dependent session missing)')
            continue
        try:
            code, auth = post(args.base_url, '/api/auth/login',
                              {'email': case['synthetic_account_email'], 'password': password}, None, args.timeout)
            if code != 200 or not isinstance(auth.get('access_token'), str):
                results.append({'test_id': cid, 'status': 'auth_failed', 'http_status': code,
                                'reason': 'Verify seeded account and E2E_SEED_PASSWORD'})
                print(f'{cid}: AUTH FAILED ({code})')
                continue
            token = auth['access_token']
            history = []
            initial = {'message': case['first_user_message'], 'request_profile_confirmation': False}
            if group in sessions:
                initial['consultation_id'] = sessions[group]
            started = time.perf_counter()
            code, resp = post(args.base_url, '/api/chat', initial, token, args.timeout)
            if code != 200:
                results.append({'test_id': cid, 'status': 'chat_http_failed', 'http_status': code,
                                'response_detail': resp.get('detail', '')})
                print(f'{cid}: CHAT HTTP FAILED ({code})')
                continue
            history.append({'request_type': 'initial', 'http_status': code,
                            'result': compact_response(resp)})
            consultation_id = resp.get('consultation_id')
            if isinstance(consultation_id, str):
                sessions[group] = consultation_id
            followups = read_json_array(case['followup_user_messages_json'])
            next_followup = 0
            blocker = None
            for _ in range(8):
                if resp.get('status') != 'waiting_for_user':
                    break
                pending = resp.get('pending_input') or []
                if not pending:
                    blocker = 'waiting_for_user_without_pending_input (may require confirmation)'
                    break
                if next_followup >= len(followups):
                    blocker = 'no_more_scripted_followups'
                    break
                answers, unresolved = fields_from_pending(pending, cid,
                                      json.loads(case['expected_calculations_json']))
                if unresolved:
                    blocker = 'unmapped_pending_fields'
                    history[-1]['unresolved_fields'] = unresolved
                    break
                if not answers:
                    blocker = 'no_mappable_pending_fields'
                    break
                message = followups[next_followup]
                next_followup += 1
                body = {'message': message, 'consultation_id': consultation_id,
                        'clarification_reply': True, 'answers': answers,
                        'request_profile_confirmation': False}
                code, resp = post(args.base_url, '/api/chat', body, token, args.timeout)
                if code != 200:
                    blocker = f'followup_http_{code}'
                    history.append({'request_type': 'followup', 'http_status': code,
                                    'response_detail': resp.get('detail', '')})
                    break
                history.append({'request_type': 'followup', 'http_status': code,
                                'result': compact_response(resp)})
            duration_ms = round((time.perf_counter() - started) * 1000)
            status = resp.get('status')
            final = compact_response(resp)
            if blocker:
                status = 'blocked_followup'
            if status in ('completed', 'partial') and not blocker and group in sessions:
                completed_cases[cid] = group
            entry = {'test_id': cid, 'session_group': group,
                     'consultation_id': consultation_id, 'status': status,
                     'blocker': blocker, 'duration_ms_client': duration_ms,
                     'turn_count': len(history), 'scripted_followups_sent': next_followup,
                     'final_response': final, 'turns': history,
                     'grading_status': 'NOT_GRADED',
                     'grading_note': 'HTTP status, agent validation and golden correctness are distinct. Human/LLM rubric judge not implemented.'}
            results.append(entry)
            print(f'{cid}: {status} | turns={len(history)} | {duration_ms}ms' +
                  (f' | {blocker}' if blocker else ''))
        except (URLError, TimeoutError, ValueError, KeyError, TypeError) as exc:
            results.append({'test_id': cid, 'status': 'runner_error',
                            'error_type': type(exc).__name__})
            print(f'{cid}: RUNNER ERROR ({type(exc).__name__})')

    (out_dir / 'raw_results.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
    summary_fields = ['test_id', 'status', 'blocker', 'turn_count', 'duration_ms_client',
                      'final_advice_validation', 'llm_calls', 'answer', 'grading_status']
    with (out_dir / 'summary.csv').open('w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.DictWriter(handle, summary_fields)
        writer.writeheader()
        for r in results:
            final = r.get('final_response') or {}
            exe = final.get('execution') or {}
            writer.writerow({'test_id': r['test_id'], 'status': r['status'],
                             'blocker': r.get('blocker') or r.get('reason') or '',
                             'turn_count': r.get('turn_count', 0),
                             'duration_ms_client': r.get('duration_ms_client', ''),
                             'final_advice_validation': final.get('final_advice_validation'),
                             'llm_calls': exe.get('llm_calls'),
                             'answer': final.get('answer') or '',
                             'grading_status': r.get('grading_status', 'NOT_GRADED')})
    print(f'Output: {out_dir}')
    print('NOTE: These are observed execution results, NOT golden scores.')
    return 0 if all(r.get('status') in ('completed', 'partial') for r in results) else 2


if __name__ == '__main__':
    sys.exit(run())
