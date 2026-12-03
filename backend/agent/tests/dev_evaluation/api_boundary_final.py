"""Dev-only request completion + later approval events, linked to existing turn logs.

The API owns this boundary; no new LLM/search call and no separate approval file.
Only server-selected status codes/counts are recorded, not values, users or prompts.
"""
from __future__ import annotations
import csv
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from datetime import datetime,timezone
from .trace import enabled

LOG=logging.getLogger(__name__)
_lock=Lock()
_EVENTS={'profile_registration','contract_approval','profile_approval','api_response','partial_followup'}
_STATUSES={'suggested','not_suggested','unavailable','completed','partial','waiting_for_user','failed','approved','rejected','available','question_contract_unavailable','not_requested'}


def safe_event(event,status,count=None):
    if not isinstance(event,str) or not isinstance(status,str) or event not in _EVENTS or status not in _STATUSES:return None
    row={'event':event,'status':status}
    if type(count) is int and 0<=count<=32:row['count']=count
    return row


def _append_summary(path,event,status):
    """Append one bounded literal row to the already published compact CSV.

    Never rewrite manually editable XLSX/gold labels. No arbitrary client path.
    Atomic replacement; a Windows Excel lock yields a logged best-effort failure.
    """
    from .excel_exporter import ROOT
    from .summary_sheet import SUMMARY_HEADERS
    path=Path(path).resolve();root=Path(ROOT).resolve()
    if not path.is_relative_to(root) or not path.name.endswith('_summary.csv') or not path.is_file():return False
    tmp=None
    with _lock:
        try:
            with path.open('r',encoding='utf-8-sig',newline='') as f:rows=list(csv.reader(f))
            if not rows or tuple(rows[0])!=tuple(SUMMARY_HEADERS):return False
            line=[f'API {event}',f'{status} · {datetime.now(timezone.utc).isoformat()}',*(['']*(len(SUMMARY_HEADERS)-2))]
            with NamedTemporaryFile(mode='w',encoding='utf-8-sig',newline='',dir=path.parent,suffix='.tmp',delete=False) as f:
                tmp=Path(f.name);writer=csv.writer(f);writer.writerows(rows);writer.writerow(line)
            tmp.replace(path);return True
        finally:
            if tmp:tmp.unlink(missing_ok=True)


def _state(session):
    if not hasattr(session,'_api_evaluation_state'):
        session._api_evaluation_state={'paths':{},'queue':[],'receipts':set()}
    return session._api_evaluation_state


def finish_turn(session, captured, initial, result, envelope):
    """Publish exactly once after the API envelope and optional proposal are decided."""
    if not enabled():return
    try:
        from .collector import export_turn
        ev=_state(session);events=list(ev['queue']);execution=envelope.get('execution') or {}
        reg=execution.get('profile_registration') or {}
        for row in (safe_event('api_response',envelope.get('status')),safe_event('profile_registration',reg.get('status','not_requested'),reg.get('count',0)),
                    safe_event('partial_followup',(result.get('workflow_report') or {}).get('partial_followup'))):
            if row:events.append(row)
        if captured:
            source,graph_result,traces=captured[0]
        else:source,graph_result,traces=initial,result,{}
        # Copy only the outer report, no mutation of the actual response/State.
        report={**(graph_result.get('workflow_report') or {}),'api_events':events}
        status=envelope.get('status')
        if status=='failed':report['status']='failed'
        if isinstance(envelope.get('response'),dict):
            # Keep only public answer text; never export proposal values from API.
            report['response']={**(report.get('response') or {}),'answer':envelope['response'].get('answer')}
        logged={**graph_result,'workflow_report':report}
        xlsx,_=export_turn(source,logged,traces)
        summary=Path(xlsx).with_name(Path(xlsx).stem+'_summary.csv')
        ev['queue'].clear()
        for item in envelope.get('profile_registration_suggestions') or []:
            if isinstance(item,dict) and isinstance(item.get('change_id'),str):ev['paths'][item['change_id']]=summary
        if len(ev['paths'])>16:
            for k in list(ev['paths'])[:-16]:ev['paths'].pop(k,None)
    except Exception as exc:LOG.warning('Development API evaluation failed: %s',type(exc).__name__)


def approval_event(session,change_id,event,status):
    if not enabled():return
    row=safe_event(event,status)
    if row is None:return
    try:
        ev=_state(session);key=(change_id,event,status)
        if status in ('approved','rejected') and key in ev['receipts']:return
        if status in ('approved','rejected'):
            if len(ev['receipts'])>=32:ev['receipts'].clear()
            ev['receipts'].add(key)
        path=ev['paths'].get(change_id)
        if not path or not _append_summary(path,event,status):
            ev['queue'].append(row);ev['queue']=ev['queue'][-32:]
        LOG.info('Development API approval: %s %s',event,status)
    except Exception as exc:
        # A locked workbook/CSV must never change a real approval result.
        try:
            ev=_state(session);ev['queue'].append(row);ev['queue']=ev['queue'][-32:]
        except Exception:pass
        LOG.warning('Development approval audit failed: %s',type(exc).__name__)
