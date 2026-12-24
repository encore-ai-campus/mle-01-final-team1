"""Admission rules for numeric changes to a previously confirmed consultation."""
import re

from agent.consultation.amounts import parse_money, parse_months
from agent.consultation.context import checked_answer

_BOUNDARY = re.compile(r'(?<!\d)[,.]|[,.](?!\d)|[!?;。\n]')
_OTHER_OWNER = re.compile(r'친구|부모|어머니|아버지|동생|누나|형은|언니|배우자|남편|아내|타인')
_SELF = re.compile(r'(?:^|\s)(?:나는|저는|내가|제가|내\s|제\s)')
_NON_SAVING = re.compile(r'월세|관리비|생활비|지출|월급|급여|연봉|소득|수입|상환액|보험료|용돈')
_OTHER_TIME = re.compile(r'퇴직|은퇴|재직|근속|거주|경력|근무|나이|가입한\s*지|납입한\s*지')
_DENIED = re.compile(r'\s*(?:씩)?\s*(?:은|는|이|가|을|를)?\s*(?:아니|아닌|안\s*넣|넣지\s*않|납입하지\s*않)')
_OPINION = re.compile(r'많이?\s*넣는\s*편|적은\s*편|많은\s*편|적당한가|평균|보통\s*얼마')


def unrelated_number(text, start, end, *, duration):
    """Inspect only the number's own clause, before any '씩' or single-field shortcut."""
    left = _BOUNDARY.split(text[:start])[-1]
    right = _BOUNDARY.split(text[end:], maxsplit=1)[0]
    subject = _SELF.split(left)[-1]
    if _OTHER_OWNER.search(subject) or _DENIED.match(right) or _OPINION.search(right):
        return True
    if duration:
        return bool(_OTHER_TIME.search(subject) and not re.search(r'(?:저축|가입|적금|예금)\s*기간', subject))
    # A later explicit monthly savings label can introduce a different amount.
    labels = list(re.finditer(r'매달|매월|납입액|저축액|(?<![가-힣])월(?=\s*\d|\s*$)', subject))
    return bool(_NON_SAVING.search(subject[labels[-1].end():] if labels else subject))


def confirmed_change(field, value, quote, text, turn):
    """Only exact current-turn evidence may become a user report."""
    parser = parse_money if field.endswith('_krw') else parse_months
    if not quote or quote not in text or type(value) is not int or parser(quote) != value:
        return None
    try:
        if checked_answer(field, value) != value:
            return None
    except (TypeError, ValueError, KeyError):
        return None
    return {'value': value, 'quote': quote, 'source': 'user_reported', 'source_turn_id': turn}
