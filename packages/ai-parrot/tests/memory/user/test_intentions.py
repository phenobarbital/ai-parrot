"""Prospective intention store (FEAT-942 M3) over a real SQLite file."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from parrot.memory.agent_memory.models import MemoryRequestScope
from parrot.memory.user.intentions import IntentionStore, ProspectiveIntention
from parrot.memory.user.models import UserKnowledgeCommand
from parrot.memory.user.store import UserMemoryStore

NOW = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)  # a Monday


def _scope(*, user_id: str | None = "user-1", agent_id: str = "agent-1") -> MemoryRequestScope:
    """Build one trusted request scope."""
    return MemoryRequestScope(
        tenant_id="tenant-1",
        agent_id=agent_id,
        user_id=user_id,
        session_id="session-1",
        turn_id="turn-1",
        identity_provenance="runtime_derived",
    )


async def _create(
    intentions: IntentionStore,
    *,
    scope: MemoryRequestScope,
    event_id: str,
    statement: str,
    due_at: datetime,
    now: datetime = NOW,
) -> str:
    """Create an intention and return its committed id."""
    receipt = await intentions.create(
        scope=scope,
        event_id=event_id,
        statement=statement,
        due_at=due_at,
        now=now,
    )
    assert receipt.status == "applied"
    assert receipt.intention_id is not None
    return receipt.intention_id


async def _reinsert(store: UserMemoryStore, intention: ProspectiveIntention) -> None:
    """Reinsert one previously removed row to exercise suppression on replay."""
    async with store.transaction() as database:
        await database.execute(
            "INSERT INTO user_intentions "
            "(intention_id, tenant_id, agent_id, user_id, due_at, expires_at, updated_at, payload) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                intention.intention_id,
                intention.tenant_id,
                intention.agent_id,
                intention.user_id,
                intention.due_at.isoformat(),
                intention.expires_at.isoformat(),
                intention.updated_at.isoformat(),
                intention.model_dump_json(),
            ),
        )


@pytest.mark.asyncio
async def test_create_validates_due_at(tmp_path: Path) -> None:
    """Naive or past datetime and blank statement raise; valid input is stored in UTC (AC5)."""
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        intentions = IntentionStore(store, grace=timedelta(hours=72))
        with pytest.raises(ValueError, match="timezone-aware"):
            await intentions.create(
                scope=_scope(),
                event_id="naive",
                statement="Review the contract",
                due_at=datetime(2026, 12, 8, 9, 0),
                now=NOW,
            )
        with pytest.raises(ValueError, match="after now"):
            await intentions.create(
                scope=_scope(),
                event_id="past",
                statement="Review the contract",
                due_at=NOW,
                now=NOW,
            )
        with pytest.raises(ValueError, match="1..500"):
            await intentions.create(
                scope=_scope(),
                event_id="blank",
                statement="   ",
                due_at=NOW + timedelta(days=1),
                now=NOW,
            )

        local_due = datetime(2026, 12, 8, 11, 0, tzinfo=timezone(timedelta(hours=2)))
        await _create(
            intentions,
            scope=_scope(),
            event_id="valid",
            statement="  Review the contract  ",
            due_at=local_due,
        )
        opened = await intentions.open(scope=_scope(), now=NOW)

    assert len(opened) == 1
    assert opened[0].statement == "Review the contract"
    assert opened[0].due_at == datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
    assert opened[0].due_at.utcoffset() == timedelta(0)


@pytest.mark.asyncio
async def test_create_is_idempotent_and_capped(tmp_path: Path) -> None:
    """Same event_id -> duplicate; over max_open -> ignored."""
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        intentions = IntentionStore(store, grace=timedelta(hours=72), max_open=1)
        first = await intentions.create(
            scope=_scope(),
            event_id="first",
            statement="First",
            due_at=NOW + timedelta(days=1),
            now=NOW,
        )
        duplicate = await intentions.create(
            scope=_scope(),
            event_id="first",
            statement="A retry cannot replace the original",
            due_at=NOW + timedelta(days=2),
            now=NOW,
        )
        capped = await intentions.create(
            scope=_scope(),
            event_id="second",
            statement="Second",
            due_at=NOW + timedelta(days=2),
            now=NOW,
        )
        opened = await intentions.open(scope=_scope(), now=NOW)

    assert first.status == "applied"
    assert duplicate.status == "duplicate"
    assert duplicate.intention_id == first.intention_id
    assert duplicate.revision == 0
    assert capped.status == "ignored"
    assert [item.statement for item in opened] == ["First"]


@pytest.mark.asyncio
async def test_open_horizon_and_isolation(tmp_path: Path) -> None:
    """Due and upcoming selection; another agent or user sees nothing (AC12)."""
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        intentions = IntentionStore(store, grace=timedelta(days=7))
        near_id = await _create(
            intentions,
            scope=_scope(),
            event_id="near",
            statement="Near",
            due_at=NOW + timedelta(hours=1),
        )
        far_id = await _create(
            intentions,
            scope=_scope(),
            event_id="far",
            statement="Far",
            due_at=NOW + timedelta(days=3),
        )
        current = NOW + timedelta(hours=2)

        due_and_upcoming = await intentions.open(
            scope=_scope(),
            now=current,
            horizon=timedelta(days=1),
        )
        all_open = await intentions.open(scope=_scope(), now=current)
        other_user = await intentions.open(scope=_scope(user_id="user-2"), now=current)
        other_agent = await intentions.open(scope=_scope(agent_id="agent-2"), now=current)

    assert [item.intention_id for item in due_and_upcoming] == [near_id]
    assert [item.intention_id for item in all_open] == [near_id, far_id]
    assert other_user == []
    assert other_agent == []


@pytest.mark.asyncio
async def test_reschedule_complete_cancel(tmp_path: Path) -> None:
    """CAS on revision; rows deleted on complete and cancel (AC7)."""
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        intentions = IntentionStore(store, grace=timedelta(hours=72))
        completed_id = await _create(
            intentions,
            scope=_scope(),
            event_id="complete",
            statement="Complete me",
            due_at=NOW + timedelta(days=1),
        )
        cancelled_id = await _create(
            intentions,
            scope=_scope(),
            event_id="cancel",
            statement="Cancel me",
            due_at=NOW + timedelta(days=2),
        )

        stale_reschedule = await intentions.reschedule(
            completed_id,
            scope=_scope(),
            expected_revision=3,
            due_at=NOW + timedelta(days=4),
            now=NOW,
        )
        rescheduled = await intentions.reschedule(
            completed_id,
            scope=_scope(),
            expected_revision=0,
            due_at=NOW + timedelta(days=4),
            now=NOW,
        )
        stale_complete = await intentions.complete(completed_id, scope=_scope(), expected_revision=0)
        completed = await intentions.complete(completed_id, scope=_scope(), expected_revision=1)
        cancelled = await intentions.cancel(cancelled_id, scope=_scope())
        cancelled_again = await intentions.cancel(cancelled_id, scope=_scope())
        opened = await intentions.open(scope=_scope(), now=NOW)

        async with store.transaction() as database:
            cursor = await database.execute("SELECT COUNT(*) FROM user_intentions")
            row = await cursor.fetchone()
            await cursor.close()

    assert stale_reschedule.status == "conflict"
    assert stale_reschedule.revision == 0
    assert rescheduled.status == "applied"
    assert rescheduled.revision == 1
    assert stale_complete.status == "conflict"
    assert completed.status == "applied"
    assert cancelled.status == "applied"
    assert cancelled_again.status == "ignored"
    assert opened == []
    assert row == (0,)


@pytest.mark.asyncio
async def test_sweep_demotes_to_fact_once(tmp_path: Path) -> None:
    """Expired row -> one explicit fact; a second sweep is a no-op (AC8)."""
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        intentions = IntentionStore(store, grace=timedelta(hours=1))
        await _create(
            intentions,
            scope=_scope(),
            event_id="expired",
            statement="File the report",
            due_at=NOW + timedelta(hours=1),
        )
        sweep_time = NOW + timedelta(hours=2)

        assert await intentions.sweep_expired(scope=_scope(), now=sweep_time) == 1
        assert await intentions.sweep_expired(scope=_scope(), now=sweep_time) == 0
        assert await intentions.open(scope=_scope(), now=sweep_time) == []
        facts = await store.list(scope=_scope())

    assert len(facts) == 1
    assert facts[0].kind == "fact"
    assert facts[0].provenance == "explicit"
    assert facts[0].value == {
        "past_intention": "File the report",
        "due_at": (NOW + timedelta(hours=1)).isoformat(),
    }
    assert facts[0].evidence_refs == ("event:expired",)


def _after_first_transaction(store: UserMemoryStore, monkeypatch: pytest.MonkeyPatch, action) -> None:
    """Run ``action`` once, right after the next ``store.transaction()`` block commits."""
    original = store.transaction

    @asynccontextmanager
    async def racing():
        monkeypatch.setattr(store, "transaction", original)
        async with original() as database:
            yield database
        await action()

    monkeypatch.setattr(store, "transaction", racing)


@pytest.mark.asyncio
async def test_sweep_never_demotes_an_intention_cancelled_mid_sweep(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cancel committed after the sweep listed the row leaves no fact behind."""
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        intentions = IntentionStore(store, grace=timedelta(hours=1))
        intention_id = await _create(
            intentions, scope=_scope(), event_id="raced", statement="File the report", due_at=NOW + timedelta(hours=1)
        )

        async def cancel() -> None:
            assert (await intentions.cancel(intention_id, scope=_scope())).status == "applied"

        _after_first_transaction(store, monkeypatch, cancel)

        assert await intentions.sweep_expired(scope=_scope(), now=NOW + timedelta(hours=3)) == 0
        assert await store.list(scope=_scope()) == []


@pytest.mark.asyncio
async def test_reschedule_mid_sweep_keeps_the_row_and_demotes_the_new_date(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rescheduled row is not demoted early, and its later expiry records the new due date."""
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        intentions = IntentionStore(store, grace=timedelta(hours=1))
        intention_id = await _create(
            intentions, scope=_scope(), event_id="moved", statement="File the report", due_at=NOW + timedelta(hours=1)
        )
        sweep_time = NOW + timedelta(hours=3)
        new_due = sweep_time + timedelta(days=1)

        async def reschedule() -> None:
            moved = await intentions.reschedule(
                intention_id, scope=_scope(), expected_revision=0, due_at=new_due, now=sweep_time
            )
            assert moved.status == "applied"

        _after_first_transaction(store, monkeypatch, reschedule)

        assert await intentions.sweep_expired(scope=_scope(), now=sweep_time) == 0
        assert await store.list(scope=_scope()) == []
        assert await intentions.sweep_expired(scope=_scope(), now=new_due + timedelta(hours=2)) == 1
        facts = await store.list(scope=_scope())

    assert [item.value["due_at"] for item in facts] == [new_due.isoformat()]


@pytest.mark.asyncio
async def test_create_refuses_an_intention_that_could_not_be_demoted(tmp_path: Path) -> None:
    """An over-long evidence ref is rejected up front and stores nothing."""
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        intentions = IntentionStore(store, grace=timedelta(hours=1))
        with pytest.raises(ValueError):
            await intentions.create(
                scope=_scope(), event_id="e" * 300, statement="x", due_at=NOW + timedelta(hours=1), now=NOW
            )
        assert await intentions.open(scope=_scope(), now=NOW) == []


@pytest.mark.asyncio
async def test_one_undemotable_row_does_not_block_the_others(tmp_path: Path) -> None:
    """A stored row that cannot be demoted stays; other expired rows are still demoted."""
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        intentions = IntentionStore(store, grace=timedelta(hours=1))
        await _create(intentions, scope=_scope(), event_id="good", statement="Good", due_at=NOW + timedelta(hours=1))
        good = (await intentions.open(scope=_scope(), now=NOW))[0]
        bad = good.model_copy(update={"intention_id": "ui-bad", "evidence_refs": ("event:" + "e" * 300,)})
        await _reinsert(store, bad)

        assert await intentions.sweep_expired(scope=_scope(), now=NOW + timedelta(hours=3)) == 1
        facts = await store.list(scope=_scope())

    assert [item.value["past_intention"] for item in facts] == ["Good"]


@pytest.mark.asyncio
async def test_sweep_respects_forget_suppression(tmp_path: Path) -> None:
    """A forgotten demoted fact is not recreated by a replayed sweep (AC9)."""
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        intentions = IntentionStore(store, grace=timedelta(hours=1))
        await _create(
            intentions,
            scope=_scope(),
            event_id="forgotten",
            statement="File the report",
            due_at=NOW + timedelta(hours=1),
        )
        original = (await intentions.open(scope=_scope(), now=NOW))[0]
        sweep_time = NOW + timedelta(hours=2)
        assert await intentions.sweep_expired(scope=_scope(), now=sweep_time) == 1
        fact = (await store.list(scope=_scope()))[0]
        forgotten = await store.forget(
            UserKnowledgeCommand(
                event_id="forget-demoted-intention",
                operation="forget",
                knowledge_id=fact.knowledge_id,
                expected_revision=fact.revision,
            ),
            scope=_scope(),
        )
        assert forgotten.status == "applied"

        await _reinsert(store, original)
        assert await intentions.sweep_expired(scope=_scope(), now=sweep_time) == 1

        assert await intentions.open(scope=_scope(), now=sweep_time) == []
        assert await store.list(scope=_scope()) == []


@pytest.mark.asyncio
async def test_virtual_week_scenario(tmp_path: Path) -> None:
    """Seven simulated days with an explicit now: due, rescheduled, completed, cancelled, expired (AC34).

    Original data in the style of PM-Bench's Virtual Week; nothing is vendored (spec §8 Q4).
    """
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        intentions = IntentionStore(store, grace=timedelta(hours=72))
        ids = {
            "complete": await _create(
                intentions,
                scope=_scope(),
                event_id="week-complete",
                statement="Submit the report",
                due_at=NOW + timedelta(days=1),
            ),
            "reschedule": await _create(
                intentions,
                scope=_scope(),
                event_id="week-reschedule",
                statement="Review the contract",
                due_at=NOW + timedelta(days=2),
            ),
            "cancel": await _create(
                intentions,
                scope=_scope(),
                event_id="week-cancel",
                statement="Book the gym",
                due_at=NOW + timedelta(days=3),
            ),
            "expire_day_4": await _create(
                intentions,
                scope=_scope(),
                event_id="week-expire-4",
                statement="Renew the passport",
                due_at=NOW + timedelta(days=1),
            ),
            "expire_day_5": await _create(
                intentions,
                scope=_scope(),
                event_id="week-expire-5",
                statement="Call the bank",
                due_at=NOW + timedelta(days=2),
            ),
        }
        expected = (
            {ids["complete"], ids["expire_day_4"]},
            {ids["expire_day_4"], ids["expire_day_5"]},
            {ids["expire_day_4"], ids["expire_day_5"]},
            {ids["expire_day_4"], ids["expire_day_5"]},
            {ids["expire_day_5"], ids["reschedule"]},
            {ids["reschedule"]},
            {ids["reschedule"]},
        )

        for day in range(7):
            current = NOW + timedelta(days=day)
            if day == 1:
                moved = await intentions.reschedule(
                    ids["reschedule"],
                    scope=_scope(),
                    expected_revision=0,
                    due_at=NOW + timedelta(days=5),
                    now=current,
                )
                assert moved.status == "applied"
                completed = await intentions.complete(ids["complete"], scope=_scope(), expected_revision=0)
                assert completed.status == "applied"
            elif day == 2:
                cancelled = await intentions.cancel(ids["cancel"], scope=_scope())
                assert cancelled.status == "applied"

            await intentions.sweep_expired(scope=_scope(), now=current)
            upcoming = await intentions.open(
                scope=_scope(),
                now=current,
                horizon=timedelta(hours=24),
            )
            assert {item.intention_id for item in upcoming} == expected[day]

        facts = await store.list(scope=_scope())
        fact_values = [item.value for item in facts]
        still_open = await intentions.open(scope=_scope(), now=NOW + timedelta(days=6))

    assert (
        fact_values.count(
            {
                "past_intention": "Renew the passport",
                "due_at": (NOW + timedelta(days=1)).isoformat(),
            }
        )
        == 1
    )
    assert (
        fact_values.count(
            {
                "past_intention": "Call the bank",
                "due_at": (NOW + timedelta(days=2)).isoformat(),
            }
        )
        == 1
    )
    assert len(fact_values) == 2
    assert [item.intention_id for item in still_open] == [ids["reschedule"]]
