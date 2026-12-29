"""도구 자체 스키마 기반 검증, 신뢰된 값 해석, 결과 및 차단 사유 수집."""
from __future__ import annotations
import re
from copy import deepcopy
from decimal import Decimal
from datetime import date
from typing import Any
from pydantic import ValidationError

from agent.consultation.amounts import MONEY, parse_money, parse_months

from .core import Blocked, json_value, stated_key, validate
from ..inputs.adapters import profile_fields, candidate_index, candidate_terms, candidate_benefit, fact_option_terms, get_path
from ..inputs.search_adapter import fact_index, metric, resolve_fact, snapshot_maturity_interest, verified_maturity_interest
from ..tools import discover_tools
from .result_view import enrich_result, metric_unit
from .selection import payment_timing, payment_timing_quotes, stated_interest_methods, tax_quotes


_MONEY_IN_SOURCE = re.compile(rf'{MONEY}(?![0-9])')
_MONTHLY_CONTRIBUTION_PREFIX = re.compile(
    r'(?:월\s*납입액(?:은|이|을|:)?|monthly_krw\s*=|'
    r'(?:한\s*달에|매달|매월|월)\s*(?:초|말일|말|첫날|마지막\s*날)?)\s*'
)

from agent.consultation.amounts import EARLY_RATE_IN_SOURCE as _EARLY_RATE_IN_SOURCE, EARLY_RATE_LABEL as _EARLY_RATE_LABEL


def quote_value(quote: str, key: str, texts: tuple[str, ...]):
    """LLM이 추출한 수치를 원질문/상위 지시의 실제 문자열과 대조하고 코드로 단위를 환산."""
    unverified = '원질문 또는 상위 지시에서 수치의 인용문을 확인할 수 없습니다.'
    invalid_format = '인용문의 수치 단위 또는 형식이 연산 필드와 일치하지 않습니다.'
    if not isinstance(quote, str) or not quote:
        raise Blocked([key], unverified)

    stripped = quote.strip()
    prefix = _MONTHLY_CONTRIBUTION_PREFIX.match(stripped) if key == 'monthly_contribution_krw' else None
    if key == 'initial_goal_assets_krw':
        prefix = re.match(r'초기\s*목표\s*자산(?:은|이|을|:)?\s*', stripped)
    elif key == 'annual_rate_pct':
        prefix = re.match(r'(?:연|약정|신규\s*적금|rate_pct\s*=)\s*', stripped)
    elif key in {'term_months', 'months'}:
        prefix = re.match(r'(?:months\s*=|기존\s*적금\s*총)\s*', stripped)
    elif key == 'paid_months':
        prefix = re.match(r'paid_months\s*=\s*', stripped)
    elif key == 'assumed_early_termination_rate_pct':
        prefix = re.match(rf'(?:{_EARLY_RATE_LABEL}(?:연\s*)?|연\s*)', stripped)
    elif key in {'horizon_months', 'after_term_months'}:
        prefix = re.match(r'남은\s*기간\s*', stripped)
    elif key == 'tax_rate_pct':
        prefix = re.match(r'(?:이자소득세|세율)\s*', stripped)
    boundary = r'(?<!\w)' if prefix and not quote[0].isspace() else r'(?<![0-9.,])'
    quoted = re.compile(boundary + re.escape(quote) + r'(?![0-9])')
    if not any(quoted.search(text) for text in texts):
        raise Blocked([key], unverified)

    if key.endswith('_krw'):
        amount_text = stripped[prefix.end():] if prefix else stripped
        if key == 'monthly_contribution_krw':
            amount_text = re.sub(r'\s*씩\s*$', '', amount_text)
        amount = parse_money(amount_text)
        if amount is None:
            raise Blocked([key], invalid_format)
        amount_offset = quote.index(amount_text)
        for text in texts:
            # Compare spans so an occurrence inside a compound amount cannot supply its suffix.
            amount_spans = {match.span() for match in _MONEY_IN_SOURCE.finditer(text)}
            for match in quoted.finditer(text):
                start = match.start() + amount_offset
                if (start, start + len(amount_text)) in amount_spans:
                    return amount
        raise Blocked([key], unverified)

    from agent.consultation.context import parse_duration
    numeric_quote = stripped[prefix.end():] if prefix else quote
    if key == 'contribution_timing':
        timing = payment_timing(stripped)
        if timing is not None and any(quoted.search(text) and set(payment_timing_quotes(text)) == {timing}
                                      for text in texts):
            return timing
        raise Blocked([key], invalid_format)
    if key == 'tax_rate_pct':
        rates = tax_quotes((stripped,))
        if len(rates) == 1:
            return next(iter(rates))
    if key == 'paid_months':
        numeric_quote = re.sub(r'\s*납입\s*$', '', numeric_quote)
    if key in {'term_months', 'months'}:
        numeric_quote = re.sub(r'\s*(?:짜리|동안|간)\s*$', '', numeric_quote)
    if key == 'tax_rate_pct' and prefix:
        numeric_quote = re.sub(r'\s*가정\s*$', '', numeric_quote)
    if key in {'horizon_months', 'after_term_months'}:
        numeric_quote = re.sub(r'\s*뒤\s*$', '', numeric_quote)
    if key.endswith('_months') or key=='months':
        duration=parse_duration(numeric_quote)
        if duration is not None:return duration
    q=re.sub(r'\s|,','',numeric_quote)
    if key in ('as_of','target_date'):
        try:return date.fromisoformat(q).isoformat()
        except ValueError:pass
    if key=='compounds_per_year':
        freq={'월복리':12,'분기복리':4,'반기복리':2,'연복리':1}
        if q in freq:return freq[q]
        count = re.fullmatch(r'(?:연|1년에)?(\d+)(?:회|번)?', q)
        if count:
            annual_count = re.compile(rf'(?:연\s*|1\s*년에\s*){re.escape(count[1])}\s*(?:회|번)')
            if any(
                    label.start() <= cite.start() and cite.end() <= label.end()
                    for text in texts
                    for label in annual_count.finditer(text)
                    for cite in quoted.finditer(text)
            ):
                return int(count[1])
        raise Blocked([key], invalid_format)
    if key.endswith('_pct'):
        m=re.fullmatch(r'(\d+(?:\.\d+)?)%',q)
        if m:
            if key == 'assumed_early_termination_rate_pct':
                labels = [
                    (text, match)
                    for text in texts
                    for match in _EARLY_RATE_IN_SOURCE.finditer(text)
                ]
                rates = {Decimal(match['rate'].strip().removesuffix('%').strip()) for _, match in labels}
                if len(rates) > 1 or any(re.match(r'\s*(?:또는|혹은|부터|~|∼)', text[match.end():])
                                         for text, match in labels):
                    raise Blocked([key], '어떤 중도해지 이율을 적용할지 확인해 주세요.')
                if labels or any(re.search(r'해지|해약|약정', text) for text in texts):
                    rate_text = numeric_quote.strip()
                    rate_offset = quote.index(rate_text)
                    if not any(
                            (match.start() + rate_offset, match.start() + rate_offset + len(rate_text)) == labelled.span('rate')
                            for text, labelled in labels
                            for match in quoted.finditer(text)):
                        raise Blocked([key], unverified)
            return Decimal(m[1])
    if key in {'months','term_months','horizon_months','max_months','after_term_months'}:
        m=re.fullmatch(r'(\d+)(년|개월|달)',q)
        if m:return int(m[1])*(12 if m[2]=='년' else 1)
        if (compound:=parse_months(q)) is not None:return compound
    if key in {'month','start_month','payment_count','priority'}:
        m=re.fullmatch(r'(\d+)(회|개월|달|월|순위)?',q)
        if m:return int(m[1])
    raise Blocked([key], invalid_format)


class ToolManager:
    def __init__(self,request:dict,as_of=None):
        self.request=deepcopy(request);self._stated={};self._candidate_savings=False
        self.specs=discover_tools()
        self.profile_issue=None
        try:self.profile=profile_fields(request)
        except Blocked as exc:
            self.profile=deepcopy((request.get('profile_view') or {}).get('financial_profile') or {})
            self.profile_issue=exc
        self.candidates=candidate_index(request)
        self.facts=fact_index(request)
        self.results={};self.records=[];self.refs=[]
        self.texts=tuple(request['source_quotes']) if 'source_quotes' in request else (request['objective'],request['user_query'])
        self.as_of=as_of or ((request.get('profile_view') or {}).get('holding_baseline') or {}).get('as_of')

    def catalog(self):
        """프로필만으로 즉시 충족되는 도구와 추가 인자가 필요한 도구를 구분한다.
        후보·사용자 문장·선행 계산으로 값이 충족될 수 있으므로 후자는 숨기지 않는다.
        """
        result={}
        for name,spec in self.specs.items():
            mapped={k:self.profile[k] for k in spec.schema.model_fields if k in self.profile}
            model,issues=validate(spec,mapped)
            result[name]={'group':spec.group,'status':'ready' if model else 'requires_arguments',
                          'missing_or_invalid_fields':issues}
        return result

    def resolve(self,value:Any,key:str,provenance:list[dict],*,trusted:bool=False):
        if isinstance(value,dict):
            if set(value)=={'fact_ref'}:
                ref=value['fact_ref']
                if not isinstance(ref,str) or ref not in self.facts:raise Blocked([key],'허용되지 않은 계약/정책 사실 참조',source='supervisor')
                x,meta=resolve_fact(self.facts[ref],key,self.request,self.facts)
                provenance.append({'field':key,'fact_ref':ref,**meta});return x
            if set(value)=={'ref'}:
                ref=value['ref']
                if not isinstance(ref,str):raise Blocked([key],'유효하지 않은 참조')
                if ref.startswith('profile.'):
                    root={'financial_profile':self.profile,'basic_profile':(self.request.get('profile_view') or {}).get('basic_profile',{}),
                          **{k:v for k,v in (self.request.get('profile_view') or {}).items() if k not in {'financial_profile','basic_profile'}}}
                    x=get_path(root,ref.removeprefix('profile.'))
                elif ref.startswith('consultation.'):
                    from agent.consultation.context import canonical
                    parts=ref.split('.')
                    if len(parts)!=3 or parts[2]!='value' or parts[1] not in (canonical(key),self._stated.get(key)):
                        raise Blocked([key],'Consultation reference field mismatch')
                    fact=(self.request.get('consultation_inputs') or {}).get(parts[1])
                    from agent.consultation.clarification import valid_fact
                    if not valid_fact(parts[1],fact,self.request.get('consultation_inputs') or {},goal_allocation=self._candidate_savings):
                        raise Blocked([key],'Missing or invalid consultation input')
                    x=fact['value']
                elif ref.startswith('result.'):
                    x=get_path(self.results,ref.removeprefix('result.'))
                elif ref.startswith('extra_answers.'):
                    from agent.consultation.requirements import read_scoped_answer
                    try:
                        x=read_scoped_answer(self.request.get('extra_answers'),ref.removeprefix('extra_answers.'))
                    except (KeyError,ValueError,TypeError):
                        raise Blocked([key],'해당 작업에 제공된 추가 답변을 확인할 수 없습니다.',source='input') from None
                else:raise Blocked([key],'허용하지 않는 입력 출처 참조')
                meta={'field':key,'ref':ref}
                if ref.startswith('consultation.'):
                    meta.update(value_kind='planned',source_turn_id=fact.get('source_turn_id'),input_source=fact.get('source'))
                    if fact.get('source')=='derived':
                        meta.update(derivation=fact['derivation'],derived_from=fact['derived_from'])
                        if isinstance(fact.get('source_ref'), str):
                            meta['source_ref'] = fact['source_ref']
                if ref.startswith('result.'):
                    alias=ref.split('.')[1]
                    origin=next((row for row in self.records if row['alias']==alias and row['status']=='completed'),None)
                    if origin:
                        # 가정 금리·지원 조건 및 근거를 후속 계산에서도 보존한다.
                        prior=origin.get('provenance',[])
                        meta['calculation_evidence_ref']=origin['evidence_ref']
                        meta['value_kind']='assumed' if any(p.get('value_kind')=='assumed' for p in prior) or origin['tool'] in ('project_future_assets','calculate_policy_benefit') or self.request.get('scenario_id') is not None else 'planned' if any(p.get('value_kind')=='planned' for p in prior) else 'estimated'
                        meta['evidence_refs']=list(dict.fromkeys([origin['evidence_ref'],*(e for p in prior for e in p.get('evidence_refs',[]))]))
                        meta['warnings']=list(dict.fromkeys([*origin['data'].get('warnings',[]),*(w for p in prior for w in p.get('warnings',[]))]))
                        meta['candidate_refs']=list(dict.fromkeys([*(p['candidate_ref'] for p in prior if 'candidate_ref' in p),*(e for p in prior for e in p.get('candidate_refs',[]))]))
                provenance.append(meta);return x
            if set(value)=={'quote'}:
                x=quote_value(value['quote'],key,self.texts)
                provenance.append({'field':key,'quote':value['quote']});return x
            if set(value)=={'candidate_terms'}:
                c=value['candidate_terms']
                if not isinstance(c,dict) or c.get('candidate_ref') not in self.candidates:raise Blocked([key],'허용되지 않은 후보 참조')
                params={k:self.resolve(v,k,provenance,trusted=trusted) for k,v in c.items() if k not in {'candidate_ref','kind','rate_option_id','rate_basis'}}
                resolved,meta=candidate_terms(self.candidates[c['candidate_ref']],kind=c.get('kind'),rate_option_id=c.get('rate_option_id'),rate_basis=c.get('rate_basis','base_rate'),**params)
                provenance.append({'field':key,'candidate_ref':c['candidate_ref'],**meta});return resolved
            if set(value)=={'fact_option_terms'}:
                c=value['fact_option_terms']
                if not isinstance(c,dict) or c.get('fact_ref') not in self.facts:raise Blocked([key],'허용되지 않은 사실 참조',source='supervisor')
                params={k:self.resolve(v,k,provenance,trusted=trusted) for k,v in c.items() if k not in {'fact_ref','kind','rate_option_id'}}
                resolved,meta=fact_option_terms(self.facts[c['fact_ref']],kind=c.get('kind'),rate_option_id=c.get('rate_option_id'),**params)
                provenance.append({'field':key,'fact_ref':c['fact_ref'],**meta});return resolved
            if set(value)=={'candidate_benefit'}:
                c=value['candidate_benefit']
                if not isinstance(c,dict) or c.get('candidate_ref') not in self.candidates:raise Blocked([key],'허용되지 않은 정책 후보 참조')
                resolved,meta=candidate_benefit(self.candidates[c['candidate_ref']],c.get('benefit_id'))
                provenance.append({'field':key,'candidate_ref':c['candidate_ref'],**meta});return resolved
            before=len(provenance)
            resolved={k:self.resolve(v,k,provenance,trusted=trusted) for k,v in value.items()}
            if 'position_id' in resolved and 'terms' in resolved:
                effect_ids=[e for p in provenance[before:] if p.get('field')=='terms' for e in p.get('included_effect_ids',[])]
                if effect_ids:
                    resolved['included_effect_ids']=list(dict.fromkeys([*(resolved.get('included_effect_ids') or []),*effect_ids]))
            return resolved
        if isinstance(value,list):return [self.resolve(v,key,provenance,trusted=trusted) for v in value]
        # LLM은 금액·금리·기간을 임의 작성할 수 없다. 열거형/부울/ID는 계획 선택으로 허용.
        if trusted:return value
        if type(value) in (int,float,Decimal):raise Blocked([key],'LLM의 직접 숫자 입력 금지: ref 또는 quote 필요')
        if isinstance(value,str) and (key in ('as_of','target_date') or key.endswith(('_krw','_pct','_months')) or key in {'months','month','start_month','payment_count','priority','compounds_per_year'}):
            raise Blocked([key],'LLM의 직접 수치 문자열 금지: ref 또는 quote 필요')
        return value

    def prepare(self,name:str,arguments:dict,*,trusted=False):
        spec=self.specs.get(name)
        if spec is None:raise Blocked(['tool_name'],'등록되지 않은 연산 도구')
        self._stated={k:stated_key(spec.schema,k) for k in spec.schema.model_fields}
        # Only an assigned candidate's savings maturity may read a goal's derived tranche.
        self._candidate_savings=name=='calculate_savings_maturity' and bool(self.request.get('candidate_scope'))
        if not isinstance(arguments,dict):raise Blocked(['arguments'],'인자는 객체여야 합니다.')
        provenance=[]
        maturity_kind = {'calculate_deposit_maturity': 'deposit', 'calculate_savings_maturity': 'savings'}.get(name)
        interest = arguments.get('interest_type')
        if maturity_kind and isinstance(interest, dict) and set(interest) == {'fact_ref'}:
            fact_ref = interest['fact_ref']
            entry = self.facts.get(fact_ref) if isinstance(fact_ref, str) else None
            if entry and entry['fact'].get('field') == 'rate_options':
                # It denotes a list, so bind the method only after amount, rate and term resolve.
                arguments = {key: value for key, value in arguments.items() if key != 'interest_type'}
        if (not trusted and name in {'calculate_deposit_maturity', 'calculate_savings_maturity'}
                and not self.candidates and arguments.get('interest_type') == 'compound'
                and (len(self.texts) == 1 or (
                    'source_quotes' not in self.request and self.request.get('user_query')
                    and self.request['user_query'] in self.request.get('objective', '')))):
            text = self.texts[0]
            frequencies = set(re.findall(r'월복리|분기복리|반기복리|연복리', text))
            raw = arguments.get('compounds_per_year')
            if len(frequencies) == 1 and not re.search(r'또는|혹은|아닌|아니|아님|없|불명|미확인|미정|모름|제외|비교|각각', text):
                quote = next(iter(frequencies))
                count = {'월복리': 12, '분기복리': 4, '반기복리': 2, '연복리': 1}[quote]
                equivalent_quotes = ({'quote': str(count)}, {'quote': f'{count}회'})
                if quote == '월복리':
                    equivalent_quotes += ({'quote': '매월'},)
                if (type(raw) is int and raw == count) or raw in equivalent_quotes:
                    arguments = {**arguments, 'compounds_per_year': {'quote': quote}}
        if name=='solve_savings_goal' and 'candidate_goal_terms' in arguments:
            raw=arguments['candidate_goal_terms']
            if not isinstance(raw,dict) or raw.get('candidate_ref') not in self.candidates:
                raise Blocked(['candidate_goal_terms'],'유효한 적금 후보가 필요합니다.')
            entry=self.candidates[raw['candidate_ref']]
            params={k:self.resolve(v,k,provenance,trusted=trusted) for k,v in raw.items() if k not in {'candidate_ref','rate_option_id','rate_basis'}}
            if set(params)-{'tax_rate_pct','contribution_timing','compounds_per_year'}:
                raise Blocked(['candidate_goal_terms'],'허용하지 않는 목표 금리 옵션 인자')
            terms,meta=candidate_terms(entry,kind='savings',rate_option_id=raw.get('rate_option_id'),rate_basis=raw.get('rate_basis','base_rate'),monthly_contribution_krw=0,**params)
            terms.pop('monthly_contribution_krw',None)
            c=entry['candidate']; limit=c.get('monthly_limit_krw',(c.get('key_attributes') or {}).get('monthly_limit_krw'))
            if isinstance(limit,dict):
                limit,_=metric(limit,'monthly_limit_krw','KRW/month',entry.get('candidate_evidence_refs',[]))
            terms['monthly_limit_krw']=limit
            rest=self.resolve({k:v for k,v in arguments.items() if k!='candidate_goal_terms'},'arguments',provenance,trusted=trusted)
            if set(rest)&set(terms):raise Blocked(['candidate_goal_terms'],'상품 조건을 덮어쓸 수 없습니다.')
            values={**terms,**rest};provenance.append({'field':'candidate_goal_terms','candidate_ref':raw['candidate_ref'],**meta})
        else:
            values=self.resolve(arguments,'arguments',provenance,trusted=trusted)
        if not isinstance(values,dict):raise Blocked(['arguments'],'해석된 인자는 객체여야 합니다.')
        # 하나의 계약 계산에 다른 개인 계약의 금리와 잔액을 섞지 않는다.
        if name in ('calculate_loan_schedule','calculate_early_repayment','calculate_early_termination','calculate_deposit_maturity','calculate_savings_maturity'):
            entities={(p['entity_ref']['kind'],p['entity_ref']['id']) for p in provenance if 'entity_ref' in p}
            if len(entities)>1:raise Blocked(['entity_ref'],'서로 다른 계약의 사실을 단일 연산에 혼합할 수 없습니다.',source='product')

        if not trusted:
            # 직접 생성한 정책 지원을 지급확정으로 승격시키지 않는다.
            def check_benefits(x):
                if isinstance(x,dict):
                    if {'benefit_id','delivery_type','status'}<=set(x) and x['status']=='confirmed':
                        if not any(p.get('benefit_id')==x['benefit_id'] and 'candidate_ref' in p for p in provenance):
                            raise Blocked(['benefit.status'],'직접 가정한 지원금은 지급확정으로 처리할 수 없습니다.',source='policy')
                    for v in x.values():check_benefits(v)
                elif isinstance(x,list):
                    for v in x:check_benefits(v)
            check_benefits(values)
        # 직접 제공한 null은 자동 채우지 않는다. 없는 필드에만 이번 상담에서 확인된 같은 의미의
        # 사용자 값(consultation_inputs), 그다음 프로필의 같은 키를 채운다. 이미 말한 값을 다시 묻지 않는다.
        known=self.request.get('consultation_inputs') or {}
        for key in spec.schema.model_fields:
            src=self._stated[key]
            if key not in values and isinstance(known.get(src),dict):
                from agent.consultation.clarification import valid_fact
                if valid_fact(src,known[src],known):
                    values[key]=self.resolve({'ref':f'consultation.{src}.value'},key,provenance,trusted=trusted)
        for key in spec.schema.model_fields:
            if key not in values and key in self.profile:
                values[key]=self.profile[key];provenance.append({'field':key,'ref':'profile.financial_profile.'+key})
        if (maturity_kind and not self.candidates and values.get('interest_type') is None
                and not any(stated_interest_methods(text) for text in self.texts)
                and not any('entity_ref' in entry for entry in provenance)
                and values.get('term_months') is not None and values.get('annual_rate_pct') is not None):
            grounded = verified_maturity_interest(
                self.facts, self.texts, maturity_kind, values['term_months'], values['annual_rate_pct'],
            )
            if (grounded is None and not trusted and not self.request.get('candidate_scope')
                    and self.request.get('scenario_id') is None
                    and not any(entry['fact'].get('field') == 'rate_options' for entry in self.facts.values())
                    and any(entry.get('field') == 'annual_rate_pct' and 'quote' in entry for entry in provenance)):
                grounded = snapshot_maturity_interest(
                    self.texts, maturity_kind, values['term_months'], values['annual_rate_pct'], self.as_of,
                )
            if grounded is not None:
                values['interest_type'], method_provenance = grounded
                provenance.append(method_provenance)
        # Recover explicit terms only for a standalone calculation with one source.
        if (name in {'calculate_deposit_maturity', 'calculate_savings_maturity'}
                and not self.candidates and (len(self.texts) == 1 or (
                    'source_quotes' not in self.request and self.request.get('user_query')
                    and self.request['user_query'] in self.request.get('objective', '')))):
            text = self.texts[0]
            if not re.search(r'또는|혹은|아닌|아니|아님|없|불명|미확인|미정|모름|제외|비교|각각', text):
                kinds = stated_interest_methods(text)
                if 'interest_type' not in values and len(kinds) == 1:
                    kind = kinds.pop()
                    values['interest_type'] = kind
                    provenance.append({'field': 'interest_type', 'quote': '단리' if kind == 'simple' else '복리'})
                frequencies = set(re.findall(r'월복리|분기복리|반기복리|연복리', text))
                if ('compounds_per_year' not in values and values.get('interest_type') == 'compound'
                        and len(frequencies) == 1):
                    quote = frequencies.pop()
                    values['compounds_per_year'] = self.resolve({'quote': quote}, 'compounds_per_year', provenance)
                tax_quotes = set(re.findall(r'(?:이자소득세|세율)\s*(\d+(?:\.\d+)?\s*%)', text))
                if 'tax_rate_pct' not in values and len(tax_quotes) == 1:
                    quote = tax_quotes.pop()
                    values['tax_rate_pct'] = self.resolve({'quote': quote}, 'tax_rate_pct', provenance)
        if name=='calculate_target_horizon' and 'as_of' not in values and self.as_of is not None:
            values['as_of']=self.as_of;provenance.append({'field':'as_of','ref':'server_evaluation_date'})
        if self.profile_issue and 'existing_monthly_contribution_krw' in spec.schema.model_fields and values.get('existing_monthly_contribution_krw') is None:
            raise self.profile_issue
        model,issues=validate(spec,values)
        return spec,model,issues,provenance

    def _candidate_refs(self,value):
        """실행 차단 시에도 누락된 후보 식별자를 보존한다(유효한 참조만)."""
        refs=[]
        if isinstance(value,dict):
            ref=value.get('candidate_ref')
            if isinstance(ref,str) and ref in self.candidates:refs.append(ref)
            for v in value.values():refs.extend(self._candidate_refs(v))
        elif isinstance(value,list):
            for v in value:refs.extend(self._candidate_refs(v))
        return list(dict.fromkeys(refs))

    def _fact_refs(self,value):
        refs=[]
        if isinstance(value,dict):
            ref=value.get('fact_ref')
            if isinstance(ref,str) and ref in self.facts:refs.append(ref)
            for v in value.values():refs.extend(self._fact_refs(v))
        elif isinstance(value,list):
            for v in value:refs.extend(self._fact_refs(v))
        return list(dict.fromkeys(refs))

    def execute(self,name:str,arguments:dict,*,alias:str|None=None,trusted=False,check_only=False)->dict:
        alias=alias or f'call_{len(self.records)+1}'
        if not isinstance(alias,str) or not re.fullmatch(r'[A-Za-z0-9_가-힣-]{1,64}',alias) or alias in self.results or any(r['alias']==alias for r in self.records):
            raise Blocked(['alias'],'계산 결과 별칭 중복 또는 형식 오류')
        prov=[]; record={'alias':alias,'tool':name,'candidate_refs':self._candidate_refs(arguments),'fact_refs':self._fact_refs(arguments)}
        try:
            spec,model,issues,prov=self.prepare(name,arguments,trusted=trusted)
            if issues:record.update(status='needs_input',issues=issues)
            elif check_only:
                # 결정론적 순수 함수이므로 교차 조건까지 확인할 수 있다. 결과는 채택하지 않는다.
                spec.function(model)
                record.update(status='failed',issues=[{'field':'tool_name','reason':'도구가 실행 가능한데 추가 입력을 요청했습니다.','source':'input'}])
            else:
                data=json_value(spec.function(model));self.results[alias]=data
                ref=f'calc:{self.request["task_id"]}:{self.request["run_id"]}:{alias}'
                record.update(status='completed',data=data,evidence_ref=ref,inputs=json_value(model),provenance=json_value(prov))
                self.refs.append(ref)
        except Blocked as e:record.update(status='needs_input',issues=[{'field':f,'reason':e.reason,'source':e.source} for f in e.fields])
        except ValidationError as e:record.update(status='needs_input',issues=[{'field':'.'.join(map(str,x['loc'])),'reason':x['type'],'source':'input'} for x in e.errors(include_url=False,include_input=False,include_context=False)])
        except (ArithmeticError,TypeError,ValueError,KeyError):record.update(status='failed',issues=[{'field':'input','reason':'연산 입력 형식 또는 내부 계산 오류','source':'input'}])
        if record.get('status')!='completed':
            for issue in record.get('issues',[]):
                if record['candidate_refs']:issue['candidate_refs']=record['candidate_refs']
                if record['fact_refs']:issue['fact_refs']=record['fact_refs']
        self.records.append(record)
        return record

    def envelope(self,*,expected_tools=(),extra_warnings=(),input_issues=()):
        completed={r['tool'] for r in self.records if r['status']=='completed'}
        missing_tools=set(expected_tools)-completed
        issues=[{**i,'tool':r['tool'],'alias':r['alias']} for r in self.records for i in r.get('issues',[])]
        issues.extend(input_issues)
        for name in sorted(missing_tools):issues.append({'field':'required_tool:'+name,'reason':'명시된 필수 연산 미완료','source':'supervisor','tool':name})
        status='failed' if any(r['status']=='failed' for r in self.records) or not self.records else ('needs_input' if issues else 'completed')
        metrics=[];warnings=list(extra_warnings);evidence={};assumptions=[];source_refs=[]
        for r in self.records:
            if r['status']!='completed':continue
            d=r['data'];ref=r['evidence_ref'];evidence[ref]={'tool':r['tool'],'inputs':r['inputs'],'provenance':r['provenance'],'result_alias':r['alias']}
            for p in r['provenance']:
                warnings.extend(p.get('warnings',[]));source_refs.extend(p.get('evidence_refs',[]))
            source_refs.extend(d.get('evidence_refs',[]));warnings.extend(d.get('warnings',[]));assumptions.extend(d.get('assumptions',[]))
            for key,value in d.items():
                if value is not None and type(value) is not bool and metric_unit(key) is not None and isinstance(value,(int,str)):
                    unit=metric_unit(key)
                    kind='assumed' if self.request.get('scenario_id') is not None or any(p.get('value_kind')=='assumed' for p in r['provenance']) or r['tool'] in {'project_future_assets','calculate_policy_benefit'} else ('planned' if any(p.get('value_kind')=='planned' for p in r['provenance']) else 'estimated')
                    # 화면 수치 타입은 숫자로 유지. 원래 Decimal 문자열은 계산 기록/근거에 보존.
                    metric_value=float(value) if isinstance(value,str) and key.endswith('_pct') else value
                    metric={'name':key,'value':metric_value,'unit':unit,'value_kind':kind,'evidence_ref':ref,'calculation_alias':r['alias']}
                    candidates=list(dict.fromkeys([*(p['candidate_ref'] for p in r['provenance'] if 'candidate_ref' in p),*(e for p in r['provenance'] for e in p.get('candidate_refs',[]))]))
                    if candidates:metric['candidate_refs']=candidates
                    if len(candidates)==1:metric['candidate_ref']=candidates[0]
                    if self.request.get('scenario_id') is not None:metric['scenario_id']=self.request['scenario_id']
                    metrics.append(metric)
        data={'calculations':[{k:v for k,v in r.items() if k!='inputs'} for r in self.records], 'metrics':metrics,
              'calculation_evidence':evidence,'assumptions':list(dict.fromkeys(assumptions)),'missing_requirements':issues}
        # 기존 화면 계약을 유지한다. 로드맵/진단은 계산된 부분만 연결한다.
        data['financial_diagnosis']={r['alias']:r['data'] for r in self.records if r['status']=='completed' and self.specs[r['tool']].group=='diagnosis'}
        data['roadmap']=[row for r in self.records if r['status']=='completed' for row in r['data'].get('roadmap',[])]
        as_of=self.as_of.isoformat() if isinstance(self.as_of,date) else self.as_of
        enrich_result(data,self.records,self.request,as_of=as_of)
        return {**{k:self.request[k] for k in ('task_id','run_id','plan_revision','scenario_id')},'status':status,
                'summary':f'계산 완료 {sum(r["status"]=="completed" for r in self.records)}건; 추가 확인 {len(issues)}건' if self.records else '유효한 연산 없음',
                'data':data,'evidence_refs':list(dict.fromkeys(self.refs+source_refs)),'warnings':list(dict.fromkeys(warnings)),
                'needed_fields':list(dict.fromkeys(i['field'] for i in issues)) if status=='needs_input' else []}
