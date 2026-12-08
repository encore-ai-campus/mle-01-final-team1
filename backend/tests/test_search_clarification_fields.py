"""Search selector clarification: ask only for allowed, still-empty profile fields."""
from __future__ import annotations

import pytest

from agent.node_agents.search.engine import CLARIFICATION_FIELDS, _validate_decision


def _profile(**basic):
    return {'basic_profile': dict(basic), 'financial_profile': {}}


def _fields(domain):
    return sorted(CLARIFICATION_FIELDS[domain])


def test_known_field_is_dropped_instead_of_failing_the_selection():
    known, missing = _fields('policy')[1:3]  # [0] is birth_date, checked via age
    section, key = known.split('.')
    profile = _profile()
    profile.setdefault(section, {})[key] = 1
    decision = {'mode': 'needs_input', 'selected': [], 'needed_fields': [known, missing, missing]}
    mode, selected, needed, dropped = _validate_decision(decision, {}, 3, 'policy', profile)
    assert (mode, selected, needed, dropped) == ('needs_input', [], [missing], 0)


@pytest.mark.parametrize('needed', [[], ['not_a_profile_field']])
def test_needs_input_without_an_askable_field_is_invalid(needed):
    with pytest.raises(ValueError):
        _validate_decision({'mode': 'needs_input', 'selected': [], 'needed_fields': needed}, {}, 3, 'policy', _profile())
