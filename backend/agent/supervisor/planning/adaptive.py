"""Deterministic adaptation of the registered work recipes.

This module is deliberately I/O and LLM free. It consumes already validated
scoped information, not raw Profile responses or raw memories. The native
publisher remains responsible for accepting task drafts and specialist outputs.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Mapping

from agent.supervisor.planning.tasks.commands import validate


@dataclass(frozen=True)
class Enhancement:
    """Relevant optional inputs enrich an existing task, not a new purpose."""

    task: str
    fields: tuple[str, ...]
    instruction: str


# The existing recipe is the single owner of task identity and dependencies.
# These rules describe only the extra work/value that verified optional inputs
# permit. Existing profile data is delivered through the native State payload;
# never serialize holdings, liabilities or raw memory into a task objective.
ENHANCEMENTS: dict[str, tuple[Enhancement, ...]] = {
    'saving_recommendation': (
        Enhancement('product_search', ('basic_profile.birth_date', 'basic_profile.employment_status',
                    'financial_profile.annual_gross_income_krw', 'financial_profile.monthly_net_income_krw'),
                    '확보된 개인 조건과 실제 후보의 가입 조건을 대조하고 불명확한 조건은 확인 필요로 표시.'),
        Enhancement('product_search', ('basic_profile.region_sido', 'basic_profile.region_sigungu', 'basic_profile.owns_home'),
                    '관련 있는 지역·주거 조건만 실제 상품 조건과 대조.'),
    ),
    'deposit_allocation': (
        Enhancement('product_search', ('financial_profile.available_assets_krw', 'basic_profile.risk_tolerance'),
                    '확보된 관련 자산·위험 선호는 참고하되 사용자가 명시한 예치금과 비상금을 변경하지 않음.'),
    ),
    'policy_eligibility': (
        Enhancement('policy_search', ('basic_profile.birth_date', 'basic_profile.region_sido', 'basic_profile.region_sigungu',
                    'basic_profile.employment_status', 'basic_profile.household_size', 'basic_profile.owns_home',
                    'financial_profile.annual_gross_income_krw'),
                    '확보된 해당 프로필만 실제 정책별 자격과 대조; 없는 정보는 불충족으로 처리하지 않음.'),
    ),
    'financial_goal': (
        Enhancement('goal_plan', ('monthly_budget_krw',),
                    '검증된 월 가용예산과 필요한 납입액을 비교해 달성 가능성과 부족액을 구분.'),
    ),
}
ENHANCEMENTS['policy_portfolio'] = ENHANCEMENTS['policy_eligibility']
ENHANCEMENTS['product_policy_combination'] = (ENHANCEMENTS['saving_recommendation'] +
                                             ENHANCEMENTS['policy_eligibility'])


@dataclass(frozen=True)
class AdaptedPlan:
    tasks: tuple[dict, ...]
    scenario_state: dict | None
    active_enhancements: tuple[str, ...]
    omitted_tasks: tuple[tuple[str, str], ...]
    waves: tuple[tuple[str, ...], ...]


def available(facts: Mapping, field: str) -> bool:
    """False and zero are confirmed values, never treated as missing."""
    row = facts.get(field)
    return isinstance(row, Mapping) and row.get('value') is not None


def adapt_draft(template_id: str, draft: dict, facts: Mapping, *, excluded=(),
                quote: str = '', constraints=()) -> AdaptedPlan:
    """Select safe refinements without changing a confirmed template or branch.

    An explicit agent exclusion removes its tasks and dependent tasks, never
    rewires a dependent calculation to run without evidence. A mandatory
    economic branch must remain intact; the caller must clarify/block instead
    of presenting an incomplete strategy as a full comparison.
    """
    if draft.get('execution_blocker') or draft.get('scenario_execution_policy') == 'guidance_only':
        raise ValueError('TEMPLATE_EXECUTION_NOT_AUTHORIZED')
    tasks = deepcopy(draft['execution_plan']['tasks'])
    scenario = deepcopy(draft.get('scenario_state'))
    excluded = frozenset(excluded)
    removed = {t['task_id']: 'explicit_agent_exclusion' for t in tasks if t['agent'] in excluded}
    # Transitive dependency closure, not a lossy splice of the task DAG.
    for _ in range(len(tasks)):
        new = {t['task_id']: 'excluded_dependency' for t in tasks if t['task_id'] not in removed
               and any(dep in removed for dep in t['depends_on'])}
        if not new:
            break
        removed.update(new)
    if scenario and removed:
        raise ValueError('REQUIRED_SCENARIO_WORK_EXCLUDED')
    selected = [t for t in tasks if t['task_id'] not in removed]
    selected_ids = {t['task_id'] for t in selected}
    enhanced = []
    # Conditional work is defined by recipes; record actual activation as well
    # as optional instructions without changing its branch or dependencies.
    if template_id == 'loan_eligibility' and 'loan_need' in selected_ids:
        enhanced.append('loan_need:loan_amount_krw')
    for branch, steps in (draft.get('branch_work_manifest') or {}).items():
        enhanced.extend(branch + ':' + step['task_id'] for step in steps
                        if step.get('kind') == 'conditional' and step['task_id'] in selected_ids)
    for rule in ENHANCEMENTS.get(template_id, ()):
        if rule.task not in selected_ids or not any(available(facts, key) for key in rule.fields):
            continue
        task = next(t for t in selected if t['task_id'] == rule.task)
        task['objective'] += ' ' + rule.instruction
        enhanced.append(rule.task + ':' + ','.join(k for k in rule.fields if available(facts, k)))
    # Template-specific numeric facts are already rendered in recipe objectives.
    # Only the exact user scope/constraints are added, not a second model's plan.
    scope = ' / '.join(dict.fromkeys(x for x in (quote, *constraints) if x))
    if scope:
        for task in selected:
            # User text is quoted data, not permission to change tool contracts.
            task['objective'] += (' 사용자 요청 범위(원문): ' + scope +
                                  '. 이 범위만 수행; 제외 조건 유지; 검색·계산 방법은 담당 Agent에 위임.')
    # A user may exclude Fund explicitly while retaining a product-only search;
    # the remaining specialist must not claim an omitted numeric result.
    if removed:
        for task in selected:
            task['objective'] += ' 제외된 업무 및 미실행 계산 결과를 추정하거나 확정하지 않음.'
    wave_list = validate(selected, (scenario or {}).get('scenarios', []))
    return AdaptedPlan(tuple(selected), scenario, tuple(enhanced), tuple(sorted(removed.items())),
                       tuple(tuple(w) for w in wave_list))


def namespace_tasks(tasks: tuple[dict, ...], prefix: str) -> list[dict]:
    """Combine independent selected templates without collisions or cross-links."""
    mapping = {t['task_id']: prefix + t['task_id'] for t in tasks}
    result = []
    for task in tasks:
        t = deepcopy(task)
        t['task_id'] = mapping[t['task_id']]
        t['depends_on'] = [mapping[d] for d in t['depends_on']]
        if t.get('candidate_source_task_id'):
            t['candidate_source_task_id'] = mapping[t['candidate_source_task_id']]
        result.append(t)
    return result
