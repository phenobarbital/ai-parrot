# TASK-6566: /sdd-brief names a Jira fetch that exists, and CI fails on nonexistent CLIs

**Feature**: FEAT-1043 — SDD installs that work in repositories other than ai-parrot
**Spec**: `sdd/specs/sdd-installer-fixes.spec.md`
**Status**: pending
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

- Replace the `jiratoolkit` mention in the three `/sdd-brief` sources with the spec §3 M5 text.
  The claude and agent copies are table cells; the codex skill is a prose line.
- Run `scripts/sdd/check_asset_sync.py --write`.
- Add `nonexistent-cli` to `--fail-on` at `.github/workflows/ci.yml:179`.

**NOT in scope**: the `parrot jiratoolkit …` mentions in `sdd-autopilot` (valid; the audit does
not flag them); other Jira defaults (`issue:760be221467e`, another group).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/commands/sdd-brief.md` | MODIFY | Table cell at :44 |
| `.agent/workflows/sdd-brief.md` | MODIFY | Table cell at :48 |
| `.agents/skills/sdd-brief/SKILL.md` | MODIFY | Prose at :33 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md` | MODIFY | Regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md` | MODIFY | Regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md` | MODIFY | Regenerated |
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
    {"path": ".claude/commands/sdd-brief.md", "action": "MODIFY"},
    {"path": ".agent/workflows/sdd-brief.md", "action": "MODIFY"},
    {"path": ".agents/skills/sdd-brief/SKILL.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md", "action": "MODIFY"},
    {"path": ".github/workflows/ci.yml", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Rewrite the three mentions (occurrences 1 each). *Why*: AC8.
2. `python scripts/sdd/check_asset_sync.py --write`, then `--check`.
3. Add `nonexistent-cli` to the CI `--fail-on`, and run the audit command locally to prove it
   passes.

### Asset sources (MODIFY)
```markdown
<!-- claude :44 / agent :48 — the table cell becomes: -->
| Jira | Jira key | Fetch with the `jira_get_issue` MCP tool when available, else the Jira REST call of `/sdd-fromjira` (`JIRA_INSTANCE`, `JIRA_USERNAME`, `JIRA_API_TOKEN`) |
<!-- codex skill :33: FILL IN the same method in that line's prose style — bounded by AC8 -->
```

### `.github/workflows/ci.yml` (MODIFY)
```yaml
# occurrences: 1 (verified: grep -cF -- '--fail-on org-data,claude-md-ref,branch-literal,bare-python,worktree-artifact' .github/workflows/ci.yml)
          --fail-on org-data,claude-md-ref,branch-literal,bare-python,worktree-artifact,nonexistent-cli
```

### FILL IN checklist
- [ ] codex skill wording; bounded by AC8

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
2. Re-run each `grep -c`; implement; regenerate `_assets/`; run the Validation Commands and the audit.
3. Commit only this task's files; close with `parrot sdd task close TASK-6566 sdd-installer-fixes verified`.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
