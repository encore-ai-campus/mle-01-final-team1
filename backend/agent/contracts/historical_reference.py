"""Bounded relative recommendation references shared by both ends of the port.

The exact source reference is never rewritten in Selection or Profile payload.
Only the interpretation of a fully matched reference is shared. A generic
category cannot authorize an arbitrary named, dated, excluded, or ordinal target.
"""
import re

# These are the existing relative categories, not a second template classifier.
# Category-to-domain mapping stays in continuity.historical.CATEGORIES.
_RELATIVE = r'(?:지난번|저번|이전에|전에|예전에|최근에|과거에)'
_ADVICE = r'(?:추천해준|추천받은|추천했던|추천한|안내한|알려준)'
_LOOKUP = r'(?:다시)?(?:알려줘|알려주세요|알려줄래|보여줘|보여주세요|확인해줘|확인해주세요|확인해줄래)'
_PUBLIC_ASPECT = (r'(?:이름|상품명|정책명|금리|이율|가입조건|가입자격|가입대상|중도해지조건|'
                  r'중도상환조건|상환방식|판매조건|신청기간|신청방법|지원내용|지원금액|자격조건|중복수혜조건)')


def _match(text, categories, *, lookup_only=False):
    # Exact full grammar; do not match the first part of a compound request.
    cat = '(' + '|'.join(re.escape(k) for k in sorted(categories, key=len, reverse=True)) + ')'
    # Require an explicit recommendation verb for the expanded syntax. Preserve
    # the older exact grammar separately in historical.latest_strategy.
    prefix = _RELATIVE + _ADVICE + cat
    aspect = _PUBLIC_ASPECT + r'(?:(?:와|과|및)' + _PUBLIC_ASPECT + r')*'
    if lookup_only:
        suffix = r'(?:(?:을|를|은|는)?' + _LOOKUP + r'|(?:의)?' + aspect + r'(?:을|를|은|는)?' + _LOOKUP + r')'
    else:
        # Span extraction can stop at a particle or before the request verb.
        suffix = (r'(?:(?:의|을|를|은|는)|(?:을|를|은|는)?' + _LOOKUP +
                  r'|(?:의)?' + aspect + r'(?:을|를|은|는)?(?:' + _LOOKUP + r')?)')
    return re.fullmatch(prefix + suffix, text.rstrip('?!.,。'))


def relative_lookup_category(text, categories, *, lookup_only=False):
    """Return the registered category key only for a complete bounded grammar."""
    m = _match(text, categories, lookup_only=lookup_only)
    return m.group(1) if m else ''


import unicodedata


CATEGORY_LABELS = {
    "\uc801\uae08": "savings",
    "\uc608\uae08": "deposit",
    "\uc804\uc138\uc790\uae08\ub300\ucd9c": "loan",
    "\uc804\uc138\ub300\ucd9c": "loan",
    "\ub300\ucd9c": "loan",
    "\uccad\ub144\uc815\ucc45": "youth_policy",
    "\uc815\ucc45": "youth_policy",
}


def normalize_reference(value):
    if not isinstance(value, str):
        return ""

    return "".join(
        unicodedata.normalize("NFKC", value).split()
    ).casefold()


def latest_recommendation_strategy(reference):
    """Shared conservative historical recommendation strategy."""

    text = normalize_reference(reference)

    if not text:
        return {}

    if re.search(
        r"\ub9d0\uace0|\uc544\ub2c8\ub77c|\uc81c\uc678|\ucde8\uc18c|\uc815\uc815|\uae30\uc5b5\ud558\uc9c0|\uae30\uc5b5\uc4f0\uc9c0|\uae30\uc5b5\uc0ac\uc6a9\uae08\uc9c0",
        text,
    ):
        return {}

    if re.search(
        r"(?:\uccab|\ub450|\uc138|\ub124|[0-9]+)\s*(?:\ubc88\s*\uc9f8|\ubc88\uc9f8|\ubc88\b)",
        text,
    ):
        return {}

    categories = "(" + "|".join(
        re.escape(key)
        for key in sorted(
            CATEGORY_LABELS,
            key=len,
            reverse=True,
        )
    ) + ")"

    match = re.fullmatch(
        r"(?:\uc9c0\ub09c\ubc88\uc5d0?|\uc800\ubc88\uc5d0?|\uc774\uc804\uc5d0?|\uc804\uc5d0|\uc608\uc804\uc5d0|\ucd5c\uadfc\uc5d0?|\uacfc\uac70\uc5d0)"
        r"(?:\ucd94\ucc9c\ud574\uc900|\ucd94\ucc9c\ud588\ub358|\ucd94\ucc9c\ud55c|\uc548\ub0b4\ud55c|\ucd94\ucc9c\ubc1b\uc740|\ucd94\ucc9c\ubc1b\uc558\ub358|\uc54c\ub824\uc900)?"
        + categories
        + r"(?:\uc0c1\ud488)?(?:\uc774|\uc740|\ub294|\uc744|\ub97c)?"
        r"(?:\uc54c\ub824\uc918|\ub2e4\uc2dc\uc54c\ub824\uc918|\uacfc\ube44\uad50|\uc640\ube44\uad50|\uacfc\ube44\uad50\ud574\uc918|\uc640\ube44\uad50\ud574\uc918|\ubb50\uc600\uc9c0|\ubb50\uc600\uc5b4|\ubb50\uc600\ub098\uc694)?[?!.]*",
        text,
    )

    category = (
        match.group(1)
        if match
        else relative_lookup_category(
            text,
            CATEGORY_LABELS,
        )
    )

    if not category:
        return {}

    return {
        "kind": "latest_recommendation",
        "recommendation_category": CATEGORY_LABELS[category],
        "memory_types": ["recommendation"],
        "latest": True,
    }
