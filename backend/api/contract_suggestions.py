"""Optional approval inbox attached only to the existing owner-locked session.
Never placed in continuation/pending_input; expiry and rejection do not block advice.
"""
from __future__ import annotations
from copy import deepcopy
from time import monotonic
from agent.profile.contract_registration import proposal_draft,make_suggestion,register_contract_suggestion

TTL=900
MAX_ITEMS=8


def _store(session):
    # _Session is an ordinary dataclass (not slots). Its lifetime and owner lock
    # are already enforced by ConsultationSessions.checkout. No global user cache.
    if not hasattr(session,'_optional_contract_suggestions'):
        session._optional_contract_suggestions={}
    items=session._optional_contract_suggestions; now=monotonic()
    for key,item in list(items.items()):
        if now-item['created_at']>=TTL:del items[key]
    return items


def collect_suggestions(session,result,question,ports,budget):
    if (result.get('workflow_report') or {}).get('status') not in ('completed','partial'):return []
    draft=proposal_draft(result,question)
    if draft is None:return []
    reader=getattr(ports,'get_profile_change_snapshot',None)
    if reader is None or (budget is not None and budget.remaining()<5):return []
    # Read-only candidate creation snapshot, never refresh a sealed version at approval.
    snapshot=reader(['financial_profile.'+draft['field']])
    suggestion=make_suggestion(draft,snapshot,session.consultation_id)
    return publish_suggestion(session, suggestion)


def publish_suggestion(session, suggestion):
    """Shared owner-scoped, TTL-bounded store for already sealed server proposals."""
    if suggestion is None:return []
    items=_store(session);ref=suggestion['suggestion_ref']
    if ref not in items:
        if len(items)>=MAX_ITEMS:
            # Evict the oldest non-pending item. Registered requests keep their receipt
            # until TTL, and can still be retrieved through the existing profile API.
            evictable=[k for k,v in items.items() if not v.get('registered_id') or v.get('receipt')]
            if not evictable:return []
            del items[min(evictable,key=lambda k:items[k]['created_at'])]
        items[ref]={'created_at':monotonic(),'suggestion':deepcopy(suggestion),'registered_id':None,'receipt':None}
    if items[ref].get('receipt'):return []
    return [deepcopy(items[ref]['suggestion'])]


def resolve_optional(session,user_id,ref,action,*,register=register_contract_suggestion,service_factory=None):
    """Call only under authenticated session checkout. Idempotent receipt in this session.
    A failed write leaves existing advice and other pending items untouched.
    """
    if str(user_id)!=session.owner:raise ValueError('SUGGESTION_OWNER_MISMATCH')
    item=_store(session).get(ref)
    if item is None:raise ValueError('SUGGESTION_NOT_FOUND_OR_EXPIRED')
    if action not in ('approve','reject'):raise ValueError('INVALID_ACTION')
    expected='approved' if action=='approve' else 'rejected'
    receipt=item.get('receipt')
    if receipt is not None:
        if receipt['status']!=expected:raise ValueError('SUGGESTION_ALREADY_RESOLVED')
        return deepcopy(receipt)
    registered=item.get('registered_id')
    if action=='reject' and not registered:
        receipt={'change_id':ref,'suggestion_ref':ref,'status':'rejected','blocking':False}
        item['receipt']=receipt;return deepcopy(receipt)
    if service_factory is None:
        from agent.profile.profile_approval_service import ProfileApprovalService
        service_factory=ProfileApprovalService
    service=service_factory(authenticated_user_id=user_id)
    if not registered:
        row=register(user_id,deepcopy(item['suggestion']));registered=row['change_id'];item['registered_id']=registered
    else: row=service.get_change_request(registered)
    if row.get('status')=='pending':
        try:row=service.approve_change_request(registered) if action=='approve' else service.reject_change_request(registered)
        except Exception:
            # Another worker may have finished the same request. Read actual status;
            # never report success from a local assumption or a version conflict.
            actual=service.get_change_request(registered)
            if actual.get('status')!=expected:raise
            row=actual
    if row.get('status')!=expected:raise ValueError('APPROVAL_STATE_MISMATCH')
    receipt={'change_id':ref,'suggestion_ref':ref,'registered_change_id':registered,'status':expected,'new_version':row.get('new_version'),'blocking':False}
    item['receipt']=deepcopy(receipt);return receipt
