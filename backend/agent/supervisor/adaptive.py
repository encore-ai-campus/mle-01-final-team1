"""Compatibility path; the template-first controller is now the active supervisor."""
from .core.controller import TemplateSupervisor as AdaptiveSupervisor
# Keep the public constant for existing importers.
from .core.adaptive_support import GUIDED_FIELDS
