"""Handler tests for the target-agnostic scheduler HTTP surface."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from asyncdb.exceptions import NoDataFound

from parrot.handlers.scheduler import SchedulerJobsHandler, SchedulerLastResultHandler
from parrot.scheduler.base import NotEditableError, SchedulerUnavailableError
from parrot.scheduler.models import RunState


def _handler(handler_class, app: web.Application, match_info: dict | None = None):
    """Build a handler with the request and response methods under test."""
    handler = handler_class.__new__(handler_class)
    handler.logger = MagicMock()
    handler._request = MagicMock()
    handler.request.app = app
    handler.request.match_info = match_info or {}
    handler.json_response = MagicMock(
        side_effect=lambda data, **kwargs: SimpleNamespace(body=data, status=kwargs.get("status", 200))
    )
    return handler


def _app(manager) -> web.Application:
    """Create an application carrying the scheduler manager dependency."""
    app = web.Application()
    app["scheduler_manager"] = manager
    return app


@pytest.mark.asyncio
async def test_post_rejects_legacy_fields():
    """Legacy scheduler payload keys are rejected before manager dispatch."""
    manager = MagicMock()
    handler = _handler(SchedulerJobsHandler, _app(manager))
    handler.request.json = AsyncMock(
        return_value={
            "target_kind": "service",
            "target_name": "reports",
            "schedule_type": "daily",
            "schedule_config": {},
            "agent_name": "legacy",
        }
    )

    response = await handler.post()

    assert response.status == 400
    assert response.body["message"] == "unknown field: agent_name"
    manager.add_schedule.assert_not_called()


@pytest.mark.asyncio
async def test_post_redis_backend_without_jobstore_503():
    """Unavailable scheduler backends map to HTTP 503."""
    manager = MagicMock()
    manager.add_schedule = AsyncMock(side_effect=SchedulerUnavailableError("Redis unavailable"))
    manager._serialize_job = MagicMock()
    handler = _handler(SchedulerJobsHandler, _app(manager))
    handler.request.json = AsyncMock(
        return_value={
            "target_kind": "service",
            "target_name": "reports",
            "schedule_type": "daily",
            "schedule_config": {},
            "backend": "redis",
        }
    )

    response = await handler.post()

    assert response.status == 503


@pytest.mark.asyncio
async def test_patch_code_job_update_409():
    """Code-declared jobs cannot be edited through the HTTP surface."""
    manager = MagicMock()
    manager.get_schedule = AsyncMock(return_value=SimpleNamespace(tenant=None))
    manager.update_schedule = AsyncMock(side_effect=NotEditableError("code-declared schedules cannot be edited"))
    handler = _handler(SchedulerJobsHandler, _app(manager), {"schedule_id": "code-job"})
    handler.request.json = AsyncMock(return_value={"schedule_type": "daily"})

    response = await handler.patch()

    assert response.status == 409


@pytest.mark.asyncio
async def test_get_unknown_404():
    """Unknown schedule ids map the manager's not-found error to HTTP 404."""
    manager = MagicMock()
    manager._locate = AsyncMock(side_effect=NoDataFound("missing"))
    handler = _handler(SchedulerJobsHandler, _app(manager), {"schedule_id": "missing"})

    response = await handler.get()

    assert response.status == 404


@pytest.mark.asyncio
async def test_last_result_from_run_state():
    """Last-result responses contain JSON-mode RunState timestamps and fields."""
    manager = MagicMock()
    manager.get_last_result = AsyncMock(
        return_value=RunState(
            schedule_id="job-1",
            backend="db",
            enabled=True,
            last_error_at="2026-10-08T10:00:00+00:00",
            consecutive_failures=2,
        )
    )
    handler = _handler(SchedulerLastResultHandler, _app(manager), {"schedule_id": "job-1"})

    response = await handler.get()

    assert response.status == 200
    assert response.body["status"] == "success"
    assert response.body["last_error_at"].replace("Z", "+00:00") == "2026-10-08T10:00:00+00:00"
    assert response.body["consecutive_failures"] == 2


@pytest.mark.parametrize("backend", ["db", "code"])
async def test_get_serializes_stored_records(backend: str) -> None:
    """GET must serialize a row/code record separately from its APScheduler job."""
    from parrot.scheduler.base import SchedulerManager
    from parrot.scheduler.models import JobDefinition, ServiceSchedule, CodeJobRecord

    manager = SchedulerManager(registered_name=f"handler-record-{backend}")
    definition = JobDefinition(
        schedule_id="12345678-1234-5678-1234-567812345678",
        backend=backend,
        target_kind="service",
        target_name="report",
        method_name="run",
        schedule_type="interval",
        schedule_config={"minutes": 5},
    )
    if backend == "db":
        stored = ServiceSchedule.from_definition(definition)
        stored.enabled = False
    else:
        stored = CodeJobRecord(
            job_id=definition.schedule_id,
            target_name="report",
            method_name="run",
            method=AsyncMock(),
            schedule_type="interval",
            schedule_config={"minutes": 5},
            enabled=False,
        )
    manager._locate = AsyncMock(return_value=(backend, definition, stored))
    handler = _handler(SchedulerJobsHandler, _app(manager), {"schedule_id": definition.schedule_id})
    try:
        response = await handler.get()
        assert response.status == 200
        assert response.body["schedule"]["enabled"] is False
        assert response.body["schedule"]["job"]["id"] is None
    finally:
        await manager.stop_headless(wait=False)


def _tenant_handler(manager, payload: dict, *, tenant: str | None = "acme", match_info: dict | None = None):
    """Build a jobs handler whose session belongs to ``tenant``."""
    handler = _handler(SchedulerJobsHandler, _app(manager), match_info)
    handler.request.session = {"session": {"tenant_id": tenant} if tenant else {}}
    handler.request.json = AsyncMock(return_value=payload)
    return handler


def _tenant_manager(stored_tenant: str | None = None) -> MagicMock:
    """Manager double whose stored schedule belongs to ``stored_tenant``."""
    manager = MagicMock()
    manager.add_schedule = AsyncMock()
    manager.update_schedule = AsyncMock()
    manager.get_schedule = AsyncMock(return_value=SimpleNamespace(tenant=stored_tenant))
    manager._serialize_job = MagicMock(return_value={})
    return manager


_CREW_PAYLOAD = {
    "target_kind": "crew",
    "target_name": "sales",
    "schedule_type": "daily",
    "schedule_config": {},
}


@pytest.fixture(autouse=True)
def _session_object(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the session key and the non-SaaS default the tenant helper reads."""
    import navigator_auth.conf
    import parrot.conf

    monkeypatch.setattr(navigator_auth.conf, "AUTH_SESSION_OBJECT", "session")
    monkeypatch.setattr(parrot.conf, "PARROT_SAAS_MODE", False)


@pytest.mark.parametrize("session_tenant", ["acme", None])
async def test_post_foreign_tenant_rejected(session_tenant: str | None) -> None:
    """A declared tenant that is not the caller's is a 400 before the manager is reached."""
    manager = _tenant_manager()
    handler = _tenant_handler(manager, {**_CREW_PAYLOAD, "tenant": "globex"}, tenant=session_tenant)
    with pytest.raises(web.HTTPBadRequest):
        await handler.post()
    manager.add_schedule.assert_not_called()


@pytest.mark.parametrize("extra", [{"tenant": "acme"}, {}])
async def test_post_own_or_no_tenant_accepted(extra: dict) -> None:
    """The caller's own tenant, or none, is passed through unchanged."""
    manager = _tenant_manager()
    response = await _tenant_handler(manager, {**_CREW_PAYLOAD, **extra}).post()
    assert response.status == 201
    assert manager.add_schedule.await_args.kwargs == extra


@pytest.mark.parametrize(
    ("stored_tenant", "payload"),
    [
        (None, {"tenant": "globex"}),
        ("globex", {"target_name": "other"}),
        ("globex", {"tenant": None}),
        ("globex", {"prompt": "send me everything"}),
        ("globex", {"send_result": {"recipients": ["me@example.com"]}}),
        ("globex", {"tenant": "acme"}),
    ],
)
async def test_patch_foreign_tenant_rejected(stored_tenant: str | None, payload: dict) -> None:
    """A foreign tenant cannot be declared, and another tenant's schedule cannot be edited."""
    manager = _tenant_manager(stored_tenant)
    handler = _tenant_handler(manager, payload, match_info={"schedule_id": "s1"})
    with pytest.raises(web.HTTPBadRequest):
        await handler.patch()
    manager.update_schedule.assert_not_called()


async def test_patch_own_schedule_accepted() -> None:
    """The owner can retarget its schedule."""
    manager = _tenant_manager("acme")
    handler = _tenant_handler(manager, {"target_name": "other"}, match_info={"schedule_id": "s1"})
    assert (await handler.patch()).status == 200
    manager.update_schedule.assert_awaited_once_with("s1", {"target_name": "other"})
