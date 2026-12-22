"""Model selection for notebooks and the setup CLI, preserving frozen catalogs."""
from .primary_data import read_json


def active_models(root, models):
    path = root / 'configs/active_models.json'
    if not path.exists():
        return models
    keys = read_json(path)
    selected = [model for model in models if model['key'] in keys]
    if not isinstance(keys, list) or not selected or len(selected) != len(keys):
        raise ValueError('Check configs/active_models.json for unknown or duplicate model keys')
    return selected


def select_active_models(workflow):
    # Rebind the runtime list only. experiment['models'] retains the original catalog.
    models = active_models(workflow.root, workflow.models)
    if len(models) < workflow.cfg['top_k']:
        raise ValueError('Fewer active models than top_k')
    workflow.models = models
    workflow.model_map = {model['key']: model for model in models}
    return workflow
