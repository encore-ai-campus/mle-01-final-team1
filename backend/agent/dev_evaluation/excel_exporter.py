"""Existing turn logs plus a compact, automatically published question-chain CSV."""
from __future__ import annotations
import csv
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import re
import tempfile
from uuid import uuid4
from .collector import safe

LOG=logging.getLogger(__name__)
ROOT=Path(__file__).resolve().parents[2] / 'logs' / 'dev_evaluation'
COMMON=['consultation_id','turn_id']
HEADERS={
 '01_상담기록': COMMON+['recorded_at','status','question','final_answer','validation','tasks','route','llm_calls','elapsed_ms','notice'],
 '02_검색근거추적': COMMON+['task_id','run_id','scenario_id','agent','source_type','source_id','source_name','run_state','retrieved','retrieved_rank','reviewed','reviewed_rank','selected','selected_rank','selection_reason','fact_returned','fund_used','acceptance_task_review','evidence_task_review','reflection_task_review','final_used','search_evidence_refs','intermediate_refs','final_refs','final_evidence_refs','rate_option_ids','disclosure_ids','search_snapshot','search_conditions','lookup_status'],
 '03_중간최종근거': COMMON+['stage','task_id','run_id','scenario_id','status','field','source_ids','evidence_refs','details'],
 '07_골드셋평가': COMMON+['source_type','source_id','gold_label','retrieval_eval','selection_eval','final_eval','note']}
from .node_flow import HEADERS as NODE_HEADERS
HEADERS['08_노드상태추적']=COMMON+NODE_HEADERS
ORIGINAL=COMMON+['label','node_id','lookup_status','lookup_at','error_type','data_hash','record','related']
for name in ('04_금융상품원본','05_정책원본','06_근거원본'): HEADERS[name]=ORIGINAL[:]
LONG={'cause','results','reviews','tasks','writes','question','final_answer','tasks','execution_diagnostics','selection_reason','search_evidence_refs','intermediate_refs','final_refs','search_snapshot','search_conditions','details','record','related','policy_description','source_value','notice','source_ids','note'}


def cell_value(value):
    value=safe(value)
    if isinstance(value,(dict,list)):
        value=json.dumps(value,ensure_ascii=False,sort_keys=True,default=str,allow_nan=True,separators=(',',':'))
    if isinstance(value,str):
        # Excel XML illegal control characters, formula injection including CSV opener.
        value=re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]', '\ufffd', value)
        if value.lstrip().startswith(('=','+','-','@')): value="'"+value
    return value


def ordered_headers(name,records):
    base=HEADERS[name][:]
    seen=set(base)
    for record in records:
        for key in record:
            if key not in seen: base.append(key); seen.add(key)
    return base


def expand_originals(tables):
    # Separate explicit columns for arbitrary Neo4j properties plus original JSON.
    out={name:[dict(r) for r in records] for name,records in tables.items()}
    for name in ('04_금융상품원본','05_정책원본','06_근거원본'):
        for row in out[name]:
            for k,v in safe(row.get('record',{})).items():
                if k not in ('semantic_embedding','embedding') and k not in row:
                    row['prop.'+k]=v
    return out


def write_report(tables, root=ROOT, *, history=None):
    date=datetime.now(timezone(timedelta(hours=9)))
    folder=Path(root)/date.strftime('%Y-%m-%d'); folder.mkdir(parents=True,exist_ok=True)
    # Unique per turn: no shared workbook lock, no overwriting manual gold labels.
    meta=tables['01_상담기록'][0]; turn=re.sub('[^a-zA-Z0-9_-]','',str(meta.get('turn_id') or 'turn'))[:55]
    stem=f"consultation_eval_{date:%H%M%S}_{turn}_{uuid4().hex[:10]}"
    dest=folder/(stem+'.xlsx'); csv_dest=folder/(stem+'_trace.csv')
    # Intermediate clarification requests remain in the original turn logs.
    # A terminal turn summarizes the entire available clarification chain.
    # Publish independently before importing openpyxl, so an XLSX error cannot
    # suppress the compact CSV (and a compact CSV error cannot block the old logs).
    if meta.get('status') != 'waiting_for_user':
        try:
            from .summary_sheet import write_summary_csv
            summary_dest=write_summary_csv(tables,folder/(stem+'_summary.csv'),history)
            LOG.info('Development evaluation summary saved: %s',summary_dest.name)
        except Exception as exc:
            LOG.warning('Development evaluation summary CSV failed: %s',type(exc).__name__)
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation
    data=expand_originals(tables); workbook=Workbook(); workbook.remove(workbook.active); overflow=[]
    for name,records in data.items():
        ws=workbook.create_sheet(name); headers=ordered_headers(name,records); ws.append(headers)
        for i,row in enumerate(records,2):
            vals=[]
            for field in headers:
                value=cell_value(row.get(field))
                if isinstance(value,str) and len(value)>30000:
                    ref=f'{name}!{i}:{field}'
                    for part,start in enumerate(range(0,len(value),30000),1):
                        overflow.append([ref,part,value[start:start+30000]])
                    value=f'[OVERFLOW: {ref}; {len(value)} chars; see 09_긴텍스트]'
                vals.append(value)
            ws.append(vals)
        ws.freeze_panes='C2'; ws.auto_filter.ref=ws.dimensions; ws.sheet_view.showGridLines=False
        ws.row_dimensions[1].height=24
        for c in ws[1]: c.fill=PatternFill('solid',fgColor='18354A'); c.font=Font(color='FFFFFF',bold=True); c.alignment=Alignment(vertical='center',wrap_text=True)
        for j,h in enumerate(headers,1):
            ws.column_dimensions[get_column_letter(j)].width=52 if h in LONG or h.startswith('prop.') else 25 if h.endswith('_id') or h.endswith('_refs') else 19
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment=Alignment(vertical='top',wrap_text=True)
                if isinstance(c.value,str):
                    c.data_type='s'  # Never executable formula, including overflow markers.
                    if c.value in ('YES','FOUND','VERIFIED','PASS'): c.font=Font(color='146A48')
                    elif c.value in ('NO','ERROR','NOT_FOUND','DUPLICATE_ID','FAIL'): c.font=Font(color='A62D35')
                    elif c.value=='UNKNOWN': c.font=Font(color='A86B12')
                    elif name=='07_골드셋평가': c.font=Font(color='2859AC')
            ws.row_dimensions[row[0].row].height=44 if name in ('01_상담기록','03_중간최종근거','04_금융상품원본','05_정책원본','06_근거원본') else 30
        if name=='07_골드셋평가':
            for field,choices in [('gold_label','CORRECT,INCORRECT,UNCERTAIN'),('retrieval_eval','PASS,FAIL,N/A'),('selection_eval','PASS,FAIL,N/A'),('final_eval','PASS,FAIL,N/A')]:
                col=get_column_letter(headers.index(field)+1); dv=DataValidation(type='list',formula1='"'+choices+'"',allow_blank=True); dv.showErrorMessage=True; ws.add_data_validation(dv); dv.add(f'{col}2:{col}10000')
    if overflow:
        ws=workbook.create_sheet('09_긴텍스트'); ws.append(['cell_ref','part','text'])
        for item in overflow:
            ws.append(item); ws.cell(ws.max_row,3).data_type='s'
        ws.freeze_panes='A2'; ws.column_dimensions['A'].width=45; ws.column_dimensions['B'].width=12; ws.column_dimensions['C'].width=85
        for c in ws[1]: c.fill=PatternFill('solid',fgColor='18354A'); c.font=Font(color='FFFFFF',bold=True)
    # The summary is an additive view; raw sheets and trace CSV are untouched.
    try:
        from .summary_sheet import add_summary_sheet
        add_summary_sheet(workbook, tables, history)
    except Exception as exc:
        # A presentation error must not prevent the existing audit files.
        if "00_정리" in workbook.sheetnames:
            workbook.remove(workbook["00_정리"])
        LOG.warning("Development evaluation summary failed: %s",type(exc).__name__)
    workbook.active=0
    def temp(suffix):
        f=tempfile.NamedTemporaryFile(dir=folder,suffix=suffix,delete=False); f.close(); return Path(f.name)
    x_tmp=temp('.xlsx'); c_tmp=temp('.csv')
    try:
        workbook.save(x_tmp)
        records=data['02_검색근거추적']; headers=HEADERS['02_검색근거추적']
        with c_tmp.open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=headers); writer.writeheader()
            for r in records: writer.writerow({h:cell_value(r.get(h)) for h in headers})
        x_tmp.replace(dest); c_tmp.replace(csv_dest)
    finally:
        workbook.close(); x_tmp.unlink(missing_ok=True); c_tmp.unlink(missing_ok=True)
    LOG.info('Development evaluation saved: %s',dest.name)
    return dest,csv_dest
