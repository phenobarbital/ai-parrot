"""FEAT-1031 regression coverage using temporary state only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from parrot.knowledge.wiki.ledger.events import (
    IssueClosedPayload,
    IssueLinkedPayload,
    IssueUnclaimedPayload,
    LedgerEvent,
)
from parrot.knowledge.wiki.ledger.index import _decode_issue_body, _encode_issue_body
from parrot.knowledge.wiki.ledger.integration import drop_redundant_closes, find_transition_conflicts, merge_batch
from parrot.knowledge.wiki.ledger.resolution_models import IssueExpectation
from parrot.knowledge.wiki.ledger.service import LedgerService

OP = "a" * 64
OTHER_OP = "b" * 64


async def _claimed(tmp_path: Path, actor: str = "agent:one") -> tuple[LedgerService, str]:
    """Open and claim one synthetic issue in a temporary ledger."""
    service = LedgerService.from_dir(tmp_path / "ledger")
    issue_id = await service.open_issue("synthetic", "body", discovered_from="spec:FEAT-0", actor="agent:test")
    assert await service.claim(issue_id, actor)
    return service, issue_id


def _events(service: LedgerService) -> list[LedgerEvent]:
    """Read the temporary log."""
    return [event for event, _ in service.log.iter_events()]


async def _state(service: LedgerService, issue_id: str) -> dict[str, Any]:
    """Return the materialized state."""
    state = await service._issue_state(issue_id)
    assert state is not None
    return state


async def _strip_revision(service: LedgerService, issue_id: str) -> None:
    """Turn a materialized row into a pre-upgrade row."""
    async with service.store.ledger_transaction("test.legacy") as conn:
        async with conn.execute("SELECT body FROM pages WHERE concept_id = ?", (issue_id,)) as cur:
            state = _decode_issue_body((await cur.fetchone())[0])
        del state["lifecycle_event_id"]
        await conn.execute("UPDATE pages SET body = ? WHERE concept_id = ?", (_encode_issue_body(state), issue_id))


async def _close(
    service: LedgerService, issue_id: str, expected: IssueExpectation, operation_id: str = OP, **extra: Any
) -> Any:
    """Apply a guarded close as the closeout actor."""
    return await service.apply_guarded_resolution(
        issue_id,
        expected=expected,
        operation_id=operation_id,
        action="close",
        actor="agent:closeout",
        reason="done",
        **extra,
    )


class TestGuardedResolution:
    """Exercise the acceptance boundaries owned by this task."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("new_owner", ["agent:one", "agent:two"])
    async def test_reassignment_and_aba(self, tmp_path: Path, new_owner: str) -> None:
        """A reclaim by the same or another actor rejects a stale expected revision."""
        service, issue_id = await _claimed(tmp_path)
        expected = await service.issue_expectation(issue_id)
        assert await service.unclaim(issue_id, "retry", "agent:one")
        assert await service.claim(issue_id, new_owner)
        before = len(_events(service))

        result = await _close(service, issue_id, expected)

        assert result.outcome == "conflict"
        assert result.event_id is None
        assert len(_events(service)) == before
        assert (await _state(service, issue_id))["claimed_by"] == new_owner

    @pytest.mark.asyncio
    async def test_links_acknowledgement_and_losing_claim_keep_the_revision(self, tmp_path: Path) -> None:
        """Jira links, acknowledgements and ineffective claims do not advance the lifecycle."""
        service, issue_id = await _claimed(tmp_path)
        expected = await service.issue_expectation(issue_id)
        await service.link_issue(issue_id, IssueLinkedPayload(key="NAV-1", group="unassigned"), "agent:jira")
        await service.acknowledge(issue_id, "known", "human:test")
        service.log.append(
            LedgerEvent(kind="issue.claimed", subject=issue_id, actor="agent:two", payload={"claimed_by": "agent:two"})
        )

        assert await service.issue_expectation(issue_id) == expected
        assert (await _close(service, issue_id, expected, resolved_by="task:TASK-1")).outcome == "applied"
        state = await _state(service, issue_id)
        assert (state["status"], state["closed_by"], state["resolved_by"]) == (
            "closed",
            "agent:closeout",
            "task:TASK-1",
        )

    @pytest.mark.asyncio
    async def test_guarded_unclaim_is_applied_once_even_after_reclaim(self, tmp_path: Path) -> None:
        """A retried unclaim never releases the next claim."""
        service, issue_id = await _claimed(tmp_path)
        expected = await service.issue_expectation(issue_id)

        async def release() -> Any:
            return await service.apply_guarded_resolution(
                issue_id, expected=expected, operation_id=OP, action="unclaim", actor="agent:host", reason="stale"
            )

        first = await release()
        assert first.outcome == "applied"
        assert await service.claim(issue_id, "agent:one")
        retry = await release()

        assert (retry.outcome, retry.event_id) == ("already_applied", first.event_id)
        assert (await _state(service, issue_id))["status"] == "claimed"
        assert [event.kind for event in _events(service)].count("issue.unclaimed") == 1

    @pytest.mark.asyncio
    async def test_append_crash_and_terminal(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """A retry after the append adds no event, survives compaction and preserves other terminal evidence."""
        service, issue_id = await _claimed(tmp_path)
        expected = await service.issue_expectation(issue_id)
        append = service.index._append_durably

        async def append_then_crash(event: LedgerEvent) -> tuple[str, int]:
            await append(event)
            raise RuntimeError("crash after append")

        monkeypatch.setattr(service.index, "_append_durably", append_then_crash)
        with pytest.raises(RuntimeError):
            await _close(service, issue_id, expected)
        monkeypatch.undo()
        closed_id = _events(service)[-1].event_id
        before = len(_events(service))

        retry = await _close(service, issue_id, expected)
        assert (retry.outcome, retry.event_id) == ("already_applied", closed_id)
        assert await service.compact(older_than_days=-1) == 1
        compacted = await _close(service, issue_id, expected)
        assert (compacted.outcome, compacted.event_id) == ("already_applied", closed_id)
        other = await _close(service, issue_id, expected, OTHER_OP)
        assert (other.outcome, other.event_id) == ("already_terminal", closed_id)
        assert "reason=done" in other.detail
        assert len(_events(service)) == before

        await service.index.rebuild()
        state = await _state(service, issue_id)
        assert state["lifecycle_event_id"] == closed_id
        assert state["applied_operations"][OP]["event_id"] == closed_id

    @pytest.mark.asyncio
    async def test_legacy_rows_derive_the_effective_revision(self, tmp_path: Path) -> None:
        """A pre-upgrade row gets its last effective transition, ignoring a losing claim."""
        service, issue_id = await _claimed(tmp_path)
        expected = await service.issue_expectation(issue_id)
        service.log.append(
            LedgerEvent(kind="issue.claimed", subject=issue_id, actor="agent:two", payload={"claimed_by": "agent:two"})
        )
        await service.index.sync()
        await _strip_revision(service, issue_id)

        assert await service.issue_expectation(issue_id) == expected
        await _strip_revision(service, issue_id)
        assert (await _close(service, issue_id, expected)).outcome == "applied"

    @pytest.mark.asyncio
    async def test_unavailable_history_is_unknown(self, tmp_path: Path) -> None:
        """Without readable history nothing is appended and no revision is invented."""
        service, issue_id = await _claimed(tmp_path)
        expected = await service.issue_expectation(issue_id)
        await _strip_revision(service, issue_id)
        path = Path(service.log.path)
        lines = path.read_bytes().splitlines(keepends=True)
        path.write_bytes(b"not json\n" + b"".join(lines))
        await service.index.rebuild()
        await _strip_revision(service, issue_id)
        data = path.read_bytes()

        with pytest.raises(ValueError, match="unavailable"):
            await service.issue_expectation(issue_id)
        assert (await _close(service, issue_id, expected)).outcome == "unknown_revision"
        assert path.read_bytes() == data

    def test_half_specified_guards_are_rejected(self) -> None:
        """Both payloads need the pair; legacy payloads stay valid."""
        expected = IssueExpectation(status="claimed", lifecycle_event_id="0" * 12, claimed_by="agent:one")
        for model, base in (
            (IssueClosedPayload, {"reason": "r", "closed_by": "a"}),
            (IssueUnclaimedPayload, {"reason": "r", "unclaimed_by": "a"}),
        ):
            assert model(**base).operation_id is None
            for extra in ({"operation_id": OP}, {"expected": expected}, {"operation_id": "x", "expected": expected}):
                with pytest.raises(ValidationError):
                    model(**base, **extra)

    @pytest.mark.asyncio
    async def test_legacy_and_delivery(self, tmp_path: Path) -> None:
        """A conflicting guarded delivery remains visible; only the exact applied operation is redundant."""
        service, issue_id = await _claimed(tmp_path)
        expected = await service.issue_expectation(issue_id)
        remote = _events(service)
        assert (await _close(service, issue_id, expected)).outcome == "applied"
        guarded = _events(service)[-1]

        def plan(destination: list[LedgerEvent]) -> Any:
            merged = merge_batch([], [(guarded.model_dump_json().encode(), guarded)])
            return drop_redundant_closes(destination, merged)

        assert find_transition_conflicts(remote, plan(remote).new_events) == []

        def legacy(kind: str, ts: str, **payload: str) -> LedgerEvent:
            return LedgerEvent(kind=kind, subject=issue_id, actor="agent:one", ts=ts, payload=payload)

        closed_elsewhere = [
            *remote,
            legacy("issue.closed", "2099-01-01T00:00:00+00:00", closed_by="agent:one", reason="other"),
        ]
        reclaimed = [
            *remote,
            legacy("issue.unclaimed", "2099-01-01T00:00:00+00:00", unclaimed_by="agent:one", reason="retry"),
            legacy("issue.claimed", "2099-01-02T00:00:00+00:00", claimed_by="agent:one"),
        ]
        for destination in (closed_elsewhere, reclaimed):
            kept = plan(destination)
            assert kept.new_events == [guarded]
            conflicts = find_transition_conflicts(destination, kept.new_events)
            assert [conflict.reason for conflict in conflicts] == ["stale-expectation"]

        applied = plan([*remote, guarded])
        assert (applied.new_events, applied.redundant_closes) == ([], [guarded.event_id])
        retried = LedgerEvent(
            kind=guarded.kind,
            subject=issue_id,
            actor=guarded.actor,
            ts="2099-02-01T00:00:00+00:00",
            payload=guarded.payload,
        )
        dropped = drop_redundant_closes(
            [*remote, guarded], merge_batch([], [(retried.model_dump_json().encode(), retried)])
        )
        assert dropped.redundant_closes == [retried.event_id]
