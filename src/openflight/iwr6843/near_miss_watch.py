"""Write every swing the self-trigger refused to the terminal log.

The board holds only the last three near misses (near_miss.py), and walking
back to the kiosk after a swing is enough to push that swing out. This reads
them every few seconds instead, so each swing's reason is still there after
the session. For diagnosis: it adds serial traffic, so it is off by default.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import astuple, replace

from .near_miss import NearMiss, NearMissReport

logger = logging.getLogger(__name__)

DEFAULT_INTERVAL_S = 3.0


def _identity(record: NearMiss) -> tuple:
    """What stays the same when a held record is read again: all but its place and age."""
    return astuple(replace(record, index=0, age_ms=0.0))


class NearMissWatcher:
    """Read the near-miss log on a timer and log the records not seen before.

    ``read(on_read)`` is :meth:`IWR6843Runtime.read_near_misses`.
    """

    def __init__(
        self,
        read: Callable[[Callable[[NearMissReport], None]], bool],
        *,
        interval_s: float = DEFAULT_INTERVAL_S,
    ) -> None:
        if interval_s <= 0:
            raise ValueError("near-miss interval must be positive")
        self._read = read
        self.interval_s = float(interval_s)
        self._count: int | None = None
        self._held: set[tuple] = set()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Start reading; the first read only notes what the board already held."""
        self._thread = threading.Thread(
            target=self._loop, name="iwr6843-near-miss-watch", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        """Stop reading."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=self.interval_s + 1.0)
            self._thread = None

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._read(self.note)
            self._stop.wait(self.interval_s)

    def note(self, report: NearMissReport) -> list[NearMiss]:
        """Log and return the finished swings recorded since the last read."""
        previous = self._count
        self._count = report.count
        finished = [record for record in report.records if not record.open]
        # A weak swing replaces a weak one on the board, so the count can grow
        # by more than the records that are new.
        held = self._held
        self._held = {_identity(record) for record in finished}
        if previous is None or report.count < previous:
            return []
        new = [
            record
            for record in finished[: report.count - previous]
            if _identity(record) not in held
        ][::-1]
        now = time.time()
        for record in new:
            at = time.strftime("%H:%M:%S", time.localtime(now - record.age_ms / 1000.0))
            logger.info("[IWR6843] Near miss at %s: %s", at, record.summary())
        return new


__all__ = ["DEFAULT_INTERVAL_S", "NearMissWatcher"]
