"""Lexical facts only: classification and persistence authorization stay downstream."""
import re

from agent.consultation.context import _REGION


def _number_spellings():
    units = ('', '하나', '둘', '셋', '넷', '다섯', '여섯', '일곱', '여덟', '아홉')
    shortened = {1:'한', 2:'두', 3:'세', 4:'네'}
    tens = ('', '열', '스물', '서른', '마흔', '쉰', '예순', '일흔', '여든', '아흔')
    sino = ('', '일', '이', '삼', '사', '오', '육', '칠', '팔', '구')
    result = {'영':0, '공':0, '스무':20}
    for n in range(1, 121):
        if n < 100:
            t, u = divmod(n,10)
            result[tens[t] + units[u]] = n
            if u in shortened:
                result[tens[t] + shortened[u]] = n
        h, rest = divmod(n,100)
        t, u = divmod(rest,10)
        result[('백' if h else '') + ((sino[t] if t>1 else '')+'십' if t else '') + sino[u]] = n
    return result


KOREAN_NUMBERS = _number_spellings()
KOREAN_NUMBER = '(?:' + '|'.join(sorted(KOREAN_NUMBERS,key=len,reverse=True)) + ')'
NUMBER_CHARS = frozenset(''.join(KOREAN_NUMBERS))
_UNIT_AGE = re.compile(
    rf'(?<![가-힣\d])(?:만\s*)?(?P<n>{KOREAN_NUMBER})\s*(?:세|살)'
    r'(?=$|[\s.,!?]|입니다|이에요|예요|이고|이며|이야|이었|이라|이지만|로|은|을|과)'
)
_TOPIC_AGE = re.compile(
    rf'(?:나이(?:는|가|를|만)?|만으로)\s*(?P<n>{KOREAN_NUMBER})'
    r'(?=$|[\s.,!?]|입니다|이에요|예요|이고|이며|이야)'
)
_UNCERTAIN_AGE = re.compile(
    r'약|대략|대충|정도|쯤|즈음|무렵|안팎|이상|이하|초과|미만|사이|[~～\-–—]|부터|에서'
)


def parse_korean_age(value):
    """Parse a complete exact number, optionally followed by an age unit, 0..120."""
    if not isinstance(value,str):
        raise ValueError('Korean age must be a string')
    match=re.fullmatch(rf'(?:만\s*)?(?P<n>{KOREAN_NUMBER})\s*(?:세|살)?',value.strip())
    if not match:
        raise ValueError('Not an exact Korean age')
    return KOREAN_NUMBERS[match['n']]


def clause(text,start,end):
    """Conservative sentence window; do not infer exactness from truncated quotes."""
    left=max(text.rfind(p,0,start) for p in '.!?\n')+1
    ends=[text.find(p,end) for p in '.!?\n']
    right=min([x for x in ends if x>=0],default=len(text))
    return text[left:right]


def extract_korean_ages(text):
    found=[]
    for pattern in (_UNIT_AGE,_TOPIC_AGE):
        for m in pattern.finditer(text):
            if _UNCERTAIN_AGE.search(clause(text,m.start(),m.end())):
                continue
            if any(a < m.end() and m.start() < b for a,b,_ in found):
                continue
            found.append((m.start(),m.end(),KOREAN_NUMBERS[m['n']]))
    return [{'field':'age','raw_value':value,'quote':text[start:end]}
            for start,end,value in sorted(found)]


def unsafe_korean_age_boundary(text,quote,start,end):
    if not re.match(rf'(?:만\s*)?{KOREAN_NUMBER}',quote):
        return False
    if start and text[start-1] in NUMBER_CHARS:
        return True
    if quote.rstrip().endswith(('세','살')) or re.match(r'입니다|이에요|이고|이며|이야|이라|이었|이지만',text[end:]):
        return False
    # A grammatical subject particle is not a truncated number. Check the
    # combined lexeme first: 삼십 + 이 is still a valid longer number (32).
    if re.match(r'[이가](?=\s)',text[end:]):
        core=re.sub(r'^만\s*','',quote.strip())
        if core in KOREAN_NUMBERS and core+text[end] not in KOREAN_NUMBERS:
            return False
    return bool(end<len(text) and text[end] in NUMBER_CHARS)


JOB_SEEKING = re.compile(
    r'(?<![가-힣])(?:'
    r'취업\s*준비(?:를)?\s*하고\s*있(?:어요|습니다|다)|'
    r'취준생(?=입니다|이에요|이다|이고|이며)|'
    r'구직\s*(?:활동(?:을)?\s*)?(?:중(?:입니다|이에요|이다|이고|이며)?|하고\s*있(?:어요|습니다|다))'
    r')'
)
_NEW_RESIDENCE = re.compile(
    rf'(?<![가-힣])(?P<sido>(?:서울|부산|대구|인천|대전|울산|광주)시|{_REGION})(?:\s+(?P<sigungu>[가-힣]{{1,12}}[시군구]))?\s*'
    r'(?:에(?:서)?\s*(?:살고\s*있(?:어요|습니다)|살아요|살지\s*않(?:아요|습니다)|'
    r'거주\s*중(?:입니다|이에요)?|거주하고\s*있(?:어요|습니다))|'
    r'(?:으)?로\s*이사(?:했(?:어요|습니다|어)|왔(?:어요|습니다|어)|를\s*마쳤(?:어요|습니다)))'
)


def extract_current_residences(text):
    found=[]
    for m in _NEW_RESIDENCE.finditer(text):
        window=clause(text,m.start(),m.end())
        if re.search(r'가정|만약|희망|예정|계획|내년|다음|앞으로|싶(?:어|습)|다면|라면|했으면',window):
            continue
        left=max(text.rfind(p,0,m.start()) for p in '.!?\n')+1
        prefix=text[left:m.start()]
        if re.search(r'예전|과거|이전|지난|옛날|당시',prefix) and not re.search(r'현재|지금|이번',prefix):
            continue
        found.append(m)
    return found
