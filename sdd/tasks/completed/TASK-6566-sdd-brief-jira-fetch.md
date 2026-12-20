# TASK-6566: /sdd-brief names a Jira fetch that exists, and CI fails on nonexistent CLIs

**Feature**: FEAT-1043 — SDD installs that work in repositories other than ai-parrot
**Spec**: `sdd/specs/sdd-installer-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:6e86e6f15c4a` (ledger, severity minor) — "/sdd-brief tells the agent to fetch Jira sources with `jiratoolkit`, a command that does not exist"

---

## Context

All three `/sdd-brief` copies say "Fetch with `jiratoolkit`", but no such executable exists.
The audit kind `nonexistent-cli` already catches it (3 findings today) but is not in CI's
`--fail-on`. This task implements spec Module 5.

---

## Scope

**Ladder**: R6 · reuses the `/sdd-fromjira` fetch (`.claude/commands/sdd-fromjira.md:38-60`), audit kind `nonexistent-cli` (audit.py:34, :148), CI step `ci.yml:179` · est. 6 LOC

- **Already applied from the host** (commit `402068e4e7`): the three `/sdd-brief` sources and
  their `_assets/` mirrors. A worker sandbox cannot write `.claude/commands/`
  (`protected_paths.py`), so this task no longer touches them.
- Add `nonexistent-cli` to `--fail-on` at `.github/workflows/ci.yml:179`.

**NOT in scope**: the `parrot jiratoolkit …` mentions in `sdd-autopilot` (valid; the audit does
not flag them); other Jira defaults (`issue:760be221467e`, another group).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.github/workflows/ci.yml` | MODIFY | `--fail-on` gains `nonexistent-cli` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — text and CI only
```

### Existing Signatures to Use
```text
.claude/commands/sdd-brief.md:44      | Jira | Jira key | Fetch with `jiratoolkit` |
.agent/workflows/sdd-brief.md:48      (same table row)
.agents/skills/sdd-brief/SKILL.md:33  "2. **Detect and fetch** the source: … Jira key (… `jiratoolkit` …)"
.claude/commands/sdd-fromjira.md:38-60  `jira_get_issue(issue_key=…)` MCP tool when present; else
    curl -s -u "$JIRA_USERNAME:$JIRA_API_TOKEN" "$JIRA_INSTANCE/rest/api/3/issue/$JIRA_KEY?…"
.github/workflows/ci.yml:179   --fail-on org-data,claude-md-ref,branch-literal,bare-python,worktree-artifact
```

### Does NOT Exist
- ~~A `jiratoolkit` executable~~; ~~a `parrot jiratoolkit issue/get` subcommand~~: `parrot jiratoolkit` has only auth/status/logout/sync-kb.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": ".github/workflows/ci.yml", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. (Done on the host, `402068e4e7`.) The three mentions are rewritten and `_assets/` is regenerated.
2. `python scripts/sdd/check_asset_sync.py --check` passes.
3. Add `nonexistent-cli` to the CI `--fail-on`, and run the audit command locally to prove it
   passes.

### Asset sources (applied from the host — do not edit)
The claude/agent table cell and the codex prose line already name the `jira_get_issue` MCP tool and the
`/sdd-fromjira` REST fallback (commit `402068e4e7`).

### `.github/workflows/ci.yml` (MODIFY)
```yaml
# occurrences: 1 (verified: grep -cF -- '--fail-on org-data,claude-md-ref,branch-literal,bare-python,worktree-artifact' .github/workflows/ci.yml)
          --fail-on org-data,claude-md-ref,branch-literal,bare-python,worktree-artifact,nonexistent-cli
```

### FILL IN checklist
- [ ] none — the CI line is fully specified above

---

## Acceptance Criteria

- [ ] Spec AC8 holds:
      `uv run --no-sync python -m parrot.sdd.audit packages/ai-parrot/src/parrot/sdd/_assets --root packages/ai-parrot/src/parrot/sdd/_assets --fail-on org-data,claude-md-ref,branch-literal,bare-python,worktree-artifact,nonexistent-cli`
      exits 0.
- [ ] `check_asset_sync.py --check` passes.

## Validation Commands

- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`

---

## Test Specification

Run the audit command from the Acceptance Criteria; it reports `nonexistent-cli | 0 | 0`.

---

## Agent Instructions

1. Work in the feature worktree; this task shares no file with the others.
2. Re-run the `grep -c`; change the CI line; run the Validation Commands and the audit. Do not touch `_assets/` or the `/sdd-brief` sources.
3. Commit only this task's files; close with `parrot sdd task close TASK-6566 sdd-installer-fixes verified`.

---

## Completion Note


- Task: TASK-6566
- Feature: sdd-installer-fixes
- Implementation SHA: ce0a516a1599485ae45b393bbbfaf0da468eb120
- Closed at (UTC): 2026-12-17T16:28:56+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| notes | One-line ci.yml --fail-on edit (nonexistent-cli). Merge-tier validation exit 0, only the 3 known baseline reds. The /sdd-brief source edits were applied by the host (402068e4e7). |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: n/a · Tokens: n/a |
