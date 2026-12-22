"""Tests for the backend-independent scheduler model contracts."""

import logging
import uuid
from datetime import datetime, timezone

import pytest

pytest.importorskip("asyncdb")

from pydantic import ValidationError
from parrot.scheduler.models import (
    CodeJobRecord,
    FireContext,
    JobDefinition,
    ServiceSchedule,
    schedule_fingerprint,
    utcnow,
)


def _definition(**overrides: object) -> JobDefinition:
    """Build a valid database-backed job definition."""
    base: dict[str, object] = {
        "schedule_id": str(uuid.uuid4()),
        "backend": "db",
        "target_kind": "service",
        "target_name": "svc",
        "method_name": "run",
        "schedule_type": "interval",
        "schedule_config": {"minutes": 5},
        "misfire_grace_time": 300,
    }
    base.update(overrides)
    return JobDefinition(**base)


def test_utcnow_is_aware() -> None:
    """The scheduler clock always returns an aware UTC datetime."""
    assert utcnow().tzinfo is timezone.utc


@pytest.mark.parametrize("legacy_field", ["agent_name", "is_crew", "scheduler_type"])
def test_definition_rejects_legacy_fields(legacy_field: str) -> None:
    """Hard-cut legacy schedule fields are forbidden."""
    with pytest.raises(ValidationError):
        _definition(**{legacy_field: "legacy"})


@pytest.mark.parametrize("value", [lambda: None, datetime.now(timezone.utc)])
def test_definition_rejects_non_json_metadata(value: object) -> None:
    """Definitions cannot carry process-local values in JSON fields."""
    with pytest.raises(ValidationError, match="metadata"):
        _definition(metadata={"invalid": value})


def test_service_schedule_roundtrip_definition() -> None:
    """Database rows preserve definition fields and leave run state at defaults."""
    definition = _definition(
        target_id="target-1",
        tenant="tenant-1",
        prompt="hello",
        metadata={"answer": 42},
        send_result={"email": "person@example.test"},
        callbacks=[{"name": "notify"}],
        created_by=7,
        created_email="owner@example.test",
    )

    schedule = ServiceSchedule.from_definition(definition)

    assert schedule.to_definition() == definition
    assert schedule.run_count == 0
    assert schedule.last_status is None
    assert schedule.consecutive_failures == 0
    assert ServiceSchedule.Meta.name == "service_scheduler"
    assert "tenant VARCHAR" in ServiceSchedule.__doc__
    assert "scheduler_type" not in ServiceSchedule.__doc__


def test_service_schedule_drops_owner_without_declaring_it() -> None:
    """A migrated ``SELECT *`` row loads without coupling writes to the new column."""
    first_id = uuid.uuid4()
    second_id = uuid.uuid4()
    first = ServiceSchedule(
        schedule_id=first_id,
        target_kind="service",
        target_name="first",
        schedule_type="interval",
        schedule_config={"minutes": 5},
        owner="ai-parrot",
    )
    second = ServiceSchedule(
        schedule_id=second_id,
        target_kind="service",
        target_name="second",
        schedule_type="interval",
        schedule_config={"minutes": 10},
        owner="navapi",
    )

    assert "owner" not in ServiceSchedule.__columns__
    assert not hasattr(first, "owner")
    assert first.schedule_id == first_id
    assert first.target_name == "first"
    assert second.schedule_id == second_id
    assert second.target_name == "second"


def test_service_schedule_rows_keep_their_own_original_values() -> None:
    """The unknown-column filter and the per-row original values work on the same constructor."""
    first_id, second_id = uuid.uuid4(), uuid.uuid4()
    first, second = (
        ServiceSchedule(
            schedule_id=schedule_id,
            target_kind="service",
            target_name=name,
            schedule_type="interval",
            schedule_config={"minutes": 5},
            owner="ai-parrot",
        )
        for schedule_id, name in ((first_id, "first"), (second_id, "second"))
    )

    second.target_name = "renamed-second"
    first.target_name = "renamed-first"

    assert first.old_value("schedule_id") == first_id
    assert second.old_value("schedule_id") == second_id
    assert first.old_value("target_name") == "first"
    assert second.old_value("target_name") == "second"


def test_service_schedule_warns_once_for_other_undeclared_keys(caplog: pytest.LogCaptureFixture) -> None:
    """Unexpected caller typos remain visible without flooding the logs."""
    values = {
        "target_kind": "service",
        "target_name": "svc",
        "schedule_type": "interval",
        "schedule_config": {"minutes": 5},
        "unexpected_test_column": "typo",
    }

    with caplog.at_level("WARNING", logger="parrot.scheduler.models"):
        ServiceSchedule(**values)
        ServiceSchedule(**values)

    warnings = [record for record in caplog.records if "unexpected_test_column" in record.message]
    assert len(warnings) == 1


def test_fingerprint_covers_misfire_and_target_fields() -> None:
    """Every field specified by the fingerprint contract changes the hash."""
    definition = _definition(
        target_id="target-1",
        prompt="prompt",
        metadata={"metadata": 1},
        send_result={"email": "person@example.test"},
        callbacks=[{"name": "notify"}],
    )
    baseline = schedule_fingerprint(definition)
    changes = {
        "target_kind": "agent",
        "target_name": "other",
        "target_id": "target-2",
        "prompt": "other prompt",
        "method_name": "other_method",
        "schedule_type": "cron",
        "schedule_config": {"hour": 8},
        "metadata": {"metadata": 2},
        "send_result": {"email": "other@example.test"},
        "callbacks": [{"name": "other"}],
        "misfire_grace_time": 301,
    }

    for field_name, value in changes.items():
        assert schedule_fingerprint(_definition(**{field_name: value})) != baseline


def test_fire_context_for_fire_matches_claim_key() -> None:
    """Fire IDs use the exact timestamp representation used by the coordinator."""
    scheduled_at = datetime(2026, 10, 8, 12, 0, tzinfo=timezone.utc)

    context = FireContext.for_fire("schedule-1", scheduled_at, run_now=True)

    assert context.fire_id == f"schedule-1:{scheduled_at.isoformat()}"
    assert context.scheduled_at is scheduled_at
    assert context.run_now is True


async def _method() -> None:
    """Provide a callable for a process-local code job record."""


def test_code_job_record_to_definition_has_no_callable() -> None:
    """Code records expose data only and never serialize their bound callable."""
    record = CodeJobRecord(
        job_id="auto_service_run",
        target_name="service",
        method_name="run",
        method=_method,
        schedule_type="interval",
        schedule_config={"minutes": 5},
        callbacks=[{"name": "notify"}],
    )

    definition = record.to_definition()

    assert definition.backend == "code"
    assert definition.target_kind == "service"
    assert "method" not in definition.model_dump()


class _RawConnection:
    """Record the statements asyncdb's pg driver sends."""

    def __init__(self) -> None:
        self.sql: list[str] = []

    async def execute(self, sentence: str) -> str:
        self.sql.append(sentence)
        return "DELETE 1"

    async def prepare(self, sentence: str) -> "_RawConnection":
        self.sql.append(sentence)
        return self

    async def fetchrow(self, *_args: object, **_kwargs: object) -> None:
        return None

    def get_statusmsg(self) -> str:
        return "UPDATE 1"


@pytest.mark.parametrize("write", ["_delete_", "_update_"])
async def test_service_schedule_writes_address_their_own_row(write: str) -> None:
    """update()/delete() must filter on the instance's key, not the first row ever built."""
    pg = pytest.importorskip("asyncdb.drivers.pg").pg
    first = ServiceSchedule.from_definition(_definition())
    second = ServiceSchedule.from_definition(_definition())
    driver = pg.__new__(pg)
    driver._connection = _RawConnection()
    driver._logger = logging.getLogger(__name__)

    await getattr(driver, write)(second)

    condition = driver._connection.sql[0].split("WHERE", 1)[1]
    assert str(second.schedule_id) in condition
    assert str(first.schedule_id) not in condition
