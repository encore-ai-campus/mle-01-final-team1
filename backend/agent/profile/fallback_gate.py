"""Conservative request grammar for skipping supplemental extraction.

Only full utterances match. Unknown words and extra clauses retain fallback.
Patterns describe request syntax, never evaluation sentences or identifiers.
"""
import re
from typing import Literal

from agent.consultation.clarification import SYNTHETIC
from agent.profile.extraction_contracts import ExtractionResult


SkipReason = Literal["greeting", "history_request", "recommendation_request", "profile_query", "financial_explanation",
                     "structured_reply"]

_END = r"[.!?。！？]*"
_PLEASE = r"(?:좀\s*)?"
_SHOW = r"(?:알려\s*줘|알려\s*주세요|보여\s*줘|보여\s*주세요|조회해\s*줘|조회해\s*주세요)"
_PRODUCT = r"(?:적금|예금|저축|대출|금융\s*상품|상품)"
_PAST = r"(?:(?:예전(?:에)?|이전(?:에)?|지난번(?:에)?|과거(?:에)?)\s*)?"
_TERM = r"(?:적금|예금|대출|단리|복리|금리|우대\s*금리|세후\s*이자)"
_PATTERNS: tuple[tuple[SkipReason, re.Pattern[str]], ...] = (
    ('financial_explanation', re.compile(
        _TERM + r'(?:(?:과|와|이랑|랑)\s*' + _TERM + r')?\s*'
        r'(?:(?:의\s*)?(?:뜻|개념|차이)(?:는|를|을|가)?\s*|(?:이|가|은|는)\s*)?'
        r'(?:뭐야|뭔가요|무엇인가요|설명해\s*줘|설명해\s*주세요|알려\s*줘|알려\s*주세요)' + _END)),
    ("greeting", re.compile(r"(?:안녕(?:하세요|하십니까)?|반갑습니다|감사합니다|고마워요)" + _END)),
    ("history_request", re.compile(
        _PAST + r"(?:(?:검토한|추천한|진행한)\s*)?"
        r"(?:" + _PRODUCT + r"\s*)?(?:상담\s*내용|추천\s*내역|추천\s*결과|추천|상담\s*기록)"
        r"(?:을|를)?\s*" + _PLEASE + r"(?:" + _SHOW + r"|참고해\s*줘|참고해\s*주세요)" + _END)),
    ("history_request", re.compile(
        r"(?:(?:기존|이전|진행\s*중인|지금\s*진행\s*중인)\s*)?"
        r"(?:" + _PRODUCT + r"\s*)?상담(?:을)?\s*"
        r"(?:이어서|계속)\s*(?:검토해\s*줘|검토해\s*주세요|진행해\s*줘|진행해\s*주세요|할게요|하고\s*싶어요)" + _END)),
    ("recommendation_request", re.compile(
        _PRODUCT + r"(?:을|를)?\s*" + _PLEASE + r"추천(?:해\s*줘|해\s*주세요|해줘요|\s*부탁해요|\s*부탁드립니다)" + _END)),
    ("profile_query", re.compile(
        r"(?:(?:내|제|저의|저장된)\s*)?(?:프로필(?:\s*정보)?|저장된\s*정보)"
        r"(?:을|를)?\s*" + _PLEASE + _SHOW + _END)),
)


def fallback_skip_reason(user_text: str, extraction: ExtractionResult) -> SkipReason | None:
    """Return a fixed, non-sensitive reason, or None to retain fallback.

    A rule candidate never proves completeness: another value or field may
    need supplementation. Failure, partial results and unresolved income
    always retain the original safety handling.
    """
    if (
        extraction.get("status") != "completed"
        or extraction.get("information")
        or extraction.get("unresolved_candidates")
    ):
        return None
    if not isinstance(user_text, str) or len(user_text) > 256:
        return None
    # The form values travel separately as validated answers. Any extra
    # user wording still needs normal extraction and conflict handling.
    if user_text.strip() in SYNTHETIC:
        return "structured_reply"
    for reason, pattern in _PATTERNS:
        if pattern.fullmatch(user_text.strip()):
            return reason
    return None
