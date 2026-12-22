"""Conservative delivery coverage for validated prose, not a semantic judge.

Only explicit reference occurrences and scoped, positive meaning signatures
can satisfy a server requirement. Declarations alone are never delivery. The
registry covers known financial roles; ambiguous prose keeps the required
clause instead of guessing equivalence. No extra LLM call or financial math.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .input_conditions import input_catalog, common_claim
from .metric_display import label_for
from .reference_forms import TOKEN
from .source_text import safe_source_text
from .goal_targets import goal_qualified_label


@dataclass(frozen=True)
class ProseUnit:
    raw: str
    declared: tuple
    title: str = ''
    # Server-written lead is already validated and has explicit ownership.
    server_refs: tuple = ()
    common: bool = False


@dataclass(frozen=True)
class Span:
    text: str
    refs: frozenset
    scopes: frozenset
    explicit_sids: frozenset
    common: bool


def scope_of(item):
    p, internal = item.get('payload', {}), item.get('internal', {})
    if item['kind'] == 'I':
        c = item['context']
        if c.get('source') != 'calculation_input':
            return None
        return (c.get('source_task_id'), c.get('source_run_id'), c.get('calculation_alias'), c.get('scenario_id'))
    if item['kind'] not in ('M', 'F', 'S', 'G', 'A', 'R', 'T', 'C'):
        return None
    return (p.get('source_task_id'), p.get('source_run_id'), internal.get('alias'), p.get('scenario_id'))


def normal(text):
    return re.sub(r'\s+', '', text).strip(' -•.。;:!?！？')


_SENTENCE_BREAK = re.compile(r'(?<=[.!?。！？])(?=\s|$)|\n+')
# Never infer equivalence from an uncertain/conditional or opposite claim.
_UNCERTAIN_FACT = re.compile(r'확인(?:되|하)?지\s*(?:않|못)|미확인|불명확|알\s*수\s*없|반영되지|포함되지|차감하지|빼지|제외하지|(?:인지|는지)\s*(?:확인|모르)|계산하지|누락|아닐\s*수')
_NON_ASSERTED_VALUE = re.compile(r'\?|？|인지\s*확인|인지\s*알|라면|이라면|이상(?:이면|일)|이하(?:이면|일)|아닙니다|아니며|아니라|반영되지|확인되지|미확인')
_COMMON_WORDS = re.compile(r'(?:모든|전체|세|두|각)\s*(?:전략|시나리오|안)|공통|동률')
_EQUAL_WORDS = re.compile(r'동일|같(?:은|습니다|다|으며|고)|동률|차이(?:가)?\s*없|공통\s*결과')

# Declarative required concepts. Each tuple is an AND of regex alternatives.
# These are role signatures, not substitutions or unrestricted paraphrase
# similarity. They intentionally cover only positive, unambiguous formulations.
_SIGNATURES = {
    'net_worth_definition': (r'순자산', r'총\s*자산|전체\s*자산', r'부채|빚', r'차감|빼(?:면|서|고|는|기)|제외|뺀'),
    'asset_categories': (r'순자산', r'총\s*자산|전체\s*자산', r'부채|빚', r'차감|빼(?:면|서|고|는|기)|제외|뺀'),
    'existing_savings_reserve': (r'신규\s*저축|추가\s*저축|새\s*적금', r'기존\s*(?:저축|적금|납입)', r'예비비|여유비', r'차감|빼(?:면|서|고|는|기)|제외|뺀', r'소득|월급|실수령|현금흐름', r'생활비|지출', r'상환|대출'),
    'cashflow_definition': (r'현금흐름|여유\s*자금|잉여', r'소득|월급|실수령', r'생활비|지출', r'상환', r'차감|빼(?:면|서|고|는|기)|제외|고려'),
    'projection_cashflow': (r'전망|예상|계산', r'소득|월급|실수령', r'생활비|지출', r'기존\s*상환|의무\s*상환|대출\s*상환', r'반영|고려|포함'),
    'housing_cost_vs_assets': (r'주거비|비환급\s*비용', r'보증금', r'묶이|묶인|잠긴|자기자금', r'구분|별개', r'합산하지|포함하지|비용이\s*아니|비용으로\s*보지'),
    'housing_liquidity': (r'가용\s*현금|남(?:는|은)\s*현금|유동성', r'주거비|비용', r'구분|별개|따로|다른'),
    'loan_not_saving': (r'대출', r'저축|자기자금', r'구분|별개|합산하지|포함하지|저축\s*성과가\s*아니'),
    'mandatory_extra': (r'의무\s*상환|기존\s*상환|약정\s*상환', r'추가\s*상환', r'저축', r'이후|후|남(?:는|은)|먼저', r'여유\s*(?:자금|예산|돈)|가용\s*예산|남(?:는|은)\s*(?:월\s*)?(?:예산|금액|자금)'),
    'mandatory_vs_extra': (r'의무\s*상환|기존\s*상환|약정\s*상환', r'추가\s*상환', r'구분|별개|별도|이후|먼저'),
    'net_position_definition': (r'순포지션|순\s*포지션', r'목표\s*(?:저축|자산)|저축\s*자산', r'부채|빚', r'차감|빼(?:면|서|고|는|기)|제외|뺀'),
    'asset_transfer': (r'저축|적금', r'현금|유동성', r'자산\s*간\s*이동|옮기|이동|전환', r'총\s*자산|전체\s*자산', r'증가(?:가|를)?\s*(?:아니|않|뜻하지)|늘어나지|같지\s*않|늘리는\s*것은\s*아니', r'가용\s*현금|유동성|묶이는\s*현금'),
    'not_approval': (r'금융기관|은행|실제', r'승인|승인\s*한도', r'아니|않|보장하지|별도\s*확인|확정할\s*수\s*없'),
    'not_contract_rate': (r'실제|개인별', r'가입\s*금리|약정\s*금리|적용\s*금리|금리', r'보장하지|보장되지|확정되지|확정할\s*수\s*없|별도\s*확인|다를\s*수'),
    'gross_not_net_receipt': (r'세전', r'세후\s*(?:수령|실수령|금액|만기)',
                              r'보장하지|보장되지|확정되지|확정할\s*수\s*없|별도\s*확인|다를\s*수'),
    'cashflow_boundary': (r'소득|수입', r'지출|비용', r'변화|추가|변동|달라', r'달라질|변동될|변할|추가\s*확인'),
    'projection_scope': (r'전망|예상|미래|향후', r'보장하지|보장되지|확정되지|확정할\s*수\s*없|실제(?:와|는)?\s*다를'),
    'goal_not_guaranteed': (r'목표\s*달성|향후\s*수입', r'보장하지|보장되지|확정되지|확정할\s*수\s*없'),
    'termination_execution': (r'해지|정산', r'실제|실행|완료', r'의미하지|아니|보장하지|별도\s*확인|확정하지'),
    'actual_switch': (r'해지', r'손실|정산|환급', r'가입|신규\s*상품', r'확인|보장하지|확정하지'),
    'refinance_eligibility': (r'대환', r'자격|승인', r'금리', r'수수료', r'별도\s*확인|확인\s*필요|보장하지|확정하지'),
    'allocation_scope': (r'목표', r'예산|월\s*배정', r'중복(?:하지|\s*사용하지|\s*배정하지)|나누|나눠|분배|별개'),
    'infeasible_scope': (r'실행\s*(?:불가|불가능)', r'가정|입력|계산', r'우위|우열|비교', r'사용할\s*수\s*없|단정하지|확정하지|근거가\s*아니'),
    'sample_only': (r'전략|배분|비율', r'최적|우열|우위|승자', r'단정하지|확정하지|아니|없|보장하지'),
}
_SIGNATURES = {key: tuple(re.compile(x) for x in patterns) for key, patterns in _SIGNATURES.items()}


def matches_meaning(code, role, canonical, candidate):
    """Exact positive statement or a conservative, code-specific signature."""
    if normal(canonical) == normal(candidate):
        return True
    if common_claim(candidate):
        rest = re.sub(r'^(?:공통(?: 계산)?(?: 조건| 해석)?[:：]?|(?:모든|전체|양쪽|두|세)\s*(?:전략|시나리오|계산|안)(?:에서|의|은|는)?\s*(?:모두|공통으로)?)\s*', '', candidate.strip(), count=1)
        if normal(canonical) == normal(rest):
            return True
    if code == 'conventions':
        terms = canonical.removeprefix('계산 방식은 ').removesuffix('입니다.').split(', ')
        return bool(terms and all(term in candidate for term in terms) and not _UNCERTAIN_FACT.search(candidate)
                    and not re.search(r'[?？]', candidate))
    patterns = _SIGNATURES.get(code)
    if not patterns or not all(pattern.search(candidate) for pattern in patterns):
        return False
    if role != 'limitation' and code not in ('asset_transfer', 'housing_cost_vs_assets', 'loan_not_saving'):
        if _UNCERTAIN_FACT.search(candidate):
            return False
    # A question is not a delivered explanation.
    return not re.search(r'[?？]', candidate)


def _scenario_labels(resolved):
    return {s['id']: s['label'] for s in resolved.scenarios
            if safe_source_text(s.get('label')) and len(s['label']) <= 120 and not any(ch in s['label'] for ch in '\n\r\t')}


def _in_text(label, text):
    # A label must be a complete term/heading, not a substring of a different
    # strategy. Korean particles after the complete label are permitted.
    return bool(re.search(r'(?<![\w])' + re.escape(label) + r'(?=$|[^\w]|[은는이가을를의와과로])', text))


class DeliveryLedger:
    def __init__(self, resolved, units=()):
        self.resolved = resolved
        self.items = {**resolved.items, **input_catalog(resolved)}
        self.labels = _scenario_labels(resolved)
        self.spans = []
        self.server_delivered = set()
        for unit in units:
            self.add(unit)

    def _surface(self, raw):
        def substitute(match):
            item = self.items.get(match.group(1))
            if item is None:
                return ''
            p, c = item['payload'], item['context']
            if item['kind'] == 'I':
                return (c.get('label') or '') + ' ' + c['literal']
            if item['kind'] == 'M':
                return goal_qualified_label(item, label_for(p['name']))
            if item['kind'] == 'D':
                return label_for(c['name']) + ' 차이'
            if item['kind'] == 'F':
                return str(c.get('target_name') or '') + ' ' + str(c.get('field') or '')
            return str(c.get('name') or '')
        return TOKEN.sub(substitute, raw)

    def add(self, unit):
        declared = {k for k in unit.declared if k in self.items}
        unit_scopes = {scope_of(self.items[k]) for k in declared}
        unit_scopes.discard(None)
        heading_sids = {sid for sid, label in self.labels.items() if _in_text(label, unit.title)}
        heading_sids.update(self.items[k]['context']['scenario_id'] for k in TOKEN.findall(unit.title)
                            if k in declared and self.items[k]['kind'] == 'I'
                            and self.items[k]['context']['role'] == 'scenario_label')
        heading_common = common_claim(unit.title) and not heading_sids
        sentences = _SENTENCE_BREAK.split(unit.raw)
        # Exact comma/semicolon subclauses can prove branch ownership for a
        # paired result sentence. Keep full sentences for interpretation.
        pieces = [piece for sentence in sentences for piece in re.split(r'[,;]|\s/\s', sentence)
                  if piece != sentence and TOKEN.search(piece)]
        previous_scope = None
        for index, raw in enumerate((*sentences, *pieces)):
            if not raw.strip():
                continue
            refs = (set(TOKEN.findall(raw)) | set(unit.server_refs)) & declared
            surface = self._surface(raw)
            scopes = {scope_of(self.items[k]) for k in refs}
            scopes.discard(None)
            # A reference-free explanatory sentence can be scoped only by a
            # homogeneous section, never by all declared mixed-branch refs.
            if not scopes and len(unit_scopes) == 1:
                scopes = unit_scopes
            explicit = heading_sids | {sid for sid, label in self.labels.items() if _in_text(label, surface)}
            explicit.update(self.items[k]['context']['scenario_id'] for k in refs
                            if self.items[k]['kind'] == 'I' and self.items[k]['context'].get('scenario_id') is not None)
            common = unit.common or (heading_common and not explicit and not re.search(r'반면|각각|개별|변경|다르', surface)) or common_claim(surface) or (bool(_COMMON_WORDS.search(surface)) and bool(_EQUAL_WORDS.search(surface))
                                                                 and not _NON_ASSERTED_VALUE.search(surface)
                                                                 and not re.search(r'같지\s*않|동일하지\s*않|공통이\s*아니|서로\s*다르', surface))
            if index < len(sentences):
                if (not explicit and not common and previous_scope and scopes == {previous_scope}
                        and unit_scopes == {previous_scope} and not re.search(r'반면|다른\s*전략|각각|변경|다르', surface)):
                    explicit = {previous_scope[3]}
                previous_scope = next(iter(scopes)) if len(scopes) == 1 and len(explicit) == 1 and next(iter(scopes))[3] in explicit and not common else None
            self.spans.append(Span(surface, frozenset(refs), frozenset(scopes), frozenset(explicit), common))

    def _scope_matches(self, span, scope):
        if scope is None:
            return False
        if span.scopes != {scope}:
            return False
        return scope[3] is None or span.explicit_sids == {scope[3]}

    def _ref_visible(self, key, span):
        if key not in span.refs or _NON_ASSERTED_VALUE.search(span.text):
            return False
        item = self.items[key]
        if item['kind'] == 'D':
            return True  # direction/source is part of the validated D render
        scope = scope_of(item)
        if scope is None or scope[3] is None:
            return True
        return span.explicit_sids == {scope[3]}

    def covered(self, block, clause):
        sig = (block.scope, clause.code, tuple(clause.refs), tuple(clause.result_refs))
        if sig in self.server_delivered:
            return True
        if clause.result_refs:
            refs = set(clause.result_refs)
            if block.common and clause.code.startswith('common:'):
                return any(span.common and refs.intersection(span.refs)
                           and not _NON_ASSERTED_VALUE.search(span.text) for span in self.spans)
            return all(any(self._ref_visible(key, span) for span in self.spans) for key in refs)
        if clause.role == 'condition' and not clause.text:
            refs = set(clause.refs)
            if block.common:
                scopes = {scope_of(self.items[k]) for k in refs}
                if any(span.common and refs.intersection(span.refs) and span.scopes <= scopes
                       and not _NON_ASSERTED_VALUE.search(span.text) for span in self.spans):
                    return True
            return all(any(self._ref_visible(key, span) for span in self.spans) for key in refs)
        if not clause.text:
            return False
        scopes = {scope_of(self.items[k]) for k in clause.refs if k in self.items}
        scopes.discard(None)
        if block.scope:
            scopes = {block.scope}
        if not scopes:
            return False
        if block.common:
            # The server has already proved each member of the shared clause
            # independently. A positive explicit common statement can use
            # a representative from that family. Do not accept an unrelated
            # family, bare declarations, or contradictory/uncertain wording.
            if any(span.common and span.scopes and span.scopes <= scopes
                   and matches_meaning(clause.code, clause.role, clause.text, span.text)
                   for span in self.spans):
                return True
        for scope in scopes:
            if not any(self._scope_matches(span, scope)
                       and matches_meaning(clause.code, clause.role, clause.text, span.text)
                       for span in self.spans):
                return False
        return True

    def record_delivery(self, block, clause):
        self.server_delivered.add((block.scope, clause.code, tuple(clause.refs), tuple(clause.result_refs)))


# A reference-only statement can contain a bullet, separators and Korean
# copulas. No headings, negatives, reasons, conditions or free text qualify.
_PURE_GRAMMAR = re.compile(r'^(?:\s|[-•/,;·|:：.。]|(?:입니다|이에요|예요|이며|이고|이다))*$')


def pure_reference_keys(value):
    if not isinstance(value, str):
        return ()
    keys = TOKEN.findall(value)
    if not keys or not _PURE_GRAMMAR.fullmatch(TOKEN.sub('', value)):
        return ()
    return tuple(keys)


def compact_reference_clauses(body, declared, suppressed, *, fallback):
    """Remove only complete reference-only sentences whose refs are covered.

    Works for compact tokens and copula endings as well as bare lists. All
    structured refs stay in the original declaration. Mixed explanation is
    preserved, even when it repeats some values. Invalid text cannot match.
    """
    if not isinstance(body, str):
        return body
    allowed = set(declared) & set(suppressed)
    if not allowed:
        return body
    kept, removed = [], False
    for line in body.splitlines():
        parts = re.split(r'(?<=[.!?。！？])(?=\s|$)', line)
        retained = []
        for part in parts:
            keys = pure_reference_keys(part)
            if keys and set(keys) <= allowed:
                removed = True
                continue
            retained.append(part)
        if ''.join(retained).strip():
            kept.append(''.join(retained).strip() if len(retained) != len(parts) else line)
        elif not any(pure_reference_keys(part) for part in parts):
            kept.append(line)
    if not removed:
        return body
    result = '\n'.join(kept).strip()
    return result or fallback
