"""Deterministic single-goal Fund adapter. Reuses the ordinary validated tool runner."""
from agent.execution_policy import current_budget
from .runtime.agent import run_calculations, _envelope_error
from .runtime.tool_manager import ToolManager


def _ref(key):return {'ref':f'consultation.{key}.value'}

def wrap_guided(original):
    def invoke(request,config):
        budget=current_budget();route=budget.route if budget else ''
        if route not in ('guided_savings','guided_deposit') or request.get('scenario_id') is not None or request.get('task_id') not in ('guided_principal','guided_interest'):
            return original(request,config)
        savings=route=='guided_savings'
        base={'name':'calculate_savings_principal','arguments':{'monthly_contribution_krw':_ref('monthly_contribution_krw'),'term_months':_ref('term_months')},'alias':'principal'} if savings else {'name':'calculate_deposit_allocation','arguments':{'deposit_total_krw':_ref('deposit_total_krw'),'emergency_reserve_krw':_ref('emergency_reserve_krw')},'alias':'allocation'}
        if request['task_id']=='guided_principal':return run_calculations(request,[base])
        # Try candidates in the validated retrieval order. A missing or unsuitable
        # candidate never blocks the independent principal result.
        try:
            manager=ToolManager(request)
            for ref,entry in manager.candidates.items():
                c=entry.get('candidate') or {};option=c.get('selected_rate_option_id')
                if not option:continue
                terms={'candidate_ref':ref,'kind':'savings' if savings else 'deposit','rate_option_id':option,'rate_basis':'base_rate'}
                if savings:terms.update(monthly_contribution_krw=_ref('monthly_contribution_krw'),contribution_timing='end')
                else:terms.update(principal_krw={'ref':'result.allocation.principal_krw'})
                interest={'name':'calculate_savings_maturity' if savings else 'calculate_deposit_maturity','arguments':{'candidate_terms':terms},'alias':'interest'}
                out=run_calculations(request,[base,interest] if not savings else [interest])
                if out.get('status')=='completed' and any(c.get('alias')=='interest' and c.get('status')=='completed' for c in (out.get('data') or {}).get('calculations',[])):return out
        except Exception:pass
        return _envelope_error(request,'failed','No verified suitable interest option; independent principal calculation retained.')
    return invoke
