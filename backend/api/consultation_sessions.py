"""Bounded development/MVP dialogue continuation, scoped to the authenticated owner.
Only dialogue and the last verified scenario snapshot are kept, never full financial State.
Not a durable store, profile approval system, or distributed checkpointer.
"""
from __future__ import annotations
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from threading import RLock
from time import monotonic
from uuid import uuid4


class SessionError(RuntimeError):
    pass


@dataclass
class _Session:
    owner: str
    consultation_id: str
    touched: float
    messages: list[dict] = field(default_factory=list)
    snapshot: dict | None = None
    busy: bool = False

    def input_state(self):
        state = {"consultation_id": self.consultation_id, "messages": deepcopy(self.messages)}
        if self.snapshot:
            state["memory"] = {"last_advice_ref": self.snapshot["advice_ref"]}
        return state

    def load_advice(self, ref):
        if not self.snapshot or self.snapshot["advice_ref"] != ref:
            return {"advice_ref": ref, "status": "unavailable"}
        return {"status": "found", **deepcopy(self.snapshot)}

    def commit(self, question, result, response):
        # Only store server-generated verified/clarification text, not browser-provided history.
        # Keep complete message boundaries; do not truncate an old answer into a new fact.
        self.messages.extend([{"type": "human", "content": question},
                              {"type": "ai", "content": response["answer"]}])
        self.messages = self.messages[-8:]
        while len(self.messages) > 2 and sum(len(m["content"]) for m in self.messages) > 32_000:
            self.messages = self.messages[2:]
        advice = result.get("final_advice")
        if isinstance(advice, dict) and advice.get("validation") == "passed" and advice.get("advice_id"):
            self.snapshot = {"advice_ref": advice["advice_id"],
                             "scenario_state": deepcopy(result.get("scenario_state"))}


class ConsultationSessions:
    def __init__(self, *, max_sessions=256, ttl_seconds=1800):
        self.max_sessions = max_sessions
        self.ttl_seconds = ttl_seconds
        self._lock = RLock()
        self._sessions: dict[str, _Session] = {}

    def _prune(self, now):
        expired = [sid for sid, s in self._sessions.items() if not s.busy and now-s.touched >= self.ttl_seconds]
        for sid in expired:
            del self._sessions[sid]

    @contextmanager
    def checkout(self, owner, consultation_id=None):
        with self._lock:
            now = monotonic()
            self._prune(now)
            if consultation_id:
                session = self._sessions.get(consultation_id)
                if session is None or session.owner != owner:
                    # Identical error for unknown, expired, and another user's session.
                    raise SessionError("CONSULTATION_UNAVAILABLE")
                if session.busy:
                    raise SessionError("CONSULTATION_BUSY")
            else:
                if len(self._sessions) >= self.max_sessions:
                    idle = [s for s in self._sessions.values() if not s.busy]
                    if not idle:
                        raise SessionError("CONSULTATION_CAPACITY")
                    del self._sessions[min(idle, key=lambda s: s.touched).consultation_id]
                consultation_id = "consultation_" + uuid4().hex
                session = _Session(str(owner), consultation_id, now)
                self._sessions[consultation_id] = session
            session.busy = True
        try:
            yield session
        finally:
            with self._lock:
                session.busy = False
                session.touched = monotonic()


sessions = ConsultationSessions()
