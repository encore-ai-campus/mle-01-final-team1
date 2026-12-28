"""Request-local execution budget, with atomic LLM reservations across graph workers.
No prompts, user identifiers, or model output are stored in the operational report.
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from time import monotonic
from urllib.request import urlopen


class BudgetExceeded(RuntimeError):
    pass


def env_int(name: str, default: int, low: int, high: int) -> int:
    raw = os.getenv(name)
    try:
        value = int(raw) if raw else default
    except ValueError:
        raise ValueError(f"Invalid {name}") from None
    if not low <= value <= high:
        raise ValueError(f"Invalid {name}")
    return value


def enabled(name: str, default: bool = True) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    if raw.lower().strip() in {"true", "1", "yes", "on"}:
        return True
    if raw.lower().strip() in {"false", "0", "no", "off"}:
        return False
    raise ValueError(f"Invalid {name}")


# Stages that run after all work. Each tier may use the reserve of the tiers above it
# in this order, but never the reserve kept for the tiers after it:
#   work (search/fund/planner...) -> final_advice (answer)
ANSWER_ROLE = "final_advice"


class ExecutionBudget:
    """Soft deadline: clamp network timeouts and reject new calls after the deadline.
    Does not claim to interrupt a DB driver or an already-running graph worker.

    Only the final answer has a reserved time/call budget. Legacy review
    constructor arguments are retained for callers but no longer reserve capacity.
    """
    def __init__(self, *, seconds: int = 120, max_calls: int = 18, terminal_seconds: int = 0, terminal_calls: int = 0,
                 review_seconds: int = 0, review_calls: int = 0, policy: str = "custom"):
        if seconds <= 0 or max_calls <= 0:
            raise ValueError("Execution budget must be positive")
        self.start = monotonic()
        self.deadline = self.start + seconds
        self.max_calls = max_calls
        self.max_seconds = seconds
        self.policy = policy
        self.terminal_seconds = max(0, min(terminal_seconds, seconds // 3))
        self.terminal_calls = max(0, min(terminal_calls, max_calls - 1))
        self.review_seconds = 0
        self.review_calls = 0
        self._notes = []
        self._lock = Lock()
        self._calls = 0
        self._calls_by_role = {}
        self._denied_by_role = {}
        self._task_costs = {}
        self._events = []
        self._route = "advanced"
        self._reason = "default"
        self._exhausted = None

    @classmethod
    def from_env(cls):
        return cls(seconds=env_int("CONSULTATION_SOFT_DEADLINE_SECONDS", 120, 5, 600),
                   max_calls=env_int("CONSULTATION_MAX_LLM_CALLS", 18, 1, 100),
                   terminal_seconds=env_int("CONSULTATION_TERMINAL_RESERVE_SECONDS", 15, 0, 120),
                   terminal_calls=env_int("CONSULTATION_TERMINAL_RESERVE_CALLS", 1, 0, 4),
                   review_seconds=0, review_calls=0, policy="production")

    def reserved_for(self, role):
        """(seconds, calls) that `role` must leave for the stages after it."""
        if role == ANSWER_ROLE:
            return 0, 0
        return self.terminal_seconds, self.terminal_calls

    def choose_route(self, route, reason):
        with self._lock:
            self._route = route
            self._reason = reason

    @property
    def route(self):
        with self._lock:
            return self._route

    def remaining(self):
        return max(0.0, self.deadline - monotonic())

    def can_call(self):
        with self._lock:
            if self.remaining() < 1:
                self._exhausted = "DEADLINE_EXCEEDED"
                return False
            if self._calls >= self.max_calls:
                self._exhausted = "LLM_BUDGET_EXCEEDED"
                return False
            return True

    def ensure_time(self):
        with self._lock:
            if self.remaining() < 1:
                self._exhausted = "DEADLINE_EXCEEDED"
                raise BudgetExceeded(self._exhausted)

    def planning_capacity(self):
        """Non-mutating admission check; an optional skip is not a budget error."""
        seconds, calls = self.reserved_for("work")
        with self._lock:
            return {"remaining_seconds": round(self.remaining(), 2),
                    "remaining_calls": max(0, self.max_calls-self._calls),
                    "work_seconds": round(max(0, self.remaining()-seconds), 2),
                    "work_calls": max(0, self.max_calls-self._calls-calls)}

    def can_work(self, *, min_seconds=1, min_calls=1):
        capacity=self.planning_capacity()
        return capacity['work_seconds']>=min_seconds and capacity['work_calls']>=min_calls

    def can_replan(self):
        """Admit a replan only if the work budget can pay for running the work again.

        A changed plan is a new revision: results of the old revision are not reused,
        so the planner call and every task run again. What this request has spent so
        far is the observed cost of that work. A replan that cannot finish only
        discards already verified results, so without that budget the graph keeps the
        current results and answers with them (partial) instead.
        """
        with self._lock:
            spent_seconds = monotonic() - self.start
            spent_calls = self._calls
        return self.can_work(min_seconds=max(1, spent_seconds), min_calls=max(1, spent_calls))

    def note(self, code, **fields):
        # Accept only server-owned identifiers/counters, never exception bodies or values.
        with self._lock:
            if len(self._notes)<100:
                self._notes.append({'code':code,**fields})

    def _deny_reservation(self, role, code):
        # Called only while holding the budget lock. A denied attempt does not
        # consume an LLM slot and is distinguished from provider failures.
        self._exhausted = code
        key = (role, code)
        self._denied_by_role[key] = self._denied_by_role.get(key, 0) + 1
        raise BudgetExceeded(code)

    def reserve(self, role, timeout):
        with self._lock:
            remaining = self.remaining()
            if remaining < 1:
                self._deny_reservation(role, "DEADLINE_EXCEEDED")
            if self._calls >= self.max_calls:
                self._deny_reservation(role, "LLM_BUDGET_EXCEEDED")
            seconds, calls = self.reserved_for(role)
            if seconds or calls:
                remaining -= seconds
                if remaining < 1 or self._calls >= self.max_calls-calls:
                    self._deny_reservation(role, 'WORK_BUDGET_RESERVED')
            self._calls += 1
            self._calls_by_role[role] = self._calls_by_role.get(role, 0) + 1
            run = _CURRENT_TASK.get()
            if run is not None:
                self._task_costs.setdefault(run, {"llm_calls": 0, "elapsed_ms": 0})["llm_calls"] += 1
            return min(float(timeout), remaining)

    def task_elapsed(self, run, start):
        with self._lock:
            row = self._task_costs.setdefault(run, {"llm_calls": 0, "elapsed_ms": 0})
            row["elapsed_ms"] += round((monotonic()-start)*1000)

    def event(self, name, start, status):
        with self._lock:
            self._events.append({"name": name, "elapsed_ms": round((monotonic()-start)*1000),
                                 "status": status})

    def report(self):
        with self._lock:
            return {"route": self._route, "route_reason": self._reason,
                    "llm_calls": self._calls, "max_llm_calls": self.max_calls,
                    "budget_policy": self.policy, "max_seconds": self.max_seconds,
                    "llm_calls_by_role": dict(self._calls_by_role),
                    "denied_reservations": [{"role": role, "code": code, "count": n}
                                            for (role, code), n in sorted(self._denied_by_role.items())],
                    "terminal_reserve_calls": self.terminal_calls,
                    "task_costs": {k: dict(v) for k, v in self._task_costs.items()},
                    "elapsed_ms": round((monotonic()-self.start)*1000),
                    "budget_error": self._exhausted, "events": list(self._events),
                    "diagnostics": list(self._notes), "terminal_reserve_seconds": self.terminal_seconds,
                    "review_reserve_seconds": self.review_seconds}


_CURRENT = ContextVar("consultation_execution_budget", default=None)
_CURRENT_TASK = ContextVar("consultation_execution_task", default=None)


@contextmanager
def task_scope(budget, run_id):
    """Observe a specialist's actual attempt independently of parallel workers."""
    token = _CURRENT_TASK.set(run_id)
    started = monotonic()
    try:
        yield
    finally:
        _CURRENT_TASK.reset(token)
        if budget is not None:
            budget.task_elapsed(run_id, started)


def current_budget():
    return _CURRENT.get()


@contextmanager
def budget_scope(budget):
    token = _CURRENT.set(budget)
    try:
        yield
    finally:
        _CURRENT.reset(token)


@contextmanager
def measured(budget, name):
    start = monotonic()
    status = "completed"
    try:
        yield
    except BaseException:
        status = "failed"
        raise
    finally:
        if budget is not None:
            budget.event(name, start, status)


def get_budget(config):
    value = (config or {}).get("configurable", {}).get("execution_budget")
    return value if isinstance(value, ExecutionBudget) else None


@contextmanager
def model_open(request, *, timeout, role, opener=urlopen):
    """Reserve each actual HTTP attempt, including internal repair attempts."""
    budget = current_budget()
    if budget is not None:
        timeout = budget.reserve(role, timeout)
    with measured(budget, "llm." + role):
        with opener(request, timeout=timeout) as response:
            # Evaluation budgets can observe reads without changing live transport.
            observe = getattr(budget, 'observe_response', None)
            yield observe(role, response) if observe is not None else response


def apply_reasoning(payload: dict, role: str) -> dict:
    """Only send an effort when explicitly configured for a supporting model.
    Defaults preserve the provider/model's existing configuration.
    """
    effort = os.getenv(role.upper() + "_REASONING_EFFORT", "").strip().lower()
    if effort:
        if effort not in {"none", "minimal", "low", "medium", "high", "xhigh"}:
            raise ValueError("Invalid reasoning effort configuration")
        payload["reasoning"] = {"effort": effort}
    return payload
