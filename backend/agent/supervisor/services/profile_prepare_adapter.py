"""Compatibility at Supervisor's boundary; do not change the team's Profile Agent.

Translate only known legacy representations, not user language or amounts.
The existing ProfileResult validator still owns type and value checks.
"""
from copy import deepcopy
from typing import Any

from agent.supervisor.engine.contracts import SupervisorContractError
from agent.supervisor.services.ports import normalize_profile_result

HOLDINGS = "financial_profile.holdings"


def normalize_prepare_result(raw: Any, *, current_profile: dict, args: dict) -> dict:
    """Adapt the existing Profile Agent's result to Supervisor observations.

    This is not a verified DB read and never writes profile or approval state.
    Raw service failures are handled before this boundary by prepare_profile.
    """
    data = deepcopy(raw)
    required = args.get("required_fields")
    explicit = args.get("change_requested") is True and args["is_temporary"] is False
    if isinstance(data, dict) and explicit:
        # Current Profile Agent uses holdings in missing_info for incomplete
        # *new* savings registration. It is also a valid required_fields path.
        # Only disambiguate when it cannot describe a missing requested field.
        missing = data.get("missing_info")
        status = data.get("field_status")
        if (isinstance(missing, list) and HOLDINGS in missing
                and (HOLDINGS not in (required or [])
                     or (isinstance(status, dict) and status.get(HOLDINGS) == "available"))):
            inputs = data.get("missing_inputs", [])
            if not isinstance(inputs, list) or not all(isinstance(x, str) for x in inputs):
                raise SupervisorContractError("Invalid Profile missing_inputs")
            data["missing_inputs"] = list(dict.fromkeys([*inputs, "holding_contract_details"]))
            data["missing_info"] = [path for path in missing if path != HOLDINGS]

    # Validate raw proposals, field statuses, and extracted income metadata
    # first. No arbitrary unknown fields or invalid proposed values are rescued.
    result = normalize_profile_result(data, current_profile=current_profile,
                                      required_fields=required)
    if result.get("changes") and not explicit:
        # Legacy emergency-goal extraction may produce a proposal based on
        # natural-language keywords even with change_requested=False. Suppress
        # only this known legacy behavior, after validation. No implicit save,
        # no conversion to a hypothetical goal, no change ID sent for approval.
        if (args["is_temporary"] is False
                and all(c["domain"] == "basic" and c["field"] == "goals"
                        for c in result["changes"])):
            result["changes"] = []
            result["warnings"] = ["profile_unrequested_goal_proposal_ignored"]
        else:
            raise SupervisorContractError("Explicit non-temporary change required")

    if not explicit:
        # The old Profile Agent returns extracted_info even when its profile
        # delta is empty. Reuse only already validated, directly mapped facts.
        # No duplicated regex parser, tax conversion or DB hydration.
        for fact in result.get("extracted_info", []):
            path = fact["target_field"]
            if path is None:
                continue
            domain, field = path.split(".", 1)
            result["profile"].setdefault(domain, {}).setdefault(field, fact["amount_krw"])
    return result
