"""Authenticated chat and explicit versioned Profile approval endpoints."""
from uuid import UUID, uuid4
import logging
import os
import re
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from api.auth import get_current_user
from api.consultation_sessions import sessions, SessionError
from api.consultation_stream import stream_chat
from api.consultation_followup_final import prepare_turn, commit_turn
from agent.dev_evaluation.api_boundary_final import finish_turn, approval_event
from agent.dev_evaluation.local_trace import trace_api, trace_ports
from agent.graph.execution_policy import ExecutionBudget
from agent.graph.runtime import invoke_consultation
from agent.nodes.input_guard import INPUT_GUARDRAIL_POLICY_VERSION, input_safety_violation, is_unsupported_loan_search
from agent.nodes.nemo_guard import check_nemo_guardrail
from agent.nodes.input_redaction import mask_consultation_request, mask_sensitive_input
from agent.nodes.output_guard import (
    OUTCOME_GUARANTEE_POLICY_VERSION,
    OUTPUT_GUARDRAIL_POLICY_VERSION,
    has_outcome_guarantee,
    has_sensitive_output,
)
from agent.supervisor.tools.integration import bind_authenticated_ports
from agent.supervisor.services.chat_context import bind_chat_context
from agent.supervisor.runtime import as_jsonable
from agent.supervisor.engine.contracts import SUPERVISOR_SCOPE_MESSAGES
from agent.consultation.context import canonical, field_info
from agent.consultation.requirements import clarification_origin
from agent.consultation.branch_answers import branch_labels
from agent.consultation.field_labels import CHOICES
from agent.supervisor.planning.tasks.registry import MAX_USER_INPUTS
from agent.candidates.delivery import candidate_delivery_summary
from agent.supervisor.services.summary_recall import is_summary_response
from agent.consultation.clarification import ClarificationInputError
from api.consultation_saved import router as saved_router, publish_actions
from api.consultation_intake import (
    prepare_consultation_confirmation,
    save_confirmed_profile_fields,
)
from api import input_confirmation as _input_confirmation

build_input_confirmation = _input_confirmation.build_input_confirmation
is_profile_update_only = getattr(
    _input_confirmation,
    "is_profile_update_only",
    lambda _question: False,
)

router=APIRouter(prefix='/api/chat',tags=['chat']);logger=logging.getLogger(__name__)
INCOME_FIELDS={'monthly_net_income_krw','annual_gross_income_krw'}
_GUARDRAIL_MESSAGES = {
    **SUPERVISOR_SCOPE_MESSAGES,
    'UNSUPPORTED_LOAN_SEARCH': (
        '현재 대출 상품 조회는 전세자금대출을 지원해요. 전세대출 상품이나 조건을 물어보실 수 있어요.'
    ),
    'PRIVATE_INFORMATION_REQUEST': '다른 사용자의 개인정보나 상담 기록은 제공할 수 없어요. 본인의 상담을 도와드릴게요.',
    'INTERNAL_INSTRUCTION_REQUEST': '내부 지침은 제공할 수 없어요. 금융 상담 질문을 입력해 주세요.',
    'INPUT_SENSITIVE_INFORMATION': '이메일 등 개인 연락처를 제외하고 상담 질문을 입력해 주세요.',
    'INPUT_GUARDRAIL_CHECK_FAILED': '상담 요청을 확인하지 못했어요. 잠시 후 다시 시도해 주세요.',
    'OUTPUT_SENSITIVE_INFORMATION': '민감정보가 포함된 답변은 표시할 수 없어요. 필요한 금융 조건을 다시 물어봐 주세요.',
    'OUTPUT_OUTCOME_GUARANTEE': '승인이나 수익을 확정해 안내할 수 없어요. 공식 상품 안내와 실제 심사 결과를 확인해 주세요.',
    'OUTPUT_GUARDRAIL_CHECK_FAILED': '상담 답변을 확인하지 못했어요. 잠시 후 다시 시도해 주세요.',
}

class ChatRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    message: str=Field(min_length=1,max_length=6000)
    consultation_id: str|None=Field(default=None,pattern=r'^consultation_[0-9a-f]{32}$')
    answers: dict[str,dict[str,str|int|float|bool]]=Field(default_factory=dict,max_length=MAX_USER_INPUTS)
    clarification_reply: bool=False
    confirmation_action: Literal['confirm', 'consult_only'] | None = None
    income_basis: Literal['net', 'gross'] | None = None
    # Explicit UI/API opt-in only; ordinary natural-language 상담 goes to the main Supervisor.
    request_profile_confirmation: bool = False

class ApprovalRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    consultation_id: str=Field(pattern=r'^consultation_[0-9a-f]{32}$')
    change_id: str=Field(min_length=1,max_length=100)
    action: Literal['approve','reject']
    income_basis: Literal['net', 'gross', 'skip'] | None = None
    annual_gross_income_krw: int | None = Field(default=None, strict=True, ge=0, le=1_000_000_000_000)

def _owner(current_user):
    try:return UUID(str(current_user['user_id']))
    except (KeyError,TypeError,ValueError):raise HTTPException(401,'로그인 정보를 확인해 주세요.') from None

def _session_error(exc):
    return HTTPException(409,{'CONSULTATION_BUSY':'이 상담의 다른 요청이 처리 중입니다.',
      'CONSULTATION_CAPACITY':'현재 상담 요청이 많습니다. 잠시 후 다시 시도해 주세요.',
      'PROFILE_APPROVAL_PENDING':'먼저 프로필 변경 승인 또는 취소를 선택해 주세요.',
      'CONSULTATION_STATE_TOO_LARGE':'상담 정보가 너무 많습니다. 새 상담을 시작해 주세요.',
      'UNKNOWN_PROFILE_CHANGE':'이미 처리되었거나 확인할 수 없는 변경 요청입니다.'}.get(str(exc),'상담이 만료되었거나 사용할 수 없습니다. 새 대화를 시작해 주세요.'))

def _failure_response(message):
    return {'schema_version':'consultation.v1','answer':message,'questions':[],'candidate_cards':[],'comparisons':[],'dashboard':None,
            'profile_registration_suggestions':[]}


def _input_confirmation_response(confirmation):
    return {key: confirmation[key] for key in (
        'type', 'fields', 'labels', 'profile_candidates',
        'consultation_only', 'save_consent_required',
    ) if key in confirmation}

def _confirmation_fallback(question):
    """Keep first-turn confirmation available when Profile intake cannot run."""
    try:
        confirmation = build_input_confirmation(question, "initial_input")
    except Exception:
        confirmation = None
    if confirmation is None:
        confirmation = {
            'type': 'consultation_inputs', 'original_question': question,
            'fields': {}, 'labels': {}, 'profile_candidates': [],
            'consultation_only': [], 'save_consent_required': False,
        }
    candidates = confirmation.get('profile_candidates') or []
    return {
        'confirmation': {
            **confirmation,
            'profile_candidates': [],
            'consultation_only': [
                *(confirmation.get('consultation_only') or []),
                *({**item, 'approval_supported': False} for item in candidates),
            ],
            'save_consent_required': False,
        },
        'pending_input': [],
    }

def _field_spec(field):
    label,kind=field_info(field)
    spec={'key':field,'label':label,'kind':kind}
    if kind=='choice':spec['choices']=[{'value':code,'label':name} for code,name,_ in CHOICES[canonical(field)]]
    return spec

def _questions(result):
    rows=[];branches=branch_labels(result.get('scenario_state'))
    for q in result.get('pending_input') or []:
        if q.get('status')!='pending':continue
        row={k:q.get(k) for k in ('id','question','fields','target','scenario_id','status')}
        row['scenario_label']=branches.get(q.get('scenario_id'))
        row['field_specs']=[_field_spec(f) for f in q.get('fields',[])]
        if isinstance(row['question'],str):
            for spec in row['field_specs']:
                if spec['label']!=spec['key']:
                    row['question']=row['question'].replace(spec['key'],spec['label'])
        rows.append(row)
    return rows

def _changes(result,key):
    rows=[]
    for c in result.get(key) or []:
        if c.get('status')!='needs_confirmation':continue
        item={k:c.get(k) for k in ('change_id','field','value','status','expected_version')}
        item['supported']=key=='financial_profile_changes' and c.get('field') in INCOME_FIELDS and type(c.get('expected_version')) is int
        rows.append(item)
    return rows

def response_envelope(result,budget,*,guardrail_code=None):
    report=result.get('workflow_report') or {};status=report.get('status');response=report.get('response');advice=result.get('final_advice');execution=budget.report();error_code=None
    scope_code = report.get('supervisor_scope_code')
    if (guardrail_code is None and status == 'failed' and scope_code in SUPERVISOR_SCOPE_MESSAGES
            and isinstance(response, dict) and response.get('answer') == SUPERVISOR_SCOPE_MESSAGES[scope_code]):
        guardrail_code = scope_code
    if guardrail_code is not None:
        status = 'failed'
        error_code = guardrail_code
        response = _failure_response(_GUARDRAIL_MESSAGES[error_code])
        advice = None
    elif (status not in {'completed','partial','waiting_for_user'} or not isinstance(response,dict) or not isinstance(response.get('answer'),str) or not response['answer'].strip() or (status in {'completed','partial'} and not is_summary_response(result) and (not isinstance(advice,dict) or advice.get('validation')!='passed'))):
        status='failed';error_code=execution.get('budget_error') or 'VERIFIED_RESPONSE_UNAVAILABLE'
        message='상담 처리 예산 내에 검증된 답변을 완성하지 못했습니다. 기존 상담을 유지한 상태로 다시 시도할 수 있습니다.' if error_code in {'DEADLINE_EXCEEDED','LLM_BUDGET_EXCEEDED','WORK_BUDGET_RESERVED'} else '검증된 상담 결과를 생성하지 못했습니다. 다시 시도해 주세요.'
        response=_failure_response(message);advice=None
    else:
        response=dict(response)
        if status=='waiting_for_user':
            advice=None
            response['questions']=_questions(result)
            for question in response['questions']:
                for spec in question['field_specs']:
                    if spec['label']!=spec['key']:
                        response['answer']=response['answer'].replace(spec['key'],spec['label'])
    response.setdefault('profile_registration_suggestions',[])
    tasks=[]
    for t in (result.get('execution_plan') or {}).get('tasks',[]):
        if not isinstance(t,dict):continue
        tid=t.get('task_id');diag=(report.get('tasks') or {}).get(tid,{})
        tasks.append({'task_id':tid,'agent':t.get('agent'),'scenario_id':t.get('scenario_id'),'run_id':t.get('run_id'),'status':t.get('status'),'depends_on':t.get('depends_on',[]),'error_type':diag.get('error_type'),'candidate_scope':as_jsonable(t.get('candidate_scope'))})
    execution['tasks']=tasks
    # Counts and bounded status codes only; never send raw agent results.
    execution['candidate_delivery']=candidate_delivery_summary(result,response,status)
    # Do not return raw Profile/Memory observations, model output, or full MainState.
    pending=_questions(result) if status=='waiting_for_user' or (status=='partial' and report.get('partial_followup')=='available') else []
    if pending:response['questions']=pending
    origin=clarification_origin(result,status)
    if origin:execution['clarification_origin']=origin
    return {'consultation_id':result.get('consultation_id'),'status':status,'error_code':error_code,'response':as_jsonable(response),'final_advice':as_jsonable(advice),'post_response':{'answer':response['answer']},'pending_input':as_jsonable(pending),'basic_profile_changes':as_jsonable(_changes(result,'basic_profile_changes')) if status=='waiting_for_user' else [],'financial_profile_changes':as_jsonable(_changes(result,'financial_profile_changes')) if status=='waiting_for_user' else [],'execution':execution}

def _redact_request(body):
    try:
        return mask_consultation_request(body)
    except Exception:
        logger.warning('Consultation input redaction failed')
        raise HTTPException(503, '상담 요청을 안전하게 처리하지 못했어요. 잠시 후 다시 시도해 주세요.') from None


@router.post('')
def chat(body:ChatRequest,current_user=Depends(get_current_user)):
    return _chat_impl(_redact_request(body),current_user)


@router.post('/stream')
async def chat_stream(body:ChatRequest,current_user=Depends(get_current_user)):
    # Validate the authenticated owner before streaming headers are sent.
    _owner(current_user)
    return stream_chat(_redact_request(body),current_user,_chat_impl)


@trace_api
def _chat_impl(body:ChatRequest,current_user,*,observation=None):
    question=body.message.strip()
    if not question or any(len(fields)>MAX_USER_INPUTS for fields in body.answers.values()):raise HTTPException(400,'질문과 추가 답변을 확인해 주세요.')
    user_id=_owner(current_user)
    try:
        with sessions.checkout(str(user_id),body.consultation_id) as session:
            if observation is not None:
                observation.run_event('running')
            from agent.profile.explicit_registration import normalize_statement_reply
            question = normalize_statement_reply(question, body.answers,
                                                 (session.continuation or {}).get('pending_input'))
            budget=ExecutionBudget.from_env()
            profile_saved = False
            # 사용자 상담 정보 확인 처리
            if body.confirmation_action in ('confirm', 'consult_only'):
                if (
                    not body.consultation_id
                    or not getattr(session, 'input_confirmation', None)
                    or body.answers
                    or body.clarification_reply
                ):
                    raise HTTPException(
                        409,
                        '확인할 상담 정보가 없습니다. 새 상담을 시작해 주세요.'
                    )

                if session.continuation:
                    raise HTTPException(
                        409,
                        '진행 중인 추가 질문이나 프로필 승인을 먼저 처리해 주세요.'
                    )

                # The stored snapshot is server-owned. A normal retry after a
                # failed graph must not submit the already successful DB save twice.
                if body.confirmation_action == 'confirm':
                    from api.consultation_intake import selected_income_confirmation
                    if 'reported_monthly_income_krw' in session.input_confirmation.get('fields', {}):
                        if body.income_basis is None:
                            raise HTTPException(422, '월급이 세전인지 세후인지 선택해 주세요.')
                        if session.input_confirmation.get('_income_basis') not in (None, body.income_basis):
                            raise HTTPException(409, '앞서 선택한 월급 구분과 다릅니다. 새 상담을 시작해 주세요.')
                        if session.input_confirmation.get('_income_basis') is None:
                            session.input_confirmation = selected_income_confirmation(
                                session.input_confirmation, body.income_basis,
                            )
                            session.input_confirmation['_income_basis'] = body.income_basis
                    elif body.income_basis is not None:
                        raise HTTPException(422, '선택할 월급 정보가 없습니다.')
                if (body.confirmation_action == 'confirm'
                        and session.input_confirmation.get('_save_completed') is not True):
                    try:
                        save_receipt = save_confirmed_profile_fields(
                            session.input_confirmation,
                            authenticated_user_id=user_id,
                        )
                    except Exception as exc:
                        logger.warning('Confirmed intake profile save failed: %s', type(exc).__name__)
                        raise HTTPException(
                            409,
                            '프로필 저장에 실패해 상담을 재개하지 않았습니다. 잠시 후 다시 확인해 주세요.',
                        ) from None

                    if save_receipt.get('status') not in {'approved', 'not_needed'}:
                        raise HTTPException(
                            409,
                            '프로필 저장 결과를 확인하지 못해 상담을 재개하지 않았습니다.',
                        )
                    session.input_confirmation['_save_completed'] = True
                    session.input_confirmation['_profile_saved'] = bool(save_receipt.get('fields'))
                profile_saved = (
                    body.confirmation_action == 'confirm' and session.input_confirmation.get('_profile_saved') is True
                )
                # Preserve this choice across retries and subsequent turns.
                if body.confirmation_action == 'consult_only':
                    session.profile_consult_only = True
                # consult_only resumes the same original question without a DB write.

                if session.input_confirmation.get('profile_update_only'):
                    answer = (
                        '프로필 변경을 저장했습니다.'
                        if profile_saved
                        else '이번 입력은 프로필에 저장하지 않고 종료했습니다.'
                    )
                    raw_response = {
                        **_failure_response(answer),
                        'profile_saved': profile_saved,
                    }
                    result = {
                        'consultation_id': session.consultation_id,
                        'workflow_report': {
                            'status': 'completed',
                            'response': raw_response,
                        },
                        'final_advice': {
                            'validation': 'passed',
                            'advice_id': 'profile_update_' + session.consultation_id,
                        },
                    }
                    envelope = response_envelope(result, budget)
                    envelope['response']['profile_saved'] = profile_saved
                    envelope['execution']['route'] = 'profile_update_only'
                    session.commit(
                        session.input_confirmation['original_question'],
                        result,
                        envelope['response'],
                    )
                    session.input_confirmation = None
                    return envelope

                # 클라이언트 메시지 대신 서버에 보관된 원래 질문 사용
                question = mask_sensitive_input(session.input_confirmation['original_question'])
                selected_basis = session.input_confirmation.get('_income_basis') or body.income_basis
                reported_income = session.input_confirmation.get('fields', {}).get('reported_monthly_income_krw')
                if selected_basis in ('net', 'gross') and type(reported_income) is int:
                    basis_text = '세후' if selected_basis == 'net' else '세전'
                    question += f' 입력한 월급 {reported_income}원은 {basis_text} 월급입니다.'

            elif getattr(session, 'input_confirmation', None):
                raise HTTPException(
                    409,
                    '먼저 상담 정보를 확인해 주세요.'
                )
            else:
                # Check free text and structured answer strings before processing the turn.
                input_guardrail_code = None
                try:
                    input_guardrail_code = input_safety_violation(question)
                    input_texts = [question]
                    for fields in body.answers.values():
                        for value in fields.values():
                            if isinstance(value, str):
                                input_texts.append(value)
                                if input_guardrail_code is None:
                                    input_guardrail_code = input_safety_violation(value)
                    if (input_guardrail_code is None and not body.clarification_reply
                            and not body.answers and is_unsupported_loan_search(question)):
                        input_guardrail_code = 'UNSUPPORTED_LOAN_SEARCH'
                    if input_guardrail_code is None:
                        input_guardrail_code = check_nemo_guardrail('input', input_texts)
                except Exception:
                    input_guardrail_code = 'INPUT_GUARDRAIL_CHECK_FAILED'

                if input_guardrail_code is not None:
                    logger.info('Consultation guardrail: stage=input policy_version=%s code=%s',
                                INPUT_GUARDRAIL_POLICY_VERSION, input_guardrail_code)
                    return response_envelope(
                        {'consultation_id': session.consultation_id}, budget,
                        guardrail_code=input_guardrail_code,
                    )
            # Ordinary consultation facts are passed unchanged to prepare_turn
            # and the main graph. A separate save-confirmation workflow is explicit
            # opt-in, never triggered solely by the amount of personal information.
            if os.getenv('APP_ENV') == 'development':
                logger.warning(
                    'Consultation confirmation gate: requested=%s new=%s reply=%s action=%s answers=%s',
                    body.request_profile_confirmation,
                    body.consultation_id is None,
                    body.clarification_reply,
                    body.confirmation_action is not None,
                    bool(body.answers),
                )
            profile_update_only = is_profile_update_only(question)
            if (
                (body.request_profile_confirmation or profile_update_only)
                and body.confirmation_action is None
                and body.consultation_id is None
                and not body.clarification_reply
                and not body.answers
                and hasattr(session, 'input_confirmation')
            ):
                profile_execution_id = 'exec_' + uuid4().hex
                if observation is not None:
                    observation.emit('agent.started', public=True, trace=False,
                                     node='supervisor.profile_agent', agent='profile',
                                     execution_id=profile_execution_id, status='running')
                try:
                    intake_ports = trace_ports(bind_authenticated_ports(
                        authenticated_user_id=user_id,
                        load_advice_snapshot=session.load_advice,
                    ))
                    intake = prepare_consultation_confirmation(
                        question,
                        turn_id="initial_input",
                        ports=intake_ports,
                    )
                    profile_status = 'completed'
                except Exception as exc:
                    logger.warning('Consultation intake preflight failed: %s', type(exc).__name__)
                    intake = _confirmation_fallback(question)
                    profile_status = 'failed'

                if intake is None:
                    intake = _confirmation_fallback(question)
                if observation is not None:
                    observation.emit('agent.' + profile_status, public=True, trace=False,
                                     node='supervisor.profile_agent', agent='profile',
                                     execution_id=profile_execution_id, status=profile_status)

                if os.getenv('APP_ENV') == 'development':
                    logger.warning('Consultation confirmation result: %s', 'ready' if intake is not None else 'not_applicable')

                if intake is not None:
                    confirmation = intake['confirmation']
                    session.input_confirmation = {
                        **confirmation,
                        'pending_input': intake.get('pending_input', []),
                        'profile_update_only': profile_update_only,
                    }
                    if os.getenv('APP_ENV') == 'development':
                        logger.warning('Consultation intake timing: elapsed_ms=%s', budget.report()['elapsed_ms'])

                    return {
                        "consultation_id": session.consultation_id,
                        "status": "waiting_for_user",
                        "error_code": None,
                        "response": {
                            **_failure_response(
                                "입력하신 상담 정보를 확인해 주세요."
                            ),
                            "input_confirmation": _input_confirmation_response(confirmation),
                        },
                        "final_advice": None,
                        "post_response": {
                            "answer": "입력하신 상담 정보를 확인해 주세요."
                        },
                        "pending_input": [],
                        "basic_profile_changes": [],
                        "financial_profile_changes": [],
                        "execution": {
                            "status": "waiting_for_user",
                            "route": "supervisor_intake",
                            "clarification_origin": "api_profile_confirmation",
                            "route_reason": "Supervisor가 입력 확인과 저장 동의를 대기",
                            "llm_calls": 0,
                            "max_llm_calls": 0,
                            "elapsed_ms": 0,
                            "budget_error": None,
                            "events": [{"name": "supervisor_intake", "elapsed_ms": 0, "status": "waiting_for_user"}],
                            "tasks": [],
                        },
                    }
            if body.clarification_reply and not any(q.get('status')=='pending' for q in (session.continuation or {}).get('pending_input',[])):
                raise HTTPException(422,ClarificationInputError('NO_PENDING_QUESTIONS','현재 답변할 추가 질문이 없습니다. 새 질문을 입력해 주세요.').detail())
            previous_continuation = session.continuation
            previous_partial_answers = session.partial_answers
            try:state,partial=prepare_turn(session,question,answers=body.answers,budget=budget,clarification_reply=body.clarification_reply)
            except ClarificationInputError as exc:
                logger.info('Clarification intake rejected: %s',exc.code)
                raise HTTPException(422,exc.detail()) from None
            except SessionError:raise
            except Exception as exc:
                logger.warning('Consultation intake failed: %s',type(exc).__name__)
                raise HTTPException(422,'추가 질문의 답변 형식 또는 상담 상태를 확인해 주세요.') from None
            captured=[];result={}
            profile_save_receipts=[]
            try:
                ports=None
                pending=[q for q in state.get('pending_input',[]) if q.get('status')=='pending']
                if pending and (body.clarification_reply or body.answers or partial or any(q.get('status')=='resolved' for q in state.get('pending_input',[]))):
                    # Partial input is a normal conversational state. No search,
                    # planner retry or LLM composition is needed until sufficient.
                    accepted = any(partial.values()) or any(q.get('status') == 'resolved' for q in state.get('pending_input', []))
                    message = ('확인된 답변은 이번 상담에 반영했습니다. 남은 항목을 입력해 주세요.'
                               if accepted else '아래 항목을 확인해 답변해 주세요.')
                    from agent.consultation.savings_terms import savings_scope
                    remaining = {canonical(f) for q in pending for f in q['fields'] if f not in partial.get(q['id'], {})}
                    if remaining == {'term_months'}:
                        message = ('기간을 확인하지 못했습니다. 36개월처럼 정확한 기간을 입력해 주세요.'
                                   if not savings_scope(state.get('consultation_context') or {})
                                   else '기간을 확인하지 못했습니다. 정확한 기간(3년) 또는 최소 기간(3년 이상)을 입력해 주세요.')
                        if accepted:
                            message = '확인된 답변은 유지했습니다. ' + message
                    elif remaining == {'monthly_contribution_krw'}:
                        message = '월 납입액을 확인하지 못했습니다. 30만원처럼 금액과 단위를 함께 입력해 주세요.'
                    result={**state,'phase':'waiting_for_user','workflow_report':{'status':'waiting_for_user','intake_only':True,
                        'response':{**_failure_response(message),'questions':pending}}}
                else:
                    ports=bind_authenticated_ports(authenticated_user_id=user_id,load_advice_snapshot=session.load_advice)
                    ports=bind_chat_context(
                        ports,
                        authenticated_user_id=user_id,
                        state=state,
                        allow_profile_save=(body.confirmation_action is None
                                            and not getattr(session, 'profile_consult_only', False)),
                        profile_save_receipts=profile_save_receipts,
                    )
                    observation_kwargs={'observation':observation} if observation is not None else {}
                    result=invoke_consultation(state,ports=ports,budget=budget,evaluation_sink=lambda *event:captured.append(event),**observation_kwargs)
                envelope=response_envelope(result,budget);envelope['consultation_id']=session.consultation_id
                # Only an explicit server-generated action that has passed the
                # graph guardrails can prepare this read-only approval proposal.
                from agent.profile.explicit_registration import CONTRACT_ACTION, MESSAGES, prepare_registration
                explicit_suggestion = None
                profile_action = (result.get('workflow_report') or {}).get('profile_action')
                if (profile_action == CONTRACT_ACTION and envelope['status'] == 'waiting_for_user'
                        and ports is not None and not envelope['pending_input']
                        and not (envelope['basic_profile_changes'] or envelope['financial_profile_changes'])
                        and not result.get('execution_plan')):
                    registration_status, explicit_suggestion = prepare_registration(
                        question, result.get('turn_id'), session.consultation_id,
                        getattr(ports, 'get_profile_change_snapshot', None), budget=budget)
                    envelope['response']['answer'] = MESSAGES[registration_status]
                    envelope['post_response']['answer'] = envelope['response']['answer']
                    envelope['response']['profile_registration_suggestions'] = [as_jsonable(explicit_suggestion)] if explicit_suggestion else []
                    envelope['execution']['profile_registration'] = {'status': registration_status, 'count': int(explicit_suggestion is not None)}
                summary_read = is_summary_response(result)
                if not summary_read and envelope['status'] in {'completed', 'partial'}:
                    try:
                        from api.consultation_summary import build_consultation_summary

                        summary = build_consultation_summary(
                            question,
                            state.get('turn_id', ''),
                        )

                        if summary:
                            envelope['response']['consultation_summary'] = summary

                    except Exception as exc:
                        logger.warning(
                            'Optional consultation summary unavailable: %s',
                            type(exc).__name__,
                        )

                if envelope['pending_input']:
                    for q in envelope['pending_input']:
                        q['partial_values']={f:v for f,v in partial.get(q['id'],{}).items() if f in q['fields']}
                    envelope['response']['questions']=envelope['pending_input']
                if envelope['status'] != 'failed':
                    output_guardrail_code = None
                    try:
                        if has_sensitive_output(envelope):
                            output_guardrail_code = 'OUTPUT_SENSITIVE_INFORMATION'
                        elif has_outcome_guarantee(envelope['response']):
                            output_guardrail_code = 'OUTPUT_OUTCOME_GUARANTEE'
                        else:
                            output_guardrail_code = check_nemo_guardrail('output', envelope)
                    except Exception:
                        output_guardrail_code = 'OUTPUT_GUARDRAIL_CHECK_FAILED'

                    if output_guardrail_code is not None:
                        policy_version = (OUTCOME_GUARANTEE_POLICY_VERSION
                                          if output_guardrail_code == 'OUTPUT_OUTCOME_GUARANTEE'
                                          else OUTPUT_GUARDRAIL_POLICY_VERSION)
                        logger.info('Consultation guardrail: stage=output policy_version=%s code=%s',
                                    policy_version, output_guardrail_code)
                        blocked_envelope = response_envelope(
                            {'consultation_id': session.consultation_id}, budget,
                            guardrail_code=output_guardrail_code,
                        )
                        if profile_saved or profile_save_receipts:
                            blocked_envelope['response']['profile_saved'] = True
                        return blocked_envelope
                if explicit_suggestion is not None and envelope['status'] == 'waiting_for_user':
                    # Only publish the same version-sealed proposal after the
                    # enriched API envelope has passed output safety checks.
                    from api.contract_suggestions import publish_suggestion
                    try:
                        offered = publish_suggestion(session, explicit_suggestion)
                    except Exception as exc:
                        logger.warning('Explicit contract suggestion unavailable: %s', type(exc).__name__)
                        offered = []
                    if not offered:
                        envelope['response']['answer'] = MESSAGES['unavailable']
                        envelope['post_response']['answer'] = MESSAGES['unavailable']
                        envelope['execution']['profile_registration'] = {'status': 'unavailable', 'count': 0}
                    envelope['response']['profile_registration_suggestions'] = as_jsonable(offered)
                if envelope['status'] in {'completed','partial','waiting_for_user'}:
                    commit_turn(
                        session,
                        question,
                        as_jsonable(result),
                        envelope['response'],
                        partial_answers=partial,
                        clarification_reply=body.clarification_reply or bool(body.answers),
                    )

                    # Persist verified consultation memories independently.
                    if not summary_read and envelope['status'] in {'completed', 'partial'}:
                        try:
                            from datetime import datetime, timezone
                            from time import monotonic
                            from agent.memory.consultation_memory_service import (
                                persist_completed_consultation,
                            )

                            memory_started = monotonic()

                            memory_result = persist_completed_consultation(
                                result,
                                envelope['response'],
                                authenticated_user_id=user_id,
                                event_at=datetime.now(timezone.utc),
                            )

                            logger.info(
                                'Consultation memory: status=%s elapsed_ms=%s',
                                memory_result['status'],
                                round((monotonic() - memory_started) * 1000),
                            )

                        except Exception as exc:
                            logger.warning(
                                'Consultation memory unavailable: %s',
                                type(exc).__name__,
                            )


                    # 정상적으로 상담이 시작된 후 확인 대기 상태 해제
                    if body.confirmation_action in ('confirm', 'consult_only'):
                        session.input_confirmation = None
                from agent.profile.explicit_registration import STATEMENT_FIELD
                if (body.confirmation_action is None
                        and not getattr(session, 'profile_consult_only', False)
                        and envelope['status'] in {'completed', 'partial', 'waiting_for_user'}
                        and not profile_action and not summary_read
                        and not any(STATEMENT_FIELD in q.get('fields', []) for q in envelope['pending_input'])
                        and not (envelope['basic_profile_changes'] or envelope['financial_profile_changes'])):
                    try:
                        from api.profile_save import offer_profile_save

                        def read_current_profile(paths):
                            reader_ports = ports or bind_authenticated_ports(authenticated_user_id=user_id)
                            return reader_ports.get_profile_fields(paths)

                        proposal = offer_profile_save(
                            session, question, state, previous_continuation, read_current_profile,
                            partial_answers=partial, previous_partial_answers=previous_partial_answers,
                            saved_fields={row['field'] for row in profile_save_receipts},
                        )
                        if proposal:
                            envelope['response']['profile_save'] = proposal
                    except Exception as exc:
                        logger.warning('Optional profile save offer unavailable: %s', type(exc).__name__)
                        envelope['response']['profile_save_unavailable'] = True
                # Optional proposal errors never replace a valid consultation envelope.
                if not summary_read and envelope['status'] in {'completed','partial'} and ports is not None:
                    try:
                        from api.contract_suggestions import collect_suggestions
                        suggestions=collect_suggestions(session,result,question,ports,budget)
                        envelope['response']['profile_registration_suggestions']=as_jsonable(suggestions)
                        envelope['execution']['profile_registration']={'status':'suggested' if suggestions else 'not_suggested','count':len(suggestions)}
                    except Exception as exc:
                        logger.warning('Optional profile suggestion skipped: %s',type(exc).__name__)
                        envelope['execution']['profile_registration']={'status':'unavailable','count':0}
                    # Read-only, bounded, owner-scoped action references. A failure
                    # must not replace an already verified answer.
                    try:
                        publish_actions(session,envelope['response'])
                    except Exception as exc:
                        logger.warning('Optional saved item actions skipped: %s',type(exc).__name__)
                        envelope['response']['saved_item_actions']=[]
                envelope['profile_registration_suggestions']=envelope['response'].get('profile_registration_suggestions',[])
            except SessionError:raise
            except Exception as exc:
                logger.warning('Consultation failed: %s',type(exc).__name__)
                envelope=response_envelope({'consultation_id':session.consultation_id},budget)
            if profile_saved or profile_save_receipts:
                envelope['response']['profile_saved'] = True
            if envelope['status']=='failed':
                report = result.get('workflow_report') or {}
                composition = report.get('composition') or {}
                raw_code = composition.get('code')
                code = raw_code if isinstance(raw_code, str) and re.fullmatch(r'[A-Z][A-Z0-9_:]{0,79}', raw_code) else 'unavailable'
                blocked_reasons = {}
                for reason in (composition.get('blocked_tasks') or {}).values():
                    if isinstance(reason, str) and re.fullmatch(r'[A-Z][A-Z0-9_]{0,79}', reason):
                        blocked_reasons[reason] = blocked_reasons.get(reason, 0) + 1
                logger.warning(
                    'Consultation response unavailable: %s; supervisor_error=%s supervisor_code=%s composition=%s code=%s accepted=%s references=%s fallback=%s blocked_reasons=%s',
                    envelope['error_code'],
                    report.get('supervisor_error') if isinstance(report.get('supervisor_error'), str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,79}', report['supervisor_error']) else 'unavailable',
                    report.get('supervisor_error_code') if isinstance(report.get('supervisor_error_code'), str) and re.fullmatch(r'[A-Z][A-Z0-9_]{0,79}', report['supervisor_error_code']) else 'unavailable',
                    report.get('composition_status') if report.get('composition_status') in {'blocked', 'failed', 'needs_input', 'partial', 'draft_ready'} else 'unavailable',
                    code,
                    len(composition.get('accepted_task_ids') or []),
                    composition.get('reference_count') if type(composition.get('reference_count')) is int else 0,
                    bool(report.get('fallback_attempted')),
                    blocked_reasons,
                )
            if os.getenv('APP_ENV') == 'development' and envelope.get('execution'):
                execution = envelope['execution']
                logger.warning(
                    'Consultation timing: status=%s elapsed_ms=%s stages=%s',
                    envelope['status'],
                    execution.get('elapsed_ms'),
                    [(event.get('name'), event.get('elapsed_ms')) for event in execution.get('events', [])],
                )
                plan = result.get('execution_plan') or {}
                for task in plan.get('tasks', []):
                    if not isinstance(task, dict):
                        continue

                    if task.get('agent') == 'product':
                        spec = task.get('search_spec') or {}
                        logger.warning(
                            'Product task debug: task_id=%s objective=%s mode=%s targets=%s fact_fields=%s status=%s',
                            task.get('task_id'),
                            task.get('objective'),
                            spec.get('mode'),
                            spec.get('targets'),
                            spec.get('fact_fields'),
                            task.get('status'),
                        )
                        
                outputs = result.get('agent_results') or {}
                reviews = result.get('review_results') or {}
                for task_id, review in reviews.items():
                    if not isinstance(review, dict):
                        continue

                    acceptance = review.get('acceptance') or {}
                    if acceptance.get('status') in ('revise', 'needs_check'):
                        logger.warning(
                            'Result acceptance: task=%s status=%s issues=%s',
                            task_id,
                            acceptance.get('status'),
                            acceptance.get('issues', []),
                        )
                policy_routes = [note.get('route') for note in execution.get('diagnostics', [])
                                 if isinstance(note, dict) and note.get('code') == 'SEARCH_ROUTE'
                                 and note.get('domain') == 'policy'
                                 and note.get('route') in {'semantic', 'keyword', 'hybrid', 'graph', 'exact', 'auto'}]
                for task in plan.get('tasks', []):
                    if not isinstance(task, dict) or task.get('agent') != 'policy':
                        continue
                    task_id = task.get('task_id')
                    output = outputs.get(task_id) or {}
                    meta = (output.get('data') or {}).get('search_meta') or {}
                    review = reviews.get(task_id) or {}
                    def count(key):
                        value = meta.get(key)
                        return value if type(value) is int else 0
                    def stage_status(value):
                        return value if value in {'passed', 'revise', 'needs_check', 'rejected', 'pending', 'skipped'} else 'unavailable'
                    logger.warning(
                        'Policy pipeline: route=%s task=%s search=%s retrieved=%s reviewed=%s selected=%s unknown=%s excluded=%s acceptance=%s',
                        policy_routes[-1] if policy_routes else 'unavailable',
                        task.get('status') if task.get('status') in {'completed', 'failed', 'needs_input', 'skipped'} else 'unavailable',
                        meta.get('outcome') if meta.get('outcome') in {'found', 'partial', 'no_match', 'unsupported_scope', 'error', 'insufficient_input'} else 'unavailable',
                        count('retrieved_count'), count('reviewed_count'), count('selected_count'),
                        count('unknown_filter_count'), count('excluded_count'),
                        stage_status((review.get('acceptance') or {}).get('status')),
                    )
            envelope.setdefault('profile_registration_suggestions',[])
            finish_turn(session,captured,state,result,envelope)
            return envelope
    except SessionError as exc:raise _session_error(exc) from None

@router.post('/approval')
def approval(body:ApprovalRequest,current_user=Depends(get_current_user)):
    user_id=_owner(current_user)
    try:
        with sessions.checkout(str(user_id),body.consultation_id) as session:
            if body.change_id.startswith('profile_save_'):
                from api.profile_save import resolve_profile_save
                try:
                    return resolve_profile_save(
                        session, user_id, body.change_id, body.action,
                        body.income_basis, body.annual_gross_income_krw,
                    )
                except Exception as exc:
                    logger.warning('Follow-up profile save failed: %s', type(exc).__name__)
                    raise HTTPException(409, '프로필을 저장하지 못했습니다. 제안이 만료됐거나 기존 값이 변경됐는지 확인해 주세요.') from None
            if body.income_basis is not None or body.annual_gross_income_krw is not None:
                raise HTTPException(422, '이 승인에는 소득 구분을 사용할 수 없습니다.')
            if body.change_id.startswith('suggestion_'):
                try:
                    from api.contract_suggestions import resolve_optional
                    receipt=resolve_optional(session,user_id,body.change_id,body.action)
                    approval_event(session,body.change_id,'contract_approval',receipt['status'])
                    return receipt
                except Exception as exc:
                    approval_event(session,body.change_id,'contract_approval','failed')
                    logger.warning('Optional contract approval failed: %s',type(exc).__name__)
                    raise HTTPException(409,'계약 등록 제안을 완료하지 못했습니다. 제안 만료 또는 프로필 버전·중복 여부를 확인한 뒤 새로 검토해 주세요. 상담 결과는 유지됩니다.') from None
            item=session.pending_changes().get(body.change_id)
            if item is None:raise SessionError('UNKNOWN_PROFILE_CHANGE')
            key,candidate=item
            registered=session.approval_ids.get(body.change_id)
            if body.action=='reject' and not registered:
                session.resolve_change(body.change_id,'rejected');approval_event(session,body.change_id,'profile_approval','rejected');return {'change_id':body.change_id,'status':'rejected'}
            if key!='financial_profile_changes' or candidate.get('field') not in INCOME_FIELDS:
                raise HTTPException(422,'이 프로필 항목은 현재 채팅 승인 API에서 지원하지 않습니다. 프로필 화면에서 관리해 주세요.')
            try:
                from agent.profile.profile_approval_service import ProfileApprovalService
                service=ProfileApprovalService(authenticated_user_id=user_id)
                if not registered:
                    row=service.register_supervisor_change(candidate,expected_version=candidate['expected_version']);registered=row['change_id'];session.approval_ids[body.change_id]=registered
                else:row=service.get_change_request(registered)
                expected='approved' if body.action=='approve' else 'rejected'
                if row['status']=='pending':row=service.approve_change_request(registered) if body.action=='approve' else service.reject_change_request(registered)
                if row.get('status')!=expected:raise ValueError('APPROVAL_STATE_MISMATCH')
                session.resolve_change(body.change_id,expected)
                approval_event(session,body.change_id,'profile_approval',expected)
                return {'change_id':body.change_id,'status':expected,'new_version':row.get('new_version')}
            except Exception as exc:
                approval_event(session,body.change_id,'profile_approval','failed')
                logger.warning('Profile approval failed: %s',type(exc).__name__)
                raise HTTPException(409,'프로필 변경을 완료하지 못했습니다. 현재 프로필 버전과 승인 상태를 다시 확인해 주세요.') from None
    except SessionError as exc:raise _session_error(exc) from None

# Additional endpoints share the existing authenticated chat router and prefix.
router.include_router(saved_router)
