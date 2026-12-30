from concurrent.futures import ThreadPoolExecutor
import logging
from threading import BoundedSemaphore, Event

import pytest

from agent.nodes import nemo_guard


@pytest.fixture
def one_worker(monkeypatch):
    with ThreadPoolExecutor(max_workers=1) as executor:
        monkeypatch.setattr(nemo_guard, "_CHECK_EXECUTOR", executor)
        monkeypatch.setattr(nemo_guard, "_CHECK_SLOTS", BoundedSemaphore(1))
        yield


@pytest.mark.parametrize(("mode", "stage", "expected"), [
    ("observe", "input", None),
    ("enforce", "input", "INPUT_GUARDRAIL_CHECK_FAILED"),
    ("enforce", "output", "OUTPUT_GUARDRAIL_CHECK_FAILED"),
])
def test_timed_out_sdk_check_keeps_its_slot_until_it_finishes(
    monkeypatch, caplog, one_worker, mode, stage, expected,
):
    started, release, finished = Event(), Event(), Event()
    calls = []

    def slow_check(check_stage, text):
        calls.append(check_stage)
        started.set()
        try:
            release.wait(5)
            return "blocked", "none"
        finally:
            finished.set()

    monkeypatch.setenv("NEMO_GUARDRAIL_MODE", mode)
    monkeypatch.setenv("NEMO_GUARDRAIL_TIMEOUT_MS", "200")
    monkeypatch.setattr(nemo_guard, "_sdk_check", slow_check)
    caplog.set_level(logging.INFO, logger=nemo_guard.__name__)

    try:
        assert nemo_guard.check_nemo_guardrail(stage, ["합성 입력"]) == expected
        assert started.is_set() and not finished.is_set()
        assert "verdict=error" in caplog.text and "reason=timeout" in caplog.text

        assert nemo_guard.check_nemo_guardrail(stage, ["다음 입력"]) == expected
        assert calls == [stage]
        assert "reason=capacity" in caplog.text
        assert "합성 입력" not in caplog.text
    finally:
        release.set()

    assert finished.wait(2)
    assert nemo_guard._CHECK_SLOTS.acquire(timeout=2)
    nemo_guard._CHECK_SLOTS.release()
    monkeypatch.setattr(nemo_guard, "_sdk_check", lambda *args: ("passed", "none"))
    assert nemo_guard.check_nemo_guardrail(stage, ["정상 입력"]) is None


def test_default_sdk_wait_is_three_seconds(monkeypatch):
    waits = []
    monkeypatch.setenv("NEMO_GUARDRAIL_MODE", "enforce")
    monkeypatch.delenv("NEMO_GUARDRAIL_TIMEOUT_MS", raising=False)

    def capture_timeout(stage, text, timeout_seconds):
        waits.append(timeout_seconds)
        return "passed", "none"

    monkeypatch.setattr(nemo_guard, "_bounded_check", capture_timeout)
    assert nemo_guard.check_nemo_guardrail("input", ["정상 입력"]) is None
    assert waits == [3.0]
