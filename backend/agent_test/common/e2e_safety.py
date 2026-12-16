"""Fail closed until the server exposes a trusted isolation verification contract."""
from .options import NotSupported


def require_verified_test_server():
    # Neither a localhost URL nor an operator acknowledgement proves that
    # the API writes only to a synthetic user/consultation/memory database.
    # Keep the native E2E adapter intact, but do not invoke it in this revision.
    raise NotSupported('E2E blocked: trusted server-side test database isolation verification is not implemented in this baseline')
