"""Lookup turns get threads of their own, so a slow model cannot hold up the rest of the site.

`asyncio.to_thread` shares CPU + 4 threads (6 on the production machine) between sign-in checks, the VNU portal,
recommendations and Lookup. One Lookup turn may take over 20 seconds, so six of them used to block everything.
"""

from __future__ import annotations

import asyncio
import threading
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from typing import Any


class LookupBusy(RuntimeError):
    """Too many turns at once: refused at once, or after waiting its full time."""


class TurnGate:
    """At most `running` turns at once and `waiting` more in line. Waiting holds no thread."""

    def __init__(self, running: int, waiting: int, wait_seconds: float):
        self._waiting, self._wait_seconds = waiting, wait_seconds
        self._pool = ThreadPoolExecutor(max_workers=running, thread_name_prefix="hus-turn")
        self._lock = threading.Lock()
        self._free = running
        self._line: deque[tuple[asyncio.AbstractEventLoop, asyncio.Future[None]]] = deque()

    async def run(self, call: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        await self._enter()
        try:
            job = self._pool.submit(copy_context().run, call, *args, **kwargs)
        except BaseException:
            self._leave()
            raise
        # The place is given back when the thread is done, also when the student has closed the page before that.
        job.add_done_callback(lambda _: self._leave())
        return await asyncio.wrap_future(job)

    async def _enter(self) -> None:
        with self._lock:
            if self._free:
                self._free -= 1
                return
            if len(self._line) >= self._waiting:
                raise LookupBusy("line is full")
            place = (loop := asyncio.get_running_loop(), loop.create_future())
            self._line.append(place)
        try:
            await asyncio.wait_for(place[1], self._wait_seconds)
        except BaseException as exc:
            with self._lock:
                still_waiting = place in self._line
                if still_waiting:
                    self._line.remove(place)
            if isinstance(exc, TimeoutError):
                if still_waiting:
                    raise LookupBusy("waited too long") from None
                return  # a place was given at the last moment
            if not still_waiting:
                self._leave()
            raise

    def _leave(self) -> None:
        with self._lock:
            while self._line:
                loop, place = self._line.popleft()
                try:
                    loop.call_soon_threadsafe(lambda place=place: place.done() or place.set_result(None))
                except RuntimeError:  # that event loop is closed; nobody is waiting there
                    continue
                return
            self._free += 1
