"""Explicit existing-contract registration: prepare only, never write a profile.

The same Phase 2 literal report parser, Phase 3 draft validator, version seal,
and existing optional approval endpoint own all financial-record semantics.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import logging
import re

from agent.consultation.reported_contracts import current_status_quote, state_blocked
from agent.supervisor.services.contract_intake import extract_report, profile_match, UNCERTAIN
from agent.profile.contract_registration import KIND, proposal_draft, make_suggestion, saved_collection
from agent.profile.contract_terms import standalone_contract_terms

logger = logging.getLogger(__name__)

STATEMENT_FIELD = 'profile_update_statement'
CONTRACT_ACTION = 'explicit_contract_registration'
CANCEL_ACTION = 'explicit_profile_update_cancelled'
NONBLOCKING_ACTIONS = frozenset({CONTRACT_ACTION, CANCEL_ACTION})

# Only a standalone, affirmative storage request. Mixed advice, changes to an
# existing account, opening a new account and hypothetical reports stay on the
# existing semantic/approval paths. The action is proposal-only, never consent.
_CONTRACT = re.compile(r'적금|예금|대출|저축계좌|도약계좌|희망계좌|통장|지원금|지원사업|지원정책')
_SAVE = re.compile(r'(?:저장|등록|기록)\s*(?:을\s*)?(?:해\s*(?:줘|주세요|주십시오|주실래요|주시면\s*좋겠어요)|해요|부탁(?:해요|합니다|해)?|하고\s*싶(?:어|어요|습니다)|하자|요)?\s*[.!?。]*$')
_OTHER = re.compile(r'추천|비교|계산|검색|조회|갈아타|해지|삭제|수정|갱신|변경|신청|신규|새로운|새\s*(?:적금|예금|대출)|가입\s*(?:해\s*줘|해\s*주세요|시켜)|월급|연봉|소득|생활비|목표|계좌\s*번호|주민\s*번호')
_NO_SAVE = re.compile(r'(?:저장|등록|기록)\s*(?:하지|말|안\s*해|안\s*할|금지|못)|(?:저장|등록|기록)[가-힣\s]{0,12}(?:하지\s*말|필요\s*없)|(?:안|못)\s*(?:저장|등록|기록)|취소')
_CANCEL = re.compile(r'\s*(?:취소(?:해\s*줘|해\s*주세요|할게요|할래요)?|그만(?:할게요|할래요)?|(?:저장|등록|기록)\s*(?:하지\s*마|하지\s*마세요|안\s*할래요|안\s*할게요))\s*[.!?。]*\s*')

DETAILS_PROMPT = ('어떤 보유 금융계약을 프로필에 등록할지 확인해 주세요. '
                  '정확한 상품·정책 이름, 현재 실제 가입·이용·수혜 중인지, '
                  '알고 있는 납입액이나 금액을 포함해 저장 요청 전체를 다시 적어 주세요. '
                  '계좌번호 등 민감정보는 입력하지 마세요.')

MESSAGES = {
    'suggested': '등록할 계약 정보를 확인했습니다. 아래 등록 제안을 확인하고 승인하면 프로필에 저장됩니다. 아직 저장하지 않았습니다.',
    'details_required': DETAILS_PROMPT,
    'duplicate_or_conflict': '기존 프로필에 동일하거나 유사한 계약이 있어 새 계약을 자동 추가하지 않았습니다. 기존 등록 정보를 확인해 주세요.',
    'unavailable': '현재 프로필의 계약 목록과 버전을 확인하지 못해 등록 제안을 만들 수 없습니다. 저장된 정보는 변경하지 않았습니다. 프로필 상태를 확인한 뒤 다시 요청해 주세요.',
    'cancelled': '프로필 변경 요청을 취소했습니다. 저장된 정보는 변경하지 않았습니다.',
}


def is_explicit_contract_request(text):
    if not isinstance(text, str) or not 0 < len(text) <= 6000:
        return False
    return bool(_CONTRACT.search(text) and _SAVE.search(text)
                and not re.search(r'(?:저장|등록|기록)\s*[?？]\s*$', text)
                and not (_OTHER.search(text) or _NO_SAVE.search(text)
                         or state_blocked(text) or re.search(UNCERTAIN, text)))


def is_profile_restatement(text):
    """Require a new explicit command; a bare amount or yes is never consent."""
    return (isinstance(text, str) and bool(re.search(r'저장|등록|기록|프로필\s*(?:변경|수정|갱신)', text))
            and not _NO_SAVE.search(text))


def is_cancelled(text):
    return isinstance(text, str) and bool(_CANCEL.fullmatch(text))


def registration_report(text, turn_id, registry=None):
    """A current, named, single report. Unknown terms are not fabricated.

    The whole utterance is a standalone registration of one contract, so its
    labelled terms belong to that contract even in a separate clause.
    """
    if not is_explicit_contract_request(text) or not turn_id:
        return None
    report = extract_report(text, turn_id, registry)
    if not report or not report.get('reported_name'):
        return None
    kind = report.get('product_type')
    if kind not in KIND or not current_status_quote(kind, text):
        return None
    if kind == 'loan':
        # Same supported subtypes as the existing contract draft service.
        if sum(label in report['reported_name'] for label in ('전세', '신용', '주택담보')) != 1:
            return None
    for field, fact in standalone_contract_terms(text, kind, turn_id).items():
        report['fields'].setdefault(field, fact)
    return report


def prepare_registration(text, turn_id, consultation_id, reader, *, budget=None):
    """Read exactly one owner-scoped collection/version and seal a proposal.

    No catalogue lookup, model call, DB registration, or approval takes place.
    `reader` is the existing authenticated versioned snapshot port.
    """
    report = registration_report(text, turn_id)
    if report is None:
        return 'details_required', None
    field = KIND[report['product_type']]
    path = 'financial_profile.' + field
    if not callable(reader) or (budget is not None and budget.remaining() < 5):
        return 'unavailable', None
    from agent.supervisor.services.profile_change_version import validate_change_snapshot
    try:
        snapshot = validate_change_snapshot(reader([path]), [path])
        if saved_collection(snapshot, field) is None:
            raise ValueError('CONTRACT_COLLECTION_UNVERIFIED')
        records = (snapshot.get('financial_profile') or {}).get(field)
        # Phase 3 already requires the Phase 2 profile-match proof. Build it from
        # the actual authenticated snapshot; a never-saved collection is 'missing'.
        matched = deepcopy(report)
        matched['profile_match'] = profile_match(report, {
            'field_status': {path: 'missing' if records is None else 'available'},
            'profile': {'financial_profile': {field: records}},
        })
        if records is not None and matched['profile_match']['status'] != 'no_matching_loaded_record':
            return 'duplicate_or_conflict', None
        matched['public_reference'] = {'status': 'not_requested', 'facts': []}
        source = {
            'turn_id': turn_id,
            'consultation_context': {'reported_contracts_v2': {
                'source_turn_id': turn_id,
                'source_digest': sha256(text.encode('utf-8')).hexdigest(),
                'records': [matched],
            }},
        }
        draft = proposal_draft(source, text, reextract=registration_report)
        if draft is None:
            return 'details_required', None
        proposal = make_suggestion(draft, snapshot, consultation_id)
        if proposal is None:
            return 'duplicate_or_conflict', None
        return 'suggested', proposal
    except Exception as exc:
        # No private values or raw service exceptions leave this boundary; the
        # type alone separates a code defect from an unavailable database.
        logger.warning('Explicit contract registration unavailable: %s', type(exc).__name__)
        # Do not replace a failed read with an assumed empty snapshot.
        return 'unavailable', None


def single_statement_question(rows, *, status='pending', fields=(STATEMENT_FIELD,)):
    """Only an isolated, server-issued restatement question may be resumed."""
    rows = list(rows or [])
    if len(rows) != 1:
        return None
    q = rows[0]
    if (isinstance(q, dict) and q.get('status') == status
            and q.get('target') == 'supervisor' and q.get('scenario_id') is None
            and q.get('fields') in [[field] for field in fields] and isinstance(q.get('id'), str)):
        return q
    return None


def normalize_statement_reply(question, answers, pending):
    """Promote only the exact issued text-form answer to the current utterance.

    It then passes the normal API and graph input guardrails and clarification
    validator. A conflict or unrelated answer keeps the ordinary rejection path.
    """
    from agent.consultation.context import RESTATEMENTS
    q = single_statement_question(pending, fields=tuple(RESTATEMENTS))
    if q is None or not isinstance(answers, dict) or set(answers) != {q['id']}:
        return question
    values = answers[q['id']]
    if not isinstance(values, dict) or set(values) != set(q['fields']):
        return question
    from agent.consultation.clarification import SYNTHETIC
    if question not in SYNTHETIC:
        return question
    text = values[q['fields'][0]]
    if isinstance(text, str) and 0 < len(text.strip()) <= 500 and '\x00' not in text and text.strip() not in SYNTHETIC:
        return text.strip()
    return question
