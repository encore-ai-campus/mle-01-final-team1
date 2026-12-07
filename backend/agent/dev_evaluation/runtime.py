"""Single optional boundary at invoke_consultation; never alters returned State."""
from __future__ import annotations
import logging
from .trace import CONFIG_KEY, enabled, start, finish

LOG=logging.getLogger(__name__)


def invoke_with_evaluation(invoke, state, config, *, evaluation_sink=None):
    if not enabled():
        return invoke(state,config=config)
    token=start()
    cfg={**config,'configurable':{**(config.get('configurable') or {}),CONFIG_KEY:token}}
    result=None
    try:
        result=invoke(state,config=cfg)
        return result
    finally:
        traces=finish(token)
        try:
            # On graph exceptions, keep only this request's captured stages, not previous state results.
            captured=result if isinstance(result,dict) else {
                'consultation_id':state.get('consultation_id'),'turn_id':state.get('turn_id'),
                'phase':'failed','workflow_report':{'status':'failed'}}
            if evaluation_sink is None:
                from .collector import export_turn
                export_turn(state,captured,traces)
            else:evaluation_sink(state,captured,traces)
        except Exception as exc:
            LOG.warning('Development evaluation failed: %s',type(exc).__name__)
