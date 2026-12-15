"""OCA Field Service toolkit (FEAT-936): route reads and gated workflow writes over OdooToolkit."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from parrot.human import HumanInteractionManager
from parrot.interfaces.odoointerface import OdooError
from parrot.tools.decorators import requires_permission, tool_schema  # noqa: F401, E501  (used by TASK-6484)
from parrot_tools.odoo.models.envelopes import ModelInfo, ModelOperations, ModelsResult
from parrot_tools.odoo.toolkit import OdooToolkit, _DEFAULT_KNOWN_MODELS

from .models.fieldservice_entities import FsmLocation, FsmOrder
from .models.fieldservice_envelopes import LoadingSummaryLine, ReturnSummaryLine
from .models.fieldservice_inputs import (
    GetKioskInput,
    GetLoadingSummaryInput,
    GetReturnSummaryInput,
    GetTodayFsosInput,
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
        rows = await self._search_all("fsm.location", [("id", "in", sorted(set(location_ids)))], ["tz"])
        return {int(row["id"]): row.get("tz") or "UTC" for row in rows}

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
        fields = [f for f in _LOCATION_FIELDS if f in meta]
        row = await self._read_one("fsm.location", location_id, fields)
        if not row:
            raise OdooError(f"fsm.location {location_id} not found")
        return self._to_location(row)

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
