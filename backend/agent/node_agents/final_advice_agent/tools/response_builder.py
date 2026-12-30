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
from .evidence_retention import append_verified_evidence_sections, is_rate_option_payload
from .input_conditions import (draft_item, has_draft_ref, context_view as input_context_view,
                               validate_input_usage)
from .text_display import (candidate_caveats, candidate_comparison_body, candidate_rank_basis, final_warnings,
                           qualify_fact, render_reference_text, fact_label, includes_institution)
from .metric_display import (label_for, metric_label, metric_relevance,
                             normalize_metric_labels, render_metric)
from agent.node_agents.search.retrieval_stability import policy_amount_order_requested

from .result_owners import validate_heading_owner, validate_result_owners
from .reference_forms import TOKEN, canonical_tokens, compact_requested
from .reference_semantics import (candidate_term_claims, contextualize_candidate_lists,
                                  validate_explicit_input_roles)
from .tie_display import compact_zero_lines, tied_rows, zero_difference_keys
from .semantic_contract import Contract, append_contract, compact_common_lines, summary_addition
from .semantic_delivery import ProseUnit, compact_reference_clauses, scope_of
from .prose_compaction import compact_adjacent_prose
from ..composition_scope import coverage_notice
from .goal_targets import goal_label, goal_qualified_label, validate_goal_usage
from .authority_prose import validate_comparison_prose, repair_comparison_warning
from .input_conditions import candidate_request_condition
TEXT_KINDS = frozenset('CMFDTI')
SUMMARY_KINDS = frozenset('CMFDI')
LIST_MARKER = re.compile(r'(?m)^([ \t]*)[1-9][0-9]?[.)][ \t]+(?=[가-힣A-Za-z\[])')
# Detect written-out amounts and rates without treating ordinary words as values.
_KOREAN_DIGITS = r"[영공일이삼사오육칠팔구]"
_KOREAN_NUMBER = r"[영공일이삼사오육칠팔구십백천만억조]+"
# A spaced single digit such as "이" can be a determiner before a word starting with "원".
_WON_UNIT_END = (
    r"(?=$|[^가-힣]|(?:[이가은는을를의에도만과와]|으로|에서|부터|까지|보다|밖에|씩|쯤|당"
    r"|입니다|이에요|이(?:고|며|므로|지만|라(?:고|서|면|는|도)?)|인)(?:만|은|는)?(?![가-힣]))"
)
KOREAN_FINANCIAL_NUMBER = re.compile(
    rf"(?<![가-힣])(?:(?:{_KOREAN_NUMBER})?[십백천만억조]\s*원|{_KOREAN_DIGITS}[ \t]+원{_WON_UNIT_END})"
    rf"|(?<![가-힣]){_KOREAN_NUMBER}(?:[ \t]*점[ \t]*{_KOREAN_DIGITS}+)?[ \t]*"
    r"(?:[%％]|퍼센트|프로(?!그램|젝트|필|세스|토콜|모션))"
)
_DRAFT_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?。！？])\s+|[\r\n]+")
_UNSUPPORTED_CATALOG_LOAN = r"(?:신용\s*대출|주택\s*담보\s*대출|주담대)"
_UNSUPPORTED_LOAN_CLAIM = re.compile(
    rf"{_UNSUPPORTED_CATALOG_LOAN}\s*(?:상품\s*)?(?:을|를|에|으로)?\s*"
    r"(?:(?:우선\s+)?(?:추천|권장)(?:합니다|해요|드립니다|해\s*드립니다)|(?:가입|신청)하세요)$"
    r"|(?:참조값(?:은|는|이|가)?\s+|(?:검증|조회|검색|확인)(?:된|한)\s+)"
    rf"{_UNSUPPORTED_CATALOG_LOAN}\s*(?:상품)?(?:입니다|이에요|예요)$"
)
_PERSONAL_ELIGIBILITY_CLAIM = re.compile(
    r"(?:고객님|회원님|사용자님|질문자님)(?:은|는|이|가|도|께서는)?[^.!?。！？\r\n]{0,70}?"
    r"(?:"
    r"(?:가입|신청|지원)\s*대상(?:자)?(?:에\s*해당(?:합니다|해요)|(?:입니다|이에요|이세요))"
    r"|(?:가입|신청|지원)\s*(?:자격|요건|조건)(?:을|를)?\s*충족(?:합니다|해요|하십니다)"
    r"|(?:가입|신청|지원)(?:이|을)?\s*(?:가능(?:합니다|해요)|할\s*수\s*있습니다)"
    r")(?=\s*[*_]*\s*(?:[.!?。！？\"”]|$))"
)
_CONDITIONAL_ELIGIBILITY = re.compile(
    r"(?:조건|요건|기준)(?:을|를)?\s*(?:충족|만족)(?:하면|한다면|하신다면|하는\s*경우)"
    r"|(?:충족|해당)(?:하는|하시는)\s*경우"
)
UNIT_LABEL = {'KRW':'원','KRW/month':'원/월','%':'%','%/year':'%/년','month':'개월','percentage_point':'%p'}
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
    for sentence in _DRAFT_SENTENCE_BOUNDARY.split(value):
        if _UNSUPPORTED_LOAN_CLAIM.search(sentence.rstrip(' .!。！*_')):
            _invalid('UNSUPPORTED_LOAN_CATALOG_CLAIM', field, 'unsupported_loan_catalog_claim', keys)
        match = _PERSONAL_ELIGIBILITY_CLAIM.search(sentence)
        if match and not _CONDITIONAL_ELIGIBILITY.search(sentence[:match.end()]):
            _invalid('UNVERIFIED_PERSONAL_ELIGIBILITY', field, 'personal_eligibility_claim', keys)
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
        if key not in resolved.items:
            continue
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


def _section_text(resolved, value, keys, *, field, max_len, title=False,
                  kinds=None, literal_refs=True, seen_candidates=None, owner_title=''):
    accepted_kinds = kinds if kinds is not None else ({'C', 'I'} if title else TEXT_KINDS)
    allowed = [key for key in keys if has_draft_ref(resolved, key)
               and draft_item(resolved, key)['kind'] in accepted_kinds]
    if not text(value) or len(value) > max_len:
        _invalid('INVALID_DRAFT_TEXT', field, 'empty_or_too_long', allowed)
    # Numbered headings/lists are formatting only, not financial values.
    value = LIST_MARKER.sub(lambda m: m.group(1) + ('' if title else '- '), value)
    if literal_refs:
        value = _literal_refs(resolved, value, allowed, title=title)
    found = TOKEN.findall(value)
    if any(key not in allowed for key in found):
        _invalid('UNDECLARED_TEXT_REFERENCE', field, 'unknown_or_undeclared_token', allowed)
    # Reject URLs, raw numbers and unsafe prose before semantic normalization.
    _plain(TOKEN.sub('참조값', value), max_len, field, allowed)
    semantic_text = canonical_tokens(value)
    validate_input_usage(resolved, semantic_text, field=field)
    validate_explicit_input_roles(resolved, semantic_text, field=field)
    if not title:
        candidate_term_claims(resolved, semantic_text, field=field)
    validate_goal_usage(resolved, semantic_text, field=field)
    validate_comparison_prose(resolved, semantic_text, field=field)
    validate_result_owners(resolved, semantic_text, field=field)
    if not title:
        normalize_metric_labels(semantic_text, resolved.items, field=field, keep_matching=True)
    # Preserve the legacy condition caveat at the first body mention of
    # each candidate. Titles/summary and subsequent mentions stay concise.
    seen = seen_candidates if seen_candidates is not None else set()

    def render(match):
        key = match.group(1)
        item = draft_item(resolved, key)
        result = _resolve_token(item)
        if not title and field != 'summary' and item['kind'] == 'C' and key not in seen and not compact_requested(match):
            from agent.node_agents.search.catalog_conditions import catalog_records
            seen.add(key)
            candidate = item.get('internal', {}).get('candidate', {})
            context = item['context']
            caveats = candidate_caveats(context) if catalog_records(candidate) is None else []
            if caveats:
                result += ' (' + ' · '.join(caveats) + ')'
        return result

    # Native amount_basis is independent of total/net asset type.
    if not title:
        from .presentation_refinements import normalize_attached_basis
        value = normalize_attached_basis(resolved, value, field=field)
        from .presentation_refinements import qualify_candidate_assertions
        value = qualify_candidate_assertions(resolved, value)
    # Only compact validated token text, never hide a failed validation.
    # Same-value references from different scopes remain different tokens.
    if not title:
        value = compact_adjacent_prose(value)
        value = contextualize_candidate_lists(value)
    rendered = render_reference_text(value, TOKEN, resolved, draft_item, render, _format_number,
                                     title=title, owner_title=owner_title).strip()
    rendered_limit = 1200 if field == 'summary' else (600 if title else 24000)
    if len(rendered) > rendered_limit:
        _invalid('INVALID_DRAFT_TEXT', field, 'expanded_text_too_long', allowed)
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
    if len(names)==2 and includes_institution(names[1], names[0]):
        names=names[1:]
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
    p = item['payload']
    kind = item['kind']
    if kind == 'I':
        return item['context']['display_text']
    if kind == 'C':
        # Identity only. Conditions/availability remain in authoritative cards,
        # candidate rosters and resolved warnings, not every mention of a name.
        return item['context']['name']
    if kind == 'M':
        return render_metric(item, _format_number)
    if kind == 'F':
        if 'rate_option' in item['internal']:
            return _render_rate_option(item['internal']['rate_option'])
        value = item['internal']['value']
        unit = p.get('unit')
        suffix = ' (사용자 진술, 별도 확인 필요)' if p['status'] == 'user_reported' else ''
        if unit and number(value) is not None:
            return qualify_fact(item, _format_number(value, unit) + suffix)
        require(type(value) in (bool, int, float) or isinstance(value, str) and len(value) <= 1200
                and safe_source_text(value), 'COMPLEX_FACT_TOKEN')
        if type(value) is bool:
            return qualify_fact(item, ('예' if value else '아니오') + suffix)
        if p.get('field')=='application_status':
            value={'active':'접수 중','expired':'접수 종료','upcoming':'접수 예정','unknown':'확인 필요'}.get(value,value)
        return qualify_fact(item, str(value) + suffix)
    if kind == 'T':
        suffix = ' (반환 자료 길이 제한 가능성: 전체 원문 확인 필요)' if p.get('may_be_truncated') else ''
        return p['candidate_name'] + ' — ' + p['label'] + ': ' + p['value'] + suffix
    if kind == 'D':
        labels = item.get('internal', {}).get('scenario_labels', {})
        from_label = labels.get(p['from_scenario_id'], '기준 전략')
        to_label = labels.get(p['to_scenario_id'], '비교 전략')
        value = _format_number(p['value'], p['unit'])
        n = number(p['value'])
        if n is not None and n > 0:
            value = '+' + value
        return (label_for(item['context']['name']) + ' 차이 (' + to_label + ' − ' + from_label
                + '): ' + value + ' (동일 기준)')
    require(False, 'NON_TEXT_REFERENCE')


def add_difference_refs(resolved, comparison):
    if not comparison or comparison.get('kind') != 'scenario':
        return
    labels = {}
    ordinals = ('첫 번째 전략', '두 번째 전략', '세 번째 전략')
    for index, scenario in enumerate(resolved.scenarios):
        label = scenario.get('label')
        if not safe_source_text(label) or len(label) > 120 or any(ch in label for ch in '\n\r\t'):
            label = ordinals[index] if index < len(ordinals) else '비교 전략'
        labels[scenario['id']] = label
    for row in comparison['rows']:
        for difference in row['differences']:
            key = resolved.add('D', difference, context={
                'name': row['name'], 'value': difference['value'], 'unit': difference['unit'],
                'from_scenario_id': difference['from_scenario_id'],
                'to_scenario_id': difference['to_scenario_id'],
            }, internal={'scenario_labels': labels})
            difference['difference_ref'] = key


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
            if c.get('rank_basis'):
                selected['rank'] = c['rank']; selected['rank_basis'] = deepcopy(c['rank_basis'])
            selected['eligibility']={k:deepcopy(elig.get(k)) for k in ('status','matched_conditions','unverified_conditions','assessment_scope')}
        elif kind=='M':
            selected={k:p[k] for k in ('name','value','unit','value_kind','scenario_id','as_of','amount_basis','feasible','rate_basis','goal_ref') if k in p}
            internal=item['internal']; ck=internal.get('candidate_key')
            selected['display_label'] = goal_qualified_label(item, metric_label(item))
            if goal_label(item):
                selected['goal_label'] = goal_label(item)
            if internal.get('source_agent'):
                selected['source_agent'] = internal['source_agent']
            if internal.get('feasibility_reason'):
                selected['feasibility_reason'] = internal['feasibility_reason']
            if ck: selected['candidate_key']=ck
            else:
                selected['calculation_tool']=internal.get('tool') or ('allocate_goal_budget' if goal_label(item) else None); selected['calculation_alias']=internal.get('alias'); selected['source_task_id']=p['source_task_id']
                for ref_field in ('candidate_ref','candidate_refs'):
                    if ref_field in p: selected[ref_field]=p[ref_field]
                refs=p.get('candidate_refs') or ([p['candidate_ref']] if isinstance(p.get('candidate_ref'),str) else [])
                selected['calculation_candidate_keys']=[candidate_keys[r] for r in refs if r in candidate_keys]
        elif kind=='F':
            selected={k:c[k] for k in ('field','value','status','source_kind','unit','as_of','scenario_id','target_name','institution_name',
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
            compact_comparison['rows']=[{'name':r['name'],'unit':r['unit'],'difference_refs':[d['difference_ref'] for d in r['differences']],
                                         'all_values_equal': bool(r['differences']) and all(number(d['value']) == 0 for d in r['differences'])} for r in comparison['rows']]
        else:
            compact_comparison['groups']=[{'agent':g['agent'],'category':g['category'],'scenario_id':g['scenario_id'],
                'rows':[{'name':r['name'],'status':r['status']} for r in g['rows']]} for g in comparison['groups']]
    context={'mode':'general' if resolved.general else 'analysis','question':resolved.question,'intent':resolved.intent,
             'scenarios':resolved.scenarios,'references':items,'comparison':compact_comparison,
             'search_outcomes':resolved.outcomes,'blocked_tasks':resolved.blocked,'omissions':resolved.omissions,
             'warnings':unique(resolved.warnings)}
    # Avoid repeating the entire question as intent.purpose. Keep the native intent untouched.
    if context['intent'].get('purpose') == resolved.question:
        context['intent'] = {key: value for key, value in context['intent'].items() if key != 'purpose'}
    context['input_conditions'] = input_context_view(resolved)
    current = getattr(resolved, 'current_monthly_contribution', None)
    if current is not None:
        from .input_conditions import input_catalog
        verified = [(key, item['context'].get('value')) for key, item in input_catalog(resolved).items()
                    if item['context'].get('source') == 'calculation_input'
                    and item['context'].get('field') == 'monthly_contribution_krw'
                    and item['context'].get('calculation_tool') == 'calculate_savings_principal']
        if verified and all(value == current for _, value in verified):
            context['current_monthly_input_refs'] = [key for key, _ in verified]
    if server_orders_policy_benefits(resolved):
        context['policy_amount_order'] = 'server_verified_groups'
    # Fail clearly instead of silently dropping relevant evidence. Schedules never enter this context.
    require(len(json.dumps(context,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode())<=MAX_CONTEXT_BYTES,'CONTEXT_LIMIT_EXCEEDED')
    return context


def _section_refs(resolved, keys):
    groups={'candidate_refs':[],'metrics':[],'fact_refs':[],'series_refs':[],'goal_result_refs':[],'asset_snapshot_refs':[],'roadmap_refs':[],'difference_refs':[],'source_text_refs':[],'evidence_refs':[]}
    mapping={'C':'candidate_refs','M':'metrics','F':'fact_refs','S':'series_refs','G':'goal_result_refs','A':'asset_snapshot_refs','R':'roadmap_refs','D':'difference_refs','T':'source_text_refs'}
    for key in keys:
        # I references are input quotations, never result evidence or metrics.
        if key not in resolved.items and has_draft_ref(resolved, key):
            continue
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


def _summary_keys(resolved, draft):
    """The live schema explicitly declares summary refs; legacy prose still works."""
    if 'summary_refs' not in draft:
        return []
    refs = draft['summary_refs']
    if (not isinstance(refs, list) or len(refs) > 8
            or not all(has_draft_ref(resolved, key)
                       and draft_item(resolved, key)['kind'] in SUMMARY_KINDS for key in refs)):
        _invalid('INVALID_SUMMARY_REFERENCES', 'summary', 'unknown_or_invalid_summary_reference')
    keys = unique(refs)
    value = draft['summary']
    if isinstance(value, str) and set(TOKEN.findall(value)) != set(keys):
        _invalid('UNDECLARED_TEXT_REFERENCE', 'summary', 'unknown_or_undeclared_token', keys)
    return keys


def _reference_scope(item):
    p = item['payload']
    return (p.get('source_task_id'), p.get('source_run_id'))


def _retain_summary_refs(resolved, sections, section_keys, summary_keys):
    """Keep summary evidence in existing section fields, not a new public schema.

    Prefer a same-source section. A cross-scenario D always belongs to the
    existing comparison section. Do not count summary-only C as a visible
    roster item; authoritative candidate delivery still happens below.
    """
    present = set(key for keys in section_keys for key in keys)
    for key in summary_keys:
        if key in present or resolved.items[key]['kind'] == 'D':
            continue
        scope = _reference_scope(resolved.items[key])
        # A rate option is a finer scope than task/run: do not attach an
        # unmentioned option (or other evidence) to a selected option section.
        index = None if is_rate_option_payload(resolved.items[key]['payload']) else next(
            (i for i, keys in enumerate(section_keys)
             if keys and len(keys) < 80 and all(
                 resolved.items[k]['kind'] != 'D'
                 and not is_rate_option_payload(resolved.items[k]['payload'])
                 and _reference_scope(resolved.items[k]) == scope for k in keys)), None)
        if index is None and not is_rate_option_payload(resolved.items[key]['payload']):
            scopes = {_reference_scope(item) for item in resolved.items.values() if item['kind'] != 'D'}
            if scopes == {scope}:
                index = next((i for i, keys in enumerate(section_keys) if not keys), None)
        if index is not None:
            section_keys[index].append(key)
            sections[index].update(_section_refs(resolved, section_keys[index]))
        else:
            # The source is already narrated in summary. Reuse a pure
            # evidence attachment at the same task/run/alias/scenario, even
            # when the metric basis/value-kind differs. Native payloads are
            # retained separately; no new calculation relation is implied.
            from .text_display import evidence_body
            from .scoped_recovery import summary_attachment_index
            target = summary_attachment_index(resolved, sections, section_keys, key, evidence_body)
            if target is not None:
                section_keys[target].append(key)
                sections[target].update(_section_refs(resolved, section_keys[target]))
            else:
                section_keys.append([key])
                sections.append({'title': '핵심 결론 근거', 'body': evidence_body(resolved, [key]),
                                 **_section_refs(resolved, [key])})
        present.add(key)


_SEARCH_STATUS_MESSAGES = {
    'no_match': '조건을 충족하는 {label} 후보를 찾지 못했습니다.',
    'unsupported_scope': '요청하신 조건이 현재 {label} 검색 범위에 포함되지 않습니다.',
    'error': '{label} 검색 중 오류가 발생했습니다.',
    'insufficient_input': '{label} 검색에 필요한 조건을 확인해 주세요.',
    'partial': '{label} 검색에서 확인이 끝나지 않은 항목이 있습니다.',
}


def search_next_action(row):
    """Action depends on an actual reported outcome, never a guessed missing input."""
    agent, outcome = row.get('agent'), row.get('outcome')
    if agent not in ('product', 'policy') or outcome == 'found':
        return ''
    label = '금융상품' if agent == 'product' else '청년정책'
    check = ('최신 공시에서 가입 대상·가입 방법·가입 기간·금리·납입 한도와 판매 여부를' if agent == 'product'
             else '공식 안내에서 신청 기간과 지원 자격을')
    if outcome == 'no_match':
        return f'요청 조건을 기준으로 {check} 다시 확인해 보세요.'
    if outcome == 'unsupported_scope':
        return f'현재 조회 범위 밖의 {label}은 {check} 확인해 보세요.'
    if outcome == 'error':
        return f'{label} 조회 오류가 해소된 뒤 같은 조건으로 다시 확인해 보세요.'
    if outcome == 'insufficient_input':
        return f'{label} 조회에 실제로 필요한 조건을 확인한 뒤 보완해 주세요.'
    if outcome == 'partial':
        return f'확인되지 않은 {label} 항목은 {check} 별도로 확인해 보세요.'
    return f'{label} 조회 결과가 확보된 뒤 조건을 다시 확인해 보세요.'


def search_follow_ups(resolved):
    """Retain scenario ownership for partial results; do not infer task types."""
    actions = []
    for row in resolved.outcomes:
        action = search_next_action(row)
        if not action:
            continue
        sid = row.get('scenario_id')
        label = next((s.get('label') for s in resolved.scenarios if s.get('id') == sid), None)
        if sid is not None:
            if not safe_source_text(label) or len(label) > 120 or any(ch in label for ch in '\n\r\t'):
                continue  # no safe branch label: keep existing coverage notice
            action = label + ': ' + action
        actions.append(action)
    return unique(actions)


def calculation_follow_ups(resolved):
    """Only explicit native Fund omissions/feasibility authorize next steps."""
    actions = []
    def append(sid, message):
        if sid is not None:
            label = next((s.get('label') for s in resolved.scenarios if s.get('id') == sid), None)
            if not safe_source_text(label) or len(label) > 120 or any(ch in label for ch in '\n\r\t'):
                return
            message = label + ': ' + message
        actions.append(message)
    for out in resolved.accepted.values():
        data = out.get('data') or {}
        if not isinstance(data, dict) or data.get('result_schema_version') != 'fund.v3':
            continue
        records = data.get('calculations') or []
        if isinstance(records, list) and any(isinstance(r, dict) and r.get('status') != 'completed' for r in records):
            append(out.get('scenario_id'), '완료되지 않은 계산은 필요한 조건과 계산 가능 여부를 확인한 뒤 다시 진행해 주세요.')
        if data.get('candidate_calculation_omissions'):
            append(out.get('scenario_id'), '확인되지 않은 후보별 계산은 해당 상품·정책의 적용 조건과 계산 입력을 확인한 뒤 다시 계산해 보세요.')
    for item in resolved.items.values():
        p = item['payload']
        if item['kind'] == 'M' and not p.get('candidate_id') and p.get('feasible') is False:
            append(p.get('scenario_id'), '실행 불가로 계산된 계획은 해당 계산의 가정과 실제 가용 자금을 확인한 뒤 실행 여부를 판단해 주세요.')
    return unique(actions)


def _merge_scope(resolved, keys):
    """One verified calculation/lookup scope; no candidate, option or goal mixing."""
    identities = set()
    for key in keys:
        item = resolved.items.get(key)
        if not item or item['kind'] not in ('M', 'F'):
            return None
        p, internal = item['payload'], item['internal']
        scope = scope_of(item)
        if (not scope or not scope[0] or not scope[1] or p.get('candidate_id')
                or 'rate_option' in internal or goal_label(item)):
            return None
        target = item['context'].get('target_name') if item['kind'] == 'F' else None
        if item['kind'] == 'F' and not target:
            return None
        identities.add((scope, item['kind'], target, item['context'].get('institution_name'),
                        p.get('source_kind'), p.get('status'), p.get('as_of'),
                        p.get('amount_basis'), p.get('value_kind'), p.get('rate_basis')))
    return next(iter(identities)) if len(identities) == 1 else None


def coalesce_scoped_sections(resolved, sections, section_keys):
    """Merge adjacent identical headings only after independent validation."""
    merged, declarations = [], []
    for section, keys in zip(sections, section_keys, strict=True):
        scope = _merge_scope(resolved, keys)
        if (merged and scope is not None and merged[-1]['title'] == section['title']
                and 'comparison' not in section and 'comparison' not in merged[-1]
                and _merge_scope(resolved, declarations[-1]) == scope):
            all_keys = unique([*declarations[-1], *keys])
            same = keys == declarations[-1] and section['body'] == merged[-1]['body']
            body = merged[-1]['body'] if same else merged[-1]['body'] + '\n\n' + section['body']
            if len(all_keys) <= 80 and len(body) <= 24000:
                merged[-1] = {'title': section['title'], 'body': body, **_section_refs(resolved, all_keys)}
                declarations[-1] = all_keys
                continue
        merged.append(section)
        declarations.append(keys)
    sections[:] = merged
    section_keys[:] = declarations


def search_outcome_draft(resolved):
    """A report of known search outcomes with no verified product or policy data."""
    if resolved.general or resolved.items or not resolved.outcomes:
        return None
    labels = {'product': '금융상품', 'policy': '청년정책'}
    notices = unique([
        _SEARCH_STATUS_MESSAGES.get(row['outcome'], '{label} 검색 결과를 검증하지 못했습니다.')
        .format(label=labels.get(row['agent'], '상담 항목'))
        for row in resolved.outcomes
    ])
    draft = {
        'summary': '현재 표시할 수 있는 검증된 검색 결과가 없습니다.',
        'sections': [{'title': '검색 결과 안내',
                      'body': '\n\n'.join([*notices, *search_follow_ups(resolved)]), 'refs': []}],
        'warnings': [],
    }
    # Preserve question-only conditions in the canonical server notice.
    # Only a completed, accepted no-match search can use this projection.
    from .input_conditions import input_catalog
    from .presentation_refinements import empty_search_summary, verified_empty_search
    if verified_empty_search(resolved):
        summary, refs = empty_search_summary(resolved, input_catalog(resolved))
        if refs:
            draft['summary'] = summary
            draft['summary_refs'] = refs
            actions = search_follow_ups(resolved)
            if actions:
                draft['sections'][0]['body'] = '\n'.join(actions)
    return draft


def build_advice(resolved, draft, comparison):
    status_draft = search_outcome_draft(resolved)
    if status_draft is not None and draft != status_draft:
        _invalid('UNVERIFIED_EMPTY_SEARCH_DRAFT', 'draft', 'server_search_outcome_required')
    require(isinstance(draft, dict) and set(draft) in (
        {'summary', 'sections', 'warnings'}, {'summary', 'summary_refs', 'sections', 'warnings'}),
        'INVALID_DRAFT_FIELDS')
    raw_sections = draft['sections']
    raw_warnings = draft['warnings']
    require(isinstance(raw_sections, list) and 1 <= len(raw_sections) <= 12
            and isinstance(raw_warnings, list) and len(raw_warnings) <= 12, 'INVALID_DRAFT_SECTIONS')
    # Authority violations must not be masked by an earlier presentation repair.
    validate_authority_claims(resolved, draft)
    server_order = server_orders_policy_benefits(resolved)
    semantic = getattr(resolved, 'semantic_contract', Contract())
    raw_summary = draft['summary']
    if isinstance(raw_summary,str):
        raw_summary = re.sub(r'^다만[,，]?\s+(?=\S)', '', raw_summary)
    if server_order and isinstance(raw_summary, str) and _POLICY_RANK_CLAIM.search(raw_summary):
        _invalid('UNVERIFIED_POLICY_BENEFIT_ORDER', 'summary', 'unverified_policy_benefit_order')
    if 'summary_refs' in draft:
        summary_keys = _summary_keys(resolved, draft)
        summary = _section_text(resolved, raw_summary, summary_keys, field='summary', max_len=1200,
                                kinds=SUMMARY_KINDS, literal_refs=False)
    else:
        # Legacy replay, deterministic lookup and existing fallback formats.
        summary_keys = []
        summary = _plain(raw_summary, 1200, 'summary')
        validate_comparison_prose(resolved, raw_summary, field='summary')
        summary = compact_adjacent_prose(summary)
    # Keep declarations but track only the text actually delivered.
    summary_display = compact_zero_lines(raw_summary, TOKEN, comparison, summary_keys)
    if summary_display != raw_summary:
        summary = _section_text(resolved, summary_display, summary_keys, field='summary', max_len=1200,
                                kinds=SUMMARY_KINDS, literal_refs=False)
    visible_summary = [key for key in TOKEN.findall(summary_display) if key in summary_keys]
    units = [ProseUnit(summary_display, tuple(summary_keys))]
    sections = []
    section_keys = []
    visible_keys = []
    seen_candidates = set()
    # Exact requested facts need their first detailed body presentation.
    # A summary occurrence alone must not suppress that presentation.
    from .scoped_recovery import verified_fact_keys
    detail_facts = set(verified_fact_keys(resolved))
    seen_results = set(key for key in visible_summary
                       if key in resolved.items and key not in detail_facts)
    for i, section in enumerate(raw_sections):
        require(isinstance(section, dict) and set(section) == {'title', 'body', 'refs'},
                'INVALID_SECTION_FIELDS')
        field = f'sections[{i}]'
        if (not isinstance(section['refs'], list) or len(section['refs']) > 80
                or not all(has_draft_ref(resolved, k) for k in section['refs'])):
            _invalid('INVALID_SECTION_REFERENCES', field + '.refs', 'unknown_or_invalid_reference')
        keys = unique(section['refs'])
        if server_order:
            for part in ('title', 'body'):
                if isinstance(section[part], str) and _POLICY_RANK_CLAIM.search(section[part]):
                    _invalid('UNVERIFIED_POLICY_BENEFIT_ORDER', field + '.' + part,
                             'unverified_policy_benefit_order', keys)
        title = _section_text(resolved, section['title'], keys, field=field + '.title', max_len=160, title=True)
        output_keys = [key for key in keys if key in resolved.items]
        # Only previously validated, declared bare result bullets may be
        # suppressed. Invalid text/unknown refs remain visible to validation.
        # Only pure reference-only sentences qualify. No invalid/raw
        # prose, wrong scope, URL, or unregistered ref can be hidden.
        repeated = {key for key in seen_results if resolved.items[key]['kind'] in ('M', 'F', 'D')
                    and (not resolved.scenarios or resolved.items[key]['kind'] == 'D')
                    and not is_rate_option_payload(resolved.items[key]['payload'])}
        facts = [fact_label(resolved.items[key]) for key in output_keys
                 if resolved.items[key]['kind'] == 'F']
        fallback = ('조회 항목: ' + ' · '.join(unique(facts)) if facts and resolved.info_template
                    else '앞서 안내한 결과의 근거를 함께 제공합니다.')
        raw_body = compact_reference_clauses(section['body'], output_keys, repeated, fallback=fallback)
        raw_body = compact_zero_lines(raw_body, TOKEN, comparison, keys)
        raw_body = compact_common_lines(raw_body, keys, semantic)
        body = _section_text(resolved, raw_body, keys, field=field + '.body', max_len=6000,
                             seen_candidates=seen_candidates, owner_title=title)
        validate_heading_owner(resolved, section['title'], raw_body, field=field + '.title')
        output_keys = unique([*output_keys, *candidate_term_claims(resolved, _literal_refs(resolved, raw_body, keys), field=field + '.body')])
        sections.append({'title': title, 'body': body, **_section_refs(resolved, output_keys)})
        section_keys.append(output_keys)
        units.append(ProseUnit(raw_body, tuple(keys), title))
        for part, value in (('title', section['title']), ('body', raw_body)):
            found = [key for key in TOKEN.findall(_literal_refs(resolved, value, output_keys, title=part == 'title'))
                     if key in resolved.items]
            visible_keys.extend(found)
            seen_results.update(found)
    result_summary_keys = unique([*(key for key in summary_keys if key in resolved.items),
                                  *candidate_term_claims(resolved, summary_display, field='summary')])
    _retain_summary_refs(resolved, sections, section_keys, result_summary_keys)
    all_keys = unique([*result_summary_keys, *(key for keys in section_keys for key in keys)])
    if not resolved.general and resolved.items:
        require(bool(all_keys), 'DRAFT_IGNORED_VERIFIED_REFERENCES')
    # Keep a verified model conclusion. The server supplies a missing
    # core result independently of the model's choices.
    request_text, request_keys = candidate_request_condition(resolved, visible_summary)
    if request_text:
        request_lead = _section_text(resolved, request_text, request_keys, field='request_condition.summary', max_len=1200, literal_refs=False)
        if request_lead not in summary:
            if len(request_lead) + len(summary) + 1 <= 1200:
                summary = request_lead + ' ' + summary
            elif any(draft_item(resolved, k)['context'].get('source') == 'request_arithmetic'
                     for k in request_keys):
                # A full summary must not drop the deterministic request budget.
                sections.insert(0, {'title': '요청 자금 조건', 'body': request_lead,
                                    **_section_refs(resolved, [])})
                section_keys.insert(0, [])
    lead, lead_keys = summary_addition(resolved, semantic, visible_summary, _section_text)
    if lead and lead not in summary and len(lead) + len(summary) + 1 <= 1200:
        summary = lead + ' ' + summary
        units.append(ProseUnit(lead, tuple(lead_keys), server_refs=tuple(lead_keys),
                               common=lead.startswith('모든 전략의 공통 결과')))
        _retain_summary_refs(resolved, sections, section_keys, lead_keys)
        result_summary_keys = unique([*result_summary_keys, *lead_keys])
        all_keys = unique([*all_keys, *lead_keys])
    model_warnings = [repair_comparison_warning(resolved, _plain(w, 500, f'warnings[{i}]'), field=f'warnings[{i}]')
                      for i, w in enumerate(raw_warnings)]
    warnings = list(resolved.warnings)
    # The empty-search draft already contains its own next steps. Mixed
    # results keep verified outputs and get only outcome-backed follow-ups.
    if status_draft is None:
        warnings.extend(search_follow_ups(resolved))
        warnings.extend(calculation_follow_ups(resolved))
    if any(item['kind'] == 'M' and item['internal'].get('source_agent') == 'product'
           and item['payload']['name'] in RATE_LABELS for item in resolved.items.values()):
        warnings.append('상품의 자료상 금리는 실제 개인별 적용금리와 다를 수 있습니다.')
    if resolved.blocked or resolved.omissions:
        warnings.append(coverage_notice(resolved.info_template))
    narrated = unique([*(key for key in visible_summary if key in resolved.items), *visible_keys])
    narrated, semantic_keys = append_contract(resolved, semantic, sections, section_keys, narrated,
                                              _section_refs, _section_text, units=units)
    all_keys = unique([*all_keys, *semantic_keys])
    coalesce_scoped_sections(resolved, sections, section_keys)
    append_candidate_sections(resolved, sections, _section_refs, _resolve_token, all_keys, visible_keys=visible_keys)
    synthesis_index = len(sections)
    append_metric_summary(resolved, sections, _section_refs, _resolve_token, visible_keys=narrated)
    append_verified_evidence_sections(resolved, sections, _section_refs, _resolve_token,
                                      insert_at=synthesis_index, visible_keys=narrated)
    if comparison:
        warnings.extend(comparison['warnings'])
        differences = [key for key, item in resolved.items.items() if item['kind'] == 'D']
        if comparison['kind'] == 'scenario':
            body = ('동일 기준으로 검증된 지표만 비교합니다. 차이는 비교 대상 전략의 값에서 기준 전략의 값을 뺀 값입니다.'
                    if comparison['status'] == 'comparable_metrics'
                    else '검증된 개별 계산 결과만 설명하며, 동일 기준의 차액과 우열은 확정하지 않습니다.')
            if comparison['status'] == 'comparable_metrics':
                # Keep all D refs in this section, but speak only the most
                # relevant signed differences not already expressed by the model.
                zero = zero_difference_keys(comparison)
                if tied_rows(comparison):
                    if not any(sec['title'] in ('시나리오별 지표 비교 요약', '모든 전략의 공통 결과') for sec in sections):
                        body += '\n동일 기준에서 값이 같은 지표는 차이가 없습니다.'
                from .scoped_recovery import tied_allocation_guidance
                guidance = tied_allocation_guidance(resolved, comparison)
                if guidance:
                    body += '\n' + guidance
                unspoken = [key for key in differences if key not in narrated and key not in zero]
                unspoken.sort(key=lambda key: -metric_relevance(
                    resolved.items[key]['context']['name'], resolved.question))
                for key in unspoken[:2]:
                    body += '\n- ' + _resolve_token(resolved.items[key])
        else:
            body = candidate_comparison_body(comparison, candidate_rank_basis(resolved))
        sections.append({'title': '비교 기준 및 결과', 'body': body,
                         'comparison': deepcopy(comparison), **_section_refs(resolved, differences)})
    return {'advice_id': 'advice_' + uuid4().hex, 'summary': summary, 'sections': sections,
            'warnings': final_warnings(resolved, warnings, model_warnings, sections, summary),
            'validation': 'pending'}
