"""Independent, optional policy checks at graph ingress and delivery.

These hooks do NOT replace input format, result provenance, or output integrity
validation. An absent hook is explicitly recorded as a placeholder, not as a
real moderation decision. Only trusted server code may supply the hooks.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True)
class GuardrailHooks:
    input_check: Callable[[str], bool] | None = None
    output_check: Callable[[dict[str, Any]], bool] | None = None


Stage = Literal['input', 'output']


def check_guardrail(config: Mapping[str, Any] | None, stage: Stage, payload: Any) -> dict[str, str]:
    """Default is zero-call PASS. Configured hooks must explicitly return True.

    No raw prompt, response, exception text or user data is recorded here.
    Future implementations receive only the question or a copied public response.
    A configured hook failing or returning an invalid value must never silently
    become a placeholder pass.
    """
    hooks = (config or {}).get('configurable', {}).get('guardrail_hooks')
    if hooks is None:
        return {'status': 'pass', 'mode': 'placeholder', 'code': 'GUARDRAIL_PLACEHOLDER_PASS'}
    if not isinstance(hooks, GuardrailHooks):
        return {'status': 'block', 'mode': 'configured', 'code': 'GUARDRAIL_CONFIG_INVALID'}
    hook = hooks.input_check if stage == 'input' else hooks.output_check
    if hook is None:
        return {'status': 'pass', 'mode': 'placeholder', 'code': 'GUARDRAIL_PLACEHOLDER_PASS'}
    if not callable(hook):
        return {'status': 'block', 'mode': 'configured', 'code': 'GUARDRAIL_CONFIG_INVALID'}
    if not isinstance(payload, str if stage == 'input' else dict):
        return {'status': 'block', 'mode': 'configured', 'code': 'GUARDRAIL_PAYLOAD_INVALID'}
    try:
        allowed = hook(deepcopy(payload))
    except Exception:
        return {'status': 'block', 'mode': 'configured', 'code': 'GUARDRAIL_CHECK_FAILED'}
    if type(allowed) is not bool:
        return {'status': 'block', 'mode': 'configured', 'code': 'GUARDRAIL_DECISION_INVALID'}
    return {'status': 'pass' if allowed else 'block', 'mode': 'configured',
            'code': 'GUARDRAIL_PASSED' if allowed else 'GUARDRAIL_BLOCKED'}


def blocked_update(report: dict[str, Any]) -> dict[str, Any]:
    """Fail closed: no blocked answer, actionable proposal or pending input exits."""
    message = '\uc0c1\ub2f4 \uc694\uccad \ub610\ub294 \uc751\ub2f5\uc744 \uc81c\uacf5\ud560 \uc218 \uc5c6\uc2b5\ub2c8\ub2e4. \ub2e4\ub978 \uc9c8\ubb38\uc744 \uc785\ub825\ud574 \uc8fc\uc138\uc694.'
    report.update(status='failed', financial_advice_available=False, message=message,
                  response={'schema_version': 'consultation.v1', 'answer': message,
                            'questions': [], 'candidate_cards': [], 'comparisons': [], 'dashboard': None})
    report.pop('partial_followup', None)
    return {'phase': 'failed', 'final_advice': None, 'advice_draft': None,
            'post_response': None, 'pending_input': [], 'basic_profile_changes': [],
            'financial_profile_changes': [], 'memory_candidates': [], 'workflow_report': report}
