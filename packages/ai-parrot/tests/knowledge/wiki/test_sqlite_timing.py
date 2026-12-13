"""FEAT-902 timing records preserve SQLite and ledger semantics and stay opt-in."""

from __future__ import annotations

import asyncio
import importlib.util
import logging
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from parrot.knowledge.wiki import timing
from parrot.knowledge.wiki.ledger.events import LedgerEvent
from parrot.knowledge.wiki.ledger.log import LedgerLog
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.store import SQLitePragmaPolicy, SQLiteWikiStore, WikiPageRecord, WikiStoreBusy
from parrot.knowledge.wiki.timing import TIMING_ENV_VAR, TIMING_EVENT, TIMING_LOGGER_NAME, env_opt_in


def _opened_event(number: int, body: str = "Timing test body.") -> LedgerEvent:
    """Build one valid, deterministic ledger event."""
    return LedgerEvent(
        kind="issue.opened",
        subject=f"issue:{number:012d}",
        actor="agent:timing-test",
        ts=f"2026-11-16T00:00:{number:02d}+00:00",
        payload={
            "title": f"Timing event {number}",
            "body": body,
            "kind": "bug",
            "severity": "minor",
            "discovered_from": "test:TASK-5716",
            "about": [],
        },
    )


class _ListHandler(logging.Handler):
    """Collect every record that reaches it."""

    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        """Keep the record for assertions."""
        self.records.append(record)


@pytest.fixture
def timing_records() -> Iterator[list[logging.LogRecord]]:
    """Enable timing records and capture them on their own logger.

    The handler sits on the timing logger itself, so neither the root logger's level and handlers
    nor another test's logging configuration can hide records from these assertions.
    """
    logger = logging.getLogger(TIMING_LOGGER_NAME)
    handler = _ListHandler()
    previous_level, previous_disabled = logger.level, logger.disabled
    logger.disabled = False
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    try:
        yield handler.records
    finally:
        logger.removeHandler(handler)
        logger.disabled = previous_disabled
        logger.setLevel(previous_level)


def _timing_only(records: list[logging.LogRecord]) -> list[logging.LogRecord]:
    """Return the structured timing records among ``records``."""
    return [record for record in records if getattr(record, "event", None) == TIMING_EVENT]


@pytest.mark.asyncio
async def test_phase_records_and_counts(tmp_path: Path, timing_records: list[logging.LogRecord]) -> None:
    """Connection, transaction, probe, replay and fsync observations are attributable."""
    policy = SQLitePragmaPolicy(busy_timeout_s=1)
    store = SQLiteWikiStore(tmp_path / "wiki.db", sqlite_policy=policy)
    service = LedgerService.from_dir(tmp_path / "ledger", sqlite_policy=policy)

    assert (
        await store.upsert_pages([WikiPageRecord(concept_id="file:timing.md", title="Timing", body="phase test")]) == 1
    )
    await asyncio.to_thread(service.log.append, _opened_event(1))
    assert await service.index.sync() == 1
    assert await service.index.sync() == 0
    await asyncio.to_thread(service.log.append_line, _opened_event(2).model_dump_json())
    assert await service.index.sync() == 1

    records = _timing_only(timing_records)
    phases = {record.phase for record in records}
    assert {
        "connection_open",
        "connection_setup",
        "begin_wait",
        "transaction_body",
        "commit",
        "log_append",
        "log_fsync",
        "sync_probe",
        "replay",
    } <= phases
    for record in records:
        assert isinstance(record.operation, str)
        assert record.outcome in {"success", "error", "cancelled"}
        assert record.duration_ms >= 0
        assert record.pid > 0
        assert record.db_name in {"wiki.db", "ledger.db", "events.jsonl"}
        message = record.getMessage()
        assert message.startswith(f"{TIMING_EVENT} {record.operation}/{record.phase} ")
        assert f" {record.outcome} db={record.db_name}" in message

    log_records = [record for record in records if record.phase in {"log_append", "log_fsync"}]
    assert log_records and {record.db_name for record in log_records} == {"events.jsonl"}

    probe_records = [record for record in records if record.phase == "sync_probe"]
    assert any(record.fast_path is False for record in probe_records)
    assert any(record.fast_path is True for record in probe_records)
    assert all(f"fast_path={record.fast_path}" in record.getMessage() for record in probe_records)
    replay_records = [record for record in records if record.phase == "replay" and record.outcome == "success"]
    assert [record.applied_events for record in replay_records] == [1, 1]


@pytest.mark.asyncio
async def test_debug_root_logger_does_not_enable_timing(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A DEBUG root logger (navconfig with DEBUG=true) emits no timing records while timing stays off."""
    caplog.set_level(logging.DEBUG)
    logger = logging.getLogger(TIMING_LOGGER_NAME)
    previous_level = logger.level
    logger.setLevel(logging.INFO)  # the default when PARROT_WIKI_SQLITE_TIMING is unset
    try:
        assert logging.getLogger().isEnabledFor(logging.DEBUG)
        store = SQLiteWikiStore(tmp_path / "wiki.db", sqlite_policy=SQLitePragmaPolicy(busy_timeout_s=1))
        assert await store.upsert_pages([WikiPageRecord(concept_id="file:quiet.md", title="Quiet", body="off")]) == 1
        log = LedgerLog(str(tmp_path / "events.jsonl"))
        await asyncio.to_thread(log.append_line, _opened_event(5).model_dump_json())
    finally:
        logger.setLevel(previous_level)
    assert not _timing_only(caplog.records)


@pytest.mark.asyncio
async def test_reset_timing_logger_does_not_inherit_debug(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A later logging config that resets the timing logger to NOTSET leaves records off under a DEBUG root."""
    caplog.set_level(logging.DEBUG)
    logger = logging.getLogger(TIMING_LOGGER_NAME)
    previous_level = logger.level
    logger.setLevel(logging.NOTSET)  # what dictConfig does to the existing children of a logger it configures
    try:
        assert logger.isEnabledFor(logging.DEBUG)
        store = SQLiteWikiStore(tmp_path / "wiki.db", sqlite_policy=SQLitePragmaPolicy(busy_timeout_s=1))
        assert await store.upsert_pages([WikiPageRecord(concept_id="file:reset.md", title="Reset", body="off")]) == 1
    finally:
        logger.setLevel(previous_level)
    assert not _timing_only(caplog.records)


class _CancellingHandler(logging.Handler):
    """A broken handler that raises ``CancelledError`` from inside ``emit``."""

    def emit(self, record: logging.LogRecord) -> None:
        """Raise the way a misbehaving sink would."""
        raise asyncio.CancelledError


class _InterruptingHandler(logging.Handler):
    """A handler interrupted by Ctrl+C while emitting."""

    def emit(self, record: logging.LogRecord) -> None:
        """Simulate SIGINT arriving inside the handler."""
        raise KeyboardInterrupt


@pytest.mark.asyncio
async def test_handler_cancelled_error_does_not_change_append(
    tmp_path: Path, timing_records: list[logging.LogRecord]
) -> None:
    """A handler raising CancelledError cannot turn a completed append into a cancelled one."""
    timing_logger = logging.getLogger(TIMING_LOGGER_NAME)
    handler = _CancellingHandler()
    timing_logger.addHandler(handler)
    try:
        log = LedgerLog(str(tmp_path / "events.jsonl"))
        offset = await asyncio.to_thread(log.append_line, _opened_event(6).model_dump_json())
    finally:
        timing_logger.removeHandler(handler)
    assert offset == 0
    assert (tmp_path / "events.jsonl").read_text(encoding="utf-8").count("\n") == 1


def test_keyboard_interrupt_in_a_handler_propagates(timing_records: list[logging.LogRecord]) -> None:
    """Ctrl+C during a timing record is not swallowed."""
    timing_logger = logging.getLogger(TIMING_LOGGER_NAME)
    handler = _InterruptingHandler()
    timing_logger.addHandler(handler)
    try:
        with pytest.raises(KeyboardInterrupt):
            timing.emit_timing("probe", "phase", 0.0, "success", db_name="wiki.db")
    finally:
        timing_logger.removeHandler(handler)


def _exec_fresh_timing_module() -> None:
    """Run the timing module's import-time code again, in a throwaway module object."""
    spec = importlib.util.spec_from_file_location("_timing_import_probe", timing.__file__)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(importlib.util.module_from_spec(spec))


@pytest.mark.parametrize(
    ("env_value", "expected_level"),
    [(None, logging.INFO), ("1", logging.DEBUG), (" TRUE ", logging.DEBUG), ("on", logging.DEBUG), ("0", logging.INFO)],
)
def test_import_time_level_follows_env_opt_in(
    monkeypatch: pytest.MonkeyPatch, env_value: str | None, expected_level: int
) -> None:
    """Without an explicit level, the timing logger is DEBUG only when the env var opts in."""
    if env_value is None:
        monkeypatch.delenv(TIMING_ENV_VAR, raising=False)
    else:
        monkeypatch.setenv(TIMING_ENV_VAR, env_value)
    logger = logging.getLogger(TIMING_LOGGER_NAME)
    previous_level = logger.level
    logger.setLevel(logging.NOTSET)
    try:
        _exec_fresh_timing_module()
        assert logger.level == expected_level
    finally:
        logger.setLevel(previous_level)


def test_import_keeps_an_explicit_level(monkeypatch: pytest.MonkeyPatch) -> None:
    """A level configured before the import wins over the env var."""
    monkeypatch.setenv(TIMING_ENV_VAR, "1")
    logger = logging.getLogger(TIMING_LOGGER_NAME)
    previous_level = logger.level
    logger.setLevel(logging.WARNING)
    try:
        _exec_fresh_timing_module()
        assert logger.level == logging.WARNING
    finally:
        logger.setLevel(previous_level)


@pytest.mark.parametrize(
    ("value", "enabled"),
    [(None, False), ("", False), ("1", True), ("yes", True), ("On", True), ("false", False), ("2", False)],
)
def test_env_opt_in_values(value: str | None, enabled: bool) -> None:
    """Only the documented truthy spellings enable timing records."""
    assert env_opt_in(value) is enabled


class _RaisingHandler(logging.Handler):
    """A logger handler that simulates a telemetry destination failure."""

    def emit(self, record: logging.LogRecord) -> None:
        """Raise after a timing record reaches the handler."""
        raise RuntimeError("telemetry sink unavailable")


@pytest.mark.asyncio
async def test_telemetry_failure_does_not_change_storage(
    tmp_path: Path, timing_records: list[logging.LogRecord]
) -> None:
    """A throwing logging handler cannot change a commit/error/cancel outcome."""
    store = SQLiteWikiStore(tmp_path / "wiki.db", sqlite_policy=SQLitePragmaPolicy(busy_timeout_s=1))
    timing_logger = logging.getLogger(TIMING_LOGGER_NAME)
    handler = _RaisingHandler()
    timing_logger.addHandler(handler)
    try:
        committed = WikiPageRecord(concept_id="file:committed.md", title="Committed", body="saved")
        assert await store.upsert_pages([committed]) == 1
        assert [page["concept_id"] for page in await store.list_pages()] == [committed.concept_id]

        rolled_back = WikiPageRecord(concept_id="file:rolled-back.md", title="Rolled back", body="discarded")
        with pytest.raises(RuntimeError, match="body failure"):
            async with store._write("body_failure") as conn:
                await store._upsert_pages_conn(conn, [rolled_back])
                raise RuntimeError("body failure")
        assert [page["concept_id"] for page in await store.list_pages()] == [committed.concept_id]

        peer = sqlite3.connect(str(store.db_path), timeout=1, isolation_level=None)
        try:
            peer.execute("BEGIN IMMEDIATE")
            with pytest.raises(WikiStoreBusy):
                await store.upsert_pages([WikiPageRecord(concept_id="file:busy.md", title="Busy", body="not saved")])
        finally:
            peer.execute("ROLLBACK")
            peer.close()

        entered = asyncio.Event()

        async def cancelled_write() -> None:
            """Hold a transaction body until cancellation reaches it."""
            async with store._write("cancelled_write"):
                entered.set()
                await asyncio.Event().wait()

        task = asyncio.create_task(cancelled_write())
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert (
            await store.upsert_pages([WikiPageRecord(concept_id="file:after-cancel.md", title="After", body="saved")])
            == 1
        )
    finally:
        timing_logger.removeHandler(handler)


@pytest.mark.asyncio
async def test_payload_free_timings_and_readonly_fts(tmp_path: Path, timing_records: list[logging.LogRecord]) -> None:
    """Timing output excludes sensitive fields and preserves wiki FTS/read-only behavior."""
    policy = SQLitePragmaPolicy(busy_timeout_s=1)
    payload = "PRIVATE-TIMING-PAYLOAD"
    store_path = tmp_path / "private" / "wiki.db"
    store = SQLiteWikiStore(store_path, sqlite_policy=policy)
    await store.upsert_pages(
        [WikiPageRecord(concept_id="file:private.md", title="Private timing", body=f"FTS {payload}")]
    )
    assert [row["concept_id"] for row in await store.search_fts("PRIVATE-TIMING-PAYLOAD")] == ["file:private.md"]

    read_only = SQLiteWikiStore(store_path, read_only=True, sqlite_policy=policy)
    assert [row["concept_id"] for row in await read_only.search_fts("PRIVATE-TIMING-PAYLOAD")] == ["file:private.md"]

    log = LedgerLog(str(tmp_path / "private" / "events.jsonl"))
    await asyncio.to_thread(log.append_line, _opened_event(3, payload).model_dump_json())
    assert _timing_only(timing_records)
    rendered_records = "\n".join(f"{record.getMessage()} {record.__dict__}" for record in timing_records)
    assert payload not in rendered_records
    assert str(store_path) not in rendered_records
    assert str(tmp_path) not in rendered_records

    timing_records.clear()
    timing_logger = logging.getLogger(TIMING_LOGGER_NAME)
    timing_logger.setLevel(logging.INFO)  # the fixture restores the previous level
    await asyncio.to_thread(log.append_line, _opened_event(4).model_dump_json())
    assert not _timing_only(timing_records)
