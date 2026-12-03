"""Behavioral acceptance tests for Atomic review commit, concurrency and replay."""

from __future__ import annotations

import asyncio
import json
import multiprocessing as mp
import os
import signal
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from queue import Empty
from typing import Any

import pytest

from parrot.memory.dynamics.export import ExportError, export_reviews
from parrot.memory.dynamics.models import ReviewCommand, ReviewReceipt
from parrot.memory.episodic.backends.sqlite import SQLiteEpisodeBackend
from parrot.memory.episodic.models import EpisodicMemory, MemoryNamespace
from parrot.memory.episodic.store import EpisodicMemoryStore


def _episode(episode_id: str, *, expires_at: datetime | None = None) -> EpisodicMemory:
    """Build one deterministic episode for an isolated database."""
    return EpisodicMemory(
        episode_id=episode_id,
        tenant_id="tenant-a",
        agent_id="agent-a",
        user_id="user-a",
        session_id="session-a",
        situation=f"Situation for {episode_id}",
        action_taken="completed the action",
        outcome="success",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        expires_at=expires_at,
    )


def _command(
    episode_id: str,
    *,
    outcome_id: str,
    outcome_revision: int = 0,
    expected_revision: int = 0,
    exposure_id: str = "exposure-a",
) -> ReviewCommand:
    """Build a validated runtime review command without synthetic evidence."""
    scope = {
        "tenant_id": "tenant-a",
        "agent_id": "agent-a",
        "user_id": "user-a",
        "session_id": "session-a",
        "turn_id": "turn-a",
        "identity_provenance": "runtime_derived",
    }
    return ReviewCommand.model_validate(
        {
            "ref": {
                "namespace": {
                    "tenant_id": "tenant-a",
                    "agent_id": "agent-a",
                    "user_id": "user-a",
                    "session_id": "session-a",
                },
                "kind": "episode",
                "memory_id": episode_id,
                "content_version": "v1",
            },
            "signal": {
                "outcome_id": outcome_id,
                "outcome_revision": outcome_revision,
                "observed_at": datetime(2026, 1, 2, tzinfo=timezone.utc),
                "scope": scope,
                "evidence_ref": "coder-review/v1/execution/task/attempt",
                "source": "coder_engine",
                "outcome": "success",
                "first_attempt": True,
                "correction_count": 0,
                "passed_check_ids": ("storage-check",),
            },
            "exposure_id": exposure_id,
            "expected_revision": expected_revision,
        }
    )


async def _seed(path: Path, episodes: list[EpisodicMemory]) -> None:
    """Create the database and persist the requested episodes before workers start."""
    backend = SQLiteEpisodeBackend(path)
    await backend.configure()
    try:
        for episode in episodes:
            await backend.store(episode)
    finally:
        await backend.close()


def _apply_in_child(path: str, command_data: dict[str, Any], result_queue: Any) -> None:
    """Apply one command in a fresh process and return only its serializable receipt."""

    async def _run() -> None:
        backend = SQLiteEpisodeBackend(Path(path))
        await backend.configure()
        try:
            receipt = await backend.apply_review(ReviewCommand.model_validate(command_data))
            result_queue.put(receipt.model_dump(mode="json"))
        finally:
            await backend.close()

    try:
        asyncio.run(_run())
    except BaseException as exc:  # pragma: no cover - surfaced by the parent assertion
        result_queue.put({"error": repr(exc)})
        raise


def _run_processes(path: Path, commands: list[ReviewCommand]) -> list[ReviewReceipt]:
    """Run independent backend instances concurrently and collect their receipts."""
    context = mp.get_context("spawn")
    result_queue = context.Queue()
    processes = [
        context.Process(
            target=_apply_in_child,
            args=(str(path), command.model_dump(mode="json"), result_queue),
        )
        for command in commands
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(30)
        assert process.exitcode == 0

    results: list[ReviewReceipt] = []
    for _ in processes:
        try:
            result = result_queue.get(timeout=5)
        except Empty as exc:  # pragma: no cover - diagnostic guard for a crashed child
            raise AssertionError("review worker did not return a receipt") from exc
        assert "error" not in result, result
        results.append(ReviewReceipt.model_validate(result))
    return results


_NAMESPACE = MemoryNamespace(tenant_id="tenant-a", agent_id="agent-a", user_id="user-a", session_id="session-a")


def _crash_inside_transaction(path: str, ready: Any) -> None:
    """Open a write transaction with one uncommitted memory_state row, signal, then block until killed.

    Args:
        path: SQLite database shared with the parent test process.
        ready: Spawn-context event set once the uncommitted row is written.
    """

    async def _run() -> None:
        backend = SQLiteEpisodeBackend(Path(path))
        await backend.configure()
        assert backend._db is not None
        await backend._db.execute("BEGIN IMMEDIATE")
        await backend._db.execute(
            "INSERT INTO memory_state (ref_key, apply_revision, state, updated_at) VALUES (?, ?, ?, ?)",
            ("uncommitted", 1, "{}", "now"),
        )
        ready.set()
        await asyncio.Event().wait()  # never set: the parent kills this process mid-transaction

    asyncio.run(_run())


def _apply_without_ack(path: str, command_data: dict[str, Any]) -> None:
    """Commit one review, then exit before any acknowledgement reaches the parent.

    Args:
        path: SQLite database shared with the parent test process.
        command_data: JSON-mode dump of the review command to apply.
    """

    async def _run() -> None:
        backend = SQLiteEpisodeBackend(Path(path))
        await backend.configure()
        try:
            await backend.apply_review(ReviewCommand.model_validate(command_data))
        finally:
            await backend.close()

    asyncio.run(_run())
    os._exit(0)


def _cite_in_child(path: str, memory_ids: list[str], exposure_id: str) -> None:
    """Cite delivered episodes through an independent store in its own process.

    Args:
        path: SQLite database shared with the parent test process.
        memory_ids: Episode identifiers to cite.
        exposure_id: Runtime exposure the citation binds to.
    """

    async def _run() -> None:
        backend = SQLiteEpisodeBackend(Path(path))
        await backend.configure()
        try:
            store = EpisodicMemoryStore(backend, default_ttl_days=0)
            await store.cite(memory_ids, namespace=_NAMESPACE, exposure_id=exposure_id)
        finally:
            await backend.close()

    asyncio.run(_run())


async def _count(path: Path, statement: str, parameters: tuple[Any, ...]) -> int:
    """Return one scalar count from a freshly opened backend.

    Args:
        path: SQLite database to inspect.
        statement: Parameterized ``SELECT COUNT(*)`` statement.
        parameters: Values bound to the statement.

    Returns:
        The integer count.
    """
    backend = SQLiteEpisodeBackend(path)
    await backend.configure()
    try:
        assert backend._db is not None
        cursor = await backend._db.execute(statement, parameters)
        row = await cursor.fetchone()
        assert row is not None
        return int(row[0])
    finally:
        await backend.close()


@pytest.mark.asyncio
async def test_eight_process_zero_loss(tmp_path: Path) -> None:
    """Verify eight isolated processes preserve unique writes and converge duplicates/CAS."""
    path = tmp_path / "eight-process.sqlite"
    episodes = [_episode(f"episode-{index}") for index in range(8)]
    episodes.extend([_episode("episode-duplicate"), _episode("episode-cas")])
    await _seed(path, episodes)

    unique = _run_processes(
        path,
        [_command(episode.episode_id, outcome_id=f"outcome-{index}") for index, episode in enumerate(episodes[:8])],
    )
    assert [receipt.status for receipt in unique] == ["applied"] * len(episodes[:8])

    duplicate_command = _command("episode-duplicate", outcome_id="same-outcome")
    duplicate = _run_processes(path, [duplicate_command] * 8)
    assert sorted(receipt.status for receipt in duplicate) == ["applied"] + ["duplicate"] * 7

    cas = _run_processes(
        path,
        [_command("episode-cas", outcome_id=f"cas-outcome-{index}", outcome_revision=index) for index in range(8)],
    )
    assert sorted(receipt.status for receipt in cas) == ["applied"] + ["stale_revision"] * 7

    backend = SQLiteEpisodeBackend(path)
    await backend.configure()
    try:
        assert await backend.count({"tenant_id": "tenant-a"}) == 10
        cursor = await backend._db.execute("SELECT COUNT(*) FROM reviews")
        assert (await cursor.fetchone())[0] == 10
    finally:
        await backend.close()


@pytest.mark.asyncio
async def test_duplicate_and_payload_conflict(tmp_path: Path) -> None:
    """Verify duplicate, payload conflict and pre-commit rollback semantics."""
    path = tmp_path / "dedupe.sqlite"
    await _seed(path, [_episode("episode-1"), _episode("episode-2")])
    backend = SQLiteEpisodeBackend(path)
    await backend.configure()
    try:
        command = _command("episode-1", outcome_id="outcome-1")
        first = await backend.apply_review(command)
        duplicate = await backend.apply_review(command)
        conflict = await backend.apply_review(_command("episode-1", outcome_id="outcome-1", exposure_id="other"))
        assert first.status == "applied"
        assert duplicate.status == "duplicate"
        assert conflict.status == "conflict"

        assert backend._db is not None
        await backend._db.execute(
            "CREATE TRIGGER reject_review BEFORE INSERT ON reviews "
            "WHEN NEW.outcome_id = 'rollback' BEGIN SELECT RAISE(ABORT, 'forced review failure'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="forced review failure"):
            await backend.apply_review(_command("episode-2", outcome_id="rollback"))
        cursor = await backend._db.execute("SELECT COUNT(*) FROM reviews WHERE outcome_id = 'rollback'")
        assert (await cursor.fetchone())[0] == 0
        await backend._db.execute("DROP TRIGGER reject_review")
        assert (await backend.apply_review(_command("episode-2", outcome_id="rollback"))).status == "applied"
    finally:
        await backend.close()


@pytest.mark.asyncio
@pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL is POSIX-only")
async def test_crash_before_and_after_commit(tmp_path: Path) -> None:
    """Verify a killed child rolls back its open transaction and a lost acknowledgement replays as duplicate."""
    path = tmp_path / "crash-replay.sqlite"
    await _seed(path, [_episode("episode-1"), _episode("episode-2")])
    context = mp.get_context("spawn")

    # Crash before commit: the child holds an open write transaction when it is killed.
    ready = context.Event()
    crashing = context.Process(target=_crash_inside_transaction, args=(str(path), ready))
    crashing.start()
    try:
        assert ready.wait(30), "crash child never opened its transaction"
    finally:
        crashing.kill()
        crashing.join(30)
    assert crashing.exitcode == -signal.SIGKILL

    uncommitted = "SELECT COUNT(*) FROM memory_state WHERE ref_key = ?"
    assert await _count(path, uncommitted, ("uncommitted",)) == 0
    reopened = SQLiteEpisodeBackend(path)
    await reopened.configure()
    try:
        receipt = await reopened.apply_review(_command("episode-1", outcome_id="crash-before-commit"))
        assert receipt.status == "applied"
    finally:
        await reopened.close()

    # Crash after commit: the child commits and exits before its acknowledgement reaches anyone.
    lost_ack = _command("episode-2", outcome_id="lost-ack")
    committing = context.Process(target=_apply_without_ack, args=(str(path), lost_ack.model_dump(mode="json")))
    committing.start()
    committing.join(30)
    assert committing.exitcode == 0

    replayed = SQLiteEpisodeBackend(path)
    await replayed.configure()
    try:
        receipt = await replayed.apply_review(lost_ack)
        assert receipt.status == "duplicate"
        assert receipt.apply_revision == 1
    finally:
        await replayed.close()
    assert await _count(path, "SELECT COUNT(*) FROM reviews WHERE outcome_id = ?", ("lost-ack",)) == 1


@pytest.mark.asyncio
async def test_citation_crosses_process_boundary(tmp_path: Path) -> None:
    """Verify an exposure cited in a child process admits a review from the parent over one database."""
    path = tmp_path / "cross-process-citation.sqlite"
    await _seed(path, [_episode("episode-a"), _episode("episode-b")])
    context = mp.get_context("spawn")
    citing = context.Process(target=_cite_in_child, args=(str(path), ["episode-a"], "exposure-a"))
    citing.start()
    citing.join(30)
    assert citing.exitcode == 0

    signal_ = _command("episode-a", outcome_id="cross-process").signal
    backend = SQLiteEpisodeBackend(path)
    await backend.configure()
    try:
        store = EpisodicMemoryStore(backend, default_ttl_days=0)
        receipts = await store.review(["episode-a"], signal_, namespace=_NAMESPACE, exposure_id="exposure-a")
        assert [receipt.status for receipt in receipts] == ["applied"]
        with pytest.raises(ValueError, match="scope or delivered exposure is unavailable"):
            await store.review(["episode-b"], signal_, namespace=_NAMESPACE, exposure_id="exposure-a")
    finally:
        await backend.close()


@pytest.mark.asyncio
async def test_archive_replay_after_export_failure(tmp_path: Path) -> None:
    """Verify review evidence remains replayable after episode TTL cleanup and export failure."""
    path = tmp_path / "archive.sqlite"
    expired = datetime.now(timezone.utc) - timedelta(days=1)
    await _seed(path, [_episode("episode-1", expires_at=expired)])
    command = _command("episode-1", outcome_id="archived-outcome")

    backend = SQLiteEpisodeBackend(path)
    await backend.configure()
    try:
        assert (await backend.apply_review(command)).status == "applied"
        # A real failed export (the destination directory does not exist) is reported and loses nothing.
        namespace = MemoryNamespace(tenant_id="tenant-a", agent_id="agent-a", user_id="user-a", session_id="session-a")
        store = EpisodicMemoryStore(backend, default_ttl_days=0)
        destination = path.parent / "missing-directory" / "reviews.json"
        with pytest.raises(ExportError):
            await export_reviews(namespace=namespace, destination=destination, store=store)
        assert not destination.exists()
        assert await backend.delete_expired() == 1
        cursor = await backend._db.execute("SELECT payload FROM reviews WHERE dedupe_key = ?", (command.dedupe_key,))
        row = await cursor.fetchone()
        assert row is not None
        archive = json.loads(row[0])
        assert archive["signal"]["evidence_ref"] == "coder-review/v1/execution/task/attempt"
        # Once the destination is usable, the same committed review is exported after the TTL cleanup.
        exported = destination.parent
        exported.mkdir()
        result = await export_reviews(namespace=namespace, destination=destination, store=store)
        assert result["record_count"] == 1
        assert json.loads(destination.read_text(encoding="utf-8"))["reviews"][0]["dedupe_key"] == command.dedupe_key
    finally:
        await backend.close()

    reopened = SQLiteEpisodeBackend(path)
    await reopened.configure()
    try:
        assert (await reopened.apply_review(command)).status == "duplicate"
    finally:
        await reopened.close()
