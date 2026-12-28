"""Whose result a sentence talks about, and whose result it cites.

Every M/D token already renders its own verified value. The remaining risk is
prose that names one strategy or product and cites the result of another. Only
an explicit subject with a plainly foreign result is rejected; comparisons,
postposed names and equal results are left alone. No value is changed here:
the ordinary bounded recovery rebuilds the sentence with its true owner.
"""
from __future__ import annotations

import re

from ..contracts import AdviceContractError
from .reference_forms import TOKEN
from .source_text import safe_source_text

CODE = 'RESULT_OWNER_MISMATCH'
_SENTENCES = re.compile(r'(?<=[.!?。！？])(?=\s|$)|\n+')
_NOUN = r'(?:\s*(?:전략|시나리오|방안|대안|안|상품))?'
# The name leads its clause: topic, subject, possessive or label.
_SUBJECT = re.compile(_NOUN + r'(?:을|를)?\s*(?:선택\s*시|선택하면|의\s*경우(?:에는|에|는)?|에서는|은|는|이|가|의|[:：—–-])')
_POSTPOSED = re.compile(r'\s*(?:인|의|이\s*나오는|이\s*되는)\s*$')
_LABEL_ONLY = re.compile(r'[\s\-•*·:：()]*(?:(?:전략|시나리오|방안|대안|안|상품|결과|계산\s*결과|의)[\s\-•*·:：()]*)*')
_OTHER = re.compile(r'다른|반면|반대|비교|대비|차이|나머지|상대|기준|보다|모든|공통|각각')


def _candidate(payload):
    refs = payload.get('candidate_refs') or [payload.get('candidate_ref')]
    ids = {payload['candidate_id']} if payload.get('candidate_id') else {
        ref.split('/', 2)[2] for ref in refs if isinstance(ref, str) and ref.count('/') >= 2}
    return next(iter(ids)) if len(ids) == 1 else None


def owner_of(item, axis):
    """The single strategy or product a verified result belongs to, or None."""
    if not item or item['kind'] != 'M':
        return None
    return item['payload'].get('scenario_id') if axis == 'scenario' else _candidate(item['payload'])


def product_name(resolved, item):
    """Display name of the only product a calculation used, or None."""
    owner = owner_of(item, 'candidate')
    names = {row['context'].get('name') for row in resolved.items.values()
             if row['kind'] == 'C' and row['payload'].get('candidate_id') == owner} if owner else set()
    name = next(iter(names)) if len(names) == 1 else None
    return name if safe_source_text(name) and len(name) <= 120 and not re.search(r'[\n\r\t<>]', name) else None


def candidate_ref(resolved, item):
    """The candidate token that names the product of one calculation."""
    owner = owner_of(item, 'candidate')
    if owner is None or item['payload'].get('candidate_id'):
        return None
    sid = item['payload'].get('scenario_id')
    keys = [k for k, row in resolved.items.items() if row['kind'] == 'C'
            and row['payload'].get('candidate_id') == owner and row['context'].get('scenario_id') == sid]
    return keys[0] if len(keys) == 1 else None


def _names(resolved, axis):
    """Visible name -> owner; a name shared by two owners identifies nobody."""
    if axis == 'scenario':
        rows = [(s.get('label'), s.get('id')) for s in resolved.scenarios]
    else:
        rows = [(row['context'].get('name'), row['payload'].get('candidate_id'))
                for row in resolved.items.values() if row['kind'] == 'C']
    owners = {}
    for name, owner in rows:
        if safe_source_text(name) and len(name) <= 120 and owner:
            owners.setdefault(name, set()).add(owner)
    return {name: next(iter(ids)) for name, ids in owners.items() if len(ids) == 1}


def _token_owner(resolved, key, axis):
    item = resolved.items.get(key) or getattr(resolved, 'input_conditions', {}).get(key)
    if not item:
        return None
    if axis == 'candidate':
        return item['payload'].get('candidate_id') if item['kind'] == 'C' else None
    context = item['context']
    return context.get('scenario_id') if item['kind'] == 'I' and context.get('role') == 'scenario_label' else None


def _mentions(resolved, text, axis):
    """(start, end, owner) of every strategy or product named in the text."""
    found = [(m.start(), m.end(), owner) for m in TOKEN.finditer(text)
             if (owner := _token_owner(resolved, m.group(1), axis))]
    names = _names(resolved, axis)
    if names:
        pattern = '|'.join(re.escape(n) for n in sorted(names, key=lambda n: (-len(n), n)))
        for m in re.finditer(r'(?<!\w)(?:' + pattern + r')(?=$|[^\w]|' + _NOUN + r'(?:은|는|이|가|을|를|의|과|와|도|만|에서|보다|로|으로)(?!\w))', text):
            # One everyday word ("저축", "대출") is not a strategy name by itself.
            if axis == 'candidate' or re.search(r'[\s·/+]', m[0]) or re.match(r'\s*(?:전략|시나리오|방안|대안|안)(?!\w{2})', text[m.end():]):
                found.append((m.start(), m.end(), names[m[0]]))
    return sorted(found)


def _same_result(resolved, item, axis, owner):
    """The named owner has this very result too, so the citation misleads nobody."""
    p, tool = item['payload'], item['internal'].get('tool')
    return any(owner_of(row, axis) == owner and row['payload'].get('name') == p.get('name')
               and row['internal'].get('tool') == tool and row['payload'].get('value') == p.get('value')
               for row in resolved.items.values() if row['kind'] == 'M')


def _foreign(resolved, text, axis, owners):
    """First result in the text that belongs to none of the given owners."""
    for token in TOKEN.finditer(text):
        item = resolved.items.get(token.group(1))
        owner = owner_of(item, axis)
        if owner and owner not in owners and not any(_same_result(resolved, item, axis, o) for o in owners):
            return token
    return None


def _axes(resolved):
    owners = {axis: {o for i in resolved.items.values() if (o := owner_of(i, axis))} for axis in ('scenario', 'candidate')}
    return [axis for axis, ids in owners.items() if len(ids) > 1]


def _sentence_conflict(resolved, sentence, axis, mentions):
    for token in TOKEN.finditer(sentence):
        item = resolved.items.get(token.group(1))
        owner = owner_of(item, axis)
        before = [m for m in mentions if m[1] <= token.start()]
        if not owner or any(m[2] == owner for m in before):
            continue
        subjects = [m for m in before if _SUBJECT.match(sentence, m[1])]
        if not subjects or subjects[-1] != before[-1]:
            continue
        # "A와 B는 각각 x, y" names both owners before either result.
        later = next((m for m in mentions if m[0] >= token.end()), None)
        if later and later[2] == owner and _POSTPOSED.match(sentence[token.end():later[0]]):
            continue
        if not _same_result(resolved, item, axis, subjects[-1][2]):
            return True
    return False


def validate_result_owners(resolved, text, *, field):
    """Reject a named strategy or product that cites another one's result."""
    if resolved.general or not isinstance(text, str) or not TOKEN.search(text):
        return
    for axis in _axes(resolved):
        heading = None
        for sentence in _SENTENCES.split(text):
            mentions = _mentions(resolved, sentence, axis)
            if mentions:
                rest = sentence
                for start, end, _ in reversed(mentions):
                    rest = rest[:start] + rest[end:]
                only = {m[2] for m in mentions}
                heading = only if len(only) == 1 and _LABEL_ONLY.fullmatch(rest) else None
                bad = _sentence_conflict(resolved, sentence, axis, mentions)
            else:
                bad = heading and not _OTHER.search(sentence) and _foreign(resolved, sentence, axis, heading)
            if bad:
                raise AdviceContractError(CODE, details={'field': field, 'reason': axis + '_result_of_another'})


def validate_heading_owner(resolved, title, body, *, field):
    """A heading that names one owner must not cover only another's results."""
    if resolved.general or not isinstance(title, str) or not isinstance(body, str):
        return
    for axis in _axes(resolved):
        owners = {m[2] for m in _mentions(resolved, title, axis)}
        if len(owners) != 1 or _OTHER.search(title) or _mentions(resolved, body, axis):
            continue
        if any(not _OTHER.search(s) and _foreign(resolved, s, axis, owners) for s in _SENTENCES.split(body)):
            raise AdviceContractError(CODE, details={'field': field, 'reason': axis + '_result_of_another'})
