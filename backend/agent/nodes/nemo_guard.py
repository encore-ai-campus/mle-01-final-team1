"""Optional local NeMo Checks API for explicitly labeled personal email."""

from functools import lru_cache
import json
import logging
import os
from time import monotonic
from typing import Literal

logger = logging.getLogger(__name__)

Stage = Literal["input", "output"]
_EMAIL = r"\b[a-z0-9._%+-]{1,64}@[a-z0-9.-]{1,253}\.[a-z]{2,63}\b"
_PERSONAL_EMAIL = (
    r"(?ai)(?:제|내|본인(?:의)?|고객(?:님)?(?:의)?|신청자(?:의)?|사용자(?:의)?)"
    r"[ \t]+(?:이메일|전자메일)(?:[ \t]+주소)?(?:은|는|이|가)?[ \t:=：]+"
    + _EMAIL
)


@lru_cache(maxsize=1)
def _rails():
    from nemoguardrails import Guardrails, RailsConfig

    config = RailsConfig.from_content(config={
        "rails": {
            "input": {"flows": ["regex check input"]},
            "output": {"flows": ["regex check output"]},
            "config": {
                "regex_detection": {
                    "input": {"patterns": [_PERSONAL_EMAIL]},
                    "output": {"patterns": [_PERSONAL_EMAIL]},
                },
            },
        },
    })
    return Guardrails(config, use_iorails=True, require_iorails=True)


def check_nemo_guardrail(stage: Stage, payload: list[str] | dict) -> str | None:
    """Return an existing chat-envelope code when enforcement rejects a turn."""
    mode = os.getenv("NEMO_GUARDRAIL_MODE", "off").strip().lower()
    if mode == "off":
        return None

    started = monotonic()
    verdict = "error"
    try:
        if mode not in {"observe", "enforce"}:
            raise ValueError("Unknown NeMo guardrail mode")
        from nemoguardrails.rails.llm.options import RailStatus, RailType

        text = json.dumps(payload, ensure_ascii=False) if isinstance(payload, dict) else "\n".join(payload)
        if not text.strip():
            return None

        role = "user" if stage == "input" else "assistant"
        result = _rails().check([{"role": role, "content": text}], rail_types=[RailType(stage)])
        if result.status == RailStatus.PASSED:
            verdict = "passed"
        elif result.status == RailStatus.BLOCKED:
            verdict = "blocked"
    except Exception:
        # SDK/provider exception details can include message content.
        pass

    logger.log(
        logging.WARNING if verdict == "error" else logging.INFO,
        "NeMo guardrail: stage=%s verdict=%s elapsed_ms=%d",
        stage, verdict, round((monotonic() - started) * 1000),
    )
    if mode == "observe" or verdict == "passed":
        return None
    if verdict == "error":
        return f"{stage.upper()}_GUARDRAIL_CHECK_FAILED"
    return f"{stage.upper()}_SENSITIVE_INFORMATION"
