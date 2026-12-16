"""Synthetic Profile/Memory ports. Input fixtures only; never import Profile Agent."""
from copy import deepcopy


class MockPreparation:
    def __init__(self, input_fixture):
        self.responses = deepcopy(input_fixture.get('profile_prepare_fixtures', []))
        self.unsupported = []

    def __call__(self, payload):
        for item in self.responses:
            if item.get('request') == payload:
                return deepcopy(item['response'])
        # Inspect existing synthetic snapshot only. No NLP, guesses, DB calls,
        # extraction from gold, or fake persisted changes.
        current = payload.get('current_profile') or {}
        status = {}
        for path in payload.get('required_fields', []):
            domain, field = path.split('.', 1)
            values = current.get(domain, {})
            status[path] = 'not_loaded' if field not in values else 'missing' if values[field] is None else 'available'
        if payload.get('change_requested') or not payload.get('is_temporary', True):
            self.unsupported.append('change_preparation_requires_input_fixture')
        # The isolated port cannot establish extraction capability. Mark all
        # non-fixture preparation calls, allowing diagnostics but not official scores.
        self.unsupported.append('profile_prepare_default_snapshot_only')
        result = {'profile': {'basic_profile': {}, 'financial_profile': {}},
                  'missing_info': [p for p, s in status.items() if s == 'missing'],
                  'changes': []}
        if status:
            result['field_status'] = status
        return result
