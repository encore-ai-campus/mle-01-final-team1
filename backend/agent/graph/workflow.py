"""최상위 LangGraph 조립. 기존 Supervisor/DAG/AgentBinding을 사용한다.
configured_supervisor_factory는 인증 및 예산을 요청 단위로 주입한다.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Literal, TypedDict
from uuid import uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send

from agent.contracts.agent_io import AgentInput, AgentOutput
from agent.graph.observability import observe_node
from agent.consultation.requirements import (delivery_manifest, input_state, project_reported_profile, normalize_followup_field)
from agent.graph.state import MainState, RESET_OUTBOX
from agent.supervisor.contracts import SupervisorContractError, execution_waves, validate_intent_scenarios
from agent.supervisor.engine.contracts import SUPERVISOR_SCOPE_MESSAGES, SupervisorScopeError
from agent.supervisor.candidate_budget import SEARCH_AGENTS, validate_candidate_limits, search_agent_input
from agent.supervisor.tools.profile_fields import build_profile_view, merge_goals, PROFILE_FIELD_SETS
from agent.supervisor.graph import build_main_supervisor_node
from agent.supervisor.tools.memory import latest_user_text
from agent.graph.execution_policy import BudgetExceeded, budget_scope, get_budget, measured, task_scope, env_int
from agent.graph.fixed_retry import retry_roots, retry_capacity, reset_for_retry
from agent.graph.advice_handoff import recipe_paths, refresh_bindings
from agent.consultation.context import task_inputs, scoped_question, scoped_quotes, validate_dispatch_scope, scoped_answers
from agent.candidates.partial_fund import catalog_only_gap
from agent.consultation.clarification import combined_query
from agent.consultation.template_inputs import bound_quotes
from agent.consultation.resume_search import fingerprint, validate_resume
from agent.candidates.fanout import expand_ready, project_candidate_input, SCOPE
from agent.node_agents.search.display_details import without_display_details
from agent.consultation.recovery import (blocked_fund_tasks, catalog_period_not_user_input,
                                         shared_question_applies, task_index, diagnostic_code)
from agent.graph.state_delta import with_state_delta
from agent.nodes.review_common import run_acceptance, acceptance_passed
from agent.consultation.scope import (update_context, registry_for, project_inputs, projected_quotes, isolated_candidate_quotes,
                                     add_independent_work, add_candidate_fallbacks, roadmap_ready, ROADMAP_MARKER, candidate_quotes_isolated,
                                     covered_blocker, covered_goal_requirement, completed_independent)
from agent.graph.control import (
    collect_results, failed_output, is_current_result, candidate_issue,
    normalize_current, record_stage, select_wave, required_upstream, resolved_task_answers,
    archive_review_feedback, revision_feedback, work_replan_tasks, review_replan_tasks,
)


class WorkflowState(MainState, total=False):
    """개발 보고서와 휘발성 초안 채널은 공용 MainState에 추가하지 않는다."""
    workflow_report: dict[str, Any]
    advice_draft: dict[str, Any] | None
    reflection_advisory: dict[str, Any] | None


@dataclass(frozen=True)
class AgentBinding:
    """prepare는 필요한 필드 선택, invoke는 공통 AgentInput/AgentOutput 계약."""
    prepare: Callable[[MainState, dict[str, Any]], dict[str, Any]]
    invoke: Callable[[AgentInput, RunnableConfig], AgentOutput]


class TaskInvocation(TypedDict):
    agent: str
    agent_input: AgentInput


def _default_supervisor():
    from agent.supervisor import Supervisor
    from agent.supervisor.tools.integration import bind_mvp_ports
    return Supervisor(ports=bind_mvp_ports())


def _task_scenario(state: Mapping[str, Any], task: Mapping[str, Any]) -> dict | None:
    sid = task.get("scenario_id")
    if sid is None:
        return None
    matches = [b for b in (state.get("scenario_state") or {}).get("scenarios", []) if b["id"] == sid]
    if len(matches) != 1:
        raise SupervisorContractError("Task scenario is not uniquely defined")
    return deepcopy(matches[0])


def profile_view_for_task(state: MainState, task: Mapping[str, Any], task_type: str,
                          **options: Any) -> dict[str, Any]:
    """기존 Supervisor Field Set을 사용한다."""
    branch = _task_scenario(state, task)
    supplied = (state.get("intent") or {}).get("supplied_values") or {}
    overrides = (branch or {}).get("overrides") or {}
    assumptions = (branch or {}).get("assumptions") or {}
    if "goals" in PROFILE_FIELD_SETS[task_type][0] and ("goals" in supplied or "goals" in overrides):
        goals = supplied.get("goals", (state.get("basic_profile") or {}).get("goals"))
        if "goals" in overrides:
            goals = merge_goals(goals, overrides["goals"], replace=assumptions.get("goal_mode") == "replace")
        options["goal_view"] = {"goals": goals}
    view = build_profile_view(state, task_type, scenario=branch, **options)
    for key in ("holding_actions", "liability_actions", "horizon_months", "allocation_pct", "notes"):
        if key in assumptions:
            view[key] = deepcopy(assumptions[key])
    baseline = (state.get("scenario_state") or {}).get("baseline_ref")
    if branch is not None and baseline is not None:
        view["baseline_ref"] = baseline
    return view


def _build_input(binding: AgentBinding, state: WorkflowState, task: dict, *, require_acceptance=False) -> AgentInput:
    plan = state["execution_plan"]
    upstream = required_upstream(plan, state.get("agent_results") or {}, task,
                                 reviews=(state.get("review_results") or {}) if require_acceptance else None)
    validate_dispatch_scope(task, plan, upstream, state.get("scenario_state"))
    from agent.supervisor.engine.execution.scoped_runtime import reserved, project_input
    if reserved(task):
        # A fixed scoped job carries only its server-verified inputs. It never
        # falls through to global profile or another scenario's input projection.
        return project_input(state, task, {"task_id": task["task_id"], "run_id": task["run_id"],
            "plan_revision": plan["revision"], "scenario_id": task.get("scenario_id"),
            "objective": task["objective"], "user_query": task["objective"]})
    upstream = project_candidate_input(task, upstream, plan["revision"])
    upstream = without_display_details(upstream)
    answers = scoped_answers(state, task, resolved_task_answers(state, task))
    feedback = revision_feedback(state, task)
    branch = _task_scenario(state, task)
    snapshot = {k: deepcopy(v) for k, v in state.items() if k in MainState.__annotations__}
    if (state.get("scenario_state") or {}).get("scenarios"):
        snapshot.pop("consultation_context", None)
        snapshot["messages"] = []
        snapshot.pop("conversation_summary", None)
        snapshot.pop("memory", None)
    snapshot["agent_results"] = deepcopy(upstream)
    snapshot["scenario_state"] = ({**{k: deepcopy(v) for k, v in state["scenario_state"].items()
                                      if k not in {"scenarios", "preparation"}}, "scenarios": [branch]}
                                  if branch is not None else None)
    visible = set(task["depends_on"]) | {task["task_id"]}
    snapshot["execution_plan"] = {**deepcopy(plan), "tasks": [deepcopy(t) for t in plan["tasks"]
                                                              if t["task_id"] in visible]}
    snapshot["pending_input"] = [deepcopy(q) for q in state.get("pending_input") or []
                                 if q.get("scenario_id") in {None, task.get("scenario_id")}
                                 and q.get("target") in {"profile", "supervisor", task["task_id"]}]
    for key in ("agent_outbox", "review_results", "superseded_results", "final_advice", "post_response",
                "memory_candidates", "basic_profile_changes", "financial_profile_changes"):
        snapshot.pop(key, None)
    snapshot = project_reported_profile(snapshot, task, branched=bool((state.get('scenario_state') or {}).get('scenarios')))
    selected = binding.prepare(snapshot, deepcopy(task))
    optional = {"profile_view", "upstream_results", "extra_answers", "prior_advice", "revision_feedback"}
    if not isinstance(selected, dict) or set(selected) - optional:
        raise SupervisorContractError("AgentBinding.prepare returned unsupported fields")
    if not isinstance(selected.get("profile_view"), dict):
        raise SupervisorContractError("profile_view must be selected by the adapter")
    for name, value in (("upstream_results", upstream), ("extra_answers", answers), ("revision_feedback", feedback)):
        if name in selected and selected[name] != value:
            raise SupervisorContractError("Adapter cannot replace authoritative " + name)
    payload = {k: deepcopy(v) for k, v in selected.items() if k in {"profile_view", "prior_advice"}}
    payload.update(task_id=task["task_id"], run_id=task["run_id"], plan_revision=plan["revision"],
                   scenario_id=task.get("scenario_id"), objective=task["objective"],
                   user_query=scoped_question(task, state.get("scenario_state"), combined_query(state.get("consultation_context"), latest_user_text(state) or "")))
    if SCOPE in task:
        payload[SCOPE] = deepcopy(task[SCOPE])
    if "consultation_context" in state:
        payload["consultation_inputs"] = task_inputs(state.get("consultation_context"), task, state.get("scenario_state"))
        payload["source_quotes"] = scoped_quotes(task, state.get("scenario_state"), state.get("messages"), state.get("pending_input"))
        payload["consultation_inputs"] = project_inputs(state, task, payload["consultation_inputs"])
        quotes = projected_quotes(payload, registry_for(state))
        if quotes is not None:
            payload["source_quotes"] = quotes
            monthly = payload["consultation_inputs"].get("monthly_contribution_krw") or {}
            if monthly.get("entity_ref") == "new_savings":
                payload["user_query"] = task["objective"]
        elif candidate_quotes_isolated(state,task):
            # Absence of a scoped amount does not authorize using existing-contract quotes.
            # A goal candidate keeps only the user's payment-timing phrase.
            payload["source_quotes"] = isolated_candidate_quotes(payload["consultation_inputs"], payload["source_quotes"])
        own = bound_quotes(state.get("consultation_context"), task)
        if own is not None:
            # Another template's amounts must not reach this task as text either.
            payload["source_quotes"] = own
            payload["user_query"] = "\n추가 답변: ".join(own)
    if upstream:
        payload["upstream_results"] = upstream
    if answers:
        payload["extra_answers"] = answers
    if feedback:
        payload["revision_feedback"] = feedback
    if task["agent"] in SEARCH_AGENTS:
        payload = search_agent_input(task, payload)
    return payload


def _repairable_work(state):
    """A catalog-only gap (see catalog_only_gap) is not repairable by a new plan.
    Only missing input/plan-correctable errors warrant another planning call.
    No automatic replan for exhausted budgets, transport/auth failures, invalid retriever
    envelopes or arbitrary code errors. Existing legacy tests use their old policy.
    """
    results = state.get("agent_results") or {}
    tasks = {t["task_id"]: t for t in (state.get("execution_plan") or {}).get("tasks", [])}
    return [tid for tid in work_replan_tasks(state)
            if (tasks[tid].get("status") == "needs_input" and not catalog_only_gap(results.get(tid)))
            or bool(set((results.get(tid) or {}).get("warnings") or []) & {"INVALID_SEARCH_INPUT", "INVALID_PROFILE_VIEW"})]


def build_workflow(*, supervisor_factory: Callable[[], Any] | None = None,
                   agents: Mapping[str, AgentBinding] | None = None,
                   max_execution_replans: int = 1, complete: bool = False,
                   advice_model=None,
                   fund_replay=None, max_advice_repairs: int = 1,
                   configured_supervisor_factory: Callable[[RunnableConfig], Any] | None = None,
                   fixed_plan_retries: bool = False, reflection_reviewer=None):
    """complete=True: 실제 검수·종합·출력 실행. False: 기존 연결 확인용 그래프.
    Existing injection interfaces remain supported. Production uses an explicit config factory.
    """
    if type(max_execution_replans) is not int or not 0 <= max_execution_replans <= 1:
        raise ValueError("max_execution_replans must be 0 or 1")
    if type(max_advice_repairs) is not int or not 0 <= max_advice_repairs <= 1:
        raise ValueError("max_advice_repairs must be 0 or 1")
    if supervisor_factory is not None and configured_supervisor_factory is not None:
        raise ValueError("Choose only one supervisor factory")
    factory = supervisor_factory or _default_supervisor
    registry = dict(agents or {})
    graph = StateGraph(WorkflowState, input_schema=MainState)
    first_advice_stage = "reflection_stage" if complete else "final_advice_stage"

    def entry(state: WorkflowState):
        if not latest_user_text(state):
            raise ValueError("MainState.messages에 사용자 질문이 필요합니다.")
        report = record_stage({}, "entry", "completed")
        if complete: report["mode"] = "consultation"
        update = {"workflow_report": report, "agent_outbox": [RESET_OUTBOX], "final_advice": None,
                  "advice_draft": None, "reflection_advisory": None}
        # Production only. Reuse the API's authenticated consultation state; no DB writes.
        if complete and "consultation_context" in state:
            update["consultation_context"] = update_context(state, latest_user_text(state))
        return update

    def _guardrail_report(state, stage, decision):
        report = record_stage(state, stage + "_guardrail",
                              "completed" if decision["status"] == "pass" else "failed",
                              decision["code"])
        report.setdefault("guardrails", {})[stage] = decision
        return report

    def input_guardrail(state: WorkflowState, config: RunnableConfig) -> Command[Literal["context_loader", "output_guardrail"]]:
        from agent.nodes.input_guard import validate_input
        from agent.nodes.guardrail_hooks import check_guardrail, blocked_update
        # Keep existing format checks. The placeholder is not an authorization
        # to bypass authentication, input contracts, or verified finance data.
        question = validate_input(state)
        with budget_scope(get_budget(config)):
            decision = check_guardrail(config, "input", question)
        report = _guardrail_report(state, "input", decision)
        if decision["status"] != "pass":
            return Command(update=blocked_update(report), goto="output_guardrail")
        return Command(update={"workflow_report": report}, goto="context_loader")

    def output_guardrail(state: WorkflowState, config: RunnableConfig):
        from agent.nodes.guardrail_hooks import check_guardrail, blocked_update
        # At this point Renderer / ask_user produced the actual graph response.
        # Existing output_guard has already verified financial advice when present.
        response = (state.get("workflow_report") or {}).get("response")
        budget = get_budget(config)
        with budget_scope(budget):
            decision = check_guardrail(config, "output", response)
        report = _guardrail_report(state, "output", decision)
        if budget is not None:
            report["execution"] = budget.report()
        if decision["status"] != "pass":
            return blocked_update(report)
        return {"workflow_report": report}

    def context_loader(state: WorkflowState):
        from agent.nodes.context import load_context
        return {**load_context(state), "workflow_report": record_stage(state,"context_loader","completed")}

    def _supervisor_diagnostics(report, instance):
        # Counts and status codes only, never user contract data: which template
        # gate decided the route and what the read-only contract intake found.
        gate = getattr(instance, "template_gate", None)
        if isinstance(gate, dict):
            report["template_gate"] = deepcopy(gate)
        paths = recipe_paths(instance)
        if paths:
            report["recipe_template_paths"] = paths
        intake = getattr(instance, "phase2_context", None)
        if isinstance(intake, dict):
            report["contract_intake"] = {"count": len(intake.get("records", [])), "statuses": [
                {"kind": r["product_type"], "profile": r["profile_match"]["status"], "catalog": r["public_reference"]["status"]}
                for r in intake.get("records", [])]}

    def supervisor(state: WorkflowState, config: RunnableConfig) -> Command:
        budget = get_budget(config)
        instance = None
        try:
            instance = configured_supervisor_factory(config) if configured_supervisor_factory is not None else factory()
            with budget_scope(budget):
                command = build_main_supervisor_node(instance)(state)
        except Exception as exc:
            # Legacy graph/test contract retains raising behavior. Production turns
            # terminal planning failures into an explicit safe response. A failed
            # replan must not destroy independently verified earlier task results.
            if budget is None:
                raise
            report = record_stage(state, "supervisor", "failed", type(exc).__name__)
            report["supervisor_error"] = type(exc).__name__
            _supervisor_diagnostics(report, instance)

            from agent.supervisor.llm.openai_api import OpenAIConnectionError

            if isinstance(exc, OpenAIConnectionError):
                import re

                message = str(exc)

                if re.fullmatch(r"OpenAI HTTP (400|401|403|404|429): .{1,120}", message):
                    report["supervisor_error_detail"] = message
                elif message in {
                    "OpenAI API 통신 또는 응답 읽기에 실패했습니다.",
                    "OpenAI 응답이 정상 완료되지 않았습니다.",
                }:
                    report["supervisor_error_detail"] = message

            if isinstance(exc, SupervisorContractError):
                # Server-authored contract message (keys/IDs only). Cut any nested
                # validator echo of input values and bound the length.
                detail = str(exc).splitlines()[0].split("input_value")[0].strip()[:200]
                if detail:
                    report["supervisor_error_detail"] = detail
            code = diagnostic_code(str(exc))
            if code:
                report["supervisor_error_code"] = code
            if report.get("replans") and state.get("execution_plan"):
                return Command(update={"workflow_report": report}, goto=first_advice_stage)
            if isinstance(exc, SupervisorScopeError) and code in SUPERVISOR_SCOPE_MESSAGES:
                report["supervisor_scope_code"] = code
            return Command(update={"workflow_report": report, "phase": "failed", "final_advice": None}, goto="renderer")
        report = record_stage(state, "supervisor", "completed")
        report["supervisor_route"] = command.goto
        target = first_advice_stage if command.goto in ("final_advice", "final_advice_stage") else command.goto
        update=dict(command.update)
        summary = getattr(instance, 'summary_request', None)
        if complete and summary is not None and target == first_advice_stage:
            from agent.supervisor.services.summary_recall import read_summary
            with budget_scope(budget), measured(budget, 'summary_recall'):
                status, answer = read_summary(instance.ports, summary)
            report.update(status='completed', summary_recall=status, financial_advice_available=False,
                          response={'schema_version': 'consultation.v1', 'answer': answer,
                                    'candidate_cards': [], 'comparisons': [], 'questions': [], 'dashboard': None})
            return Command(update={**update, 'phase': 'completed', 'workflow_report': report,
                                   'memory_candidates': []}, goto='output_guardrail')
        from agent.profile.explicit_registration import NONBLOCKING_ACTIONS
        profile_action = getattr(instance, 'profile_action', None)
        if (complete and command.goto == 'ask_user' and isinstance(profile_action, str) and profile_action in NONBLOCKING_ACTIONS
                and not any(update.get(k) for k in ('basic_profile_changes', 'financial_profile_changes', 'execution_plan'))
                and not any(state.get(k) for k in ('basic_profile_changes', 'financial_profile_changes', 'execution_plan'))):
            report['profile_action'] = profile_action
        intake=getattr(instance,"phase2_context",None)
        if isinstance(intake,dict):
            # Preserve the verified Supervisor patch before adding contract facts.
            ctx=deepcopy(update.get("consultation_context",state.get("consultation_context")) or {})
            ctx.pop("reported_contracts_v2",None)
            if intake.get("records"):ctx["reported_contracts_v2"]=deepcopy(intake)
            update["consultation_context"]=ctx
        _supervisor_diagnostics(report, instance)
        return Command(update={**update, "workflow_report": report}, goto=target)

    def expand_candidate_work(plan, results, reviews, scenario):
        def accepted_candidate_issue(task, result):
            issue = candidate_issue(task, result)
            if issue is None and complete and not acceptance_passed(reviews.get(task["task_id"]), task.get("run_id")):
                return "RESULT_NOT_ACCEPTED"
            return issue
        return expand_ready(plan, results, reviews, scenario, current_result=is_current_result,
                            candidate_issue=accepted_candidate_issue, validate=validate_candidate_limits)

    def record_expansions(report, plan, scenario, events):
        if not events: return
        report.setdefault("candidate_expansions", []).extend(deepcopy(events))
        affected = {tid for event in events for tid in event["replaced_task_ids"] + event["child_task_ids"]}
        for tid in affected: report["tasks"].pop(tid, None)
        for task in plan["tasks"]:
            if task["task_id"] in affected:
                report["tasks"][task["task_id"]] = {"status": task["status"], "agent": task["agent"], "run_id": task.get("run_id")}
        report["planned_waves"] = execution_waves(plan, scenario)

    def _validate_plan(state: WorkflowState):
        plan, scenario = state.get("execution_plan"), state.get("scenario_state")
        validate_intent_scenarios(state.get("intent"), scenario)
        validate_candidate_limits(plan, scenario)
        resume_results, reused = validate_resume(state, plan, registry,
            lambda binding, snapshot, task: _build_input(binding, snapshot, task, require_acceptance=complete))
        plan, results, reviews = normalize_current(plan, resume_results, state.get("review_results") or {})
        independent = []
        from agent.supervisor.engine.execution.scoped_runtime import has_scoped_plan, advice_bindings
        if complete and not has_scoped_plan(state, plan):
            plan, independent = add_independent_work(plan, state, scenario, validate_candidate_limits)
        acceptance_counts = {}
        if complete:
            reviews, acceptance_counts = run_acceptance({**state, "execution_plan": plan, "agent_results": results, "review_results": reviews}, replay=fund_replay)
        plan, results, reviews, expansions = expand_candidate_work(plan, results, reviews, scenario)
        report = record_stage(state, "plan_validator", "completed")
        if complete: report["acceptance"] = acceptance_counts
        report["planned_waves"] = execution_waves(plan, scenario)
        if independent: report.setdefault("independent_work", []).extend(independent)
        if reused:
            report["resumed_search_tasks"] = reused
            report.setdefault("search_input_hashes", {}).update({tid:(state.get("consultation_context") or {})["resume_search"]["hashes"][tid] for tid in reused})
        prior_tasks = report.get("tasks", {}) if report.get("plan_revision") == plan["revision"] else {}
        report["tasks"] = {}
        report["plan_revision"] = plan["revision"]
        archived = archive_review_feedback(state.get("agent_results") or {}, state.get("review_results") or {},
                                           results, state.get("superseded_results") or {})
        for task in plan["tasks"]:
            old = prior_tasks.get(task["task_id"], {})
            kept = old if old.get("status") == task["status"] and old.get("run_id") == task.get("run_id") else {}
            report["tasks"][task["task_id"]] = {**kept, "status": task["status"], "agent": task["agent"],
                                                  "run_id": task.get("run_id")}
        record_expansions(report, plan, scenario, expansions)
        if fixed_plan_retries:
            refresh_bindings(state, plan, report)
        else:
            if has_scoped_plan(state, plan):
                bindings = advice_bindings(state, plan)
                if bindings is not None:
                    report["advice_template_bindings"] = bindings
                else:
                    report.pop("advice_template_bindings", None)
        return {"execution_plan": plan, "agent_results": results, "review_results": reviews,
                "superseded_results": archived, "phase": "executing", "workflow_report": report}

    def plan_validator(state: WorkflowState):
        if not fixed_plan_retries:
            return _validate_plan(state)
        try:
            return _validate_plan(state)
        except Exception as exc:
            # Invalid plan: do not execute it or turn it into verified advice.
            report = record_stage(state, "plan_validator", "failed", type(exc).__name__)
            report["connection_failure"] = {"stage": "plan_validator", "error_type": type(exc).__name__}
            report.pop("advice_template_bindings", None)
            return {"phase": "failed", "final_advice": None, "workflow_report": report,
                    "agent_outbox": [RESET_OUTBOX]}

    def after_plan_validation(state: WorkflowState):
        return "renderer" if (state.get("workflow_report") or {}).get("connection_failure") else "dispatcher"

    def dispatcher(state: WorkflowState, config: RunnableConfig) -> Command:
        plan = deepcopy(state["execution_plan"])
        report = record_stage(state, "dispatcher", "completed")
        wave = select_wave(plan, set(registry), reviews=(state.get("review_results") or {}) if complete else None)
        by_id = {task["task_id"]: task for task in plan["tasks"]}
        if not wave:
            for task in plan["tasks"]:
                if task["status"] == "pending":
                    report["tasks"][task["task_id"]] = {"status": "pending", "reason": "dependency_not_ready"}
            return Command(update={"workflow_report": report}, goto=after_work(state, config))
        report["waves"].append([{"task_id": tid, "action": action} for tid, action in wave])
        sends = []
        preparation_failures = []
        for tid, action in wave:
            task = by_id[tid]
            if action != "execute":
                task.update(status="skipped", run_id=None)
                report["tasks"][tid] = {"status": "skipped", "reason": action}
                continue
            task.update(status="running", run_id=f"run_{uuid4().hex}")
            try:
                payload = _build_input(registry[task["agent"]], state, task, require_acceptance=complete)
                sig=fingerprint(task,payload)
                if sig: report.setdefault("search_input_hashes",{})[tid]=sig
            except Exception as exc:
                identity = {"task_id": tid, "run_id": task["run_id"], "plan_revision": plan["revision"],
                            "scenario_id": task.get("scenario_id")}
                preparation_failures.append(failed_output(identity, "ADAPTER_PREPARE_ERROR:" + type(exc).__name__))
                report["tasks"][tid] = {"status": "running", "run_id": task["run_id"],
                                         "reason": "adapter_prepare_failed", "error_type": type(exc).__name__}
                continue
            report["tasks"][tid] = {"status": "running", "run_id": task["run_id"]}
            # Names only, bound to this actual task/run/revision/scenario. Never
            # duplicate the full AgentInput or expose financial values in diagnostics.
            availability = delivery_manifest(payload, task["agent"])
            if availability is not None:
                report.setdefault("input_availability", {})[tid] = availability
            sends.append(Send("task_runner", {"agent": task["agent"], "agent_input": payload}))
        update = {"execution_plan": plan, "workflow_report": report}
        if preparation_failures:
            update["agent_outbox"] = preparation_failures
        return Command(update=update, goto=sends if sends else "skip_unavailable")

    def task_runner(state: TaskInvocation, config: RunnableConfig):
        payload = deepcopy(state["agent_input"])
        budget = get_budget(config)
        try:
            with budget_scope(budget), task_scope(budget, payload["run_id"]), measured(budget, "agent."+state["agent"]):
                if budget is not None:
                    budget.ensure_time()
                output = registry[state["agent"]].invoke(deepcopy(payload), config)
            if not is_current_result(output, payload, payload["plan_revision"]):
                output = failed_output(payload, "INVALID_AGENT_OUTPUT")
        except BudgetExceeded as exc:
            output = failed_output(payload, str(exc))
        except Exception as exc:
            output = failed_output(payload, f"AGENT_ERROR:{type(exc).__name__}")
        return {"agent_outbox": [output]}

    def skip_unavailable(state: WorkflowState):
        return {"workflow_report": record_stage(state, "skip_unavailable", "skipped", "no_callable_task_in_wave")}

    def collector(state: WorkflowState):
        outbox = state.get("agent_outbox") or []
        partial_diagnostics = {}
        if complete:
            from agent.candidates.partial_fund import preserve_terminal_outputs
            outbox, partial_diagnostics = preserve_terminal_outputs(state, outbox)
        plan, results, report = collect_results(state["execution_plan"], state.get("agent_results") or {},
                                               outbox, state["workflow_report"])
        for tid, diagnostic in partial_diagnostics.items():
            report["tasks"].setdefault(tid, {})["partial_calculation"] = diagnostic
        scenario = state.get("scenario_state")
        reviews = state.get("review_results") or {}
        if complete:
            reviews, report["acceptance"] = run_acceptance({**state, "execution_plan": plan, "agent_results": results, "review_results": reviews}, replay=fund_replay)
        # Do not discard the already accepted wave if an optional expansion fails.
        # Stage the plan/report together; never publish a half-expanded DAG.
        before = (deepcopy(plan), deepcopy(results), deepcopy(reviews), deepcopy(report)) if fixed_plan_retries else None
        try:
            plan, results, reviews, expansions = expand_candidate_work(plan, results, reviews, scenario)
            if complete:
                # Preserve the original required edge; independent additions are server-owned.
                plan, additions = add_candidate_fallbacks(plan, state, results, scenario, validate_candidate_limits)
                if additions:
                    report.setdefault("independent_work", []).extend(additions)
                    for tid in additions: report["tasks"][tid] = {"status":"pending","agent":"fund","run_id":None}
                    plan, results, reviews, more = expand_candidate_work(plan, results, reviews, scenario)
                    expansions.extend(more)
            record_expansions(report, plan, scenario, expansions)
            if fixed_plan_retries:
                refresh_bindings(state, plan, report)
        except Exception as exc:
            if before is None:
                raise
            plan, results, reviews, report = before
            for task in plan["tasks"]:
                if task["status"] == "pending":
                    task.update(status="skipped", run_id=None)
                    report["tasks"][task["task_id"]] = {"status": "skipped", "reason": "connection_expansion_failed"}
            report.pop("advice_template_bindings", None)
            report["advice_binding_status"] = {"status": "unbound", "source": "connection_expansion_failed"}
            report["connection_failure"] = {"stage": "collector_expansion", "error_type": type(exc).__name__}
        report["stages"].append({"stage": "collector", "status": "failed" if report.get("connection_failure") else "completed"})
        return {"execution_plan": plan, "agent_results": results, "review_results": reviews, "agent_outbox": [RESET_OUTBOX], "workflow_report": report}

    def after_work(state: WorkflowState, config: RunnableConfig):
        attempts = sum(r["reason"] == "execution_blocked" for r in state["workflow_report"]["replans"])
        budget = get_budget(config)
        if fixed_plan_retries:
            targets = retry_roots(state, "execution_blocked")
            if (targets and attempts < max_execution_replans
                    and not (state.get("workflow_report") or {}).get("reflection_repair_attempted")):
                if budget is None or retry_capacity(budget, state["execution_plan"], targets,
                        concurrency=env_int("CONSULTATION_MAX_CONCURRENCY", 4, 1, 12)):
                    return "replan_execution"
                budget.note("REPLAN_SKIPPED_BUDGET", reason="execution_blocked")
            # User input and permanent specialist failures never trigger a blind retry.
            drafts = _clarification_drafts(state)
            questions = [*drafts, *_active_task_questions(state)]
            if questions and not (complete and not any(q.get('status') == 'pending' for q in state.get('pending_input') or [])
                    and any(t.get('status') == 'completed' for t in task_index(state).values())):
                return "clarify_work"
            return after_acceptance(state, config)
        if budget is None:  # preserve the legacy connection-check policy
            targets = work_replan_tasks(state)
            return "replan_execution" if targets and attempts < max_execution_replans else after_acceptance(state, config)
        drafts = _clarification_drafts(state)
        questions = [*drafts, *_active_task_questions(state)]
        tasks = task_index(state)
        # Repair internal binding/tool failures first; don't burn a planning call for
        # a task whose actual missing user fact has already become a question.
        targets = [tid for tid in _repairable_work(state)
                   if not covered_goal_requirement(state,tid) and not any(shared_question_applies(q, tasks[tid], tasks) for q in questions)]
        blocked = [b for b in blocked_fund_tasks(state) if not covered_blocker(state,b["task_id"])]
        if (targets or blocked) and attempts < max_execution_replans:
            if budget.can_replan():
                return "replan_execution"
            # Too late to run a new revision: keep the current results (partial answer).
            budget.note("REPLAN_SKIPPED_BUDGET", reason="execution_blocked")
        if questions:
            # Existing blocking questions retain the old path. New questions can
            # accompany a verified partial answer; review before making that choice.
            if (complete and not any(q.get('status')=='pending' for q in state.get('pending_input') or [])
                    and any(t.get('status')=='completed' for t in tasks.values())):
                return after_acceptance(state, config)
            return "clarify_work"
        return after_acceptance(state, config)

    def _active_task_questions(state):
        tasks = task_index(state)
        return [q for q in state.get('pending_input') or [] if isinstance(q, dict)
                and q.get('status') == 'pending' and any(
                    t.get('status') == 'needs_input' and not covered_goal_requirement(state,t['task_id']) and shared_question_applies(q, t, tasks)
                    for t in tasks.values())]

    def _clarification_drafts(state):
        from agent.consultation.context import FIELDS, canonical, field_info
        from agent.supervisor.tools.profile_fields import READ_FIELDS
        from agent.candidates.partial_fund import missing_user_fields, FUND_USER_FIELDS
        from agent.consultation.branch_answers import branch_labels
        branches=branch_labels(state.get('scenario_state'))
        drafts=[]; prior=state.get('pending_input') or []
        plan=state.get('execution_plan') or {}; tasks=task_index(state)
        for task in plan.get('tasks',[]):
            if task.get('status') not in ('needs_input','completed') or covered_goal_requirement(state,task['task_id']):continue
            out=(state.get('agent_results') or {}).get(task['task_id']) or {}
            if not is_current_result(out,task,plan['revision']):continue
            known=project_inputs(state,task,task_inputs(state.get('consultation_context'),task,state.get('scenario_state')))
            answered=scoped_answers(state,task,resolved_task_answers(state,task))
            for f in missing_user_fields(task,out):
                # The actual delivered payload, authenticated profile and exact
                # scoped answers are authoritative. A known-but-unusable value
                # goes through the existing bounded replan/partial-answer path;
                # it is not a new question to the user. Invalid input can still
                # be corrected. Never use facts from another scenario.
                availability=input_state(state,task,f,out,scoped_facts=known,scoped_answers=answered)
                if availability in ('delivered','available_upstream'):continue
                f=normalize_followup_field(f)
                if canonical(f) not in FIELDS and f not in READ_FIELDS and not (task.get('agent')=='fund' and f in FUND_USER_FIELDS):continue
                if catalog_period_not_user_input(f,out,task,state,current_result=is_current_result,candidate_issue=candidate_issue):continue
                # Multiple named goal deadlines are not one global term. An already
                # scheduled independent roadmap supplies the goal calculation.
                if canonical(f)=='term_months' and task.get('scenario_id') is None and task.get('agent')=='fund' and not task.get('candidate_source_task_id') and roadmap_ready(registry_for(state)) and completed_independent(state,ROADMAP_MARKER):
                    issues=[i for i in (out.get('data') or {}).get('missing_requirements',[]) if isinstance(i,dict) and i.get('field')==f]
                    if issues and all(i.get('tool')=='allocate_goal_schedule' for i in issues):continue
                if any(isinstance(q,dict) and f in [normalize_followup_field(k) for k in q.get('fields',[])] and shared_question_applies(q,task,tasks)
                       and (q.get('status')!='resolved' or availability!='invalid')
                       for q in [*prior,*drafts]):continue
                label,kind=field_info(f)
                if kind=='unsupported':continue
                branch=branches.get(task.get('scenario_id'))
                scope=f"'{branch}' 계산에 필요한 " if branch else ''
                drafts.append({'question':f'{scope}{label} 정보를 확인해 주세요.', 'fields':[f], 'target':task['task_id'], 'scenario_id':task.get('scenario_id')})
        return drafts[:8]

    def clarify_work(state: WorkflowState):
        from agent.supervisor.clarification import merge_pending_questions
        drafts=_clarification_drafts(state)
        pending=merge_pending_questions(drafts,state,state.get('scenario_state')) if drafts else deepcopy(state.get('pending_input') or [])
        return {'pending_input':pending,'phase':'waiting_for_user','workflow_report':record_stage(state,'clarify_work','completed')}

    def after_collect(state: WorkflowState, config: RunnableConfig):
        if fixed_plan_retries and (state.get("workflow_report") or {}).get("connection_failure"):
            return first_advice_stage
        return "dispatcher" if select_wave(state["execution_plan"], set(registry), reviews=(state.get("review_results") or {}) if complete else None) else after_work(state, config)

    def replan_node(reason: str):
        def node(state: WorkflowState, config: RunnableConfig):
            report = record_stage(state, "replan", "completed", reason)
            if fixed_plan_retries:
                roots = retry_roots(state, reason)
                patch, old_runs = reset_for_retry(state, roots, reason)
                report["replans"].append({"reason": reason, "mode": "fixed_plan", "task_ids": roots,
                    "affected_task_ids": list(old_runs), "previous_runs": old_runs,
                    "plan_revision": state["execution_plan"]["revision"], "blocked_fund_tasks": [],
                    "diagnostics": {tid: deepcopy(report["tasks"].get(tid, {})) for tid in roots}})
                for task in patch["execution_plan"]["tasks"]:
                    tid = task["task_id"]
                    if tid in old_runs:
                        report["tasks"][tid] = {"status": "pending", "agent": task["agent"], "run_id": None}
                        for key in ("input_availability", "search_input_hashes"):
                            if key in report: report[key].pop(tid, None)
                return {**patch, "workflow_report": report}
            tasks = review_replan_tasks(state) if reason == "review_rejected" else (_repairable_work(state) if get_budget(config) is not None else work_replan_tasks(state))
            blocked = blocked_fund_tasks(state) if reason == "execution_blocked" and get_budget(config) is not None else []
            report["replans"].append({"reason": reason, "task_ids": tasks,
                                      "plan_revision": state["execution_plan"]["revision"],
                                      "blocked_fund_tasks": blocked,
                                      "diagnostics": {tid: deepcopy(report["tasks"].get(tid, {})) for tid in tasks}})
            return {"workflow_report": report}
        return node

    def skipped_stage(name: str):
        def node(state: WorkflowState):
            return {"workflow_report": record_stage(state, name, "skipped", "stage_not_implemented")}
        return node

    def after_acceptance(state: WorkflowState, config: RunnableConfig):
        plan = state.get("execution_plan") or {}
        budget = get_budget(config)
        if (review_replan_tasks(state) and plan.get("review_retry_count", 0) < 1
                and not any(r["reason"] == "review_rejected" for r in state["workflow_report"]["replans"])):
            roots = review_replan_tasks(state)
            if budget is None or (retry_capacity(budget, plan, roots,
                    concurrency=env_int("CONSULTATION_MAX_CONCURRENCY", 4, 1, 12)) if fixed_plan_retries else budget.can_replan()):
                return "replan_review"
            # Answer with the passed results; the rejected ones stay excluded.
            budget.note("REPLAN_SKIPPED_BUDGET", reason="review_rejected")
        if not complete:
            return "comparison" if len((state.get("scenario_state") or {}).get("scenarios", [])) > 1 else "final_advice_stage"
        if _clarification_drafts(state):
            from agent.candidates.partial_fund import has_reviewed_display
            if not has_reviewed_display(state):return "clarify_work"
        return first_advice_stage


    def reflection_stage(state: WorkflowState, config: RunnableConfig):
        # The model cannot route the graph. Only the native structural audit
        # can authorize the existing same-plan review retry.
        from agent.node_agents.reflection.graph_stage import run_stage
        from agent.graph.control import general_route
        budget = get_budget(config)
        # Invalid optional concurrency configuration must not block advice.
        try:
            concurrency = env_int("CONSULTATION_MAX_CONCURRENCY", 4, 1, 12)
        except ValueError:
            concurrency = 4
        update, retry = run_stage(
            state, config=config, general=general_route(state),
            fast_path=bool(budget is not None and budget.route == "public_rate"
                           and advice_model is None),
            fixed_plan_retries=fixed_plan_retries, concurrency=concurrency,
            reviewer=reflection_reviewer, allow_live_model=advice_model is None)
        return Command(update=update, goto="replan_review" if retry else "final_advice_stage")


    def final_advice(state: WorkflowState,config: RunnableConfig):
        if not complete:
            return {"phase":"composing","final_advice":None,
                    "workflow_report":record_stage(state,"final_advice","skipped","stage_not_implemented")}
        from agent.node_agents.final_advice_agent import run_final_advice
        from agent.graph.control import general_route
        general=general_route(state)
        captured=[]
        prior=state['workflow_report']
        from agent.node_agents.reflection.node import take_advisory
        advisory = take_advisory(state)
        repair_code=None
        if prior.get('advice_attempts',0):
            repair_code=next(iter((prior.get('output_guard') or {}).get('issues') or []),None) or (prior.get('composition') or {}).get('code')
        budget=get_budget(config)
        with budget_scope(budget), measured(budget,"final_advice"):
            result=None
            if budget is not None and budget.route == "public_rate" and not general and not prior.get('advice_attempts',0) and advice_model is None:
                from agent.node_agents.final_advice_agent.structured_response import run_public_rate_advice
                result=run_public_rate_advice(state,draft_sink=captured.append)
            if result is None:
                captured.clear()
                advisory_kwargs = {'reflection_advisory': advisory} if advisory is not None else {}
                result=run_final_advice(state,model=advice_model,config=config,general=general,draft_sink=captured.append,repair_code=repair_code,repair_details=(prior.get('composition') or {}).get('error_details'), **advisory_kwargs)
        report=record_stage(state,"final_advice","completed" if result['final_advice'] is not None else "failed",result['diagnostics'].get('code'))
        report['composition']=result['diagnostics']; report['composition_status']=result['status']; report['general_route']=general
        report.setdefault('composition_history',[]).append(deepcopy(result['diagnostics']))
        report['advice_attempts']=report.get('advice_attempts',0)+1
        if isinstance(report.get('reflection'), dict) and not prior.get('advice_attempts', 0):
            report['reflection']['hint_consumed'] = bool(result['diagnostics'].get('reflection_hint_consumed'))
        return {"phase":"composing" if result['final_advice'] is not None else "waiting_for_user" if result['status']=='needs_input' else "failed",
                "final_advice":result['final_advice'],"advice_draft":captured[0] if captured else None,"reflection_advisory":None,"workflow_report":report}

    def output_guard(state: WorkflowState):
        from agent.nodes.output_guard import validate_advice
        prior=state['workflow_report']; draft=state.get('advice_draft'); advice=state.get('final_advice')
        if advice is None:
            report=record_stage(state,"output_guard","skipped","no_draft")
            report['output_guard']={'status':'not_available','issues':[]}
            code=(prior.get('composition') or {}).get('code','') or ''
            repairable=(prior.get('composition_status')=='failed' and prior.get('composition',{}).get('model_calls')==1
                        and code in {'INVALID_DRAFT_FIELDS','INVALID_DRAFT_TEXT','UNREFERENCED_NUMBER_LINK_OR_TOKEN','INVALID_DRAFT_SECTIONS','INVALID_SECTION_FIELDS','INVALID_SECTION_REFERENCES','UNDECLARED_TEXT_REFERENCE','DRAFT_IGNORED_VERIFIED_REFERENCES','NON_TEXT_REFERENCE','COMPLEX_FACT_TOKEN','OPENAI_INVALID_TOOL_CALL','OPENAI_INVALID_ARGUMENTS'})
            report['advice_repairable']=repairable
            return {"advice_draft":None,"workflow_report":report}
        verified,issues=validate_advice(state,draft,general=bool(prior.get('general_route')))
        report=record_stage(state,"output_guard","completed" if verified is not None else "failed")
        report['output_guard']={'status':'passed' if verified is not None else 'rejected','issues':issues}
        report['advice_repairable']=verified is None
        return {"final_advice":verified,"advice_draft":None,"workflow_report":report}

    def after_guard(state: WorkflowState, config: RunnableConfig):
        from agent.nodes.output_guard import next_advice_stage
        budget=get_budget(config)
        return next_advice_stage(state, max_advice_repairs if budget is None or budget.can_call() else 0)

    def safe_fallback(state: WorkflowState):
        from agent.node_agents.final_advice_agent import run_safe_fallback
        captured=[]
        result=run_safe_fallback(state,general=False,draft_sink=captured.append)
        report=record_stage(state,'safe_fallback','completed' if result['final_advice'] is not None else 'failed',result['diagnostics'].get('code'))
        report.update(fallback_attempted=True,fallback=result['diagnostics'],composition_status=result['status'],advice_repairable=False)
        return {'phase':'composing' if result['final_advice'] is not None else 'waiting_for_user' if result['status']=='needs_input' else 'failed',
                'final_advice':result['final_advice'],'advice_draft':captured[0] if captured else None,'workflow_report':report}

    def renderer(state: WorkflowState, config: RunnableConfig):
        if not complete:
            report = record_stage(state, "renderer", "skipped", "stage_not_implemented")
            report["status"] = "connection_check_completed"
            report["financial_advice_available"] = False
            report["message"] = "그래프 연결 확인을 종료했습니다. 금융 상담 답변 및 검수 기능은 아직 연결되지 않았습니다."
            _task_diagnostics(state,report)
            return {"phase":"failed","final_advice":None,"workflow_report":report}
        from agent.nodes.renderer import render_response
        advice=state.get('final_advice'); prior=state['workflow_report']
        response=None; error=None
        if isinstance(advice,dict) and advice.get('validation')=='passed':
            try: response=render_response(state,general=bool(prior.get('general_route')))
            except Exception as exc: error=type(exc).__name__
        report=record_stage(state,"renderer","completed" if response is not None else "failed",error)
        if (report.get("connection_failure") or {}).get("stage") != "plan_validator":
            _task_diagnostics(state,report)
        budget=get_budget(config)
        if budget is not None: report['execution']=budget.report()
        if response is not None:
            coverage=response.get('objective_coverage') or {}
            partial=bool(prior.get('connection_failure')) or prior.get('composition_status')=='partial' or bool((response.get('dashboard') or {}).get('warnings')) or coverage.get('status')=='partial'
            report['objective_coverage']={k:coverage[k] for k in ('status','verified_task_count','unresolved_task_count') if k in coverage}
            excluded={t.get('task_id') for t in coverage.get('tasks') or [] if t.get('status')=='excluded'}
            if prior.get('independent_work') and any(t.get('status') in ('failed','skipped','needs_input') and t.get('task_id') not in excluded
                                                     for t in (state.get('execution_plan') or {}).get('tasks',[])):
                partial=True
            report.update(status='partial' if partial else 'completed',financial_advice_available=True,response=response,
                          message='확인된 범위의 상담 결과입니다.' if partial else '검증된 상담 답변을 생성했습니다.')
            # Only AFTER the validated answer is rendered, issue exact task-scoped
            # follow-up IDs. The ordinary resolver never accepts pending inputs.
            drafts=_clarification_drafts(state) if partial and not prior.get('general_route') else []
            if drafts:
                from agent.supervisor.clarification import merge_pending_questions
                try:
                    pending=merge_pending_questions(drafts,state,state.get('scenario_state'))
                except (ValueError,TypeError,KeyError):
                    report['partial_followup']='question_contract_unavailable'
                else:
                    report['partial_followup']='available'
                    response['questions']=[deepcopy(q) for q in pending if q.get('status')=='pending']
                    return {"phase":"completed","pending_input":pending,"workflow_report":report}
            return {"phase":"completed","workflow_report":report}
        waiting=state.get('phase')=='waiting_for_user'
        report.update(status='waiting_for_user' if waiting else 'failed',financial_advice_available=False,
                      message='추가 확인이 필요합니다.' if waiting else '검수된 답변을 생성하지 못했습니다. 실행 및 검수 상태를 확인하세요.')
        if waiting: report['response']=_questions_response(state)
        else:
            # No invented final advice; ensure even an explicit failed response has text.
            notice = SUPERVISOR_SCOPE_MESSAGES.get(prior.get('supervisor_scope_code'))
            if notice:
                report['message'] = notice
            report['response'] = {
                'schema_version': 'consultation.v1',
                'answer': notice or ('상담 요청을 처리하는 중 필요한 결과를 검증하지 못했습니다. '
                                     '확인되지 않은 금융 수치는 제공하지 않습니다. 새 상담에서 질문을 다시 시도해 주세요.'),
                'questions': [], 'candidate_cards': [], 'comparisons': [], 'dashboard': None,
            }
        return {"phase":"waiting_for_user" if waiting else "failed","final_advice":None,"workflow_report":report}

    def _task_diagnostics(state,report):
        for task in (state.get("execution_plan") or {}).get("tasks", []):
            diagnostic=report["tasks"].setdefault(task["task_id"],{"status":task["status"]})
            diagnostic.update(agent=task["agent"],scenario_id=task.get("scenario_id"),depends_on=task["depends_on"])
            if SCOPE in task: diagnostic[SCOPE]=deepcopy(task[SCOPE])
            if task["status"]=="pending": diagnostic.setdefault("reason","dependency_not_ready")

    def _questions_response(state):
        qs=[deepcopy(q) for q in state.get('pending_input') or [] if q.get('status')=='pending']
        body='\n'.join(q['question'] for q in qs if isinstance(q.get('question'),str)) or '추가 정보 또는 승인 확인이 필요합니다.'
        return {'schema_version':'consultation.v1','answer':body,'questions':qs,'candidate_cards':[],'comparisons':[],'dashboard':None}

    def ask_user(state: WorkflowState, config: RunnableConfig):
        report = record_stage(state, "ask_user", "completed")
        report.update(status="waiting_for_user", financial_advice_available=False,
                      message="Supervisor가 추가 정보를 요청했습니다.")
        if complete: report['response']=_questions_response(state)
        budget=get_budget(config)
        if budget is not None: report['execution']=budget.report()
        from agent.profile.explicit_registration import NONBLOCKING_ACTIONS
        if complete and report.get('profile_action') in NONBLOCKING_ACTIONS:
            # The user approves/rejects the existing contract suggestion card.
            # Do not issue a second generic question that could be answered as
            # consent or leave a phantom pending continuation.
            report['response']['questions'] = []
            return {"phase":"waiting_for_user","pending_input":[],"final_advice":None,
                    "advice_draft":None,"workflow_report":report}
        return {"phase":"waiting_for_user","final_advice":None,"advice_draft":None,"workflow_report":report}

    def add_observed_node(name, action, **options):
        graph.add_node(name, observe_node(name)(with_state_delta(name, action)), **options)

    add_observed_node("entry", entry)
    add_observed_node("supervisor", supervisor,
                      destinations=("plan_validator", "ask_user", first_advice_stage, "renderer"))
    add_observed_node("plan_validator", plan_validator)
    # Command/Send destinations are rendering metadata only. Share completion
    # targets with Collector so dynamic dispatch is visible without new edges.
    post_work_routes = (first_advice_stage, "replan_execution", "replan_review", "clarify_work")
    if not complete:
        post_work_routes += ("comparison",)
    add_observed_node("dispatcher", dispatcher,
                      destinations=("task_runner", "skip_unavailable", *post_work_routes))
    add_observed_node("task_runner", task_runner)
    add_observed_node("skip_unavailable", skip_unavailable)
    add_observed_node("collector", collector)
    add_observed_node("replan_execution", replan_node("execution_blocked"))
    add_observed_node("replan_review", replan_node("review_rejected"))
    if complete:
        add_observed_node("reflection_stage", reflection_stage,
                          destinations=("final_advice_stage", "replan_review"))
    add_observed_node("final_advice_stage", final_advice)
    add_observed_node("output_guard", output_guard if complete else skipped_stage("output_guard"))
    add_observed_node("renderer", renderer)
    add_observed_node("ask_user", ask_user)
    add_observed_node("clarify_work", clarify_work)
    graph.add_edge("clarify_work", "ask_user")
    graph.add_edge(START,"entry")
    if complete:
        add_observed_node("input_guardrail", input_guardrail)
        add_observed_node("context_loader",context_loader)
        add_observed_node("output_guardrail", output_guardrail)
        graph.add_edge("entry", "input_guardrail")
        graph.add_edge("context_loader","supervisor")
    else:
        add_observed_node("comparison",skipped_stage("comparison"))
        graph.add_edge("entry","supervisor")
    if fixed_plan_retries:
        graph.add_conditional_edges("plan_validator", after_plan_validation, {"renderer": "renderer", "dispatcher": "dispatcher"})
    else:
        graph.add_edge("plan_validator","dispatcher")
    graph.add_edge("task_runner","collector")
    graph.add_edge("skip_unavailable","collector")
    routes = {name: name for name in ("dispatcher", *post_work_routes)}
    if not complete:
        graph.add_edge("comparison", "final_advice_stage")
    graph.add_conditional_edges("collector",after_collect,routes)
    retry_destination = "dispatcher" if fixed_plan_retries else "supervisor"
    graph.add_edge("replan_execution", retry_destination)
    graph.add_edge("replan_review", retry_destination)
    graph.add_edge("final_advice_stage","output_guard")
    if complete:
        add_observed_node("safe_fallback",safe_fallback)
        graph.add_conditional_edges("output_guard",after_guard,{"final_advice_stage":"final_advice_stage","safe_fallback":"safe_fallback","renderer":"renderer"})
        graph.add_edge("safe_fallback","output_guard")
    else: graph.add_edge("output_guard","renderer")
    if complete:
        graph.add_edge("renderer", "output_guardrail")
        graph.add_edge("ask_user", "output_guardrail")
        graph.add_edge("output_guardrail", END)
    else:
        graph.add_edge("renderer",END)
        graph.add_edge("ask_user",END)
    return graph.compile()
