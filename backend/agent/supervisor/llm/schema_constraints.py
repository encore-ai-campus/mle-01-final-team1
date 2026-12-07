"""Supervisor's model-facing schema, derived from the current server search contract.

No additional model calls; normalize_spec remains the authoritative runtime validator.
"""
from copy import deepcopy
from typing import Any

from agent.contracts.search_spec import (
    FACT_FIELDS, POLICY_FIELDS, POLICY_SORT, PRODUCT_FIELDS, PRODUCT_SORT,
    TARGETS, spec_schema,
)


def search_schema(agent: str) -> dict[str, Any]:
    if agent not in ("product", "policy"):
        raise ValueError("Unsupported search domain")
    common = deepcopy(spec_schema()["properties"])
    other_key = "semantic_query" if agent == "product" else "product_types"
    common.pop(other_key)
    common["targets"]["items"]["properties"]["kind"]["enum"] = sorted(TARGETS[agent])
    common["fact_fields"]["items"]["enum"] = sorted(FACT_FIELDS[agent])
    common["filters"]["items"]["properties"]["field"]["enum"] = sorted(
        PRODUCT_FIELDS if agent == "product" else POLICY_FIELDS
    )
    common["sort"]["items"]["properties"]["field"]["enum"] = sorted(
        PRODUCT_SORT if agent == "product" else POLICY_SORT
    )
    if agent == "product":
        common["product_types"]["minItems"] = 1
        common["review_constraints"]["items"]["properties"]["kind"]["enum"] = [
            "contract_condition", "join_condition"
        ]
    else:
        common["semantic_query"].update(minLength=1, maxLength=600)
        # Policy filters never accept numeric references.
        common["filters"]["items"]["properties"].pop("value_ref", None)
        common["filters"]["items"]["required"].append("value")
        common["targets"]["items"]["properties"].pop("institution_name", None)
    strategies=common['retrieval']['properties']['strategy']['enum']
    if agent=='product':
        common['retrieval']['properties']['strategy']['enum']=[x for x in strategies if x not in {'semantic','hybrid','graph'}]
        common['retrieval']['properties'].pop('target_regions',None)
    branches = []
    for mode in ("recommendations", "facts", "mixed"):
        props = deepcopy(common)
        props["mode"] = {"type": "string", "enum": [mode]}
        required = ["mode"]
        if mode == "facts":
            for key in ("product_types", "semantic_query", "filters", "sort", "requested_limit"):
                props.pop(key, None)
        else:
            required.append("product_types" if agent == "product" else "semantic_query")
        if mode == "recommendations":
            props.pop("targets")
            props.pop("fact_fields")
        else:
            required.extend(("targets", "fact_fields"))
            props["targets"]["minItems"] = 1
            props["fact_fields"]["minItems"] = 1
        branches.append({"type": "object", "properties": props, "required": required,
                         "additionalProperties": False})
    if agent == "policy":
        props = {k: deepcopy(common[k]) for k in ("semantic_query", "fact_fields", "review_focus")}
        props["mode"] = {"type": "string", "enum": ["facts"]}
        props["fact_fields"]["minItems"] = 1
        branches.append({"type": "object", "properties": props,
                         "required": ["mode", "semantic_query", "fact_fields"], "additionalProperties": False})
    # Additional v2 discovery branch; no recommendation budget or private targets.
    props = {k: deepcopy(common[k]) for k in ('fact_fields','review_focus','retrieval')}
    if agent=='policy': props['semantic_query']=deepcopy(common['semantic_query'])
    props['mode']={'type':'string','enum':['facts']}
    props['fact_fields']['minItems']=1
    branches.append({'type':'object','properties':props,'required':['mode','fact_fields','retrieval'],'additionalProperties':False})
    if agent=='policy':
        props=deepcopy(branches[0]['properties']); props.pop('semantic_query',None)
        branches.append({'type':'object','properties':props,'required':['mode','retrieval'],'additionalProperties':False})
    return {"anyOf": branches}


def decision_branches(schema: dict[str, Any]) -> dict[str, Any]:
    """Keep the historical object wire format; constrain valid kind/tool combinations.

    The Responses API function remains non-strict (optional fields/legacy shape).
    Server-side validation is required regardless of provider schema enforcement.
    """
    root = deepcopy(schema)
    p = root["properties"]
    common = {"reason": p["reason"], "intent": p["intent"]}
    branches = []

    def add(kind: str, keys: tuple[str, ...], required: tuple[str, ...], *,
            tool_name: str | None = None, tool_input: dict | None = None):
        props = {**common, "kind": {"type": "string", "enum": [kind]}}
        props.update({k: p[k] for k in keys})
        if tool_name is not None:
            props["tool_name"] = {"type": "string", "enum": [tool_name]}
            props["tool_input"] = tool_input
        branches.append({"type": "object", "properties": props,
                         "required": ["kind", "reason", *required],
                         "additionalProperties": False})

    # Reuse the references already generated by Pydantic, not guessed $defs paths.
    alternatives = p["tool_input"]["anyOf"]
    refs = {r["$ref"].split("/")[-1]: r for r in alternatives if "$ref" in r}
    add("call_tool", (), ("tool_name", "tool_input"), tool_name="profile_agent",
        tool_input={"anyOf": [refs["ProfileInspectSchema"], refs["ProfilePrepareSchema"]]})
    add("call_tool", (), ("tool_name", "tool_input"), tool_name="retrieve_memory",
        tool_input=refs["MemorySearchSchema"])
    add("call_tool", (), ("tool_name", "tool_input"), tool_name="prepare_scenarios",
        tool_input=refs["ScenarioDraftSchema"])
    add("submit_plan", ("execution_plan", "scenario_state", "selected_scenario_id", "goal_mode", "retry_task_ids"),
        ("intent", "execution_plan"))
    add("ask_user", ("pending_input", "goal_mode"), ("pending_input",))
    add("compose", ("goal_mode",), ())
    root["anyOf"] = branches
    return root
