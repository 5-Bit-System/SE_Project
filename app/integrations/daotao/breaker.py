"""In-process circuit breaker for the VNU portal worker (the app runs as one process)."""

import logging
import math
import os
import time

logger = logging.getLogger(__name__)

SYSTEM_FAILURES = {"portal_unavailable", "timeout", "browser_unavailable", "network_access_denied",
                   "worker_failed", "worker_output_invalid"}
PORTAL_ANSWERED = {"identity_unverified", "interaction_required", "vnu_reauth_required",
                   "structure_changed"}
# The portal already answered the credential POST in these stages, so a slow or unexpected
# page may belong to one account only (empty transcript, survey, unreviewed rejection page).
ANSWERED_STAGES = {"login_wait_for_workspace", "profile", "transcript", "identity", "parse"}


def classify(code, stage=None, kind=None):
    """True: the portal works. False: system failure. None: says nothing about the portal."""
    if code in PORTAL_ANSWERED:
        return True
    if code not in SYSTEM_FAILURES:
        return None
    return stage in ANSWERED_STAGES and kind != "network_error"


def _setting(name, default, convert):
    try:
        value = convert(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if 0 < value and math.isfinite(value) else default


class CircuitBreaker:
    """Closed until N consecutive failures; then one trial call after each pause."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.reset()

    def reset(self):
        self.failures, self.opened_at, self.trial, self.last_code = 0, None, False, None
        self.epoch = 0

    @property
    def threshold(self):
        return _setting("VNU_BREAKER_FAILURES", 3, int)

    @property
    def pause(self):
        return _setting("VNU_BREAKER_PAUSE_SECONDS", 60.0, float)

    def _remaining(self):
        return 0 if self.opened_at is None else max(0.0, self.opened_at + self.pause - self.clock())

    def acquire(self):
        """Return a ticket for one call, or None when the call must be rejected."""
        if self.opened_at is not None:
            if self.trial or self._remaining():
                return None
            self.trial = True
        return self.epoch, self.opened_at is not None

    def finish(self, ticket, outcome, code=None):
        epoch, is_trial = ticket
        if epoch != self.epoch:  # Started before the breaker last opened or closed.
            return
        if is_trial:
            self.trial = False
        if outcome is None:
            return
        if outcome:
            self.failures = 0
            if is_trial:
                self.opened_at = None
                self.epoch += 1
                logger.info("VNU breaker closed")
            return
        self.failures += 1
        self.last_code = code
        if is_trial or self.failures >= self.threshold:
            self.opened_at = self.clock()
            self.epoch += 1
            logger.warning("VNU breaker opened code=%s failures=%s", code, self.failures)

    def status(self):
        remaining = self._remaining()
        state = "closed" if self.opened_at is None else "open" if remaining else "half_open"
        return {"state": state, "consecutive_failures": self.failures,
                "failure_threshold": self.threshold, "pause_seconds": self.pause,
                "retry_after_seconds": math.ceil(remaining), "last_failure_code": self.last_code}
