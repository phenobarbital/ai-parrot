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

**Feature ID**: FEAT-936
**Date**: 2026-06-02
**Updated**: 2026-12-15
**Author**: jesuslarag (initial specification via Claude; revision via Codex; template conformance via Claude)
**Status**: approved
**Target version**: 0.x — delivery depends on the deployment contracts in §8

> Source proposal: `sdd/proposals/odoo-fieldservice-toolkit.proposal.md`; its research stays in
> `sdd/state/FEAT-216/` under the historical ID.
> This revision supersedes the June implementation design, preserving its two resolved owner decisions.
> Code baseline: `cf9eab6789` on `dev` (re-verified 2026-12-14). `parrot_tools/odoo/` is byte-identical to the
> previous baseline `bd41d0354c`; only `parrot/human/`, `parrot/tools/{toolkit,manager}.py` and `parrot/conf.py`
> anchors moved, and the HITL journal changed `request_human_input` failure modes (§2 Authorization).
> Live schema evidence for §8 was read on 2026-12-14 from the target deployment (Odoo 16.0,
> read-only `fields_get`/`search_read`/`search_count`); deployment identifiers are kept out of this spec.
> As of 2026-12-15 (v0.6), Q1, Q2, Q3, Q5 and Q6 are resolved (Q2 by one controlled write test on a
> staging deployment); Q4 needs a server-side method that the deployment does not have yet (a
> proposal to its Odoo maintainers is in progress); Q7 (read path first, scope unchanged) and Q8 (no
> outbound webhook: consumers poll by `write_date`) are answered.
> This document does not claim live OCA validation.
>
> **Renumbered (§8 Q0):** this feature carried FEAT-216 until 2026-12-02, which collided with
> `sdd/specs/FEAT-216-okf-knowledge-lint-and-bundle.spec.md` (index and 6 tasks done). That spec keeps
> FEAT-216; this one takes the reserved FEAT-936. The proposal and `sdd/state/FEAT-216/` keep the old ID.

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
pattern for Softhealer helpdesk. Neither implements the OCA route workflow. This feature adds that missing
workflow by extending the generic toolkit, without rebuilding those capabilities or coupling FSM to
Softhealer ticket models.

### Goals

- **G1 — Nine domain operations:** `get_today_fsos`, `get_loading_summary`, `get_kiosk`,
  `create_return_draft`, `validate_loading_pick`, `validate_returns`, `get_return_summary`, `complete_fso`,
  and (v0.6) `get_fso_detail`, a per-order read for consumers that show one order with its stock lines.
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
| `photo` accepts local path/URL/base64 | `create_return_draft` accepts a base64 image only (bare or `data:image/...;base64,`; no other URL: a model-supplied URL would make the server fetch internal hosts); no local-path reader exists |
| FSM field names / manager RPC can be guessed later | Explicit implementation blockers with required evidence in §8 |
| Tests belong in core package | New FSM tests belong to `packages/ai-parrot-tools/tests/odoo/`; retain existing core Odoo tests as regressions |

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:1dab38811dda4ade28d5c672f1a3eba66d94e5e8302010964601547d6df83343 evaluation_digest=sha256:b28b14a1d4d0b676f62f274918de536afb3769a490e63b461078597ccb2397f3 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

`OdooFieldServiceToolkit(OdooToolkit)` is a sibling of `OdooHelpdeskToolkit`. It adds nine public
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
| `attach_document` | Attach photo to the newly created return picking | base64 only from `create_return_draft`; partial failure must retain the created picking ID |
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

### Domain semantics and invariants

The original eight names and their argument meanings are retained; v0.6 adds `get_fso_detail`. The concrete Odoo fields/methods are
**unverified deployment contracts**, not defaults that an implementation may infer from these names.

| Tool | Required behavior | Gate / outcome |
|---|---|---|
| `get_today_fsos(rep_id)` | Select the representative's orders for the business day; use verified route order with `id` tie-breaker; fetch all pages | Read; `list[FsmOrder]` |
| `get_loading_summary(rep_id, date=None)` | Identify the day's loading/outbound pickings through the verified route relation; consolidate stock moves by product and UoM | Read; `list[LoadingSummaryLine]` |
| `get_kiosk(location_id)` | Return location identity, linked address, coordinates and planogram reference using verified relations | Read; `FsmLocation`; missing record is an error |
| `create_return_draft(order_id, lines, reason, photo=None)` | Resolve the order's single done delivery and its moves, check each quantity against the wizard's returnable quantity, obtain rep approval, run the Reverse Transfer wizard (§8 Q2), record the reason, optionally attach the photo, read the new picking back | Rep approval; `FsmReturnDraftResult` |
| `validate_loading_pick(rep_id, pin)` | Resolve today's loading pickings; validate each only after server-side manager verification | PIN; `FsmValidationResult` |
| `validate_returns(rep_id, pin)` | Resolve today's eligible draft returns with verified route/provenance, excluding unrelated transfers | PIN; `FsmValidationResult` |
| `get_return_summary(rep_id, date=None)` | Consolidate remaining draft-return quantities by product and UoM | Read; `list[ReturnSummaryLine]` |
| `complete_fso(order_id)` | Resolve representative, obtain approval, invoke the verified completion action and verify the terminal postcondition | Rep approval; `FsmStageResult` |
| `get_fso_detail(order_id)` | One order (company-scoped) with its kiosk, its delivery and return pickings and their move lines (demand, done, state, returned-move link) and the `returns_pending` flag | Read; `FsmOrderDetail`; missing or out-of-scope order is an error; an unreadable kiosk degrades to `location=None` + warning `kiosk_unreadable`; `returns_pending` is derived from the pickings already read |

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
- **Return lifecycle (resolved, §8 Q2):** the Reverse Transfer wizard creates an *unvalidated* incoming
  picking in state `assigned` (observed), not `draft`. The method name `create_return_draft` is kept
  (fixed API), but its contract, envelope and docs say "unvalidated return": success means the read-back
  picking is incoming, linked to the order (`fsm_order_id`) and in neither `done` nor `cancel`. Never
  report or write its state as `draft`.
- One call returns against **one** done delivery picking. Lines that resolve to several done deliveries
  of the order, a product that appears on more than one move of that picking, or a lot/serial-tracked
  move (`has_tracking != "none"`) end in `status="conflict"` with a warning code and no write; tracked
  products are deferred. Quantities are in the original move's unit of measure; a wizard line whose
  `uom_id` (Odoo 16: the product's base unit) differs from the move's `product_uom` is refused as
  `uom_mismatch:<product_id>` rather than converted, and an unreadable move unit as
  `unit_unverified:<product_id>` (PR #2401 review, finding 4).
- Re-read mutable order/picking state after approval before writes. A stale selection needs a new
  approval or a conflict outcome. Multiple RPCs are not atomic; document remaining concurrency limits.
- `photo` is a base64 image (bare, or a `data:image/...;base64,` URL, stored bare) whose bytes carry a
  JPEG/PNG/GIF/WebP/HEIF signature; reject other URLs, local paths and arbitrary text before calling
  the permissive inherited binary helper. Attachment policy remains the existing host policy.

### Authorization, secrets and state transitions

**Rep approval:** keep the original `HumanInteractionManager` APPROVAL decision. The toolkit accepts
an injected manager for tests/deployment, or resolves `get_default_human_manager()` lazily. It obtains
target recipients from trusted constructor routing keyed by the verified representative ID, never
from LLM-supplied recipient fields. Set `TimeoutAction.CANCEL`; proceed only for
`status == InteractionStatus.COMPLETED`, `consolidated_value is True` and `timed_out is False`.
Missing routing, no manager/channel, timeout, cancellation, rejection and malformed results cause
no mutation. Since FEAT-951/993/995, `request_human_input` journals the request to a durable Redis
event stream **before** dispatch and can raise `HitlAuditUnavailable` (or `ValueError` on a journal or
ambient-message conflict): `_confirm_rep` catches every exception from the approval call and treats it
as *not approved*, never as a retry-and-proceed. Delivery failures still only log, so "no channel" or
"no delivered recipient" surfaces as a timeout; if fail-fast is wanted, `_confirm_rep` checks the
manager's registered channels itself. Consensus can return `consolidated_value={"conflict": True, ...}`,
which the strict `is True` check already rejects. The summary binds the approval to the actual order, quantities and intended operation.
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
prove this. If the existing host cannot meet it, revise the secure-input design in this spec before
the M3 validation tasks start; do not expand this feature into a framework-wide security rewrite silently. Invalid/unavailable PIN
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
The Module 1 Interface Skeleton (§3) fixes every type's file and fields. This table records the semantics
a signature cannot express.

| Type(s) | Semantics |
|---|---|
| `FsmOrder` | `rep_id`, `scheduled_start`, `route_sequence` are normalized output keys, **not asserted Odoo field names** (§8 Q1). v0.6: `rep_id` is optional — orders can exist before a representative is assigned, and `get_fso_detail` must return them; `None` means unassigned, never a fabricated id. `get_today_fsos` always fills it (it filters by representative). |
| `FsmLocation` | Normalize verified source fields; unknown optional values stay `None`, never fabricated zero coordinates (§8 Q3). |
| The nine `*Input` types | One per tool; field names and types match the §3 tool signatures. |
| `ReturnLine` | The draft tool rejects products that cannot be unambiguously tied to one allowed source/UoM under §8 Q2. |
| `LoadingSummaryLine`, `ReturnSummaryLine` | One line per `(product_id, uom_id)`; quantities in different units are never summed. |
| `FsmReturnDraftResult` | `created` = the read-back picking is an unvalidated return of the order. `partial` must include the created picking when recording the reason, the attachment or the read-back fails. |
| `FsmMoveLine`, `FsmPickingDetail`, `FsmOrderDetail` | (v0.6) Read-only view of one order: `demand_qty` = `product_uom_qty`, `done_qty` = `quantity_done`, `returned_move_id` = `origin_returned_move_id`; one `FsmPickingDetail` per non-cancelled picking, split into `deliveries` (outgoing) and `returns` (incoming). |
| `FsmPickingOutcome` | Only sanitized actionable wizard identifiers; no arbitrary action/context dump. |
| `FsmValidationResult` | `picking_ids` identify the selected batch, including failures; `outcomes` is authoritative per ID. |
| `FsmStageResult` | `applied` means this invocation changed state; already-complete is `False`. |

New scalar input constraints must run for direct calls as well as schema-based tool calls. Handle
`ReturnLine` instances and dictionaries arriving from schema serialization; no attribute-only
assumption for nested arguments. Mutating methods report expected workflow failures via the envelopes;
invalid input raises `ValueError`/Pydantic validation errors before mutation. Read-side Odoo failures
retain the existing Odoo exception taxonomy. Secret-bearing failures must never echo their input.

---

## 3. Module Breakdown

#### Necessity Ladder

Paths abbreviate `odoo/` = `packages/ai-parrot-tools/src/parrot_tools/odoo/` and
`parrot/` = `packages/ai-parrot/src/parrot/`. Every anchor is also in §6.

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: FSM models | R7 | `_OdooEntity`, `Many2one`, `StockPicking` — verified: `odoo/models/entities.py:22`, `:19`, `:227`; `_OdooBaseInput` — `odoo/models/inputs.py:19`; `BinaryFieldResult` — `odoo/models/envelopes.py` (re-exported at `odoo/models/__init__.py:17`). Nothing covers FSM types: Does NOT Exist N1 (query: `rg -n 'OdooFieldServiceToolkit\|FsmOrder\|FsmLocation' packages/ai-parrot-tools/src packages/ai-parrot/src`) | G3, AC3 | Three domain model files, 21 types (v0.6: +`GetFsoDetailInput`, `FsmMoveLine`, `FsmPickingDetail`, `FsmOrderDetail`) | ~210 |
| M2: Toolkit, read tools, catalog | R7 | `OdooToolkit` — `odoo/toolkit.py:167` (`_execute` `:278`, `_read_one` `:294`, `_get_fields_metadata` `:307`); catalog-override precedent `OdooHelpdeskToolkit.list_models` — `odoo/helpdesk.py:354`. No FSM toolkit: Does NOT Exist N1 (same query) | G1–G3, G6, AC1–AC6, AC17 | One subclass, five reads (v0.6: +`get_fso_detail`), catalog override, trusted HITL routing | ~270 |
| M3: Workflow writes and gates | R7 | `OdooToolkit._execute` — `odoo/toolkit.py:278`; `attach_document` — `odoo/toolkit.py:923`; `HumanInteractionManager.request_human_input` — `parrot/human/manager.py:1399`. No FSM write or PIN helper: Does NOT Exist N2 (query: `rg -n '_verify_manager_pin\|def .*fso\|fsm.order\|fsm.location' packages/ai-parrot-tools/src packages/ai-parrot/src`) | G1, G4–G5, AC7–AC12 | Four writes and two private gate helpers in the M2 class; v0.6 puts the Reverse Transfer mechanics (onchange, line planning, create/create_returns) in the private `odoo/fieldservice_returns.py`, testable without the toolkit class | ~300 |
| M4: Exports | R6 | Existing import blocks and `__all__` lists — §6 Edit Sites MODIFY rows (`odoo/__init__.py:29`, `:31`; `odoo/models/__init__.py:93`, `:128`) | G3, G6, AC1, AC3 | Appended imports and `__all__` entries only | ~35 |
| M5: Tests | R7 | Fake-transport pattern `_fake_transport` — `packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py:68`. No FSM tests: Does NOT Exist N3 (query: `ls packages/ai-parrot-tools/tests/odoo/`) | AC1–AC14 | Two test files beside the tools distribution | 0 non-test |
| M6: Documentation | R7 | Existing pages `wiki/tools/odoo-helpdesk.md`, `wiki/tools/odoo_toolkit_capabilities.md`. No FSM page: Does NOT Exist N3 (query: `ls wiki/tools/ \| grep -i odoo`) | AC15 | One usage/limitations page | 0 code |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 5 · deferred 3 · est. new LOC ~815

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure. Revisit the
  M2/M3 estimates once §8 Q2/Q4 fix the actual return and authorization paths.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: FSM models | no | File layout, type names and fields fixed by the M1 skeleton | Wire mappings and UoM semantics wait for §8 Q1–Q3 |
| M2: Toolkit, read tools, catalog | no | Base reuse, constructor, catalog override and read signatures fixed by the M2 skeleton | Target version, day selection, routes and kiosk relations wait for §8 Q1, Q3, Q6 |
| M3: Workflow writes and gates | no | Gates, outcomes and envelopes fixed by §2 and the M3 skeleton; Q2 call path fixed in §8 | PIN RPC and secret path (Q4) are open; the return path needs the wizard semantics, not pattern-following |
| M4: Exports | yes | Exact names in the M4 skeleton; appended at the §6 Edit Sites anchors | — (runs after M1–M3) |
| M5: Tests | no | Test matrix fixed in §4; fixture shape follows `_fake_transport` | RPC fixtures must reflect the resolved Q1–Q5 contracts |
| M6: Documentation | yes | Page path and contents fixed in §10 | — (runs after the contracts freeze) |

### Module 1: FSM Pydantic models

- **Paths:** `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py`,
  `fieldservice_inputs.py`, `fieldservice_envelopes.py` (all new in that directory).
- **Responsibility:** implement every type and field below, with descriptions, strict positive
  IDs/quantities, ISO date checks, numeric-string PIN shape and deterministic defaults.
- **Depends on:** existing shared primitives only. The deployment-specific wire mappings into these
  normalized fields wait for §8 Q1–Q3.
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:

```python
# packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py  (new)
from .entities import Many2one, _OdooEntity  # verified: odoo/models/entities.py:19, :22


class FsmOrder(_OdooEntity):
    """Normalized OCA field-service order; keeps unknown wire fields (extra="allow") without guessing mappings."""

    name: str | None = None
    stage_id: Many2one = None
    rep_id: int | None = None             # normalized key (§8 Q1); v0.6: None for an unassigned order (get_fso_detail)
    location_id: Many2one = None
    scheduled_start: str | None = None    # normalized key (§8 Q1)
    route_sequence: int | None = None     # normalized key (§8 Q1)


class FsmLocation(_OdooEntity):
    """Kiosk identity, address, coordinates and planogram from the verified relations (§8 Q3)."""

    name: str | None = None
    partner_id: Many2one = None
    address: str | None = None
    latitude: float | None = None         # None when unknown; never a fabricated 0.0
    longitude: float | None = None
    planogram_ref: str | None = None


# packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py  (new)
from pydantic import BaseModel, Field
from .inputs import _OdooBaseInput  # verified: odoo/models/inputs.py:19


class ReturnLine(BaseModel):
    """Positive finite return quantity for a product with unambiguous original-move provenance."""

    product_id: int = Field(..., ge=1)
    quantity: float = Field(..., gt=0, allow_inf_nan=False)


class GetTodayFsosInput(_OdooBaseInput):
    """Input for get_today_fsos: the representative whose business-day route is listed."""

    rep_id: int = Field(..., ge=1)


class GetLoadingSummaryInput(_OdooBaseInput):
    """Input for get_loading_summary; `date` is strict ISO YYYY-MM-DD, default today in the §8 Q1 timezone."""

    rep_id: int = Field(..., ge=1)
    date: str | None = None


class GetKioskInput(_OdooBaseInput):
    """Input for get_kiosk."""

    location_id: int = Field(..., ge=1)


class CreateReturnDraftInput(_OdooBaseInput):
    """Validate order, nonempty lines, nonblank reason and base64 photo before any mutation."""

    order_id: int = Field(..., ge=1)
    lines: list[ReturnLine] = Field(..., min_length=1)   # duplicates rejected
    reason: str                                          # nonblank after strip
    photo: str | None = None                             # base64 image only; other URLs and local paths rejected


class ValidateLoadingPickInput(_OdooBaseInput):
    """Input for validate_loading_pick; `pin` is a numeric string (leading zeroes kept), never echoed in errors."""

    rep_id: int = Field(..., ge=1)
    pin: str


class ValidateReturnsInput(_OdooBaseInput):
    """Input for validate_returns; same PIN rules as ValidateLoadingPickInput."""

    rep_id: int = Field(..., ge=1)
    pin: str


class GetReturnSummaryInput(_OdooBaseInput):
    """Input for get_return_summary; same date rules as GetLoadingSummaryInput."""

    rep_id: int = Field(..., ge=1)
    date: str | None = None


class CompleteFsoInput(_OdooBaseInput):
    """Input for complete_fso."""

    order_id: int = Field(..., ge=1)


class GetFsoDetailInput(_OdooBaseInput):
    """Input for get_fso_detail (v0.6)."""

    order_id: int = Field(..., ge=1)


# packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py  (new)
from typing import Literal
from pydantic import BaseModel, Field
from .entities import Many2one, StockPicking  # verified: odoo/models/entities.py:19, :227
from .envelopes import BinaryFieldResult      # verified: defined in odoo/models/envelopes.py, re-exported odoo/models/__init__.py:17
from .fieldservice_entities import FsmLocation, FsmOrder  # v0.6: FsmOrderDetail embeds them


class LoadingSummaryLine(BaseModel):
    """Loaded quantity of one product in one unit of measure."""

    product_id: int
    product_name: str
    uom_id: int
    total_qty: float


class ReturnSummaryLine(BaseModel):
    """Remaining draft-return quantity of one product in one unit of measure."""

    product_id: int
    product_name: str
    uom_id: int
    qty_to_return: float


class FsmReturnDraftResult(BaseModel):
    """Outcome of create_return_draft; `partial` keeps the created picking when a later step fails."""

    status: Literal["created", "denied", "conflict", "partial", "error"]
    picking: StockPicking | None = None
    attachment: BinaryFieldResult | None = None
    warnings: list[str] = Field(default_factory=list)


class FsmPickingOutcome(BaseModel):
    """Read-back outcome of one picking; wizard identifiers only, never a raw action/context dump."""

    picking_id: int
    status: Literal["validated", "already_done", "wizard_required", "unchanged", "error", "not_attempted"]
    state: str | None = None
    wizard_model: str | None = None
    wizard_id: int | None = None
    message: str | None = None


class FsmValidationResult(BaseModel):
    """Selected batch plus per-picking outcomes; `ok` only when every picking reached the terminal state."""

    ok: bool
    status: Literal["validated", "no_work", "denied", "partial", "blocked", "error"]
    picking_ids: list[int] = Field(default_factory=list)
    outcomes: list[FsmPickingOutcome] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class FsmStageResult(BaseModel):
    """Before/after stage of complete_fso; `applied` is True only when this call changed state."""

    order_id: int
    status: Literal["completed", "already_complete", "denied", "conflict", "blocked", "error"]
    applied: bool
    from_stage: Many2one = None
    stage_id: Many2one = None
    stage_name: str | None = None
    method_used: str | None = None
    warnings: list[str] = Field(default_factory=list)


class FsmMoveLine(BaseModel):
    """One stock move of an order's picking (v0.6); quantities are in the move's own unit of measure."""

    move_id: int
    product_id: int
    product_name: str
    uom_id: int
    demand_qty: float
    done_qty: float
    state: str
    returned_move_id: int | None = None   # origin_returned_move_id: the delivery move this line returns


class FsmPickingDetail(BaseModel):
    """One non-cancelled delivery or return picking of the order with its move lines (v0.6)."""

    picking_id: int
    name: str | None = None
    state: str
    picking_type_code: Literal["outgoing", "incoming"]
    location_id: Many2one = None
    location_dest_id: Many2one = None
    date_done: str | None = None
    lines: list[FsmMoveLine] = Field(default_factory=list)


class FsmOrderDetail(BaseModel):
    """Read-only view of one order (v0.6): order, kiosk, deliveries, returns and the returns_pending flag."""

    order: FsmOrder
    location: FsmLocation | None = None
    deliveries: list[FsmPickingDetail] = Field(default_factory=list)
    returns: list[FsmPickingDetail] = Field(default_factory=list)
    returns_pending: bool = False          # same predicate complete_fso uses to block
    warnings: list[str] = Field(default_factory=list)  # `kiosk_unreadable`: kiosk read failed, location None
```

### Module 2: Toolkit, read tools and model catalog

- **Path:** `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` (new).
- **Responsibility:** lazy initialization; trusted rep routing; four reads; private selection and
  normalization helpers in this file; FSM catalog override. No new transport/config framework.
- **Depends on:** M1; target/version/field contracts Q1–Q3 and Q6.
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:

```python
# packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py  (new)
from parrot.human import HumanInteractionManager  # verified: parrot/human/__init__.py:42 (lazy export)
from parrot.tools.decorators import requires_permission, tool_schema  # verified: parrot/tools/decorators.py:9, :39
from parrot_tools.odoo.models.envelopes import ModelsResult  # verified: odoo/models/envelopes.py:44
from .toolkit import OdooToolkit  # verified: odoo/toolkit.py:167
from .transport import AbstractOdooTransport, Protocol  # verified: odoo/toolkit.py:134-136 imports them the same way

#: FSM catalog entries ("fsm.order", "fsm.location"), same shape as odoo/toolkit.py:144; module-private.
_FIELDSERVICE_KNOWN_MODELS: tuple[tuple[str, str], ...]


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

        `company_id` is the target `res.company` id (§8 Q1 tenant scope); when set, every `fsm.order`
        domain adds `("company_id", "=", company_id)`. It is configuration, never an LLM argument.
        """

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

    @tool_schema(GetFsoDetailInput)
    async def get_fso_detail(self, order_id: int) -> FsmOrderDetail:
        """Read one order within the company scope, its kiosk and its non-cancelled pickings with move lines.

        Reuses `_order_domain`, `_search_all`, `_to_order` and `_to_location`; raises on a missing or
        out-of-scope order. `returns_pending` uses the same predicate as `complete_fso`. Read-only, no gate.
        """
```

### Module 3: Write workflow, approval and manager authorization

- **Path:** same `fieldservice.py`; sequential after M2.
- **Responsibility:** no mutation without the applicable gate; verified stock/FSO state transitions,
  partial-failure reporting, sanitization and read-back. Private helpers never become tools.
- **Depends on:** M1–M2; Q2/Q4/Q5/Q6. The PIN helper's actual RPC must be supplied by Q4, not fabricated.
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:

```python
# packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py  (methods of the M2 class)
# Decorators verified: parrot/tools/decorators.py:9 (requires_permission), :39 (tool_schema).
@requires_permission("odoo.write")
@tool_schema(CreateReturnDraftInput)
async def create_return_draft(
    self, order_id: int, lines: list[ReturnLine], reason: str, photo: str | None = None,
) -> FsmReturnDraftResult:
    """Require strict rep approval; create an unvalidated return via the Reverse Transfer wizard (§8 Q2).

    Order: validate input → resolve the order's single done delivery → open the wizard (onchange) and
    check every line against its returnable quantity → `_confirm_rep` → re-read the order (stage, rep,
    company) and its done delivery, re-open the wizard and re-check (stale → `conflict`) → create the wizard with the adjusted lines → `create_returns` → post the reason
    on the new picking → optional photo → read back. Retain the picking identity after partial failure;
    after an ambiguous `create_returns` failure, claim a new incoming picking only if its moves return exactly
    the planned (move, quantity) set; otherwise report `return_may_exist`; never replay.
    """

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


# packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_returns.py  (new, v0.6; private module, no tools)
from collections.abc import Awaitable, Callable

Execute = Callable[..., Awaitable[Any]]   # the toolkit's bound `_execute(model, method, args, kwargs)`

#: onchange spec for `stock.return.picking` (header fields + product_return_moves sub-fields), module-private.
_RETURN_ONCHANGE_SPEC: dict[str, str]


async def open_return_wizard(execute: Execute, picking_id: int) -> dict[str, Any]:
    """Run `stock.return.picking.onchange` for `picking_id` with named arguments (§6 RPC shape) and the
    active_model/active_id/active_ids context.

    Returns the header values and the line create-commands normalized to plain dicts. A plain `create`
    with only the context yields an empty wizard in the verified deployment; never rely on it.
    """


def plan_return_lines(
    wizard_lines: list[dict[str, Any]], requested: list[ReturnLine],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Map each requested product to exactly one wizard line; set its quantity, zero every other line.

    Returns the adjusted lines and warning codes (`product_not_delivered`, `ambiguous_product`,
    `exceeds_returnable`, `tracked_product_unsupported`, `unit_unverified`, `uom_mismatch`); any warning means the
    caller writes nothing.
    """


async def create_return(execute: Execute, picking_id: int, header: dict[str, Any], lines: list[dict[str, Any]]) -> int:
    """Create the wizard with `header` + `lines`, call `create_returns`, return the action's `res_id`.

    Raises when the response is not a `stock.picking` action with an integer `res_id`.
    """
```

### Module 4: Package exports

- **Paths:** `packages/ai-parrot-tools/src/parrot_tools/odoo/__init__.py`, `models/__init__.py`.
- **Responsibility:** export the toolkit and all types in §2; preserve generic and Helpdesk exports.
- **Depends on:** M1–M3.
- **Interface Skeleton** *(no behavior; each name is also appended to that file's existing `__all__`)*:

```python
# packages/ai-parrot-tools/src/parrot_tools/odoo/__init__.py  (modifies :29 imports, :31 __all__)
from .fieldservice import OdooFieldServiceToolkit

# packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py  (modifies after :93 import block, :128 __all__)
from .fieldservice_entities import FsmLocation, FsmOrder
from .fieldservice_inputs import (
    CompleteFsoInput, CreateReturnDraftInput, GetFsoDetailInput, GetKioskInput, GetLoadingSummaryInput,
    GetReturnSummaryInput, GetTodayFsosInput, ReturnLine, ValidateLoadingPickInput, ValidateReturnsInput,
)
from .fieldservice_envelopes import (
    FsmMoveLine, FsmOrderDetail, FsmPickingDetail, FsmPickingOutcome, FsmReturnDraftResult,
    FsmStageResult, FsmValidationResult, LoadingSummaryLine, ReturnSummaryLine,
)
```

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

| Test | Module | Description |
|---|---|---|
| `test_fsm_input_validation` | M1/M3 | Invalid IDs, empty/duplicate lines, nonfinite/negative quantities, blank reason, malformed dates/PIN, local-path photo rejected before mutation; PIN absent from validation messages |
| `test_fsm_wire_normalization` | M1/M2 | False/None/list relations, missing optional address/coords/planogram, extra wire fields preserved; no fabricated required values |
| `test_fieldservice_surface_and_exports` | M2/M4 | Exactly nine additional domain methods; overridden catalog; inherited tool names remain; helpers/HITL routing not exposed; all new types importable |
| `test_inherited_confirmation_metadata` | M2 | Base shell confirmation markers survive subclass creation |
| `test_fieldservice_configuration_and_lifecycle` | M2 | Generic config/explicit args/injected transport, no Helpdesk fallback; lazy construction and inherited empty-database behavior documented/tested |
| `test_fieldservice_catalog_is_local` | M2 | FSM and base ACL entries unique; denied/missing model reported; generic and Helpdesk catalogs unchanged |
| `test_route_selection_and_day_bounds` | M2 | Verified rep/date/company domains, timezone/DST, stable route ordering and pagination; no cross-route leakage |
| `test_summaries_product_uom_and_provenance` | M2 | Complete-page totals, draft/outbound distinction, exclusion of done/cancelled or unrelated transfers, separate units |
| `test_kiosk_verified_relations` | M2 | Address/coordinate/planogram source mapping; missing record/schema errors differ from optional nulls |
| `test_rep_approval_fails_closed` | M3 | Missing manager/targets/channel, denial, timeout, cancellation, malformed boolean: no write/attachment/action RPC |
| `test_rep_approval_binds_payload` | M3 | Trusted recipients, order/lines/reason in prompt, one gate per operation, changed state after approval produces conflict; direct calls also gate |
| `test_return_draft_provenance_and_partial_failure` | M3 | Onchange-then-create call order; one done delivery only; requested qty above the wizard's returnable qty, unknown/duplicate product, tracked move, several done deliveries → `conflict` with no write; unrequested lines zeroed; read-back `assigned` incoming linked picking = `created` (never relabeled `draft`); reason/photo/read-back failure retains the picking (`partial`); ambiguous `create_returns` failure detects a new return and is never replayed |
| `test_return_wizard_helpers` | M3 | `open_return_wizard` sends the context and spec; `plan_return_lines` mapping and warning codes; `create_return` rejects a non-picking or missing `res_id` action |
| `test_fso_detail_read` | M2 | Company-scoped order read; missing/out-of-scope order raises; deliveries vs returns split by `picking_type_code`, cancelled pickings dropped; move quantities/UoM/`returned_move_id` mapped; `returns_pending` matches `complete_fso`'s predicate |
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

> The two `test_fieldservice_*` files are created by M5; the other operands are existing Odoo/Helpdesk
> and JSON-2 regression tests. No `real_llm` test is listed.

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

> Use the activated shared environment. In an implementation worktree set
> `PYTHONPATH=packages/ai-parrot-tools/src:packages/ai-parrot/src`; never `uv sync` there. Store logs in
> `artifacts/logs/`. Run `black` and `ruff check` on changed Python files.

### Test Data / Fixtures

Local to the two M5 files; never imported from another test module.

```python
# Shape follows packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py:68 (_fake_transport) and :90.
def _fake_transport(uid: int = 2241) -> MagicMock:
    """Transport double whose execute_kw records every (model, method, args, kwargs) call tuple."""

def _make_fieldservice_toolkit(
    transport: MagicMock | None = None,
    human_manager: HumanInteractionManager | None = None,
    approval_targets: dict[int, list[str]] | None = None,
) -> OdooFieldServiceToolkit:
    """Toolkit wired to the fake transport and a fake approval manager; no Odoo, Redis, Telegram or LLM."""
```

Sanitized wire samples (orders, locations, pickings, moves) are built only from the §8 Q1–Q3 evidence;
until those exist, fixtures that would assert a deployment field name stay out of the suite.

---

## 5. Acceptance Criteria

- [ ] **AC1:** `OdooFieldServiceToolkit(OdooToolkit)` is importable from `parrot_tools.odoo`; exactly
  nine new domain tools plus the overridden catalog and inherited tool surface are discoverable.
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
- [ ] **AC10:** Returns go through the Reverse Transfer wizard (onchange, then create, then
  `create_returns`) against one done delivery; quantities never exceed the wizard's returnable quantity;
  the result is reported as an unvalidated return (`assigned`), never as `draft` (a read-back in `draft`, `done` or
  `cancel` is `unexpected_return_state`); photo accepts base64
  only; a partial failure after creation reports the created picking ID; nothing is replayed.
- [ ] **AC11:** Stock validation reports per-picking state, wizards, no-work and partial batches;
  `ok=True` requires observed terminal postconditions for a nonempty selection.
- [ ] **AC12:** Completion verifies the actual FSO postcondition and reports no-op/conflict/error;
  there is no silent action-to-stage-write fallback or automatic replay of ambiguous mutations.
- [ ] **AC13:** All new and existing regression operands in §4 pass; real JSON-2 argument mapping is
  exercised, without a new transport layer or an unsupported cross-version claim.
- [ ] **AC14:** Existing generic/Helpdesk exports and inherited shell confirmations remain. No public
  symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies
  (the §3 Necessity Ladder holds).
- [ ] **AC15:** Documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`)
  and explain setup, connection defaults, trusted rep routing, full inherited exposure, the
  one-default-prefix-toolkit-per-agent rule and the verified limitations.
- [ ] **AC17 (v0.6):** `get_fso_detail` returns the company-scoped order with its kiosk, delivery and
  return pickings and move lines; a missing or out-of-scope order raises; `returns_pending` equals the
  predicate `complete_fso` uses.
- [ ] **AC16 (contract evidence):** every §8 question a task depends on has a recorded answer with
  sanitized evidence before that task starts; no Odoo field, RPC, stage or PIN method is chosen by the
  implementer. Tasks, branch, worktree and state use FEAT-936, never FEAT-216.

---

## 6. Codebase Contract

Verified on 2026-12-14 against `cf9eab6789` (every anchor re-read with `git show origin/dev:<path>`;
`parrot_tools/odoo/` unchanged since `bd41d0354c`, `parrot/` anchors renumbered below). Anchors are repository paths;
re-verify before implementation. This section documents Python contracts, **not** the live OCA schema.

### Verified Imports

Each line was executed in the shared environment on 2026-12-02 (all resolve). Agents use them verbatim.

```python
from parrot_tools.odoo import OdooToolkit, OdooHelpdeskToolkit, OdooError, OdooRPCError  # verified: packages/ai-parrot-tools/src/parrot_tools/odoo/__init__.py:22, :29
from parrot_tools.odoo.models.entities import _OdooEntity, Many2one, StockPicking  # verified: packages/ai-parrot-tools/src/parrot_tools/odoo/models/entities.py:22, :19, :227
from parrot_tools.odoo.models.inputs import _OdooBaseInput  # verified: packages/ai-parrot-tools/src/parrot_tools/odoo/models/inputs.py:19
from parrot_tools.odoo.models import ModelOperations, ModelInfo, ModelsResult, BinaryFieldResult  # verified: packages/ai-parrot-tools/src/parrot_tools/odoo/models/envelopes.py:27, :36, :44; BinaryFieldResult re-exported at models/__init__.py:17
from parrot_tools.odoo.transport.base import AbstractOdooTransport  # verified: imported at packages/ai-parrot-tools/src/parrot_tools/odoo/transport/json2.py:29
from parrot_tools.odoo.transport.detect import Protocol  # verified: packages/ai-parrot-tools/src/parrot_tools/odoo/transport/detect.py:30
from parrot_tools.odoo.transport.json2 import Json2Transport  # verified: _build_body at packages/ai-parrot-tools/src/parrot_tools/odoo/transport/json2.py:108
from parrot.tools.decorators import requires_permission, tool_schema  # verified: packages/ai-parrot/src/parrot/tools/decorators.py:9, :39
from parrot.human import (  # verified: packages/ai-parrot/src/parrot/human/__init__.py:24-64 (lazy export map), :130
    HumanInteractionManager, HumanInteraction, InteractionType, InteractionStatus, TimeoutAction,
    get_default_human_manager,
)
```

Inside `parrot_tools/odoo/`, new modules import the way their neighbours do: relative `from .toolkit import ...`,
`from .transport import AbstractOdooTransport, Protocol` (as `toolkit.py:134-136`), and
`from .entities import ...` / `from .inputs import ...` / `from .envelopes import ...` inside `models/`.

### Existing Class Signatures

```python
# packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py
_DEFAULT_KNOWN_MODELS: tuple[tuple[str, str], ...] = (...)  # line 144 — the base list_models() (line 368) iterates it at line 371

class OdooToolkit(AbstractToolkit):  # line 167
    tool_prefix = "odoo"  # line 186
    confirming_tools: frozenset = frozenset(...)  # line 189 — shell tools
    def __init__(self, url: str | None = None, database: str | None = None, username: str | None = None,
                 password: str | None = None, timeout: int | None = None, verify_ssl: bool | None = None,
                 protocol: Protocol = "auto", transport: AbstractOdooTransport | None = None,
                 **kwargs: Any) -> None:  # line 197 — string settings use `value or ODOO_*`
    async def _execute(self, model: str, method: str, args: list[Any] | None = None,
                       kwargs: dict[str, Any] | None = None) -> Any:  # line 278
    async def _read_one(self, model: str, record_id: int, fields: list[str] | None = None) -> dict[str, Any]:  # line 294
    async def _get_fields_metadata(self, model: str) -> dict[str, Any]:  # line 307
    @staticmethod
    async def _resolve_binary_source(source: str) -> bytes:  # line 319 — not a local-file reader; URLs via odoo/safe_fetch.py (yarl-parsed host, public literal/resolved addresses only, ≤3 re-checked redirects, one 30 s deadline for the whole chain, 20 MiB cap — FEAT-936 review)
    async def list_models(self) -> ModelsResult:  # line 368
    async def attach_document(self, res_model: str, res_id: int, name: str, source: str,
                              mimetype: Optional[str] = None,
                              description: Optional[str] = None) -> BinaryFieldResult:  # line 923

# packages/ai-parrot-tools/src/parrot_tools/odoo/helpdesk.py — sibling precedent, never a base class here
class OdooHelpdeskToolkit(OdooToolkit):  # line 120
    confirming_tools: frozenset = OdooToolkit.confirming_tools | frozenset(...)  # line 123 — union precedent
    def __init__(self, ...) -> None:  # line 211 — dedicated ODOO_HELPDESK_* settings; do not copy
    async def list_models(self) -> ModelsResult:  # line 354 — catalog-override precedent
    async def _transition(self, ...):  # line 819 — read-back + `applied` precedent; do not copy its stage fallback

# packages/ai-parrot-tools/src/parrot_tools/odoo/models/envelopes.py
class ModelOperations(BaseModel):  # line 27
class ModelInfo(BaseModel):  # line 36
class ModelsResult(BaseModel):  # line 44

# packages/ai-parrot-tools/src/parrot_tools/odoo/models/helpdesk_envelopes.py
class TicketTransitionResult(BaseModel):  # line 83 — domain-envelope precedent

# packages/ai-parrot-tools/src/parrot_tools/odoo/transport/json2.py
class Json2Transport:
    def _build_body(self, method: str, args: list[Any] | None, kwargs: dict[str, Any] | None) -> dict[str, Any]:  # line 108
    async def execute_kw(self, ...):  # line 228 — named-argument mappings incl. check_access_rights(operation=...),
                                      # record-id action fallback, signature-error-specific create fallback

# packages/ai-parrot/src/parrot/tools/toolkit.py
class AbstractToolkit(ServerManagedToolkit, ABC):  # line 232 (declaration now multi-line; bases unchanged)
    def _generate_tools(self) -> None:  # line 597 — reflects public async methods, applies tool_prefix;
                                        # permission metadata lines 735-736, confirmation metadata line 749
    # FEAT-949 added an `_dispatch_method` hook that returns the bound method unchanged by default.

# packages/ai-parrot/src/parrot/tools/manager.py
class ToolManager(MCPToolManagerMixin):  # line 303
    # line 995 — a name collision from a prefixed toolkit raises ToolNameCollisionError (no silent overwrite)
    async def _confirm_call(self, tool: Any, tool_name: str, ...):  # line 1797 — returns without approval when no guard is configured
    # execute() (~line 2641) now re-raises HitlAuditUnavailable instead of returning an error tool result.

# packages/ai-parrot/src/parrot/human/manager.py
class HumanInteractionManager:  # line 64 — __init__ gained keyword-only `event_journal: HitlEventJournal | None = None`
    async def request_human_input(self, interaction: HumanInteraction,
                                  channel: str = "telegram") -> InteractionResult:  # line 1399 — journals
                                  # `hitl.interaction.requested` before dispatch; may raise HitlAuditUnavailable
                                  # (human/journal.py:18) or ValueError (journal/ambient-message conflicts)

# packages/ai-parrot/src/parrot/human/models.py
class InteractionType(str, Enum):  # line 64 — has APPROVAL
class InteractionStatus(str, Enum):  # line 75 — has COMPLETED
class TimeoutAction(str, Enum):  # line 108 — has CANCEL (a new PromptState enum sits at 88-104)
class HumanInteraction(BaseModel):  # line 558 — question, target_humans, interaction_type, timeout_action, ...
                                    # plus optional, defaulted correlation/comment fields (correlation_id, session_id, ...)
class InteractionResult(BaseModel):  # line 786 — status, consolidated_value, timed_out

# packages/ai-parrot/src/parrot/conf.py
ODOO_URL = config.get("ODOO_URL", fallback=None)  # line 949 — generic block; ODOO_HELPDESK_URL at line 958

# packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py
def _fake_transport(uid: int = 2241) -> MagicMock:  # line 68
def _make_helpdesk_toolkit(transport: MagicMock | None = None) -> OdooHelpdeskToolkit:  # line 90
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `OdooFieldServiceToolkit` | `OdooToolkit` | subclass; inherits connection, lazy auth and every `odoo_` tool | `odoo/toolkit.py:167` |
| Every FSM read/write | `OdooToolkit._execute()` | method call (§6 RPC shape constraints) | `odoo/toolkit.py:278` |
| `OdooFieldServiceToolkit.list_models()` | `ModelsResult` / `ModelInfo` / `ModelOperations` | override, Helpdesk precedent | `odoo/helpdesk.py:354` |
| `create_return_draft` | `OdooToolkit.attach_document()` | method call after the picking exists | `odoo/toolkit.py:923` |
| `_confirm_rep` | `HumanInteractionManager.request_human_input()` | method call, `InteractionType.APPROVAL`, `TimeoutAction.CANCEL`; any exception = not approved | `parrot/human/manager.py:1399` |
| `_confirm_rep` (no injected manager) | `get_default_human_manager()` | lazy lookup | `parrot/human/__init__.py:130` |
| Nine domain methods | `AbstractToolkit._generate_tools()` | reflection under the `odoo` prefix | `parrot/tools/toolkit.py:597` |
| Package exports | `odoo/__init__.py`, `odoo/models/__init__.py` | appended imports and `__all__` entries | §6 Edit Sites |

### RPC shape constraints

Use `_execute(model, "search_read", [domain], {"fields": fields, "order": order, "limit": limit,
"offset": offset})`, `_execute(model, "read", [[id]], {"fields": fields})`,
`_execute(model, "create", [values])` and `_execute(model, "write", [[id], values])` following the
existing transport contract. Record actions use `[[id]]`; further arguments must have verified names
in `kwargs`. The generic JSON-2 fallback accepts no positional arguments or one ID collection, not
arbitrary positional wizard/PIN arguments. ACL checks `[operation]` are now explicitly supported.
The current create fallback is owned by the transport; do not add another retry in the domain layer.

Return wizard (v0.6, verified on a staging deployment; the named-argument `onchange` form re-verified
read-only on production, wizard count unchanged): `_execute("stock.return.picking", "onchange", [[]],
{"values": {"picking_id": pid}, "field_name": "picking_id", "field_onchange": spec, "context": ctx})` —
named arguments, never the four-positional form, because JSON-2 maps only one ID collection (S6) — with `ctx = {"active_model":
"stock.picking", "active_id": pid, "active_ids": [pid]}`; then `_execute("stock.return.picking", "create",
[values], {"context": ctx})` and `_execute("stock.return.picking", "create_returns", [[wizard_id]],
{"context": ctx})`. The reason is posted with `_execute("stock.picking", "message_post", [[picking_id]],
{"body": f"<p>{html.escape(reason)}</p>"})` — escaped because Odoo 16 treats a `str` body as HTML
(sanitized, not escaped) and the reason is free text from a user or a model (Odoo 17+ escapes a `str`
body itself; revisit if the target version moves) — the one call of this path **not** exercised in the staging test; a failure is
`partial` with warning `reason_not_recorded`, never a reason to undo the return. Every one of these tuples has at most one positional ID collection, so the generic JSON-2 record-method
path maps them; verify through `_build_body` (`test_fieldservice_json2_call_contracts`). Relational values
in the onchange result arrive as `[id, name]` pairs: normalize to ids before `create`. The line set is
Odoo's (only returnable moves get a line); a requested product without a line is `product_not_delivered`.

### Does NOT Exist (Anti-Hallucination)

- **N1:** `OdooFieldServiceToolkit`, `FsmOrder`, `FsmLocation`, `fieldservice.py`, the three FSM model
  modules. Search: `rg -n 'OdooFieldServiceToolkit|FsmOrder|FsmLocation' packages/ai-parrot-tools/src
  packages/ai-parrot/src` returned no matches; Odoo package file inventory has no FSM files.
- **N2:** `_verify_manager_pin` or an existing FSM completion/return implementation. Search:
  `rg -n '_verify_manager_pin|def .*fso|fsm.order|fsm.location' packages/ai-parrot-tools/src
  packages/ai-parrot/src` returned no implementation. No verified public Odoo manager-PIN endpoint
  can be inferred from that absence.
- **N3:** the two planned FSM test files and `wiki/tools/odoo-fieldservice.md`. Search:
  `ls packages/ai-parrot-tools/tests/odoo/` lists only `test_json2_transport.py`;
  `ls wiki/tools/ | grep -i odoo` lists only `odoo-helpdesk.md` and `odoo_toolkit_capabilities.md`.
- **N4 (v0.6):** `get_fso_detail`, `GetFsoDetailInput`, `FsmMoveLine`, `FsmPickingDetail`, `FsmOrderDetail`,
  `create_return_draft` and `odoo/fieldservice_returns.py` are absent from the batch 1 branch
  (`feat-FEAT-936-odoo-fieldservice-toolkit`). Search there: `git grep -n 'get_fso_detail\|FsmOrderDetail\|create_return_draft\|fieldservice_returns'
  -- packages/ai-parrot-tools/src` at `be613df9a5` finds only the docstring of the batch 1 envelope `FsmReturnDraftResult`.
- `ODOO_FIELDSERVICE_*` constants are absent; no such import is authorized by this spec.
- No polymorphic base `known_models` hook: assigning a subclass `_DEFAULT_KNOWN_MODELS` would not
  affect the base loop. Use an override, as the implemented Helpdesk does.
- `_resolve_binary_source` is not a local-file reader, and since the FEAT-936 review it fetches URLs only through
  `odoo/safe_fetch.py` (host judged as yarl parses it; public addresses checked in the connector's resolver; at most 3 redirects, each re-checked; no env proxies; one deadline for the whole chain; size cap). `get_tools_filtered` is a permission-context
  API, not an `exclude=` convenience wrapper. `requires_permission` is metadata, not direct-call enforcement.
- Do not use legacy root `parrot/` filesystem paths or import concrete tools from `parrot.tools.odoo`.

### Edit Sites (Blueprint Anchors)

Verified against: `cf9eab6789` (unchanged from `bd41d0354c` for every Edit Site). CREATE paths were checked absent. Each MODIFY file has two insertion
points (the import block and the `__all__` list), so it takes one row per anchor; `/sdd-task` re-runs
`grep -c` on each.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_entities.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_inputs.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/fieldservice_envelopes.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/__init__.py` | MODIFY (import after) | `from .helpdesk import OdooHelpdeskToolkit` | `__init__.py:29` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/__init__.py` | MODIFY (append to list) | `__all__ = [` | `__init__.py:31` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py` | MODIFY (import after the block that closes at `:126`) | `from .helpdesk_inputs import (` | `models/__init__.py:93` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/models/__init__.py` | MODIFY (append to list) | `__all__ = [` | `models/__init__.py:128` | 1 |
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_models.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/odoo/test_fieldservice_toolkit.py` | CREATE | — | — | — |
| `wiki/tools/odoo-fieldservice.md` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice_returns.py` | CREATE (v0.6, batch 2) | — | — | — |

Batch 2 (v0.6) modifies files that batch 1 created on the same feature branch (`fieldservice.py`, the three
model files, the two exports, the two test files, the wiki page). Those anchors exist only on that branch:
`/sdd-task` takes them from the branch tip, not from `dev`, and records the commit it read.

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
- **Identity:** this feature was FEAT-216 until 2026-12-02 (§8 Q0). That ID belongs to
  `okf-knowledge-lint-and-bundle`; never launch workers, resolve tasks or write state by FEAT-216.

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| `pydantic` | `>=2.12.5,<3` — already declared, `packages/ai-parrot/pyproject.toml:54` | v2 models for the FSM domain types; no new package |

No new Python dependency; the Odoo transport, tool and human primitives are existing workspace packages
(§6). Two non-package prerequisites: the OCA `fieldservice` / `fieldservice_stock` addons plus local
customizations on the target deployment (version, schema and RPC contracts pinned in §8; no Odoo
installation work here), and the server-side PIN contract (§8 Q4), which must already exist or be
delivered separately. Its absence cannot be filled with an invented RPC in this toolkit.

---

## Decisions

```yaml
schema_version: 1
document_id: odoo-fieldservice-toolkit
entries:
  - id: fieldservice-subclasses-odootoolkit-as-helpdesk-sibling
    statement: The Field Service toolkit subclasses OdooToolkit and exposes its full inherited odoo-prefixed tool surface; it is a sibling of OdooHelpdeskToolkit and uses none of its credentials, field mappings or private helpers.
    relation: constrains
    about: [tools]
    targets: [sym:packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py#OdooToolkit, sym:packages/ai-parrot-tools/src/parrot_tools/odoo/helpdesk.py#OdooHelpdeskToolkit]
    contradicts: []
    supersedes: []
    rationale: "Owner decision carried from the proposal (subclass + expose all). Helpdesk is Softhealer-specific and configured by ODOO_HELPDESK_*; Field Service targets OCA fieldservice on the generic ODOO_* connection, so neither depends on the other."
    rejected_alternatives: ["compose OdooToolkit instead of subclassing", "subclass OdooHelpdeskToolkit", "narrow the inherited surface or change the tool prefix (FEAT-616 S3/S4)", "extract a shared Odoo domain base class"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:1dab38811dda4ade28d5c672f1a3eba66d94e5e8302010964601547d6df83343 evaluation_digest=sha256:b28b14a1d4d0b676f62f274918de536afb3769a490e63b461078597ccb2397f3 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:odoo-fieldservice-toolkit#fieldservice-subclasses-odootoolkit-as-helpdesk-sibling@1; scope: sym:packages/ai-parrot-tools/src/parrot_tools/odoo/helpdesk.py#OdooHelpdeskToolkit; message: sym:packages/ai-parrot-tools/src/parrot_tools/odoo/helpdesk.py#OdooHelpdeskToolkit impacts 34 dependent(s): sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#_make_helpdesk_toolkit, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#_transition_toolkit, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_add_ticket_comment_reports_reopen, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_company_stage_config_is_cached, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_confirming_tools_mark_generated_tools_requires_confirmation, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_create_sla_policy_values, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_create_ticket_creates_partner_when_email_unknown, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_create_ticket_resolves_refs_and_calls_create, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_find_or_create_partner_requires_an_identifier, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_get_ticket_include_history_returns_stage_lines, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_get_ticket_loads_extra_fields_and_lifecycle, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_get_ticket_sla_status_envelope, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_get_tools_registers_helpdesk_and_inherited_tools, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_init_explicit_args_win, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_init_keeps_empty_database_when_generic_database_is_set, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_init_prefers_apikey_over_password, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_init_uses_helpdesk_keys_not_generic_odoo_keys, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_internal_note_never_reports_reopened, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_list_models_includes_helpdesk_models, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_list_ticket_alarms_envelope, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_mass_update_tickets_reports_not_applied_when_values_unchanged, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_mass_update_tickets_wizard_calls, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_merge_tickets_wizard_calls, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_only_open_falls_back_to_last_stage, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_only_open_uses_company_close_and_cancel_stages, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_resolve_ref_exact_ilike_ambiguous_missing, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_search_tickets_builds_domain_and_uses_list_fields, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_start_ticket_timer_surfaces_config_error_as_warning, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_take_assign_reassign_call_tuples, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_ticket_stats_fallback_search_count, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_ticket_stats_odoo17_read_group, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_ticket_stats_odoo19_formatted_read_group, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_update_sla_policy_patch, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_update_ticket_rejects_lifecycle_fields; inferred: sym:examples/odoo/helpdesk_live_smoke.py#main
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:odoo-fieldservice-toolkit#fieldservice-subclasses-odootoolkit-as-helpdesk-sibling@1; scope: sym:packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py#OdooToolkit; message: sym:packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py#OdooToolkit impacts 63 dependent(s): sym:agents/odoo_hd.py#OdooHelpdesk.__init__, sym:packages/ai-parrot-tools/src/parrot_tools/odoo/helpdesk.py#OdooHelpdeskToolkit, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#_make_helpdesk_toolkit, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_init_explicit_args_win, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_init_keeps_empty_database_when_generic_database_is_set, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_init_prefers_apikey_over_password, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_init_uses_helpdesk_keys_not_generic_odoo_keys, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#_make_toolkit, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_allows_empty_group_by_global_aggregation, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_calls_formatted_read_group_for_odoo_19, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_calls_read_group_for_odoo_16_18, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_having_rejected_before_odoo_19, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_odoo_17_still_sends_lazy, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_odoo_19_forwards_having, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_odoo_19_ignores_lazy_flag, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_odoo_19_omits_empty_having, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_rejects_invalid_aggregator, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_attach_document_creates_ir_attachment, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_build_domain_and_operator, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_build_domain_empty_conditions, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_build_domain_invalid_operator, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_build_domain_or_operator, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_build_domain_single_condition_no_prefix, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_confirm_sale_order_calls_action_confirm, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_create_invoice_uses_invoice_line_ids_one2many, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_create_partner_returns_typed_model, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_create_quotation_builds_one2many_commands, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_create_record_then_reads_back, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_create_records_bulk, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_delete_record, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_delete_records_bulk, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_diagnose_access_when_allowed, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_diagnose_access_when_denied, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_each_tool_has_args_schema, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_fields_cache_prevents_redundant_fields_get, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_fields_get_passes_attributes, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_find_partner_returns_typed_models, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_get_odoo_profile_returns_typed_envelope, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_get_odoo_profile_skips_modules_when_disabled, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_get_record_auto_fields_when_fields_omitted, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_get_record_uses_read, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_get_tools_exposes_expected_surface, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_health_check_no_network_call, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_import_records_returns_envelope, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_inspect_model_relationships_groups_fields_by_type, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_list_models_collects_acl_per_model, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_post_invoice_calls_action_post, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_pre_execute_authenticates_only_once, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_register_payment_creates_wizard_then_runs, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_schema_catalog_returns_typed_envelope, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_schema_catalog_with_query, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_search_employee_returns_typed_entities, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_search_holidays_date_range, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_search_holidays_with_employee_filter, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_search_records_auto_fields_when_fields_omitted, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_search_records_calls_search_read_and_search_count, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_search_records_explicit_fields_bypasses_smart_selection, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_server_info_returns_typed_envelope, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_set_binary_field_writes_base64_payload, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_update_partner_contact_info_requires_at_least_one_field, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_update_record, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_update_records_bulk, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_write_tools_have_permissions; inferred: sym:agents/odoo_hd.py#build_odoo_toolkit, sym:examples/odoo/helpdesk_live_smoke.py#main

Diagnostics:
- none

Coverage:
- Subsystems: tools
- Unmapped tags: fieldservice, hitl, oca, odoo
- Targets resolved: 2/2
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "tools"
    ],
    "targets_resolved": 2,
    "targets_total": 2,
    "unmapped_tags": [
      "fieldservice",
      "hitl",
      "oca",
      "odoo"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:b28b14a1d4d0b676f62f274918de536afb3769a490e63b461078597ccb2397f3",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:1bbd39ab8b1fa36079efbeb9e52543373f94b52af664abd2f631e56035cf7643",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/helpdesk.py#OdooHelpdeskToolkit impacts 34 dependent(s): sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#_make_helpdesk_toolkit, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#_transition_toolkit, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_add_ticket_comment_reports_reopen, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_company_stage_config_is_cached, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_confirming_tools_mark_generated_tools_requires_confirmation, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_create_sla_policy_values, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_create_ticket_creates_partner_when_email_unknown, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_create_ticket_resolves_refs_and_calls_create, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_find_or_create_partner_requires_an_identifier, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_get_ticket_include_history_returns_stage_lines, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_get_ticket_loads_extra_fields_and_lifecycle, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_get_ticket_sla_status_envelope, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_get_tools_registers_helpdesk_and_inherited_tools, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_init_explicit_args_win, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_init_keeps_empty_database_when_generic_database_is_set, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_init_prefers_apikey_over_password, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_init_uses_helpdesk_keys_not_generic_odoo_keys, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_internal_note_never_reports_reopened, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_list_models_includes_helpdesk_models, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_list_ticket_alarms_envelope, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_mass_update_tickets_reports_not_applied_when_values_unchanged, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_mass_update_tickets_wizard_calls, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_merge_tickets_wizard_calls, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_only_open_falls_back_to_last_stage, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_only_open_uses_company_close_and_cancel_stages, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_resolve_ref_exact_ilike_ambiguous_missing, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_search_tickets_builds_domain_and_uses_list_fields, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_start_ticket_timer_surfaces_config_error_as_warning, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_take_assign_reassign_call_tuples, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_ticket_stats_fallback_search_count, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_ticket_stats_odoo17_read_group, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_ticket_stats_odoo19_formatted_read_group, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_update_sla_policy_patch, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_update_ticket_rejects_lifecycle_fields; inferred: sym:examples/odoo/helpdesk_live_smoke.py#main",
      "participants": [
        {
          "decision_id": "adr:spec:odoo-fieldservice-toolkit#fieldservice-subclasses-odootoolkit-as-helpdesk-sibling",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/helpdesk.py#OdooHelpdeskToolkit"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:d1314ef82ae4c76310eeea4358b1a0f407b567568bbc00cf9a7a6f3b355c3735",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py#OdooToolkit impacts 63 dependent(s): sym:agents/odoo_hd.py#OdooHelpdesk.__init__, sym:packages/ai-parrot-tools/src/parrot_tools/odoo/helpdesk.py#OdooHelpdeskToolkit, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#_make_helpdesk_toolkit, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_init_explicit_args_win, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_init_keeps_empty_database_when_generic_database_is_set, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_init_prefers_apikey_over_password, sym:packages/ai-parrot/tests/test_odoo_helpdesk_toolkit.py#test_init_uses_helpdesk_keys_not_generic_odoo_keys, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#_make_toolkit, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_allows_empty_group_by_global_aggregation, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_calls_formatted_read_group_for_odoo_19, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_calls_read_group_for_odoo_16_18, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_having_rejected_before_odoo_19, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_odoo_17_still_sends_lazy, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_odoo_19_forwards_having, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_odoo_19_ignores_lazy_flag, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_odoo_19_omits_empty_having, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_aggregate_records_rejects_invalid_aggregator, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_attach_document_creates_ir_attachment, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_build_domain_and_operator, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_build_domain_empty_conditions, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_build_domain_invalid_operator, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_build_domain_or_operator, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_build_domain_single_condition_no_prefix, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_confirm_sale_order_calls_action_confirm, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_create_invoice_uses_invoice_line_ids_one2many, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_create_partner_returns_typed_model, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_create_quotation_builds_one2many_commands, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_create_record_then_reads_back, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_create_records_bulk, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_delete_record, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_delete_records_bulk, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_diagnose_access_when_allowed, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_diagnose_access_when_denied, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_each_tool_has_args_schema, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_fields_cache_prevents_redundant_fields_get, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_fields_get_passes_attributes, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_find_partner_returns_typed_models, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_get_odoo_profile_returns_typed_envelope, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_get_odoo_profile_skips_modules_when_disabled, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_get_record_auto_fields_when_fields_omitted, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_get_record_uses_read, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_get_tools_exposes_expected_surface, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_health_check_no_network_call, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_import_records_returns_envelope, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_inspect_model_relationships_groups_fields_by_type, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_list_models_collects_acl_per_model, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_post_invoice_calls_action_post, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_pre_execute_authenticates_only_once, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_register_payment_creates_wizard_then_runs, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_schema_catalog_returns_typed_envelope, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_schema_catalog_with_query, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_search_employee_returns_typed_entities, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_search_holidays_date_range, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_search_holidays_with_employee_filter, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_search_records_auto_fields_when_fields_omitted, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_search_records_calls_search_read_and_search_count, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_search_records_explicit_fields_bypasses_smart_selection, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_server_info_returns_typed_envelope, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_set_binary_field_writes_base64_payload, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_update_partner_contact_info_requires_at_least_one_field, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_update_record, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_update_records_bulk, sym:packages/ai-parrot/tests/test_odoo_toolkit.py#test_write_tools_have_permissions; inferred: sym:agents/odoo_hd.py#build_odoo_toolkit, sym:examples/odoo/helpdesk_live_smoke.py#main",
      "participants": [
        {
          "decision_id": "adr:spec:odoo-fieldservice-toolkit#fieldservice-subclasses-odootoolkit-as-helpdesk-sibling",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot-tools/src/parrot_tools/odoo/toolkit.py#OdooToolkit"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:1dab38811dda4ade28d5c672f1a3eba66d94e5e8302010964601547d6df83343",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:217a906edfa3d7692a9ba40d00a00fba111a12a95186bf398823342c67c7d7ba",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

### Resolved

- [x] **How is the "manager PIN" implemented?** — *Resolved in proposal*: a real numeric PIN
  verified against Odoo `res.users` (the `pin` arg is a true secret checked via Odoo credentials,
  e.g. `check_credentials` / a `res.users` PIN field). This preserves the business decision, not a
  verified public RPC; Q4 must resolve the actual secure contract.
- [x] **Subclass vs. compose, and tool surface?** — *Resolved in proposal*: subclass `OdooToolkit`
  and expose all (8 FSM tools + inherited CRUD). Retained; includes the broader current parent surface.

- [x] **Q0 — Feature identity.** — *Resolved 2026-12-02 (jesuslarag)*: `okf-knowledge-lint-and-bundle`
  (index and 6 tasks done) keeps FEAT-216; this spec takes the reserved FEAT-936. Neither feature's
  history is rewritten: the proposal and `sdd/state/FEAT-216/` keep the old ID as historical evidence.

### Open — each blocks only the tasks named

Approved with these questions open. `/sdd-task` makes every task that depends on one wait for its
recorded answer (AC16); an implementer never resolves one by choosing plausible Odoo fields, RPCs or
stages in code.

#### Live evidence, 2026-12-14 (target deployment, read-only)

Read-only `fields_get` / `search_read` / `search_count` calls as the deployment's integration user, against
both a stale pre-production copy and the production instance. Deployment identifiers (hosts, database,
company ids, volumes, people) are intentionally kept out of this public spec; the consuming application
keeps that evidence privately.

- **Version and addons:** Odoo `16.0` (both instances), so the auto transport selects XML-RPC. Installed OCA
  addons: `fieldservice` 16.0.1.7.1, `fieldservice_route`, `fieldservice_recurring`, `fieldservice_activity`,
  `fieldservice_stage_validation`. On top of them the deployment runs its **own** field-service, stock,
  trunk-stock and webhook addons (source not in this repository); fields below marked *(deployment addon)*
  come from them and are not OCA.
- **Tenant scope:** one multi-company database; the target company is a configuration value (its
  `res.company` id), not a name match — company names may be accented, so `ilike` on the name is unsafe.
  Stages are partly per-company.

- [x] **Q1** — *Resolved at schema level 2026-12-14; confirmed against production data the same day.*
  - Representative: `fsm.order.person_id` → `fsm.person` (also `person_ids` for multiple workers). The
    person's identity is its partner email, which matches `res.users.login` for the deployment's synced
    users. `rep_id` therefore means **`fsm.person.id`**. `fsm.person` records are not company-scoped, so
    scope is applied on `fsm.order.company_id`.
  - Business day: the **date** of `scheduled_date_start`. In production it is a date-only plan: every
    sampled order carries the same fixed one-hour UTC slot (a placeholder that falls on the same calendar
    date across the deployment's timezones). Orders are created one to three days ahead, and some are
    created on the day without `person_id` and assigned later.
  - `fsm.route.dayroute` is **not** a day grouping in practice: dayroutes have `order_count = 1` and each
    order of one person's day has its own dayroute. The model has no `company_id` (a `company_id` domain
    raises a server error). Do not select by dayroute.
  - Route order: **does not exist in Odoo** for this deployment — `sequence` is constant, `fsm.route` is
    unused and the slot time is a placeholder; routing is done in an external system. Order
    deterministically by location name, then `id`, and document that the result is not a driving order.
  - Execution timestamps: `date_start` / `date_end` are almost unused; completion is the stage change to
    the terminal stage, made by the person during the day.
  - Timezone: `fsm.location.tz` (populated on nearly every location). Do **not** use `fsm.person.tz`, which
    was observed to disagree with the person's actual zone.
  - Picking links *(deployment addon)*: `fsm.order.picking_delivery_ids` / `picking_return_ids`
    (one2many `stock.picking`, `stock.picking.fsm_order_id`); delivery = warehouse stock → customer
    location (picking type "Delivery Orders"), return = customer location → warehouse stock ("Returns").
  - Order types: `fsm.order.type` distinguishes a replenishment visit from a removal visit, each with its
    own `fsm.template`; `team_id` is the market.
- [x] **Q2** — Exact return-creation method/wizard and call tuple; original delivery/move provenance, draft
  lifecycle, UoM/quantity and lot/serial rules, loading-pick cardinality, safe repeated-call behavior;
  verified `button_validate` outcomes. — *Owner: jesuslarag / target Odoo maintainer* — Blocks: M3
  `create_return_draft`, `validate_loading_pick`, `validate_returns`. *Partial evidence 2026-12-14:* return
  pickings already exist, created with the order (`picking_return_ids`), in states `draft`/`assigned`; the
  removal flow creates them, so `create_return_draft` may need to *update* an existing return rather than
  create one. Pickings also carry `replenishment_product_template_id` *(deployment addon)*. The summaries
  are no longer blocked by Q2: they read the `picking_delivery_ids` / `picking_return_ids` moves (Q1).
  A deployment addon adds `fsm.order.products_request` (`product_id`, `product_uom`, `quantity`,
  `quantity_ready`, `quantity_done`, `quantity_remaining`, `stock_move_ids`, `date_scheduled`) and the
  `allow_stock_move_creation` / `stock_move_creation_mode` switches on the order and its type: requested
  quantities per order are a first-class record, a candidate source for `get_loading_summary` alongside
  the delivery moves (to be confirmed with the Odoo maintainer).
  *Call path found 2026-12-15 (read-only: form views and the deployment's addon source):*
  - **Return creation:** the standard `stock.return.picking` wizard ("Reverse Transfer") — create it with
    `active_model="stock.picking"` / `active_id=<done delivery picking>` in context, adjust its
    `product_return_moves` lines, then call `create_returns`. The deployment overrides `create_returns` to
    run with elevated rights for field users who are not dispatchers, so a representative's session can
    call it. It returns an action whose `res_id` is the new return picking: that is the unique reference
    `create_return_draft` reports.
  - **Validation:** `stock.picking.button_validate`. The deployment adds a guard that raises `UserError`
    for an FSM return picking whose source and destination are the same internal location. Upstream,
    `button_validate` may return an action (immediate-transfer or backorder wizard) instead of `True`:
    the toolkit must report that as a distinct outcome, never as success, and confirm `state == "done"`
    by read-back.
  - **Resolved 2026-12-15 by one controlled write test on a staging deployment (Juan2coder).** Existing
    returns there were made by the same wizard (their moves carry `origin_returned_move_id` to the
    delivery moves), so the wizard path is the deployment's own path. Observed, in order:
    1. `create` on the wizard with only `active_*` context yields **no lines and no return location**:
       Odoo 16 fills them in the `picking_id` onchange, which an RPC `create` never runs.
    2. `onchange` (named `values`/`field_name`/`field_onchange`, §6 RPC shape) returns the return location, the
       original/parent locations, the company and one line create-command per returnable move (default
       quantity = the returnable quantity).
    3. Creating the wizard with those values (requested line set, others 0) and calling `create_returns`
       returns a `stock.picking` action whose `res_id` is the new return.
    4. The return is incoming, from the customer location to the warehouse stock, **state `assigned`**,
       one move per returned product with `origin_returned_move_id` set, and Odoo links it to the order
       (`fsm_order_id`, `picking_return_ids`) with no extra write.
    5. `button_validate` with `quantity_done = 0` returns the `stock.immediate.transfer` action and
       changes nothing; with `quantity_done` set to the demand it returns `True` and the read-back state
       is `done`.
  - **Consequences:** `create_return_draft` uses onchange → create → `create_returns` (§3 M3); its success
    state is "unvalidated" (`assigned`), never `draft`. `validate_returns` (still blocked by Q4) sets
    `quantity_done` from the approved demand before `button_validate` and reports any action response as
    `wizard_required`.
  - **Not covered, accepted as residual risk:** the test ran as an administrator integration user, so a
    representative's own permissions are a deployment prerequisite to re-check before production (the
    deployment's `create_returns` override claims field users may call it); no lot/serial-tracked product
    existed in the sample (tracked moves are refused, §2); partial `quantity_done` and backorders were not
    exercised (they stay `wizard_required`).
- [x] **Q3** — *Resolved at schema level 2026-12-14.* `fsm.location`: `ref` = the kiosk's business code
  (the stable key consumers join on); address on the location's own partner fields (`street`, `city`,
  `zip`, `state_id`, `country_id`) and `tz`; `inventory_location_id` = serving warehouse stock location;
  `owner_id` = the owning customer partner. **Planogram is a field** *(deployment addon)*:
  `replenishment_product_template_id` → `fsm.replenishment.product.template` (stable reference: its id
  and name), whose `replenishment_template_line_ids` (`fsm.replenishment.product.template.line`:
  `product_id`, `product_uom`, `quantity`, `internal_location`) list the expected kiosk contents; the model
  is company-scoped. **Coordinates:** `partner_latitude` / `partner_longitude` exist but are `0` on every
  location of the target company, so `FsmLocation` returns `None` for them (never zeros), per §2.
- [ ] **Q4** — Exact server-side manager-PIN method and named args; manager identity and scope,
  response/error semantics, rate limit, secure collection/redaction/history path; evidence that supported
  hosts do not persist/echo the PIN. — *Owner: Juan2coder (proposal) / target Odoo maintainer* — Blocks: M3
  `validate_loading_pick`, `validate_returns`, `_verify_manager_pin`; the AC8–AC9 security sign-off.
  *Finding 2026-12-15:* the target deployment has **no** server-side PIN verification method. Its custom
  addons were searched and the only PIN data is the HR employee `pin` char field (mirrored on `res.users`),
  which was not read. Reading that field and comparing it client-side is exactly what §2 forbids, so it is
  not an option. *Next step:* propose to the deployment's Odoo maintainers a server-side method that takes
  the manager identity, the PIN and the scope (the picking or order being approved), returns only a
  boolean or a typed failure, rate-limits and audits attempts, and never returns or logs the PIN. The
  toolkit takes that method's model, name and argument names from configuration, so no code here depends
  on the deployment's naming. Until it exists, the two PIN-gated writes stay blocked; nothing else does.
- [x] **Q5** — *Resolved 2026-12-15 (Juan2coder, from the deployment and its business owner).*
  - **Action:** `fsm.order.action_complete` (core `fieldservice`; the form shows it to the field-user group
    and hides it once the order is in a closed stage). No direct `stage_id` write.
  - **Terminal predicate:** the shared stage named "Completed" (`is_closed = True`); "Cancelled" is also
    closed but is not a completion. Stage ids are resolved by configuration, never hard-coded. No stage has
    `validate_field_ids` configured today, so `fieldservice_stage_validation` adds no required fields;
    the read-back must still surface a validation error if one is added later.
  - **Outstanding returns block the representative.** The deployment has an intermediate "pending
    return" stage: the visit is done but product must come back, and **the warehouse manager** completes
    the order after receiving and validating the return. So `complete_fso` reads the order's return
    pickings first; if any is neither `done` nor `cancel`, it returns `FsmStageResult(status="blocked",
    applied=False)` with the warning code `returns_pending` and writes nothing (no new status literal). Moving the order to the pending-return stage stays with the deployment's
    own process, not this toolkit.
  - Completion time is the latest tracked change of `stage_id` to the terminal stage
    (`mail.tracking.value`), not `write_date`.
- [x] **Q6** — *Resolved 2026-12-15 (Juan2coder).* The approval recipient for `_confirm_rep` is the
  **representative's manager**. The rep → manager mapping and the delivery channel (the consumer has several,
  not one messaging platform) belong to the consumer application, not to Odoo or this toolkit. The M2
  skeleton already carries them: the consumer passes `approval_targets` (keyed by `fsm.person.id`, the
  manager's recipient ids as values) and `approval_channel`. There is no default mapping inside the toolkit;
  a representative without targets, or no manager/channel, fails closed (not approved). Caller-to-route
  access stays with the host's configured permission resolver and Odoo record rules (§2 Scope of
  guarantees); no new parameter. Routing fixtures in M5 use fake managers.

- [x] **Q7 — Delivery order of the tasks.** — *Answered 2026-12-14 (Juan2coder), pending jesuslarag's
  acknowledgement; the eight-operation scope is unchanged.* `/sdd-task` orders the tasks so that the
  read path ships first: M1 types (read side), M2 with `get_today_fsos`, `get_kiosk`,
  `get_loading_summary`, `get_return_summary` and the `list_models()` override, M4 exports, and the M5
  read tests. Q1 and Q3 no longer block them. M3 follows: `_confirm_rep` and `complete_fso` now (Q5, Q6
  answered); `create_return_draft` after the Q2 staging write test; `_verify_manager_pin`,
  `validate_loading_pick` and `validate_returns` after Q4. `/sdd-task` runs once per batch on the same
  index, so no task exists for a write whose contract is still open. Nothing is dropped from this feature.
  - *First consumer:* a downstream application that attaches each FSO to a visit record it already holds.
    Its visits are scheduled several days before the FSO appears in Odoo, so it joins on
    (`fsm.location.ref`, the date of `scheduled_date_start`, the `fsm.person` email). It reuses the M1
    `FsmOrder` / `FsmLocation` types and the inherited read tools; its matching, change detection and
    storage live in that application, not in this toolkit.
  - *Batch 2 (v0.6, Juan2coder 2026-12-15):* `get_fso_detail` and `create_return_draft`, on the **same
    feature branch and pull request** as batch 1 (merge `origin/dev` into the branch first so the worker
    sees the new tasks). `validate_loading_pick`, `validate_returns` and `_verify_manager_pin` stay for
    a later batch, after Q4.
  - *Consequence for this spec:* the spec text is unchanged. `get_today_fsos(rep_id)` keeps its
    rep-centric contract and has no driving order to return (Q1). A lookup by location and date, or by
    `write_date`, is served by the inherited `odoo_search_records`; adding one as a ninth operation is a
    revision of this spec, not something an implementer adds. (v0.6 is that revision for a per-order
    read: `get_fso_detail(order_id)`; a location/date lookup is still not added.)
- [x] **Q8 — Does Odoo push FSO changes?** — *Answered 2026-12-14 from a production read:* **no.** The
  deployment's webhook addon is **inbound**: its manifest describes generating field-service orders from
  a webhook, i.e. an external (routing) system creates FSOs through it, configured by a company-level
  default `fsm.template`. It defines no outbound action, and there is no `base.automation` on `fsm.order`.
  Odoo 16 has no native outbound webhook action. Consumers that need changes poll `fsm.order` by
  `write_date` for the target company. — Blocks: nothing in this spec.

The original unresolved ordering/representative, planogram, PIN-RPC and completion questions are
preserved in Q1/Q3/Q4/Q5, with stock lifecycle and deployment/auth evidence made explicit.

---

## 9. Design Research Cross-Check

> Independent design opinion from the `codex` seat over the **accepted exploration doc** (never over
> this spec). Model: — · Status: skipped (in-place refresh of an existing spec; the source proposal is
> `status: review`, not an accepted exploration doc) · Transcript: none.
> Every row is a suggestion the reviewer made; the disposition is the spec author's call (CONFIRM = folded
> into the spec, REJECT = reason recorded, ESCALATE = §8 question).

No new review was run for this feature. The rows below are the FEAT-616 (Helpdesk) design-research
suggestions, `sdd/state/FEAT-616/design_research/suggestions.json`, which concern the same base toolkit.
Each was rechecked against current code for this revision.

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| S1 | Make known-model registration polymorphic (architecture) | CONFIRM | Use the actual subclass catalog override; no base hook exists or is added | §2, §3 M2 |
| S2 | Prevent helpdesk credentials from falling through to generic credentials (risk) | CONFIRM | Fallback hazard documented; FSM keeps the generic config and never reads `ODOO_HELPDESK_*` | §2, §7 |
| S3 | Do not expose unrestricted inherited CRUD by default (risk) | REJECT | Owner decision: subclass + expose all; bypass consequence documented, gates cover the domain methods | §1, §2, §7 |
| S4 | Choose a distinct prefix when both toolkits may coexist (architecture) | REJECT | Owner decision keeps `odoo`; one default-prefix Odoo toolkit per agent, collision tested | §2, §4 |
| S5 | Add an explicit JSON-2 mapping for name resolution (api) | CONFIRM | Mapping already implemented; verify emitted call tuples through `_build_body`, no transport change | §4, §6 |
| S6 | Treat wizard calls as transport-specific contracts (api) | CONFIRM | Wizard/action args need verified names in `kwargs`; no positional wizard/PIN args | §6 RPC shape |
| S7 | Do not silently convert action failure into direct stage writes (risk) | CONFIRM | Read-back postconditions; no Helpdesk stage fallback without an approved Q5 contract | §2, §5 AC12 |
| S8 | Normalize derived output before Pydantic validation (api) | CONFIRM | FSM wire normalization of `False`/`None`/list relations | §2, §4 |
| S9 | Constrain ticket write payloads (api) | REJECT | Out of scope: no ticket write API in this feature | §1 |
| S10 | Union HITL rules with inherited confirmation rules (risk) | CONFIRM | Base shell confirmations preserved; domain approval is explicit, not metadata | §2, §4 |
| S11 | Test stable stats envelopes across Odoo versions (testing) | REJECT | Out of scope: no ticket stats API; FSM summaries have their own tests | §1, §4 |

Summary: **7** confirmed · **4** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages** (one bullet per `wiki/<section>/<page>.md`, action: create | update):
  - `wiki/tools/odoo-fieldservice.md` — create (batch 1), update (batch 2): the nine tools, typed outcomes, generic connection
    settings, trusted rep approval setup, manager-PIN prerequisites, supported deployment evidence,
    units/day selection, draft/validation/completion semantics, wizard/partial-failure recovery and
    base64 photo examples (fake identifiers and environment-sourced credentials only). It explains
    the boundaries between Odoo, Softhealer Helpdesk and OCA Field Service, the expose-all consequence,
    the default-prefix collision, permission-enforcement prerequisites and the direct-call gates.
- **API modules** (informational — docstring completeness expectation):
  - `parrot_tools.odoo.fieldservice` — public model and tool docstrings explain input validation,
    failure outcomes and the verified deployment limits.

Existing `wiki/tools/odoo-helpdesk.md` and `wiki/tools/odoo_toolkit_capabilities.md` are references;
no historical Helpdesk/base spec rewrite is required for this feature.

---

## Worktree Strategy

- **Isolation:** one feature worktree for this spec, `feat-FEAT-936-odoo-fieldservice-toolkit`, created
  by `parrot sdd worktree ensure` from `origin/dev`; the `sdd-coder` engine gives each task its own
  sub-worktree inside it.
- **Module dependency graph:**
  - M2 → M1: `fieldservice.py` uses the M1 input/entity/envelope types in its tool signatures.
  - M3 → M2: M3's methods and gate helpers are members of the M2 class.
  - M4 → M1, M3: the exports import the M1 types and the finished toolkit class.
  - M5 → M4: the tests import through the package exports.
  - M6 → M4: the page documents the frozen public API.
  - M1 has no in-feature dependency. M5 and M6 have no edge between them and can run concurrently.
- **Shared files:** `packages/ai-parrot-tools/src/parrot_tools/odoo/fieldservice.py` (M2, M3) — their tasks
  are serialized.
- **Batch 2 (v0.6):** reuses the existing branch `feat-FEAT-936-odoo-fieldservice-toolkit` and its open pull
  request; `parrot sdd worktree ensure` re-attaches it. Before the worker starts, the host merges
  `origin/dev` into the branch (SDD artifacts only on `dev`, code only on the branch: no overlap).
- **Exclusive resources:** none (no lockfile, migration or native build).
- **Cross-feature dependencies:** none. The generic Odoo, Helpdesk and JSON-2 work is already on `dev` at
  the baseline; do not schedule its reimplementation. The deployment contracts Q1–Q6 are external
  prerequisites of the tasks they block (§8), not specs.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-06-02 | jesuslarag (via Claude) | Initial draft from FEAT-216 proposal |
| 0.2 | 2026-12-02 | jesuslarag (via Codex) | Revisit against implemented Odoo/Helpdesk and current JSON-2/HITL contracts; domain model split, local catalog, verified outcomes, scoped modules/tests/docs, refreshed anchors and explicit readiness blockers; reopen as review |
| 0.3 | 2026-12-02 | jesuslarag (via Claude) | Conform to the current template: Governing Decisions/Decisions/Consequences, full M1–M4 Interface Skeletons with `verified:` anchors, ladder evidence inline, 4-column delegation table, §6 split into Verified Imports/Signatures/Integration Points, one-anchor Edit Sites rows, parseable Validation Contract + Test Data/Fixtures, `[ ]` open questions with owners, template §9/§10/Worktree Strategy; renumbered FEAT-216 → FEAT-936 (Q0); status approved with Q1–Q6 as per-task blockers |
| 0.4 | 2026-12-14 | Juan2coder (via Claude) | Re-verify §6 against `cf9eab6789` (`parrot_tools/odoo` unchanged; `parrot/` anchors renumbered); fail-closed note for the new HITL journal (`HitlAuditUnavailable`); resolve Q1 and Q3 and add partial evidence to Q2/Q4/Q5 from read-only reads of the target deployment (rep = `fsm.person`, date-only `scheduled_date_start`, dayroute 1:1 and no route order, `fsm.location.ref` as the kiosk key, planogram template lines, no coordinates, location tz); add and answer Q7 (read path first, scope unchanged) and Q8 (no outbound webhook, poll by `write_date`) |
| 0.5 | 2026-12-15 | Juan2coder (via Claude) | Resolve Q5 (`action_complete`; outstanding returns block the representative, the warehouse manager completes) and Q6 (rep's manager approves; resolver and access predicate injected by the consumer, fail closed); add the Q2 call path (`stock.return.picking` → `create_returns`, `button_validate` outcomes), pending one staging write test; record that Q4 needs a server-side PIN method proposed to the deployment's maintainers |
| 0.6 | 2026-12-15 | Juan2coder (via Claude) | Resolve Q2 from a staging write test (wizard needs `onchange` before `create`; return is `assigned`, auto-linked to the order; `button_validate` needs `quantity_done`); `create_return_draft` contract = unvalidated return against one done delivery, tracked products refused; add `get_fso_detail` + `GetFsoDetailInput`/`FsmMoveLine`/`FsmPickingDetail`/`FsmOrderDetail` (AC17); `FsmOrder.rep_id` becomes optional (unassigned orders); return-wizard helpers in new private `fieldservice_returns.py`; batch 2 on the same branch/PR as batch 1 |
| 0.5.1 | 2026-12-15 | Juan2coder (via Claude) | Align Q5/Q6 with the existing skeleton (`status="blocked"` + `returns_pending` warning; consumer passes `approval_targets`/`approval_channel`, no resolver); add keyword-only `company_id` to the M2 constructor (Q1 tenant scope); Q7: tasks are generated per batch as contracts close |
