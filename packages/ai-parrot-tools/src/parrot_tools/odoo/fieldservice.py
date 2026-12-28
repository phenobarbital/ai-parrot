"""OCA Field Service toolkit (FEAT-936): route reads and gated workflow writes over OdooToolkit."""

from __future__ import annotations

import html
import logging
import re
from datetime import UTC, date, datetime, timedelta
from collections.abc import Mapping, Sequence
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from parrot.human import (
    HumanInteraction,
    HumanInteractionManager,
    InteractionStatus,
    InteractionType,
    TimeoutAction,
    get_default_human_manager,
)
from parrot.interfaces.odoointerface import OdooError, OdooRPCError
from parrot.tools.decorators import requires_permission, tool_schema
from parrot_tools.odoo.models.entities import StockPicking
from parrot_tools.odoo.models.envelopes import ModelInfo, ModelOperations, ModelsResult
from parrot_tools.odoo.toolkit import OdooToolkit, _DEFAULT_KNOWN_MODELS

from . import fieldservice_activities as activities
from . import fieldservice_returns as returns
from .models.fieldservice_entities import FsmActivity, FsmLocation, FsmOrder
from .models.fieldservice_envelopes import (
    FsmActivitiesResult,
    FsmActivityOutcome,
    FsmMoveLine,
    FsmOrderDetail,
    FsmPickingDetail,
    FsmReturnDraftResult,
    FsmStageResult,
    LoadingSummaryLine,
    ReturnSummaryLine,
)
from .models.fieldservice_inputs import (
    CompleteFsoActivitiesInput,
    CompleteFsoInput,
    CreateReturnDraftInput,
    GetFsoDetailInput,
    GetKioskInput,
    GetLoadingSummaryInput,
    GetReturnSummaryInput,
    GetTodayFsosInput,
    ReturnLine,
)
from .transport import AbstractOdooTransport, Protocol

_LOG = logging.getLogger(__name__)

#: FSM catalog entries, same shape as ``_DEFAULT_KNOWN_MODELS``; module-private.
_FIELDSERVICE_KNOWN_MODELS: tuple[tuple[str, str], ...] = (
    ("fsm.order", "Field Service Order"),
    ("fsm.location", "Field Service Location"),
)
_ORDER_FIELDS = ["name", "stage_id", "person_id", "location_id", "scheduled_date_start", "company_id"]
_LOCATION_FIELDS = [
    "name",
    "ref",
    "partner_id",
    "street",
    "city",
    "zip",
    "state_id",
    "country_id",
    "partner_latitude",
    "partner_longitude",
    "tz",
    "replenishment_product_template_id",
]
_PAGE = 200
_CLOSED_PICKING_STATES = ("done", "cancel")  # a return in any other state is pending
# Odoo refusals whose message is written for the user. AccessError/MissingError are left out on purpose: their
# messages embed record ids and the user id.
_USER_FACING_ERRORS = frozenset({"odoo.exceptions.UserError", "odoo.exceptions.ValidationError"})
_XMLRPC_WARNING_FAULT = 2  # Odoo's xmlrpc/2 faultCode for UserError (and its subclasses); 1 carries a traceback
# Odoo appends "(Records: fsm.order(1,), User: 161)" / "(Document model: …)" to some messages; cut only that
# parenthesised tail, never a "User:" or "Operation:" written in ordinary prose.
_TECHNICAL_TAIL = re.compile(r"\s*\((?:Records?|Document model):.*$")
_DETAIL_MAX = 200
_REASON_PREVIEW = 300  # characters of the reason shown to the approver
_PICKING_FIELDS = ["name", "state", "picking_type_code", "location_id", "location_dest_id", "date_done"]
_MOVE_FIELDS = [
    "picking_id",
    "product_id",
    "product_uom",
    "product_uom_qty",
    "quantity_done",
    "state",
    "origin_returned_move_id",
]
_ODOO_DT_FORMAT = "%Y-%m-%d %H:%M:%S"


def _zone(tz_name: str | None) -> ZoneInfo:
    """Return the zone for *tz_name*, falling back to UTC when it is empty or unknown."""
    if not tz_name:
        return ZoneInfo("UTC")
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        _LOG.debug("unknown timezone %r, falling back to UTC", tz_name)
        return ZoneInfo("UTC")


def _server_answered(exc: Exception) -> bool:
    """True when Odoo itself answered with an error (its transaction rolled back).

    Only an XML-RPC fault (``faultCode``) or a JSON-RPC ``error.data`` is such an answer. An HTTP protocol error
    (a 502/504 from a proxy), a JSON-2 HTTP error, a timeout or a lost connection is not: Odoo may still be
    running the call.
    """
    data = getattr(exc, "error_data", None)
    if not isinstance(exc, OdooRPCError) or not isinstance(data, dict):
        return False
    return "faultCode" in data or isinstance(data.get("data"), dict)


def _raw_user_message(exc: Exception) -> str | None:
    """The server's message when *exc* is an Odoo user-facing refusal, as the transport recorded it.

    JSON-RPC: ``error.data`` names the exception class. XML-RPC: faultCode 2 is a ``UserError``, and its
    faultString is the bare message (faultCode 1 is a server traceback). JSON-2 records no error data, so it
    yields ``None``.
    """
    data = getattr(exc, "error_data", None)
    if not isinstance(exc, OdooRPCError) or not isinstance(data, dict):
        return None
    if "faultCode" in data:
        return str(data.get("faultString") or "") if data.get("faultCode") == _XMLRPC_WARNING_FAULT else None
    inner = data.get("data")
    if isinstance(inner, dict) and inner.get("name") in _USER_FACING_ERRORS:
        return str(inner.get("message") or "")
    return None


def _user_error_message(exc: Exception) -> str | None:
    """Odoo's message for a user-facing refusal (one line, ≤ ``_DETAIL_MAX``); ``None`` for anything else.

    Tracebacks, transport errors and server faults are never surfaced, and a technical tail
    ("Records: …, User: …") is cut off.
    """
    message = " ".join((_raw_user_message(exc) or "").split())
    message = _TECHNICAL_TAIL.sub("", message).strip()
    if not message:
        return None
    return message if len(message) <= _DETAIL_MAX else message[: _DETAIL_MAX - 1] + "…"


class OdooFieldServiceToolkit(OdooToolkit):
    """OCA route workflow tools with all generic Odoo tools inherited under the 'odoo' prefix."""

    def __init__(
        self,
        url: str | None = None,
        database: str | None = None,
        username: str | None = None,
        password: str | None = None,
        timeout: int | None = None,
        verify_ssl: bool | None = None,
        protocol: Protocol = "auto",
        transport: AbstractOdooTransport | None = None,
        *,
        human_manager: HumanInteractionManager | None = None,
        approval_channel: str = "telegram",
        approval_targets: dict[int, list[str]] | None = None,
        company_id: int | None = None,
        **kwargs: Any,
    ) -> None:
        """Reuse base connection settings; copy trusted rep-to-recipient routing; perform no I/O.

        ``company_id`` is the target ``res.company`` id (§8 Q1); when set every ``fsm.order``
        domain adds ``("company_id", "=", company_id)``. Configuration only, never an LLM argument.
        """
        super().__init__(url, database, username, password, timeout, verify_ssl, protocol, transport, **kwargs)
        self._human_manager = human_manager
        self._approval_channel = approval_channel
        self._approval_targets = {int(k): list(v) for k, v in (approval_targets or {}).items()}
        self._company_id = company_id

    async def list_models(self) -> ModelsResult:
        """List FSM and base models with ACL summaries; preserve base catalog and transport behavior."""
        models: list[ModelInfo] = []
        for technical_name, label in _FIELDSERVICE_KNOWN_MODELS + _DEFAULT_KNOWN_MODELS:
            operations = ModelOperations()
            for operation in ("read", "write", "create", "unlink"):
                try:
                    allowed = await self._execute(
                        technical_name, "check_access_rights", [operation], {"raise_exception": False}
                    )
                except OdooError:
                    allowed = False
                setattr(operations, operation, bool(allowed))
            models.append(ModelInfo(model=technical_name, name=label, operations=operations))
        return ModelsResult(models=models, total=len(models))

    # ------------------------------------------------------------------ private helpers

    def _order_domain(self, *clauses: tuple[str, str, Any]) -> list[Any]:
        """Build an fsm.order domain with the configured company scope."""
        domain: list[Any] = list(clauses)
        if self._company_id is not None:
            domain.append(("company_id", "=", self._company_id))
        return domain

    async def _search_all(
        self, model: str, domain: list[Any], fields: list[str], order: str = "id"
    ) -> list[dict[str, Any]]:
        """Fetch every page of a search_read with stable ordering."""
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            page = (
                await self._execute(
                    model,
                    "search_read",
                    [domain],
                    {"fields": fields, "order": order, "limit": _PAGE, "offset": offset},
                )
                or []
            )
            rows.extend(page)
            if len(page) < _PAGE:
                return rows
            offset += _PAGE

    async def _location_tz(self, location_ids: list[int]) -> dict[int, str]:
        """Return location id → IANA tz name (``"UTC"`` when unset)."""
        if not location_ids:
            return {}
        wanted = sorted(set(location_ids))
        # archived kiosks still have their timezone: include them instead of silently falling back to UTC
        rows = await self._search_all("fsm.location", [("id", "in", wanted), ("active", "in", [True, False])], ["tz"])
        found = {int(row["id"]): row.get("tz") or "UTC" for row in rows}
        missing = [loc for loc in wanted if loc not in found]
        if missing:
            self.logger.warning("fsm.location %s unreadable; their orders use UTC dates", missing)
        return found

    @staticmethod
    def _local_date(value: str | None, tz_name: str) -> date | None:
        """Convert an Odoo UTC datetime string to the calendar date in *tz_name*."""
        if not value:
            return None
        parsed = datetime.strptime(value, _ODOO_DT_FORMAT).replace(tzinfo=UTC)
        return parsed.astimezone(_zone(tz_name)).date()

    @staticmethod
    def _m2o_id(value: Any) -> int | None:
        """Return the id of a many2one wire value (``[id, name]`` / ``False`` / ``None``)."""
        return int(value[0]) if isinstance(value, (list, tuple)) and value else None

    @staticmethod
    def _m2o_name(value: Any) -> str | None:
        """Return the display name of a many2one wire value, or None when unset."""
        if isinstance(value, (list, tuple)) and len(value) > 1 and value[1]:
            return str(value[1])
        return None

    @classmethod
    def _to_order(cls, row: dict[str, Any]) -> FsmOrder:
        """Normalize an fsm.order row; wire fields are preserved as extras."""
        wire = {key: (None if value is False else value) for key, value in row.items()}
        wire.pop("rep_id", None)
        wire.pop("scheduled_start", None)
        return FsmOrder(
            **wire,
            rep_id=cls._m2o_id(row.get("person_id")),
            scheduled_start=wire.get("scheduled_date_start"),
        )

    @classmethod
    def _to_location(cls, row: dict[str, Any]) -> FsmLocation:
        """Normalize an fsm.location row: joined address, None coordinates when 0, planogram name."""
        parts = [
            row.get("street"),
            row.get("city"),
            row.get("zip"),
            cls._m2o_name(row.get("state_id")),
            cls._m2o_name(row.get("country_id")),
        ]
        address = ", ".join(str(part) for part in parts if part) or None
        wire = {key: (None if value is False else value) for key, value in row.items()}
        for key in ("address", "latitude", "longitude", "planogram_ref"):
            wire.pop(key, None)
        return FsmLocation(
            **wire,
            address=address,
            latitude=row.get("partner_latitude") or None,
            longitude=row.get("partner_longitude") or None,
            planogram_ref=cls._m2o_name(row.get("replenishment_product_template_id")),
        )

    # ------------------------------------------------------------------ read tools

    @tool_schema(GetTodayFsosInput)
    async def get_today_fsos(self, rep_id: int) -> list[FsmOrder]:
        """Return the representative's orders for today, in each kiosk's own timezone.

        ``rep_id`` is an ``fsm.person`` id. Odoo stores no route order for this deployment, so
        orders come back by location name then id — this is not a driving sequence.
        """
        self.logger.debug("get_today_fsos rep=%s", rep_id)
        return [self._to_order(r) for r in await self._day_rows(rep_id, None)]

    @tool_schema(GetKioskInput)
    async def get_kiosk(self, location_id: int) -> FsmLocation:
        """Read one kiosk (``fsm.location``); raise when it is missing or inaccessible."""
        meta = await self._get_fields_metadata("fsm.location")
        if not meta:
            raise OdooError("fsm.location metadata is empty or inaccessible")
        fields = [f for f in _LOCATION_FIELDS if f in meta]
        dropped = [f for f in _LOCATION_FIELDS if f not in meta]
        if dropped:
            self.logger.warning("fsm.location lacks fields %s on this deployment; not requested", dropped)
        row = await self._read_one("fsm.location", location_id, fields)
        if not row:
            raise OdooError(f"fsm.location {location_id} not found")
        return self._to_location(row)

    @tool_schema(GetFsoDetailInput)
    async def get_fso_detail(self, order_id: int) -> FsmOrderDetail:
        """Read one order within the company scope, its kiosk and its non-cancelled pickings with move lines.

        Raises ``OdooError`` when the order is missing or outside the configured company. ``returns_pending``
        uses the same predicate as ``complete_fso``. Read-only, no approval gate.
        """
        rows = await self._search_all("fsm.order", self._order_domain(("id", "=", order_id)), _ORDER_FIELDS)
        if not rows:
            raise OdooError(f"fsm.order {order_id} not found")
        order = self._to_order(rows[0])
        location, warnings = await self._detail_kiosk(self._m2o_id(rows[0].get("location_id")))
        deliveries, returns = await self._order_pickings(order_id)
        acts, act_warning = await self._activity_snapshot(order_id)
        return FsmOrderDetail(
            order=order,
            location=location,
            deliveries=deliveries,
            returns=returns,
            # same predicate as _returns_pending, over the pickings already read (cancelled ones excluded)
            returns_pending=any(p.state not in _CLOSED_PICKING_STATES for p in returns),
            activities=acts,
            activities_pending=[activities.clean_name(a.name) or f"#{a.id}" for a in activities.pending_required(acts)],
            warnings=[*warnings, act_warning] if act_warning else warnings,
        )

    async def _detail_kiosk(self, location_id: int | None) -> tuple[FsmLocation | None, list[str]]:
        """The order's kiosk for ``get_fso_detail``; an unreadable kiosk degrades to ``None`` + a warning."""
        if location_id is None:
            return None, []
        try:
            return await self.get_kiosk(location_id), []
        except Exception as exc:  # noqa: BLE001 — the order and its pickings are still worth returning
            self.logger.warning("kiosk %s unreadable for detail: %s", location_id, type(exc).__name__)
            return None, ["kiosk_unreadable"]

    async def _order_pickings(self, order_id: int) -> tuple[list[FsmPickingDetail], list[FsmPickingDetail]]:
        """All non-cancelled pickings of the order with their moves, split into (deliveries, returns)."""
        pickings = await self._search_all(
            "stock.picking", [("fsm_order_id", "=", order_id), ("state", "!=", "cancel")], _PICKING_FIELDS
        )
        if not pickings:
            return [], []
        moves = await self._search_all(
            "stock.move",
            [("picking_id", "in", [p["id"] for p in pickings]), ("state", "!=", "cancel")],
            _MOVE_FIELDS,
        )
        by_picking: dict[int, list[dict[str, Any]]] = {}
        for move in moves:
            picking_id = self._m2o_id(move.get("picking_id"))
            if picking_id is not None:
                by_picking.setdefault(picking_id, []).append(move)
        deliveries: list[FsmPickingDetail] = []
        returns: list[FsmPickingDetail] = []
        for row in sorted(pickings, key=lambda r: r["id"]):
            code = row.get("picking_type_code")
            if code not in ("outgoing", "incoming"):
                continue
            detail = self._to_picking(row, by_picking.get(row["id"], []))
            (deliveries if code == "outgoing" else returns).append(detail)
        return deliveries, returns

    @classmethod
    def _to_picking(cls, row: dict[str, Any], moves: list[dict[str, Any]]) -> FsmPickingDetail:
        """Normalize one picking row and its move rows (False → None, [id, name] → id)."""
        lines: list[FsmMoveLine] = []
        for move in sorted(moves, key=lambda m: m["id"]):
            product_id = cls._m2o_id(move.get("product_id"))
            uom_id = cls._m2o_id(move.get("product_uom"))
            if product_id is None or uom_id is None:
                _LOG.debug("skipping move %s without product or uom", move.get("id"))
                continue
            lines.append(
                FsmMoveLine(
                    move_id=move["id"],
                    product_id=product_id,
                    product_name=cls._m2o_name(move.get("product_id")) or "",
                    uom_id=uom_id,
                    demand_qty=float(move.get("product_uom_qty") or 0),
                    done_qty=float(move.get("quantity_done") or 0),
                    state=move.get("state") or "",
                    returned_move_id=cls._m2o_id(move.get("origin_returned_move_id")),
                )
            )
        return FsmPickingDetail(
            picking_id=row["id"],
            name=row.get("name") or None,
            state=row.get("state") or "",
            picking_type_code=row["picking_type_code"],
            location_id=row.get("location_id") or None,
            location_dest_id=row.get("location_dest_id") or None,
            date_done=row.get("date_done") or None,
            lines=lines,
        )

    # ------------------------------------------------------------------ summaries

    async def _day_rows(self, rep_id: int, day: date | None) -> list[dict[str, Any]]:
        """Return the rep's fsm.order rows whose scheduled date, in the kiosk's tz, equals *day* (today if None).

        Rows are ordered by location name then id; Odoo stores no route order (§8 Q1).
        """
        now = datetime.now(UTC)
        if day is None:
            lo, hi = now - timedelta(days=2), now + timedelta(days=2)
        else:
            midnight = datetime(day.year, day.month, day.day, tzinfo=UTC)
            lo, hi = midnight - timedelta(days=1), midnight + timedelta(days=2)
        domain = self._order_domain(
            ("person_id", "=", rep_id),
            ("scheduled_date_start", ">=", lo.strftime(_ODOO_DT_FORMAT)),
            ("scheduled_date_start", "<", hi.strftime(_ODOO_DT_FORMAT)),
        )
        rows = await self._search_all("fsm.order", domain, _ORDER_FIELDS)
        tz_map = await self._location_tz([i for i in (self._m2o_id(r.get("location_id")) for r in rows) if i])
        selected: list[dict[str, Any]] = []
        for row in rows:
            tz_name = tz_map.get(self._m2o_id(row.get("location_id")) or 0, "UTC")
            target = day or now.astimezone(_zone(tz_name)).date()
            if self._local_date(row.get("scheduled_date_start"), tz_name) == target:
                selected.append(row)
        selected.sort(key=lambda r: (self._m2o_name(r.get("location_id")) or "", int(r["id"])))
        return selected

    async def _sum_moves(self, picking_domain: list[Any]) -> dict[tuple[int, int], dict[str, Any]]:
        """Aggregate non-cancelled moves of the matching pickings per (product_id, uom_id)."""
        pickings = await self._search_all("stock.picking", picking_domain, ["id"])
        if not pickings:
            return {}
        moves = await self._search_all(
            "stock.move",
            [("picking_id", "in", [p["id"] for p in pickings]), ("state", "!=", "cancel")],
            ["product_id", "product_uom", "product_uom_qty"],
        )
        totals: dict[tuple[int, int], dict[str, Any]] = {}
        for move in moves:
            product_id = self._m2o_id(move.get("product_id"))
            uom_id = self._m2o_id(move.get("product_uom"))
            if product_id is None or uom_id is None:
                continue
            entry = totals.setdefault(
                (product_id, uom_id), {"name": self._m2o_name(move.get("product_id")) or "", "qty": 0.0}
            )
            entry["qty"] += float(move.get("product_uom_qty") or 0.0)
        return totals

    @staticmethod
    def _sorted_totals(totals: dict[tuple[int, int], dict[str, Any]]) -> list[tuple[int, int, str, float]]:
        """Flatten aggregated totals into ``(product_id, uom_id, name, qty)`` in deterministic order."""
        flat = [(pid, uid, entry["name"], entry["qty"]) for (pid, uid), entry in totals.items()]
        return sorted(flat, key=lambda item: (item[2], item[0], item[1]))

    @tool_schema(GetLoadingSummaryInput)
    async def get_loading_summary(self, rep_id: int, date: str | None = None) -> list[LoadingSummaryLine]:
        """Consolidate the day's outbound (delivery) moves by product and unit of measure."""
        order_ids = [r["id"] for r in await self._day_rows(rep_id, self._parse_day(date))]
        if not order_ids:
            return []
        totals = await self._sum_moves(
            [("fsm_order_id", "in", order_ids), ("picking_type_code", "=", "outgoing"), ("state", "!=", "cancel")]
        )
        return [
            LoadingSummaryLine(product_id=pid, product_name=name, uom_id=uid, total_qty=qty)
            for pid, uid, name, qty in self._sorted_totals(totals)
        ]

    @tool_schema(GetReturnSummaryInput)
    async def get_return_summary(self, rep_id: int, date: str | None = None) -> list[ReturnSummaryLine]:
        """Summarize the day's pending return moves (incoming pickings not done/cancelled) by product and UoM."""
        order_ids = [r["id"] for r in await self._day_rows(rep_id, self._parse_day(date))]
        if not order_ids:
            return []
        totals = await self._sum_moves(
            [
                ("fsm_order_id", "in", order_ids),
                ("picking_type_code", "=", "incoming"),
                ("state", "not in", ["done", "cancel"]),
            ]
        )
        return [
            ReturnSummaryLine(product_id=pid, product_name=name, uom_id=uid, qty_to_return=qty)
            for pid, uid, name, qty in self._sorted_totals(totals)
        ]

    @staticmethod
    def _parse_day(value: str | None) -> date | None:
        """Parse an already-validated ISO date string (the input model checked the format)."""
        return date.fromisoformat(value) if value else None

    # ------------------------------------------------------------------ approval gate and completion

    async def _confirm_rep(self, rep_id: int, operation: str, summary: str) -> bool:
        """Ask the representative's trusted approvers; anything but an explicit, timely True is False."""
        targets = self._approval_targets.get(rep_id)
        manager = self._human_manager or get_default_human_manager()
        if not targets or manager is None:
            self.logger.warning("approval unavailable for %s (rep=%s): no targets or manager", operation, rep_id)
            return False
        interaction = HumanInteraction(
            question=summary,
            interaction_type=InteractionType.APPROVAL,
            target_humans=list(targets),
            timeout_action=TimeoutAction.CANCEL,
        )
        try:
            result = await manager.request_human_input(interaction, channel=self._approval_channel)
        except Exception as exc:  # noqa: BLE001 — every failure means "not approved" (spec §2)
            self.logger.warning("approval failed for %s (rep=%s): %s", operation, rep_id, type(exc).__name__)
            return False
        return (
            result.status == InteractionStatus.COMPLETED
            and result.consolidated_value is True
            and result.timed_out is False
        )

    async def _read_order_stage(self, order_id: int) -> dict[str, Any]:
        """Read the order's stage, rep, name and company ({} when missing)."""
        return await self._read_one("fsm.order", order_id, ["name", "stage_id", "person_id", "company_id"])

    async def _stage_flags(self, stage: Any) -> tuple[str | None, bool]:
        """Return ``(name, is_closed)`` of an ``fsm.stage`` many2one value (``(None, False)`` when unset)."""
        stage_id = self._m2o_id(stage)
        if stage_id is None:
            return None, False
        # The terminal predicate compares the English source name, so read it untranslated whatever the
        # integration user's language is.
        rows = await self._execute(
            "fsm.stage", "read", [[stage_id]], {"fields": ["name", "is_closed"], "context": {"lang": "en_US"}}
        )
        row = rows[0] if rows else {}
        return (row.get("name") or None), bool(row.get("is_closed"))

    async def _is_completed_stage(self, stage: Any) -> bool:
        """True when the stage is closed and named "Completed" (§8 Q5 terminal predicate)."""
        name, closed = await self._stage_flags(stage)
        return closed and name == "Completed"

    async def _returns_pending(self, order_id: int) -> bool:
        """True when an incoming picking of the order is neither done nor cancelled.

        ``fsm_order_id`` + ``picking_type_code = incoming`` is, by definition, ``fsm.order.picking_return_ids``
        (one2many on ``fsm_order_id`` with domain ``picking_type_id.code = incoming``; ``picking_type_code`` is
        that code). Verified on the deployment: 300 orders, 0 differences.
        """
        rows = await self._search_all(
            "stock.picking",
            [
                ("fsm_order_id", "=", order_id),
                ("picking_type_code", "=", "incoming"),
                ("state", "not in", list(_CLOSED_PICKING_STATES)),
            ],
            ["id"],
        )
        return bool(rows)

    @staticmethod
    def _stage_result(order_id: int, status: str, before: dict[str, Any], **extra: Any) -> FsmStageResult:
        """Build an FsmStageResult that always carries the pre-call stage as ``from_stage``."""
        extra.setdefault("applied", False)
        return FsmStageResult(order_id=order_id, status=status, from_stage=before.get("stage_id"), **extra)

    async def _activity_snapshot(self, order_id: int) -> tuple[list[FsmActivity], str | None]:
        """(activities, warning) — warning ∈ {None, 'activities_unsupported', 'activities_unreadable'} (§2.1).

        Probes fsm.activity and fsm.order.order_activity_ids via _get_fields_metadata (only successes are cached),
        reads the relation with its own _read_one('fsm.order', order_id, ['order_activity_ids']) and the activities
        with activities.read_activities; returned ids != that list → 'activities_unreadable'.
        Never touches _ORDER_FIELDS or _read_order_stage.
        """
        try:
            status = activities.support_status(await self._get_fields_metadata("fsm.activity"))
        except Exception as exc:  # noqa: BLE001 — a failed probe is "unreadable", retried on the next call
            status = activities.support_status(exc)
        if status != "supported":
            return [], f"activities_{status}"
        try:
            order_meta = await self._get_fields_metadata("fsm.order")
            if not isinstance(order_meta, Mapping) or "order_activity_ids" not in order_meta:
                return [], "activities_unsupported"
            row = await self._read_one("fsm.order", order_id, ["order_activity_ids"])
            acts = await activities.read_activities(self._execute, order_id)
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("activities unreadable for order %s: %s", order_id, type(exc).__name__)
            return [], "activities_unreadable"
        if {a.id for a in acts} != set(row.get("order_activity_ids") or []):
            return [], "activities_unreadable"
        return acts, None

    async def _order_refusal(
        self,
        order_id: int,
        before: dict[str, Any],
        *,
        tool: Literal["complete", "activities"],
        with_activities: bool,
        check_person: bool = True,
    ) -> tuple[str, list[str]] | None:
        """§2.3 table minus returns_pending; awaits _stage_flags (:538). None = may proceed."""
        company = self._m2o_id(before.get("company_id"))
        if self._company_id is not None and company != self._company_id:
            return "error", ["out_of_company"]
        name, closed = await self._stage_flags(before.get("stage_id"))
        if closed and name == "Completed":
            if tool == "complete" and not with_activities:
                return "already_complete", []
            return "conflict", ["order_closed"]
        if closed:
            return "conflict", ["order_closed_not_completed" if tool == "complete" else "order_closed"]
        if check_person and self._m2o_id(before.get("person_id")) is None:
            return "denied", ["no_representative"]
        return None

    async def _refuse_complete(
        self, order_id: int, before: dict[str, Any], activity_ids: Sequence[int] = ()
    ) -> FsmStageResult | None:
        """Read-only refusals evaluated before anyone is asked to approve; None means "may proceed"."""
        refusal = await self._order_refusal(
            order_id, before, tool="complete", with_activities=bool(activity_ids), check_person=False
        )
        if refusal is not None:
            status, warnings = refusal
            extra = {"stage_id": before.get("stage_id")} if status == "already_complete" else {}
            return self._stage_result(order_id, status, before, warnings=warnings, **extra)
        if await self._returns_pending(order_id):
            return self._stage_result(order_id, "blocked", before, warnings=["returns_pending"])
        if self._m2o_id(before.get("person_id")) is None:  # after returns_pending, as before FEAT-1044
            return self._stage_result(order_id, "denied", before, warnings=["no_representative"])
        return None

    async def _state_changed_since(self, order_id: int, before: dict[str, Any], *, check_returns: bool = True) -> bool:
        """True when stage, representative or company moved, or a return became pending, since *before*."""
        current = await self._read_order_stage(order_id)
        for key in ("stage_id", "person_id", "company_id"):
            if self._m2o_id(current.get(key)) != self._m2o_id(before.get(key)):
                return True
        return await self._returns_pending(order_id) if check_returns else False

    async def _activities_gate(
        self,
        order_id: int,
        before: dict[str, Any],
        acts: list[FsmActivity],
        warning: str | None,
        ids: list[int],
    ) -> FsmStageResult | None:
        """§2.4 refusals for complete_fso, evaluated before approval; None = may proceed."""
        if warning and ids:
            return self._stage_result(order_id, "error", before, warnings=[warning])
        if warning:
            return None  # Odoo stays the authority; the gate only saves a wasted approval
        refusal = activities.refuse_activities(acts, ids, require_all_required=True)
        if refusal is None:
            return None
        status, warnings, detail = refusal
        return self._stage_result(order_id, status, before, warnings=warnings, detail=detail)

    @staticmethod
    def _flag_author(outcomes: list[FsmActivityOutcome], warning: str | None) -> list[FsmActivityOutcome]:
        """AC9: a done activity written without a resolved author carries the resolution warning."""
        if not warning:
            return outcomes
        return [
            o.model_copy(update={"warnings": [*o.warnings, warning]}) if o.outcome == "done" else o for o in outcomes
        ]

    @staticmethod
    def _activities_applied(outcomes: Sequence[FsmActivityOutcome]) -> bool | None:
        """§2.10: True when any outcome is done; None when none is done but one is unknown; else False."""
        if any(o.outcome == "done" for o in outcomes):
            return True
        return None if any(o.outcome == "unknown" for o in outcomes) else False

    def _completion_summary(
        self,
        order_id: int,
        before: dict[str, Any],
        acts: list[FsmActivity],
        ids: list[int],
        rep: str | None,
        *,
        completes_order: bool = True,
    ) -> str:
        """Single-line approval text naming the order, every activity (with id) and the recorded author (§2.6)."""
        label = f"{activities.clean_name(before['name'])} " if before.get("name") else ""
        if not ids:
            return f"Complete field service order {label}(#{order_id})?"
        who = rep or "the integration user (representative's user not found)"
        items = activities.summary_items(acts, ids)
        head = (
            f"Complete field service order {label}(#{order_id}) and mark as done"
            if completes_order
            else (f"Mark activities of field service order {label}(#{order_id}) as done")
        )
        return f"{head}: {items}. Recorded as completed by {who}."

    @requires_permission("odoo.write")
    @tool_schema(CompleteFsoInput)
    async def complete_fso(self, order_id: int, activity_ids: list[int] | None = None) -> FsmStageResult:
        """Complete a field service order, and mark the listed activities done, after ONE approval.

        Refused before approval while a required activity would remain todo (activities_pending). Blocked while
        returns are pending. Activities are completed first (read back, never replayed); only when all are done is
        action_complete called. Never cancels an activity and never writes stage_id directly.
        """
        ids = CompleteFsoInput(order_id=order_id, activity_ids=activity_ids or []).activity_ids
        before = await self._read_order_stage(order_id)
        if not before:
            return FsmStageResult(order_id=order_id, status="error", applied=False, warnings=["not_found"])
        refusal = await self._refuse_complete(order_id, before, ids)
        if refusal is not None:
            return refusal
        acts, warning = await self._activity_snapshot(order_id)
        refusal = await self._activities_gate(order_id, before, acts, warning, ids)
        if refusal is not None:
            return refusal
        extra = ["activities_unreadable"] if warning == "activities_unreadable" else []
        rep_id = self._m2o_id(before.get("person_id")) or 0
        author_id, rep_name, author_warning = (
            await activities.representative_user(self._execute, rep_id) if ids else (None, None, None)
        )
        summary = self._completion_summary(order_id, before, acts, ids, rep_name)
        if not await self._confirm_rep(rep_id, "complete_fso", summary):
            return self._stage_result(order_id, "denied", before, warnings=["approval_not_granted", *extra])
        if await self._state_changed_since(order_id, before):
            return self._stage_result(order_id, "conflict", before, warnings=["stage_changed_after_approval"])
        outcomes: list[FsmActivityOutcome] = []
        if ids or warning is None:  # the first snapshot was read: a later change must be noticed
            after, after_warning = await self._activity_snapshot(order_id)
            if activities.changed_after_approval(acts, None if after_warning else after, ids, compare_required=True):
                return self._stage_result(order_id, "conflict", before, warnings=["activities_changed_after_approval"])
        if ids:
            outcomes = await activities.apply_activities(
                self._execute,
                acts,
                ids,
                author_id=author_id,
                answered=_server_answered,
                user_message=_user_error_message,
            )
            outcomes = self._flag_author(outcomes, author_warning)
            if any(o.outcome != "done" for o in outcomes):
                return self._stage_result(
                    order_id,
                    "partial",
                    before,
                    warnings=extra,
                    activities=outcomes,
                    activities_applied=self._activities_applied(outcomes),
                )
        result = await self._run_action_complete(order_id, before)
        update: dict[str, Any] = {"warnings": [*result.warnings, *extra]} if extra else {}
        if ids:
            update.update(activities=outcomes, activities_applied=True)
        return result.model_copy(update=update) if update else result

    async def _run_action_complete(self, order_id: int, before: dict[str, Any]) -> FsmStageResult:
        """Call ``action_complete`` once and verify it by read-back (unchanged FEAT-936 path)."""
        try:
            await self._execute("fsm.order", "action_complete", [[order_id]])
        except Exception as exc:  # noqa: BLE001 — reported as an outcome, never re-raised or replayed
            self.logger.warning("action_complete failed for order %s: %s", order_id, type(exc).__name__)
            return await self._after_failed_complete(order_id, before, exc)
        try:
            return await self._verify_completed(order_id, before)
        except Exception as exc:  # noqa: BLE001 — the action was sent; report "unverified", never raise
            self.logger.warning("read-back failed for order %s: %s", order_id, type(exc).__name__)
            return self._stage_result(order_id, "error", before, warnings=["verification_failed"])

    async def _after_failed_complete(self, order_id: int, before: dict[str, Any], exc: Exception) -> FsmStageResult:
        """``action_complete`` raised; a timeout can still have committed, so read back before reporting."""
        failed = f"action_failed:{type(exc).__name__}"
        detail = _user_error_message(exc)
        # Without an answer from Odoo the call may still commit after this read-back.
        unknown = [] if _server_answered(exc) else ["outcome_unknown"]
        try:
            result = await self._verify_completed(order_id, before)
        except Exception as read_exc:  # noqa: BLE001 — unknown outcome: say so, never guess
            self.logger.warning("read-back failed for order %s: %s", order_id, type(read_exc).__name__)
            return self._stage_result(
                order_id, "error", before, warnings=[failed, *unknown, "verification_failed"], detail=detail
            )
        if result.status == "completed":
            return result.model_copy(update={"warnings": [*result.warnings, "action_complete_unconfirmed"]})
        return self._stage_result(
            order_id,
            "error",
            before,
            stage_id=result.stage_id,
            stage_name=result.stage_name,
            warnings=[failed, *unknown],
            detail=detail,
        )

    async def _verify_completed(self, order_id: int, before: dict[str, Any]) -> FsmStageResult:
        """Read the order back after ``action_complete`` and report only what was observed."""
        after = await self._read_order_stage(order_id)
        name, closed = await self._stage_flags(after.get("stage_id"))
        if closed and name == "Completed":
            return self._stage_result(
                order_id,
                "completed",
                before,
                applied=True,
                stage_id=after.get("stage_id"),
                stage_name=name,
                method_used="action_complete",
            )
        return self._stage_result(
            order_id, "error", before, stage_id=after.get("stage_id"), stage_name=name, warnings=["no_state_change"]
        )

    async def _activities_preflight(
        self, order_id: int, ids: list[int]
    ) -> tuple[dict[str, Any], list[FsmActivity]] | FsmActivitiesResult:
        """Refusals of complete_fso_activities before anyone is asked (§2.3, §2.4); else (order, snapshot)."""

        def refused(status: str, warnings: list[str], detail: str | None = None) -> FsmActivitiesResult:
            return FsmActivitiesResult(order_id=order_id, status=status, warnings=warnings, detail=detail)  # type: ignore[arg-type]

        before = await self._read_order_stage(order_id)
        if not before:
            return refused("error", ["not_found"])
        order_refusal = await self._order_refusal(order_id, before, tool="activities", with_activities=True)
        if order_refusal is not None:
            return refused(*order_refusal)
        acts, warning = await self._activity_snapshot(order_id)
        if warning:
            return refused("error", [warning])
        refusal = activities.refuse_activities(acts, ids, require_all_required=False)
        if refusal is not None:
            return refused(*refusal)
        return before, acts

    @requires_permission("odoo.write")
    @tool_schema(CompleteFsoActivitiesInput)
    async def complete_fso_activities(self, order_id: int, activity_ids: list[int]) -> FsmActivitiesResult:
        """Mark activities of a field service order as done after the representative's approval.

        One approval covers the whole batch and names every activity and the user recorded as having completed
        them. Refused before approval when the order is missing, outside the company, closed or without a
        representative, or when an id is unknown, not todo or unnamed. Activities are read back after each write
        and never replayed. This tool never completes the order and never cancels an activity.
        """
        ids = CompleteFsoActivitiesInput(order_id=order_id, activity_ids=activity_ids).activity_ids
        pre = await self._activities_preflight(order_id, ids)
        if isinstance(pre, FsmActivitiesResult):
            return pre
        before, acts = pre
        rep_id = self._m2o_id(before.get("person_id")) or 0
        author_id, rep_name, author_warning = await activities.representative_user(self._execute, rep_id)
        summary = self._completion_summary(order_id, before, acts, ids, rep_name, completes_order=False)
        if not await self._confirm_rep(rep_id, "complete_fso_activities", summary):
            return FsmActivitiesResult(order_id=order_id, status="denied", warnings=["approval_not_granted"])
        if await self._state_changed_since(order_id, before, check_returns=False):
            return FsmActivitiesResult(order_id=order_id, status="conflict", warnings=["stage_changed_after_approval"])
        after, after_warning = await self._activity_snapshot(order_id)
        if activities.changed_after_approval(acts, None if after_warning else after, ids, compare_required=False):
            return FsmActivitiesResult(
                order_id=order_id, status="conflict", warnings=["activities_changed_after_approval"]
            )
        outcomes = await activities.apply_activities(
            self._execute, acts, ids, author_id=author_id, answered=_server_answered, user_message=_user_error_message
        )
        outcomes = self._flag_author(outcomes, author_warning)
        if all(o.outcome == "done" for o in outcomes):
            status = "done"
        else:
            status = "error" if outcomes[0].outcome == "error" else "partial"
        warnings = ["outcome_unknown"] if outcomes[0].outcome == "unknown" else []
        return FsmActivitiesResult(
            order_id=order_id,
            status=status,
            activities=outcomes,
            activities_applied=self._activities_applied(outcomes),
            warnings=warnings,
        )

    # ------------------------------------------------------------------ returns (v0.6)

    def _return_refusal(self, order_id: int, before: dict[str, Any]) -> FsmReturnDraftResult | None:
        """Read-only refusals before planning; None means "may proceed"."""
        if not before:
            return FsmReturnDraftResult(status="error", warnings=["not_found"])
        if self._company_id is not None and self._m2o_id(before.get("company_id")) != self._company_id:
            return FsmReturnDraftResult(status="error", warnings=["out_of_company"])
        if self._m2o_id(before.get("person_id")) is None:
            return FsmReturnDraftResult(status="denied", warnings=["no_representative"])
        return None

    async def _done_delivery(self, order_id: int) -> tuple[int | None, str | None]:
        """The order's single done delivery picking id, or (None, warning code)."""
        rows = await self._search_all(
            "stock.picking",
            [("fsm_order_id", "=", order_id), ("picking_type_code", "=", "outgoing"), ("state", "=", "done")],
            ["id"],
        )
        if not rows:
            return None, "no_done_delivery"
        if len(rows) > 1:
            return None, "multiple_done_deliveries"
        return int(rows[0]["id"]), None

    async def _plan_return(
        self, picking_id: int, lines: list[ReturnLine]
    ) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
        """Open the wizard, add each line's move tracking, plan the lines: (header, lines, warnings)."""
        wizard = await returns.open_return_wizard(self._execute, picking_id)
        move_ids = [line["move_id"] for line in wizard["lines"]]
        if move_ids:
            moves = await self._execute("stock.move", "read", [move_ids], {"fields": ["has_tracking", "product_uom"]})
            by_id = {int(m["id"]): m for m in moves or []}
            for line in wizard["lines"]:
                move = by_id.get(int(line["move_id"]), {})
                line["has_tracking"] = move.get("has_tracking") or "none"
                line["move_uom_id"] = self._m2o_id(move.get("product_uom"))
        planned, warnings = returns.plan_return_lines(wizard["lines"], lines)
        return wizard["header"], planned, warnings

    async def _incoming_ids(self, order_id: int) -> set[int]:
        """Ids of the order's incoming pickings (any state) — used to spot a return created by a failed call."""
        rows = await self._search_all(
            "stock.picking", [("fsm_order_id", "=", order_id), ("picking_type_code", "=", "incoming")], ["id"]
        )
        return {int(r["id"]) for r in rows}

    async def _finish_return(
        self, order_id: int, picking_id: int, reason: str, photo: str | None, warnings: list[str]
    ) -> FsmReturnDraftResult:
        """Post the reason, attach the photo, read back; the picking is reported whatever fails."""
        await self._post_reason(picking_id, reason, warnings)
        attachment = await self._attach_photo(picking_id, photo, warnings) if photo else None
        try:
            picking, ok = await self._read_back_return(order_id, picking_id)
        except Exception as exc:  # noqa: BLE001 — includes a row the model rejects: never hide the picking
            self.logger.warning("return read-back failed for picking %s: %s", picking_id, type(exc).__name__)
            warnings.append("verification_failed")
            return FsmReturnDraftResult(
                status="partial", picking=StockPicking(id=picking_id), attachment=attachment, warnings=warnings
            )
        if not ok:
            warnings.append("unexpected_return_state")
            return FsmReturnDraftResult(status="error", picking=picking, attachment=attachment, warnings=warnings)
        return FsmReturnDraftResult(
            status="partial" if warnings else "created", picking=picking, attachment=attachment, warnings=warnings
        )

    async def _post_reason(self, picking_id: int, reason: str, warnings: list[str]) -> None:
        """Post the escaped reason on the return; a failure is a warning, never an undo."""
        try:
            await self._execute("stock.picking", "message_post", [[picking_id]], {"body": self._reason_html(reason)})
        except Exception as exc:  # noqa: BLE001 — the return exists; report, never undo
            self.logger.warning("reason post failed for picking %s: %s", picking_id, type(exc).__name__)
            warnings.append("reason_not_recorded")

    async def _attach_photo(self, picking_id: int, photo: str, warnings: list[str]) -> Any:
        """Attach the photo to the return; ``None`` plus a warning when it fails."""
        try:
            return await self.attach_document("stock.picking", picking_id, f"return-{picking_id}-photo", photo)
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("photo attach failed for picking %s: %s", picking_id, type(exc).__name__)
            warnings.append(f"attachment_failed:{type(exc).__name__}")
            return None

    async def _read_back_return(self, order_id: int, picking_id: int) -> tuple[StockPicking, bool]:
        """Read the new return: ``(picking, ok)``; ok = incoming, linked to the order, not draft/done/cancel."""
        fields = [
            "name",
            "state",
            "picking_type_code",
            "fsm_order_id",
            "location_id",
            "location_dest_id",
            "origin",
            "move_ids",
        ]
        row = await self._read_one("stock.picking", picking_id, fields)
        ok = (
            row.get("picking_type_code") == "incoming"
            and self._m2o_id(row.get("fsm_order_id")) == order_id
            and row.get("state") not in ("draft", *_CLOSED_PICKING_STATES)  # spec: never report a draft
        )
        picking = StockPicking(id=picking_id, **{k: (None if v is False else v) for k, v in row.items() if k != "id"})
        return picking, ok

    @staticmethod
    def _reason_html(reason: str) -> str:
        """The reason as a safe chatter body: escaped text in one paragraph.

        Odoo 16 ``message_post`` treats a ``str`` body as HTML (it is sanitized, not escaped), and the
        reason is free text from a user or a model — so markup in it must arrive as literal text.
        """
        return f"<p>{html.escape(reason)}</p>"

    async def _order_moved_since(self, order_id: int, before: dict[str, Any], delivery_id: int) -> bool:
        """True when the order's stage, rep or company moved, or its done delivery changed, since *before*.

        *before* already passed ``_return_refusal``, so a rep or company change covers every new refusal.
        Unlike ``_state_changed_since`` a pending return is not a change here: an order may already
        have one, and that never blocks another return.
        """
        current = await self._read_order_stage(order_id)
        for key in ("stage_id", "person_id", "company_id"):
            if self._m2o_id(current.get(key)) != self._m2o_id(before.get(key)):
                return True
        current_delivery, _ = await self._done_delivery(order_id)
        return current_delivery != delivery_id

    async def _approved_create(
        self,
        order_id: int,
        delivery_id: int,
        data: CreateReturnDraftInput,
        planned: list[dict[str, Any]],
        before: dict[str, Any],
    ) -> FsmReturnDraftResult:
        """Re-check order and plan after approval (stale check), create the return once, then finish. Never replays."""
        if await self._order_moved_since(order_id, before, delivery_id):
            return FsmReturnDraftResult(status="conflict", warnings=["stale_after_approval"])
        header2, planned2, warnings = await self._plan_return(delivery_id, data.lines)
        if warnings or self._line_set(planned2) != self._line_set(planned):
            return FsmReturnDraftResult(status="conflict", warnings=["stale_after_approval"])
        existing = await self._incoming_ids(order_id)
        try:
            picking_id = await returns.create_return(self._execute, delivery_id, header2, planned2)
        except Exception as exc:  # noqa: BLE001 — ambiguous: detect a created return, never replay
            return await self._recover_return(order_id, existing, planned2, exc)
        return await self._finish_return(order_id, picking_id, data.reason, data.photo, [])

    async def _recover_return(
        self, order_id: int, existing: set[int], planned: list[dict[str, Any]], exc: Exception
    ) -> FsmReturnDraftResult:
        """Outcome of an ambiguous ``create_returns`` failure: report OUR return if provable, never replay.

        A timeout or dropped connection can still commit server-side, and another user can create a
        return on the same order meanwhile — so a new incoming picking counts as ours only when its moves
        return exactly the planned delivery moves and quantities. Anything else is ``return_may_exist``.
        """
        self.logger.warning("create_returns failed for order %s: %s", order_id, type(exc).__name__)
        try:
            matches = await self._matching_returns(order_id, existing, planned)
        except Exception as lookup_exc:  # noqa: BLE001 — never let a failed lookup hide a possible return
            self.logger.warning("return lookup failed for order %s: %s", order_id, type(lookup_exc).__name__)
            matches = []
        if len(matches) == 1:
            return FsmReturnDraftResult(
                status="partial", picking=StockPicking(id=matches[0]), warnings=["create_returns_unconfirmed"]
            )
        return FsmReturnDraftResult(
            status="error", warnings=[f"create_failed:{type(exc).__name__}", "return_may_exist"]
        )

    async def _matching_returns(self, order_id: int, existing: set[int], planned: list[dict[str, Any]]) -> list[int]:
        """New incoming pickings of the order whose moves return exactly the planned ``(move_id, quantity)`` set."""
        new = sorted(await self._incoming_ids(order_id) - existing)
        if not new:
            return []
        moves = await self._search_all(
            "stock.move", [("picking_id", "in", new)], ["picking_id", "origin_returned_move_id", "product_uom_qty"]
        )
        returned: dict[int, list[tuple[int, float]]] = {}
        for move in moves:
            picking = self._m2o_id(move.get("picking_id"))
            origin = self._m2o_id(move.get("origin_returned_move_id"))
            if picking is not None:
                returned.setdefault(picking, []).append((origin or 0, float(move.get("product_uom_qty") or 0)))
        wanted = [(move, quantity) for move, quantity, _ in self._line_set(planned)]
        return [picking for picking in new if sorted(returned.get(picking, [])) == wanted]

    async def _approval_summary(
        self,
        order_id: int,
        before: dict[str, Any],
        delivery_id: int,
        data: CreateReturnDraftInput,
        planned: list[dict[str, Any]],
    ) -> str:
        """The approver's question: order, delivery, each product by name and unit, and a one-line reason."""
        label = f"{before['name']} " if before.get("name") else ""
        names = await self._approval_labels(planned)
        items = "; ".join(self._item_label(line, names.get(line.product_id)) for line in data.lines)
        reason = " ".join(data.reason.split())
        if len(reason) > _REASON_PREVIEW:
            reason = reason[: _REASON_PREVIEW - 1] + "…"
        return (
            f"Create an unvalidated return for field service order {label}(#{order_id}) "
            f"against delivery #{delivery_id}: {items}. Reason: «{reason}»"
        )

    async def _approval_labels(self, planned: list[dict[str, Any]]) -> dict[int, tuple[str | None, str | None]]:
        """``product_id -> (name, unit)``; the unit is the PLANNED wizard line's — the one ``create_returns`` uses.

        A product's default unit can differ from its delivery line's (units vs. cases), so it is never shown.
        Names are cosmetic: an unreadable name or unit falls back to the id, never blocks the approval.
        """
        uom_by_product = {int(line["product_id"]): line.get("uom_id") for line in planned if line["quantity"] > 0}
        names = await self._display_names("product.product", list(uom_by_product), "display_name")
        units = await self._display_names("uom.uom", sorted({u for u in uom_by_product.values() if u}), "name")
        return {
            product: (names.get(product), units.get(uom) or (f"uom #{uom}" if uom else None))
            for product, uom in uom_by_product.items()
        }

    async def _display_names(self, model: str, ids: list[int], field: str) -> dict[int, str]:
        """``id -> one-line display text`` of *field*; empty when *ids* is empty or the read fails."""
        if not ids:
            return {}
        try:
            rows = await self._execute(model, "read", [ids], {"fields": [field]})
        except Exception as exc:  # noqa: BLE001 — labels are cosmetic; never block the approval on them
            self.logger.warning("%s names unavailable for approval: %s", model, type(exc).__name__)
            return {}
        return {int(row["id"]): " ".join(str(row[field]).split()) for row in rows or [] if row.get(field)}

    @staticmethod
    def _item_label(line: ReturnLine, label: tuple[str | None, str | None] | None) -> str:
        """``Cola (product 42) x 3 Units`` — the id always present, name and unit when known."""
        name, unit = label or (None, None)
        prefix = f"{name} " if name else ""
        suffix = f" {unit}" if unit else ""
        return f"{prefix}(product {line.product_id}) x {line.quantity:g}{suffix}"

    @staticmethod
    def _line_set(lines: list[dict[str, Any]]) -> list[tuple[int, float, int]]:
        """Comparable view of a plan: ``(move_id, quantity, uom_id)`` of the lines that will be returned.

        The unit is part of what the approver saw, so a unit change after approval is stale too.
        """
        return sorted(
            (int(line["move_id"]), float(line["quantity"]), int(line.get("uom_id") or 0))
            for line in lines
            if line["quantity"] > 0
        )

    @requires_permission("odoo.write")
    @tool_schema(CreateReturnDraftInput)
    async def create_return_draft(
        self,
        order_id: int,
        lines: list[ReturnLine],
        reason: str,
        photo: str | None = None,
    ) -> FsmReturnDraftResult:
        """Create an unvalidated return (Reverse Transfer) after the representative's approval (§8 Q2).

        The result is an incoming picking in a non-final state (observed ``assigned``), never ``draft``.
        Refusals happen before approval; nothing is replayed after an ambiguous failure.
        """
        data = CreateReturnDraftInput(order_id=order_id, lines=lines, reason=reason, photo=photo)
        before = await self._read_order_stage(order_id)
        refusal = self._return_refusal(order_id, before)
        if refusal is not None:
            return refusal
        delivery_id, problem = await self._done_delivery(order_id)
        if delivery_id is None:
            return FsmReturnDraftResult(status="conflict", warnings=[problem or "no_done_delivery"])
        header, planned, warnings = await self._plan_return(delivery_id, data.lines)
        if warnings:
            return FsmReturnDraftResult(status="conflict", warnings=warnings)
        summary = await self._approval_summary(order_id, before, delivery_id, data, planned)
        rep_id = self._m2o_id(before.get("person_id")) or 0
        if not await self._confirm_rep(rep_id, "create_return_draft", summary):
            return FsmReturnDraftResult(status="denied", warnings=["approval_not_granted"])
        return await self._approved_create(order_id, delivery_id, data, planned, before)
