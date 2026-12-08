"""One compact, read-only view of the current question and its clarification chain.

Only presentation: no agent calls, new DB lookups, or session mutation.
The same audit view is exported as a compact CSV at the end of the question chain.
The existing API preserves original_query during a waiting-for-user continuation.
"""
from __future__ import annotations

import csv
from math import ceil
from pathlib import Path
import re
import tempfile
from unicodedata import east_asian_width

from .collector import clean_text

SHEET = '00_정리'
DARK = '18354A'
TEAL = '146A48'
MUTED = '596773'
AMBER = 'A86B12'
STATUS = {'completed':'상담 완료', 'partial':'일부 확인 완료', 'waiting_for_user':'추가 정보 확인 중', 'failed':'처리 실패'}
FLAG = {'YES':'확인', 'NO':'아니오', 'UNKNOWN':'미확인', 'N/A':'해당 없음', 'FOUND':'조회 성공',
        'NOT_FOUND':'없음', 'ERROR':'조회 실패', 'DUPLICATE_ID':'중복 ID', 'NOT_REQUESTED':'미조회'}


def _messages(state):
    out = []
    for msg in state.get('messages') or []:
        if isinstance(msg, dict):
            role, content = msg.get('type') or msg.get('role'), msg.get('content')
        else:
            role, content = getattr(msg, 'type', None), getattr(msg, 'content', None)
        if role in ('human','user','ai','assistant') and isinstance(content, str):
            out.append(('user' if role in ('human','user') else 'assistant', content))
    return out


def build_history(initial, result):
    """Show only the current question's continuation, not every chat in the session.

    The authenticated API sets initial.phase=waiting_for_user when resuming and
    carries original_query. Its message history is bounded. If the original
    cannot be anchored, do not guess which older messages belong to this chain.
    """
    messages = _messages(initial)
    last = next((i for i in range(len(messages)-1,-1,-1) if messages[i][0]=='user'), None)
    latest = messages[last][1] if last is not None else ''
    context = initial.get('consultation_context') or {}
    if not isinstance(context, dict): context = {}
    original = context.get('original_query')
    resume = initial.get('phase') == 'waiting_for_user'
    # The form-only UI may send a generic message. Include only explicitly
    # user-reported, validated goal inputs from the consultation context, not
    # DB profiles or arbitrary answer fields. Keep branch-scoped facts separate.
    labels = {'monthly_contribution_krw':('월 저축 가능액','원'), 'term_months':('기간','개월'),
              'initial_savings_krw':('초기 저축액','원'), 'deposit_total_krw':('운용할 보유자금','원'),
              'emergency_reserve_krw':('비상금','원'), 'deposit_principal_krw':('예치 예정 금액','원')}
    facts = context.get('facts') or {}
    conditions = []
    if not initial.get('scenario_state') and isinstance(facts,dict):
        for key,(label,unit) in labels.items():
            fact = facts.get(key)
            if isinstance(fact,dict) and fact.get('source')=='user_reported' and type(fact.get('value')) is int:
                conditions.append(f"{label} {fact['value']:,}{unit}")
    def pack(events, notice=None):
        return {'events':events, 'notice':notice, 'conditions':' · '.join(conditions)}
    if not resume:
        return pack([('최초 질문', clean_text(latest))])
    if not isinstance(original, str) or not original.strip():
        return pack([('현재 입력', clean_text(latest))], '이전 질문의 연결 정보를 확인할 수 없어 현재 입력만 표시합니다.')
    anchors = [i for i in range(last or 0) if messages[i][0]=='user' and messages[i][1].strip()==original.strip()]
    events = [('최초 질문', clean_text(original))]
    if not anchors:
        if last is not None: events.append(('추가 답변', clean_text(latest)))
        return pack(events, '최초 질문은 보존되어 있으나 이전 대화가 일부 생략되었거나 연결 범위를 확정할 수 없습니다.')
    # A repeated exact question makes older boundaries ambiguous. Prefer the most
    # recent matching anchor rather than importing unrelated completed requests.
    start = anchors[-1]
    for role, content in messages[start+1:(last+1 if last is not None else len(messages))]:
        events.append(('추가 확인' if role=='assistant' else '추가 답변', clean_text(content)))
    notice = '동일한 최초 질문이 여러 번 나타나 가장 최근 연결 지점부터 표시합니다.' if len(anchors)>1 else None
    return pack(events,notice)


def _text(value):
    # Summary contains untrusted text. Keep literal strings (no formulas, invalid XML).
    value = '' if value is None else str(value)
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]', '\ufffd', value)


def _flag(value):
    return FLAG.get(value, '미확인')



# Stable, compact CSV contract. Conversation rows and candidate rows share a
# rectangular table. IDs are included so repeated names remain distinguishable.
SUMMARY_HEADERS = ('구분','내용 / 자료명','검색 순위','검색 / 검토','선정','계산 근거',
                   '최종 활용','원본 조회','자료 ID','작업 ID','실행 ID','시나리오 ID')


def _current_candidates(candidates):
    # Missing run_state is a legacy caller/fixture; production always supplies it.
    return [x for x in candidates if x.get('run_state') in (None,'CURRENT')]


def candidate_display(candidates):
    candidates=_current_candidates(candidates)
    def key(x):
        rank=x.get('selected_rank') if x.get('selected')=='YES' else x.get('retrieved_rank')
        return (x.get('selected')!='YES', rank if type(rank) in (int,float) else 10**9)
    for x in sorted(candidates,key=key):
        rank=x.get('retrieved_rank'); sel=x.get('selected')
        selection=('선정 '+str(x['selected_rank']) if x.get('selected_rank') is not None else '선정') if sel=='YES' else '미선정' if sel=='NO' else '미확인'
        stages=f"{_flag(x.get('retrieved'))} / {_flag(x.get('reviewed'))}"
        name=x.get('source_name') or x.get('source_id') or '자료명 미확인'
        yield x,(rank if rank is not None else '-',name,stages,selection,_flag(x.get('fund_used')),_flag(x.get('final_used')),_flag(x.get('lookup_status')))


def trace_summary(candidates):
    previous=sum(x.get('run_state')=='SUPERSEDED_OR_UNACCEPTED' for x in candidates)
    candidates=_current_candidates(candidates)
    selected=sum(x.get('selected')=='YES' for x in candidates)
    retrieved=sum(x.get('retrieved')=='YES' for x in candidates)
    reviewed=sum(x.get('reviewed')=='YES' for x in candidates)
    final=sum(x.get('final_used')=='YES' for x in candidates)
    found=sum(x.get('lookup_status')=='FOUND' for x in candidates)
    return f'검색 {retrieved}건 · 검토 {reviewed}건 · 선정 {selected}건 · 최종 활용 확인 {final}건 · 원본 조회 성공 {found}건 (현재 결과 행 기준) · 이전/미채택 {previous}건'


def diagnostic_summary(meta):
    diag=meta.get('execution_diagnostics') or {}
    pieces=[]
    coverage=diag.get('objective_coverage') or {}
    if coverage.get('status') in ('covered','partial'):
        pieces.append(f"작업 충족 범위: {coverage['status']} / 검수 통과 작업 {coverage.get('verified_task_count',0)} / 미충족 작업 {coverage.get('unresolved_task_count',0)}")
    for event in meta.get('api_events') or []:
        if isinstance(event,dict) and event.get('event') in ('profile_registration','contract_approval','profile_approval','api_response','partial_followup'):
            pieces.append(f"API {event['event']}: {event.get('status','unknown')}"+(f" / {event['count']}건" if type(event.get('count')) is int else ''))
    gate=diag.get('template_gate') or {}
    if gate.get('template_id'):
        pieces.append(f"template_gate: {gate['template_id']} → {gate.get('decision')}"+(f" ({gate['reason']})" if gate.get('reason') else ''))
    for row in diag.get('contract_intake') or []:
        pieces.append(f"contract_intake: {row.get('kind')} / profile={row.get('profile')} / catalog={row.get('catalog')}")
    for key in ('supervisor_error','supervisor_error_code','supervisor_error_detail','composition_code','fallback_code'):   
        if diag.get(key): pieces.append(f"{key}: {diag[key]}")
    for task in meta.get('tasks') or []:
        partial=task.get('partial_calculation') or {}
        if task.get('status') not in ('failed','skipped','needs_input') and not partial: continue
        codes=([task['reason_code']] if task.get('reason_code') else [])+(task.get('warning_codes') or [])
        fields=task.get('needed_fields') or []
        upstream=task.get('blocked_by') or []
        if partial: codes.append('FUND_PARTIAL_CALCULATION')
        details=[*dict.fromkeys(codes),*(['fields='+','.join(fields)] if fields else []),
                 *(['blocked_by='+','.join(upstream)] if upstream else [])]
        pieces.append(f"{task.get('task_id')}: {task.get('status')}"+(' ('+'; '.join(details)+')' if details else ''))
    return '\n'.join(pieces)


def summary_rows(tables, history=None):
    """One chronological conversation + current-turn candidates; no model-generated judgments."""
    meta=tables['01_상담기록'][0]
    candidates=tables.get('02_검색근거추적',[])
    status=meta.get('status')
    history=history or {}
    def event(label,value):
        # Preserve original newline structure. Very long text is split only to
        # remain readable when CSV is opened in Excel (cell length limit).
        value=_text(value) or '기록 없음'
        for i in range(0,len(value),30000):
            yield [label if i==0 else label+' (계속)',value[i:i+30000],*(['']*(len(SUMMARY_HEADERS)-2))]
    yield from event('상담 ID',meta.get('consultation_id'))
    yield from event('현재 턴 ID',meta.get('turn_id'))
    yield from event('상담 상태',STATUS.get(status,status or '상태 미확인'))
    for label,content in history.get('events') or [('최초 질문',meta.get('question'))]:
        yield from event(label,clean_text(content))
    if history.get('conditions'):
        yield from event('확인된 조건',history['conditions'])
    if history.get('notice'):
        yield from event('기록 범위',history['notice'])
    yield from event('검색 및 근거 요약',trace_summary(candidates))
    if _current_candidates(candidates):
        for x,vals in candidate_display(candidates):
            rank,name,stages,selection,fund,final,lookup=vals
            yield ['검색 자료',name,rank,stages,selection,fund,final,lookup,
                   x.get('source_id'),x.get('task_id'),x.get('run_id'),x.get('scenario_id')]
        yield from event('참고','미확인 = 명시적 근거 미확인. 검색 및 활용 건수는 현재 턴 기준이며, 상세 CSV·Excel에서 자료 ID와 원본을 확인하세요.')
    else:
        yield from event('자료 없음','이번 턴에는 추적된 검색 자료가 없습니다.')
    metrics=[]
    time=meta.get('elapsed_ms'); calls=meta.get('llm_calls')
    if type(time) in (int,float): metrics.append(f'현재 턴 {time/1000:.2f}초')
    if type(calls) in (int,float): metrics.append(f'LLM {calls}회')
    if metrics: yield from event('실행 정보',' · '.join(metrics))
    failure=diagnostic_summary(meta)
    if failure: yield from event('실패/추가 확인 원인',failure)
    from .node_flow import flow_text
    flow=flow_text(meta.get('execution_diagnostics'))
    if flow: yield from event('노드 처리 흐름',flow)
    label='추가 확인' if status=='waiting_for_user' else '최종 답변' if status in ('completed','partial') else '처리 결과'
    yield from event(label,clean_text(meta.get('final_answer')))


def write_summary_csv(tables, dest, history=None):
    """Publish a UTF-8 BOM CSV atomically; independent of openpyxl."""
    dest=Path(dest)
    dest.parent.mkdir(parents=True,exist_ok=True)
    def literal(v):
        if v is None: return ''
        if type(v) in (int,float): return v
        v=_text(v)
        if v.lstrip().startswith(('=','+','-','@')): return "'"+v
        return v
    temporary=None
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8-sig',newline='',
                                        dir=dest.parent,suffix='.csv.tmp',delete=False) as f:
            temporary=Path(f.name)
            writer=csv.writer(f)
            writer.writerow(SUMMARY_HEADERS)
            for row in summary_rows(tables,history):
                writer.writerow([literal(v) for v in row])
        temporary.replace(dest)
    finally:
        if temporary is not None: temporary.unlink(missing_ok=True)
    return dest


def _lines(text, limit=105):
    """Conservative display wrapping, including full-width Korean characters."""
    for line in _text(text).split('\n'):
        buf = ''; units = 0
        for ch in line:
            width = 2 if east_asian_width(ch) in ('W','F') else 1
            if units+width>limit and buf:
                yield buf; buf=''; units=0
            buf+=ch; units+=width
        yield buf


def _parts(text, per=7):
    lines = list(_lines(text))
    for i in range(0,len(lines),per):
        chunk = lines[i:i+per]
        yield '\n'.join(chunk), max(29, 16*len(chunk)+10)


def add_summary_sheet(workbook, tables, history=None):
    """Insert only 00_정리. Keep original sheets and detailed CSV contract intact."""
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    meta = tables['01_상담기록'][0]
    candidates = tables.get('02_검색근거추적', [])
    ws = workbook.create_sheet(SHEET, 0)
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 85
    ws.freeze_panes = 'B4'
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.sheet_properties.tabColor = DARK
    for i,w in enumerate((15,36,15,14,13,13,17),1):
        ws.column_dimensions[get_column_letter(i)].width=w

    def cell(r,c,value, *, bold=False, color=DARK, fill=None, size=11, align='left'):
        x=ws.cell(r,c); x.value=_text(value) if value is not None else ''
        x.data_type='s'; x.font=Font(name='맑은 고딕',size=size,bold=bold,color=color)
        x.alignment=Alignment(horizontal=align,vertical='center',wrap_text=True)
        if fill: x.fill=PatternFill('solid',fgColor=fill)
        return x

    def merged(r,a,b,value,**kw):
        ws.merge_cells(start_row=r,start_column=a,end_row=r,end_column=b)
        return cell(r,a,value,**kw)

    def section(r,label):
        merged(r,1,7,label,bold=True,color='FFFFFF',fill=DARK); ws.row_dimensions[r].height=25
        return r+1

    def text_rows(r,label,text):
        for i,(part,height) in enumerate(_parts(text or '기록 없음')):
            cell(r,1,label if i==0 else '계속',bold=True,fill='EDF2F5',color=MUTED)
            merged(r,2,7,part); ws.row_dimensions[r].height=height; r+=1
        return r

    merged(1,1,7,'상담 검증 | 질문부터 결과까지',bold=True,color='FFFFFF',fill=DARK,size=17)
    ws.row_dimensions[1].height=35
    status = meta.get('status')
    merged(2,1,2,STATUS.get(status,status or '상태 미확인'),bold=True,
           color=TEAL if status=='completed' else AMBER,fill='F2F5F6',size=12)
    time = meta.get('elapsed_ms'); calls = meta.get('llm_calls')
    metrics = []
    if isinstance(time,(int,float)): metrics.append(f'현재 턴 {time/1000:.2f}초')
    if isinstance(calls,(int,float)): metrics.append(f'LLM {calls}회')
    merged(2,3,7,' · '.join(metrics) or '현재 턴 실행 정보 없음',color=MUTED,fill='F2F5F6')
    ws.row_dimensions[2].height=26
    merged(3,1,7,'현재 턴의 상세 기록은 기존 시트에서 확인 · 정리 시트는 상담 흐름을 연결해서 표시합니다.',color=MUTED,size=10)
    ws.row_dimensions[3].height=22

    r=section(5,'1  |  상담 흐름')
    events=(history or {}).get('events') or [('최초 질문',meta.get('question'))]
    for label,content in events:
        r=text_rows(r,label,content)
    if (history or {}).get('conditions'):
        r=text_rows(r,'확인된 조건',history['conditions'])
    if (history or {}).get('notice'):
        r=text_rows(r,'기록 범위',history['notice'])
    current_label='추가 확인' if status=='waiting_for_user' else '최종 답변' if status in ('completed','partial') else '처리 결과'
    if status=='waiting_for_user':
        r=text_rows(r,current_label,meta.get('final_answer'))
    else:
        r=text_rows(r,current_label,'아래 3번에서 답변 원문을 확인하세요.')

    r+=1; r=section(r,'2  |  이번 턴 검색 및 근거')
    r=text_rows(r,'추적 결과',trace_summary(candidates))
    if _current_candidates(candidates):
        for j,label in enumerate(('검색 순위','자료명','검색 / 검토','선정','계산 근거','최종 활용','원본 조회'),1):
            cell(r,j,label,bold=True,color='FFFFFF',fill=DARK,align='center' if j!=2 else 'left')
        ws.row_dimensions[r].height=27; r+=1
        for i,(x,vals) in enumerate(candidate_display(candidates)):
            sel=x.get('selected'); name=vals[1]
            for j,v in enumerate(vals,1):
                color=TEAL if j>=3 and v in ('확인','확인 / 확인','조회 성공') or j==4 and sel=='YES' else AMBER if '미확인' in str(v) or v in ('조회 실패','중복 ID','없음') else DARK
                cell(r,j,v,bold=(j==2 and sel=='YES'),color=color,fill='F0F5F4' if sel=='YES' else ('F7F9FA' if i%2==0 else None),align='left' if j==2 else 'center')
            ws.row_dimensions[r].height=min(120,max(31,ceil(sum(2 if east_asian_width(c) in ('W','F') else 1 for c in str(name))/32)*16+9)); r+=1
        r=text_rows(r,'참고','미확인 = 명시적인 활용 근거가 확인되지 않음. 기록된 선정 사유·자료 ID·근거값은 기존 상세 시트를 참고하세요.')
    else:
        r=text_rows(r,'자료 없음','이번 턴에는 추적된 검색 자료가 없습니다. 추가 정보 확인 또는 검색 없는 답변일 수 있습니다.')
    failure=diagnostic_summary(meta)
    if failure: r=text_rows(r,'실패/추가 확인 원인',failure)
    from .node_flow import flow_text
    flow=flow_text(meta.get('execution_diagnostics'))
    if flow: r=text_rows(r,'노드 처리 흐름',flow+'\n(노드별 상세: 08_노드상태추적 시트)')
    if status!='waiting_for_user':
        r+=1; r=section(r,'3  |  현재 답변 원문')
        r=text_rows(r,current_label,meta.get('final_answer'))
    ws.print_options.horizontalCentered=True
    ws.print_area=f'A1:G{r-1}'
    return ws
