"""Read-only preview bridge to the real repository's Registry/compiler/validators.

Does not publish MainState or bypass the existing direct promotion gates. The
native workflow must still perform plan/intent/approval/candidate validation.
"""
from copy import deepcopy
from contextlib import contextmanager
from agent.supervisor.engine.semantic_contracts import ContractError, LegacyRouteRequired
from agent.supervisor.planning.semantic.composer import is_profile_field

class NativeCompiler:
    def __init__(self):
        from agent.supervisor.planning.tasks import compiler, calculation_catalog, lookup_catalog, info_catalog
        from agent.supervisor.planning.tasks import commands
        from agent.supervisor.engine import contracts
        from agent.consultation.context import checked_answer
        from agent.supervisor.services.profile_fields import validate_profile
        self.compiler=compiler
        self.calculation=calculation_catalog
        self.lookup=lookup_catalog
        self.info=info_catalog
        self.commands=commands
        self.native_contracts=contracts
        self.checked_answer=checked_answer
        self.validate_profile=validate_profile

    def requirements_for(self, selection, template):
        from agent.supervisor.context.requirements import requirements
        from agent.supervisor.engine.semantic_contracts import Requirement
        return tuple(Requirement(r.field, r.label, r.kind,
                     "calculation" if template.id in {"saving_recommendation", "deposit_allocation"} and r.stage == "intake" else r.stage,
                     r.required, r.source) for r in requirements(template.id, selection.quote))

    def extract_public(self, selection, question):
        tid=selection.template_id
        if tid in self.calculation.CALCULATIONS:
            # Do not parse a substring of a composite question as a full standalone request.
            parsed=self.calculation.parse_calculation(question)
            if parsed and parsed[0]==tid:
                return parsed[1]
        if tid in self.lookup.LOOKUPS:
            parsed=self.lookup.parse_lookup(question)
            if parsed and parsed[0]==tid:
                return parsed[1]
        return None

    def validate_value(self, field, value):
        if is_profile_field(field):
            domain,name=field.split('.',1)
            self.validate_profile(domain,{name:value})
            return deepcopy(value)
        return self.checked_answer(field,value)

    def compile(self, selection, question, facts):
        tid=selection.template_id
        if tid in {'custom','profile_update','context_correction','product_policy_combination','public_rate'}:
            raise LegacyRouteRequired('PROTECTED_OR_LEGACY_RECIPE')
        actual=deepcopy(facts)
        if tid in self.info.INFO:
            raw={'template_id':tid,**(selection.info or {})}
            verified=self.info.verify_info(question,raw)
            if verified is None:
                raise LegacyRouteRequired('INFO_SLOTS_NOT_GROUNDED')
            actual=verified[1]
        elif tid in self.lookup.LOOKUPS:
            parsed=self.lookup.parse_lookup(question)
            if not parsed or parsed[0]!=tid:
                raise LegacyRouteRequired('LOOKUP_GRAMMAR_NOT_VERIFIED')
            actual=parsed[1]
        elif tid in self.calculation.CALCULATIONS:
            parsed=self.calculation.parse_calculation(question)
            if not parsed or parsed[0]!=tid:
                raise LegacyRouteRequired('CALCULATION_REQUIRES_NATIVE_GATE')
            actual={**parsed[1],**actual}
        # Native derive/conflict checks preserve existing calculation/contract rules.
        from agent.supervisor.context.requirements import derive, conflicts
        derive(actual,tid,question)
        if conflicts(actual,tid):
            raise LegacyRouteRequired('NATIVE_FACT_CONFLICT')
        draft=self.compiler.compile_template(tid,question,actual)
        if draft.get('scenario_state'):
            raise LegacyRouteRequired('EXISTING_SCENARIO_ROUTE_REQUIRED')
        return draft

    def validate(self,tasks):
        self.commands.validate(tasks,[])
        # Normalize a *copy* using the same native plan contract. This is structural
        # validation only; native plan node must still validate intent/candidate gates.
        plan=self.native_contracts.normalize_plan({'tasks':deepcopy(tasks)},None,False)
        self.native_contracts.validate_plan(plan,None)
        from agent.supervisor.planning.candidate_budget import validate_candidate_limits
        validate_candidate_limits(plan,None)


def native_decider():
    from agent.graph.execution_policy import ExecutionBudget, budget_scope, model_open, apply_reasoning
    from agent.supervisor.engine.decision import OpenAIDecision
    import os
    budget=ExecutionBudget.from_env()
    @contextmanager
    def opener(req,*,timeout):
        with budget_scope(budget):
            with model_open(req,timeout=timeout,role='decision') as response:
                yield response
    try:
        timeout=int(os.getenv('SUPERVISOR_DECISION_TIMEOUT_SECONDS','20'))
    except ValueError:
        timeout=20
    return OpenAIDecision(timeout=max(1,min(timeout,120)),opener=opener,apply_reasoning=apply_reasoning,budget=budget)
