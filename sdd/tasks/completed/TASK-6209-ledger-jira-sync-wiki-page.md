# TASK-6209: Documentation — `wiki/sdd-tooling/sdd/ledger-jira-sync.md`

**Feature**: FEAT-986 — Ledger → Jira sync (Epic per feature, Task per ledger issue)
**Spec**: `sdd/specs/wikitoolkit-ledger-sync-jira.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6202, TASK-6203, TASK-6207, TASK-6208
**Assigned-to**: unassigned

---

## Context

Spec §10 and §3 Module 6. One wiki page documents the feature for operators: the commands, the `jira` block,
how duplicates are avoided, how closes are reconciled, and the safe first run.

---

## Scope

**Ladder**: R7 · reuses `wiki/sdd-tooling/sdd/ledger-outbox.md` as the layout model and `sdd/templates/techwiki-page.md` as the template · est. 90 lines of prose

- Create `wiki/sdd-tooling/sdd/ledger-jira-sync.md` from `sdd/templates/techwiki-page.md`.

**NOT in scope**: `wiki/_index.yaml` (it lists sections only, and `sdd-tooling` is already there — the spec's §6
row for it needs no edit), `docs/sdd/WORKFLOW.md` and its copies, the `/sdd-done` command text, any code.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/sdd/ledger-jira-sync.md` | CREATE | the feature's wiki page |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — documentation only
```

### Existing Signatures to Use
```text
sdd/templates/techwiki-page.md        frontmatter `title:` + `summary:`; sections Purpose · Public API ·
                                      Configuration & Parameters · Usage Examples · Gotchas · Related
wiki/sdd-tooling/sdd/ledger-outbox.md existing sibling page (frontmatter `title: "Ledger outbox (FEAT 758)"`)
wiki/sdd-tooling/sdd/ledger-fix-groups.md existing sibling page
wiki/_index.yaml                      sections only; `- id: sdd-tooling` at line 39 — no per-page entries

Facts to document (all fixed by the spec and by TASK-6202…6208 — read the merged code before writing):
  commands   wikitoolkit ledger jira push [--feature F]… [--issue I]… [--close-only] [--dry-run] [--json] [--actor A]
             wikitoolkit ledger jira status [--feature F]… [--json]
  config     sdd/config.json key "jira": project (required), epic_issue_type "Epic", task_issue_type "Task",
             parent_field "parent", done_statuses ["Done"], superseded_statuses null, unassigned_epic_title
             "Ledger — unassigned", label_prefix "ledger". This repository: {"project": "NAV"}.
  credentials JIRA_INSTANCE, JIRA_USERNAME, JIRA_API_TOKEN (service account; never in sdd/config.json)
  labels     <prefix>-feature-FEAT-<NNN>, <prefix>-unassigned, <prefix>-issue-<12 hex>
  link       ledger event `issue.linked` {system, key, parent_key, group, done}; rows show it as `jira`
  outcomes   created, linked-existing, finished, would-create, would-finish, skipped, error
  /sdd-done  close_resolved_issues runs `ledger jira push --close-only --json --issue …` for the issues it closed;
             result in the report keys `jira` / `jira_detail`; never fails /sdd-done
  API        parrot.knowledge.wiki.ledger.jira_export: plan_sync, push, build_writer, JiraWriter, JiraToolkitWriter,
             JiraSyncUnavailable, SyncAction, PushOutcome, PushReport
```

### Does NOT Exist
- ~~`wikitoolkit ledger export --jira`~~ — the command is `ledger jira push`.
- ~~Jira → ledger back-sync~~, ~~automatic Epic closing~~, ~~an MCP tool for the push~~ — deferred (spec §1 Non-Goals); say so, do not document them as features.
- ~~a per-page entry in `wiki/_index.yaml`~~ — the index has sections only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/sdd-tooling/sdd/ledger-jira-sync.md", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Keep the title free of hyphenated identifiers the techwiki parser could read as a reference (the sibling page
  writes "FEAT 758", not "FEAT-758", in its `title:`). Use `title: "Ledger Jira sync (FEAT 986)"`.
- Document what the merged code does. If a name in "Facts to document" differs from the code, the code wins and
  the difference goes in the Completion Note.
- No secrets, no real tokens, no internal hostnames beyond what `sdd/config.json` already commits.

---

## Implementation Blueprint

### Steps (in order)
1. Copy `sdd/templates/techwiki-page.md` to the new path — *why*: `parrot sdd techwiki check` validates that structure.
2. Fill each section per the outline below — *why*: the outline is the page's contract (spec §10).
3. Run `parrot sdd techwiki check --spec sdd/specs/wikitoolkit-ledger-sync-jira.spec.md --root .` — *why*: it is this task's real gate (AC16).

### `wiki/sdd-tooling/sdd/ledger-jira-sync.md` (CREATE)
```markdown
---
title: "Ledger Jira sync (FEAT 986)"
summary: Push ledger issue groups to Jira — one Epic per feature, one Task per issue — and finish the Task when the issue closes.
---

# Ledger Jira sync (FEAT-986)

## Purpose
<!-- FILL IN: 2 short paragraphs — what is synced (Epic per feature_id, Task per open/claimed issue, unassigned Epic),
     and that the direction is ledger -> Jira only. -->

## Public API
<!-- FILL IN: `ref:` links for plan_sync, push, build_writer, JiraWriter, PushReport in
     parrot.knowledge.wiki.ledger.jira_export; LedgerService.link_issue; JiraSyncSettings in parrot.sdd.config. -->

## Configuration & Parameters
<!-- FILL IN: the `jira` block table (key, default, meaning), this repository's block, and the JIRA_* credentials. -->

## Usage Examples
<!-- FILL IN: First run — `ledger jira status`, `ledger jira push --dry-run`, then `push --feature FEAT-<NNN>`,
     then the full push. Closing — `push --close-only`; what /sdd-done runs. Each as a copy-pasteable shell block. -->

## Gotchas
<!-- FILL IN: how duplicates are avoided (link event first, label search second; ambiguous label = error);
     "no matching transition" and how to fix it (done_statuses / JIRA_WORKFLOW_PATH); a sandboxed /sdd-done cannot
     reach Jira; remote ledgers are refused; first-run volume; an issue keeps the Epic it was created under. -->

## Related
- [Ledger outbox](ledger-outbox.md) — how ledger events (including `issue.linked`) reach `origin/dev`
- [Ledger fix groups](ledger-fix-groups.md) — the `fixgroup:` ids, which are not used as Jira keys
```
**Why this shape**: the section names are the template's; the `<!-- FILL IN -->` comments are replaced by prose,
not kept.

### FILL IN checklist
- [ ] every `<!-- FILL IN -->` section of the page; bounded by spec §10 and the "Facts to document" list

---

## Acceptance Criteria

- [ ] `wiki/sdd-tooling/sdd/ledger-jira-sync.md` exists with the six sections filled (AC16)
- [ ] `parrot sdd techwiki check --spec sdd/specs/wikitoolkit-ledger-sync-jira.spec.md --root .` passes (AC16) — run by hand; no registered test runner recognises it, so it is not a Validation Command
- [ ] Every command, option, setting and label on the page matches the merged code
- [ ] All validation commands pass

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_config.py -q` (the page documents the `jira` block; the config it describes must still load — a docs task never changes it)

---

## Test Specification

No new tests: documentation only. The gate is the `techwiki check` command in the Acceptance Criteria.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug wikitoolkit-ledger-sync-jira --feature-id FEAT-986`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/wikitoolkit-ledger-sync-jira.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/wikitoolkit-ledger-sync-jira.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
   (in a worktree prefix them with `PYTHONPATH=packages/ai-parrot/src`)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6209 wikitoolkit-ledger-sync-jira verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6209
- Feature: wikitoolkit-ledger-sync-jira
- Implementation SHA: 2128d4a7e6b30687ee6871406db64208d681160e
- Closed at (UTC): 2026-12-08T02:17:59+00:00
- Fix commits: 2128d4a7e6b30687ee6871406db64208d681160e

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:2c32425ed40aa0f4c06c5237 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 120.8s · Tokens: 1070448/3240 |
| validation_note | Docs-only change: every selected test target was cached green; techwiki check passed |
