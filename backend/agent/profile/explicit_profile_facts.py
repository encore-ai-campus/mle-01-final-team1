"""Explicit household/capacity evidence. Never infers a household from cohabitation."""
import re

from agent.profile.natural_language_facts import KOREAN_NUMBERS, KOREAN_NUMBER, clause


_COUNT = rf'(?:[0-9]{{1,2}}|{KOREAN_NUMBER})'
_INCLUSION = r'(?:본인|저|나|자신)(?:을|를)?\s*포함(?:하여|해서|해|한)?'
_HOUSEHOLD_COUNT = re.compile(
    rf'가구(?:원(?:\s*수)?|\s*인원)?\s*(?:은|는|이|가|:)?\s*'
    rf'(?P<quote>{_INCLUSION}\s*(?P<n>{_COUNT})\s*(?:명|인))'
)
_EXCLUSIVE_COUPLE = re.compile(
    r'(?P<quote>(?:본인|저|나)(?:과|와)\s*(?:배우자|남편|아내)만\s*'
    r'(?:같은|동일한)\s*가구)'
    r'(?=$|[.!?\s]|를\s*(?:이루|구성)|입니다|예요|이에요|이고|이며)'
)
_UNCERTAIN_TAIL = re.compile(
    r'\s*(?:정도|쯤|가량|내외|안팎|이상|이하|초과|미만|사이|에서|부터|이나|또는|혹은|씩|[~～\-–—])'
)


def parse_household_count(value):
    if type(value) is int:
        count=value
    elif isinstance(value,str):
        m=re.fullmatch(rf'(?P<n>{_COUNT})\s*(?:명|인)?',value.strip())
        if not m:
            raise ValueError('Not an exact household count')
        count=int(m['n']) if m['n'].isdigit() else KOREAN_NUMBERS[m['n']]
    else:
        raise ValueError('Invalid household count type')
    if not 1<=count<=99:
        raise ValueError('Unsupported household count')
    return count


def extract_explicit_households(text):
    result=[]
    for pattern in (_HOUSEHOLD_COUNT,_EXCLUSIVE_COUPLE):
        for m in pattern.finditer(text):
            window=clause(text,m.start(),m.end())
            # A scheme-specific assessment unit is not a global household fact.
            # Resident-registration self reports remain supported; do not invent
            # a policy's membership definition from the same numeric expression.
            if re.search(r'(?:정책|사업|제도)(?:상|에서|별|의)|(?:청약|지원금|장학금)\s*(?:산정\s*)?기준',window):
                continue
            if re.search(r'확실하지|정확하지|모르겠|모릅|미정|추정|대략|대충|아마|(?<![가-힣])약\s|포함됐는지|가구인지',window):
                continue
            if re.search(r'(?:본인|저|나)(?:을|를|은|는|이|가)?\s*(?:제외|미포함)',window):
                continue
            if _UNCERTAIN_TAIL.match(text[m.end():]):
                continue
            try:
                count=parse_household_count(m['n']) if 'n' in m.re.groupindex else 2
            except ValueError:
                continue
            result.append({'field':'basic_profile.household_size','raw_value':count,'quote':m['quote']})
    return result


# This is a candidate for the proposition "employed", not an assertion that it is
# true. The unchanged classifier/resolver must label and reject the negation.
NEGATED_EMPLOYMENT = re.compile(
    r'(?<![가-힣])직장인(?:이)?\s*(?:아닙니다|아니에요|아니고|아니며|아니다)'
)
