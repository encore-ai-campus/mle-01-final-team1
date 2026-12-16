from copy import deepcopy

from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.profile.information_priority import (
    resolve_information_priority,
)
from agent.profile.information_reader import (
    read_profile_information,
)
from agent.profile.derived_information import (
    derive_age_information,
)
from agent.profile.information_dependencies import (
    order_information_requests,
)
from agent.profile.result_validation import (
    information_key,
    validate_information_result,
)


def collect_context_information(
    requests,
    observations,
    get_profile_fields,
    *,
    as_of,
):
    """Collect requested information without repeating profile reads."""

    requests = order_information_requests(requests)

    observations = resolve_information_priority(
        deepcopy(observations)
    )

    existing = {
        information_key(item): item
        for item in observations
    }

    targets = {}

    def add_target(field, scope):
        canonical = resolve_information_field(field)["field"]

        target = {
            "field": canonical,
            "scope": deepcopy(scope),
            "requirement": "optional",
        }

        targets[information_key(target)] = target

    # Include requested fields and condition dependencies.
    for request in requests:
        add_target(
            request["field"],
            request["scope"],
        )

        if request["requirement"] == "conditional":
            condition = request["condition"]

            add_target(
                condition["field"],
                condition.get("scope", request["scope"]),
            )

    # Age depends on birth date.
    for target in list(targets.values()):
        resolved = resolve_information_field(
            target["field"]
        )

        if resolved["category"] == "derived":
            if information_key(target) not in existing:
                add_target(
                    "basic_profile.birth_date",
                    target["scope"],
                )

    # Read only profile fields not already available
    # from the persistence pipeline or current input.
    reads = {}

    for key, target in targets.items():
        if key in existing:
            continue

        resolved = resolve_information_field(
            target["field"]
        )

        if resolved["category"] != "profile":
            continue

        global_request = {
            "field": resolved["field"],
            "scope": {"scope_type": "global"},
            "requirement": "optional",
        }

        global_key = information_key(global_request)

        if global_key not in existing:
            reads[global_key] = global_request

    loaded = read_profile_information(
        list(reads.values()),
        get_profile_fields,
    )

    for item in loaded:
        existing[information_key(item)] = item

    # Resolve scoped fields using exact observations first.
    # Global profile facts are fallback values only.
    for key, target in targets.items():
        if key in existing:
            continue

        resolved = resolve_information_field(
            target["field"]
        )

        if resolved["category"] != "profile":
            continue

        global_key = information_key({
            "field": target["field"],
            "scope": {"scope_type": "global"},
        })

        global_value = existing.get(global_key)

        if global_value is None:
            continue

        projected = deepcopy(global_value)
        projected["scope"] = deepcopy(target["scope"])

        validate_information_result(projected)

        existing[key] = projected

    # Derive age only after birth date is resolved.
    for key, target in targets.items():
        if key in existing:
            continue

        resolved = resolve_information_field(
            target["field"]
        )

        if resolved["category"] != "derived":
            continue

        birth_key = information_key({
            "field": "basic_profile.birth_date",
            "scope": target["scope"],
        })

        birth = existing.get(birth_key)

        if birth is not None:
            existing[key] = derive_age_information(
                target,
                birth,
                as_of=as_of,
            )

    # Missing consultation information requires user input,
    # not another database lookup.
    for key, target in targets.items():
        if key in existing:
            continue

        existing[key] = {
            "field": target["field"],
            "scope": deepcopy(target["scope"]),
            "status": "missing",
            "reason": "information_not_provided",
        }

    results = [
        deepcopy(existing[key])
        for key in targets
    ]

    for item in results:
        validate_information_result(item)

    return results
