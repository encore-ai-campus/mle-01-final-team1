"""Conservative explicit limit extraction. Never infer limits from arbitrary numbers."""
import re
from agent.consultation_context import MONEY, parse_money


def explicit_limits(note, kind):
    if not isinstance(note,str) or len(note)>24000:return {}
    compact=re.sub(r'\s+','',note)
    patterns={}
    if kind=='savings':
        patterns['monthly_limit_krw']=[rf'월(?:납입|납입금액|적립|저축|불입)(?:최대)?(?:한도|상한)[:：은는]?\s*(?P<v>{MONEY})(?:이하|까지)?',rf'월(?:납입|적립|저축|불입)?최대\s*(?P<v>{MONEY})',rf'월\s*(?:{MONEY})\s*(?:이상)?[~～∼-]\s*(?P<v>{MONEY})',rf'월(?:납입|적립|저축|불입)(?:금액)?[:：은는]?\s*(?P<v>{MONEY})\s*(?:이하|까지)']
        patterns['monthly_limit_krw'].extend([
            rf'월가입(?:금액)?한도[:：은는]?(?:최대)?(?P<v>{MONEY})',
            rf'가입(?:금액)?한도[:：은는]?월(?:최대)?(?P<v>{MONEY})',
        ])
    elif kind=='deposit':
        patterns['principal_limit_krw']=[rf'(?:최대가입금액|최대예치금액|예치한도|가입한도)[:：은는]?\s*(?P<v>{MONEY})(?:이하|까지)?']
    result={}
    for field,ps in patterns.items():
        found={parse_money(m['v']) for p in ps for m in re.finditer(p,compact)}-{None}
        if len(found)==1 and next(iter(found))>0:result[field]=next(iter(found))
    return result
