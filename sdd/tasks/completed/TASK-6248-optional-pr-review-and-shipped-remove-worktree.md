# TASK-6248: Optional `/pr-review` in shipped assets; audit treats `/remove-worktree` as shipped

**Feature**: FEAT-992 — SDD installer asset gates in PR CI
**Spec**: `sdd/specs/sdd-test-installer-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Discovered-from**: `issue:dc01a1e828f3`
**Assigned-to**: host session (`/sdd-fix`). `.claude/agents/` is on the native worker's write-deny list, and
`.claude/commands/*` writes fail in every worker seat.

---

## Context

Spec §2 D4, §3 Module 4, AC6–AC8. `parrot sdd install` ships no `/pr-review` on any host. The Claude command
carries organisation data, and there is no agy `pr-review` workflow anywhere. Yet both shipped autopilots run it
unconditionally as Stage 5, and `/sdd-tojira` lists it under "Reverse Linking". `/remove-worktree` has shipped since
FEAT-795, but `parrot.sdd.audit`'s `unshipped-command` rule still reports it, and `test_audit.py` pins that.

---

## Scope

**Ladder**: R6 · reuses `UNSHIPPED_COMMAND_RE` (`packages/ai-parrot/src/parrot/sdd/audit.py:139`) and the Stage 5
block (`.claude/agents/sdd-autopilot.md:439`) · est. 5 LOC (code)

- Both autopilots: guard Stage 5 with `-f <host pr-review command file>`, record `$PR_REVIEW`, and print it in Stage 6.
  `JIRA_KEY` keeps its value. Mark the manual `/pr-review` line and the Files-table row as optional.
- Both `/sdd-tojira` twins: the Reverse Linking bullet says `/pr-review` is optional and not shipped.
- `audit.py`: new `SHIPPED_COMMANDS = ("remove-worktree",)`, excluded by `UNSHIPPED_COMMAND_RE`.
- Regenerate the four packaged copies with `python scripts/sdd/check_asset_sync.py --write`.
- Tests: new `test_optional_command_refs.py`; move the `/remove-worktree` row in `test_audit.py`.

**NOT in scope**: shipping a `/pr-review`; the `/remove-worktree` mentions in `/sdd-fix`, `/sdd-status` and the
worktree rule (correct now); the pipeline diagram and description wording; `ci.yml`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/agents/sdd-autopilot.md` | MODIFY | Stage 5 guard, Stage 6 `$PR_REVIEW`, optional markers |
| `.agents/agents/sdd-autopilot/agent.md` | MODIFY | same, agy command file |
| `.claude/commands/sdd-tojira.md` | MODIFY | Reverse Linking bullet |
| `.agent/workflows/sdd-tojira.md` | MODIFY | Reverse Linking bullet |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-autopilot.md` | MODIFY | regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-autopilot/agent.md` | MODIFY | regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-tojira.md` | MODIFY | regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-tojira.md` | MODIFY | regenerated |
| `packages/ai-parrot/src/parrot/sdd/audit.py` | MODIFY | `SHIPPED_COMMANDS` |
| `packages/ai-parrot/tests/sdd/test_audit.py` | MODIFY | `/remove-worktree` row → skip list; `/pr-review` stays positive |
| `packages/ai-parrot/tests/sdd/test_optional_command_refs.py` | CREATE | guard / wording / `$PR_REVIEW` checks |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import json                                   # stdlib
import re                                     # stdlib
from pathlib import Path                      # stdlib
from parrot.sdd.audit import scan_text        # packages/ai-parrot/tests/sdd/test_audit.py:13
```

### Existing Signatures to Use
| File | Anchor | Line | Count |
|---|---|---|---|
| `.claude/agents/sdd-autopilot.md` | `# Stage 5: PR REVIEW against Jira AC (pr-review)` | 439 | 1 |
| `.claude/agents/sdd-autopilot.md` | `    claude -p "/pr-review $PR_URL $JIRA_KEY --auto-draft" \` | 445 | 1 |
| `.claude/agents/sdd-autopilot.md` | `Jira review: $([ -n "$JIRA_KEY" ]` | 460 | 1 |
| `.claude/agents/sdd-autopilot.md` | `/pr-review <PR_URL> PROJ-123` | 737 | 1 |
| `.claude/agents/sdd-autopilot.md` | `\| PR vs Jira AC review \| see \`pr-review\` skill \|` | 807 | 1 |
| `.agents/agents/sdd-autopilot/agent.md` | `# Stage 5: PR REVIEW against Jira AC (pr-review)` | 450 | 1 |
| `.agents/agents/sdd-autopilot/agent.md` | `    agy --dangerously-skip-permissions -p "/pr-review $PR_URL $JIRA_KEY --auto-draft" \` | 456 | 1 |
| `.agents/agents/sdd-autopilot/agent.md` | `Jira review: $([ -n "$JIRA_KEY" ]` | 471 | 1 |
| `.agents/agents/sdd-autopilot/agent.md` | `/pr-review <PR_URL> PROJ-123` | 742 | 1 |
| `.agents/agents/sdd-autopilot/agent.md` | `\| PR vs Jira AC review \| see \`pr-review\` skill \|` | 813 | 1 |
| `.claude/commands/sdd-tojira.md` | ``- `/pr-review` to auto-detect the Jira key from the spec`` | 420 | 1 |
| `.agent/workflows/sdd-tojira.md` | ``- `/pr-review` to auto-detect the Jira key from the spec`` | 420 | 1 |
| `packages/ai-parrot/src/parrot/sdd/audit.py` | `UNSHIPPED_COMMAND_RE = re.compile(` | 139 | 1 |
| `packages/ai-parrot/tests/sdd/test_audit.py` | ``("reap it with `/remove-worktree` for the branch", "unshipped-command"),`` | 93 | 1 |
| `packages/ai-parrot/tests/sdd/test_audit.py` | `("the service listens on port 10022", "jira-org-default"),` | 120 | 1 |

```python
# packages/ai-parrot/src/parrot/sdd/audit.py
HOST_COMMANDS: tuple[str, ...] = (...)        # :104
UNSHIPPED_COMMAND_RE = re.compile(
    r"(?<![\w`])`/(?!(?:sdd-(?!insight\b)[a-z0-9-]*|sdd-|" + "|".join(map(re.escape, HOST_COMMANDS)) + r")(?=[\s`]))"
    r"(?P<cmd>[a-z][a-z0-9-]*)(?=[\s`])"
)                                             # :139-142
def scan_text(text: str, path: str) -> list[AssumptionFinding]: ...
```

`_assets/manifest.json` (read as JSON): `{"schema_version": 1, "assets": [{"source", "target", "hosts"[, "seed"]}]}`.

### Does NOT Exist
- ~~`.agent/workflows/pr-review.md`~~, ~~`.agents/skills/pr-review/`~~, ~~a manifest entry for `pr-review`~~.
- ~~a `$PR_REVIEW` variable~~ before this task. It is new and set only in Stage 5.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": ".claude/agents/sdd-autopilot.md", "action": "MODIFY"},
    {"path": ".agents/agents/sdd-autopilot/agent.md", "action": "MODIFY"},
    {"path": ".claude/commands/sdd-tojira.md", "action": "MODIFY"},
    {"path": ".agent/workflows/sdd-tojira.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-autopilot.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-autopilot/agent.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-tojira.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-tojira.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/audit.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_audit.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_optional_command_refs.py", "action": "CREATE"}
  ],
  "contract_symbols": ["sym:packages/ai-parrot/src/parrot/sdd/audit.py#UNSHIPPED_COMMAND_RE"]
}
```

---

## Implementation Notes

### Key Constraints
- The Google autopilot must keep passing `test_agy_agents.py`: no `claude -p`, and every `agy` call within two lines
  of `--dangerously-skip-permissions`.
- Do not clear `JIRA_KEY`: the later "Option 1" Jira-comment block uses it.
- `check_asset_sync.py --write` rewrites only the four copies; `manifest.json` stays byte-identical.

---

## Implementation Blueprint

### Steps (in order)
1. Edit Stage 5 and Stage 6 in both autopilots, because AC6 requires the guarded call and the `$PR_REVIEW` report.
2. Add the two "optional" markers in both autopilots (manual line, Files table).
3. Edit both tojira bullets (AC7).
4. Add `SHIPPED_COMMANDS` to `audit.py` (AC8), and move the test row.
5. Write `test_optional_command_refs.py`. Run `check_asset_sync.py --write`, then the Validation Commands.

### `.claude/agents/sdd-autopilot.md` (MODIFY)
```bash
# occurrences: 1 (verified: grep -cF 'claude -p "/pr-review $PR_URL $JIRA_KEY --auto-draft"' .claude/agents/sdd-autopilot.md)
# REPLACE (lines 444-447):
#   if [[ -n "$JIRA_KEY" ]]; then
#       claude -p "/pr-review $PR_URL $JIRA_KEY --auto-draft" \
#         2>&1 | tee .autopilot/pr-review-output.log
#   fi
# WITH:
# /pr-review is optional: `parrot sdd install` does not ship it, so the stage runs only where the repository has it.
if [[ -z "$JIRA_KEY" ]]; then
    PR_REVIEW="⏭ skipped (no Jira key)"
elif [[ ! -f .claude/commands/pr-review.md ]]; then
    PR_REVIEW="⏭ skipped (/pr-review not installed)"
else
    claude -p "/pr-review $PR_URL $JIRA_KEY --auto-draft" \
      2>&1 | tee .autopilot/pr-review-output.log
    PR_REVIEW="✅"
fi
echo "Jira AC review: $PR_REVIEW"
# Stage 6 line 460:  ║  Jira review: $([ -n "$JIRA_KEY" ] && echo "✅" || echo "⏭ skipped") ║
#            →        ║  Jira review: $PR_REVIEW ║
# line 737:  /pr-review <PR_URL> PROJ-123  →  /pr-review <PR_URL> PROJ-123   # optional: only where the repository provides /pr-review
# line 807 last cell:  see `pr-review` skill  →  optional — not shipped by `parrot sdd install`
```
**Why**: in a foreign repository `claude -p "/pr-review …"` runs a command that does not exist. The stage must skip
cleanly and say why.

### `.agents/agents/sdd-autopilot/agent.md` (MODIFY)
The same four edits at lines 455-458, 471, 742 and 813. The guard file is `.agent/workflows/pr-review.md`, and the call
stays `agy --dangerously-skip-permissions -p "/pr-review $PR_URL $JIRA_KEY --auto-draft" \`.
**Why**: agy slash commands are `.agent/workflows/<name>.md`. `test_agy_agents.py` forbids any `claude -p`.

### `.claude/commands/sdd-tojira.md` and `.agent/workflows/sdd-tojira.md` (MODIFY)
```markdown
<!-- line 420 in both, occurrences 1 each -->
- `/pr-review` (optional; `parrot sdd install` does not ship it) to auto-detect the Jira key from the spec
```

### `packages/ai-parrot/src/parrot/sdd/audit.py` (MODIFY)
```python
# INSERT above `UNSHIPPED_COMMAND_RE = re.compile(` (verified: audit.py:139, occurrences 1):
#: Non-`sdd-*` slash commands `parrot sdd install` itself ships on every host (FEAT-795: `/remove-worktree`).
SHIPPED_COMMANDS: tuple[str, ...] = ("remove-worktree",)
# and in the regex join, use HOST_COMMANDS + SHIPPED_COMMANDS:
#   "|".join(map(re.escape, HOST_COMMANDS + SHIPPED_COMMANDS))
```

### `packages/ai-parrot/tests/sdd/test_audit.py` (MODIFY)
Delete line 93 (the `/remove-worktree` positive row). Insert
``("reap it with `/remove-worktree` for the branch", "unshipped-command"),`` after line 120 (the skip list's last row).
Line 94 (`/pr-review`) stays positive.

### `packages/ai-parrot/tests/sdd/test_optional_command_refs.py` (CREATE)
```python
"""FEAT-992 M4: shipped assets never run a slash command a foreign repository lacks."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

_ASSETS = Path(__file__).resolve().parents[2] / "src/parrot/sdd/_assets"
_AUTOPILOTS = {
    "claude/agents/sdd-autopilot.md": ".claude/commands/{}.md",
    "agents/agents/sdd-autopilot/agent.md": ".agent/workflows/{}.md",
}
_TOJIRA = ("claude/commands/sdd-tojira.md", "agent/workflows/sdd-tojira.md")


def _targets() -> set[str]:
    return {e["target"] for e in json.loads((_ASSETS / "manifest.json").read_text(encoding="utf-8"))["assets"]}


@pytest.mark.parametrize("source", sorted(_AUTOPILOTS))
def test_autopilot_slash_calls_are_shipped_or_guarded(source: str) -> None:
    # FILL IN: for every line i matching r'-p "/([a-z][a-z0-9-]*)', with path = _AUTOPILOTS[source].format(cmd):
    #   pass if path in _targets(), else require f"-f {path}" in "\n".join(lines[max(0, i - 4) : i]).
    #   Also assert at least one such call exists (pr-review), so the test cannot pass vacuously.
    ...


@pytest.mark.parametrize("source", sorted(_AUTOPILOTS))
def test_autopilot_reports_pr_review_status(source: str) -> None:
    # FILL IN: assert "Jira review: $PR_REVIEW" in the text and the old `$([ -n "$JIRA_KEY" ]` form is gone.
    ...


@pytest.mark.parametrize("source", _TOJIRA)
def test_tojira_calls_pr_review_optional(source: str) -> None:
    text = (_ASSETS / source).read_text(encoding="utf-8")
    assert "`/pr-review` (optional; `parrot sdd install` does not ship it)" in text
```
**Why**: the packaged copies are what foreign repositories receive. Reading them also proves `--write` ran.

### FILL IN checklist
- [ ] The two autopilot test bodies above (non-vacuous).
- [ ] `git status` shows only the eleven listed files.

---

## Acceptance Criteria

- [ ] Both shipped autopilots run `/pr-review` only behind the `-f` guard, and report `$PR_REVIEW` (spec AC6).
- [ ] Both `/sdd-tojira` twins call `/pr-review` optional (spec AC7).
- [ ] `scan_text` reports no `unshipped-command` for `/remove-worktree`, and still reports `/pr-review` (spec AC8).
- [ ] `python scripts/sdd/check_asset_sync.py --check` exits 0, and `manifest.json` is unchanged (spec AC9).

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_optional_command_refs.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_audit.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_agy_agents.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`
- `pytest tests/sdd_scripts/test_command_contracts.py -q`

---

## Test Specification

See the blueprint test module.

---

## Agent Instructions

1. Host session only, inside the FEAT-992 feature worktree, never on `dev`.
2. Mark the task `in-progress` in `sdd/tasks/index/sdd-test-installer-fixes.json`.
3. Follow the blueprint. Run the Validation Commands with `PYTHONPATH` set to the worktree's `packages/*/src`, and
   commit only the listed files: `feat(sdd-test-installer-fixes): TASK-6248 — optional /pr-review, shipped /remove-worktree`.
4. Close with the worktree-safe close script and fill in the Completion Note.

---

## Completion Note

**Completed by**: host session `/sdd-fix issue:0faa53a0bf7b` (`agent:sdd-fix:895676cf`), applied before the worker
launch because `.claude/agents/` is on the native worker's write-deny list.
**Date**: 2026-12-08
**Notes**: Code commit `7fbec78271`. Both autopilots guard Stage 5 with `-f .claude/commands/pr-review.md` /
`-f .agent/workflows/pr-review.md`, record `$PR_REVIEW` (no Jira key / not installed / ✅) and print it in Stage 6;
`JIRA_KEY` keeps its value for the later Jira-comment block. The manual `/pr-review` line and the Files-table row are
marked optional. Both `/sdd-tojira` twins call `/pr-review` optional. `parrot.sdd.audit` gained
`SHIPPED_COMMANDS = ("remove-worktree",)`; the regex join was split over lines to stay within 120 columns.
`check_asset_sync.py --write` rewrote exactly the four packaged copies; `manifest.json` unchanged; `--check` exits 0.
Validation: 148 passed (`test_optional_command_refs.py`, `test_audit.py`, `test_agy_agents.py`,
`test_check_asset_sync.py`, `test_command_contracts.py`) plus 12 passed (`test_no_repo_script_refs.py`,
`test_installer.py::test_agents_dispatched_by_packaged_autopilot_are_installed`); ruff and black clean. The
guard test fails against the `origin/dev` text (checked), so it is not vacuous. Added
`test_pr_review_is_not_shipped`, which pins the premise of the guards.

**Deviations from spec**: none.
