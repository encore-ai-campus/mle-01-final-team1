"""Opt-in authenticated POST SSE adapter; does not own session or graph lifecycle."""
from __future__ import annotations

import asyncio
from collections import deque
import json
from threading import Lock

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from agent.consultation_observability import ObservationRun


class ProgressBuffer:
    """Thread-safe, bounded handoff. Never wait for a slow/disconnected browser."""
    def __init__(self, limit=512):
        self._lock = Lock()
        self._items = deque(maxlen=limit)
        self._closed = False
        self._dropped = 0

    def push(self, event):
        with self._lock:
            if self._closed:
                return
            if len(self._items) == self._items.maxlen:
                self._dropped += 1
            self._items.append(event)

    def drain(self):
        with self._lock:
            items, dropped = list(self._items), self._dropped
            self._items.clear()
            self._dropped = 0
            return items, dropped

    def close(self):
        with self._lock:
            self._closed = True
            self._items.clear()


def _sse(event, data):
    return 'event: ' + event + '\ndata: ' + json.dumps(data, ensure_ascii=False, separators=(',', ':')) + '\n\n'


def stream_chat(body, current_user, invoke_chat):
    """Reuse the synchronous chat service in Starlette's bounded worker pool."""
    async def events():
        buffer = ProgressBuffer()
        observation = ObservationRun(buffer.push)
        observation.run_event('running')

        def work():
            try:
                result = invoke_chat(body, current_user, observation=observation)
                payload = jsonable_encoder(result)
                observation.run_event(result.get('status', 'failed'))
                return 'result', payload
            except HTTPException as exc:
                observation.run_event('failed')
                return 'error', {'http_status': exc.status_code, 'detail': jsonable_encoder(exc.detail)}
            except Exception:
                observation.run_event('failed')
                return 'error', {'http_status': 500, 'detail': 'Consultation request failed.'}

        worker = asyncio.create_task(run_in_threadpool(work))
        last_heartbeat = asyncio.get_running_loop().time()
        try:
            while True:
                rows, dropped = buffer.drain()
                if dropped:
                    yield _sse('progress_gap', {'run_id': observation.run_id, 'dropped': dropped})
                for row in rows:
                    yield _sse('progress', row)
                if worker.done():
                    # work() emits its terminal event before the future completes.
                    rows, dropped = buffer.drain()
                    if dropped:
                        yield _sse('progress_gap', {'run_id': observation.run_id, 'dropped': dropped})
                    for row in rows:
                        yield _sse('progress', row)
                    kind, payload = worker.result()
                    yield _sse(kind, payload)
                    return
                now = asyncio.get_running_loop().time()
                if now - last_heartbeat >= 15:
                    yield ': keep-alive\n\n'
                    last_heartbeat = now
                await asyncio.sleep(0.1)
        finally:
            # Do not replay or interrupt a sync request mid-commit on browser disconnect.
            # Drop only the progress subscriber; the existing session/timeout policy owns work.
            buffer.close()
            if not worker.done():
                def consume(future):
                    try:
                        future.result()
                    except (Exception, asyncio.CancelledError):
                        pass
                worker.add_done_callback(consume)

    return StreamingResponse(events(), media_type='text/event-stream', headers={
        'Cache-Control': 'no-cache, no-transform', 'X-Accel-Buffering': 'no',
    })
