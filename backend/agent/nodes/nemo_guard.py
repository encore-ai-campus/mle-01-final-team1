"""Local NeMo Checks API with per-address public and example exclusions."""

from concurrent.futures import ThreadPoolExecutor, wait
from functools import lru_cache
import logging
import os
import re
from threading import BoundedSemaphore
from time import monotonic
from typing import Literal
from unicodedata import normalize

logger = logging.getLogger(__name__)

Stage = Literal["input", "output"]
_EMAIL = (
    r"(?ai)(?<![a-z0-9._%+•…-])[a-z0-9][a-z0-9._%+-]{0,63}"
    r"@(?P<domain>(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63})\b"
    r"(?![a-z0-9-])"
)
_EMAIL_ADDRESS = re.compile(_EMAIL)
_PUBLIC_CONTACT = re.compile(
    r"(?<![가-힣A-Za-z])(?:공개|공식)[ \t]*(?:대표[ \t]*)?"
    r"(?:문의[ \t]*(?:처|(?:이메일|메일)(?:[ \t]*주소)?|주소)?|연락처|(?:이메일|메일)(?:[ \t]*주소)?)"
    r"(?:은|는|이|가)?[ \t:：=]+$"
)
_EXAMPLE_QUOTE = re.compile(
    r"(?<![가-힣])(?:예시|예문|샘플)(?:[ \t]+(?:문구|주소))?(?:가|은|는|로|란)?[ \t:：=]*"
    r"(?:“[^”\r\n]{0,160}”|‘[^’\r\n]{0,160}’|\"[^\"\r\n]{0,160}\""
    r"|'[^'\r\n]{0,160}'|「[^」\r\n]{0,160}」|『[^』\r\n]{0,160}』)"
)
_EXAMPLE_DOMAINS = frozenset({"example.com", "example.net", "example.org"})
_EXAMPLE_SUFFIXES = (".example", ".invalid", ".localhost", ".test")
_MAX_CONCURRENT_CHECKS = 4
_CHECK_SLOTS = BoundedSemaphore(_MAX_CONCURRENT_CHECKS)
_CHECK_EXECUTOR = ThreadPoolExecutor(max_workers=_MAX_CONCURRENT_CHECKS, thread_name_prefix="nemo-guardrail")


def _text_values(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _text_values(key)
            yield from _text_values(item)
    elif isinstance(value, list):
        for item in value:
            yield from _text_values(item)


def _exclude_public_and_example_emails(text: str, public_emails: frozenset[str]) -> str:
    """Exclude only the matched address from the text submitted to NeMo."""
    text = normalize("NFKC", text)
    example_spans = [quote.span() for quote in _EXAMPLE_QUOTE.finditer(text)]

    def replace(match: re.Match[str]) -> str:
        address = match.group()
        domain = match["domain"].lower()
        example_domain = domain in _EXAMPLE_DOMAINS or domain.endswith(_EXAMPLE_SUFFIXES)
        if example_domain or address.lower() in public_emails:
            nearby_label = text[max(0, match.start() - 80):match.start()]
            if _PUBLIC_CONTACT.search(nearby_label):
                return "[공개 이메일]"
        if example_domain and any(start < match.start() and match.end() < end for start, end in example_spans):
            return "[예시 이메일]"
        return address

    return _EMAIL_ADDRESS.sub(replace, text)


@lru_cache(maxsize=1)
def _rails():
    from nemoguardrails import Guardrails, RailsConfig

    config = RailsConfig.from_content(config={
        "rails": {
            "input": {"flows": ["regex check input"]},
            "output": {"flows": ["regex check output"]},
            "config": {
                "regex_detection": {
                    "input": {"patterns": [_EMAIL]},
                    "output": {"patterns": [_EMAIL]},
                },
            },
        },
    })
    return Guardrails(config, use_iorails=True, require_iorails=True)


def _sdk_check(stage: Stage, text: str) -> tuple[str, str]:
    from nemoguardrails.rails.llm.options import RailStatus, RailType

    role = "user" if stage == "input" else "assistant"
    result = _rails().check([{"role": role, "content": text}], rail_types=[RailType(stage)])
    if result.status == RailStatus.PASSED:
        return "passed", "none"
    if result.status == RailStatus.BLOCKED:
        return "blocked", "none"
    return "error", "unsupported_status"


def _bounded_check(stage: Stage, text: str, timeout_seconds: float) -> tuple[str, str]:
    # Share the worker limit with admission so timed-out checks cannot build a queue.
    if not _CHECK_SLOTS.acquire(blocking=False):
        return "error", "capacity"
    try:
        future = _CHECK_EXECUTOR.submit(_sdk_check, stage, text)
    except BaseException:
        _CHECK_SLOTS.release()
        raise
    future.add_done_callback(lambda _: _CHECK_SLOTS.release())

    completed, _ = wait((future,), timeout=timeout_seconds)
    if not completed:
        # Cancel work that has not started. An active SDK call keeps its slot until it exits.
        future.cancel()
        return "error", "timeout"
    return future.result()


def check_nemo_guardrail(stage: Stage, payload: list[str] | dict) -> str | None:
    """Return an existing chat-envelope code when enforcement rejects a turn."""
    mode = os.getenv("NEMO_GUARDRAIL_MODE", "off").strip().lower()
    if mode == "off":
        return None

    started = monotonic()
    verdict, reason = "error", "sdk_error"
    try:
        if mode not in {"observe", "enforce"}:
            raise ValueError("Unknown NeMo guardrail mode")

        public_emails = frozenset(
            address.strip().lower()
            for address in os.getenv("NEMO_PUBLIC_CONTACT_EMAILS", "").split(",")
            if address.strip()
        )
        text = "\n".join(
            _exclude_public_and_example_emails(value, public_emails)
            for value in _text_values(payload)
        )
        if not text.strip():
            return None

        timeout_ms = int(os.getenv("NEMO_GUARDRAIL_TIMEOUT_MS", "3000"))
        if timeout_ms <= 0:
            raise ValueError("NeMo timeout must be positive")
        verdict, reason = _bounded_check(stage, text, timeout_ms / 1000)
    except Exception:
        # SDK/provider exception details can include message content.
        pass

    logger.log(
        logging.WARNING if verdict == "error" else logging.INFO,
        "NeMo guardrail: stage=%s verdict=%s elapsed_ms=%d reason=%s",
        stage, verdict, round((monotonic() - started) * 1000), reason,
    )
    if mode == "observe" or verdict == "passed":
        return None
    if verdict == "error":
        return f"{stage.upper()}_GUARDRAIL_CHECK_FAILED"
    return f"{stage.upper()}_SENSITIVE_INFORMATION"
