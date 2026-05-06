"""
Per-minute rate limiter (token bucket sized in calls/minute).

Two layers:
 - `RateLimiter` is the underlying token-bucket. Thread-safe.
 - `make_limiter_manager` registers it on a `multiprocessing.BaseManager`
   so the master process can own a single limiter and proxy it to all
   workers — preventing the "N workers × rpm" multiplier bug.

`RateLimiter(None)` is a no-op so callers can always invoke `acquire()`
without checking.
"""

import asyncio
import threading
import time
from collections import deque
from multiprocessing.managers import BaseManager
from typing import Optional

WINDOW_SECONDS = 60.0

class RateLimiter:
    def __init__(self, rpm: Optional[int] = None):
        self.rpm = rpm if (rpm is not None and rpm > 0) else None
        self._lock = threading.Lock()
        self._timestamps: "deque[float]" = deque()

    def acquire(self) -> None:
        """Block until a token is available; record the call timestamp."""
        if self.rpm is None:
            return
        while True:
            with self._lock:
                now = time.monotonic()
                cutoff = now - WINDOW_SECONDS
                while self._timestamps and self._timestamps[0] <= cutoff:
                    self._timestamps.popleft()
                if len(self._timestamps) < self.rpm:
                    self._timestamps.append(now)
                    return
                wait = WINDOW_SECONDS - (now - self._timestamps[0])
            if wait > 0:
                time.sleep(min(wait, WINDOW_SECONDS))

    def is_unlimited(self) -> bool:
        return self.rpm is None


# ---------------------------------------------------------------------
# Async helper: workers call this with the proxy. Runs the blocking
# `acquire()` in the default executor so the asyncio loop keeps spinning.
# ---------------------------------------------------------------------
async def aacquire(limiter) -> None:
    if limiter is None:
        return
    # Proxy objects don't expose attributes cheaply; check via method.
    # `is_unlimited` is registered on the manager so the call is local
    # to the master and very fast (~tens of µs).
    try:
        if limiter.is_unlimited():
            return
    except AttributeError:
        pass
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, limiter.acquire)


# ---------------------------------------------------------------------
# Manager registration. Use `make_limiter_manager()` once in the master
# process; pass the resulting proxy to each worker.
# ---------------------------------------------------------------------
class _LimiterManager(BaseManager):
    pass


_LimiterManager.register("RateLimiter", RateLimiter,
                         exposed=("acquire", "is_unlimited"))


def make_limiter_manager():
    """Start a Manager process that owns the shared RateLimiter."""
    mgr = _LimiterManager()
    mgr.start()
    return mgr
