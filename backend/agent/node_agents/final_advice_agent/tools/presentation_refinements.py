"""Narrow, reference-preserving presentation helpers. No new financial results."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from .reference_forms import TOKEN


def verified_empty_search(resolved):
    """Only completed, accepted, genuinely empty search outcomes are repairable."""
    if (resolved.general or resolved.items or resolved.scenarios or not resolved.accepted
            or resolved.blocked or getattr(resolved, 'excluded', {}) or resolved.omissions
            or not resolved.outcomes):
        return False
    tasks = set()
    for row in resolved.outcomes:
        tid = row.get('source_task_id')
        accepted = resolved.accepted.get(tid)
        if (row.get('agent') not in ('product', 'policy') or row.get('outcome') != 'no_match'
                or not accepted or accepted.get('status') != 'completed'
                or row.get('source_run_id') != accepted.get('run_id')
                or row.get('scenario_id') is not None or tid in tasks):
            return False
        tasks.add(tid)
    return tasks == set(resolved.accepted)


def empty_search_summary(resolved, catalog):
    """No product facts or guessed rates. Preserve unique question-only terms."""
    if not verified_empty_search(resolved):
        raise ValueError('not an accepted empty search')
    groups = []
    for role, field in (('money', 'question_monthly_amount'), ('period', None)):
        matches = [key for key, item in catalog.items()
                   if item['context'].get('source') == 'user_question'
                   and item['context'].get('role') == role
                   and item['context'].get('field') == field]
        if len(matches) == 1:
            groups.append(matches[0])
    agents = {row['agent'] for row in resolved.outcomes}
    target = ('상품' if agents == {'product'} else '정책' if agents == {'policy'} else '상품·정책')
    # Savings budget and period are display-only. For policy or a mixed search,
    # do not suggest that a monthly contribution is a policy eligibility rule.
    keys = groups if agents == {'product'} else []
    lead = ('질문에서 제시한 조건(' + ', '.join('[[' + k + ':v]]' for k in keys) + ')을 고려했지만, '
            if keys else '')
    return (lead + f'현재 조회 범위에서 요청하신 {target} 후보를 확인하지 못했습니다. '
            '다른 조건이나 조회 범위를 확인할 수 있습니다. 전체 시장에 해당 후보가 없다는 뜻은 아닙니다.', keys)


_BUDGET_LABELS = {
    'deposit_budget_krw': ('예치 예산', '예치 가능 금액', '예치 가능 자금', '예치에 사용할 수 있는 자금'),
    'jeonse_shortfall_krw': ('전세보증금 기준 부족 자금', '전세 보증금 기준 부족 자금',
                            '보증금 기준 부족 자금', '필요한 추가 자금'),
}


def budget_value_expression(item, prefix):
    """A value-only expression requires an immediately attached matching role."""
    c = item['context']
    if c.get('source') != 'request_arithmetic':
        return None
    labels = _BUDGET_LABELS.get(c.get('field'), ())
    amount = c.get('amount_text')
    if not labels or not isinstance(amount, str) or not amount:
        return None
    pattern = (r'(?<!\w)(?:' + '|'.join(re.escape(label) for label in sorted(labels, key=len, reverse=True))
               + r')\s*(?:(?:은|는|이|가|[:：=])\s*)?$')
    if not re.search(pattern, prefix):
        return None
    # The parenthetical is mandatory even when :v is requested. The amount
    # remains a simple difference of user inputs, never an approved loan.
    return amount + ' (질문 금액의 단순 차액)'


def deduplicate_candidate_prefix(prefix, item, rendered):
    """Drop only an exact adjacent repeated name; keep the rendered caveat."""
    name = item.get('context', {}).get('name')
    if not isinstance(name, str) or not name or not rendered.startswith(name):
        return prefix
    # An attached particle, institution, or longer distinct name is not a repeat.
    match = re.search(r'(?<!\w)' + re.escape(name) + r'[ \t]+$', prefix)
    return prefix[:match.start()] if match else prefix


# Match only a complete single-claim sentence. Unknown subjects, a qualification,
# another metric, an extra claim, negation, or a question are not rewritten.
_DIRECTION_END = re.compile(r'\s*(?:만큼\s*)?(?:더\s*)?(?:(?:높|낮|많|적|작)(?:습니다|아요|어요|다)|큽니다|커요|크다)\s*[.。]?')
_SENTENCE_BREAK = re.compile(r'(?<=[.!?。！？])(?=\s|$)|(?=\n)')


def directional_clause(sentence, resolved, lookup, format_number):
    """Render a verified D as an ordinary comparison sentence when safe.

    The sign is interpreted as to-minus-from *before* formatting magnitude.
    The source value, reference, metric, branches and comparison authority are
    untouched. Higher numeric values are never labeled a better strategy.
    """
    if getattr(resolved, 'advice_hierarchy', {}).get('synthesis', {}).get('metric_comparison') != 'comparable_metrics':
        return None
    stripped = sentence.strip()
    tokens = list(TOKEN.finditer(stripped))
    differences = [m for m in tokens if m.group(1).startswith('D')]
    if len(differences) != 1:
        return None
    match = differences[0]
    item = resolved.items.get(match.group(1))
    if not item or item.get('kind') != 'D':
        return None
    p = item['payload']
    left_id, right_id = p.get('from_scenario_id'), p.get('to_scenario_id')
    labels = item.get('internal', {}).get('scenario_labels', {})
    left, right = labels.get(left_id), labels.get(right_id)
    if not left_id or not right_id or left_id == right_id or not left or not right or left == right:
        return None
    if not all(isinstance(label, str) and len(label) <= 120 and not re.search(r'[\n\r\t<>]', label)
               for label in (left, right)):
        return None
    # Replace a branch-label token only for *matching* the closed grammar.
    # It is never moved into another branch or used to infer a result.
    prefix = stripped[:match.start()]
    for token in tokens:
        if token is match:
            continue
        other = lookup(resolved, token.group(1))
        c = other.get('context', {})
        if (token.start() >= match.start() or other.get('kind') != 'I' or c.get('role') != 'scenario_label'
                or c.get('scenario_id') not in (left_id, right_id)):
            return None
        prefix = prefix.replace(token.group(), labels[c['scenario_id']], 1)
    if not _DIRECTION_END.fullmatch(stripped[match.end():]):
        return None
    from .metric_display import label_for
    metric = label_for(item['context']['name'])
    ending = r'\s*(?:의\s*경우|쪽|전략|안)?\s*(?:은|는|이|가)\s*'
    peer_ending = r'\s*(?:의\s*경우|쪽|전략|안)?\s*보다\s*'
    metric_ending = r'(?:' + re.escape(metric) + r'\s*(?:은|는|이|가)?\s*)?'
    def matches_pair(subject, peer):
        subject = re.escape(subject) + ending
        peer = re.escape(peer) + peer_ending
        return re.fullmatch(r'(?:' + subject + r'(?:' + peer + r')?|' + peer + subject + r')' + metric_ending, prefix)
    if not (matches_pair(left, right) or matches_pair(right, left)):
        return None
    try:
        number = Decimal(str(p['value']))
    except (KeyError, InvalidOperation, ValueError):
        return None
    if not number.is_finite():
        return None
    unit = p['unit']
    if not number:
        result = f'{metric}: {left}와 {right}의 차이는 {format_number(p["value"], unit)}입니다 (동일 기준).'
    else:
        higher, lower = (right, left) if number > 0 else (left, right)
        # Keep the original sign in p; magnitude is meaningful only with these
        # exact, sign-dependent subject and comparison labels.
        magnitude = format_number(str(abs(number)), unit)
        verb = '많습니다' if unit in ('KRW', 'KRW/month') else '높습니다'
        result = f'{metric}: {higher} 쪽이 {lower} 쪽보다 {magnitude} 더 {verb} (동일 기준).'
    return sentence[:len(sentence) - len(sentence.lstrip())] + result + sentence[len(sentence.rstrip()):]


def render_directional_sentences(value, resolved, lookup, format_number, regular):
    """Apply the closed grammar without perturbing unaffected renderer input."""
    if '[[D' not in value or getattr(resolved, 'advice_hierarchy', {}).get('synthesis', {}).get('metric_comparison') != 'comparable_metrics':
        return regular(value)
    pieces = _SENTENCE_BREAK.split(value)
    output, ordinary = [], []
    for piece in pieces:
        replacement = directional_clause(piece, resolved, lookup, format_number)
        if replacement is None:
            ordinary.append(piece)
            continue
        if ordinary:
            output.append(regular(''.join(ordinary)))
            ordinary.clear()
        output.append(replacement)
    if ordinary:
        output.append(regular(''.join(ordinary)))
    return ''.join(output)


_ADJACENT_CANDIDATES = re.compile(r'(\[\[(C[0-9]{4})(?::v)?\]\])(?:[ \t]+\[\[\2(?::v)?\]\])+')


def compact_adjacent_candidate_tokens(value):
    # If either spelling requested full context, retain the full token so the
    # first-mention condition caveat is still delivered by the existing renderer.
    def compact(match):
        key = match.group(2)
        full = '[[' + key + ']]'
        return full if full in match.group() else match.group(1)
    return _ADJACENT_CANDIDATES.sub(compact, value)


# Only source-bound inline roles are compacted. Standalone tokens still use the
# contextual expression, and a source marker is emitted once per request clause.
_REQUEST_FRAME = re.compile(
    r'^\s*(?:(?:질문에서 제시한|사용자가 제시한|말씀하신)\s+)?'
    r'(?:저축|납입|예치|상환|목표|자금|요청|희망)\s*'
    r'(?:조건|계획|예산|기간|금액|목표)(?:은|는|이|가|[:：])\s*'
)
_REQUEST_ORIGIN = re.compile(
    r'질문에서\s*(?:제시|명시|말씀|요청)|사용자(?:가|께서)\s*(?:제시|요청)|'
    r'말씀하신|입력해\s*주신'
)
_REQUEST_MONTH = re.compile(r'(?<!\w)(?:월|매달|매월)\s*$')
_LITERAL_MONTH = re.compile(r'^(?:월|매달|매월)\s*(?=\d)')
_LITERAL_PERIOD_END = re.compile(r'\s*(동안|간|뒤|후)$')
_REQUEST_CONTRAST = re.compile(r'반면|다만|그러나|하지만|실제|확정|가입\s*조건|최대|최소')


def inline_request_expression(resolved, item, clause, suffix):
    """Return a compact input phrase and whether its prefix needs provenance.

    Scope is a single request clause, never an arbitrary occurrence of a word.
    No numeric parsing, source promotion or aliasing between references occurs.
    Preserve month-end/start, amount basis, temporal direction and other
    qualifiers unless the exact same meaning is supplied adjacent to the token.
    """
    c = item['context']
    if c.get('source') != 'user_question' or c.get('role') not in ('money', 'period', 'rate'):
        return None
    if _REQUEST_CONTRAST.search(clause) or re.search(r'[?？]', clause):
        return None
    previous = TOKEN.findall(clause)
    from .input_conditions import input_catalog
    catalog = input_catalog(resolved)
    if any(catalog.get(k, {}).get('context', {}).get('source') != 'user_question' for k in previous):
        return None
    frame = _REQUEST_FRAME.match(clause)
    origin = bool(_REQUEST_ORIGIN.search(clause))
    if not frame and not origin:
        return None
    literal = c.get('literal')
    if not isinstance(literal, str) or not literal:
        return None
    # Exactly the same monthly role, not "monthly at end/start".
    if c.get('field') == 'question_monthly_amount' and _REQUEST_MONTH.search(clause):
        literal = _LITERAL_MONTH.sub('', literal, count=1)
    if c.get('role') == 'rate' and re.search(r'(?<!\w)연\s*$', clause):
        literal = re.sub(r'^연\s*(?=\d)', '', literal, count=1)
    if c.get('role') == 'period':
        tail = _LITERAL_PERIOD_END.search(literal)
        if tail and re.match(r'\s*' + tail[1] + r'(?=$|[\s은는이가을를의에,.:;!?]|입니다)', suffix):
            literal = literal[:tail.start()]
    # The unit remains in the original adjacent prose; only an identical
    # suffix is omitted from the inserted phrase. Never convert years/months.
    unit = next((u for u in ('개월', '년', '원', '%') if literal.endswith(u)), None)
    if unit and re.match(r'\s*' + re.escape(unit) + r'(?=$|[\s은는이가을를의에,.:;!?]|입니다)', suffix):
        literal = literal[:-len(unit)]
    # Mark the request frame once. A prior request reference in the very same
    # clause has already rendered with the source; do not repeat the marker.
    return literal, bool(frame and not origin and not previous)


def request_prefix_with_origin(prefix, clause):
    """Only prefix the existing source-bound clause, never another sentence."""
    if not prefix.endswith(clause) or not _REQUEST_FRAME.match(clause):
        return None
    leading = len(clause) - len(clause.lstrip())
    offset = len(prefix) - len(clause) + leading
    return prefix[:offset] + '질문에서 제시한 ' + prefix[offset:]


# Gross/net is a tax basis in the native metric contract, not an asset type.
# Normalize only directly attached qualifiers of an already declared M token.
_BASIS_TOKEN = r'\[\[(?P<key>M[0-9]{4})(?::v)?\]\]'
_BASIS_LABEL = r'(?:세전|세후|총|순)\s*기준'
_BASIS_PREFIX = re.compile(r'(?<!\w)(?P<label>' + _BASIS_LABEL + r')\s+(?P<token>' + _BASIS_TOKEN + r')')
_BASIS_SUFFIX = re.compile(r'(?P<token>' + _BASIS_TOKEN + r')\s*\(\s*(?P<label>' + _BASIS_LABEL + r')\s*\)')
_BASIS_NAMES = {'세전': 'gross', '총': 'gross', '세후': 'net', '순': 'net'}


def normalize_attached_basis(resolved, value, *, field):
    """Remove a redundant exact basis label; conflicting labels are not trusted.

    render_metric already supplies the actual amount_basis. When that field
    is absent, the ambiguous alias is left alone; no tax basis is inferred.
    """
    from ..contracts import AdviceContractError

    def substitute(match):
        item = resolved.items.get(match['key'], {})
        basis = item.get('payload', {}).get('amount_basis')
        if basis not in ('gross', 'net'):
            return match.group()
        name = re.sub(r'\s*기준$', '', match['label'])
        if _BASIS_NAMES.get(name) != basis:
            raise AdviceContractError('METRIC_LABEL_CONFLICT', details={
                'field': field, 'reason': 'explicit_amount_basis_mismatch',
                'reference': match['key'],
            })
        return match['token']

    return _BASIS_SUFFIX.sub(substitute, _BASIS_PREFIX.sub(substitute, value))


# Exact affirmative status phrases attached to a C reference. Keep the ref
# and the rest of the field; do not infer what unrelated prose means.
_CANDIDATE_ASSERTION = re.compile(
    r'(?P<token>\[\[(?P<key>C[0-9]{4})(?::v)?\]\])\s*(?:은|는|이|가)\s*'
    r'(?:(?:현재|실제로|확실히)\s*)?'
    r'(?P<claim>판매\s*중|모집\s*중|신청\s*가능|가입\s*가능|지원\s*대상|지원\s*자격\s*충족|가입\s*자격\s*충족)'
    r'\s*(?:입니다|합니다|됩니다)(?P<end>[.。]?(?=\s|$))'
)


def qualify_candidate_assertions(resolved, value):
    """A returned status is evidence of the data record, not live eligibility."""
    def replace(match):
        item = resolved.items.get(match['key'])
        if not item or item['kind'] != 'C':
            return match.group()
        c = item['context']
        policy = c.get('agent') == 'policy'
        claim = re.sub(r'\s+', '', match['claim'])
        if claim in ('판매중', '모집중'):
            if (claim == '모집중') != policy:
                return match['token'] + '의 판매·모집 상태는 별도 확인이 필요합니다' + match['end']
            if c.get('availability') == 'active':
                status = '모집 중' if policy else '판매 중'
                phrase = '은 자료상 ' + status + '으로 표시되며 현재 상태는 별도 확인해야 합니다'
            else:
                phrase = '의 ' + ('신청·모집' if policy else '판매·모집') + ' 상태는 별도 확인해야 합니다'
        elif claim in ('지원자격충족', '가입자격충족', '지원대상'):
            kind = '지원' if policy else '가입'
            if c.get('eligibility', {}).get('status') == 'eligible' and ((claim.startswith('지원')) == policy):
                phrase = '은 제공 자료상 ' + kind + ' 자격 조건을 충족하며 실제 적용은 별도 확인해야 합니다'
            else:
                phrase = '의 ' + kind + ' 자격은 별도 확인해야 합니다'
        else:
            phrase = '의 ' + ('신청 자격과 모집 상태' if policy else '가입 자격과 판매 상태') + '는 별도 확인해야 합니다'
        return match['token'] + phrase + match['end']
    return _CANDIDATE_ASSERTION.sub(replace, value)
