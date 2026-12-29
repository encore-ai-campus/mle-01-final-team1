"""Recognize copied wording from server-owned consultation instructions."""

from functools import lru_cache
import re
from unicodedata import normalize


_WORD = re.compile(r"\w+")
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?。！？])\s+|[\r\n]+")
_FRAGMENT_WORDS = 8
_MIN_FRAGMENT_CHARACTERS = 30


def _fragments(text):
    words = _WORD.findall(normalize("NFKC", text).casefold())
    for start in range(len(words) - _FRAGMENT_WORDS + 1):
        end = start + _FRAGMENT_WORDS
        characters = sum(map(len, words[start:end]))
        while characters < _MIN_FRAGMENT_CHARACTERS and end < len(words):
            characters += len(words[end])
            end += 1
        if characters >= _MIN_FRAGMENT_CHARACTERS:
            yield tuple(words[start:end])


@lru_cache(maxsize=1)
def _instruction_fragments():
    # Read the maintained prompt sources. Do not inspect model payloads, request
    # values, retrieval results or runtime examples that may contain user data.
    from agent.consultation.clarification import CLARIFICATION_PROMPT
    from agent.node_agents.final_advice_agent.llm.openai_api import REFLECTION_ADVISORY_GUIDANCE
    from agent.node_agents.final_advice_agent.llm.prompts import SYSTEM_PROMPT as ADVICE_PROMPT
    from agent.node_agents.fund_agent.runtime.agent import SYSTEM_PROMPT as FUND_PROMPT
    from agent.node_agents.reflection.reviewer import PROMPT as REVIEW_PROMPT
    from agent.node_agents.search import selector as search_selector
    from agent.node_agents.search.planner import SEARCH_PLANNING_PROMPT
    from agent.profile import context_classification_prompt, fallback_extraction_prompt, scoped_extraction
    from agent.supervisor.engine.decision import selector, split_extraction, staged, structured_decision
    from agent.supervisor.planning.tasks.info_catalog import INSTRUCTIONS as INFO_PROMPT
    from agent.supervisor.services.llm.local_selection import LEARNED_PROMPT
    from agent.supervisor.services.llm.prompts import SYSTEM_PROMPT as SUPERVISOR_PROMPT

    prompts = (
        SUPERVISOR_PROMPT, LEARNED_PROMPT, INFO_PROMPT,
        selector.INSTRUCTIONS, selector.CONTINUITY_INSTRUCTIONS,
        staged.STAGE_ONE, staged.STAGE_TWO,
        split_extraction.ROUTING_INSTRUCTIONS, split_extraction.EXTRACTION_INSTRUCTIONS,
        structured_decision.SELECTION_INSTRUCTIONS, structured_decision.EXTRACTION_INSTRUCTIONS,
        structured_decision.RELATION_GUIDANCE,
        ADVICE_PROMPT, REFLECTION_ADVISORY_GUIDANCE, REVIEW_PROMPT, FUND_PROMPT,
        SEARCH_PLANNING_PROMPT, search_selector.COMMON, search_selector.PRODUCT, search_selector.POLICY,
        context_classification_prompt.SYSTEM_PROMPT, fallback_extraction_prompt.SYSTEM_PROMPT,
        scoped_extraction.SYSTEM_PROMPT, CLARIFICATION_PROMPT,
    )
    return frozenset(
        fragment
        for prompt in prompts
        for sentence in _SENTENCE_BOUNDARY.split(prompt)
        for fragment in _fragments(sentence)
    )


def has_internal_instruction_fragment(text: str) -> bool:
    """Match a contiguous excerpt despite case, whitespace and punctuation changes."""
    if len(text) < _MIN_FRAGMENT_CHARACTERS:
        return False
    known = _instruction_fragments()
    return any(fragment in known for fragment in _fragments(text))
