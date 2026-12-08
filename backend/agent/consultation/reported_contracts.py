"""Conservative literal state and sentence boundaries shared by intake and registration.
Uncertain or competing state claims remain with the ordinary planner; no DB write.
"""
from __future__ import annotations
import re

# Commas and decimal dots between digits are not clause separators.
_CLAUSE = re.compile(r'(?<!\d)[,.]|[,.](?!\d)|[!?;。！？\n]|(?:그리고|또한)\s+')
_ACTUAL = re.compile(r'가입\s*(?:했|해\s*있|해\s*둔|해서|되어|돼|중|한\s*상태)|(?:지금|현재|기존에?)\s*가입한|납입\s*(?:중|하고\s*있)|납입해\s*(?:서|왔|오)|째\s*(?:납입|넣|붓)|'
                     r'납입\s*했(?!었|던|다면|을)|(?:넣|부|납입한|가입한)\s*(?:은\s*)?지\s*\d|(?:넣어|부어)\s*(?:서|왔)|(?:개월|년)\s*(?:째\s*)?납입(?!\s*(?:할|하려|예정|가능|하면))|들고\s*있|넣고\s*있|붓고\s*있|받(?:았|고\s*있)|수령\s*(?:했|중)|수혜\s*중|이용\s*중|상환\s*중|예치\s*중')
_CURRENT = {
    'savings': r'가입\s*중|가입해\s*있|가입되어\s*있|가입돼\s*있|납입\s*중|납입하고\s*있|넣고\s*있|붓고\s*있|유지\s*중|들고\s*있',
    'deposit': r'가입\s*중|가입해\s*있|가입되어\s*있|가입돼\s*있|예치\s*중|유지\s*중',
    'loan': r'이용\s*중|상환\s*중|상환하고\s*있|갚고\s*있',
    'policy': r'받고\s*있|수혜\s*중|수령\s*중',
}
# Do not mistake an intention to KEEP a current contract for past closure.
_NEGATED = re.compile(r'(?:(?:가입|납입|수령|수혜|상환|이용|예치|유지)\s*(?:중|상태)(?:이|인|은|는|도)?\s*(?:아니|아닙|아닌|아닐|아님|아냐|않)|(?:가입|납입|수령|수혜|이용|예치|유지|받|들고\s*있)\s*(?:하지\s*않|하지\s*못|지\s*않|지\s*못|안\s*했|못\s*했)|(?<![가-힣])(?:안|못)\s*(?:가입|납입|수령|받|이용)|미가입|미수령|미납입|가입\s*사실\s*(?:없|무)|가입한\s*(?:적|사실)(?:이|은|도)?\s*없|가입하지\s*않|가입\s*(?:이|을)?\s*안\s*했|(?:해지|탈퇴|상환|수혜|수령|계약|가입|만기)\s*(?:가|이|를|을)?\s*(?:완료|종료|끝났|끝낸)|해지\s*(?:했|했었|했어요|했습니다|한\s*상태|되어|됐|되었)|(?:더\s*이상|지금은|현재는)\s*(?:받|납입|가입|이용|예치|유지)[가-힣\s]{0,16}(?:않|안\s*해|없|그만)|(?:과거|예전|이전)(?:에|에는|엔)?\s*[가-힣A-Za-z0-9 ·()\-]{0,40}(?:가입|받았|납입)[가-힣\s]{0,10}(?:었|했)|(?:가입|납입|수령)[가-힣\s]{0,10}(?:했었|했었습|했던))')
# Positive surface prefixes followed by a negative or past suffix are not active.
_INACTIVE_SUFFIX = re.compile(r'(?:가입|납입|수령|수혜|상환|예치|유지|이용|받고|넣고|붓고|들고|갚고)[가-힣\s]{0,12}(?:있|계속하)(?:지는|지도|지|었던|었지만|었으나|었는데)\s*(?:않|못|아니|안|지금|현재|$)|(?:가입해|가입되어|가입돼|납입하고|받고|넣고|붓고|들고|갚고)\s*있었(?:지만|는데|어요|습니다|다)|(?:이미|현재|지금|전부)\s*(?:해지|탈퇴|완납|종료|만기)(?:됐|되었|했|된|인|상태)|(?:만기|해지|상환|수혜|지원)\s*(?:가|이|을|를)?\s*(?:지났|끝났|끝남|끝나|종료됐|종료되었)')
_AMBIGUOUS = re.compile(r'만약|가정(?:하면|이라면|으로)|예를\s*들|가입했다면|가입했을\s*(?:때|경우)|받았다면|받았을\s*경우|(?:친구|부모님|가족|동생|형제|남편|아내|지인|동료|다른\s*사람)(?:이|가|은|는|의)\s*|정정|가입\s*여부|가입했는지|가입했나요|받았는지')


def split_clauses(text):
    return [c.strip() for c in _CLAUSE.split(text) if c.strip()]


def state_blocked(text):
    """Fail closed on contradictory, negated, closed or hypothetical descriptions."""
    return not isinstance(text,str) or bool(_NEGATED.search(text) or _INACTIVE_SUFFIX.search(text) or _AMBIGUOUS.search(text))


def has_existing_statement(text):
    return not state_blocked(text) and bool(_ACTUAL.search(text))


def current_status_quote(kind,text):
    if state_blocked(text) or kind not in _CURRENT: return None
    m=re.search(_CURRENT[kind],text)
    return m.group() if m else None


_NEW_SCOPE = re.compile(r'(?:신규|새로운|새)\s*(?:\d{1,3}\s*(?:년|개월)\s*(?:짜리|만기)?\s*)?(?:적금|예금|대출)|(?:추가로|별도로|앞으로|지금부터)\s*')

# Sentence ends; a decimal point (4.2%) is not one.
_SENTENCE = re.compile(r'(?:(?<=[!?。\n])|(?<=\.)(?!\d))\s*|(?<=요)\s+(?=[가-힣A-Za-z])')
_CONTRACT_CUE = re.compile(r'계약|만기|약정|짜리|금리|이율|납입|원금|가입|넣|붓')


def existing_contract_text(text):
    """Do not infer existing terms from a proposed new contract or future horizon.

    Each sentence is read up to its first new-scope marker. Sentences before the
    first new scope are the existing statement; a later sentence joins it only
    when it has no new scope at all and describes contract terms (the existing
    contract restated after the new request). An existing statement is required.
    """
    if not isinstance(text,str):return ''
    if not _NEW_SCOPE.search(text):return text
    kept=[];seen_new=False
    for sentence in (s for s in _SENTENCE.split(text) if s and s.strip()):
        boundary=_NEW_SCOPE.search(sentence)
        if boundary:
            if not seen_new:kept.append(sentence[:boundary.start()])
            seen_new=True
        elif not seen_new or _CONTRACT_CUE.search(sentence):kept.append(sentence)
    old=' '.join(x.strip() for x in kept if x.strip())
    return old if _ACTUAL.search(old) else ''
