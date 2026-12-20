# TASK-6692: Documentation — wiki/knowledge/graphindex.md (overlapping first uses and extension failures)

**Feature**: FEAT-1062 — GraphIndex Postgres extension bootstrap is race-safe across tenants
**Spec**: `sdd/specs/graphindex-pg-schema-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6691
**Assigned-to**: unassigned
**Discovered-from**: `issue:7186647f01ef` (ledger, severity major) — "pg_schema.ensure_schema: CREATE EXTENSION runs outside the per-schema advisory lock"
**Discovered-from**: `issue:5434d346ef14` (ledger, severity minor) — "pg_schema._ensure_extensions: except asyncpg.PostgresError raises NameError (asyncpg is a TYPE_CHECKING-only import)"

---

## Context

The spec's `docs.policy` is `required`, and its only page is `wiki/knowledge/graphindex.md`. The "One Schema per Tenant"
section ends with `- **Cost.** The first use of a tenant creates its tables.` (line 321). It says nothing about first
uses that overlap, or about what happens when an extension cannot be created. This task extends that bullet to describe
what TASK-6691 delivers (spec Module 1 docs, AC7).

---

## Scope

**Ladder**: R7 (spec Module 1, docs part) · reuses the existing bullet at `wiki/knowledge/graphindex.md:321` · est. 4 LOC

- Extend the `- **Cost.**` bullet so it says:
  - first uses that overlap, of one tenant or of several, are safe;
  - the extensions `vector`, `btree_gist` and `pg_trgm` are created under one lock for the whole database, and each
    schema's tables under a lock of their own;
  - an extension that cannot be created raises `RuntimeError` naming it (missing privilege, or not installed on the
    server).
- Keep the page's style: dash bullet, bold lead-in, lines wrapped at about 120 columns.

**NOT in scope**: any other section of the page; code or tests (TASK-6691); new wiki pages.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/knowledge/graphindex.md` | MODIFY | Extend the "Cost." bullet of "One Schema per Tenant" |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — documentation only
```

### Existing Signatures to Use
```text
# wiki/knowledge/graphindex.md:321 (the bullet to extend, verbatim; the next line, 322, starts "### Audited writes")
- **Cost.** The first use of a tenant creates its tables.
```

### Does NOT Exist
- ~~A dedicated GraphIndex Postgres backend page~~: the tenant-schema behaviour is documented only in this section. Do
  not create a page.
- ~~A configuration setting for the extension lock~~: the key is a fixed private constant (`_EXTENSIONS_LOCK_KEY`). Do
  not document it as configurable.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/knowledge/graphindex.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Describe only what TASK-6691 implemented. Read its merged `_ensure_extensions` first.
- The page is user-facing: no lock keys, SQL or code; one bullet.

---

## Implementation Blueprint

### Steps (in order)
1. Read the final `_ensure_extensions` from TASK-6691. *Why*: the page must match the shipped behaviour.
2. Replace the one-line bullet at `graphindex.md:321`. *Why*: AC7.
3. Run the Validation Commands and the techwiki check in Test Specification. *Why*: the docs policy is `required`.

### `wiki/knowledge/graphindex.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c -F -- '- **Cost.** The first use of a tenant creates its tables.' wiki/knowledge/graphindex.md) -->
<!-- REPLACE the bullet at graphindex.md:321 with: -->
- **Cost.** The first use of a tenant creates its tables. First uses that overlap, of one tenant or of several, are
  safe. <!-- FILL IN: 1–2 more wrapped lines — the extensions (vector, btree_gist, pg_trgm) are created under one lock
  for the whole database and each schema's tables under a lock of their own; an extension that cannot be created
  raises RuntimeError naming it — bounded by AC7 and TASK-6691's code -->
```
**Why**: extending the existing bullet keeps the section's list structure. The FILL IN is bounded by the shipped code.
Today the `### Audited writes` heading (line 322) follows the bullet with no blank line; leave that spacing as it is.

### FILL IN checklist
- [ ] `graphindex.md` "Cost." bullet — overlapping first uses and extension failures; bounded by AC7 and TASK-6691's code

---

## Acceptance Criteria

- [ ] The "Cost." bullet of "One Schema per Tenant" says that overlapping first uses are safe, names the database-wide
      lock for extensions and the per-schema lock for tables, and says that an extension failure raises `RuntimeError`
      naming the extension (spec AC7).
- [ ] `parrot sdd techwiki check --spec sdd/specs/graphindex-pg-schema-fixes.spec.md --root .` reports the page present.
- [ ] No other line of `graphindex.md` changes.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_pg_schema_import_clean.py -q`

---

## Test Specification

Run the documentation check separately from pytest:
`parrot sdd techwiki check --spec sdd/specs/graphindex-pg-schema-fixes.spec.md --root .`.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug graphindex-pg-schema-fixes --feature-id FEAT-1062`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-6691 must be `"done"` in `sdd/tasks/index/graphindex-pg-schema-fixes.json`
4. **Verify the Codebase Contract** before editing
5. **Update status** in `sdd/tasks/index/graphindex-pg-schema-fixes.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint block and complete the `FILL IN` marker
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit** — stage only `wiki/knowledge/graphindex.md`
9. **Close the task** with `parrot sdd task close TASK-6692 graphindex-pg-schema-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6692
- Feature: graphindex-pg-schema-fixes
- Implementation SHA: 4ae9f8365f1b0588369104a51f8782ba7eaacf0b
- Closed at (UTC): 2026-12-20T01:50:28+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 51.745s · Tokens: 297238 in / 1328 out |
