"""Opt-in phase timing records for the wiki and ledger planes (FEAT-902).

Every SQLite connection emits two timing records and every write transaction three more, so a
busy process produces hundreds of them. They are diagnostics for measurement runs, not routine
logs, and are therefore off unless explicitly enabled. A DEBUG root logger (navconfig with
``DEBUG=true``) does **not** enable them. Enable them in one of two ways:

* set ``PARROT_WIKI_SQLITE_TIMING=1`` (also ``true``/``yes``/``on``) in the environment before the
  process first imports this module, or
* give the :data:`TIMING_LOGGER_NAME` logger an explicit DEBUG level
  (``logging.getLogger(TIMING_LOGGER_NAME).setLevel(logging.DEBUG)``), as the FEAT-902 benchmark does.

Only the timing logger's **own** level counts. A logging configuration that later resets it to
``NOTSET`` (``dictConfig`` does that to the existing children of every logger it configures) turns
the records off instead of letting them inherit a DEBUG ancestor.

Records are emitted at DEBUG level on that logger and propagate normally, so a handler further up
must accept DEBUG to show them. Each record carries the structured fields in ``extra``
(``event``, ``operation``, ``phase``, ``duration_ms``, ``outcome``, ``pid``, ``db_name`` and any
phase-specific counts such as ``fast_path`` or ``applied_events``) and repeats them in its
message, so plain-text handlers are readable too. No SQL text, path or ledger content is logged.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time

TIMING_EVENT = "wiki.sqlite.timing"
TIMING_LOGGER_NAME = "parrot.knowledge.wiki.timing"
TIMING_ENV_VAR = "PARROT_WIKI_SQLITE_TIMING"

_TRUTHY = frozenset({"1", "true", "yes", "on"})

timing_logger = logging.getLogger(TIMING_LOGGER_NAME)


def env_opt_in(value: str | None) -> bool:
    """Return whether a ``PARROT_WIKI_SQLITE_TIMING`` value enables timing records.

    Args:
        value: The raw environment value, or ``None`` when unset.

    Returns:
        ``True`` for ``1``, ``true``, ``yes`` or ``on`` (case and surrounding space ignored).
    """
    return (value or "").strip().lower() in _TRUTHY


# An explicit level set before this import (e.g. by a logging config) is the caller's choice and
# is kept. Otherwise the logger's own INFO level shields it from a DEBUG root logger.
if timing_logger.level == logging.NOTSET:
    timing_logger.setLevel(logging.DEBUG if env_opt_in(os.environ.get(TIMING_ENV_VAR)) else logging.INFO)


def timing_outcome(exc: BaseException) -> str:
    """Classify an exception for a timing record.

    Args:
        exc: The exception that ended the timed phase.

    Returns:
        ``"cancelled"`` for :class:`asyncio.CancelledError`, otherwise ``"error"``.
    """
    return "cancelled" if isinstance(exc, asyncio.CancelledError) else "error"


def emit_timing(
    operation: str,
    phase: str,
    started: float,
    outcome: str,
    *,
    db_name: str,
    **counts: int | bool,
) -> None:
    """Emit one phase timing record when timing records are enabled.

    The level check runs first, so a disabled logger costs two attribute reads and one cached
    lookup. A failing handler never reaches the caller: telemetry must not change a transaction or
    append outcome. That includes a handler raising :class:`asyncio.CancelledError` (this function
    never awaits, so a real task cancellation cannot arrive inside it), but not
    :class:`KeyboardInterrupt` or :class:`SystemExit`, which still propagate.

    Args:
        operation: The timed operation (for example ``ledger.sync`` or ``upsert_pages``).
        phase: The phase within the operation (for example ``begin_wait`` or ``log_fsync``).
        started: The phase's start, from :func:`time.perf_counter`.
        outcome: ``success``, ``error`` or ``cancelled``.
        db_name: The basename of the database or log file, never its full path.
        **counts: Phase-specific counts such as ``fast_path`` or ``applied_events``.
    """
    if timing_logger.level == logging.NOTSET or not timing_logger.isEnabledFor(logging.DEBUG):
        return
    try:
        duration_ms = (time.perf_counter() - started) * 1000
        rendered_counts = "".join(f" {name}={value}" for name, value in counts.items())
        timing_logger.debug(
            "%s %s/%s %.3fms %s db=%s%s",
            TIMING_EVENT,
            operation,
            phase,
            duration_ms,
            outcome,
            db_name,
            rendered_counts,
            extra={
                "event": TIMING_EVENT,
                "operation": operation,
                "phase": phase,
                "duration_ms": duration_ms,
                "outcome": outcome,
                "pid": os.getpid(),
                "db_name": db_name,
                **counts,
            },
        )
    except (Exception, asyncio.CancelledError):  # noqa: BLE001 -- a broken sink must not alter the operation
        pass
