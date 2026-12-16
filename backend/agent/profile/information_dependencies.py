from agent.profile.contract_validation import (
    ProfileContractError,
    validate_information_request,
    validate_information_field,
)


def request_key(request: dict) -> tuple:
    scope = request["scope"]

    return (
        validate_information_field(request["field"]),
        scope["scope_type"],
        scope.get("scope_id"),
    )


def condition_key(request: dict) -> tuple | None:
    if request["requirement"] != "conditional":
        return None

    condition = request["condition"]
    scope = condition.get("scope", request["scope"])

    return (
        validate_information_field(condition["field"]),
        scope["scope_type"],
        scope.get("scope_id"),
    )


def order_information_requests(
    requests: list[dict],
) -> list[dict]:
    """Order information requests by their dependencies."""

    if not isinstance(requests, list):
        raise ProfileContractError(
            "Information requests must be a list"
        )

    request_map = {}

    for request in requests:
        validate_information_request(request)

        key = request_key(request)

        if key in request_map:
            raise ProfileContractError(
                "Duplicate field and scope"
            )

        request_map[key] = request

    visiting = set()
    visited = set()
    ordered = []

    def visit(key: tuple) -> None:
        if key in visited:
            return

        if key in visiting:
            raise ProfileContractError(
                "Circular information dependency"
            )

        visiting.add(key)

        request = request_map[key]
        dependency = condition_key(request)

        if dependency == key:
            raise ProfileContractError(
                "Self-referencing information condition"
            )

        if dependency in request_map:
            visit(dependency)

        visiting.remove(key)
        visited.add(key)

        ordered.append(request)

    for key in request_map:
        visit(key)

    return ordered


def validate_information_dependencies(
    requests: list[dict],
) -> None:
    """Reject invalid information dependency structures."""

    order_information_requests(requests)
