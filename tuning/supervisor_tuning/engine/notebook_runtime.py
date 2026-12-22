"""Notebook UX helpers: safe preview, explicit actions, actionable stage failures."""
from pathlib import Path
import sys
from datetime import datetime,timezone
from .workflow import Workflow
from .active_models import select_active_models
from .runtime_config import resolve_config
from .run_recovery import failure_hint

EXPECTED=(OSError,ValueError,RuntimeError,ImportError)


def open_workflow(root):
    try:
        w=select_active_models(Workflow(root,freeze=False))
        print('Run:',w.cfg['run_name'],'| smoke:',w.cfg['smoke'],'| dev:',len(w.dev),'| pilot:',len(w.pilot))
        for issue in w.readiness():print('설정 확인:',issue)
        expected=w.root.parent/'.venv'
        if expected.exists() and Path(sys.prefix).resolve()!=expected.resolve():
            print('커널 확인: MLE Tuning (shared .venv) 선택 후 커널을 재시작하세요.')
        return w
    except EXPECTED as exc:
        print('실행 설정을 열 수 없음:',type(exc).__name__,failure_hint(exc))
        print('터미널에서 00_environment/prepare_run.py --configure 실행 후 커널 재시작 / 첫 셀 재실행.')
        return None


def action(w,label,enabled,fn,*,active=False):
    if not enabled:
        print(label+': 실행 대기 (스위치 False)');return None
    if w is None:
        print(label+': 먼저 첫 번째 설정 셀을 정상 실행하세요.');return None
    try:
        w.check_compatible()
        if active:
            if resolve_config(w.root)!=w.cfg:raise ValueError('Run config changed: rerun the first notebook cell before execution')
            expected=w.root.parent/'.venv'
            if not expected.is_dir() or Path(sys.prefix).resolve()!=expected.resolve():
                raise RuntimeError('Select the shared Jupyter kernel MLE Tuning (shared .venv)')
            with w.execution():
                w.start()
                return fn()
        return fn()
    except EXPECTED as exc:
        if 'shared Jupyter kernel' in str(exc):hint=str(exc)
        else:hint=failure_hint(exc)
        print(label+': 중단 | '+type(exc).__name__+' | '+hint)
        if active and (w.out/'experiment.json').is_file():
            # Do not write to an incompatible old run or another active writer.
            try:
                from .primary_data import read_json,write_json
                w.check_compatible()
                with w.execution():
                    path=w.out/'stage_events.json';events=read_json(path) if path.is_file() else []
                    events.append({'stage':label,'error_type':type(exc).__name__,'hint':hint,'time':datetime.now(timezone.utc).isoformat()})
                    write_json(path,events)
            except EXPECTED:pass
        return None


def show_table(w,rows,filename):
    if not rows:
        print('아직 결과 없음');return None
    import pandas as pd
    from IPython.display import display
    df=pd.DataFrame(rows).set_index('name')
    w.out.mkdir(parents=True,exist_ok=True)
    df.to_csv(w.out/filename,encoding='utf-8-sig')
    display(df.round(4));return df


def plot_scores(df,title):
    if df is None:return
    import matplotlib.pyplot as plt
    keys=[k for k in ('exact_match','template_macro_f1_supported','valid_rate') if k in df and df[k].notna().any()]
    if not keys:return
    ax=df[keys].mul(100).plot.bar(figsize=(11,4),rot=20)
    ax.set(ylabel='Percent',ylim=(0,105),title=title)
    plt.tight_layout();plt.show()


def report(w,stage):
    def make():
        from .reports import stage_report
        from IPython.display import Markdown,display
        path=stage_report(w,stage)
        print('Saved:',path);display(Markdown(path.read_text(encoding='utf-8')))
        return path
    return action(w,'단계별 보고서',True,make)


def plot_history(path,title):
    from .primary_data import read_json
    import pandas as pd
    import matplotlib.pyplot as plt
    path=Path(path)
    if not path.is_file():return
    h=pd.DataFrame(read_json(path))
    if 'step' not in h:return
    cols=[c for c in ('loss','eval_loss') if c in h and h[c].notna().any()]
    if not cols:return
    fig,ax=plt.subplots(figsize=(9,4))
    for col in cols:
        sub=h.dropna(subset=[col]);ax.plot(sub['step'],sub[col],'.-',label=col)
    ax.set(title=title,xlabel='Step',ylabel='Completion loss');ax.legend();plt.tight_layout();plt.show()
