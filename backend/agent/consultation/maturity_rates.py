"""Rate evidence shared by candidate calculations and named-product lookups."""
import re

from agent.consultation.reported_contracts import split_clauses

_RATE = re.compile(r'(?P<maximum>최[고대])금리|기본금리')
_PARTICLE = re.compile(r'^(?:기준으로|로는|로|를|는|가|은|이(?!자))')
_EXCLUDED = re.compile(r'^(?:말고|대신|아니|빼|제외|없이|미적용|(?:적용|계산|반영)?(?:하지(?:는|도)?(?:말|마|않)|안))')
_REQUEST = re.compile(r'^(?:기준|적용|가정|계산|세전|세후|만기|이자|비교|각각|모두|둘다|연?\d+(?:\.\d+)?%|$)')
_PAST = re.compile(r'^(?:가입했|가입한|적용받았|적용됐|적용했|받았|었|였)')


def maturity_rate_bases(texts):
    """Check each rate in its own clause, before the next rate mention."""
    hints = set()
    for text in texts:
        for clause in split_clauses(text):
            compact = re.sub(r'\s+', '', clause)
            if re.search(r'우대(?:없이|빼고|제외)', compact):
                hints.add('base_rate')
            matches = list(_RATE.finditer(compact))
            for index, match in enumerate(matches):
                end = matches[index + 1].start() if index + 1 < len(matches) else len(compact)
                suffix = compact[match.end():end]
                predicate = _PARTICLE.sub('', suffix)
                if _PAST.match(predicate):
                    continue
                if _EXCLUDED.match(predicate):
                    # Excluding the maximum never authorizes a preferential rate.
                    if match['maximum']:
                        hints.add('base_rate')
                    continue
                if (_REQUEST.match(predicate) or suffix.startswith(('로', '기준'))
                        or suffix in ('와', '과', '랑', '및', '또는', '도')):
                    hints.add('max_rate' if match['maximum'] else 'base_rate')
    return hints
