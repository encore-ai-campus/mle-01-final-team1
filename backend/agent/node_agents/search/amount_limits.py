"""Conservative explicit limit extraction. Never infer limits from arbitrary numbers."""
import re
from agent.consultation.context import MONEY, parse_money


def explicit_limits(note, kind):
    if not isinstance(note,str) or len(note)>24000:return {}
    compact=re.sub(r'\s+','',note)
    patterns={}
    if kind=='savings':
        patterns['monthly_limit_krw']=[rf'월(?:납입|납입금액|적립|저축|불입)(?:최대)?(?:한도|상한)[:：은는]?\s*(?P<v>{MONEY})(?:이하|까지)?',rf'월(?:납입|적립|저축|불입)?최대\s*(?P<v>{MONEY})',rf'월\s*(?:{MONEY})\s*(?:이상)?[~～∼-]\s*(?P<v>{MONEY})',rf'월(?:납입|적립|저축|불입)(?:금액)?[:：은는]?\s*(?P<v>{MONEY})\s*(?:이하|까지)']
        patterns['monthly_limit_krw'].extend([
            rf'월가입(?:금액)?한도[:：은는]?(?:최대)?(?P<v>{MONEY})',
            rf'가입(?:금액)?한도[:：은는]?월(?:최대)?(?P<v>{MONEY})',
            # "월 적립한도: 1천원 이상 월 300만원 이하" → 상한 300만원
            rf'(?:납입|적립|저축|불입|가입)(?:금액)?한도[:：은는]?월?{MONEY}이상월?(?P<v>{MONEY})(?:이하|까지)',
        ])
    elif kind=='deposit':
        patterns['principal_limit_krw']=[rf'(?:최대가입금액|최대예치금액|예치한도|가입한도)[:：은는]?\s*(?P<v>{MONEY})(?:이하|까지)?']
    result={}
    for field,ps in patterns.items():
        # "N원 이상"은 하한이지 한도가 아니다.
        found={parse_money(m['v']) for p in ps for m in re.finditer(p,compact)
               if not compact.startswith('이상',m.end('v'))}-{None}
        if len(found)==1 and next(iter(found))>0:result[field]=next(iter(found))
    return result
