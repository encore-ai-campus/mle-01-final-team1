"""Pytest session policy for the backend suite.

Unit tests run offline. Tests marked ``postgres`` exercise the real PostgreSQL
schema (table reflection, transactions) and are skipped, not failed, when the
configured DB_HOST/DB_PORT is unreachable. Neo4j integration tests already skip
themselves without NEO4J_URI.
"""
from __future__ import annotations

import os
import socket

import pytest


def _reachable(host: str, port: str, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


@pytest.fixture(autouse=True)
def _disable_consultation_io_transport(monkeypatch):
    """Keep new cloud I/O offline in pytest without overriding existing flags.

    Dedicated tests inject their own fake SDK after this fixture. Existing
    Langfuse callbacks and explicit integration tests retain their own policy.
    """
    from services import consultation_io
    monkeypatch.setattr(consultation_io, '_client', lambda: None)


def pytest_configure(config):
    config.addinivalue_line("markers", "postgres: requires a reachable PostgreSQL configured by DB_* variables")


def pytest_collection_modifyitems(config, items):
    if not any("postgres" in item.keywords for item in items):
        return
    if _reachable(os.getenv("DB_HOST", ""), os.getenv("DB_PORT", "0")):
        return
    skip = pytest.mark.skip(reason="PostgreSQL integration test: DB_HOST/DB_PORT not reachable")
    for item in items:
        if "postgres" in item.keywords:
            item.add_marker(skip)
