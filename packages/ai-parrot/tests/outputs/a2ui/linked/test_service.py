"""FEAT-598 S1/S2/S11 — LinkedSurfaceService (spec §4)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

import parrot.outputs.a2ui.catalog.parrot  # noqa: F401 — registers Chart/etc. under DEFAULT_CATALOG_ID
from parrot.auth.exceptions import AuthorizationRequired
from parrot.auth.permission import build_principal_context
from parrot.outputs.a2ui.catalog import DEFAULT_CATALOG_ID
from parrot.outputs.a2ui.catalog.base import CatalogValidationError
from parrot.outputs.a2ui.linked import executor as executor_mod
from parrot.outputs.a2ui.linked.executor import ExecutionOutcome, SourceOutcome
from parrot.outputs.a2ui.linked.service import LinkedGuardRequired, LinkedSurfaceService, SnapshotError
from parrot.outputs.a2ui.models import Component, CreateSurface, Extensions, SurfaceMetadata

pytestmark = pytest.mark.asyncio


class _FakeGuard:
    """Records authorize_source calls; denies the (source_type, source_id) pairs in `deny`."""

    def __init__(self, deny: set[str] | None = None) -> None:
        self.deny = deny or set()
        self.calls: list[tuple[Any, Any]] = []

    async def authorize_source(self, ctx: Any, resources: Any) -> None:
        self.calls.append((ctx, resources))
        key = f"{resources.source_type}:{resources.source_id}"
        if key in self.deny:
            raise AuthorizationRequired(tool_name="dataplane_authz", message="denied")


@pytest.fixture
def owner():
    return build_principal_context("owner-1", channel="ui_surfaces")


def _sources_payload(linked_source, **changes: object) -> dict:
    """Return a JSON-ready {"activity": <descriptor>} mapping (mirrors test_validate_linked.py)."""
    payload = linked_source.model_dump(mode="json", by_alias=True)
    payload.update(changes)
    return {"activity": payload}


def _envelope(linked_source, **changes: object) -> CreateSurface:
    """Return a structurally-valid Chart surface bound to /activity/rows with one linked source."""
    return CreateSurface(
        surfaceId="linked-service",
        catalogId=DEFAULT_CATALOG_ID,
        components=[
            Component(
                id="root",
                component="Chart",
                type="bar",
                x="day",
                y=["visits"],
                data={"path": "/activity/rows"},
            )
        ],
        dataModel={},
        metadata=SurfaceMetadata(
            extensions=Extensions({"parrot_data_sources": _sources_payload(linked_source, **changes)})
        ),
    )


def _dict_envelope(linked_source, *, data_model: dict | None = None, **changes: object) -> dict:
    """Same envelope as `_envelope`, dumped to the flat by-alias dict shape the service operates on."""
    payload = _envelope(linked_source, **changes).model_dump(mode="json", by_alias=True)
    if data_model is not None:
        payload["dataModel"] = data_model
    return payload


async def test_persist_validates_envelope(owner) -> None:
    """A linked envelope with no root component fails structural validation (AC14)."""
    envelope = CreateSurface(
        surfaceId="linked-invalid",
        components=[],
        dataModel={},
        metadata=SurfaceMetadata(extensions=Extensions({"parrot_data_sources": {"activity": {"placeholder": True}}})),
    )
    service = LinkedSurfaceService(guard=_FakeGuard())
    with pytest.raises(CatalogValidationError):
        await service.validate_for_persistence(envelope, owner_pctx=owner)


async def test_persist_requires_guard_fail_closed(owner, linked_source) -> None:
    """A structurally-valid linked envelope with no guard fails closed (AC14)."""
    envelope = _envelope(linked_source)
    service = LinkedSurfaceService(guard=None)
    with pytest.raises(LinkedGuardRequired):
        await service.validate_for_persistence(envelope, owner_pctx=owner)


async def test_persist_baked_envelope_passthrough(owner) -> None:
    """A baked (non-linked) envelope skips validation and the guard entirely (AC11)."""
    envelope = CreateSurface(surfaceId="baked", components=[], dataModel={})
    service = LinkedSurfaceService(guard=None)
    await service.validate_for_persistence(envelope, owner_pctx=owner)  # no error raised


async def test_persist_owner_slug_execute_denied(owner, linked_source) -> None:
    """One denied (tenant, slug) => AuthorizationRequired, structural validation already passed (S2)."""
    envelope = _envelope(linked_source)
    guard = _FakeGuard(deny={"query_slug:public:epson_field_activity"})
    service = LinkedSurfaceService(guard=guard)
    with pytest.raises(AuthorizationRequired):
        await service.validate_for_persistence(envelope, owner_pctx=owner)
    assert guard.calls  # the guard was actually consulted


async def test_ensure_snapshot_executes_once(owner, linked_source, monkeypatch) -> None:
    """execute_sources runs exactly once and patches rows + snapshot_at into a copy of the envelope (AC8/S1)."""
    envelope = _dict_envelope(linked_source)  # dataModel={} -> no rows/snapshot_at yet
    calls: list[tuple[Any, dict]] = []

    async def _fake_execute_sources(sources, **kwargs):
        calls.append((sources, kwargs))
        return ExecutionOutcome(
            outcomes={
                "activity": SourceOutcome(
                    key="activity", rows=[{"day": "2026-09-01"}], snapshot_at=datetime.now(timezone.utc)
                )
            }
        )

    monkeypatch.setattr(executor_mod, "execute_sources", _fake_execute_sources)
    service = LinkedSurfaceService(guard=_FakeGuard())

    patched = await service.ensure_snapshot(envelope, owner_pctx=owner)

    assert len(calls) == 1
    assert calls[0][1]["pctx"] is owner
    assert calls[0][1]["guard"] is service.guard
    assert patched["dataModel"]["activity"]["rows"] == [{"day": "2026-09-01"}]
    assert patched["metadata"]["extensions"]["parrot_data_sources"]["activity"]["snapshot_at"] is not None
    assert envelope["dataModel"] == {}  # original input left untouched


async def test_ensure_snapshot_failure_raises(owner, linked_source, monkeypatch) -> None:
    """A failing source maps to SnapshotError(503, "tenant_store_unavailable")."""
    envelope = _dict_envelope(linked_source)

    async def _fake_execute_sources(sources, **kwargs):
        return ExecutionOutcome(outcomes={"activity": SourceOutcome(key="activity", error="tenant_store_unavailable")})

    monkeypatch.setattr(executor_mod, "execute_sources", _fake_execute_sources)
    service = LinkedSurfaceService(guard=_FakeGuard())

    with pytest.raises(SnapshotError) as exc_info:
        await service.ensure_snapshot(envelope, owner_pctx=owner)
    assert exc_info.value.status == 503
    assert exc_info.value.code == "tenant_store_unavailable"


async def test_ensure_snapshot_input_untouched_on_failure(owner, linked_source, monkeypatch) -> None:
    """On failure, the caller's input dict is left completely unmodified (S1: nothing is returned for persistence)."""
    envelope = _dict_envelope(linked_source)
    before = {"dataModel": dict(envelope["dataModel"])}

    async def _fake_execute_sources(sources, **kwargs):
        return ExecutionOutcome(outcomes={"activity": SourceOutcome(key="activity", error="data_stage")})

    monkeypatch.setattr(executor_mod, "execute_sources", _fake_execute_sources)
    service = LinkedSurfaceService(guard=_FakeGuard())

    with pytest.raises(SnapshotError):
        await service.ensure_snapshot(envelope, owner_pctx=owner)

    assert envelope["dataModel"] == before["dataModel"]


async def test_refresh_partial_failure_warnings(owner, linked_source, monkeypatch) -> None:
    """A partial failure is reported as a warning, not an error status (S11)."""
    envelope = _dict_envelope(linked_source)
    other = linked_source.model_copy(update={"slug": "other_slug", "target": "/other/rows"})
    envelope["metadata"]["extensions"]["parrot_data_sources"]["other"] = other.model_dump(mode="json", by_alias=True)

    async def _fake_execute_sources(sources, **kwargs):
        return ExecutionOutcome(
            outcomes={
                "activity": SourceOutcome(key="activity", rows=[{"a": 1}], snapshot_at=datetime.now(timezone.utc)),
                "other": SourceOutcome(key="other", error="query_not_found"),
            }
        )

    monkeypatch.setattr(executor_mod, "execute_sources", _fake_execute_sources)
    service = LinkedSurfaceService(guard=_FakeGuard())

    outcome = await service.refresh(envelope, params={}, owner_pctx=owner)

    assert outcome.error_status is None
    assert outcome.error_code is None
    assert any("other" in warning and "query_not_found" in warning for warning in outcome.warnings)
    assert outcome.envelope["dataModel"]["activity"]["rows"] == [{"a": 1}]


async def test_refresh_all_failed_status(owner, linked_source, monkeypatch) -> None:
    """Every source failing signals error_status/error_code so the caller answers accordingly (S11)."""
    envelope = _dict_envelope(linked_source)

    async def _fake_execute_sources(sources, **kwargs):
        return ExecutionOutcome(outcomes={"activity": SourceOutcome(key="activity", error="tenant_not_available")})

    monkeypatch.setattr(executor_mod, "execute_sources", _fake_execute_sources)
    service = LinkedSurfaceService(guard=_FakeGuard())

    outcome = await service.refresh(envelope, params={}, owner_pctx=owner)

    assert outcome.error_status == 404
    assert outcome.error_code == "tenant_not_available"


async def test_refresh_passes_owner_pctx(owner, linked_source, monkeypatch) -> None:
    """refresh() re-authorises and passes owner_pctx + guard through to execute_sources (AC18)."""
    envelope = _dict_envelope(linked_source)
    guard = _FakeGuard()
    captured: dict[str, Any] = {}

    async def _fake_execute_sources(sources, **kwargs):
        captured.update(kwargs)
        return ExecutionOutcome(
            outcomes={
                "activity": SourceOutcome(key="activity", rows=[{"a": 1}], snapshot_at=datetime.now(timezone.utc))
            }
        )

    monkeypatch.setattr(executor_mod, "execute_sources", _fake_execute_sources)
    service = LinkedSurfaceService(guard=guard)

    await service.refresh(envelope, params={"firstdate": "2026-01-01"}, owner_pctx=owner)

    assert guard.calls, "refresh must re-authorise the owner before executing"
    assert captured["pctx"] is owner
    assert captured["guard"] is guard
    assert captured["param_overrides"]["activity"]["firstdate"] == "2026-01-01"


# --- FEAT-972: static (host-served) sources -----------------------------------------------------------------
def _host_payload(**changes: object) -> dict:
    payload = {
        "kind": "host_endpoint",
        "name": "entity:host",
        "endpoint": "/reports/1/host",
        "target": "/host/rows",
    }
    payload.update(changes)
    return payload


_STAMP = "2026-09-01T00:00:00+00:00"


def _static_envelope(linked_source, *, snapshots: bool) -> dict:
    """Dict envelope: slug ``activity`` + host ``host`` + derived ``derived_child`` + slug ``slug_union_view``."""
    activity = linked_source.model_dump(mode="json", by_alias=True)
    host = _host_payload()
    child = {
        "kind": "derived",
        "from": "host",
        "transform": {"ops": [{"op": "limit", "n": 5}]},
        "target": "/derived_child/rows",
    }
    joined = {
        **linked_source.model_dump(mode="json", by_alias=True),
        "transform": {"ops": [{"op": "union", "sources": ["derived_child"]}]},
        "target": "/slug_union_view/rows",
    }
    data_model: dict[str, Any] = {"host": {}, "derived_child": {}, "slug_union_view": {}}
    if snapshots:
        for payload in (host, child, joined):
            payload["snapshot_at"] = _STAMP
        data_model = {
            "host": {"rows": [{"day": "static"}]},
            "derived_child": {"rows": [{"day": "static"}]},
            "slug_union_view": {"rows": [{"day": "static"}]},
        }
    envelope = _dict_envelope(linked_source, data_model=data_model)
    envelope["metadata"]["extensions"]["parrot_data_sources"] = {
        "activity": activity,
        "host": host,
        "derived_child": child,
        "slug_union_view": joined,
    }
    envelope["components"].append({"id": "t", "component": "Chart", "type": "bar", "x": "day", "y": ["v"],
                                   "data": {"path": "/host/rows"}})
    return envelope


async def test_persistence_requires_snapshot_for_static(owner, linked_source) -> None:
    from parrot.outputs.a2ui.catalog.base import HOST_SOURCE_SNAPSHOT_REQUIRED

    service = LinkedSurfaceService(guard=_FakeGuard())
    bare = CreateSurface.model_validate(_static_envelope(linked_source, snapshots=False))
    with pytest.raises(CatalogValidationError) as exc_info:
        await service.validate_for_persistence(bare, owner_pctx=owner)
    issues = exc_info.value.issues
    assert {i["code"] for i in issues} == {HOST_SOURCE_SNAPSHOT_REQUIRED}
    assert {i["path"] for i in issues} == {
        "parrot_data_sources.host",
        "parrot_data_sources.derived_child",
        "parrot_data_sources.slug_union_view",
    }
    pinned = CreateSurface.model_validate(_static_envelope(linked_source, snapshots=True))
    await service.validate_for_persistence(pinned, owner_pctx=owner)


async def test_persistence_never_authorizes_static(owner, linked_source) -> None:
    guard = _FakeGuard()
    service = LinkedSurfaceService(guard=guard)
    pinned = CreateSurface.model_validate(_static_envelope(linked_source, snapshots=True))
    await service.validate_for_persistence(pinned, owner_pctx=owner)
    assert [r.source_id for _, r in guard.calls] == ["public:epson_field_activity"]


async def test_persistence_recipe_backed_host_rejected(owner, linked_source) -> None:
    from parrot.outputs.a2ui.catalog.base import HOST_SOURCE_RECIPE_BACKED

    guard = _FakeGuard()
    service = LinkedSurfaceService(guard=guard)
    pinned = CreateSurface.model_validate(_static_envelope(linked_source, snapshots=True))
    with pytest.raises(CatalogValidationError) as exc_info:
        await service.validate_for_persistence(pinned, owner_pctx=owner, recipe_backed=True)
    assert [i["code"] for i in exc_info.value.issues] == [HOST_SOURCE_RECIPE_BACKED]
    assert exc_info.value.issues[0]["path"] == "parrot_data_sources.host"
    assert guard.calls == []
    # without a host source recipe_backed changes nothing
    await service.validate_for_persistence(_envelope(linked_source), owner_pctx=owner, recipe_backed=True)


async def test_ensure_snapshot_skips_static(owner, linked_source, monkeypatch) -> None:
    envelope = _static_envelope(linked_source, snapshots=True)
    seen: list[list[str]] = []

    async def _fake(sources, **kwargs):
        seen.append(sorted(sources))
        return ExecutionOutcome(
            outcomes={
                "activity": SourceOutcome(
                    key="activity", rows=[{"day": "fresh"}], snapshot_at=datetime.now(timezone.utc)
                )
            }
        )

    monkeypatch.setattr(executor_mod, "execute_sources", _fake)
    guard = _FakeGuard()
    patched = await LinkedSurfaceService(guard=guard).ensure_snapshot(envelope, owner_pctx=owner)
    assert seen == [["activity"]]
    assert [r.source_id for _, r in guard.calls] == ["public:epson_field_activity"]
    assert patched["dataModel"]["activity"]["rows"] == [{"day": "fresh"}]
    for key in ("host", "derived_child", "slug_union_view"):
        assert patched["dataModel"][key] == envelope["dataModel"][key]
        src = patched["metadata"]["extensions"]["parrot_data_sources"][key]
        assert src["snapshot_at"] == _STAMP


async def test_refresh_keeps_static_and_warns(owner, linked_source, monkeypatch) -> None:
    envelope = _static_envelope(linked_source, snapshots=True)

    async def _fake(sources, **kwargs):
        assert sorted(sources) == ["activity"]
        return ExecutionOutcome(
            outcomes={
                "activity": SourceOutcome(
                    key="activity", rows=[{"day": "fresh"}], snapshot_at=datetime.now(timezone.utc)
                )
            }
        )

    monkeypatch.setattr(executor_mod, "execute_sources", _fake)
    service = LinkedSurfaceService(guard=_FakeGuard())
    outcome = await service.refresh(envelope, params={}, owner_pctx=owner)
    assert outcome.error_status is None
    for key in ("host", "derived_child", "slug_union_view"):
        assert outcome.envelope["dataModel"][key] == envelope["dataModel"][key]
        assert f"source {key}: static" in outcome.warnings
    assert sum(1 for w in outcome.warnings if w.endswith(": static")) == 3

    only_static = {k: v for k, v in envelope["metadata"]["extensions"]["parrot_data_sources"].items() if k == "host"}
    envelope["metadata"]["extensions"]["parrot_data_sources"] = only_static

    async def _never(sources, **kwargs):
        return ExecutionOutcome(outcomes={})

    monkeypatch.setattr(executor_mod, "execute_sources", _never)
    outcome = await service.refresh(envelope, params={}, owner_pctx=owner)
    assert outcome.error_status is None and outcome.warnings == ["source host: static"]


@pytest.mark.parametrize("key", ["host", "derived_child", "slug_union_view"])
async def test_fetch_source_static_is_404_without_authorization(owner, linked_source, monkeypatch, key) -> None:
    envelope = _static_envelope(linked_source, snapshots=True)
    calls: list[Any] = []

    async def _fake(sources, **kwargs):
        calls.append(sources)
        return ExecutionOutcome(outcomes={})

    monkeypatch.setattr(executor_mod, "execute_sources", _fake)
    guard = _FakeGuard()
    outcome = await LinkedSurfaceService(guard=guard).fetch_source(envelope, key, params={}, pctx=owner)
    assert (outcome.error_status, outcome.error_code) == (404, "source_not_found")
    assert guard.calls == [] and calls == []


def test_every_persistence_call_passes_recipe_backed() -> None:
    """FEAT-972 fence: every production ``validate_for_persistence(`` call passes ``recipe_backed=``."""
    import ast
    from pathlib import Path

    packages = next(p for p in Path(__file__).resolve().parents if p.name == "packages")
    calls = bad = 0
    for path in packages.glob("*/src/**/*.py"):
        text = path.read_text(encoding="utf-8")
        if "validate_for_persistence" not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
            if name != "validate_for_persistence":
                continue
            calls += 1
            if not any(kw.arg == "recipe_backed" for kw in node.keywords):
                bad += 1
    assert calls >= 3, "the AST walk found fewer than the three known persistence call sites"
    assert bad == 0, f"{bad} validate_for_persistence call(s) without recipe_backed="
