import errno
import io
import json
import subprocess
from urllib.error import HTTPError, URLError

import pytest

from scripts import neo4j_ingest as ingest


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("NEO4J_URI", "http://127.0.0.1:7474")
    monkeypatch.setenv("NEO4J_DATABASE", "neo4j")
    return ingest.QueryAPI(None)


def test_retry_same_batch_and_keep_last_confirmed_bookmark(api, monkeypatch, capsys):
    calls = []
    pauses = []
    api.bookmarks = ["previous"]

    def open_query(request, timeout):
        calls.append(json.loads(request.data))
        if len(calls) == 1:
            raise HTTPError(request.full_url, 503, "", {}, None)
        if len(calls) == 2:
            return io.BytesIO(b'{"errors":[{"code":"Neo.TransientError.Transaction.DeadlockDetected"}]}')
        return io.BytesIO(b'{"data":{"values":[[1]]},"bookmarks":["confirmed"]}')

    monkeypatch.setattr(ingest, "urlopen", open_query)
    monkeypatch.setattr("time.sleep", pauses.append)
    assert ingest.query_with_retry(api, "MERGE ...", {"rows": [{"id": "1"}]},
                                   max_retries=3, label="products rows 1-1") == ([[1]], {})
    assert calls == [calls[0]] * 3
    assert calls[0]["bookmarks"] == ["previous"]
    assert api.bookmarks == ["confirmed"]
    assert pauses == [1, 2]
    assert "products rows 1-1" in capsys.readouterr().err


@pytest.mark.parametrize("status", [401, 403, 400])
def test_http_client_errors_fail_without_retry(api, monkeypatch, status):
    def open_query(request, timeout):
        raise HTTPError(request.full_url, status, "", {}, None)

    monkeypatch.setattr(ingest, "urlopen", open_query)
    monkeypatch.setattr("time.sleep", lambda _: pytest.fail("client error retried"))
    with pytest.raises(RuntimeError, match=f"HTTP {status}"):
        ingest.query_with_retry(api, "RETURN 1", max_retries=3, label="verification")


def test_batch_exhaustion_stops_later_batches_and_can_replay(api, monkeypatch):
    schema = [["UNIQUENESS", [label], [field]] for label, field in ingest.KEYS.items()]
    calls = []
    committed = set()
    failing = True

    def open_query(request, timeout):
        payload = json.loads(request.data)
        if payload["statement"].startswith("SHOW CONSTRAINTS"):
            return io.BytesIO(json.dumps({"data": {"values": schema}}).encode())
        row = payload["parameters"]["rows"][0]["id"]
        calls.append(row)
        before = len(committed)
        committed.add(row)
        if failing and row == "2":
            # The server committed, but its reply never made it back.
            raise URLError(ConnectionResetError(errno.ECONNRESET, "response lost"))
        return io.BytesIO(json.dumps({"data": {"values": [[1]]},
                                     "counters": {"nodesCreated": len(committed) - before}}).encode())

    monkeypatch.setattr(ingest, "urlopen", open_query)
    monkeypatch.setattr("time.sleep", lambda _: None)
    data = ingest.ImportData([{"id": "1"}, {"id": "2"}, {"id": "3"}], [], [], {}, {}, [])
    with pytest.raises(RuntimeError, match=r"institutions rows 2-2 of 3.*2 attempts"):
        ingest.run(api, data, 1, max_retries=1)
    assert calls == ["1", "2", "2"]
    failing = False
    assert ingest.run(api, data, 1, max_retries=1)["nodesCreated"] == 1
    assert committed == {"1", "2", "3"}


@pytest.mark.parametrize(("returncode", "status", "retryable"), [(22, 429, True), (22, 401, False), (28, 202, True)])
def test_windows_curl_classifies_http_and_timeout(monkeypatch, returncode, status, retryable):
    def run_curl(args, **kwargs):
        assert "--write-out" in args
        return subprocess.CompletedProcess(args, returncode, f"{{}}\n{status}".encode(), b"")

    monkeypatch.setattr(ingest.subprocess, "run", run_curl)
    with pytest.raises(ingest.QueryError) as error:
        ingest.send_windows_curl("https://example.invalid", {}, "{}")
    assert error.value.retryable is retryable
