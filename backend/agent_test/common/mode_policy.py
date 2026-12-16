"""Shared CLI/menu resolution. Explicit fixture and live modes remain supported."""
from .schema import AGENTS


def resolve_mode(agent, mode):
    if agent not in AGENTS or mode not in {'auto', 'fixture', 'live'}:
        raise ValueError('invalid agent or evaluation mode')
    return ('fixture' if agent == 'profile_agent' else 'live') if mode == 'auto' else mode


def independent_agents():
    return [a for a in AGENTS if a != 'e2e']
