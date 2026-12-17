from copy import deepcopy
from uuid import UUID

from agent.memory.memory_retrieval import (
    retrieve_consultation_memory,
)
from agent.profile.result_validation import (
    validate_memory_context_result,
)


MEMORY_TYPES = (
    "consultation_summary",
    "recommendation",
    "user_decision",
)


def empty_context(scope, policy, status):
    return {
        "scope": scope,
        "retrieval_status": status,
        "reference_status": (
            "unresolved"
            if policy == "required"
            else "not_required"
        ),
        "items": [],
        "reference_summary": "",
    }


def retrieve_scoped_memory(
    converted,
    *,
    memory_service,
    authenticated_user_id,
    embedding_service=None,
):
    """Retrieve historical context only for requested task scopes."""

    if not isinstance(authenticated_user_id, UUID):
        raise ValueError("Authenticated user UUID required")

    scopes = converted["memory_scopes"]

    if not isinstance(scopes, list):
        raise ValueError("Invalid memory scopes")

    results = []
    cache = {}
    seen = set()

    for spec in scopes:
        scope = spec["scope"]
        policy = spec["policy"]
        purposes = spec["purpose"]
        reference = spec["reference"]
        allowed = spec["allow_long_term"]

        if not isinstance(scope, str) or not scope.strip():
            raise ValueError("Invalid memory scope")

        if scope in seen:
            raise ValueError("Duplicate memory scope")

        seen.add(scope)

        if policy not in {
            "none", "if_relevant", "required",
        }:
            raise ValueError("Invalid memory policy")

        if type(allowed) is not bool:
            raise ValueError("Invalid memory permission")

        if (
            not isinstance(purposes, list)
            or not purposes
            or any(
                not isinstance(p, str) or not p.strip()
                for p in purposes
            )
        ):
            raise ValueError("Invalid memory purpose")

        if not isinstance(reference, str):
            raise ValueError("Invalid memory reference")

        # Never search when memory usage is disabled.
        if (
            policy == "none"
            or not allowed
            or not converted["allow_long_term_memory"]
        ):
            results.append(
                empty_context(
                    scope, policy, "not_requested"
                )
            )
            continue

        purpose = " / ".join(
            dict.fromkeys(purposes)
        )

        from agent.memory.memory_reference_strategy import (
            select_reference_strategy,
        )

        strategy = select_reference_strategy(reference)
        include_targets = spec.get('include_reference_targets') is True and policy == 'required'
        if include_targets and not strategy:
            from agent.supervisor.context.continuity.historical import latest_strategy
            strategy = latest_strategy(reference)

        query = reference.strip() or purpose

        search_options = {
            "query": query,
            "memory_types": list(MEMORY_TYPES),
        }

        if strategy:
            search_options = {
                key: deepcopy(value)
                for key, value in strategy.items()
                if key != "kind"
            }

        # Request-local cache only.
        # Never share cached memories across users.
        cache_key = (
            str(authenticated_user_id),
            purpose,
            repr(sorted(search_options.items())),
        )

        if cache_key not in cache:
            retrieved = retrieve_consultation_memory(
                memory_service,
                authenticated_user_id=str(
                    authenticated_user_id
                ),
                memory_policy=policy,
                memory_purpose=purpose,
                **search_options,
                limit=5,
                embedding_service=embedding_service,
            )

            validate_memory_context_result(retrieved)

            cache[cache_key] = deepcopy(retrieved)

        retrieved = deepcopy(cache[cache_key])

        status = retrieved["retrieval_status"]

        context = empty_context(
            scope, policy, status
        )

        if status == "found":
            for memory in retrieved["retrieved_memories"]:
                if memory["memory_type"] not in MEMORY_TYPES:
                    continue

                content = memory["content"]

                if not content.strip():
                    continue

                context["items"].append({
                    "source_ref": memory["source_ref"],
                    "memory_type": memory["memory_type"],
                    "content": content[:1200],
                    "usage": "reference_only",
                    "origin": "memory",
                })

            if not context["items"]:
                context["retrieval_status"] = "no_match"

        # Resolve only explicitly identifiable historical targets.
        if (
            policy == "required"
            and context["retrieval_status"] == "found"
        ):
            from agent.memory.memory_reference_resolver import (
                resolve_memory_reference,
            )

            if strategy:
                from agent.memory.memory_reference_resolver import (
                    resolve_latest_reference,
                )

                resolution = resolve_latest_reference(
                    strategy,
                    retrieved["retrieved_memories"],
                )
            else:
                resolution = resolve_memory_reference(
                    reference,
                    retrieved["retrieved_memories"],
                )

            context.update(resolution)
            if include_targets:
                from agent.supervisor.context.continuity.historical import project_reference_targets
                targets = project_reference_targets(reference, strategy, retrieved['retrieved_memories'])
                # Only authenticated structured recommendation identities are
                # returned. No prior numeric/eligibility conditions are copied.
                context['reference_targets'] = targets
                context['reference_status'] = 'resolved' if targets else 'unresolved'
                context['reference_summary'] = ('과거 추천 대상 확인; 현재 조건은 재조회 필요.' if targets else '')

        results.append(context)

    # Fail closed on any ownership violation.
    if any(
        row["retrieval_status"] == "access_denied"
        for row in results
    ):
        return [
            empty_context(
                spec["scope"],
                spec["policy"],
                "access_denied"
                if (
                    spec["policy"] != "none"
                    and spec["allow_long_term"]
                    and converted["allow_long_term_memory"]
                )
                else "not_requested",
            )
            for spec in scopes
        ]

    return results
