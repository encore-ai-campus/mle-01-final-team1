"""Authoritative candidate delivery, independent of model reference selection."""
from __future__ import annotations
import re
from .evaluator import candidate_rows
from ..contracts import AdviceContractError

# Only unambiguous affirmative overrides. This is an extra defense, not a
# complete semantic verifier. Conditional advice and evidence-based comparisons
# remain allowed. Do not apply to generic educational or fact-only answers.
_OVERRIDE = re.compile(
    r'(?:추천\s*(?:목록|후보)\s*에서|검증\s*후보\s*에서|후보\s*에서)\s*(?:완전히\s*)?제외(?:합니다|하겠습니다|해야\s*합니다|할게요)'
    r'|(?:최우선|유일하게|무조건)\s*(?:으로\s*)?추천(?:합니다|하겠습니다|드립니다|해야\s*합니다)'
    r'|(?:전체\s*전략의\s*)?(?:최적의\s*(?:전략|대안|상품)|유일한\s*정답)\s*(?:입니다|이라고\s*확정(?:합니다|하겠습니다))'
    r'|(?:최종\s*(?:승자|순위)|새\s*추천\s*순위)\s*(?:를|을)?\s*확정(?:합니다|하겠습니다)'
)


FACT_ONLY_TEMPLATES = frozenset(('product_lookup', 'policy_lookup', 'product_facts_lookup', 'policy_facts_lookup', 'info_compare'))


def authoritative_groups(resolved):
    # Native resolver iteration is the source of truth, even if the model or
    # hierarchy omits a group. Never depend on model-selected refs for coverage.
    return candidate_rows(resolved, set(resolved.accepted))


def validate_authority_text(resolved, value, *, field):
    """Check an explicit model claim, not the credibility of accepted evidence."""
    if not isinstance(value, str) or not _OVERRIDE.search(value):
        return
    if resolved.general or resolved.info_template in FACT_ONLY_TEMPLATES:
        return
    if authoritative_groups(resolved) or len(resolved.scenarios) > 1:
        raise AdviceContractError('INVALID_DRAFT_TEXT', details={
            'field': field, 'reason': 'unauthorized_candidate_or_strategy_decision'})


def validate_authority_claims(resolved, draft):
    if resolved.general or resolved.info_template in FACT_ONLY_TEMPLATES:
        return
    fields = [('summary', draft.get('summary'))]
    for i, section in enumerate(draft.get('sections', [])):
        if isinstance(section, dict):
            fields.extend((f'sections[{i}].{key}', section.get(key)) for key in ('title', 'body'))
    fields.extend((f'warnings[{i}]', value) for i, value in enumerate(draft.get('warnings', [])))
    for field, value in fields:
        validate_authority_text(resolved, value, field=field)


def _candidate_status_sentence(context):
    from ..tools.candidate_status import candidate_status_sentence
    return candidate_status_sentence(context)


def append_candidate_sections(resolved, sections, section_refs, resolve_token, declared_keys, *, visible_keys=None):
    """Recover omitted/reordered candidates without a second model call.

    `visible_keys` tracks actual title/body tokens. Merely hiding all refs in
    metadata does not satisfy coverage. Existing ordered structured/fallback
    output is not duplicated. Generated sections use only verified source refs.
    """
    if resolved.general or resolved.info_template in FACT_ONLY_TEMPLATES:
        return
    labels = {s['id']: s['label'] for s in resolved.scenarios}
    observed_keys = declared_keys if visible_keys is None else visible_keys
    rosters = []
    for group in authoritative_groups(resolved):
        candidates = group['candidates']
        keys = [c['ref'] for c in candidates]
        observed = list(dict.fromkeys(k for k in observed_keys if k in keys))
        if observed == keys:
            continue
        # Bound section size even if a future search engine increases its limit.
        # The original resolver bounds total refs; every candidate is retained.
        for start in range(0, len(candidates), 32):
            batch = candidates[start:start + 32]
            body = []
            if not rosters:
                body.append('각 목록은 조회 순서이며 전체 전략의 순위가 아닙니다. '
                            '실제 개인별 자격, 현재 운영·판매·모집 여부와 혜택 적용은 공식 안내에서 확인해 주세요.')
            for c in batch:
                item = resolved.items[c['ref']]
                body.append('- ' + resolve_token(item) + ': ' + _candidate_status_sentence(item['context']))
            title = '조회 후보 목록'
            agent = resolved.items[batch[0]['ref']]['internal'].get('agent')
            title += {'product': ' · 금융상품', 'policy': ' · 정책'}.get(agent, '')
            label = labels.get(group['scenario_id'])
            if isinstance(label, str) and 0 < len(label) <= 120 and not any(ch in label for ch in '<>\n\r'):
                title += ' · ' + label
            rosters.append({'title': title, 'body': '\n'.join(body), **section_refs(resolved, [c['ref'] for c in batch])})
    from ..tools.section_presentation import distinguish_headings
    distinguish_headings(rosters)
    sections.extend(rosters)
