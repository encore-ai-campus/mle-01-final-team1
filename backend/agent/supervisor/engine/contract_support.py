"""Production-only read-only contract intake; legacy Supervisor stays untouched."""
from copy import deepcopy
from agent.supervisor.engine.adaptive_support import AdaptiveSupervisor
from agent.supervisor.services.contract_intake import prepare_contract_context
from agent.graph.execution_policy import budget_scope


class ContractAwareSupervisor(AdaptiveSupervisor):
    def initial(self,main_state):
        self.phase2_context=None
        work=super().initial(main_state)
        if not self.adaptive or self.budget is None or self._first_decision is not None:
            return work
        source=work['source']
        if source.get('phase')=='executing':return work
        # Optional preflight must not consume the terminal response reserve or
        # change the behaviour of a failed/limited consultation.
        try:
            with budget_scope(self.budget):
                intake=prepare_contract_context(self,work)
            if intake is not None:
                ctx=deepcopy(source.get('consultation_context') or {})
                ctx.pop('reported_contracts_v2',None)
                if intake['records']:ctx['reported_contracts_v2']=intake
                source['consultation_context']=ctx
                self.phase2_context=intake
        except Exception:
            self._note('CONTRACT_INTAKE_FAILED')
        return work
