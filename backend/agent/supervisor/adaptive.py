"""Production Supervisor: bounded preflight, unchanged planning/approval contracts.
Injected legacy Supervisor and its existing deterministic tests remain compatible.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from agent.execution_policy import budget_scope, enabled, env_int, measured
from .adaptive_decision import ContextDecisionModel, fast_decision
from .supervisor_main import Supervisor
from .state import copy_main_source, create_working_state
from .state_policy import checked_node_update
from .contracts import SupervisorContractError, validate_decision
from .nodes import reason as reason_node
from .tools.profile_fields import FIELDS, READ_FIELDS, validate_profile, profile_availability
from .tools.memory import call_memory, latest_user_text
from .tools.ports import MEMORY_TYPES, select_memory_items
from .tools.advice import prior_advice_observation


class AdaptiveSupervisor(Supervisor):
    def __init__(self, *, budget=None, context_model=None, adaptive=None, **kwargs):
        # An explicit injected decider stays compatible unless the test opts in.
        if adaptive is None:
            adaptive = enabled("SUPERVISOR_ADAPTIVE_ENABLED", True) and kwargs.get("decide") is None
        kwargs.setdefault("max_reason_calls", env_int("SUPERVISOR_MAX_REASON_CALLS", 8, 1, 12))
        kwargs.setdefault("max_tool_calls", env_int("SUPERVISOR_MAX_TOOL_CALLS", 4, 0, 6))
        super().__init__(**kwargs)
        self.budget = budget
        self.adaptive = adaptive
        self.context_model = context_model
        self._first_decision = None

    def _route(self, route, reason):
        if self.budget is not None:
            self.budget.choose_route(route, reason)
        self._emit("decision_route", {"route": route, "code": reason})

    @staticmethod
    def _skip_memory(source):
        previous = source.get("memory") or {}
        result = {"retrieval_turn_id": source.get("turn_id"), "retrieval_consultation_id": source.get("consultation_id"),
                  "prefetch_status": "not_requested", "retrieval_status": "not_requested", "retrieved": []}
        if previous.get("last_advice_ref"):
            result["last_advice_ref"] = previous["last_advice_ref"]
        return result

    def _memory_for_query(self, source, query):
        # One explicit narrow request instead of the default five serial keyword reads.
        args = {"query": query, "limit": 10, "memory_types": list(MEMORY_TYPES)}
        port = self.ports.retrieve_memory or self.ports.load_memory_context
        result = call_memory(port, args) if port else {"retrieval_status": "not_requested", "retrieved": []}
        memory = self._skip_memory(source)
        memory.update(prefetch_status=result["retrieval_status"], retrieval_status=result["retrieval_status"],
                      retrieved=select_memory_items(result["retrieved"], 10))
        return memory, {"name": "retrieve_memory", "request": args, "result": result} if port else None

    def _profile_observation(self, state, fields):
        if not fields or self.max_tool_calls == 0:
            return None
        args = {"operation": "inspect", "instruction": "이번 상담 계획에 필요한 필드 읽기",
                "is_temporary": True, "fields": list(fields)}
        local = deepcopy(state)
        local["decision"] = {"kind": "call_tool", "reason": "계획용 필드 일괄 조회",
                             "tool_name": "profile_agent", "tool_input": args}
        # Existing tool validation, field-level snapshot checks, and observation contract.
        with measured(self.budget, "context.profile"):
            result = super().tools(local)
        return result["observations"][-1]

    def initial(self, main_state):
        self._first_decision = None
        if not self.adaptive:
            with budget_scope(self.budget):
                return super().initial(main_state)
        for domain in FIELDS:
            if domain in main_state:
                validate_profile(domain, main_state[domain])
        source = copy_main_source(main_state)
        question = latest_user_text(source) or ""
        route, decision = fast_decision(source, question)
        if decision is not None:
            validate_decision(decision)
            self._first_decision = decision
            self._route(route, "explicit_whole_question")
            source["memory"] = self._skip_memory(source)
            return create_working_state(source)

        # On replans, do not rerun the preflight, or restart a skipped initial memory read.
        previous = source.get("memory") or {}
        if source.get("execution_plan") or source.get("phase") != "planning":
            self._route("advanced", "existing_plan_or_resume")
            if previous.get("retrieval_turn_id") == source.get("turn_id") and previous.get("prefetch_status") == "not_requested":
                state = create_working_state(source)
                prior = prior_advice_observation(source, self.ports.load_advice_snapshot)
                if prior is not None:
                    state["observations"].append(prior)
                return state
            with budget_scope(self.budget):
                return super().initial(main_state)

        self._route("advanced", "full_planner")
        context = None
        try:
            model = self.context_model or ContextDecisionModel.from_env()
            if model is not None and (self.budget is None or self.budget.can_call()):
                with budget_scope(self.budget):
                    context = model(question=question, recent=reason_node._messages(source)[-4:],
                                    available=profile_availability(source), allowed_fields=READ_FIELDS)
        except Exception:
            # No speculative data or model error body; fall back to the existing validated path.
            self._route("advanced", "context_decision_failed")
            context = None
        if context is None:
            with budget_scope(self.budget):
                return super().initial(main_state)

        state = create_working_state(source)
        # For previous advice, always keep a memory lookup possible. Never use old profile
        # values from a chat transcript as an authenticated current DB snapshot.
        query = context.memory_query or (question if previous.get("last_advice_ref") else "")
        profile_obs = memory_obs = None
        # Each read uses its original authenticated service. Profile and memory are independent.
        def read_memory():
            with measured(self.budget, "context.memory"):
                return self._memory_for_query(source, query) if query else (self._skip_memory(source), None)
        if context.profile_fields and query and self.max_tool_calls >= 2:
            with ThreadPoolExecutor(max_workers=2, thread_name_prefix="context-read") as pool:
                profile_future = pool.submit(self._profile_observation, state, context.profile_fields)
                memory_future = pool.submit(read_memory)
                profile_obs = profile_future.result()
                memory, memory_obs = memory_future.result()
        else:
            profile_obs = self._profile_observation(state, context.profile_fields)
            memory, memory_obs = read_memory()
        source["memory"] = memory
        state["source"] = source
        if profile_obs is not None:
            state["observations"].append(profile_obs)
            state["tool_calls"] += 1
        if memory_obs is not None:
            # Prefetch is an initial read; count it where a tool slot is available.
            state["observations"].append(memory_obs)
            state["tool_calls"] = min(self.max_tool_calls, state["tool_calls"] + 1)
        prior = prior_advice_observation(source, self.ports.load_advice_snapshot)
        if prior is not None:
            state["observations"].append(prior)
        self._route("advanced", "context_batch")
        return state

    def reason(self, state):
        with budget_scope(self.budget):
            if self._first_decision is not None and state.get("reason_calls", 0) == 0:
                decision = self._first_decision
                self._first_decision = None
                update = checked_node_update("reason", {"decision": deepcopy(decision), "reason_calls": 1, "retry": False})
                self._emit("reason", update, route=reason_node.route({**state, **update}))
                return update
            # A fast-plan contract repair must never keep fast execution privileges.
            if self.budget is not None and self.budget.route in {"public_rate", "direct"}:
                self._route("advanced", "fast_plan_escalated")
            return super().reason(state)

    def run(self, main_state, *, use_graph=True):
        with budget_scope(self.budget):
            with measured(self.budget, "supervisor"):
                return super().run(main_state, use_graph=use_graph)
