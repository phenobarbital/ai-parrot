"""Process-wide REPL worker admission and session identities (FEAT-1046 stage B)."""

from __future__ import annotations

import logging
import threading

from pydantic import BaseModel, Field

from .pool import WorkerPoolExhaustedError

logger = logging.getLogger(__name__)


class ReplSessionKey(BaseModel, frozen=True):
    """Validated nonempty server identity. Never serialize into telemetry or worker messages."""

    agent: str = Field(min_length=1)
    tenant: str = Field(min_length=1)
    principal: str = Field(min_length=1)
    login: str = Field(min_length=1)
    conversation: str = Field(min_length=1)

    def __repr__(self) -> str:
        return "ReplSessionKey(<redacted>)"

    __str__ = __repr__


class ReplWorkerBudget:
    """Process-local nonblocking admission. Retiring workers retain their slots."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._in_use = 0

    def reserve(self, limit: int) -> None:
        """Reserve atomically or raise WorkerPoolExhaustedError immediately."""
        with self._lock:
            if self._in_use >= limit:
                raise WorkerPoolExhaustedError(
                    f"REPL worker capacity reached ({limit} workers); raise the configured maximum to allow more."
                )
            self._in_use += 1

    def release(self) -> None:
        """Return one reservation after confirmed exit or failed creation."""
        with self._lock:
            if self._in_use == 0:
                logger.error("ReplWorkerBudget: release without a reservation")
                return
            self._in_use -= 1

    @property
    def in_use(self) -> int:
        """Reservations currently held (starting, virgin, assigned or retiring)."""
        return self._in_use


#: One budget per server process, shared by every registry and private pool (spec §2 B).
_PROCESS_BUDGET = ReplWorkerBudget()
