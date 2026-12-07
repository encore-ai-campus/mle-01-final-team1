"""Supervisor control-node recipes. Edges are data; conditions are server gates.

Only specialist tasks belong in MainState.execution_plan. Control, Evidence,
Reflection and Final Advice remain in the parent graph. Do not insert them as
fake specialist agents or let a model author protected fields.
"""
from dataclasses import dataclass
from .registry import REGISTRY
from .calculation_catalog import CALCULATIONS
from .lookup_catalog import LOOKUPS

@dataclass(frozen=True)
class Flow:
    id: str
    mode: str
    nodes: tuple[str, ...]
    edges: tuple[tuple[str, str, str], ...]

# The verified runtime may directly submit only these supported template types.
# Complex or approval/history plans use recipe-guided bounded Reason, never an
# unverified preview draft. This table is the single promotion policy.
DIRECT_TYPES = frozenset(CALCULATIONS) | frozenset(LOOKUPS) | frozenset({'general','public_rate','saving_recommendation','deposit_allocation','product_policy_combination','policy_eligibility','maintain_and_add','contract_switch','multi_goal_planning'})

BASE_EDGES = (
    ('entry','route','new_or_resume'),
    ('route','profile_read','profile_needed'),
    ('route','memory_read','memory_needed'),
    ('route','context_join','no_reads'),
    ('profile_read','context_join','read_finished_or_failed'),
    ('memory_read','context_join','read_finished_or_failed'),
    ('context_join','requirements','both_requested_reads_terminal'),
    ('requirements','ask_user','user_blocking_fields'),
    ('ask_user','entry','next_request_resume'),
    ('requirements','compile','required_inputs_ready'),
    ('compile','reason','unsafe_or_unsupported_direct_submission'),
    ('compile','plan','verified_direct_decision'),
    ('reason','tools','bounded_tool_request'),
    ('tools','reason','observation'),
    ('reason','plan','submit_plan'),
    ('plan','finalize','contract_validation'),
    ('reason','finalize','ask_or_compose'),
    ('finalize','plan_validator','validated_specialist_dag'),
    ('finalize','ask_user','validated_questions'),
    ('finalize','final_advice','validated_compose'),
    ('plan_validator','dispatcher','valid'),
    ('dispatcher','collector','specialist_wave'),
    ('collector','dispatcher','next_ready_wave'),
    ('collector','ask_user','additional_user_fields'),
    ('collector','evidence','done_or_partial'),
    ('evidence','reflection','evidence_ready'),
    ('reflection','final_advice','verified_or_conditional'),
)

def flow_for(template_id):
    t=REGISTRY[template_id]
    mode='direct_if_validated' if template_id in DIRECT_TYPES else 'recipe_guided'
    if t.mode in {'approval','followup','adaptive'}:mode='protected_adaptive'
    if template_id in CALCULATIONS or template_id in LOOKUPS:
        agent=LOOKUPS[template_id].agent if template_id in LOOKUPS else "fund"
        mode=agent+"_only_if_validated"
        edges=(('entry','route','new_or_resume'),('route','requirements','strict_standalone_match_no_context_reads'),
               ('requirements','ask_user','missing_user_input'),('ask_user','entry','next_request_resume'),
               ('requirements','compile','all_required_inputs_valid'),('compile','reason','preselected_decision_no_llm'),
               ('compile','reason','ambiguous_or_invalid_fallback_to_bounded_planner'),
               ('reason','plan','submit_plan'),('reason','finalize','ask_user'),('plan','finalize','native_contract_validation'),
               ('finalize','plan_validator','verified_single_agent_dag'),('finalize','ask_user','validated_questions'),
               ('plan_validator','dispatcher','valid'),('dispatcher',agent,'independent_specialist_task'),(agent,'collector','agent_output'),
               ('collector','evidence','done_or_partial'),('collector','ask_user','additional_user_fields'),('evidence','reflection','evidence_ready'),('reflection','final_advice','verified_or_conditional'))
    else:
        # Conditional control policy, not a claim that every displayed edge runs.
        reads={'profile_read':bool(t.reads),'memory_read':t.memory}
        edges=tuple((a,b,c) for a,b,c in BASE_EDGES if all(reads.get(n,True) for n in (a,b)) and not (a=='route' and b=='context_join' and any(reads.values())))
    nodes=tuple(dict.fromkeys(n for a,b,_ in edges for n in (a,b)))
    return Flow(template_id,mode,nodes,edges)

def flow_view(template_id):
    f=flow_for(template_id);t=REGISTRY[template_id]
    return {'template_id':f.id,'runtime_mode':f.mode,'nodes':list(f.nodes),
            'edges':[{'from':a,'to':b,'when':c} for a,b,c in f.edges],
            'parallel_context_reads':bool(t.reads and t.memory),
            'profile_reads':list(t.reads),'memory_required':t.memory,
            'skipped_on_direct_path':['profile_read','memory_read',*[a for a in ('product','policy','fund') if a != ('fund' if template_id in CALCULATIONS else LOOKUPS[template_id].agent)]] if template_id in CALCULATIONS or template_id in LOOKUPS else [],
            'note':'가능한 제어 흐름. 전문 작업 DAG는 실행계획과 waves가 결정. 검증 실패 시 기존 제한된 경로로 전환.'}
