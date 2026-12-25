"""Redact sensitive identifiers before consultation tracing and processing."""

import re
from unicodedata import normalize

from agent.nodes.output_guard import _SENSITIVE_OUTPUT
from agent.nodes.nemo_guard import _EMAIL_ADDRESS

_MASK = "[민감정보 삭제]"
_PHONE = re.compile(r"(?<!\d)01[016789][ -]?\d{3,4}[ -]?\d{4}(?!\d)")
_CARD = re.compile(r"(?<!\d)(?:\d{4}[ -]){3}\d{4}(?!\d)|(?<!\d)\d{16}(?!\d)")
_ACCOUNT_VALUE = re.compile(r"(?<!\d)(?:\d[ -]?){8,20}(?!\d)")
_ACCOUNT_KEY = re.compile(r"계좌\s*번호|account[_ -]?(?:number|no)", re.IGNORECASE)


def mask_sensitive_input(text: str) -> str:
    text = normalize("NFKC", text)
    text = _SENSITIVE_OUTPUT.sub(_MASK, text)
    text = _EMAIL_ADDRESS.sub(_MASK, text)
    text = _PHONE.sub(_MASK, text)
    return _CARD.sub(_MASK, text)


def mask_consultation_request(body):
    answers = {}
    for question_id, fields in body.answers.items():
        if mask_sensitive_input(question_id) != question_id:
            raise ValueError("Sensitive question identifier")
        answers[question_id] = {}
        for field, value in fields.items():
            if mask_sensitive_input(field) != field:
                raise ValueError("Sensitive field identifier")
            if _ACCOUNT_KEY.search(field) and isinstance(value, (str, int)) and not isinstance(value, bool):
                value = _ACCOUNT_VALUE.sub(_MASK, str(value))
            elif isinstance(value, str):
                value = mask_sensitive_input(value)
            answers[question_id][field] = value
    return body.model_copy(update={"message": mask_sensitive_input(body.message), "answers": answers})
