"""Final Advice-only evidence normalization, without another Judge call."""
from __future__ import annotations

import json
import re
from copy import deepcopy

from ..common.judge import semantic_checks as common_semantic_checks
from ..common.judge_evidence import normalize_judge_evidence, validate_evidence
from ..common.metrics import check
from .judge_reference_repair import repair_exact_prose, valid_item, visible_paths

PROSE_PATH = re.compile(
    r'^/final_advice/(?:summary|sections/(?:0|[1-9][0-9]*)/(?:title|body)|warnings/(?:0|[1-9][0-9]*))$'
)
BLOCKED_ROOTS = ('/question', '/input', '/expected', '/model_context', '/planner_contexts',
                 '/trace', '/decisions', '/initial_state')
_INVALID_NOTE = 'Judge evidence invalid or unobservable; human review'


def prose_observation(final):
    """Project only displayed text, preserving every original section index."""
    visible = {key: deepcopy(final[key]) for key in ('summary', 'warnings') if key in final}
    if isinstance(final.get('sections'), list):
        visible['sections'] = [
            {key: deepcopy(section[key]) for key in ('title', 'body') if key in section}
            if isinstance(section, dict) else None
            for section in final['sections']
        ]
    return {'final_advice': visible}


def canonical_prose_evidence(actual, rating):
    """Only repair a literal outer /actual prefix. No fuzzy search or quote repair.

    All evidence must cite actual user-visible prose. Structural values belong to
    deterministic checks; mixed or absent evidence remains human review.
    """
    if not isinstance(rating, dict):
        return None, False
    evidence = rating.get('evidence')
    if not isinstance(evidence, list) or not evidence:
        return None, False
    candidate = deepcopy(evidence)
    repaired = False
    for item in candidate:
        if not isinstance(item, dict) or not isinstance(item.get('path'), str):
            return None, False
        path = item['path']
        if path.startswith('/actual/') and 'actual' not in actual:
            path = path[len('/actual'):]
            item['path'] = path
            repaired = True
        if not PROSE_PATH.fullmatch(path) or item.get('kind') not in ('quote', 'value'):
            return None, False
    normalized = normalize_judge_evidence(candidate)
    if not validate_evidence(actual, normalized, blocked_roots=BLOCKED_ROOTS):
        return None, False
    # A value reference to empty text is not evidence of prose quality.
    for item in normalized:
        value = json.loads(item['value_json'])
        if not isinstance(value, str) or not value.strip():
            return None, False
    return candidate, repaired


def audit_semantic_rows(rows, judge, actual, criteria):
    """Recheck the common Judge's rows, preserving its ratings and raw evidence.

    Only recover rows the common verifier explicitly rejected for evidence.
    Provider errors, missing/duplicate ratings, and disabled Judge remain pending.
    """
    metadata = dict(judge)
    if metadata.get('judge_status') not in {'scored', 'review'}:
        return rows, metadata
    observed = json.loads(json.dumps(actual, ensure_ascii=False, default=str))
    byid = {c['id']: c for c in criteria}
    names = [row.get('name') for row in rows]
    if len(names) != len(set(names)) or set(names) != set(byid):
        # Do not recover malformed responses; require manual review.
        pending = [check(c['id'], c['group'], expected=c['description'],
                         critical=c.get('critical', False), note='Missing or duplicate Judge ratings')
                   for c in criteria]
        metadata.update(judge_status='review', judge_invalid_evidence_count=len(pending),
                        judge_evidence_repaired_count=0, judge_prose_scope_review_count=0)
        return pending, metadata
    result = []
    repaired_count = scope_review = invalid = 0
    legacy_measured = original_invalid_items = repaired_items = total_items = 0
    evidence_issues = {}
    for row in rows:
        c = byid[row['name']]
        rating = row.get('actual')
        eligible = (isinstance(rating, dict) and rating.get('id') == c['id']
                    and type(rating.get('rating')) is int and rating['rating'] in (0, 1, 2)
                    and isinstance(rating.get('reason'), str))
        evidence, repaired = canonical_prose_evidence(observed, rating) if eligible else (None, False)
        prior_measured = row.get('status') in ('pass', 'fail') and row.get('score') is not None
        original = rating.get('evidence') if eligible else None
        if isinstance(original, list):
            total_items += len(original)
            for item in original:
                if valid_item(observed, item):
                    continue
                original_invalid_items += 1
                if not isinstance(item, dict):
                    reason = 'invalid_item'
                elif not isinstance(item.get('path'), str) or not PROSE_PATH.fullmatch(item['path'].removeprefix('/actual')):
                    reason = 'invalid_pointer'
                elif item['path'].removeprefix('/actual') not in visible_paths(observed):
                    reason = 'missing_leaf'
                elif item.get('kind') not in ('quote', 'value') or not normalize_judge_evidence([item]):
                    reason = 'invalid_evidence_format'
                else:
                    reason = 'exact_text_mismatch'
                evidence_issues[reason] = evidence_issues.get(reason, 0) + 1
        transport_rejected = row.get('status') == 'review' and row.get('note') == _INVALID_NOTE
        legacy_ok = bool(eligible and evidence is not None and (prior_measured or (transport_rejected and repaired)))
        legacy_measured += int(legacy_ok)
        repair_mode = 'outer_actual_prefix' if repaired else None
        if eligible and evidence is None and (prior_measured or transport_rejected):
            evidence, count = repair_exact_prose(observed, original)
            if evidence is not None and count:
                repaired = True
                repair_mode = 'exact_unique_prose_pointer'
        recoverable = transport_rejected and repaired
        if eligible and evidence is not None and (prior_measured or recoverable):
            # The common rating is unchanged: rating 1 remains a half score/fail.
            value = {**rating, 'evidence': evidence}
            graded = check(c['id'], c['group'], rating['rating'] == 2,
                           expected=c['description'], actual=value, critical=c.get('critical', False),
                           score=rating['rating'] / 2,
                           note='semantic judge: strict user-visible prose verified')
            if repaired:
                graded['original_evidence'] = rating['evidence']
                graded['evidence_repair'] = repair_mode
                repaired_count += 1
                repaired_items += sum(a != b for a, b in zip(original, evidence))
            graded['legacy_judge_score'] = rating['rating'] / 2 if legacy_ok else None
            result.append(graded)
        else:
            invalid += 1
            if eligible and isinstance(rating.get('evidence'), list) and any(
                isinstance(e, dict) and isinstance(e.get('path'), str)
                and not PROSE_PATH.fullmatch(e['path'].removeprefix('/actual'))
                for e in rating['evidence']
            ):
                scope_review += 1
            result.append(check(c['id'], c['group'], expected=c['description'], actual=rating,
                                critical=c.get('critical', False),
                                note='Judge evidence not strictly verified as user-visible prose; human review'))
    metadata.update(judge_original_invalid_evidence_count=judge.get('judge_invalid_evidence_count', 0),
                    judge_invalid_evidence_count=invalid,
                    judge_evidence_repaired_count=repaired_count,
                    judge_evidence_items=total_items, judge_original_invalid_items=original_invalid_items,
                    judge_repaired_items=repaired_items, judge_legacy_measured_criteria=legacy_measured,
                    judge_measured_criteria=len(result) - invalid, judge_pending_criteria=invalid,
                    judge_prose_scope_review_count=scope_review,
                    judge_status='review' if invalid else 'scored',
                    judge_evidence_contract='final_advice_prose_pointer.v5',
                    judge_evidence_issue_counts=evidence_issues)
    return result, metadata


def exact_quote_hints(actual, *, max_chars=1200, max_items=20):
    """Bounded copy aids from the exact, existing visible leaves only."""
    result, remaining = [], max_chars
    for path, value in visible_paths(actual).items():
        if len(result) >= max_items or remaining < 16:
            break
        chunks = [m.group().strip() for m in re.finditer(r'[^\n;.!?。！？]+[.!?。！？]?', value)]
        choices = [text for text in chunks if 12 <= len(text) <= 90 and text in value]
        if not choices:
            continue
        text = choices[0]
        cost = len(path) + len(text)
        if cost > remaining:
            continue
        result.append({'path': path, 'text': text})
        remaining -= cost
    return result


def semantic_checks(case, actual, criteria, *, enabled, model=None, guidance=None):
    # One existing common call; no retry, no duplicate input or external lookup.
    paths = visible_paths(actual)
    # No duplicated answer text; copy only an existing exact pointer.
    if enabled and paths:
        guidance = (guidance or '') + (
            '\nUse only the final_advice leaves listed below. For kind=quote, set text to an exact contiguous '
            'substring copied from that leaf and value_json=null. Prefer one short, distinctive clause; '
            'do not merge sentences, omit words, translate, paraphrase, or include quote delimiters. '
            'If a claim has no exact visible support, do not manufacture evidence. Pointers: ' + ', '.join(paths)
        )
    if enabled:
        guidance = (guidance or '') + ('\nDistinguish a returned catalog status (including active) from '
                                       'verified current operation/sale, individual eligibility, and actual payment. '
                                       'A caveat that current status is unverified is not a contradiction of a catalog record.')
    if enabled and paths:
        guidance = (guidance or '') + (
            '\nFor each criterion choose the evidence leaf first, then copy the shortest distinctive '
            'exact phrase from that leaf, rather than reconstructing the explanation from memory. '
            'For a short entire leaf you may use kind=value with its exact JSON string. '
            'Use separate items for separate leaves; never concatenate fragments. '
            'A structured comparison row is not prose evidence in this evaluation; score only the '
            'observed final answer text, while structural comparison coverage is evaluated separately.')
    if enabled and paths and isinstance(case.get('input'), dict):
        hints = exact_quote_hints(actual)
        if hints:
            case = {**case, 'input': {**case['input'], 'visible_quote_copy_aids': hints}}
            guidance = (guidance or '') + ('\nThe visible_quote_copy_aids in input are optional exact copy aids from actual; '
                                          'cite their actual path, never an input pointer. Choose other actual text when needed.')
    rows, metadata = common_semantic_checks(case, actual, criteria, enabled=enabled,
                                           model=model, guidance=guidance)
    return audit_semantic_rows(rows, metadata, actual, criteria)
