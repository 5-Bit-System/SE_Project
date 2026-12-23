"""One structured model call, asked a second time when the first is unusually slow."""

from __future__ import annotations

import logging
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from typing import Any

LOGGER = logging.getLogger(__name__)
# Nearly every call ends within this time; the rest can hang until the provider's 15 s limit.
SLOW_SECONDS = 6.0
_POOL = ThreadPoolExecutor(max_workers=32, thread_name_prefix="hus-model")


def ask_model(structured_model: Any, schema: type, prompt_value: Any) -> Any:
    """The first usable reply. The late one is ignored; it costs a request but no waiting."""
    call = structured_model.with_structured_output(schema).invoke
    running = {_POOL.submit(call, prompt_value)}
    done, running = wait(running, timeout=SLOW_SECONDS)
    if not done:
        LOGGER.warning("Slow model reply for %s; asking once more", schema.__name__)
        running.add(_POOL.submit(call, prompt_value))
    error: BaseException | None = None
    while True:
        for future in done:
            error = future.exception()
            if error is None:
                return future.result()
        if not running:
            raise error  # type: ignore[misc]
        done, running = wait(running, return_when=FIRST_COMPLETED)
