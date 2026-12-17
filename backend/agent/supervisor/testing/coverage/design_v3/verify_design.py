"""Static review manifest checks. No production imports, database or LLM calls."""
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parent

def load(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))

def dag(tasks):
    by_id = {t["task_id"]: t for t in tasks}
    assert len(by_id) == len(tasks), "duplicate task IDs"
    done, active = set(), set()
    def visit(tid):
        assert tid not in active, "cyclic dependency"
        if tid in done:
            return
        active.add(tid)
        for dep in by_id[tid]["depends_on"]:
            assert dep in by_id, f"unknown dependency: {dep}"
            visit(dep)
        active.remove(tid)
        done.add(tid)
    for tid, row in by_id.items():
        assert row["agent"] in {"product", "policy", "fund"}
        visit(tid)

def main():
    ts, ss, cs = (load(n) for n in ("templates.json", "scenarios.json", "acceptance_cases.json"))
    templates = {r["id"]: r for r in ts["templates"]}
    scenarios = {r["id"]: r for r in ss["scenarios"]}
    assert len(templates) == len(ts["templates"]) == 47
    assert len(scenarios) == len(ss["scenarios"]) == 16
    strategies = {k for k, v in scenarios.items() if v["source_mode"] == "strategy_compare"}
    assert len(strategies) == 12 and len(set(templates) - strategies) == 35
    assert set(scenarios) <= set(templates)
    assert {k for k, v in templates.items() if "scenario" in v["selection_roles"]} == strategies
    assert {k for k, v in scenarios.items() if v["source_execution_policy"] == "guidance_only"} == {"goal_debt_allocation", "goal_funding_comparison"}
    for tid, t in templates.items():
        dag(t["proposed_execution"]["tasks"])
        assert t["existing_contract"]["semantic_requirements"] is not None
        if tid in strategies:
            assert t["proposed_execution"]["scenario_recipe_ref"] == tid
    for sid, s in scenarios.items():
        branches = [b["id"] for b in s["source_branches"]]
        if sid in strategies:
            assert [b["branch_id"] for b in s["target_fixed_groups"]] == branches
            all_ids = set()
            for b in s["target_fixed_groups"]:
                tasks = b["fixed_work_units"]
                dag(tasks)
                ids = {x["task_id"] for x in tasks}
                assert not all_ids.intersection(ids)
                all_ids.update(ids)
        for branch, options in s["current_selectable_options"].items():
            assert branch in branches
            assert set(options) <= set(templates) - strategies
        for ex in s.get("target_extension_examples", []):
            assert ex["branch_id"] in branches and ex["template_id"] in set(templates) - strategies
    seen = set()
    for c in cs["cases"]:
        assert c["id"] not in seen
        seen.add(c["id"])
        expected = c["expected"]
        assert 0 <= expected["supervisor_llm_max"] <= 2
        assert expected["planner_calls"] == 0
        if "scenario" in expected:
            assert expected["scenario"] in set(scenarios) | {"PASS"}
        for key in ("general_templates", "retain_templates", "add_templates"):
            assert set(expected.get(key, [])) <= set(templates) - strategies
        for ex in expected.get("extensions", []):
            assert ex["template_id"] in set(templates) - strategies
            assert ex["branch_id"] in {x["id"] for x in scenarios[expected["scenario"]]["source_branches"]}
    print(f"STATIC DESIGN CHECK OK: {len(templates)} templates, {len(scenarios)} scenarios, {len(seen)} acceptance cases")
    print("No runtime, LLM, Profile, or graph integration tests executed.")

if __name__ == "__main__":
    main()
