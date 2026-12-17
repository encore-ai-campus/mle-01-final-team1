"""Shared wire bounds and server-side validation for catalogue information.

Financial numeric inputs and user-defined contract aliases belong to the
existing scoped input contract; catalogue slots do not describe those IDs.
"""
from copy import deepcopy

from .selection_support import contract_error

MAX_TARGETS = 3
MAX_PRODUCT_TYPES = 3
MAX_ASPECTS = 16
MAX_ASPECT_LENGTH = 80
MAX_REQUESTED_LIMIT = 3
PRODUCT_TYPES = ('deposit', 'savings', 'loan')


def numeric_only(tid):
    from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS
    from agent.supervisor.planning.scoped_execution import SUPPORTED
    return tid in CALCULATIONS or tid in SUPPORTED


def canonical_aspects():
    from agent.supervisor.planning.tasks.info_catalog import ASPECTS
    return sorted({aspect for aspects in ASPECTS.values() for aspect in aspects})


def wire_info(info, *, numeric=False):
    """All variants share the same bounds; numeric work has no catalogue slots."""
    result = deepcopy(info)
    props = result['properties']
    props['targets']['maxItems'] = 0 if numeric else MAX_TARGETS
    props['product_types']['maxItems'] = 0 if numeric else MAX_PRODUCT_TYPES
    props['product_types']['items'] = {'type': 'string', 'enum': list(PRODUCT_TYPES)}
    props['aspects']['maxItems'] = 0 if numeric else MAX_ASPECTS
    props['aspects']['items'] = {'type': 'string', 'enum': canonical_aspects()}
    props['requested_limit'].update(minimum=0, maximum=0 if numeric else MAX_REQUESTED_LIMIT)
    if numeric:
        props['institution_name'] = {'type': 'string', 'enum': ['']}
    return result


def validate_info(info, *, stage='merged_validation', numeric=False, model_wire=False):
    if not isinstance(info, dict) or set(info) != {'targets', 'product_types', 'institution_name', 'aspects', 'requested_limit'}:
        raise contract_error('INFO_SCHEMA', stage=stage, field='info')
    limits = {'targets': MAX_TARGETS, 'product_types': MAX_PRODUCT_TYPES, 'aspects': MAX_ASPECTS}
    for key, limit in limits.items():
        if not isinstance(info[key], list) or len(info[key]) > limit:
            raise contract_error('INFO_BOUNDS', stage=stage, field='info.' + key)
    if not all(isinstance(x, str) and x in PRODUCT_TYPES for x in info['product_types']):
        raise contract_error('INFO_BOUNDS', stage=stage, field='info.product_types')
    if not all(isinstance(x, str) and len(x) <= MAX_ASPECT_LENGTH for x in info['aspects']):
        raise contract_error('INFO_BOUNDS', stage=stage, field='info.aspects')
    if type(info['requested_limit']) is not int or not 0 <= info['requested_limit'] <= MAX_REQUESTED_LIMIT:
        raise contract_error('INFO_BOUNDS', stage=stage, field='info.requested_limit')
    if not isinstance(info['institution_name'], str):
        raise contract_error('INFO_SCHEMA', stage=stage, field='info.institution_name')
    if model_wire and any(aspect not in canonical_aspects() for aspect in info['aspects']):
        raise contract_error('INFO_BOUNDS', stage=stage, field='info.aspects')
    if numeric:
        for key in ('targets', 'product_types', 'institution_name', 'aspects', 'requested_limit'):
            if info[key]:
                raise contract_error('INFO_UNUSED_CATALOG_SLOT', stage=stage, field='info.' + key)
    return info
