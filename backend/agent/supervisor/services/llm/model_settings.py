"""Model role resolution. Provider credentials and model names are deployment values.

No dotenv loading or model construction on import. The live planner loads dotenv
before either role is resolved; tests can inject a mapping without touching env.
"""
from __future__ import annotations

import os
from collections.abc import Mapping

# Only explicitly registered learned selection models use the local wire protocol.
LOCAL_SELECTION_MODELS = frozenset({'supervisor-qwen3-8b-lora-selection-v2'})

_MODEL_KEYS = {
    'selection': ('SUPERVISOR_DECISION_MODEL', 'OPENAI_MODEL', 'SUPERVISOR_PLANNING_MODEL'),
    'decision': ('SUPERVISOR_DECISION_MODEL', 'OPENAI_MODEL', 'SUPERVISOR_PLANNING_MODEL'),
    'planning': ('SUPERVISOR_PLANNING_MODEL', 'OPENAI_MODEL'),
}


def model_for(role: str, environ: Mapping[str, str] | None = None) -> str:
    """Resolve the role without hardcoded model IDs; blanks mean inherit.

    The decision-only override must never be used for the full planner or other
    response schemas. A planner-only deployment without OPENAI_MODEL retains
    compatibility for the decision role, but new deployments use OPENAI_MODEL.
    """
    if role not in _MODEL_KEYS:
        raise ValueError('UNKNOWN_SUPERVISOR_MODEL_ROLE')
    source = os.environ if environ is None else environ
    # A learned selector cannot consume extraction or planner schemas.
    # Preserve every existing OpenAI override and blank-inheritance path.
    if role == 'selection':
        override = source.get('SUPERVISOR_DECISION_MODEL', '').strip()
        if override in LOCAL_SELECTION_MODELS:
            return override
        return model_for('decision', source)
    return next((value for name in _MODEL_KEYS[role]
                 if (value := source.get(name, '').strip())
                 and (role != 'decision' or value not in LOCAL_SELECTION_MODELS)), '')


def semantic_routing_enabled(environ: Mapping[str, str] | None = None) -> bool:
    """Template-first is the default; honor the existing emergency opt-out only."""
    source = os.environ if environ is None else environ
    return source.get('SUPERVISOR_SEMANTIC_ROUTING_ENABLED', '').strip().lower() not in {
        '0', 'false', 'no', 'off',
    }


def decision_mode() -> str:
    """Fixed production Decision mode; no environment override."""
    return 'structured'
