"""모델이 선택한 참조를 서버 원본으로 치환해 Final Advice 초안을 작성한다."""
from __future__ import annotations
import json
import re
from copy import deepcopy
from uuid import uuid4
from .result_resolver import require, number, text
from ..contracts import AdviceContractError
from ..individual_advice.candidate_authority import append_candidate_sections, validate_authority_claims
from ..scenario_synthesis.metrics import append_metric_summary
from .source_text import RAW_LINK, safe_source_text
from .evidence_retention import append_verified_evidence_sections
from agent.node_agents.search.retrieval_stability import policy_amount_order_requested

TOKEN = re.compile(r'\[\[([CMFDTSGAR][0-9]{4})\]\]')
TEXT_KINDS = frozenset('CMFDT')
LIST_MARKER = re.compile(r'(?m)^([ \t]*)[1-9][0-9]?[.)][ \t]+(?=[가-힣A-Za-z\[])')
# Detect common Korean written-out monetary/rate values, not ordinary words.
KOREAN_FINANCIAL_NUMBER = re.compile(r'(?<![가-힣])(?:[영공일이삼사오육칠팔구십백천만억조]+[십백천만억조]|[십백천만억조])\s*원|(?<![가-힣])[영공일이삼사오육칠팔구십백천만억조]{2,}\s*(?:퍼센트|프로)(?![가-힣])')
VALUE_LABEL = {'actual':'실제','estimated':'추정','planned':'계획','assumed':'가정'}
UNIT_LABEL = {'KRW':'원','KRW/month':'원/월','%':'%','%/year':'%/년','month':'개월','percentage_point':'%p'}
BASIS = {'gross':'세전','net':'세후'}
MAX_CONTEXT_BYTES = 180_000
_PROFILE_WRITE_CLAIM = re.compile(
    r"프로필\s*(?:에|을|를|이|은|는)?[^.!?\n]{0,40}?"
    r"(?:저장|반영|갱신|수정|업데이트)\s*(?:이\s*)?"
    r"(?:했(?:습니다|어요)|하였습니다|(?:됐|되었)(?:습니다|어요)|된\s*상태(?:입니다|예요)|"
    r"해\s*(?:두었|뒀)(?:습니다|어요)|완료(?:(?:됐|되었|했)(?:습니다|어요)|입니다|(?=\s*[.!?。]*$)))"
)


def unique(values):
    out=[]
    for v in values:
        if v not in out: out.append(v)
    return out


def _invalid(code, field, reason, keys=()):
    # No rejected text, numeric literal, URL or private prompt in diagnostics.
    raise AdviceContractError(code,details={'field':field,'reason':reason,'allowed_text_refs':list(keys)[:24]})


def _plain(value, max_len, field='text', keys=()):
    if not text(value) or len(value)>max_len:
        _invalid('INVALID_DRAFT_TEXT',field,'empty_or_too_long',keys)
    if _PROFILE_WRITE_CLAIM.search(value):
        _invalid('UNVERIFIED_PROFILE_SAVE', field, 'profile_save_receipt_required', keys)
    reason=None
    if RAW_LINK.search(value): reason='raw_link'
    elif '[[' in value or ']]' in value: reason='malformed_token'
    elif '<' in value or '>' in value: reason='unsafe_markup'
    elif re.search(r'\d',value) or KOREAN_FINANCIAL_NUMBER.search(value): reason='unreferenced_number'
    if reason: _invalid('UNREFERENCED_NUMBER_LINK_OR_TOKEN',field,reason,keys)
    return value.strip()


def _literal_refs(resolved, value, keys, *, title=False):
    """Convert only an exact, uniquely declared source phrase to a token.

    Never accept a bare numeric value just because it occurs in some source. Do not
    match inside a longer word/name, nor inside a pre-existing token.
    """
    alternatives={}
    for key in keys:
        item=resolved.items[key]; kind=item['kind']
        if kind=='C': phrase=item['context']['name']
        elif kind=='T' and not title and item['payload']['field'] in ('benefit_description','income_condition_note','application_method','application_period','eligible_member','special_condition','additional_note','join_method'):
            phrase=item['payload']['value']
            if len(phrase)<8 or not re.search(r'[가-힣]',phrase): continue
        else: continue
        if not safe_source_text(phrase) or not re.search(r'\d',phrase): continue
        alternatives.setdefault(phrase,[]).append(key)
    options={p:v[0] for p,v in alternatives.items() if len(v)==1}
    if not options: return value
    pattern=re.compile(r'(?<!\w)(?:'+ '|'.join(re.escape(p) for p in sorted(options,key=lambda p:(-len(p),p)))+r')(?!\w)')
    parts=re.split(r'(\[\[[^\[\]\n]*\]\])',value)
    return ''.join(part if i%2 else pattern.sub(lambda m:'[['+options[m.group()]+']]',part) for i,part in enumerate(parts))


def _section_text(resolved, value, keys, *, field, max_len, title=False):
    allowed=[k for k in keys if resolved.items[k]['kind'] in ({'C'} if title else TEXT_KINDS)]
    if not text(value) or len(value)>max_len:
        _invalid('INVALID_DRAFT_TEXT',field,'empty_or_too_long',allowed)
    # Numbered list/heading syntax is formatting, not a financial claim. Replace
    # its marker with a non-numeric bullet (or omit the marker in a heading).
    value=LIST_MARKER.sub(lambda m:m.group(1)+('' if title else '- '),value)
    value=_literal_refs(resolved,value,allowed,title=title)
    found=TOKEN.findall(value)
    if any(k not in allowed for k in found):
        _invalid('UNDECLARED_TEXT_REFERENCE',field,'unknown_or_undeclared_token',allowed)
    _plain(TOKEN.sub('참조값',value),max_len,field,allowed)
    rendered=TOKEN.sub(lambda m:_resolve_token(resolved.items[m.group(1)]),value).strip()
    if len(rendered)>(600 if title else 24000):
        _invalid('INVALID_DRAFT_TEXT',field,'expanded_text_too_long',allowed)
    return rendered


def _format_number(value, unit):
    d=number(value)
    require(d is not None,'INVALID_REFERENCED_NUMBER')
    formatted=f'{d:,.0f}' if d==d.to_integral_value() else format(d.normalize(),',f')
    label=UNIT_LABEL.get(unit,unit)
    return formatted+label


RATE_LABELS = {'base_rate': '기본금리', 'max_rate': '최고금리', 'min_rate': '최저금리', 'average_rate': '평균금리'}
RATE_BASIS_LABELS = {
    ('min_rate', 'advertised_range'): '공시 최저금리',
    ('max_rate', 'advertised_range'): '공시 최고금리',
    ('average_rate', 'average_new_loans'): '신규 대출 평균금리',
}


def _render_rate_option(option):
    month = option['disclosure_month']
    terms = [option[k] for k in ('rate_type', 'saving_type', 'repayment_type') if k in option]
    if 'term_months' in option:
        terms.insert(0, _format_number(option['term_months'], 'month'))
    heading = [f'{int(month[:4])}년 {int(month[4:])}월 공시']
    names = [option[field] for field in ('institution_name', 'target_name') if field in option]
    if names:
        heading.insert(0, ' '.join(names))
    if terms:
        heading.append(' '.join(terms))
    bases = option.get('rate_bases', {})
    labels = {field: RATE_BASIS_LABELS.get((field, bases.get(field)), label) for field, label in RATE_LABELS.items()}
    rates = [f'{labels[field]} {_format_number(value, "%/year")}' for field, value in option['rates'].items()]
    if option.get('average_rate_status') == 'not_provided':
        rates.append(labels['average_rate'] + ' 미제공')
    return ' · '.join(heading) + ' — ' + ', '.join(rates)


def _resolve_token(item):
    p=item['payload']; kind=item['kind']
    if kind=='C':
        c=item['context']
        # A candidate name is an identity token, not a repeated condition warning.
        from agent.node_agents.search.catalog_conditions import catalog_records
        legacy = catalog_records(item.get('internal',{}).get('candidate',{})) is None
        suffix=' (자격·모집 상태 확인 필요)' if legacy and (c['eligibility']['status']!='eligible' or c['availability']!='active') else ''
        return c['name']+suffix
    if kind=='M':
        if p.get('candidate_id'):
            # Advertised rate vs estimated personal return must not be confused.
            label={'base_rate':'공시 기본금리','max_rate':'공시 최고금리','min_rate':'공시 최저금리','average_rate':'공시 평균금리','term_months':'상품 기간'}.get(p['name'],'공시·정책 자료 기준')
        else:
            label=' '.join(x for x in (VALUE_LABEL.get(p.get('value_kind')),BASIS.get(p.get('amount_basis'))) if x)
        suffix=' (현금흐름 부족 가능)' if p.get('feasible') is False else ''
        return (label+' ' if label else '')+_format_number(p['value'],p['unit'])+suffix
    if kind=='F':
        if 'rate_option' in item['internal']:
            return _render_rate_option(item['internal']['rate_option'])
        value=item['internal']['value']; unit=p.get('unit'); suffix=' (사용자 진술, 별도 확인 필요)' if p['status']=='user_reported' else ''
        if unit and number(value) is not None: return _format_number(value,unit)+suffix
        require(type(value) in (bool,int,float) or isinstance(value,str) and len(value)<=1200 and safe_source_text(value),'COMPLEX_FACT_TOKEN')
        if type(value) is bool: return ('예' if value else '아니오')+suffix
        return str(value)+suffix
    if kind=='T':
        suffix=' (반환 자료 길이 제한 가능성: 전체 원문 확인 필요)' if p.get('may_be_truncated') else ''
        return p['candidate_name']+' — '+p['label']+': '+p['value']+suffix
    if kind=='D': return _format_number(p['value'],p['unit'])+' (동일 기준 차이)'
    require(False,'NON_TEXT_REFERENCE')


def add_difference_refs(resolved, comparison):
    if not comparison or comparison.get('kind')!='scenario': return
    for row in comparison['rows']:
        for difference in row['differences']:
            key=resolved.add('D',difference,context={'name':row['name'],'value':difference['value'],'unit':difference['unit'],
              'from_scenario_id':difference['from_scenario_id'],'to_scenario_id':difference['to_scenario_id']})
            difference['difference_ref']=key


_POLICY_RANK_CLAIM = re.compile(
    r'공동\s*(?:상위|최고|[일이삼]\s*위)|그\s*다음(?:입니다|이|으?로)|'
    r'(?:가장|상대적으로)\s*(?:높|크|많|낮)|보다\s*(?:더\s*)?(?:높|크|많|낮)|'
    r'(?:상위|하위)(?:입니다|이[며고]|에\s*해당)|(?:최상|최하)위'
)


def server_orders_policy_benefits(resolved):
    return ({row['agent'] for row in resolved.outcomes} == {'policy'}
            and policy_amount_order_requested(resolved.question))


def make_context(resolved, comparison):
    items=[]
    candidate_keys={f"{v['payload']['source_task_id']}/{v['payload']['source_run_id']}/{v['payload']['candidate_id']}":k for k,v in resolved.items.items() if v['kind']=='C'}
    for key,item in resolved.items.items():
        p=item['payload']; c=item['context']; kind=item['kind']
        if kind=='C':
            elig=c['eligibility']
            selected={k:c.get(k) for k in ('name','agent','category','scenario_id','availability','as_of')}
            # No full eligibility records, private profile, arbitrary metadata, or source URLs in model context.
            selected['search_reason']=c.get('summary_reason')
            if 'has_application_url' in c:
                selected['has_application_url'] = c['has_application_url']
            selected['eligibility']={k:deepcopy(elig.get(k)) for k in ('status','matched_conditions','unverified_conditions','assessment_scope')}
        elif kind=='M':
            selected={k:p[k] for k in ('name','value','unit','value_kind','scenario_id','as_of','amount_basis','feasible','rate_basis','goal_ref') if k in p}
            internal=item['internal']; ck=internal.get('candidate_key')
            if ck: selected['candidate_key']=ck
            else:
                selected['calculation_tool']=internal.get('tool'); selected['calculation_alias']=internal.get('alias'); selected['source_task_id']=p['source_task_id']
                for ref_field in ('candidate_ref','candidate_refs'):
                    if ref_field in p: selected[ref_field]=p[ref_field]
                refs=p.get('candidate_refs') or ([p['candidate_ref']] if isinstance(p.get('candidate_ref'),str) else [])
                selected['calculation_candidate_keys']=[candidate_keys[r] for r in refs if r in candidate_keys]
        elif kind=='F':
            selected={k:c[k] for k in ('field','value','status','unit','as_of','scenario_id','target_name','institution_name',
                                       'disclosure_month','term_months','rate_type','saving_type','repayment_type','rates',
                                       'rate_bases','average_rate_status') if k in c}
        elif kind in ('D','T'): selected=c
        else:
            selected={k:p[k] for k in ('kind','value_kind','scenario_id','as_of','amount_basis','feasible','point_count','month','source_task_id','source','goal_ref','source_path') if k in p}
        items.append({'ref':key,'kind':kind,**selected})
    compact_comparison=None
    if comparison:
        compact_comparison={'kind':comparison['kind'],'status':comparison['status'],'warnings':comparison['warnings']}
        if comparison['kind']=='scenario':
            compact_comparison['rows']=[{'name':r['name'],'unit':r['unit'],'difference_refs':[d['difference_ref'] for d in r['differences']]} for r in comparison['rows']]
        else:
            compact_comparison['groups']=[{'agent':g['agent'],'category':g['category'],'scenario_id':g['scenario_id'],
                'rows':[{'name':r['name'],'status':r['status']} for r in g['rows']]} for g in comparison['groups']]
    context={'mode':'general' if resolved.general else 'analysis','question':resolved.question,'intent':resolved.intent,
             'scenarios':resolved.scenarios,'references':items,'comparison':compact_comparison,
             'search_outcomes':resolved.outcomes,'blocked_tasks':resolved.blocked,'omissions':resolved.omissions,
             'warnings':unique(resolved.warnings)}
    if server_orders_policy_benefits(resolved):
        context['policy_amount_order'] = 'server_verified_groups'
    # Fail clearly instead of silently dropping relevant evidence. Schedules never enter this context.
    require(len(json.dumps(context,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode())<=MAX_CONTEXT_BYTES,'CONTEXT_LIMIT_EXCEEDED')
    return context


def _section_refs(resolved, keys):
    groups={'candidate_refs':[],'metrics':[],'fact_refs':[],'series_refs':[],'goal_result_refs':[],'asset_snapshot_refs':[],'roadmap_refs':[],'difference_refs':[],'source_text_refs':[],'evidence_refs':[]}
    mapping={'C':'candidate_refs','M':'metrics','F':'fact_refs','S':'series_refs','G':'goal_result_refs','A':'asset_snapshot_refs','R':'roadmap_refs','D':'difference_refs','T':'source_text_refs'}
    for key in keys:
        item=resolved.items[key]; kind=item['kind']; p=deepcopy(item['payload'])
        groups[mapping[kind]].append(p)
        if kind=='C': groups['evidence_refs'].extend(item['internal']['candidate']['evidence_refs'])
        elif kind=='D':
            groups['metrics'].extend(p['source_metrics']); groups['evidence_refs'].extend(m['evidence_ref'] for m in p['source_metrics'])
        elif p.get('evidence_ref'): groups['evidence_refs'].append(p['evidence_ref'])
        if kind=='F' and 'rate_option' in item['internal']:
            groups['evidence_refs'].extend(p['rate_evidence_refs'].values())
        if kind in ('M','T') and isinstance(p.get('candidate_ref'),dict): groups['candidate_refs'].append(p['candidate_ref'])
    return {k:unique(v) for k,v in groups.items() if v}


def build_advice(resolved, draft, comparison):
    require(isinstance(draft,dict) and set(draft)=={'summary','sections','warnings'},'INVALID_DRAFT_FIELDS')
    summary=_plain(draft['summary'],1200,'summary')
    raw_sections=draft['sections']; raw_warnings=draft['warnings']
    require(isinstance(raw_sections,list) and 1<=len(raw_sections)<=12 and isinstance(raw_warnings,list) and len(raw_warnings)<=12,'INVALID_DRAFT_SECTIONS')
    validate_authority_claims(resolved, draft)
    server_order = server_orders_policy_benefits(resolved)
    if server_order and _POLICY_RANK_CLAIM.search(summary):
        _invalid('UNVERIFIED_POLICY_BENEFIT_ORDER', 'summary', 'unverified_policy_benefit_order')
    sections=[]; all_keys=[]; visible_keys=[]
    for i,s in enumerate(raw_sections):
        require(isinstance(s,dict) and set(s)=={'title','body','refs'},'INVALID_SECTION_FIELDS')
        field=f'sections[{i}]'
        if not isinstance(s['refs'],list) or len(s['refs'])>80 or not all(isinstance(k,str) and k in resolved.items for k in s['refs']):
            _invalid('INVALID_SECTION_REFERENCES',field+'.refs','unknown_or_invalid_reference')
        keys=unique(s['refs'])
        if server_order:
            for part in ('title', 'body'):
                if isinstance(s[part], str) and _POLICY_RANK_CLAIM.search(s[part]):
                    _invalid('UNVERIFIED_POLICY_BENEFIT_ORDER', field+'.'+part, 'unverified_policy_benefit_order', keys)
        title=_section_text(resolved,s['title'],keys,field=field+'.title',max_len=160,title=True)
        body=_section_text(resolved,s['body'],keys,field=field+'.body',max_len=6000)
        sections.append({'title':title,'body':body,**_section_refs(resolved,keys)})
        all_keys.extend(keys)
        for part in ('title', 'body'):
            visible_keys.extend(TOKEN.findall(_literal_refs(resolved,s[part],keys,title=part=='title')))
    # Completed searches may legitimately have no candidates; allow a limitation-only response.
    if not resolved.general and resolved.items:
        require(bool(all_keys),'DRAFT_IGNORED_VERIFIED_REFERENCES')
    warnings=unique([*resolved.warnings,*[_plain(w,500,f'warnings[{i}]') for i,w in enumerate(raw_warnings)]])
    if resolved.blocked or resolved.omissions:
        warnings.append('일부 작업 또는 참조가 검증되지 않아 제외되었습니다. 아래 안내는 확인된 범위의 결과입니다.')
    append_candidate_sections(resolved, sections, _section_refs, _resolve_token, all_keys, visible_keys=visible_keys)
    # Compose branch-local evidence before the cross-strategy summary,
    # but avoid repeating refs already retained by the server metric summary.
    synthesis_index = len(sections)
    append_metric_summary(resolved, sections, _section_refs, _resolve_token)
    append_verified_evidence_sections(resolved, sections, _section_refs, _resolve_token,
                                      insert_at=synthesis_index)
    if comparison:
        warnings.extend(comparison['warnings'])
        differences = [key for key, item in resolved.items.items() if item['kind'] == 'D']
        sections.append({'title':'비교 기준 및 결과','body':'동일한 조건으로 확인된 항목을 비교하거나, 조건이 다른 항목은 구분하여 표시합니다.',
                         'comparison':deepcopy(comparison), **_section_refs(resolved, differences)})
    # Output Guard owns the final passed/rejected decision, not the composer.
    return {'advice_id':'advice_'+uuid4().hex,'summary':summary,'sections':sections,
            'warnings':unique(warnings),'validation':'pending'}
