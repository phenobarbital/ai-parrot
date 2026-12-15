# TASK-6488: Documentation — wiki/tools/odoo-fieldservice.md

**Feature**: FEAT-936 — OdooFieldServiceToolkit
**Spec**: `sdd/specs/odoo-fieldservice-toolkit.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6484, TASK-6485, TASK-6487
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 6 and §10; `docs.policy: required`, pages `[wiki/tools/odoo-fieldservice.md]`. The page
documents what batch 1 delivers: the four reads, `complete_fso` and the rep-approval gate, along with
setup, the inherited surface and limitations. It also lists the three writes that are still waiting on
deployment contracts (§8 Q2/Q4). The later batch that implements them updates this page.

---

## Scope

**Ladder**: R7 · reuses the existing page style of `wiki/tools/odoo-helpdesk.md` and `wiki/tools/odoo_toolkit_capabilities.md` · 0 code LOC

- Create `wiki/tools/odoo-fieldservice.md` from `sdd/templates/techwiki-page.md`. It covers:
  - **purpose;**
  - **public API refs:** `ref:parrot_tools.odoo.fieldservice`;
  - **configuration:** generic `ODOO_*` keys, the inherited empty-database fallback, `company_id`,
    `approval_targets` / `approval_channel` / `human_manager`;
  - **usage:** one example;
  - **gotchas:**
    - one default-prefix Odoo toolkit per agent;
    - full inherited exposure, so generic CRUD bypasses the domain gates;
    - there is no route order in Odoo;
    - business day = scheduled date in the kiosk's timezone;
    - `complete_fso` is blocked while returns are pending;
    - the deferred writes;
  - **related pages.**

**NOT in scope**: documenting the deferred writes' behavior beyond "not yet available, waiting on §8 Q2/Q4"; any code.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/tools/odoo-fieldservice.md` | CREATE | Usage and limitations page |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot_tools.odoo import OdooFieldServiceToolkit  # TASK-6485
```

### Existing Signatures to Use
```python
# sdd/templates/techwiki-page.md — frontmatter title/summary; sections Purpose, Public API, Configuration & Parameters,
#   Usage Examples, Gotchas, Related
# wiki/tools/odoo-helpdesk.md — sibling page; its "One Odoo toolkit per agent" note is the model for ours
# packages/ai-parrot/src/parrot/conf.py:949 — ODOO_URL (generic block)
# packages/ai-parrot/src/parrot/tools/manager.py:58 — ToolNameCollisionError
```

### Does NOT Exist
- ~~`ODOO_FIELDSERVICE_*` settings~~ — document the generic keys only.
- ~~a driving/route order~~ — say it explicitly; orders are sorted by location name, then id.
- ~~deployment names, hosts or company ids~~ — this repository is public; keep examples generic (`company_id=1`, `https://odoo.example.com`).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/tools/odoo-fieldservice.md", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Run `parrot sdd techwiki check --spec sdd/specs/odoo-fieldservice-toolkit.spec.md --root .` and fix every finding.
- Describe only behavior that exists after TASK-6484. Do not document the three deferred tools as available.

---

## Implementation Blueprint

### Steps (in order)
1. Write the page from the block — *why*: template sections and frontmatter are required by the techwiki check.
2. Fill each `FILL IN` from the merged code (signatures, warning codes).
3. Run the techwiki check.

### `wiki/tools/odoo-fieldservice.md` (CREATE)
```markdown
---
title: OdooFieldServiceToolkit
summary: OCA Field Service route tools (orders, kiosks, loading/return summaries, gated completion) on top of OdooToolkit.
---

# OdooFieldServiceToolkit

## Purpose

`OdooFieldServiceToolkit(OdooToolkit)` (`parrot_tools.odoo.fieldservice`) gives a field representative's agent
their day in an OCA Field Service deployment: today's orders, kiosk details, what to load and what to bring back,
and completing an order after the representative's manager approves. Every inherited `odoo_*` tool is exposed too.

> **One Odoo toolkit per agent.** <!-- FILL IN: same note as odoo-helpdesk.md; ToolNameCollisionError -->

## Public API

- [`OdooFieldServiceToolkit`](ref:parrot_tools.odoo.fieldservice) — the toolkit
<!-- FILL IN: one line per tool: odoo_get_today_fsos, odoo_get_kiosk, odoo_get_loading_summary, odoo_get_return_summary, odoo_complete_fso -->

## Configuration & Parameters

<!-- FILL IN: ODOO_URL / ODOO_DATABASE / ODOO_USERNAME / ODOO_PASSWORD / ODOO_TIMEOUT / ODOO_VERIFY_SSL;
     explicit empty database falls back to the env value (inherited);
     company_id (tenant scope); approval_targets {fsm.person id: [manager recipient ids]}, approval_channel, human_manager -->

## Usage Examples

```python
from parrot_tools.odoo import OdooFieldServiceToolkit

toolkit = OdooFieldServiceToolkit(
    company_id=1,
    approval_targets={42: ["manager-recipient-id"]},
    approval_channel="telegram",
)
orders = await toolkit.get_today_fsos(rep_id=42)
```

## Gotchas

<!-- FILL IN: rep_id is an fsm.person id; business day = scheduled date in the kiosk's tz; no route order (sorted by
     location name, id); complete_fso → status "blocked" + "returns_pending" while returns are open; approval fails closed
     (no targets, no manager, error, timeout, rejection); generic CRUD tools bypass the domain gates;
     create_return_draft / validate_loading_pick / validate_returns are not available yet (spec §8 Q2/Q4) -->

## Related

- [OdooHelpdeskToolkit](odoo-helpdesk.md) — sibling specialization
- [Odoo toolkit capabilities](odoo_toolkit_capabilities.md) — the inherited generic surface
```
**Why**: template order. The gotchas carry the operational truths from spec §8 that a user would otherwise trip on.

### FILL IN checklist
- [ ] "One toolkit per agent" note
- [ ] Public API lines
- [ ] Configuration section
- [ ] Gotchas section

---

## Acceptance Criteria

- [ ] The page exists and `parrot sdd techwiki check --spec sdd/specs/odoo-fieldservice-toolkit.spec.md --root .` passes.
- [ ] No deployment-specific names or hosts appear.
- [ ] The deferred writes are listed as unavailable, not documented as working.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/test_odoo_toolkit.py -q`

---

## Test Specification

Documentation task: `parrot sdd techwiki check` is its gate; the validation command is a base-toolkit regression run.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug odoo-fieldservice-toolkit --feature-id FEAT-936`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/odoo-fieldservice-toolkit.json`
4. **Verify the Codebase Contract** before writing anything
5. **Update status** → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** from the blueprint; complete every `FILL IN`
7. **Verify** the acceptance criteria — run the techwiki check and the Validation Commands
8. **Commit** — only the file this task lists
9. **Close** with `parrot sdd task close TASK-6488 odoo-fieldservice-toolkit verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: sdd-worker (sequential fallback)
**Date**: 2026-12-15
**Notes**: Page written from the template; every statement checked against the merged code (statuses and warning codes
from `complete_fso`, the +/-2 day UTC window then kiosk-local filter, `list_models` order, constructor arguments).
The three deferred writes are listed as not available and not exposed. Examples use fake ids and `odoo.example.com`
style placeholders only; no deployment names. `parrot sdd techwiki check --spec ... --root .` -> "Docs: required — ok".
The page does not repeat the Helpdesk page's "subclass and set exclude_tools" hint, because the spec keeps the full
inherited surface.

**Deviations from spec**: none
