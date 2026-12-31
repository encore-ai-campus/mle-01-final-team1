"""Authenticated session adapter for optional partial-result follow-ups.

Use existing consultation checkout/prepare/commit contracts. No client-provided
State, no persistence of private DB profiles, no replay of projected Fund results.
"""
from __future__ import annotations
from copy import deepcopy

from agent.consultation.template_inputs import KEY as TEMPLATE_INPUTS
from agent.supervisor.context.continuity.session import KEY as ACTIVE, capture_active


# Written by native_runtime when it asks for a complete restatement of the request.
RESTATEMENT_MARKERS=('history_restatement','target_restatement')


def _pending(result):
    return [q for q in result.get('pending_input') or [] if isinstance(q,dict) and q.get('status')=='pending']


def is_optional(session):
    return bool((session.continuation or {}).get('optional_partial_followup'))


def prepare_turn(session,question,*,answers=None,budget=None,clarification_reply=False):
    saved=session.continuation
    partial_saved=session.partial_answers
    # A follow-up on an already delivered partial answer is optional, not a gate
    # on unrelated new requests. Only the explicit question form resumes it.
    discard=bool(is_optional(session) and not (clarification_reply or answers))
    if discard:
        session.continuation=None; session.partial_answers={}
    try:
        state,partial=session.prepare_turn(question,answers=answers,budget=budget)
        if not discard and saved:
            old=saved.get('consultation_context') or {}; ctx=state.get('consultation_context') or {}
            if old.get('original_query')==ctx.get('original_query'):
                # The restatement markers let the answer replace the earlier conditions;
                # without them it would look like an unrelated second subject.
                for k in ('scoped_registry','scoped_original_turn_id','profile_preparation',TEMPLATE_INPUTS,*RESTATEMENT_MARKERS):
                    if k in old:ctx[k]=deepcopy(old[k])
                # A saved follow-up route is only valid with the snapshot it follows.
                relation=((old.get('profile_preparation') or {}).get('route') or {}).get('continuity') or {}
                if ACTIVE in old and relation.get('kind','new')!='new':ctx[ACTIVE]=deepcopy(old[ACTIVE])
                state['consultation_context']=ctx
        return state,partial
    finally:
        # Commit replaces the continuation only after a valid response. If the
        # new request fails, the previous optional questions remain retrievable.
        if discard:
            session.continuation=saved;session.partial_answers=partial_saved


def commit_turn(session,question,result,response,*,partial_answers=None,clarification_reply=False):
    from agent.supervisor.services.summary_recall import is_summary_response
    # A read is not a new advice turn. Keep the active plan and optional answers
    # intact and do not put recalled financial text into future model inputs.
    if is_summary_response(result):
        return
    report=result.get('workflow_report') or {}; status=report.get('status')
    optional=(status=='partial' and report.get('partial_followup')=='available' and bool(_pending(result)))
    continuing=(status=='waiting_for_user' and report.get('intake_only') and is_optional(session) and clarification_reply)
    if optional:
        # Preserve the exact plan and issued question IDs via the existing bounded
        # continuation writer, without claiming that the partial advice is absent.
        waiting={**result,'phase':'waiting_for_user'}
        session.commit(question,waiting,response,partial_answers=partial_answers)
        session.continuation['optional_partial_followup']=True
        # The answer was delivered: "기간을 12개월로 바꿔줘" may follow it as well.
        session.active=capture_active(result)
        # Summary/card context only; never expose an old projected calculation as
        # a complete current historical execution.
        advice=result.get('final_advice') or {}
        session.snapshot={'advice_ref':advice.get('advice_id'),'summary':advice.get('summary'),
                          'scenario_state':deepcopy(result.get('scenario_state')),'candidate_cards':[]}
    else:
        session.commit(question,result,response,partial_answers=partial_answers)
        if continuing and session.continuation is not None:
            session.continuation['optional_partial_followup']=True
        if status=='partial' and isinstance(session.snapshot,dict):
            session.snapshot.pop('verified_state',None)
