# TASK-6482: OdooFieldServiceToolkit — constructor, catalog, get_today_fsos, get_kiosk

**Feature**: FEAT-936 — OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fieldservice-toolkit.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6481
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2, first half. This task creates `fieldservice.py` with:
- the subclass and its constructor (trusted HITL routing and `company_id`, spec v0.5.1);
- the FSM catalog override;
- the shared private read helpers;
- two of the four reads: `get_today_fsos` and `get_kiosk`.

The wire mappings come from spec §8 Q1/Q3 (resolved from live evidence). `rep_id` is `fsm.person.id`.
The business day is the date of `scheduled_date_start` in the **location's** timezone (`fsm.location.tz`).
There is no route order, so results are ordered by location name, then `id`.

---

## Scope

**Ladder**: R7 · reuses `OdooToolkit` (`odoo/toolkit.py:167`, `_execute` `:278`, `_read_one` `:294`, `_get_fields_metadata` `:307`) and the catalog-override precedent `OdooHelpdeskToolkit.list_models` (`odoo/helpdesk.py:354`) · est. 220 LOC (M2 total, shared with TASK-6483)

- Create `OdooFieldServiceToolkit(OdooToolkit)` with the M2 constructor, which takes the keyword-only
  `human_manager`, `approval_channel`, `approval_targets` and `company_id`. Copy the targets dict and do
  no I/O.
- Add `_FIELDSERVICE_KNOWN_MODELS` and override `list_models()`. It iterates
  `_FIELDSERVICE_KNOWN_MODELS + _DEFAULT_KNOWN_MODELS` and probes the four ACL operations, exactly like
  Helpdesk.
- Add private helpers (never tools, so they start with `_`):
  - `_order_domain(...)` — applies `company_id` when set;
  - `_search_all(model, domain, fields, order)` — paginated `search_read`;
  - `_location_tz(ids)` — location id → tz;
  - `_local_date(dt_str, tz)`;
  - `_to_order(row)`;
  - `_to_location(row)`.
- Implement `get_today_fsos(rep_id)` and `get_kiosk(location_id)`.

**NOT in scope**:
- `get_loading_summary` / `get_return_summary` (TASK-6483).
- Any write or gate (TASK-6484 and later batches).
- Exports (TASK-6485).
- Tests (TASK-6487).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` | CREATE | Toolkit class, catalog, helpers, two reads |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.human import HumanInteractionManager  # verified: packages/ai-parrot/src/parrot/human/__init__.py:42 (lazy export map)
from parrot.interfaces.odoointerface import OdooError  # verified: packages/ai-parrot/src/parrot/interfaces/odoointerface.py:27 (helpdesk.py:18 imports it the same way)
from parrot.tools.decorators import requires_permission, tool_schema  # verified: packages/ai-parrot/src/parrot/tools/decorators.py:9, :39
from parrot_tools.odoo.models.envelopes import ModelInfo, ModelOperations, ModelsResult  # verified: odoo/models/envelopes.py:36, :27, :44
from parrot_tools.odoo.toolkit import OdooToolkit, _DEFAULT_KNOWN_MODELS  # verified: odoo/toolkit.py:167, :144 (helpdesk.py:87 imports both the same way)
from .transport import AbstractOdooTransport, Protocol  # verified: odoo/toolkit.py:134-136
from .models.fieldservice_entities import FsmLocation, FsmOrder  # created by TASK-6481
from .models.fieldservice_inputs import GetKioskInput, GetTodayFsosInput  # created by TASK-6481
```

### Existing Signatures to Use
```python
# packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py
_DEFAULT_KNOWN_MODELS: tuple[tuple[str, str], ...] = (...)  # line 144
class OdooToolkit(AbstractToolkit):  # line 167
    tool_prefix = "odoo"  # line 186
    def __init__(self, url=None, database=None, username=None, password=None, timeout=None,
                 verify_ssl=None, protocol: Protocol = "auto",
                 transport: AbstractOdooTransport | None = None, **kwargs: Any) -> None:  # line 197; sets self.logger
    async def _execute(self, model: str, method: str, args: list[Any] | None = None,
                       kwargs: dict[str, Any] | None = None) -> Any:  # line 278
    async def _read_one(self, model: str, record_id: int, fields: list[str] | None = None) -> dict[str, Any]:  # line 294 — {} when missing
    async def _get_fields_metadata(self, model: str) -> dict[str, Any]:  # line 307 — cached fields_get
    async def list_models(self) -> ModelsResult:  # line 368

# packages/ai-parrot-tools/src/parrot_tools/odoo/helpdesk.py
    async def list_models(self) -> ModelsResult:  # line 354 — copy this loop shape
```

**Odoo wire contract (spec §8 Q1/Q3, live evidence, read-only):**
- `fsm.order`: `person_id` (m2o `fsm.person`), `location_id` (m2o `fsm.location`), `stage_id`, `name`,
  `scheduled_date_start` (datetime string, UTC), `company_id`.
- `fsm.location`: `name`, `ref`, `partner_id`, `street`, `city`, `zip`, `state_id`, `country_id`,
  `partner_latitude`, `partner_longitude` (always `0` in the target, so they become `None`), `tz`, and the
  deployment addon field `replenishment_product_template_id` (m2o; may be absent in other deployments).

### Does NOT Exist
- ~~`fsm.route.dayroute` as a day selector~~ — 1:1 with orders and has no `company_id` (§8 Q1): never query it.
- ~~a route sequence field~~ — `route_sequence` stays `None`.
- ~~`fsm.person.tz` as the timezone~~ — unreliable (§8 Q1). Use `fsm.location.tz`.
- ~~a `known_models` hook on the base class~~ — override `list_models()` (spec §6).
- ~~`ODOO_FIELDSERVICE_*` settings~~ — generic `ODOO_*` only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py#OdooToolkit",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py#OdooToolkit._execute",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py#OdooToolkit._read_one",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py#OdooToolkit._get_fields_metadata",
    "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/helpdesk.py#OdooHelpdeskToolkit.list_models"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Every RPC goes through `self._execute` (AC2). Use the shape
  `_execute(model, "search_read", [domain], {"fields": ..., "order": ..., "limit": ..., "offset": ...})` (spec §6).
- Functions: complexity ≤ 10 and ≤ 60 lines. Keep helpers small; private names start with `_` so
  `_generate_tools()` never exposes them.
- A missing record or schema raises; it never comes back as an empty success (AC6). `get_kiosk` raises
  `OdooError` when `_read_one` returns `{}`.
- Normalize relations: `False`/`None` → `None`; `[id, name]` stays as is.
- Coordinates equal to `0` / `0.0` / `False` become `None` (spec §8 Q3).
- Time zones use `zoneinfo.ZoneInfo` (stdlib). An unknown or empty tz falls back to `"UTC"` and logs
  a debug line. Never use the host's local time (spec §2).

---

## Implementation Blueprint

### Steps (in order)
1. Write block 1 (imports, catalog, class, constructor, `list_models`) — *why*: fixed by the M2 skeleton and the Helpdesk precedent.
2. Write block 2 (private helpers) — *why*: TASK-6483 and TASK-6484 reuse them.
3. Write block 3 (`get_today_fsos`, `get_kiosk`) and fill every `FILL IN`.
4. `ruff check` + `black` on the file.

### `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` (CREATE) — block 1 of 3
```python
"""OCA Field Service toolkit (FEAT-936): route reads and gated workflow writes over OdooToolkit."""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from parrot.human import HumanInteractionManager
from parrot.interfaces.odoointerface import OdooError
from parrot.tools.decorators import requires_permission, tool_schema  # noqa: F401  (requires_permission used by TASK-6484)
from parrot_tools.odoo.models.envelopes import ModelInfo, ModelOperations, ModelsResult
from parrot_tools.odoo.toolkit import OdooToolkit, _DEFAULT_KNOWN_MODELS

from .models.fieldservice_entities import FsmLocation, FsmOrder
from .models.fieldservice_inputs import GetKioskInput, GetTodayFsosInput
from .transport import AbstractOdooTransport, Protocol

#: FSM catalog entries, same shape as ``_DEFAULT_KNOWN_MODELS``; module-private.
_FIELDSERVICE_KNOWN_MODELS: tuple[tuple[str, str], ...] = (
    ("fsm.order", "Field Service Order"),
    ("fsm.location", "Field Service Location"),
)
_ORDER_FIELDS = ["name", "stage_id", "person_id", "location_id", "scheduled_date_start", "company_id"]
_LOCATION_FIELDS = [
    "name", "ref", "partner_id", "street", "city", "zip", "state_id", "country_id",
    "partner_latitude", "partner_longitude", "tz", "replenishment_product_template_id",
]
_PAGE = 200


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
```
**Why this shape**: the constructor signature is the M2 skeleton (spec v0.5.1 added `company_id`). The
catalog loop is the Helpdesk override with the FSM list in front. Both catalog lists are disjoint, so
entries stay unique (test `test_fieldservice_catalog_is_local`).

### `fieldservice.py` — block 2 of 3 (private helpers, inside the class)
```python
    def _order_domain(self, *clauses: tuple[str, str, Any]) -> list[Any]:
        """Build an fsm.order domain with the configured company scope."""
        domain: list[Any] = list(clauses)
        if self._company_id is not None:
            domain.append(("company_id", "=", self._company_id))
        return domain

    async def _search_all(self, model: str, domain: list[Any], fields: list[str], order: str = "id") -> list[dict[str, Any]]:
        """Fetch every page of a search_read with stable ordering."""
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            page = await self._execute(
                model, "search_read", [domain], {"fields": fields, "order": order, "limit": _PAGE, "offset": offset}
            ) or []
            rows.extend(page)
            if len(page) < _PAGE:
                return rows
            offset += _PAGE

    async def _location_tz(self, location_ids: list[int]) -> dict[int, str]:
        """Return location id → IANA tz name (``"UTC"`` when unset)."""
        # FILL IN: one search_read on fsm.location [("id","in",ids)] fields ["tz"]; map id → tz or "UTC" — bounded by §8 Q1 (location tz, never person tz)
        raise NotImplementedError

    @staticmethod
    def _local_date(value: str | None, tz_name: str) -> date | None:
        """Convert an Odoo UTC datetime string to the calendar date in *tz_name*."""
        # FILL IN: parse "%Y-%m-%d %H:%M:%S" as UTC; astimezone(ZoneInfo(tz)); on ZoneInfoNotFoundError use UTC — bounded by spec §2 (no host local time)
        raise NotImplementedError

    @staticmethod
    def _m2o_id(value: Any) -> int | None:
        """Return the id of a many2one wire value (``[id, name]`` / ``False`` / ``None``)."""
        return int(value[0]) if isinstance(value, (list, tuple)) and value else None

    @classmethod
    def _to_order(cls, row: dict[str, Any]) -> FsmOrder:
        """Normalize an fsm.order row; wire fields are preserved as extras."""
        # FILL IN: FsmOrder(**row, rep_id=_m2o_id(person_id), scheduled_start=row.get("scheduled_date_start")); False → None for m2o — bounded by spec §2 Data Models
        raise NotImplementedError

    @classmethod
    def _to_location(cls, row: dict[str, Any]) -> FsmLocation:
        """Normalize an fsm.location row: joined address, None coordinates when 0, planogram name."""
        # FILL IN: address = ", ".join of street/city/zip/state name/country name present; lat/lon None when falsy; planogram_ref = name of replenishment_product_template_id or None — bounded by §8 Q3, AC6
        raise NotImplementedError
```
**Why**: `_search_all` guarantees complete pages (AC5). The tz helpers implement the date-only plan in
§8 Q1. A placeholder slot falls on the same calendar date in every US zone, so the comparison is made
in the location's zone.

### `fieldservice.py` — block 3 of 3 (two reads, inside the class)
```python
    @tool_schema(GetTodayFsosInput)
    async def get_today_fsos(self, rep_id: int) -> list[FsmOrder]:
        """Return the representative's orders for today, in each kiosk's own timezone.

        ``rep_id`` is an ``fsm.person`` id. Odoo stores no route order for this deployment, so
        orders come back by location name then id — this is not a driving sequence.
        """
        self.logger.debug("get_today_fsos rep=%s", rep_id)
        now = datetime.now(UTC)
        lo = (now - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")
        hi = (now + timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")
        domain = self._order_domain(
            ("person_id", "=", rep_id), ("scheduled_date_start", ">=", lo), ("scheduled_date_start", "<", hi)
        )
        rows = await self._search_all("fsm.order", domain, _ORDER_FIELDS)
        # FILL IN: tz map via _location_tz; keep rows whose _local_date(scheduled_date_start, tz) == now in that tz;
        #          sort by (location name, id); return [_to_order(r)] — bounded by §8 Q1, AC5
        raise NotImplementedError

    @tool_schema(GetKioskInput)
    async def get_kiosk(self, location_id: int) -> FsmLocation:
        """Read one kiosk (``fsm.location``); raise when it is missing or inaccessible."""
        meta = await self._get_fields_metadata("fsm.location")
        fields = [f for f in _LOCATION_FIELDS if f in meta]
        row = await self._read_one("fsm.location", location_id, fields)
        if not row:
            raise OdooError(f"fsm.location {location_id} not found")
        return self._to_location(row)
```
**Why**: `get_kiosk` asks only for fields the server declares, so deployments without the planogram
addon still work, and a missing record raises (AC6). `get_today_fsos` reads a ±2-day UTC window, then
filters by the local date. That costs one extra RPC for the tz map, and it is how timezone/DST
correctness is kept (test `test_route_selection_and_day_bounds`).

### FILL IN checklist
- [ ] `_location_tz` — one RPC, location tz, UTC fallback; bounded by §8 Q1
- [ ] `_local_date` — UTC parse → zone date, no host local time; bounded by spec §2
- [ ] `_to_order` — `rep_id` from `person_id`, relation normalization; bounded by spec §2
- [ ] `_to_location` — address, None coordinates, planogram name; bounded by §8 Q3, AC6
- [ ] `get_today_fsos` — local-date filter and ordering; bounded by §8 Q1, AC5

---

## Acceptance Criteria

- [ ] `OdooFieldServiceToolkit` constructs with a fake transport and performs no I/O in `__init__`.
- [ ] `list_models()` returns FSM + base entries, each unique; an `OdooError` probe yields false operations.
- [ ] `get_today_fsos` applies `person_id`, the UTC window and `company_id` (when set), and fetches every page.
      It keeps only the orders whose local date is today, ordered by location name then id.
- [ ] `get_kiosk` raises on a missing record; zero coordinates become `None`; absent fields are not requested.
- [ ] No private helper appears in the generated tool list.
- [ ] `ruff check` is clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py -q`
- `pytest packages/ai-parrot/tests/test_odoo_toolkit.py -q`

---

## Test Specification

The behavioral tests for this task live in TASK-6487 (`test_fieldservice_toolkit.py`), which runs after
the exports exist. Here, keep the existing Odoo/Helpdesk suites green (no base-class changes).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug odoo-fieldservice-toolkit --feature-id FEAT-936`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/odoo-fieldservice-toolkit.json`
4. **Verify the Codebase Contract** before writing any code
5. **Update status** → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** from the blueprint; complete every `# FILL IN:`; never change a fixed signature or path
7. **Verify** the acceptance criteria — run the Validation Commands
8. **Commit the code** — only the files this task lists
9. **Close** with `parrot sdd task close TASK-6482 odoo-fieldservice-toolkit verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-15
**Notes**: `fieldservice.py` created per blueprint. Additions beyond the blueprint, all private: module-level `_zone()`
(UTC fallback + debug log), `_m2o_name()`, `_ODOO_DT_FORMAT`. `False` wire values are normalized to `None` for
every key, not only relations. Black split the `requires_permission` import, so the `noqa` was re-attached on one line.
Validation: test_odoo_helpdesk_toolkit + test_odoo_toolkit 94 passed; ruff clean; fake-transport smoke run
(window domain with company_id, ordering by location name then id, tz-aware day filter, zero coords to None,
missing kiosk raises, catalog unique, no private helper in the tool list).

**Deviations from spec**: none
