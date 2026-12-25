"""One structured model call with a deadline, inside the time budget of the whole turn."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

LOGGER = logging.getLogger(__name__)
# A student waits for both: flagging is short, writing an answer takes longer.
FLAG_SECONDS = 8.0
ANSWER_SECONDS = 12.0
# One turn may flag, answer and ask once more for better wording.
TURN_SECONDS = 22.0
# A call we stop waiting for keeps its thread until the provider's own 15 s limit per request ends it
# (longer only if the client then moves on to another key or model), so hanging calls do not pile up.
_POOL = ThreadPoolExecutor(max_workers=32, thread_name_prefix="hus-model")
_TURN_ENDS: ContextVar[float | None] = ContextVar("hus_turn_ends", default=None)


@contextmanager
def turn_budget(seconds: float | None = None) -> Iterator[None]:
    """Limit every model call made inside to what is left of the turn.

    The graph copies this context into its nodes; a thread pool of our own has to copy it itself.
    """
    token = _TURN_ENDS.set(time.monotonic() + (TURN_SECONDS if seconds is None else seconds))
    try:
        yield
    finally:
        _TURN_ENDS.reset(token)


def seconds_left() -> float:
    """What is left of the turn, for a client that must stop by itself; read it before the call changes thread."""
    ends = _TURN_ENDS.get()
    return float("inf") if ends is None else ends - time.monotonic()


def ask_model(structured_model: Any, schema: type, prompt_value: Any, *, seconds: float | None = None) -> Any:
    """One request. TimeoutError at the deadline, and the late reply is ignored.

    A failure raises at once: the client already changes key and model itself.
    """
    if seconds is None:
        seconds = FLAG_SECONDS if schema.__name__ == "QuestionFlag" else ANSWER_SECONDS
    return timed_call(schema.__name__, structured_model.with_structured_output(schema).invoke, prompt_value, seconds)


def timed_call(step: str, invoke: Callable[[Any], Any], value: Any, seconds: float) -> Any:
    """`invoke(value)` with a deadline of `seconds`, or less when the turn has less time left."""
    if (ends := _TURN_ENDS.get()) is not None:
        seconds = min(seconds, ends - time.monotonic())
    if seconds <= 0:
        raise TimeoutError(f"no time left in this turn for {step}")
    began, outcome = time.monotonic(), "timeout"
    future = _POOL.submit(invoke, value)
    try:
        if not wait([future], timeout=seconds).done:
            future.cancel()  # still queued: never send it
            raise TimeoutError(f"no model reply for {step}")
        outcome = "error"
        result = future.result()
        outcome = "ok"
        return result
    finally:
        # One line per step, also for the ones cut off, so waiting times can be compared later.
        LOGGER.log(logging.INFO if outcome == "ok" else logging.WARNING, "Lookup model step=%s outcome=%s seconds=%.1f limit=%.1f",
                   step, outcome, time.monotonic() - began, seconds)
