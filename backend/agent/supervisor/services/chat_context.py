"""Bind the implemented Profile v1 wire adapter to one authenticated graph turn.

Only this boundary knows the user identity; the Supervisor sends information
requirements, never a user ID. Construct the Profile service lazily so public
lookup/calculation PASS routes do not initialize models or Profile storage.
"""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from agent.supervisor.services.memory import latest_user_text
from agent.supervisor.services.ports import SupervisorPorts


def bind_chat_context(ports, *, authenticated_user_id, state, as_of=None,
                      agent_factory=None, context_binder=None,
                      allow_profile_save: bool = False,
                      profile_save_receipts=None):
    """Add the versioned prepare_context callable, preserving explicit injection.

    `state` comes from authenticated session.prepare_turn, not a browser State.
    The returned closure is request-local and is never cached in the graph.
    Existing development/test port doubles and approval/read ports are preserved.
    """
    if not isinstance(ports, SupervisorPorts):
        return ports
    if ports.prepare_context is not None:
        return ports
    if not isinstance(authenticated_user_id, UUID):
        raise ValueError('Authenticated user UUID required')
    user_text = latest_user_text(state)
    consultation_id = state.get('consultation_id')
    turn_id = state.get('turn_id')
    if any(not isinstance(x, str) or not x.strip()
           for x in (user_text, consultation_id, turn_id)):
        raise ValueError('Invalid authenticated consultation context')
    if as_of is None:
        as_of = datetime.now(timezone(timedelta(hours=9))).date()
    if type(as_of) is not date:
        raise ValueError('Invalid reference date')

    bound = None

    def prepare(request):
        nonlocal bound
        # Reject wrong-turn or identity-injected requests before service creation.
        if (not isinstance(request, dict)
                or request.get('contract_version') != 'profile.prepare_context.v1'
                or request.get('operation') != 'prepare_context'
                or request.get('consultation_id') != consultation_id
                or request.get('turn_id') != turn_id
                or request.get('latest_user_message') != user_text
                or 'user_id' in request or 'authenticated_user_id' in request):
            raise ValueError('Authenticated Profile request mismatch')
        if bound is None:
            factory = agent_factory
            if factory is None:
                from agent.profile.unified_agent_factory import create_unified_profile_agent
                factory = create_unified_profile_agent
            binder = context_binder
            if binder is None:
                from agent.supervisor.services.unified_context_adapter import bind_supervisor_context_port
                binder = bind_supervisor_context_port
            agent = factory(authenticated_user_id=authenticated_user_id)
            save_kwargs = (
                {'allow_profile_save': True}
                if allow_profile_save else {}
            )
            bound = binder(agent, authenticated_user_id=authenticated_user_id,
                           user_text=user_text, turn_id=turn_id,
                           consultation_id=consultation_id, as_of=as_of,
                           **save_kwargs)
        # The Profile-owned adapter performs full request/response validation.
        response = bound(request)

        if allow_profile_save and profile_save_receipts is not None:
            for receipt in response.get('profile_updates', []):
                if (
                    receipt.get('status') in {'saved', 'updated'}
                    and isinstance(receipt.get('source_ref'), str)
                    and receipt['source_ref'].startswith('auto_profile_')
                ):
                    if receipt not in profile_save_receipts:
                        profile_save_receipts.append(dict(receipt))

        return response

    return replace(ports, prepare_context=prepare)
