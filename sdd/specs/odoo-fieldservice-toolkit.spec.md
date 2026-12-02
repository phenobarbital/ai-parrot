---
type: feature
base_branch: dev
projects: [ai-parrot-tools]
tags: [odoo, fieldservice, oca, hitl]
docs:
  policy: required
  pages: [wiki/tools/odoo-fieldservice.md]
  api_modules: [parrot_tools.odoo.fieldservice]
---

# Feature Specification: OdooFieldServiceToolkit

**Feature ID**: FEAT-216
**Date**: 2026-06-02
**Updated**: 2026-12-02
**Author**: jesuslarag (initial specification via Claude; revision via Codex)
**Status**: review
**Target version**: 0.x — delivery depends on the deployment contracts in §8

> Source proposal: `sdd/proposals/odoo-fieldservice-toolkit.proposal.md`.
> This revision supersedes the June implementation design, preserving its two resolved owner decisions.
> Code baseline: `6d81ec5509b26fca1d8f729ba7ea752cfdb0790f` on `dev`.
> Field Service is NOT implemented at this baseline. Odoo and Helpdesk are implemented.
> The earlier `approved` status is reopened: unverified deployment/security contracts must be resolved
> before approval and task decomposition. This document does not claim live OCA validation.
>
> **Identity caveat:** `sdd/specs/FEAT-216-okf-knowledge-lint-and-bundle.spec.md` and its task index
> also use FEAT-216. They are unrelated. Address this feature by its full spec path/slug; preserve
> its historical ID without claiming intentional reuse. Resolve the collision before allocating tasks
> or writing new shared `sdd/state/FEAT-216/` artifacts. The original proposal/research remains historical.

---

## 1. Motivation & Business Requirements

### Problem Statement

Field-service representatives execute daily routes recorded in an Odoo installation using OCA
`fieldservice` and `fieldservice_stock`, with deployment-specific route/kiosk customizations.
Their agent needs workflow-shaped operations: list today's field-service orders (FSOs) in route order,
inspect a kiosk, consolidate loading quantities, draft and validate returns, and complete an order.
Odoo remains the system of record; prompts must not invent stock domains, relations, stages or RPCs.

The generic `OdooToolkit` now provides CRUD, metadata, access diagnostics, aggregation, attachments,
transport selection and shell tools. `OdooHelpdeskToolkit` provides an implemented sibling-domain
pattern for Softhealer helpdesk. Neither implements the OCA route workflow. FEAT-216 adds that missing
workflow by extending the generic toolkit, without rebuilding those capabilities or coupling FSM to
Softhealer ticket models.

### Goals

- **G1 — Eight domain operations:** `get_today_fsos`, `get_loading_summary`, `get_kiosk`,
  `create_return_draft`, `validate_loading_pick`, `validate_returns`, `get_return_summary`, `complete_fso`.
- **G2 — Reuse:** subclass `OdooToolkit`; all Odoo RPCs use inherited `_execute`; reuse `_read_one`,
  `_get_fields_metadata`, `attach_document` and existing entity/envelope primitives where applicable.
- **G3 — Typed contracts:** isolated `fieldservice_entities.py`, `fieldservice_inputs.py` and
  `fieldservice_envelopes.py`, following Helpdesk's domain-specific model split.
- **G4 — Authorization:** explicit representative approval before draft creation/completion;
  a real numeric manager PIN checked server-side in Odoo before stock validation. Missing evidence
  or unavailable approval/PIN infrastructure must not authorize a write.
- **G5 — Observable outcomes:** report verified state, wizard requirements, partial mutations and
  attachment failures; never infer completion from a truthy RPC response.
- **G6 — Discovery and compatibility:** FSM-specific model discovery in the subclass, all inherited
  tools retained under `odoo_`, no regression to generic Odoo or Helpdesk APIs.

### Non-Goals (explicitly out of scope)

- Implementing Helpdesk tickets, SLAs, timers, ticket transitions or a ticket-to-FSO bridge.
- Subclassing `OdooHelpdeskToolkit`, copying its Softhealer RPCs, or extracting a new shared domain base.
- Reimplementing authentication, transport detection, JSON-2 mappings, CRUD, schema discovery,
  binary downloads, shell commands or the HITL channel renderer.
- Editing generic `_DEFAULT_KNOWN_MODELS` to make every Odoo deployment advertise OCA models.
- Installing/customizing Odoo modules or claiming all Odoo/OCA versions are supported.
- Narrowing the inherited tool surface or changing its prefix: the owner chose subclass + expose all.
- Deferred: dedicated `ODOO_FIELDSERVICE_*` settings — add only if a separate connection is requested;
  use the generic connection contract now, never the `ODOO_HELPDESK_*` configuration.
- Deferred: arbitrary wizard execution, automatic backorder resolution, route optimization, offline
  synchronization, generic field-mapping engines and new authorization/grant services.
- Deferred: live deployment mutation tests until the target/schema and explicit test environment exist.

### What changed since v0.1

| June assumption | Revised contract |
|---|---|
| Put FSM types in generic `entities.py` / `inputs.py` / `envelopes.py` | Follow Helpdesk's separate domain files; re-export through `models/__init__.py` |
| Append FSM models to the base constant | Override `list_models()` in the FSM subclass, following `helpdesk.py:354` |
| Parent exposes roughly 30 CRUD tools | Inherit the actual current surface, including diagnostics and shell tools; avoid a fixed count |
| One `odoo` prefix has no deployment consequence | Default-prefix Odoo, Helpdesk and FSM toolkits cannot coexist in one ToolManager |
| Decorators imply enforced permission/confirmation | Permission metadata needs a configured resolver; confirmation metadata alone may run without approval |
| Successful validation RPC implies success | Read back picking state; return per-picking outcomes and unhandled wizard metadata |
| `photo` accepts local path/URL/base64 | Domain input accepts strict base64 or HTTP(S) URL; no local-path reader exists |
| FSM field names / manager RPC can be guessed later | Explicit implementation blockers with required evidence in §8 |
| Tests belong in core package | New FSM tests belong to `packages/ai-parrot-tools/tests/odoo/`; retain existing core Odoo tests as regressions |

---

## 2. Architectural Design

### Overview

`OdooFieldServiceToolkit(OdooToolkit)` is a sibling of `OdooHelpdeskToolkit`. It adds eight public
async domain methods and overrides `list_models()`. `AbstractToolkit._generate_tools()` reflects
public async methods, applies the inherited `odoo` prefix and excludes private helpers. No custom
registry, tool factory or second transport is needed.

Preserve the accepted expose-all decision: the same instance also exposes inherited CRUD,
diagnostics and shell tools. Deploy **one default-prefix Odoo-family toolkit per agent**. Fieldservice
and Helpdesk are alternative domain specializations, not dependencies on one another.

```text
Rep agent -> OdooFieldServiceToolkit -> OdooToolkit._execute -> existing transport -> Odoo/OCA
               |                           ^
               |                           |
               +-- rep approval ----------+  HumanInteractionManager, before domain writes
               +-- manager PIN -----------+  verified Odoo RPC, before stock validation
               +-- read-back outcomes         typed FSM envelopes

OdooHelpdeskToolkit -> OdooToolkit             sibling precedent; no FSM-to-Helpdesk calls
```

### Integration Points

| Existing component | Reuse | Boundary |
|---|---|---|
| `OdooToolkit` | Connection, lazy auth, `_execute`, `_read_one`, metadata cache, generic tools | Do not modify its public API or transport lifecycle |
| `OdooHelpdeskToolkit` | Design precedent: domain files, model catalog, read-back envelopes | Do not inherit its credentials, field mappings or private ticket helpers |
| `ModelsResult`, `ModelInfo`, `ModelOperations` | Override `list_models()` with FSM + generic entries, each unique | Catalog ACLs are informational, not record-level authorization |
| `@tool_schema`, `@requires_permission` | Eight input schemas; `odoo.write` metadata for four mutating methods | Decorators annotate; do not enforce permissions on direct Python calls |
| `HumanInteractionManager` | Existing APPROVAL request + timeout/cancellation result | Trusted recipients, strict approval, no approval by default |
| `attach_document` | Attach photo to the newly created return picking | URL/base64 only; partial failure must retain the created picking ID |
| JSON-2 / XML-RPC / JSON-RPC | Existing `_execute` call shape | Transport availability does not prove target OCA compatibility |

### Connection and tool-surface contract

- Retain the base constructor's connection parameters and lazy I/O; accept `transport=` for tests.
  Generic settings are `ODOO_URL`, `ODOO_DATABASE`, `ODOO_USERNAME`, `ODOO_PASSWORD`,
  `ODOO_TIMEOUT`, `ODOO_VERIFY_SSL`. Helpdesk's dedicated keys must not leak into FSM configuration.
- The current base uses `value or ODOO_*` for string settings, including database. An explicit empty
  database therefore does not override a nonempty generic environment value. Document this inherited
  behavior; do not promise Helpdesk-style configuration isolation or silently repair the base here.
- Additional constructor arguments configure only trusted HITL routing (§3 M2). They are not LLM tool
  arguments, and no secret is embedded in source/configuration examples.
- `_FIELDSERVICE_KNOWN_MODELS` initially adds `fsm.order` and `fsm.location`; the override probes the
  same four ACL operations as Helpdesk and returns false operations for an Odoo access error.
  Missing OCA modules do not break construction or imply readable data. Operational calls must surface
  missing-schema errors, rather than turn them into empty successful results.
- Inherit the base `confirming_tools` shell set. Domain rep confirmation is performed explicitly inside
  the two domain methods (§2 Authorization), avoiding a second confirmation round via metadata.
  If a future revision adds metadata-marked methods, union with the base set as Helpdesk does.

### Domain semantics and invariants

The eight names and their argument meanings are retained. The concrete Odoo fields/methods are
**unverified deployment contracts**, not defaults that an implementation may infer from these names.

| Tool | Required behavior | Gate / outcome |
|---|---|---|
| `get_today_fsos(rep_id)` | Select the representative's orders for the business day; use verified route order with `id` tie-breaker; fetch all pages | Read; `list[FsmOrder]` |
| `get_loading_summary(rep_id, date=None)` | Identify the day's loading/outbound pickings through the verified route relation; consolidate stock moves by product and UoM | Read; `list[LoadingSummaryLine]` |
| `get_kiosk(location_id)` | Return location identity, linked address, coordinates and planogram reference using verified relations | Read; `FsmLocation`; missing record is an error |
| `create_return_draft(order_id, lines, reason, photo=None)` | Resolve original delivery/move provenance, validate quantities, obtain rep approval, create draft return and optionally attach photo | Rep approval; `FsmReturnDraftResult` |
| `validate_loading_pick(rep_id, pin)` | Resolve today's loading pickings; validate each only after server-side manager verification | PIN; `FsmValidationResult` |
| `validate_returns(rep_id, pin)` | Resolve today's eligible draft returns with verified route/provenance, excluding unrelated transfers | PIN; `FsmValidationResult` |
| `get_return_summary(rep_id, date=None)` | Consolidate remaining draft-return quantities by product and UoM | Read; `list[ReturnSummaryLine]` |
| `complete_fso(order_id)` | Resolve representative, obtain approval, invoke the verified completion action and verify the terminal postcondition | Rep approval; `FsmStageResult` |

- `rep_id` is an Odoo identifier in the deployment's representative model; it is **not** assumed to be
  `res.users.id`, `hr.employee.id` or `fsm.person.id`. §8 Q1 must fix that meaning consistently.
- Date inputs are strict ISO `YYYY-MM-DD`. Compute the business day's half-open interval `[start, end)`
  in the agreed timezone and convert to Odoo's storage representation. Never use the host's local date
  implicitly. Validate timezone and DST boundary behavior; timezone source is §8 Q1.
- Reads distinguish an empty valid route from a missing field, denied access or missing module.
  Validate required fields with `_get_fields_metadata`; `fields_get` does not prove RPC signatures.
  Handle nullable relational fields (`False`/`None`/`[id, name]`) before model validation.
- Use paginated `search_read` calls with stable ordering for complete route/summary results. Aggregate
  per `(product_id, uom_id)`; never sum incompatible units or guess conversions. Existing generic
  aggregation may be reused only with verified quantities and normalized version-specific responses.
- Return lines require positive product IDs and finite positive quantities, nonempty lines and a
  nonblank reason. Reject duplicates/ambiguous provenance rather than guessing which original move
  to return. UoM, warehouse/source/destination, lot/serial and remaining-returnable quantity rules
  must be fixed in §8 Q2. A generic `stock.picking.create` with guessed locations is not sufficient.
- The supported return-draft path must leave an unvalidated picking. An Odoo wizard that creates a
  confirmed transfer cannot be relabeled as a draft; resolve the lifecycle in §8 Q2.
- Re-read mutable order/picking state after approval before writes. A stale selection needs a new
  approval or a conflict outcome. Multiple RPCs are not atomic; document remaining concurrency limits.
- `photo` is strict base64 or an HTTP(S) URL; reject local paths and arbitrary text before calling
  the permissive inherited binary helper. Attachment policy remains the existing host policy.

### Authorization, secrets and state transitions

**Rep approval:** keep the original `HumanInteractionManager` APPROVAL decision. The toolkit accepts
an injected manager for tests/deployment, or resolves `get_default_human_manager()` lazily. It obtains
target recipients from trusted constructor routing keyed by the verified representative ID, never
from LLM-supplied recipient fields. Set `TimeoutAction.CANCEL`; proceed only for
`status == InteractionStatus.COMPLETED`, `consolidated_value is True` and `timed_out is False`.
Missing routing, no manager/channel, timeout, cancellation, rejection and malformed results cause
no mutation. The summary binds the approval to the actual order, quantities and intended operation.
Direct calls to the domain methods must take the same approval path.

`requires_confirmation` alone is not an enforcement mechanism: `ToolManager._confirm_call()` returns
without approval when no guard is configured. Do not replace the explicit domain gate with that
metadata or implement a second approval service. Inherited shell confirmations remain unchanged.

**Manager PIN:** preserve the owner's decision of a real numeric PIN checked against Odoo `res.users`.
Treat the PIN as an opaque numeric string (including leading zeroes), not an integer, password or API
key. The precise server method, manager identity, company/route scope, attempt throttling and response
contract are unresolved (§8 Q4). Neither `res.users.check_credentials` nor an employee PIN lookup is a
verified public RPC. Do not fetch stored PIN values or compare them client-side. A true boolean alone
is not enough unless the approved server contract also proves manager authority for this operation.

Keep the original `pin` argument for now, but **do not claim a plaintext tool argument is secret-safe**.
Before exposing these tools, verify redaction/non-persistence through tool-call arguments, tracing,
conversation history, exception chains and HTTP/RPC diagnostics. `repr=False`/`SecretStr` alone cannot
prove this. If the existing host cannot meet it, revise the secure-input design before approval;
do not expand this feature into a framework-wide security rewrite silently. Invalid/unavailable PIN
verification returns a sanitized non-success outcome without stock mutation.

**Mutation outcomes:** `button_validate` may return a wizard action or produce no state change.
Read the affected picking after every call, even a wizard response. `ok=True` means every selected
picking is observed in the agreed terminal state. An empty selection is `no_work`, not a successful
validation. Preserve IDs and per-picking outcomes for partial batches; stop the batch at the first
unresolved/error result and mark remaining items `not_attempted`. Do not automatically execute unknown
wizards/backorders or replay ambiguous writes after a timeout.

Apply the same postcondition principle to `complete_fso`: record before/after stage and whether the
agreed terminal predicate holds. An already-complete order is a no-op; an RPC response is not proof
of completion. Do not copy Helpdesk's optional direct-stage fallback into FSM. Any allowed direct
stage write must first be established as the deployment's explicit completion contract (§8 Q5).

**Scope of guarantees:** these gates protect the eight domain methods. Expose-all generic CRUD and
shell tools can reach the same records independently; metadata and model listings are not a security
sandbox. Odoo ACLs/record rules and the configured host permission resolver remain necessary.

### Data Models

All types below are **new**, except the cited shared primitives in §6. Domain files use Pydantic v2;
entities extend `_OdooEntity` (`extra="allow"`), inputs extend `_OdooBaseInput` (`extra="ignore"`).
Result lists/dicts use `Field(default_factory=...)`. No new types are added to generic model files.

| File | Public types / fields |
|---|---|
| `models/fieldservice_entities.py` | `FsmOrder`: inherited `id`/`display_name`, `name: str \| None`, `stage_id: Many2one`, `rep_id: int`, `location_id: Many2one`, `scheduled_start: str \| None`, `route_sequence: int \| None`. `rep_id`, `scheduled_start`, `route_sequence` are normalized output keys, **not asserted Odoo field names**. |
| Same | `FsmLocation`: inherited identity, `name: str \| None`, `partner_id: Many2one`, `address: str \| None`, `latitude: float \| None`, `longitude: float \| None`, `planogram_ref: str \| None`. Normalize verified source fields; unknown optional values stay `None`, never fabricated zero coordinates. |
| `models/fieldservice_inputs.py` | `GetTodayFsosInput(rep_id)`, `GetLoadingSummaryInput(rep_id, date=None)`, `GetKioskInput(location_id)`, `CreateReturnDraftInput(order_id, lines, reason, photo=None)`, `ValidateLoadingPickInput(rep_id, pin)`, `ValidateReturnsInput(rep_id, pin)`, `GetReturnSummaryInput(rep_id, date=None)`, `CompleteFsoInput(order_id)`. Signatures/types match §3. |
| Same | `ReturnLine`: `product_id: int > 0`, `quantity: float > 0` finite. The draft tool rejects products that cannot be unambiguously tied to one allowed source/UoM under §8 Q2. |
| `models/fieldservice_envelopes.py` | `LoadingSummaryLine(product_id: int, product_name: str, uom_id: int, total_qty: float)`; `ReturnSummaryLine(product_id: int, product_name: str, uom_id: int, qty_to_return: float)`. |
| Same | `FsmReturnDraftResult`: `status: Literal["created", "denied", "conflict", "partial", "error"]`, `picking: StockPicking \| None`, `attachment: BinaryFieldResult \| None`, `warnings: list[str]`. `partial` must include the created picking when attachment/another later step fails. |
| Same | `FsmPickingOutcome`: `picking_id: int`, `status: Literal["validated", "already_done", "wizard_required", "unchanged", "error", "not_attempted"]`, `state: str \| None`, `wizard_model: str \| None`, `wizard_id: int \| None`, `message: str \| None`. Only sanitized actionable wizard identifiers; no arbitrary action/context dump. |
| Same | `FsmValidationResult`: `ok: bool`, `status: Literal["validated", "no_work", "denied", "partial", "blocked", "error"]`, `picking_ids: list[int]`, `outcomes: list[FsmPickingOutcome]`, `warnings: list[str]`. IDs identify the selected batch, including failures; `outcomes` is authoritative per ID. |
| Same | `FsmStageResult`: `order_id: int`, `status: Literal["completed", "already_complete", "denied", "conflict", "blocked", "error"]`, `applied: bool`, `from_stage: Many2one`, `stage_id: Many2one`, `stage_name: str \| None`, `method_used: str \| None`, `warnings: list[str]`. `applied` means this invocation changed state; already-complete is false. |

New scalar input constraints must run for direct calls as well as schema-based tool calls. Handle
`ReturnLine` instances and dictionaries arriving from schema serialization; no attribute-only
assumption for nested arguments. Mutating methods report expected workflow failures via the envelopes;
invalid input raises `ValueError`/Pydantic validation errors before mutation. Read-side Odoo failures
retain the existing Odoo exception taxonomy. Secret-bearing failures must never echo their input.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence in §6) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: FSM models | R7 | `_OdooEntity`, `_OdooBaseInput`, `StockPicking`, `BinaryFieldResult`; N1 search found no FSM types | G3, AC3 | Three domain model files | ~170 |
| M2: Toolkit/read tools/catalog | R7 | `OdooToolkit` helpers and Helpdesk catalog pattern; N1 found no FSM toolkit | G1–G3, G6, AC1–AC6 | One subclass, four reads, catalog and trusted HITL configuration | ~220 |
| M3: Workflow writes and gates | R7 | Existing HITL manager, `_execute`, `attach_document`; N2 found no FSM/PIN helper | G1, G4–G5, AC7–AC12 | Four writes and private approval/PIN helpers in the same class | ~260 |
| M4: Exports | R6 | Existing Odoo/model `__init__.py` import + `__all__` sites | G3, G6, AC1, AC3 | Append existing export blocks only | ~35 |
| M5: Tests | R7 | Existing fake transport pattern; N3 found no FSM tests | AC1–AC14 | Model and workflow tests beside tools distribution | 0 non-test |
| M6: Documentation | R7 | Existing Odoo/Helpdesk wiki pages; N3 found no FSM page | AC15 | One domain usage/limitations page | 0 code |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 5 · deferred 3
(dedicated credentials, extra infrastructure/wizard automation, live mutation tests) · est. new non-test
LOC ~685. Counts describe new work; reused code is listed explicitly. Estimates must be revisited after
§8 resolves the actual return and authorization paths, not treated as an implementation commitment.

#### Delegation-eligible modules

| Module | Eligible now? | Decided contracts / remaining blocker |
|---|---|---|
| M1 | no | File layout and API shapes fixed; finalize wire mappings/UoM semantics with Q1–Q3 |
| M2 | no | Base reuse/catalog fixed; target version, day selection, routes and kiosk relations unresolved |
| M3 | no | Gates/outcomes fixed; return lifecycle, PIN RPC/security and completion action unresolved |
| M4 | yes after M1–M3 | Mechanical exports of the exact public types/class; no new API choices |
| M5 | no | Matrix below fixed; RPC fixtures must reflect resolved target contracts |
| M6 | yes after contracts freeze | Document the APIs, inherited exposure and verified deployment limitations |

### Module 1: FSM Pydantic models

- **Paths:** `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py`,
  `fieldservice_inputs.py`, `fieldservice_envelopes.py` (all new in that directory).
- **Responsibility:** implement every type/field in §2 Data Models, with descriptions, strict positive
  IDs/quantities, ISO date checks, numeric-string PIN shape and deterministic defaults.
- **Depends on:** existing shared primitives; resolve §8 before freezing deployment-specific fields.
- **Interface Skeleton:** §2's type table is the complete public data interface. Representative bases:

```python
# New domain modules; bases verified in §6.
class FsmOrder(_OdooEntity):
    """Normalize a verified OCA order; preserve unknown wire fields without guessing mappings."""

class FsmLocation(_OdooEntity):
    """Expose kiosk address, coordinates and planogram from the verified deployment relations."""

class ReturnLine(BaseModel):
    """Positive finite return quantity for a product with unambiguous original-move provenance."""

class CreateReturnDraftInput(_OdooBaseInput):
    """Validate order, nonempty lines/reason and URL/base64 photo before any mutation."""

class FsmValidationResult(BaseModel):
    """Report the selected batch and each verified outcome; never equate RPC truthiness with completion."""
```

### Module 2: Toolkit, read tools and model catalog

- **Path:** `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` (new).
- **Responsibility:** lazy initialization; trusted rep routing; four reads; private selection and
  normalization helpers in this file; FSM catalog override. No new transport/config framework.
- **Depends on:** M1; target/version/field contracts Q1–Q3 and Q6.
- **Interface Skeleton:**

```python
# Base verified: packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py:167.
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
        **kwargs: Any,
    ) -> None:
        """Reuse base connection settings; copy trusted rep-to-recipient routing; perform no I/O."""

    async def list_models(self) -> ModelsResult:
        """List FSM and base models with ACL summaries; preserve base catalog and transport behavior."""

    @tool_schema(GetTodayFsosInput)
    async def get_today_fsos(self, rep_id: int) -> list[FsmOrder]:
        """Return the complete business-day route in verified sequence; reject invalid/missing schema."""

    @tool_schema(GetLoadingSummaryInput)
    async def get_loading_summary(self, rep_id: int, date: str | None = None) -> list[LoadingSummaryLine]:
        """Consolidate all eligible loading moves by product/UoM without mixing incompatible units."""

    @tool_schema(GetKioskInput)
    async def get_kiosk(self, location_id: int) -> FsmLocation:
        """Read verified kiosk relations; raise on missing/inaccessible location, preserve optional nulls."""

    @tool_schema(GetReturnSummaryInput)
    async def get_return_summary(self, rep_id: int, date: str | None = None) -> list[ReturnSummaryLine]:
        """Summarize only the selected route's pending draft returns by product/UoM."""
```

### Module 3: Write workflow, approval and manager authorization

- **Path:** same `fieldservice.py`; sequential after M2.
- **Responsibility:** no mutation without the applicable gate; verified stock/FSO state transitions,
  partial-failure reporting, sanitization and read-back. Private helpers never become tools.
- **Depends on:** M1–M2; Q2/Q4/Q5/Q6. The PIN helper's actual RPC must be supplied by Q4, not fabricated.
- **Interface Skeleton:**

```python
# Methods appended to the M2 class. Decorators verified in §6.
@requires_permission("odoo.write")
@tool_schema(CreateReturnDraftInput)
async def create_return_draft(
    self, order_id: int, lines: list[ReturnLine], reason: str, photo: str | None = None,
) -> FsmReturnDraftResult:
    """Require strict rep approval; create a verified draft; retain picking identity after partial failure."""

@requires_permission("odoo.write")
@tool_schema(ValidateLoadingPickInput)
async def validate_loading_pick(self, rep_id: int, pin: str) -> FsmValidationResult:
    """Authorize manager in Odoo, validate selected loading picks, and report read-back/wizard outcomes."""

@requires_permission("odoo.write")
@tool_schema(ValidateReturnsInput)
async def validate_returns(self, rep_id: int, pin: str) -> FsmValidationResult:
    """Authorize manager in Odoo; process only eligible route returns, stopping after unresolved results."""

@requires_permission("odoo.write")
@tool_schema(CompleteFsoInput)
async def complete_fso(self, order_id: int) -> FsmStageResult:
    """Require rep approval and verify completion; no guessed stage or silent fallback write."""

async def _confirm_rep(self, rep_id: int, operation: str, summary: str) -> bool:
    """Use trusted recipients and the existing APPROVAL manager; missing/rejected/timed-out approval is false."""

async def _verify_manager_pin(self, rep_id: int, pin: str, operation: str) -> bool:
    """Use only the Q4-verified Odoo RPC; bind authority to scope, sanitize failures, never log/persist PIN."""
```

### Module 4: Package exports

- **Paths:** `packages/ai-parrot-tools/src/parrot_tools/odoo/__init__.py`, `models/__init__.py`.
- **Responsibility:** export the toolkit and all types in §2; preserve generic and Helpdesk exports.
- **Depends on:** M1–M3.
- **Interface Skeleton:** `from parrot_tools.odoo import OdooFieldServiceToolkit` and
  `from parrot_tools.odoo.models import <each type listed in §2>`. This module adds no behavior.

### Module 5: Contract and workflow tests

- **Paths:** `packages/ai-parrot-tools/tests/odoo/test_fieldservice_models.py`,
  `packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py` (new).
- **Responsibility:** deterministic tests in §4; fake transport and fake approval manager; no live Odoo,
  Redis, Telegram or LLM requirement. Keep fixtures local rather than importing another test module.
- **Depends on:** M1–M4 and resolved target contracts.
- **Interface Skeleton:** pytest test cases listed in §4; no product API. Fixture factory shape follows
  `_fake_transport(uid: int = 2241) -> MagicMock` at the verified Helpdesk test anchor in §6.

### Module 6: Documentation

- **Path:** `wiki/tools/odoo-fieldservice.md` (new).
- **Responsibility:** §10; distinguish implemented generic capabilities from the new workflow and its
  deployment prerequisites. Record the supported target only after verification.
- **Depends on:** M1–M4.
- **Interface Skeleton:** documentation contract in §10; no Python API or runtime registration.

---

## 4. Test Specification

### Unit Tests

| Test / behavior group | Modules | Required evidence |
|---|---|---|
| `test_fsm_input_validation` | M1/M3 | Invalid IDs, empty/duplicate lines, nonfinite/negative quantities, blank reason, malformed dates/PIN, local-path photo rejected before mutation; PIN absent from validation messages |
| `test_fsm_wire_normalization` | M1/M2 | False/None/list relations, missing optional address/coords/planogram, extra wire fields preserved; no fabricated required values |
| `test_fieldservice_surface_and_exports` | M2/M4 | Exactly eight additional domain methods; overridden catalog; inherited tool names remain; helpers/HITL routing not exposed; all new types importable |
| `test_inherited_confirmation_metadata` | M2 | Base shell confirmation markers survive subclass creation |
| `test_fieldservice_configuration_and_lifecycle` | M2 | Generic config/explicit args/injected transport, no Helpdesk fallback; lazy construction and inherited empty-database behavior documented/tested |
| `test_fieldservice_catalog_is_local` | M2 | FSM and base ACL entries unique; denied/missing model reported; generic and Helpdesk catalogs unchanged |
| `test_route_selection_and_day_bounds` | M2 | Verified rep/date/company domains, timezone/DST, stable route ordering and pagination; no cross-route leakage |
| `test_summaries_product_uom_and_provenance` | M2 | Complete-page totals, draft/outbound distinction, exclusion of done/cancelled or unrelated transfers, separate units |
| `test_kiosk_verified_relations` | M2 | Address/coordinate/planogram source mapping; missing record/schema errors differ from optional nulls |
| `test_rep_approval_fails_closed` | M3 | Missing manager/targets/channel, denial, timeout, cancellation, malformed boolean: no write/attachment/action RPC |
| `test_rep_approval_binds_payload` | M3 | Trusted recipients, order/lines/reason in prompt, one gate per operation, changed state after approval produces conflict; direct calls also gate |
| `test_return_draft_provenance_and_partial_failure` | M3 | Correct original moves, quantity/UoM constraints and draft lifecycle; photo failure retains picking; no automatic create replay |
| `test_manager_pin_scope_and_redaction` | M3 | Leading zeroes, invalid/non-manager/wrong-scope/unavailable verifier: no validation; no PIN in logs, results, errors, traces or persisted history under supported host |
| `test_validation_readback_wizard_and_partial_batch` | M3 | True RPC/no change, wizard, already done, no work, denial, first failure and not-attempted remainder; `ok` matches actual postconditions |
| `test_complete_fso_postcondition` | M3 | Confirmed transition, already complete, no-op/wizard, concurrent change; no guessed stage fallback |
| `test_fieldservice_json2_call_contracts` | M2/M3 | Pass emitted call tuples through real `Json2Transport._build_body`; ACL `operation`, domain reads, create/write, record actions and Q4 named args map correctly |

### Integration Tests

| Test | Description |
|---|---|
| `test_route_workflow_fake_services` | Loading summary/validation → orders → kiosk → draft return → return summary/validation → complete; injected services, exact RPC trace and postconditions |
| `test_fieldservice_tool_dispatch` | Generated ToolkitTool serialization (nested dict/model inputs), configured host permission denial, explicit rep gate, and non-exposure of private helpers |
| `test_default_prefix_collision` | Register FSM with generic Odoo or Helpdesk in the real ToolManager; existing collision error, no silent overwrite |

These are in-process integration tests, not live Odoo or deterministic E2E-gate scenarios. No `e2e`
frontmatter/plan is declared for this document. Test names are planned behaviors, not claims that tests
already exist. M5 creates the two FSM files; existing paths below are regression evidence only.

### Validation Contract

tests:
- packages/ai-parrot-tools/tests/odoo/test_fieldservice_models.py
- packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py
- packages/ai-parrot/tests/test_odoo_toolkit.py
- packages/ai-parrot/tests/test_odoo_helpdesk_models.py
- packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py
- packages/ai-parrot/tests/test_odoo_helpdesk_normalize.py
- packages/ai-parrot/tests/test_odoo_json2_transport.py
- packages/ai-parrot-tools/tests/odoo/test_json2_transport.py
markers: none

Use the activated shared environment. In an implementation worktree set
`PYTHONPATH=packages/ai-parrot-tools/src:packages/ai-parrot/src`; never `uv sync` there. Store logs in
`artifacts/logs/`. Run `black` and `ruff check` on changed Python files. This specification-only refresh
requires document/anchor validation; it does not claim execution of the future FSM test contract.

---

## 5. Acceptance Criteria

- [ ] **AC1:** `OdooFieldServiceToolkit(OdooToolkit)` is importable from `parrot_tools.odoo`; exactly
  eight new domain tools plus the overridden catalog and inherited tool surface are discoverable.
- [ ] **AC2:** All Odoo RPCs use `_execute`; lazy authentication/transport cleanup and the accepted
  `odoo` prefix remain intact. Co-registration limitation is tested and documented.
- [ ] **AC3:** All §2 models exist in domain files and exports; validated inputs and relational
  normalization work for both direct calls and generated tool serialization.
- [ ] **AC4:** FSM model discovery is subclass-local. No generic/Helpdesk model-catalog or API changes.
- [ ] **AC5:** Verified representative, business-day, route-order and provenance mappings drive reads;
  pagination and UoM-aware totals are complete and deterministic.
- [ ] **AC6:** Kiosk data uses verified relations; missing schema/access errors are not disguised as
  empty successful results or invented field values.
- [ ] **AC7:** Draft creation and FSO completion require explicit affirmative rep approval; missing
  infrastructure, rejection, cancellation, timeout or stale state cannot cause mutation.
- [ ] **AC8:** Manager verification proves authorized scope in Odoo before validation; the PIN remains
  a numeric string, never becomes a stored credential or a client-side credential comparison.
- [ ] **AC9:** Secret-handling evidence covers the supported host's input/history/trace/error paths;
  the PIN is absent from logs, persisted conversations, returned data and RPC exception text.
- [ ] **AC10:** Return drafts preserve verified delivery provenance, quantities/UoM and draft state;
  photo accepts URL/base64 only; partial creation/attachment failure reports the created picking ID.
- [ ] **AC11:** Stock validation reports per-picking state, wizards, no-work and partial batches;
  `ok=True` requires observed terminal postconditions for a nonempty selection.
- [ ] **AC12:** Completion verifies the actual FSO postcondition and reports no-op/conflict/error;
  there is no silent action-to-stage-write fallback or automatic replay of ambiguous mutations.
- [ ] **AC13:** All new and existing regression operands in §4 pass; real JSON-2 argument mapping is
  exercised, without a new transport layer or an unsupported cross-version claim.
- [ ] **AC14:** Existing generic/Helpdesk exports and inherited shell confirmations remain; no new
  public API, file or dependency beyond §§2–3/6–7 without revising this spec.
- [ ] **AC15:** §10 documentation exists and explains setup, connection defaults, trusted rep routing,
  full inherited exposure, one-default-prefix-toolkit-per-agent rule and verified limitations.
- [ ] **AC16 (readiness):** Q0–Q6 have concrete resolutions/evidence before approval/decomposition;
  task ownership uses this slug and does not attach work to the unrelated OKF feature.

---

## 6. Codebase Contract

Verified on 2026-12-02 against `6d81ec5509b26fca1d8f729ba7ea752cfdb0790f`. Anchors are repository paths;
re-verify before implementation. This section documents Python contracts, **not** the live OCA schema.

### Verified Imports and Existing Signatures

| Symbol / contract | Verified at |
|---|---|
| `from parrot_tools.odoo import OdooToolkit, OdooHelpdeskToolkit, OdooError, OdooRPCError` | `packages/ai-parrot-tools/src/parrot_tools/odoo/__init__.py:22` (imports and following exports) |
| `OdooToolkit`, `tool_prefix = "odoo"`, base `confirming_tools` | `packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py:167`, `:186`, `:189` |
| `OdooToolkit.__init__(self, url: str \| None = None, database: str \| None = None, username: str \| None = None, password: str \| None = None, timeout: int \| None = None, verify_ssl: bool \| None = None, protocol: Protocol = "auto", transport: AbstractOdooTransport \| None = None, **kwargs: Any) -> None` | `packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py:197` |
| `async _execute(self, model: str, method: str, args: list[Any] \| None = None, kwargs: dict[str, Any] \| None = None) -> Any` | `packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py:278` |
| `async _read_one(self, model: str, record_id: int, fields: list[str] \| None = None) -> dict[str, Any]` | `packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py:294` |
| `async _get_fields_metadata(self, model: str) -> dict[str, Any]` | `packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py:307` |
| `async attach_document(self, res_model: str, res_id: int, name: str, source: str, mimetype: Optional[str] = None, description: Optional[str] = None) -> BinaryFieldResult` | `packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py:923`; binary source handling at `:319` |
| Module-level `_DEFAULT_KNOWN_MODELS`; base `list_models()` iterates this constant | `packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py:144`, `:368` |
| Helpdesk subclass; inherited confirmation-set union; dedicated config; catalog override | `packages/ai-parrot-tools/src/parrot_tools/odoo/helpdesk.py:120`, `:123`, `:211`, `:354` |
| Helpdesk `_transition` reads back state and reports `applied`, warning/fallback behavior | `packages/ai-parrot-tools/src/parrot_tools/odoo/helpdesk.py:819` |
| `from parrot_tools.odoo.models.entities import _OdooEntity, Many2one, StockPicking` | `packages/ai-parrot-tools/src/parrot_tools/odoo/models/entities.py:22`, `:19`, `:227` |
| `from parrot_tools.odoo.models.inputs import _OdooBaseInput` | `packages/ai-parrot-tools/src/parrot_tools/odoo/models/inputs.py:19` |
| `ModelOperations`, `ModelInfo`, `ModelsResult`; `BinaryFieldResult` re-export | `packages/ai-parrot-tools/src/parrot_tools/odoo/models/envelopes.py:27`, `:36`, `:44`; `packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py:17` |
| `TicketTransitionResult` / domain-input precedent | `packages/ai-parrot-tools/src/parrot_tools/odoo/models/helpdesk_envelopes.py:83`; `packages/ai-parrot-tools/src/parrot_tools/odoo/models/helpdesk_inputs.py:9` |
| `from parrot.tools.decorators import requires_permission, tool_schema` | `packages/ai-parrot/src/parrot/tools/decorators.py:9`, `:39` |
| Reflection/exclusions and permission/confirmation metadata propagation | `packages/ai-parrot/src/parrot/tools/toolkit.py:575`, `:713`, `:724` |
| ToolManager raises prefixed name collision; optional guard is not fail-closed when absent | `packages/ai-parrot/src/parrot/tools/manager.py:985`, `:1787` |
| `from parrot.human import HumanInteractionManager, HumanInteraction, InteractionType, InteractionStatus, TimeoutAction, get_default_human_manager` | `packages/ai-parrot/src/parrot/human/__init__.py:25`, `:99` (lazy exports/default getter) |
| `async request_human_input(self, interaction: HumanInteraction, channel: str = "telegram") -> InteractionResult` | `packages/ai-parrot/src/parrot/human/manager.py:321` |
| `HumanInteraction(question, target_humans, interaction_type, timeout_action, ...)`; `InteractionResult.status/consolidated_value/timed_out` | `packages/ai-parrot/src/parrot/human/models.py:380`, `:541`; enums at `:60`, `:71`, `:83` |
| `from parrot_tools.odoo.transport.base import AbstractOdooTransport`; `Protocol` accepted modes | `packages/ai-parrot-tools/src/parrot_tools/odoo/transport/json2.py:29` (existing import); `packages/ai-parrot-tools/src/parrot_tools/odoo/transport/detect.py:30` |
| `Json2Transport._build_body(method: str, args: list[Any] \| None, kwargs: dict[str, Any] \| None) -> dict[str, Any]` | `packages/ai-parrot-tools/src/parrot_tools/odoo/transport/json2.py:108` |
| JSON-2 named argument mappings, including `check_access_rights(operation=...)`, record-id action fallback; signature-error-specific create fallback | `packages/ai-parrot-tools/src/parrot_tools/odoo/transport/json2.py:108`, `:228` |
| Generic versus Helpdesk settings | `packages/ai-parrot/src/parrot/conf.py:935`, `:944` |
| `_fake_transport(uid: int = 2241) -> MagicMock`; `_make_helpdesk_toolkit(...)` | `packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py:68`, `:90` |

### RPC shape constraints

Use `_execute(model, "search_read", [domain], {"fields": fields, "order": order, "limit": limit,
"offset": offset})`, `_execute(model, "read", [[id]], {"fields": fields})`,
`_execute(model, "create", [values])` and `_execute(model, "write", [[id], values])` following the
existing transport contract. Record actions use `[[id]]`; further arguments must have verified names
in `kwargs`. The generic JSON-2 fallback accepts no positional arguments or one ID collection, not
arbitrary positional wizard/PIN arguments. ACL checks `[operation]` are now explicitly supported.
The current create fallback is owned by the transport; do not add another retry in the domain layer.

### Does NOT Exist (Anti-Hallucination)

- **N1:** `OdooFieldServiceToolkit`, `FsmOrder`, `FsmLocation`, `fieldservice.py`, the three FSM model
  modules. Search: `rg -n 'OdooFieldServiceToolkit|FsmOrder|FsmLocation' packages/ai-parrot-tools/src
  packages/ai-parrot/src` returned no matches; Odoo package file inventory has no FSM files.
- **N2:** `_verify_manager_pin` or an existing FSM completion/return implementation. Search:
  `rg -n '_verify_manager_pin|def .*fso|fsm.order|fsm.location' packages/ai-parrot-tools/src
  packages/ai-parrot/src` returned no implementation. No verified public Odoo manager-PIN endpoint
  can be inferred from that absence.
- **N3:** the two planned FSM test files and `wiki/tools/odoo-fieldservice.md`; package/test/wiki
  inventories contain existing Odoo and Helpdesk coverage but no Field Service implementation page/tests.
- `ODOO_FIELDSERVICE_*` constants are absent; no such import is authorized by this spec.
- No polymorphic base `known_models` hook: assigning a subclass `_DEFAULT_KNOWN_MODELS` would not
  affect the base loop. Use an override, as the implemented Helpdesk does.
- `_resolve_binary_source` is not a local-file reader. `get_tools_filtered` is a permission-context
  API, not an `exclude=` convenience wrapper. `requires_permission` is metadata, not direct-call enforcement.
- Do not use legacy root `parrot/` filesystem paths or import concrete tools from `parrot.tools.odoo`.

### Edit Sites (Blueprint Anchors)

These are **future implementation sites**, not files changed by this specification refresh.
Created paths were checked absent; modification anchors must be re-counted at task decomposition.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/__init__.py` | MODIFY | `from .helpdesk import OdooHelpdeskToolkit` / `__all__ = [` | `:29` / `:31` | 1 / 1 |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py` | MODIFY | `from .helpdesk_entities import (` / `__all__ = [` | `:57` / `:128` | 1 / 1 |
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_models.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py` | CREATE | — | — | — |
| `wiki/tools/odoo-fieldservice.md` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Async I/O through inherited helpers, private workflow helpers in `fieldservice.py`, descriptive
  Google-style tool docstrings and strict type hints. Use `self.logger` with sanitized messages.
- Reuse the actual Helpdesk layout and read-back approach, not its private Softhealer operations or
  configuration. No new normalizer module is needed; small FSM transformations stay private locally.
- Pydantic validation is necessary at both generated-tool and direct-call boundaries. Never trust
  an LLM-supplied `rep_id` as proof that the caller owns the route; enforce deployment access rules.
- Existing confirmation metadata is advisory without configured enforcement. Test the actual gates,
  not just attributes. Do not double-prompt for the explicit domain approval.
- Use strict positive input identifiers; output relational normalization must preserve absence.
  Do not silently drop unsupported mandatory fields to obtain an apparently successful response.

### Known Risks / Gotchas

- **Full inherited exposure (accepted):** generic writes can bypass FSM-specific workflow gates.
  This spec does not claim end-to-end authorization isolation for an expose-all agent.
- **Configuration fallback:** unlike Helpdesk, FSM deliberately retains generic settings. Explicit
  empty strings can fall back to generic environment values; deployment must verify effective config.
- **Deployment evidence:** Helpdesk targets Softhealer/Odoo 19; that does not establish an OCA version
  or Navigator schema. Wrong fields generally cause RPC errors and must not be hidden as empty routes.
- **Secret lifecycle:** a numeric PIN tool argument can enter history/traces before its method runs.
  Q4/AC9 are release blockers, not a promise fulfilled by avoiding one logger call.
- **Stock correctness:** source moves, UoM, serial/lot constraints and partial returns require target
  evidence. Drafting a stock transfer is not equivalent to reversing a delivery.
- **Transactions and concurrency:** separate RPCs may commit independently. Re-read state; preserve
  partial results; no automatic retry after uncertain network failure. Cross-request idempotency is
  not promised without a verified server operation/unique reference in Q2.
- **Identity collision:** never launch workers by bare FEAT-216 until Q0 is resolved; shared state may
  otherwise attach this feature's tasks/evidence to the unrelated OKF specification.

### External Dependencies

| Dependency | Existing evidence | Requirement |
|---|---|---|
| Pydantic v2 | `packages/ai-parrot/pyproject.toml:54` (`pydantic>=2.12.5,<3`) | Reuse installed dependency; no new package |
| Odoo transport/tool and human primitives | Verified imports in §6 | Existing workspace packages only |
| OCA `fieldservice` / `fieldservice_stock` and local customizations | Original requirement; target not verified | Pin deployment version/schema/RPC contracts in §8; no Odoo installation work here |

No new Python dependency. The server-side PIN contract must already exist or be delivered separately;
its absence cannot be filled with an invented RPC in this toolkit.

---

## 8. Open Questions

### Resolved (carried forward from proposal)

- [x] **How is the "manager PIN" implemented?** — *Resolved in proposal*: a real numeric PIN
  verified against Odoo `res.users` (the `pin` arg is a true secret checked via Odoo credentials,
  e.g. `check_credentials` / a `res.users` PIN field). This preserves the business decision, not a
  verified public RPC; Q4 must resolve the actual secure contract.
- [x] **Subclass vs. compose, and tool surface?** — *Resolved in proposal*: subclass `OdooToolkit`
  and expose all (8 FSM tools + inherited CRUD). Retained; includes the broader current parent surface.

### Unresolved implementation/readiness blockers

All owners below are **jesuslarag / target Odoo maintainer**, except Q0 (repository SDD maintainer).
These questions do not prevent this document refresh; they prevent claiming an approved executable
implementation plan. Do not resolve them by choosing plausible Odoo fields in code.

| ID | Required resolution/evidence | Blocks |
|---|---|---|
| **Q0** | Reconcile the historical FEAT-216 collision with the OKF spec/index; establish canonical feature/task/state ownership without silently renumbering either feature | Task allocation/shared state |
| **Q1** | Target Odoo version, OCA addon revisions and relevant local addon path; exact representative model/relation, order scheduled-date field, route sequence, loading/return picking links, company scope and business timezone source; sample sanitized schema/records | Reads, selection, routing, supported-version claim |
| **Q2** | Exact return-creation method/wizard and call tuple; original delivery/move provenance, draft lifecycle, UoM/quantity and lot/serial rules, loading-pick cardinality, safe repeated-call behavior; verified `button_validate` outcomes | Return draft, both validations, summaries |
| **Q3** | Exact location→address/coordinates/planogram mapping; whether planogram is a field or attachment and what stable reference representation it exposes | Kiosk mapping |
| **Q4** | Exact server-side manager-PIN method and named args; manager identity and scope, response/error semantics, rate limit, secure collection/redaction/history path; evidence that supported hosts do not persist/echo the PIN | Both validation tools; security approval |
| **Q5** | Exact completion action or approved explicit stage update, target stage/terminal predicate, expected-current-state behavior, and whether outstanding return/stock work blocks completion | `complete_fso` |
| **Q6** | Trusted mapping from representative IDs to approval recipients/channel, caller-to-route access rules, configured permission resolver and confirmation infrastructure for inherited tools | Safe deployment and approval fixtures |

The original unresolved ordering/representative, planogram, PIN-RPC and completion questions are
preserved in Q1/Q3/Q4/Q5, with stock lifecycle and deployment/auth evidence made explicit.

---

## 9. Design Research Cross-Check

**Status: skipped for a new independent review.** This is an in-place refresh of an existing spec;
the source proposal remains `status: review`, not an accepted exploration document. No new independent
review was run or claimed. The existing Helpdesk research was consulted as historical evidence and
its relevant observations were rechecked against current code:

| Evidence | Disposition for this revision | Landed in |
|---|---|---|
| `sdd/state/FEAT-616/design_research/suggestions.json`, S1 model registration | CONFIRM: use actual subclass catalog override, not a hypothetical base hook | §§2–3 |
| S2 credentials | CONFIRM the fallback hazard; retain generic config by scope, do not import Helpdesk credentials | §§2/7 |
| S3 narrowing / S4 distinct prefix | REJECT changing resolved owner policy in this refresh; retain full surface/prefix and document collision/bypass consequences | §§1–2/7 |
| S5–S6 JSON-2 argument mapping | CONFIRM need to verify emitted calls; current ACL mapping is already implemented, so do not spec redundant transport changes | §§4/6 |
| S7 postcondition verification | CONFIRM read-back; do not copy Helpdesk fallback stages into FSM without an approved target contract | §§2/5 |
| S8 wire normalization / S10 confirmation inheritance | CONFIRM domain normalization and preservation of base shell confirmations | §§2–4 |
| S9 arbitrary ticket patches / S11 ticket statistics | Out of scope: no ticket patch/stats API is added; UoM-aware FSM summaries have their own tests | §§1/4 |

The Necessity Ladder and acceptance matrix cover the new work. Open target/security contracts keep
this revision at `review`, regardless of document lint or the governing-decision audit result.

---

## 10. Documentation

- **Policy:** `required`.
- **Create:** `wiki/tools/odoo-fieldservice.md` with the eight tools, typed outcomes, generic connection
  settings, trusted rep approval setup, manager-PIN prerequisites, supported deployment evidence,
  units/day selection, draft/validation/completion semantics, wizard/partial-failure recovery and
  URL/base64 photo examples. Use fake identifiers and environment-sourced credentials only.
- Explain the boundaries between Odoo, Softhealer Helpdesk and OCA Field Service, the expose-all
  consequence, default-prefix collision, permission enforcement prerequisites and direct-call gates.
- **API modules:** `parrot_tools.odoo.fieldservice`; all public model and tool docstrings explain input
  validation, failure outcomes and the verified deployment limits.
- Existing `wiki/tools/odoo-helpdesk.md` and `wiki/tools/odoo_toolkit_capabilities.md` are references;
  no historical Helpdesk/base spec rewrite is required for this feature.

## Worktree Strategy

- This revision edits the existing spec in place; no implementation worktree or task index is created.
- After Q0–Q6 are resolved and status is approved, decompose **this full spec path**. Use the standard
  `.parrot/worktrees/` provisioning workflow and the reconciled feature identity; do not use the old
  `.claude/worktrees/` example or allocate by the ambiguous bare ID.
- Per-spec isolation; M1 → M2 → M3 → M4 → M5/M6. M2/M3 share `fieldservice.py` and are sequential.
- Generic Odoo/Helpdesk and current JSON-2 changes are already present at the recorded baseline.
  Do not schedule their reimplementation. Deployment/PIN contracts remain external prerequisites.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-06-02 | jesuslarag (via Claude) | Initial draft from FEAT-216 proposal |
| 0.2 | 2026-12-02 | jesuslarag (via Codex) | Revisit against implemented Odoo/Helpdesk and current JSON-2/HITL contracts; domain model split, local catalog, verified outcomes, scoped modules/tests/docs, refreshed anchors and explicit readiness blockers; reopen as review |
