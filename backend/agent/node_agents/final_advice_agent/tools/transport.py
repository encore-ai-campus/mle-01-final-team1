"""Sanitized provider diagnostics and deterministic transport degradation."""
from __future__ import annotations

from urllib.error import HTTPError, URLError


def transport_details(exc, phase):
    # Never log str(exc), URL, headers, request or response body. Even provider
    # error messages may contain secrets or private consultation text.
    root = exc.reason if isinstance(exc, URLError) and isinstance(exc.reason, BaseException) else exc
    result = {'phase': phase, 'error_type': type(exc).__name__, 'cause_type': type(root).__name__}
    errno = getattr(root, 'errno', None)
    if type(errno) is int:
        result['errno'] = errno
    if isinstance(exc, HTTPError) and type(exc.code) is int:
        result['http_status'] = exc.code
    return result


def can_degrade(exc):
    if str(exc) == 'OPENAI_TRANSPORT_ERROR':
        return True
    status = (getattr(exc, 'details', None) or {}).get('http_status')
    # Only transient server/timeout HTTP failures. Auth, configuration,
    # quota and malformed model output retain their existing failure behavior.
    return type(status) is int and (status == 408 or 500 <= status <= 599)
