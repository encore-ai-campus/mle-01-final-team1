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
