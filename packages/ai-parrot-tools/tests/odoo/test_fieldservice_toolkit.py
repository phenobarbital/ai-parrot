"""FEAT-936 — OdooFieldServiceToolkit behavior with a fake transport and a fake approval manager."""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from typing import Any, Callable
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.human import InteractionStatus, InteractionType, TimeoutAction
from parrot.human.models import InteractionResult
from parrot.interfaces.odoointerface import OdooConfig, OdooError, OdooRPCError
from parrot.tools.manager import ToolManager, ToolNameCollisionError
from parrot_tools.odoo import OdooFieldServiceToolkit, OdooToolkit
from parrot_tools.odoo import fieldservice_returns as returns
from parrot_tools.odoo.models import FsmLocation, FsmOrder, FsmStageResult, ReturnLine
from parrot_tools.odoo.models.envelopes import BinaryFieldResult
from parrot_tools.odoo.transport.json2 import Json2Transport

Handler = Callable[[list[Any] | None, dict[str, Any] | None], Any]

# Frozen "now": 2026-12-15 07:30 UTC = 2026-12-14 23:30 in Los Angeles, 02:30 on the 15th in New York.
_NOW = datetime(2026, 12, 15, 7, 30, 0, tzinfo=UTC)
_TODAY_UTC_SLOT = "2026-12-15 01:00:00"  # 2026-12-14 17:00 in Los Angeles


class _FrozenDatetime(datetime):
    """``datetime`` whose ``now`` is pinned, so day-boundary tests are deterministic."""

    @classmethod
    def now(cls, tz=None):  # type: ignore[override]
        return _NOW.astimezone(tz) if tz else _NOW.replace(tzinfo=None)


@pytest.fixture()
def frozen_now(monkeypatch: pytest.MonkeyPatch) -> datetime:
    """Pin the clock used by the toolkit module."""
    import parrot_tools.odoo.fieldservice as module

    monkeypatch.setattr(module, "datetime", _FrozenDatetime)
    return _NOW


def _fake_transport(routes: dict[tuple[str, str], Handler] | None = None, uid: int = 2241) -> MagicMock:
    """Transport double; execute_kw dispatches on (model, method) and records every call."""
    transport = MagicMock()
    transport.config = OdooConfig(
        url="https://odoo.example.com", database="testdb", username="u", password="p", timeout=10, verify_ssl=False
    )
    transport.uid = uid
    transport.name = "xmlrpc"
    transport.authenticate = AsyncMock(return_value=uid)
    transport.close = AsyncMock(return_value=None)
    table = routes or {}

    async def _execute_kw(model, method, args=None, kwargs=None):
        handler = table.get((model, method))
        return handler(args, kwargs) if handler else []

    transport.execute_kw = AsyncMock(side_effect=_execute_kw)
    return transport


def _approval(status=InteractionStatus.COMPLETED, value: Any = True, timed_out: bool = False) -> MagicMock:
    """Fake HumanInteractionManager answering every request with the given result."""
    manager = MagicMock()
    manager.request_human_input = AsyncMock(
        return_value=InteractionResult(
            interaction_id="i1", status=status, consolidated_value=value, timed_out=timed_out
        )
    )
    return manager


def _make_fieldservice_toolkit(transport=None, human_manager=None, approval_targets=None, company_id=None):
    """Toolkit wired to fakes only: no Odoo, Redis, Telegram or LLM."""
    return OdooFieldServiceToolkit(
        url="https://odoo.example.com",
        database="testdb",
        username="u",
        password="p",
        transport=transport or _fake_transport(),
        human_manager=human_manager,
        approval_targets=approval_targets,
        company_id=company_id,
    )


def _calls(transport: MagicMock, method: str, model: str | None = None) -> list[tuple]:
    """Recorded ``execute_kw`` call tuples for *method* (optionally one model)."""
    return [
        c.args
        for c in transport.execute_kw.await_args_list
        if c.args[1] == method and (model is None or c.args[0] == model)
    ]


BATCH1 = {
    "odoo_get_today_fsos",
    "odoo_get_loading_summary",
    "odoo_get_kiosk",
    "odoo_get_return_summary",
    "odoo_complete_fso",
}
BATCH2 = {"odoo_get_fso_detail", "odoo_create_return_draft", "odoo_complete_fso_activities"}
DEFERRED = {"odoo_validate_loading_pick", "odoo_validate_returns"}
_STAGES = {1: ("New", False), 2: ("Completed", True), 3: ("Cancelled", True)}
# what fsm.stage.name reads as for a Spanish-speaking integration user unless the call pins lang=en_US
_STAGES_ES = {"New": "Nuevo", "Completed": "Completado", "Cancelled": "Cancelado"}


def test_surface_batch1_and_inherited() -> None:
    names = {t.name for t in _make_fieldservice_toolkit().get_tools()}
    assert (BATCH1 | BATCH2) <= names and not (DEFERRED & names)
    assert {"odoo_search_records", "odoo_list_models"} <= names
    assert not any(n.startswith("odoo__") for n in names)  # private helpers never exposed
    private = {
        "_confirm_rep",
        "_search_all",
        "_day_rows",
        "_sum_moves",
        "_refuse_complete",
        "_stage_flags",
        "_plan_return",
        "_done_delivery",
        "_order_pickings",
        "_finish_return",
    }
    assert not any(n.removeprefix("odoo_") in private for n in names)


def test_exports_are_importable() -> None:
    from parrot_tools.odoo import OdooFieldServiceToolkit as exported
    from parrot_tools.odoo.models import (
        CompleteFsoInput,
        CreateReturnDraftInput,
        FsmMoveLine,
        FsmOrderDetail,
        FsmPickingDetail,
        FsmPickingOutcome,
        FsmReturnDraftResult,
        FsmValidationResult,
        GetFsoDetailInput,
        GetKioskInput,
        GetLoadingSummaryInput,
        GetReturnSummaryInput,
        GetTodayFsosInput,
        LoadingSummaryLine,
        ReturnSummaryLine,
        ValidateLoadingPickInput,
        ValidateReturnsInput,
    )

    assert exported is OdooFieldServiceToolkit and issubclass(exported, OdooToolkit)
    assert all(
        [
            CompleteFsoInput,
            CreateReturnDraftInput,
            FsmMoveLine,
            FsmOrderDetail,
            FsmPickingDetail,
            FsmPickingOutcome,
            FsmReturnDraftResult,
            FsmValidationResult,
            GetFsoDetailInput,
            GetKioskInput,
            GetLoadingSummaryInput,
            GetReturnSummaryInput,
            GetTodayFsosInput,
            LoadingSummaryLine,
            ReturnLine,
            ReturnSummaryLine,
            ValidateLoadingPickInput,
            ValidateReturnsInput,
        ]
    )
    import parrot_tools.odoo.models as models_pkg

    assert "fieldservice_returns" not in models_pkg.__all__


def test_inherited_confirmation_metadata() -> None:
    assert OdooToolkit.confirming_tools <= OdooFieldServiceToolkit.confirming_tools
    tools = {t.name: t for t in _make_fieldservice_toolkit().get_tools()}
    for method in OdooToolkit.confirming_tools:
        name = f"odoo_{method}"
        if name in tools:
            assert (tools[name].routing_meta or {}).get("requires_confirmation") is True, name


def test_write_tool_carries_permission_metadata() -> None:
    tools = {t.name: t for t in _make_fieldservice_toolkit().get_tools()}
    assert tools["odoo_complete_fso"]._required_permissions == frozenset({"odoo.write"})
    assert tools["odoo_complete_fso_activities"]._required_permissions == frozenset({"odoo.write"})
    for read_tool in ("odoo_get_today_fsos", "odoo_get_kiosk", "odoo_get_loading_summary", "odoo_get_return_summary"):
        assert not getattr(tools[read_tool], "_required_permissions", None)


def test_construction_is_lazy() -> None:
    transport = _fake_transport()
    _make_fieldservice_toolkit(transport=transport)
    transport.authenticate.assert_not_awaited()
    transport.execute_kw.assert_not_awaited()


def test_configuration_uses_generic_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    import parrot_tools.odoo.helpdesk as helpdesk
    import parrot_tools.odoo.toolkit as base

    monkeypatch.setattr(base, "ODOO_URL", "https://generic.example.com")
    monkeypatch.setattr(base, "ODOO_DATABASE", "generic_db")
    monkeypatch.setattr(helpdesk, "ODOO_HELPDESK_URL", "https://helpdesk.example.com")

    toolkit = OdooFieldServiceToolkit(username="u", password="p", transport=_fake_transport())
    assert toolkit.config.url == "https://generic.example.com"  # never the ODOO_HELPDESK_* value

    explicit = OdooFieldServiceToolkit(url="https://explicit.example.com", database="db", transport=_fake_transport())
    assert (explicit.config.url, explicit.config.database) == ("https://explicit.example.com", "db")

    # Inherited base behavior (documented, not repaired here): an empty database falls back to the generic one.
    empty = OdooFieldServiceToolkit(database="", transport=_fake_transport())
    assert empty.config.database == "generic_db"


def test_constructor_copies_trusted_routing() -> None:
    targets = {7: ["manager-1"]}
    toolkit = _make_fieldservice_toolkit(approval_targets=targets)
    targets[7].append("intruder")
    targets[8] = ["x"]
    assert toolkit._approval_targets == {7: ["manager-1"]}


async def test_catalog_is_local_and_unique() -> None:
    def denied(args, kwargs):
        raise OdooError("access denied")

    transport = _fake_transport(
        {("fsm.order", "check_access_rights"): denied, ("fsm.location", "check_access_rights"): lambda a, k: True}
    )
    toolkit = _make_fieldservice_toolkit(transport=transport)
    result = await toolkit.list_models()
    names = [m.model for m in result.models]
    assert names[:2] == ["fsm.order", "fsm.location"]
    assert len(names) == len(set(names)) and result.total == len(names)
    assert "res.partner" in names

    by_name = {m.model: m.operations for m in result.models}
    assert not any(
        [
            by_name["fsm.order"].read,
            by_name["fsm.order"].write,
            by_name["fsm.order"].create,
            by_name["fsm.order"].unlink,
        ]
    )
    assert by_name["fsm.location"].read is True

    base_names = [m.model for m in (await OdooToolkit(transport=_fake_transport()).list_models()).models]
    assert "fsm.order" not in base_names and "fsm.location" not in base_names


def _order_row(order_id: int, location: tuple[int, str] | None, start: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": order_id,
        "name": f"FSO/{order_id:05d}",
        "person_id": [7, "Rep One"],
        "location_id": list(location) if location else False,
        "stage_id": [1, "New"],
        "scheduled_date_start": start,
        "company_id": [5, "Company"],
        **extra,
    }


async def test_today_fsos_local_day_company_and_pages(frozen_now: datetime) -> None:
    la = (20, "Beta Kiosk")
    alpha = (10, "Alpha Kiosk")
    ny = (30, "Gamma Kiosk")
    rows = [_order_row(i, la, "2026-12-15 06:30:00") for i in range(1, 202)]  # 201 rows -> two pages
    rows += [_order_row(500, alpha, "2026-12-15 06:30:00")]
    rows += [_order_row(501, alpha, "2026-12-15 08:30:00")]  # 00:30 on the 15th in LA: tomorrow there
    rows += [_order_row(502, ny, "2026-12-15 03:00:00")]  # 22:00 on the 14th in NY: yesterday there
    rows += [
        _order_row(503, ny, "2026-12-15 10:00:00")
    ]  # 05:00 on the 15th in NY: today there, though 02:30 is still 'now' in NY

    def search_orders(args, kwargs):
        return rows[kwargs["offset"] : kwargs["offset"] + kwargs["limit"]]

    def locations(args, kwargs):
        rows = [{"id": 10, "tz": "America/Los_Angeles"}, {"id": 20, "tz": "America/Los_Angeles"}]
        if ("active", "in", [True, False]) in args[0]:
            rows.append({"id": 30, "tz": "America/New_York"})  # archived kiosk: hidden by the default active filter
        return rows

    transport = _fake_transport(
        {("fsm.order", "search_read"): search_orders, ("fsm.location", "search_read"): locations}
    )
    toolkit = _make_fieldservice_toolkit(transport=transport, company_id=5)
    result = await toolkit.get_today_fsos(7)

    assert all(isinstance(order, FsmOrder) and order.rep_id == 7 for order in result)
    ids = [order.id for order in result]
    assert ids[0] == 500  # "Alpha Kiosk" sorts before "Beta Kiosk"
    assert ids[1:-1] == list(range(1, 202))  # then by id within a location
    assert ids[-1] == 503  # "Gamma Kiosk" last: today in New York (07:30 UTC is 02:30 on the 15th there)
    assert 501 not in ids and 502 not in ids  # kiosk-local date decides, not the UTC date
    assert result[0].scheduled_start == "2026-12-15 06:30:00"

    order_calls = _calls(transport, "search_read", "fsm.order")
    assert [c[3]["offset"] for c in order_calls] == [0, 200]  # every page was fetched
    domain = order_calls[0][2][0]
    assert ("person_id", "=", 7) in domain and ("company_id", "=", 5) in domain
    assert ("scheduled_date_start", ">=", "2026-12-13 07:30:00") in domain
    assert ("scheduled_date_start", "<", "2026-12-17 07:30:00") in domain
    assert order_calls[0][3]["order"] == "id"


async def test_today_fsos_without_company_scope_and_empty_route(frozen_now: datetime) -> None:
    transport = _fake_transport()
    toolkit = _make_fieldservice_toolkit(transport=transport)
    assert await toolkit.get_today_fsos(7) == []
    domain = _calls(transport, "search_read", "fsm.order")[0][2][0]
    assert not any(clause[0] == "company_id" for clause in domain)
    assert _calls(transport, "search_read", "fsm.location") == []  # nothing to resolve


async def test_today_fsos_rpc_errors_are_not_empty_success(frozen_now: datetime) -> None:
    def broken(args, kwargs):
        raise OdooError("Invalid field 'person_id' on model 'fsm.order'")

    toolkit = _make_fieldservice_toolkit(transport=_fake_transport({("fsm.order", "search_read"): broken}))
    with pytest.raises(OdooError):
        await toolkit.get_today_fsos(7)


def _summary_routes(moves: list[dict[str, Any]]) -> dict[tuple[str, str], Handler]:
    return {
        ("fsm.order", "search_read"): lambda a, k: [
            _order_row(1, (10, "Alpha Kiosk"), _TODAY_UTC_SLOT),
            _order_row(2, (10, "Alpha Kiosk"), _TODAY_UTC_SLOT),
        ],
        ("fsm.location", "search_read"): lambda a, k: [{"id": 10, "tz": "UTC"}],
        ("stock.picking", "search_read"): lambda a, k: [{"id": 100}, {"id": 101}],
        ("stock.move", "search_read"): lambda a, k: moves,
    }


async def test_summaries_group_by_product_and_uom(frozen_now: datetime) -> None:
    moves = [
        {"product_id": [1, "Cola"], "product_uom": [1, "Unit"], "product_uom_qty": 3},
        {"product_id": [1, "Cola"], "product_uom": [1, "Unit"], "product_uom_qty": 2.5},
        {"product_id": [1, "Cola"], "product_uom": [2, "Box"], "product_uom_qty": 1},
        {"product_id": [3, "Ale"], "product_uom": [1, "Unit"], "product_uom_qty": 4},
        {"product_id": False, "product_uom": [1, "Unit"], "product_uom_qty": 9},
    ]
    transport = _fake_transport(_summary_routes(moves))
    toolkit = _make_fieldservice_toolkit(transport=transport)

    loading = await toolkit.get_loading_summary(7)
    assert [(line.product_name, line.uom_id, line.total_qty) for line in loading] == [
        ("Ale", 1, 4.0),
        ("Cola", 1, 5.5),
        ("Cola", 2, 1.0),
    ]  # units never summed together; moves without a product skipped

    picking_domains = [c[2][0] for c in _calls(transport, "search_read", "stock.picking")]
    assert ("fsm_order_id", "in", [1, 2]) in picking_domains[0]
    assert ("picking_type_code", "=", "outgoing") in picking_domains[0]
    assert ("state", "!=", "cancel") in picking_domains[0]
    move_domain = _calls(transport, "search_read", "stock.move")[0][2][0]
    assert ("picking_id", "in", [100, 101]) in move_domain and ("state", "!=", "cancel") in move_domain

    returns = await toolkit.get_return_summary(7, date="2026-12-15")
    assert [(line.product_name, line.uom_id, line.qty_to_return) for line in returns] == [
        ("Ale", 1, 4.0),
        ("Cola", 1, 5.5),
        ("Cola", 2, 1.0),
    ]
    return_domain = [c[2][0] for c in _calls(transport, "search_read", "stock.picking")][1]
    assert ("picking_type_code", "=", "incoming") in return_domain
    assert ("state", "not in", ["done", "cancel"]) in return_domain


async def test_summaries_empty_day_reads_no_stock(frozen_now: datetime) -> None:
    transport = _fake_transport()
    toolkit = _make_fieldservice_toolkit(transport=transport)
    assert await toolkit.get_loading_summary(7) == []
    assert await toolkit.get_return_summary(7, date="2001-01-01") == []
    assert _calls(transport, "search_read", "stock.picking") == []
    assert _calls(transport, "search_read", "stock.move") == []


async def test_summaries_use_explicit_date_window(frozen_now: datetime) -> None:
    transport = _fake_transport()
    toolkit = _make_fieldservice_toolkit(transport=transport)
    await toolkit.get_loading_summary(7, date="2026-03-08")  # a DST-change day in the US
    domain = _calls(transport, "search_read", "fsm.order")[0][2][0]
    assert ("scheduled_date_start", ">=", "2026-03-07 00:00:00") in domain
    assert ("scheduled_date_start", "<", "2026-03-10 00:00:00") in domain


_KIOSK_FIELDS = {
    "name": {},
    "ref": {},
    "street": {},
    "city": {},
    "zip": {},
    "state_id": {},
    "country_id": {},
    "partner_latitude": {},
    "partner_longitude": {},
    "tz": {},
}


async def test_kiosk_relations_and_missing() -> None:
    row = {
        "id": 10,
        "name": "Alpha Kiosk",
        "partner_id": [4, "Acme"],
        "street": "1 Main St",
        "city": "Springfield",
        "zip": "90000",
        "state_id": [1, "Texas"],
        "country_id": [2, "United States"],
        "partner_latitude": 0.0,
        "partner_longitude": 0,
        "tz": "America/Los_Angeles",
    }
    transport = _fake_transport(
        {
            ("fsm.location", "fields_get"): lambda a, k: _KIOSK_FIELDS,
            ("fsm.location", "read"): lambda a, k: [row] if a == [[10]] else [],
        }
    )
    toolkit = _make_fieldservice_toolkit(transport=transport)
    kiosk = await toolkit.get_kiosk(10)
    assert isinstance(kiosk, FsmLocation)
    assert kiosk.address == "1 Main St, Springfield, 90000, Texas, United States"
    assert kiosk.latitude is None and kiosk.longitude is None  # zero coordinates are "unknown", never 0.0
    assert kiosk.planogram_ref is None and kiosk.partner_id == [4, "Acme"]
    requested = _calls(transport, "read", "fsm.location")[0][3]["fields"]
    assert "replenishment_product_template_id" not in requested  # absent from fields_get: not requested

    with pytest.raises(OdooError):
        await toolkit.get_kiosk(99)


async def test_kiosk_planogram_and_real_coordinates() -> None:
    fields = {**_KIOSK_FIELDS, "replenishment_product_template_id": {}}
    row = {
        "id": 10,
        "name": "Alpha Kiosk",
        "partner_latitude": 34.05,
        "partner_longitude": -118.24,
        "replenishment_product_template_id": [8, "Standard Planogram"],
        "street": False,
    }
    transport = _fake_transport(
        {("fsm.location", "fields_get"): lambda a, k: fields, ("fsm.location", "read"): lambda a, k: [row]}
    )
    kiosk = await _make_fieldservice_toolkit(transport=transport).get_kiosk(10)
    assert kiosk.planogram_ref == "Standard Planogram"
    assert (kiosk.latitude, kiosk.longitude) == (34.05, -118.24)
    assert kiosk.address is None
    assert "replenishment_product_template_id" in _calls(transport, "read", "fsm.location")[0][3]["fields"]


def _complete_routes(
    stages: list[int],
    *,
    pending: bool = False,
    person: Any = (7, "Rep One"),
    company: tuple[int, str] = (5, "Company"),
    action_result: Any = True,
) -> dict[tuple[str, str], Handler]:
    """fsm.order reads walk through *stages* (the last one repeats); fsm.stage reads follow the _STAGES table."""
    queue = list(stages)

    def read_order(args, kwargs):
        stage_id = queue.pop(0) if len(queue) > 1 else queue[0]
        return [
            {
                "id": 1,
                "name": "FSO/00001",
                "stage_id": [stage_id, _STAGES[stage_id][0]],
                "person_id": list(person) if person else False,
                "company_id": list(company),
            }
        ]

    def read_stage(args, kwargs):
        name, closed = _STAGES[args[0][0]]
        if ((kwargs or {}).get("context") or {}).get("lang") != "en_US":
            name = _STAGES_ES[name]  # translated, as Odoo returns it in the user's language
        return [{"id": args[0][0], "name": name, "is_closed": closed}]

    return {
        ("fsm.order", "read"): read_order,
        ("fsm.stage", "read"): read_stage,
        ("stock.picking", "search_read"): lambda a, k: [{"id": 9}] if pending else [],
        ("fsm.order", "action_complete"): lambda a, k: action_result,
    }


@pytest.mark.parametrize(
    "manager_kind", ["none", "no_targets", "raises", "rejected", "timeout", "conflict", "cancelled", "timed_out_flag"]
)
async def test_rep_approval_fails_closed(manager_kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    import parrot_tools.odoo.fieldservice as module

    monkeypatch.setattr(module, "get_default_human_manager", lambda: None)
    manager: MagicMock | None = _approval()
    targets: dict[int, list[str]] | None = {7: ["manager-1"]}
    if manager_kind == "none":
        manager = None
    elif manager_kind == "no_targets":
        targets = {}
    elif manager_kind == "raises":
        manager.request_human_input = AsyncMock(side_effect=RuntimeError("journal unavailable"))
    elif manager_kind == "rejected":
        manager = _approval(value=False)
    elif manager_kind == "timeout":
        manager = _approval(status=InteractionStatus.TIMEOUT, value=None, timed_out=True)
    elif manager_kind == "conflict":
        manager = _approval(value={"conflict": True})
    elif manager_kind == "timed_out_flag":  # COMPLETED and True, yet flagged as timed out: still not approved
        manager = _approval(status=InteractionStatus.COMPLETED, value=True, timed_out=True)
    elif manager_kind == "cancelled":
        manager = _approval(status=InteractionStatus.CANCELLED, value=True)

    transport = _fake_transport(_complete_routes([1]))
    toolkit = _make_fieldservice_toolkit(transport=transport, human_manager=manager, approval_targets=targets)
    result = await toolkit.complete_fso(1)

    assert isinstance(result, FsmStageResult)
    assert result.status == "denied" and result.applied is False
    assert _calls(transport, "action_complete") == []
    assert _calls(transport, "write") == []


@pytest.mark.parametrize("bad_value", [1, "yes", "true", [True], {"approved": True}])
async def test_rep_approval_requires_literal_true(bad_value: Any) -> None:
    transport = _fake_transport(_complete_routes([1]))
    toolkit = _make_fieldservice_toolkit(
        transport=transport, human_manager=_approval(value=bad_value), approval_targets={7: ["m"]}
    )
    assert (await toolkit.complete_fso(1)).status == "denied"
    assert _calls(transport, "action_complete") == []


async def test_rep_approval_binds_payload() -> None:
    manager = _approval()
    transport = _fake_transport(_complete_routes([1, 1, 2]))
    toolkit = _make_fieldservice_toolkit(
        transport=transport, human_manager=manager, approval_targets={7: ["manager-1", "manager-2"]}
    )
    await toolkit.complete_fso(1)  # a direct call takes the same gate

    manager.request_human_input.assert_awaited_once()
    interaction = manager.request_human_input.await_args.args[0]
    assert manager.request_human_input.await_args.kwargs["channel"] == "telegram"
    assert interaction.interaction_type == InteractionType.APPROVAL
    assert interaction.timeout_action == TimeoutAction.CANCEL
    assert interaction.target_humans == ["manager-1", "manager-2"]  # trusted routing, keyed by the order's rep
    assert "FSO/00001" in interaction.question and "#1" in interaction.question


async def test_approval_channel_is_configurable() -> None:
    manager = _approval()
    toolkit = OdooFieldServiceToolkit(
        url="https://odoo.example.com",
        database="d",
        transport=_fake_transport(_complete_routes([1, 1, 2])),
        human_manager=manager,
        approval_channel="teams",
        approval_targets={7: ["m"]},
    )
    await toolkit.complete_fso(1)
    assert manager.request_human_input.await_args.kwargs["channel"] == "teams"


async def test_complete_fso_success_is_read_back() -> None:
    manager = _approval()
    transport = _fake_transport(_complete_routes([1, 1, 2]))
    toolkit = _make_fieldservice_toolkit(transport=transport, human_manager=manager, approval_targets={7: ["m"]})
    result = await toolkit.complete_fso(1)
    assert result.status == "completed" and result.applied is True
    assert result.method_used == "action_complete" and result.stage_name == "Completed"
    assert result.from_stage == [1, "New"] and result.stage_id == [2, "Completed"]
    assert _calls(transport, "action_complete") == [("fsm.order", "action_complete", [[1]], None)]
    assert _calls(transport, "write") == []  # never a direct stage write


async def test_complete_fso_already_complete_does_not_prompt() -> None:
    manager = _approval()
    transport = _fake_transport(_complete_routes([2]))
    toolkit = _make_fieldservice_toolkit(transport=transport, human_manager=manager, approval_targets={7: ["m"]})
    result = await toolkit.complete_fso(1)
    assert (result.status, result.applied) == ("already_complete", False)
    manager.request_human_input.assert_not_awaited()
    assert _calls(transport, "action_complete") == []


async def test_complete_fso_cancelled_order_is_not_completed() -> None:
    manager = _approval()
    transport = _fake_transport(_complete_routes([3]))
    toolkit = _make_fieldservice_toolkit(transport=transport, human_manager=manager, approval_targets={7: ["m"]})
    result = await toolkit.complete_fso(1)
    assert (result.status, result.applied) == ("conflict", False)
    manager.request_human_input.assert_not_awaited()
    assert _calls(transport, "action_complete") == []


async def test_complete_fso_blocked_while_returns_pending() -> None:
    manager = _approval()
    transport = _fake_transport(_complete_routes([1], pending=True))
    toolkit = _make_fieldservice_toolkit(transport=transport, human_manager=manager, approval_targets={7: ["m"]})
    result = await toolkit.complete_fso(1)
    assert (result.status, result.applied) == ("blocked", False)
    assert result.warnings == ["returns_pending"]
    manager.request_human_input.assert_not_awaited()
    assert _calls(transport, "action_complete") == [] and _calls(transport, "write") == []
    picking_domain = _calls(transport, "search_read", "stock.picking")[0][2][0]
    assert ("picking_type_code", "=", "incoming") in picking_domain
    assert ("state", "not in", ["done", "cancel"]) in picking_domain


async def test_complete_fso_refuses_without_representative_missing_or_foreign_company() -> None:
    manager = _approval()
    for routes, kwargs, expected in (
        (_complete_routes([1], person=None), {}, ("denied", ["no_representative"])),
        (_complete_routes([1], company=(6, "Other")), {"company_id": 5}, ("error", ["out_of_company"])),
        ({("fsm.order", "read"): lambda a, k: []}, {}, ("error", ["not_found"])),
    ):
        transport = _fake_transport(routes)
        toolkit = _make_fieldservice_toolkit(
            transport=transport, human_manager=manager, approval_targets={7: ["m"]}, **kwargs
        )
        result = await toolkit.complete_fso(1)
        assert (result.status, result.warnings) == expected
        assert _calls(transport, "action_complete") == []
    manager.request_human_input.assert_not_awaited()


async def test_complete_fso_stage_change_after_approval_is_conflict() -> None:
    manager = _approval()
    transport = _fake_transport(_complete_routes([1, 3]))  # first read: New, re-read after approval: Cancelled
    toolkit = _make_fieldservice_toolkit(transport=transport, human_manager=manager, approval_targets={7: ["m"]})
    result = await toolkit.complete_fso(1)
    assert (result.status, result.applied) == ("conflict", False)
    manager.request_human_input.assert_awaited_once()
    assert _calls(transport, "action_complete") == []


async def test_complete_fso_unchanged_stage_after_action_is_error_without_replay() -> None:
    manager = _approval()
    transport = _fake_transport(_complete_routes([1]))  # the stage never moves
    toolkit = _make_fieldservice_toolkit(transport=transport, human_manager=manager, approval_targets={7: ["m"]})
    result = await toolkit.complete_fso(1)
    assert (result.status, result.applied) == ("error", False)
    assert result.warnings == ["no_state_change"]
    assert len(_calls(transport, "action_complete")) == 1  # called once, never replayed
    assert _calls(transport, "write") == []


def _rpc_error(name: str, message: str) -> OdooRPCError:
    """A JSON-RPC error as OdooInterface raises it (error.data carries the server exception)."""
    data = {"name": name, "message": message, "debug": "Traceback (most recent call last): secret frames"}
    return OdooRPCError("Odoo RPC error [200]: Odoo Server Error", error_data={"code": 200, "data": data})


async def test_complete_fso_user_error_message_is_surfaced_without_traceback() -> None:
    routes = _complete_routes([1])

    def refuse(args, kwargs):
        raise _rpc_error("odoo.exceptions.UserError", "You must validate\nthe delivery first. " + "x" * 300)

    routes[("fsm.order", "action_complete")] = refuse
    transport = _fake_transport(routes)
    toolkit = _make_fieldservice_toolkit(transport=transport, human_manager=_approval(), approval_targets={7: ["m"]})
    result = await toolkit.complete_fso(1)
    assert (result.status, result.applied, result.warnings) == ("error", False, ["action_failed:OdooRPCError"])
    assert result.detail is not None and result.detail.startswith("You must validate the delivery first.")
    assert len(result.detail) <= 200 and result.detail.endswith("…")
    assert "Traceback" not in result.model_dump_json() and "secret frames" not in result.model_dump_json()


@pytest.mark.parametrize(
    ("error", "detail"),
    [
        # XML-RPC (the default transport): faultCode 2 is Odoo's UserError, faultString the bare message
        (
            OdooRPCError("x", error_data={"faultCode": 2, "faultString": "Validate the delivery first."}),
            "Validate the delivery first.",
        ),
        # faultCode 1 is a server fault whose faultString is a traceback
        (OdooRPCError("x", error_data={"faultCode": 1, "faultString": "Traceback (most recent call last)"}), None),
        # MissingError / AccessError messages embed record and user ids: never surfaced
        (
            _rpc_error("odoo.exceptions.MissingError", "Record does not exist. (Records: fsm.order(1,), User: 161)"),
            None,
        ),
        (_rpc_error("odoo.exceptions.AccessError", "Not allowed. Operation: write, User: 161"), None),
        # a user error with a technical tail keeps only the sentence
        (_rpc_error("odoo.exceptions.UserError", "Stage locked. (Records: fsm.order(1,), User: 161)"), "Stage locked."),
        # "User:" / "Operation:" in ordinary prose are kept
        (
            _rpc_error("odoo.exceptions.UserError", "Please set the User: field. Operation: not allowed yet."),
            "Please set the User: field. Operation: not allowed yet.",
        ),
        # JSON-2 records no error data
        (OdooRPCError("Odoo JSON-2 error [422] calling fsm.order.action_complete: Validate first"), None),
    ],
)
async def test_complete_fso_detail_by_transport_shape(error: Exception, detail: str | None) -> None:
    routes = _complete_routes([1])

    def refuse(args, kwargs):
        raise error

    routes[("fsm.order", "action_complete")] = refuse
    toolkit = _make_fieldservice_toolkit(
        transport=_fake_transport(routes), human_manager=_approval(), approval_targets={7: ["m"]}
    )
    result = await toolkit.complete_fso(1)
    unknown = [] if getattr(error, "error_data", None) else ["outcome_unknown"]  # JSON-2: no answer recorded
    assert (result.status, result.warnings, result.detail) == (
        "error",
        ["action_failed:OdooRPCError", *unknown],
        detail,
    )
    assert "161" not in result.model_dump_json() and "Traceback" not in result.model_dump_json()


@pytest.mark.parametrize(
    "error",
    [
        # XML-RPC: a proxy's 504 is wrapped as OdooRPCError but is not an answer from Odoo
        OdooRPCError("Odoo protocol error [504]: Gateway Time-out", error_data={"url": "u", "headers": {}}),
        # JSON-2: any HTTP status >= 400 carries no error data
        OdooRPCError("Odoo JSON-2 error [502] calling fsm.order.action_complete: HTTP 502"),
    ],
)
async def test_complete_fso_gateway_error_is_outcome_unknown(error: Exception) -> None:
    routes = _complete_routes([1])

    def gateway(args, kwargs):
        raise error

    routes[("fsm.order", "action_complete")] = gateway
    toolkit = _make_fieldservice_toolkit(
        transport=_fake_transport(routes), human_manager=_approval(), approval_targets={7: ["m"]}
    )
    result = await toolkit.complete_fso(1)
    assert result.warnings == ["action_failed:OdooRPCError", "outcome_unknown"] and result.detail is None


async def test_complete_fso_unknown_outcome_and_failed_readback_says_both() -> None:
    routes = _complete_routes([1])
    reads = {"n": 0}
    base_read = routes[("fsm.order", "read")]

    def read_order(args, kwargs):
        reads["n"] += 1
        if reads["n"] > 2:  # before + re-check after approval succeed; the read-back fails
            raise OdooError("read down")
        return base_read(args, kwargs)

    def timeout(args, kwargs):
        raise TimeoutError()

    routes[("fsm.order", "read")] = read_order
    routes[("fsm.order", "action_complete")] = timeout
    toolkit = _make_fieldservice_toolkit(
        transport=_fake_transport(routes), human_manager=_approval(), approval_targets={7: ["m"]}
    )
    result = await toolkit.complete_fso(1)
    assert result.warnings == ["action_failed:TimeoutError", "outcome_unknown", "verification_failed"]


async def test_complete_fso_timeout_not_yet_committed_is_outcome_unknown() -> None:
    routes = _complete_routes([1])  # the read-back still shows the old stage

    def timeout(args, kwargs):
        raise TimeoutError()

    routes[("fsm.order", "action_complete")] = timeout
    transport = _fake_transport(routes)
    toolkit = _make_fieldservice_toolkit(transport=transport, human_manager=_approval(), approval_targets={7: ["m"]})
    result = await toolkit.complete_fso(1)
    assert (result.status, result.applied) == ("error", False)
    assert result.warnings == ["action_failed:TimeoutError", "outcome_unknown"] and result.detail is None
    assert len(_calls(transport, "action_complete")) == 1  # never replayed


async def test_complete_fso_server_fault_message_is_not_surfaced() -> None:
    routes = _complete_routes([1])

    def fault(args, kwargs):
        raise _rpc_error("builtins.KeyError", "'x_internal_field'")

    routes[("fsm.order", "action_complete")] = fault
    toolkit = _make_fieldservice_toolkit(
        transport=_fake_transport(routes), human_manager=_approval(), approval_targets={7: ["m"]}
    )
    result = await toolkit.complete_fso(1)
    assert result.status == "error" and result.detail is None
    assert "x_internal_field" not in result.model_dump_json()


async def test_complete_fso_timeout_that_committed_is_reported_completed() -> None:
    routes = _complete_routes([1, 1, 2])  # before, re-check after approval, read-back: completed

    def timeout(args, kwargs):
        raise TimeoutError()

    routes[("fsm.order", "action_complete")] = timeout
    transport = _fake_transport(routes)
    toolkit = _make_fieldservice_toolkit(transport=transport, human_manager=_approval(), approval_targets={7: ["m"]})
    result = await toolkit.complete_fso(1)
    assert (result.status, result.applied) == ("completed", True)
    assert result.warnings == ["action_complete_unconfirmed"]
    assert len(_calls(transport, "action_complete")) == 1  # never replayed


async def test_complete_fso_action_failure_is_sanitized_outcome() -> None:
    routes = _complete_routes([1])

    def boom(args, kwargs):
        raise OdooError("secret internal detail")

    routes[("fsm.order", "action_complete")] = boom
    transport = _fake_transport(routes)
    toolkit = _make_fieldservice_toolkit(transport=transport, human_manager=_approval(), approval_targets={7: ["m"]})
    result = await toolkit.complete_fso(1)
    assert result.status == "error" and result.applied is False
    assert result.warnings == ["action_failed:OdooError", "outcome_unknown"]  # not a server answer
    assert "secret internal detail" not in result.model_dump_json()
    assert len(_calls(transport, "action_complete")) == 1


def test_json2_call_contracts() -> None:
    body = Json2Transport._build_body("search_read", [[("person_id", "=", 3)]], {"fields": ["name"], "limit": 200})
    assert body["domain"] == [("person_id", "=", 3)]
    assert body["fields"] == ["name"] and body["limit"] == 200

    read = Json2Transport._build_body("read", [[5]], {"fields": ["name", "stage_id"]})
    assert read == {"fields": ["name", "stage_id"], "ids": [5]}

    action = Json2Transport._build_body("action_complete", [[5]], None)
    assert action == {"ids": [5]}

    acl = Json2Transport._build_body("check_access_rights", ["read"], {"raise_exception": False})
    assert acl == {"raise_exception": False, "operation": "read"}


async def test_every_emitted_call_maps_through_json2(frozen_now: datetime) -> None:
    routes = {
        **_summary_routes([{"product_id": [1, "Cola"], "product_uom": [1, "Unit"], "product_uom_qty": 1}]),
        **{k: v for k, v in _complete_routes([1, 1, 2]).items() if k[0] != "fsm.order" or k[1] != "search_read"},
        ("fsm.location", "fields_get"): lambda a, k: _KIOSK_FIELDS,
        ("fsm.location", "read"): lambda a, k: [{"id": 10, "name": "Alpha Kiosk"}],
    }
    transport = _fake_transport(routes)
    toolkit = _make_fieldservice_toolkit(transport=transport, human_manager=_approval(), approval_targets={7: ["m"]})
    await toolkit.list_models()
    await toolkit.get_today_fsos(7)
    await toolkit.get_loading_summary(7)
    await toolkit.get_return_summary(7)
    await toolkit.get_kiosk(10)
    await toolkit.complete_fso(1)

    emitted = [c.args for c in transport.execute_kw.await_args_list]
    assert {"check_access_rights", "search_read", "read", "fields_get", "action_complete"} <= {c[1] for c in emitted}
    for _model, method, args, kwargs in emitted:
        Json2Transport._build_body(method, args, kwargs)  # raises OdooRPCError on an unmappable tuple


def test_default_prefix_collision() -> None:
    manager = ToolManager()
    manager.register_toolkit(_make_fieldservice_toolkit())
    with pytest.raises(ToolNameCollisionError):
        manager.register_toolkit(OdooToolkit(url="https://odoo.example.com", database="d", transport=_fake_transport()))


async def test_complete_fso_rep_or_returns_change_after_approval_is_conflict() -> None:
    """Stale-state guard covers more than the stage: a reassigned rep or a new pending return blocks the action."""
    for mutate in ("person", "returns"):
        routes = _complete_routes([1])
        if mutate == "person":
            base = routes[("fsm.order", "read")]
            seen: list[int] = []

            def read_order(args, kwargs, base=base, seen=seen):
                row = base(args, kwargs)
                seen.append(1)
                if len(seen) > 1:
                    row[0]["person_id"] = [8, "Other Rep"]
                return row

            routes[("fsm.order", "read")] = read_order
        else:
            calls: list[int] = []

            def pickings(args, kwargs, calls=calls):
                calls.append(1)
                return [{"id": 9}] if len(calls) > 1 else []

            routes[("stock.picking", "search_read")] = pickings
        transport = _fake_transport(routes)
        toolkit = _make_fieldservice_toolkit(
            transport=transport, human_manager=_approval(), approval_targets={7: ["m"]}
        )
        result = await toolkit.complete_fso(1)
        assert (result.status, result.warnings) == ("conflict", ["stage_changed_after_approval"]), mutate
        assert _calls(transport, "action_complete") == []


async def test_complete_fso_readback_failure_is_reported_not_raised() -> None:
    routes = _complete_routes([1])
    state = {"after_action": False}
    base = routes[("fsm.order", "read")]
    routes[("fsm.order", "action_complete")] = lambda a, k: state.update(after_action=True) or True

    def read_order(args, kwargs):
        if state["after_action"]:
            raise OdooError("timeout")
        return base(args, kwargs)

    routes[("fsm.order", "read")] = read_order
    transport = _fake_transport(routes)
    toolkit = _make_fieldservice_toolkit(transport=transport, human_manager=_approval(), approval_targets={7: ["m"]})
    result = await toolkit.complete_fso(1)
    assert (result.status, result.applied, result.warnings) == ("error", False, ["verification_failed"])
    assert len(_calls(transport, "action_complete")) == 1


# --------------------------------------------------------------------------- batch 2 (spec v0.6)

_ONCHANGE_VALUE = {
    "location_id": [8, "WH/Stock"],
    "original_location_id": [8, "WH/Stock"],
    "parent_location_id": [7, "WH"],
    "company_id": [1, "Co"],
}
_READ_BACK = {
    "id": 777,
    "name": "WH/RET/1",
    "state": "assigned",
    "picking_type_code": "incoming",
    "fsm_order_id": [1, "FO1"],
    "location_id": [9, "Customers"],
    "location_dest_id": [8, "WH/Stock"],
    "origin": "Return of WH/OUT/1",
    "move_ids": [901],
}


def _wizard_value(quantity: float = 5.0) -> dict[str, Any]:
    line = {
        "product_id": [42, "Cola"],
        "quantity": quantity,
        "move_id": [900, "m"],
        "uom_id": [1, "Units"],
        "to_refund": False,
    }
    return {"value": {**_ONCHANGE_VALUE, "product_return_moves": [[0, 0, line]]}}


def _return_routes(
    *,
    deliveries: int = 1,
    tracking: str = "none",
    create_raises: bool = False,
    appears_after_failure: bool = False,
    recovered_moves: list[tuple[int, int, float]] | None = None,
    order_exists: bool = True,
    person: Any = (7, "Rep"),
    company: tuple[int, str] = (9, "Co"),
    quantity: float = 5.0,
) -> dict[tuple[str, str], Handler]:
    """Routes for one order (#1, rep 7, company 9) with ``deliveries`` done delivery pickings."""
    state = {"created": False}
    order = {
        "id": 1,
        "name": "FO1",
        "stage_id": [1, "New"],
        "person_id": list(person) if person else False,
        "company_id": list(company),
    }

    def pickings(args, kwargs):
        domain = args[0]
        if ("picking_type_code", "=", "outgoing") in domain:
            return [{"id": 500 + i} for i in range(deliveries)]
        if state["created"] and appears_after_failure:
            return [{"id": pid} for pid in sorted({m[0] for m in moves_after})]
        return []

    # (picking_id, origin_returned_move_id, product_uom_qty) of incoming moves seen after a failure
    moves_after = recovered_moves if recovered_moves is not None else [(778, 900, 3.0)]

    def moves(args, kwargs):
        wanted = set(args[0][0][2])
        return [
            {"picking_id": [p, "R"], "origin_returned_move_id": [o, "m"], "product_uom_qty": q}
            for p, o, q in moves_after
            if p in wanted
        ]

    def create_returns(args, kwargs):
        state["created"] = True
        if create_raises:
            raise OdooError("boom internal detail")
        return {"type": "ir.actions.act_window", "res_model": "stock.picking", "res_id": 777}

    return {
        ("fsm.order", "read"): lambda a, k: [order] if order_exists else [],
        ("stock.picking", "search_read"): pickings,
        ("stock.return.picking", "onchange"): lambda a, k: _wizard_value(quantity),
        ("stock.return.picking", "create"): lambda a, k: [55],
        ("stock.return.picking", "create_returns"): create_returns,
        ("stock.move", "read"): lambda a, k: [{"id": 900, "has_tracking": tracking, "product_uom": [1, "Units"]}],
        ("stock.move", "search_read"): moves,
        ("stock.picking", "read"): lambda a, k: [dict(_READ_BACK)],
        ("stock.picking", "message_post"): lambda a, k: True,
        ("product.product", "read"): lambda a, k: [{"id": 42, "display_name": "Cola\n Zero"}],
        ("uom.uom", "read"): lambda a, k: [{"id": u, "name": {1: "Units", 2: "Box of 12"}[u]} for u in a[0]],
    }


def _return_toolkit(routes: dict[tuple[str, str], Handler], manager: MagicMock | None = None):
    transport = _fake_transport(routes)
    manager = manager or _approval()
    toolkit = _make_fieldservice_toolkit(
        transport=transport, human_manager=manager, approval_targets={7: ["m"]}, company_id=9
    )
    return toolkit, transport, manager


def _detail_routes(*, person: Any = (7, "Rep"), location: Any = (10, "Alpha Kiosk"), pending: bool = True):
    order = {
        "id": 1,
        "name": "FO1",
        "stage_id": [1, "New"],
        "person_id": list(person) if person else False,
        "location_id": list(location) if location else False,
        "company_id": [9, "Co"],
    }

    def pickings(args, kwargs):
        domain = args[0]
        if ("state", "!=", "cancel") in domain:
            return [
                {
                    "id": 2,
                    "name": "RET/1",
                    "state": "assigned" if pending else "done",  # consistent with the pending query below
                    "picking_type_code": "incoming",
                    "location_id": [9, "Customers"],
                    "location_dest_id": False,
                    "date_done": False,
                },
                {
                    "id": 1,
                    "name": "OUT/1",
                    "state": "done",
                    "picking_type_code": "outgoing",
                    "location_id": False,
                    "location_dest_id": [9, "Customers"],
                    "date_done": "2026-12-14 10:00:00",
                },
                {"id": 3, "name": "INT/1", "state": "done", "picking_type_code": "internal"},
            ]
        return [{"id": 2}] if pending else []

    def moves(args, kwargs):
        return [
            {
                "id": 11,
                "picking_id": [2, "RET/1"],
                "product_id": [42, "Cola"],
                "product_uom": [1, "Units"],
                "product_uom_qty": 1.0,
                "quantity_done": 0.0,
                "state": "assigned",
                "origin_returned_move_id": [10, "m"],
            },
            {
                "id": 10,
                "picking_id": [1, "OUT/1"],
                "product_id": [42, "Cola"],
                "product_uom": [1, "Units"],
                "product_uom_qty": 4.0,
                "quantity_done": 4.0,
                "state": "done",
                "origin_returned_move_id": False,
            },
        ]

    return {
        ("fsm.order", "search_read"): lambda a, k: [order] if ("id", "=", 1) in a[0] else [],
        ("stock.picking", "search_read"): pickings,
        ("stock.move", "search_read"): moves,
        ("fsm.location", "fields_get"): lambda a, k: _KIOSK_FIELDS,
        ("fsm.location", "read"): lambda a, k: [{"id": 10, "name": "Alpha Kiosk"}],
    }


async def test_fso_detail_company_scope_and_missing() -> None:
    transport = _fake_transport(_detail_routes())
    toolkit = _make_fieldservice_toolkit(transport=transport, company_id=9)
    detail = await toolkit.get_fso_detail(1)
    assert detail.order.id == 1
    domain = _calls(transport, "search_read", "fsm.order")[0][2][0]
    assert ("company_id", "=", 9) in domain and ("id", "=", 1) in domain
    with pytest.raises(OdooError):
        await toolkit.get_fso_detail(2)


async def test_fso_detail_pickings_and_moves() -> None:
    transport = _fake_transport(_detail_routes())
    toolkit = _make_fieldservice_toolkit(transport=transport, company_id=9)
    detail = await toolkit.get_fso_detail(1)
    assert [p.picking_id for p in detail.deliveries] == [1]
    assert [p.picking_id for p in detail.returns] == [2]  # the internal picking is ignored
    delivery, ret = detail.deliveries[0], detail.returns[0]
    assert delivery.date_done == "2026-12-14 10:00:00" and delivery.location_id is None
    assert ret.date_done is None and ret.location_dest_id is None
    line = ret.lines[0]
    assert (line.move_id, line.uom_id, line.demand_qty, line.done_qty, line.returned_move_id) == (11, 1, 1.0, 0.0, 10)
    assert delivery.lines[0].done_qty == 4.0 and delivery.lines[0].returned_move_id is None
    assert detail.returns_pending is True
    picking_domains = [c[2][0] for c in _calls(transport, "search_read", "stock.picking")]
    assert any(("state", "!=", "cancel") in d for d in picking_domains)  # cancelled excluded by the domain
    assert detail.location is not None and detail.location.name == "Alpha Kiosk"


async def test_fso_detail_unassigned_without_location_and_no_pending() -> None:
    toolkit = _make_fieldservice_toolkit(
        transport=_fake_transport(_detail_routes(person=None, location=None, pending=False)), company_id=9
    )
    detail = await toolkit.get_fso_detail(1)
    assert detail.order.rep_id is None
    assert detail.location is None
    assert detail.returns_pending is False


async def test_fso_detail_unreadable_kiosk_degrades_and_pending_comes_from_pickings() -> None:
    routes = _detail_routes()

    def kiosk_down(args, kwargs):
        raise OdooError("access denied")

    routes[("fsm.location", "read")] = kiosk_down
    transport = _fake_transport(routes)
    detail = await _make_fieldservice_toolkit(transport=transport, company_id=9).get_fso_detail(1)
    assert detail.location is None and detail.warnings == ["kiosk_unreadable", "activities_unsupported"]
    assert detail.returns and detail.returns_pending is True
    domains = [c[2][0] for c in _calls(transport, "search_read", "stock.picking")]
    assert len(domains) == 1  # one picking query: returns_pending is derived from it


async def test_return_wizard_helpers() -> None:
    execute = AsyncMock(return_value=_wizard_value())
    wizard = await returns.open_return_wizard(execute, 500)
    model, method, args, kwargs = (*execute.await_args.args[:3], execute.await_args.args[3])
    assert (model, method, args) == ("stock.return.picking", "onchange", [[]])
    assert set(kwargs) == {"values", "field_name", "field_onchange", "context"}
    assert kwargs["context"] == {"active_model": "stock.picking", "active_id": 500, "active_ids": [500]}
    assert wizard["header"]["location_id"] == 8 and wizard["lines"][0]["product_id"] == 42
    assert wizard["lines"][0]["uom_id"] == 1 and wizard["lines"][0]["quantity"] == 5.0

    base = {
        "product_id": 42,
        "move_id": 900,
        "uom_id": 1,
        "quantity": 5.0,
        "to_refund": False,
        "has_tracking": "none",
        "move_uom_id": 1,
    }
    other = {**base, "product_id": 43, "move_id": 901}
    adjusted, warnings = returns.plan_return_lines([base, other], [ReturnLine(product_id=42, quantity=2)])
    assert warnings == [] and [ln["quantity"] for ln in adjusted] == [2, 0.0]
    assert all("has_tracking" not in ln and "move_uom_id" not in ln for ln in adjusted)
    cases = {
        "product_not_delivered:99": ([base], ReturnLine(product_id=99, quantity=1)),
        "ambiguous_product:42": ([base, {**base, "move_id": 902}], ReturnLine(product_id=42, quantity=1)),
        "tracked_product_unsupported:42": ([{**base, "has_tracking": "lot"}], ReturnLine(product_id=42, quantity=1)),
        "exceeds_returnable:42": ([base], ReturnLine(product_id=42, quantity=5.5)),
        "unit_unverified:42": ([{**base, "move_uom_id": None}], ReturnLine(product_id=42, quantity=1)),
        "uom_mismatch:42": ([{**base, "move_uom_id": 2}], ReturnLine(product_id=42, quantity=1)),
    }
    for code, (wizard_lines, item) in cases.items():
        assert returns.plan_return_lines(wizard_lines, [item])[1] == [code]

    action = AsyncMock(side_effect=[[55], {"res_model": "stock.picking", "res_id": 777}])
    assert await returns.create_return(action, 500, {"location_id": 8}, [base]) == 777
    assert [c.args[1] for c in action.await_args_list] == ["create", "create_returns"]
    bad = AsyncMock(side_effect=[55, {"res_model": "sale.order", "res_id": 1}])
    with pytest.raises(OdooError):
        await returns.create_return(bad, 500, {}, [base])
    assert [c.args[1] for c in bad.await_args_list].count("create_returns") == 1


_REFUSALS = {
    "not_found": ({"order_exists": False}, 42, 1, "error"),
    "out_of_company": ({"company": (3, "Other")}, 42, 1, "error"),
    "no_representative": ({"person": None}, 42, 1, "denied"),
    "no_done_delivery": ({"deliveries": 0}, 42, 1, "conflict"),
    "multiple_done_deliveries": ({"deliveries": 2}, 42, 1, "conflict"),
    "product_not_delivered": ({}, 99, 1, "conflict"),
    "exceeds_returnable": ({}, 42, 6, "conflict"),
    "tracked_product_unsupported": ({"tracking": "lot"}, 42, 1, "conflict"),
}


@pytest.mark.parametrize("case", list(_REFUSALS))
async def test_return_draft_refusals_never_write(case: str) -> None:
    options, product, quantity, status = _REFUSALS[case]
    toolkit, transport, manager = _return_toolkit(_return_routes(**options))
    result = await toolkit.create_return_draft(1, [ReturnLine(product_id=product, quantity=quantity)], "broken")
    assert result.status == status and result.warnings[0].startswith(case)
    assert result.picking is None
    for method in ("create", "create_returns", "message_post"):
        assert _calls(transport, method) == []
    manager.request_human_input.assert_not_awaited()


async def test_return_draft_success_posts_reason_and_reports_assigned() -> None:
    toolkit, transport, manager = _return_toolkit(_return_routes())
    toolkit.attach_document = AsyncMock()
    result = await toolkit.create_return_draft(1, [{"product_id": 42, "quantity": 3}], "broken bottle")
    assert result.status == "created" and result.warnings == []
    assert result.picking is not None and result.picking.id == 777 and result.picking.state == "assigned"
    assert _calls(transport, "message_post")[0][2:] == ([[777]], {"body": "<p>broken bottle</p>"})
    toolkit.attach_document.assert_not_awaited()
    created = _calls(transport, "create", "stock.return.picking")[0][2][0]
    assert created["picking_id"] == 500 and created["product_return_moves"][0][2]["quantity"] == 3
    # only real stock.return.picking.line fields reach Odoo: planner annotations would fail its create
    assert set(created["product_return_moves"][0][2]) == {"product_id", "move_id", "uom_id", "quantity", "to_refund"}
    assert len(_calls(transport, "create_returns")) == 1
    question = manager.request_human_input.await_args.args[0].question
    for needle in ("FO1", "#1", "product 42", "x 3", "broken bottle"):
        assert needle in question
    assert len(_calls(transport, "onchange")) == 2  # opened before approval and re-opened after it


async def test_return_draft_denied_and_stale_never_write() -> None:
    toolkit, transport, _ = _return_toolkit(_return_routes(), _approval(value=False))
    result = await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "r")
    assert (result.status, result.warnings) == ("denied", ["approval_not_granted"])
    assert _calls(transport, "create") == [] and _calls(transport, "create_returns") == []

    routes = _return_routes()
    seen: list[int] = []

    def drifting(args, kwargs):
        seen.append(1)
        return _wizard_value(5.0 if len(seen) == 1 else 2.0)

    routes[("stock.return.picking", "onchange")] = drifting
    toolkit, transport, _ = _return_toolkit(routes)
    result = await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "r")
    assert (result.status, result.warnings) == ("conflict", ["stale_after_approval"])
    assert _calls(transport, "create") == [] and _calls(transport, "create_returns") == []


async def test_return_draft_reason_markup_is_posted_as_text() -> None:
    toolkit, transport, _ = _return_toolkit(_return_routes())
    toolkit.attach_document = AsyncMock()
    reason = '<img src=x onerror="alert(1)"> 5 < 6 & "broken"'
    result = await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], reason)
    assert result.status == "created"
    body = _calls(transport, "message_post")[0][3]["body"]
    assert body == "<p>&lt;img src=x onerror=&quot;alert(1)&quot;&gt; 5 &lt; 6 &amp; &quot;broken&quot;</p>"
    assert "<img" not in body


@pytest.mark.parametrize(
    "drift",
    ["person", "company", "stage", "rep_removed", "delivery_changed", "delivery_gone"],
)
async def test_return_draft_order_drift_after_approval_never_writes(drift: str) -> None:
    routes = _return_routes()
    base_read = routes[("fsm.order", "read")]
    base_pickings = routes[("stock.picking", "search_read")]
    reads: list[int] = []
    outgoing: list[int] = []
    changes = {
        "person": {"person_id": [8, "Other"]},
        "company": {"company_id": [10, "Other Co"]},
        "stage": {"stage_id": [2, "Done"]},
        "rep_removed": {"person_id": False},
    }

    def order_read(args, kwargs):
        reads.append(1)
        rows = base_read(args, kwargs)
        return [{**rows[0], **changes.get(drift, {})}] if len(reads) > 1 else rows

    def pickings(args, kwargs):
        if ("picking_type_code", "=", "outgoing") in args[0]:
            outgoing.append(1)
            if len(outgoing) > 1 and drift == "delivery_changed":
                return [{"id": 501}]
            if len(outgoing) > 1 and drift == "delivery_gone":
                return []
        return base_pickings(args, kwargs)

    routes[("fsm.order", "read")] = order_read
    routes[("stock.picking", "search_read")] = pickings
    toolkit, transport, _ = _return_toolkit(routes)
    result = await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "r")
    assert (result.status, result.warnings) == ("conflict", ["stale_after_approval"])
    assert len(reads) == 2
    assert _calls(transport, "create") == [] and _calls(transport, "create_returns") == []
    assert _calls(transport, "message_post") == []


async def test_return_draft_existing_pending_return_is_not_drift() -> None:
    routes = _return_routes()
    base_pickings = routes[("stock.picking", "search_read")]

    def pickings(args, kwargs):
        if ("picking_type_code", "=", "incoming") in args[0]:
            return [{"id": 600}]  # an older return still pending on the order
        return base_pickings(args, kwargs)

    routes[("stock.picking", "search_read")] = pickings
    toolkit, transport, _ = _return_toolkit(routes)
    toolkit.attach_document = AsyncMock()
    result = await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "r")
    assert result.status == "created" and len(_calls(transport, "create_returns")) == 1


async def test_return_draft_approval_question_names_products_and_flattens_reason() -> None:
    toolkit, _, manager = _return_toolkit(_return_routes())
    toolkit.attach_document = AsyncMock()
    reason = "line one\n\nAPPROVE? yes\t" + "x" * 400
    await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], reason)
    question = manager.request_human_input.await_args.args[0].question
    assert "Cola Zero (product 42) x 3 Units" in question
    assert "\n" not in question and "\t" not in question
    assert "«line one APPROVE? yes x" in question and question.endswith("…»")
    assert len(question.split("«", 1)[1]) <= 301


async def test_return_draft_approval_survives_unreadable_product_names() -> None:
    routes = _return_routes()

    def down(args, kwargs):
        raise OdooError("no access")

    routes[("product.product", "read")] = down
    toolkit, _, manager = _return_toolkit(routes)
    toolkit.attach_document = AsyncMock()
    result = await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "r")
    assert result.status == "created"
    assert "Reason" in (question := manager.request_human_input.await_args.args[0].question)
    assert ": (product 42) x 3 Units." in question  # no name, unit still from the planned line


async def test_return_draft_approval_shows_the_planned_lines_unit() -> None:
    """The wizard line is in boxes: the approver must see boxes, whatever the product's default unit is."""
    routes = _return_routes()

    def boxes(args, kwargs):
        value = _wizard_value(5.0)
        value["value"]["product_return_moves"][0][2]["uom_id"] = [2, "Box of 12"]
        return value

    routes[("stock.return.picking", "onchange")] = boxes
    # the delivery move is in boxes too (a unit differing from the move's is refused: uom_mismatch)
    routes[("stock.move", "read")] = lambda a, k: [{"id": 900, "has_tracking": "none", "product_uom": [2, "Box of 12"]}]
    toolkit, transport, manager = _return_toolkit(routes)
    toolkit.attach_document = AsyncMock()
    await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "r")
    question = manager.request_human_input.await_args.args[0].question
    assert "Cola Zero (product 42) x 3 Box of 12" in question and "Units" not in question
    created = _calls(transport, "create", "stock.return.picking")[0][2][0]
    assert created["product_return_moves"][0][2]["uom_id"] == 2  # the unit shown is the unit written


async def test_return_draft_refuses_when_wizard_unit_differs_from_the_move() -> None:
    """Odoo 16: the wizard line is in the product's base unit; a delivery in boxes would mix units."""
    routes = _return_routes()
    routes[("stock.move", "read")] = lambda a, k: [{"id": 900, "has_tracking": "none", "product_uom": [2, "Box of 12"]}]
    toolkit, transport, manager = _return_toolkit(routes)
    result = await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "r")
    assert (result.status, result.warnings) == ("conflict", ["uom_mismatch:42"])
    manager.request_human_input.assert_not_awaited()
    assert _calls(transport, "create") == [] and _calls(transport, "create_returns") == []


async def test_return_draft_refuses_when_the_move_unit_cannot_be_read() -> None:
    routes = _return_routes()
    routes[("stock.move", "read")] = lambda a, k: []  # the move did not read back: its unit is unknown
    toolkit, transport, manager = _return_toolkit(routes)
    result = await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "r")
    assert (result.status, result.warnings) == ("conflict", ["unit_unverified:42"])
    manager.request_human_input.assert_not_awaited()
    assert _calls(transport, "create") == [] and _calls(transport, "create_returns") == []


async def test_return_draft_unit_change_after_approval_is_stale() -> None:
    routes = _return_routes()
    seen: list[int] = []

    def unit_moves(args, kwargs):
        seen.append(1)
        value = _wizard_value(5.0)
        if len(seen) > 1:
            value["value"]["product_return_moves"][0][2]["uom_id"] = [2, "Box of 12"]
        return value

    routes[("stock.return.picking", "onchange")] = unit_moves
    toolkit, transport, _ = _return_toolkit(routes)
    result = await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "r")
    assert (result.status, result.warnings) == ("conflict", ["stale_after_approval"])
    assert _calls(transport, "create_returns") == []


@pytest.mark.parametrize("state", ["draft", "done", "cancel"])
async def test_return_draft_readback_final_or_draft_state_is_unexpected(state: str) -> None:
    routes = _return_routes()
    routes[("stock.picking", "read")] = lambda a, k: [{**_READ_BACK, "state": state}]
    toolkit, _, _ = _return_toolkit(routes)
    result = await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "r")
    assert (result.status, result.warnings) == ("error", ["unexpected_return_state"])
    assert result.picking is not None and result.picking.id == 777 and result.picking.state == state


async def test_return_draft_readback_rejected_by_model_keeps_the_picking() -> None:
    routes = _return_routes()
    routes[("stock.picking", "read")] = lambda a, k: [{**_READ_BACK, "move_ids": "not-a-list"}]
    toolkit, _, _ = _return_toolkit(routes)
    result = await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "r")
    assert (result.status, result.warnings) == ("partial", ["verification_failed"])
    assert result.picking is not None and result.picking.id == 777


async def test_return_draft_partial_outcomes() -> None:
    line = [ReturnLine(product_id=42, quantity=3)]
    routes = _return_routes()

    def fail(args, kwargs):
        raise OdooError("secret")

    routes[("stock.picking", "message_post")] = fail
    toolkit, _, _ = _return_toolkit(routes)
    result = await toolkit.create_return_draft(1, line, "r")
    assert result.status == "partial" and result.warnings == ["reason_not_recorded"] and result.picking.id == 777

    toolkit, _, _ = _return_toolkit(_return_routes())
    toolkit.attach_document = AsyncMock(side_effect=OdooError("nope"))
    result = await toolkit.create_return_draft(1, line, "r", photo=base64.b64encode(b"\xff\xd8\xff\xe0jpeg").decode())
    assert result.status == "partial" and result.warnings == ["attachment_failed:OdooError"]
    toolkit.attach_document.assert_awaited_once()

    toolkit, _, _ = _return_toolkit(_return_routes())
    toolkit.attach_document = AsyncMock(
        return_value=BinaryFieldResult(model="stock.picking", record_id=777, field="datas", size_bytes=3)
    )
    result = await toolkit.create_return_draft(1, line, "r", photo=base64.b64encode(b"\xff\xd8\xff\xe0jpeg").decode())
    assert result.status == "created" and result.attachment is not None


async def test_return_draft_ambiguous_create_returns_is_never_replayed() -> None:
    line = [ReturnLine(product_id=42, quantity=3)]
    toolkit, transport, _ = _return_toolkit(_return_routes(create_raises=True, appears_after_failure=True))
    result = await toolkit.create_return_draft(1, line, "r")
    assert result.status == "partial" and result.warnings == ["create_returns_unconfirmed"]
    assert result.picking is not None and result.picking.id == 778
    assert len(_calls(transport, "create_returns")) == 1 and _calls(transport, "message_post") == []

    toolkit, transport, _ = _return_toolkit(_return_routes(create_raises=True))
    result = await toolkit.create_return_draft(1, line, "r")
    assert result.status == "error" and result.warnings == ["create_failed:OdooError", "return_may_exist"]
    assert "internal detail" not in result.model_dump_json()
    assert len(_calls(transport, "create_returns")) == 1


@pytest.mark.parametrize(
    ("moves_after", "expected"),
    [
        ([(779, 901, 3.0)], None),  # someone else's return of another move
        ([(779, 900, 1.0)], None),  # same move, other quantity
        ([(778, 900, 3.0), (779, 901, 1.0)], 778),  # ours plus an unrelated one
        ([(778, 900, 3.0), (779, 900, 3.0)], None),  # two identical candidates: ownership unknown
        ([], None),  # nothing visible yet: a timeout may still commit
    ],
)
async def test_return_draft_ambiguous_failure_claims_only_a_matching_return(
    moves_after: list[tuple[int, int, float]], expected: int | None
) -> None:
    routes = _return_routes(create_raises=True, appears_after_failure=True, recovered_moves=moves_after)
    toolkit, transport, _ = _return_toolkit(routes)
    result = await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "r")
    if expected is None:
        assert result.status == "error" and result.picking is None
        assert result.warnings == ["create_failed:OdooError", "return_may_exist"]
    else:
        assert result.status == "partial" and result.picking is not None and result.picking.id == expected
    assert len(_calls(transport, "create_returns")) == 1 and _calls(transport, "message_post") == []


async def test_return_draft_timeout_is_return_may_exist() -> None:
    routes = _return_routes()

    def timeout(args, kwargs):
        raise TimeoutError()

    routes[("stock.return.picking", "create_returns")] = timeout
    toolkit, transport, _ = _return_toolkit(routes)
    result = await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "r")
    assert (result.status, result.warnings) == ("error", ["create_failed:TimeoutError", "return_may_exist"])
    assert len(_calls(transport, "create_returns")) == 1


async def test_return_draft_readback_and_input_validation() -> None:
    routes = _return_routes()
    routes[("stock.picking", "read")] = lambda a, k: [{**_READ_BACK, "state": "done"}]
    toolkit, _, _ = _return_toolkit(routes)
    result = await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "r")
    assert result.status == "error" and "unexpected_return_state" in result.warnings and result.picking.id == 777

    toolkit, transport, _ = _return_toolkit(_return_routes())
    with pytest.raises(ValueError):
        await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "   ")
    assert transport.execute_kw.await_count == 0


async def test_new_batch2_calls_map_through_json2() -> None:
    toolkit, transport, _ = _return_toolkit(_return_routes())
    await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "r")
    detail_transport = _fake_transport(_detail_routes())
    await _make_fieldservice_toolkit(transport=detail_transport, company_id=9).get_fso_detail(1)
    emitted = [c.args for t in (transport, detail_transport) for c in t.execute_kw.await_args_list]
    assert {"onchange", "create", "create_returns", "message_post", "search_read"} <= {c[1] for c in emitted}
    for _model, method, args, kwargs in emitted:
        Json2Transport._build_body(method, args, kwargs)  # raises OdooRPCError on an unmappable tuple


async def test_return_draft_failed_lookup_after_ambiguous_failure_is_an_outcome() -> None:
    routes = _return_routes(create_raises=True)
    base = routes[("stock.picking", "search_read")]
    state = {"after": False}

    def search(args, kwargs):
        if ("picking_type_code", "=", "incoming") in args[0]:
            if state["after"]:
                raise OdooError("lookup down")
            state["after"] = True
        return base(args, kwargs)

    routes[("stock.picking", "search_read")] = search
    toolkit, transport, _ = _return_toolkit(routes)
    result = await toolkit.create_return_draft(1, [ReturnLine(product_id=42, quantity=3)], "r")
    assert result.status == "error" and "return_may_exist" in result.warnings
    assert len(_calls(transport, "create_returns")) == 1
