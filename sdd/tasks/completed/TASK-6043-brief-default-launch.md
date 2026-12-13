# TASK-6043: /sdd-brief launches the worker by default (`--inline` opts out)

**Feature**: FEAT-965 — /sdd-brief and /sdd-fix build through sdd-worker + sdd-coder seats
**Spec**: `sdd/specs/sdd-brief-worker-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6039
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 7 (`brief-default-launch`), Goals G1/G3/G8, AC10. Step 12 of `/sdd-brief` today only *offers*
`parrot sdd launch worker <KEY>`. After this task the session launches the worker itself, detached in tmux,
and ends. A ledger-sourced brief also records `ledger_issues` / `claim_actor` (fields from TASK-6039) and passes
the issue's severity and kind to `write-index` so the review profile can be computed.

**Host-applied task.** `.claude/commands/` and `.agents/skills/` cannot be written by worker seats. Implement
from a host session inside the feature worktree.

---

## Scope

**Ladder**: R6 · reuses `/sdd-brief` step 12 (`.claude/commands/sdd-brief.md:172`) and `parrot sdd launch worker` (`launch_cli.py:31`) · prompt text only

- Usage + §1: accept `--inline`.
- §10: for a ledger source write `ledger_issues: [<id>]` and `claim_actor: agent:sdd-brief`; pass `--max-severity <severity>` and `--kind <kind>` of the issue to `parrot sdd brief write-index` (omit both for non-ledger sources).
- §12: launch `parrot sdd launch worker <KEY> --tmux --detach` unless `--inline`; failure handling per G8.
- Output: next-step line reflects the launch.
- Keep host adaptations: the Antigravity twin stays "Claude body with the two launch examples replaced"; the Codex skill keeps its own hand-off sentence.
- Update the twin contract test's replacement strings; add command contract assertions.

**NOT in scope**: `/sdd-fix` (TASK-6044); `/sdd-done` (TASK-6045); any Python.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/commands/sdd-brief.md` | MODIFY | usage, §1, §10, §12, Output |
| `.agent/workflows/sdd-brief.md` | MODIFY | rebuilt: its frontmatter + the Claude body with the two launch replacements |
| `.agents/skills/sdd-brief/SKILL.md` | MODIFY | invocation line + step 12 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md` | MODIFY | regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md` | MODIFY | regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md` | MODIFY | regenerated |
| `tests/sdd_scripts/test_sdd_brief_twin_contract.py` | MODIFY | new replacement source strings |
| `tests/sdd_scripts/test_sdd_brief_command_contract.py` | MODIFY | default-launch / `--inline` assertions |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from pathlib import Path   # stdlib — contract tests read the twins as text
```

### Existing Signatures to Use
| File | Anchor | Line | Count |
|---|---|---|---|
| `.claude/commands/sdd-brief.md` | `/sdd-brief <source> [--base-branch <branch>] [--no-interview] [--split] [--research full\|light]` (usage) | 10 | 1 |
| `.claude/commands/sdd-brief.md` | `### 10. Write the Brief Artifacts Inside the Worktree` | 140 | 1 |
| `.claude/commands/sdd-brief.md` | `### 12. Hand Off` | 172 | 1 |
| `.claude/commands/sdd-brief.md` | ```` ```bash\nparrot sdd launch worker <KEY>            # add --tmux [--detach] to run unattended\n``` ```` | 177-179 | 1 |
| `.claude/commands/sdd-brief.md` | `` - Next step: `parrot sdd launch worker <KEY>`, `` (Output) | 192 | 1 |
| `.agent/workflows/sdd-brief.md` | `### 12. Hand Off` | 176 | 1 |
| `.agents/skills/sdd-brief/SKILL.md` | ``Codex invocation: `$sdd-brief <source> [--base-branch <branch>] [--no-interview] [--split] [--research full|light]`.`` | 16 | 1 |
| `.agents/skills/sdd-brief/SKILL.md` | `12. **Hand off**:` | 43 | 1 |

Pinned by tests (keep or update together):
- `tests/sdd_scripts/test_sdd_brief_twin_contract.py:39-52` — the Antigravity twin must equal the Claude body after replacing the ```` ```bash … launch worker <KEY> … ``` ```` block with ```` ```text\nOpen <wt> in agy and ask: Use the sdd-worker subagent to implement <KEY>.\n``` ```` and the Output fragment `` `parrot sdd launch worker <KEY>`, `` with ``open `<wt>` in agy and ask the `sdd-worker` subagent to implement `<KEY>`,``.
- `tests/sdd_scripts/test_sdd_brief_twin_contract.py:55-60` — Codex skill keeps `Use the sdd-worker agent to implement <KEY>.` and `$sdd-done <KEY>`, never `claude --agent`.
- `tests/sdd_scripts/test_sdd_brief_twin_contract.py:11-16` — shared tokens (`--brief-key`, `parrot sdd worktree ensure`, the ledger refusal sentence, `path:line`).
- `tests/sdd_scripts/test_command_contracts.py` — no hand-rolled worktree, no inline Python in shipped commands.

`parrot sdd launch worker`: `--detach` requires `--tmux`; an existing session for the same key is attached/reported, never duplicated (`feature_launcher.py:941-958`).

### Does NOT Exist
- ~~`--inline` on `/sdd-brief`~~ — added here
- ~~a `--tmux` default in the launcher~~ — the flags are passed explicitly
- ~~a separate Antigravity procedure for step 12~~ — the agy twin is derived from the Claude body by two replacements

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
    {"path": "tests/sdd_scripts/test_sdd_brief_twin_contract.py", "action": "MODIFY"},
    {"path": "tests/sdd_scripts/test_sdd_brief_command_contract.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Failure handling (G8): no `tmux` on PATH ⇒ say so and fall back to the `--inline` hand-off; any other launch failure (sandbox preflight, refusal) ⇒ keep the brief and any ledger claim, print the exact command, report `launch pending`. Never retry in a loop; never start a second worker for the same KEY.
- Rebuild the Antigravity twin exactly: keep its frontmatter, a blank line, then the Claude body (without the Claude frontmatter) with the two replacements applied — byte-exact, as the test asserts.
- No inline Python in the shipped command (`test_command_contracts.py`).
- After editing: `python scripts/sdd/check_asset_sync.py --write`; `--check` exits 0.

---

## Implementation Blueprint

### Steps (in order)
1. Edit the Claude command (usage, §1, §10, §12, Output) — *why*: it is the canonical procedure.
2. Update the two replacement source strings in the twin test to the new Claude text — *why*: the test derives the agy twin from it.
3. Rebuild `.agent/workflows/sdd-brief.md` — *why*: byte-exact derivation.
4. Edit the Codex skill — *why*: it carries its own condensed step 12.
5. Asset sync; tests.

### `.claude/commands/sdd-brief.md` (MODIFY)
```markdown
<!-- usage line (10, occurrences 1): append ` [--inline]` before the closing backticks/fence of the usage block -->
<!-- §1 Parse Input: add one sentence: "`--inline` keeps the pre-FEAT-965 hand-off: step 12 launches nothing." -->

<!-- §10 (anchor `### 10. Write the Brief Artifacts Inside the Worktree`, occurrences 1) — add after the
     sentence that mentions `ledger_issue` in the frontmatter: -->
For a ledger source also write `ledger_issues: [<id>]` and `claim_actor: agent:sdd-brief` (the actor of the
step 4 claim). Pass the issue's severity and kind to the index writer —
`parrot sdd brief write-index <brief.md> --tasks <tasks.json> --worktree-root <wt> --max-severity <severity> --kind <kind>` —
so it records the worker's review profile; omit both flags for any other source.

<!-- §12 (anchor `### 12. Hand Off`, occurrences 1) — REPLACE the section body up to `## Output` with: -->
Report the worktree path, brief path and materialized task IDs. Unless `--inline` was given, launch the
worker yourself, detached:

```bash
parrot sdd launch worker <KEY> --tmux --detach
```

On success print the tmux session it names, `tmux attach -t <session>`, and `/sdd-done <KEY>` as the closing
step, then stop: the worker builds the brief. If `tmux` is not installed, say so and fall back to the
`--inline` hand-off. If the launch fails for any other reason, keep the brief and any ledger claim, print the
exact command above for the owner to run, and report `launch pending`. Never retry the launch in a loop and
never start a second worker for the same KEY. With `--inline`, launch nothing and offer manual
implementation or that same command.

<!-- FILL IN: keep the existing closing paragraph ("Finish by directing the owner to run `/sdd-done <KEY>` …
     the worktree must survive for implementation.") verbatim after the new text. -->

<!-- Output (line 192): REPLACE `- Next step: \`parrot sdd launch worker <KEY>\`,` and its continuation with: -->
- Next step: the worker's tmux session (or `parrot sdd launch worker <KEY> --tmux --detach` when the launch is
  pending, or manual implementation with `--inline`), then `/sdd-done <KEY>`
```

### `tests/sdd_scripts/test_sdd_brief_twin_contract.py` (MODIFY)
```python
# test_agy_preserves_full_procedure_with_native_handoff (lines 39-52):
# FILL IN: change the first .replace() source to "```bash\nparrot sdd launch worker <KEY> --tmux --detach\n```"
#          and the second source to the new Output fragment's launch text; keep both agy replacement targets verbatim.
```

### `.agent/workflows/sdd-brief.md` (MODIFY)
Rebuild: existing frontmatter, blank line, Claude body with the two replacements (as the test computes).

### `.agents/skills/sdd-brief/SKILL.md` (MODIFY)
```markdown
<!-- line 16: add ` [--inline]` to the Codex invocation. Line 43 — REPLACE step 12 with: -->
12. **Hand off**: report worktree, brief path, task IDs. Unless `--inline`, start the worker now: open `<wt>` in
Codex and ask: "Use the sdd-worker agent to implement <KEY>.", or (sandboxed Claude) run
`parrot sdd launch worker <KEY> --tmux --detach`; on a failed launch keep the brief and print that command.
With `--inline`, offer manual implementation. Finish with `$sdd-done <KEY>`. Do not launch the Claude CLI from the source procedure.
```

### `tests/sdd_scripts/test_sdd_brief_command_contract.py` (MODIFY)
```python
# APPEND:
def test_hand_off_launches_worker_by_default() -> None:
    """AC10: step 12 launches the detached worker unless --inline; failure keeps the brief."""
    # FILL IN: read .claude/commands/sdd-brief.md; assert "parrot sdd launch worker <KEY> --tmux --detach",
    #          "--inline", "launch pending" and "--max-severity" are present
```

### FILL IN checklist
- [ ] Preserve the existing closing paragraph of §12.
- [ ] Twin test replacement sources.
- [ ] New command-contract test.

---

## Acceptance Criteria

- [ ] `/sdd-brief` launches `parrot sdd launch worker <KEY> --tmux --detach` at step 12 unless `--inline`; a failed launch prints the exact line and keeps the brief (spec AC10).
- [ ] The Antigravity twin is byte-identical to the Claude body with the two replacements; the Codex skill keeps its hand-off.
- [ ] `python scripts/sdd/check_asset_sync.py --check` exits 0.

---

## Validation Commands

- `pytest tests/sdd_scripts/test_sdd_brief_command_contract.py -q`
- `pytest tests/sdd_scripts/test_sdd_brief_twin_contract.py -q`
- `pytest tests/sdd_scripts/test_command_contracts.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`

---

## Test Specification

See the blueprint test blocks.

---

## Agent Instructions

1. **Host session only**, inside the feature worktree; never on `dev`.
2. Confirm TASK-6039 is `done`.
3. Mark `in-progress`, edit, rebuild the agy twin, run `check_asset_sync.py --write`, run the Validation Commands, commit only the listed files, close with `parrot sdd task close TASK-6043 sdd-brief-worker-coder verified`, fill in the Completion Note.

---

## Completion Note

Done from a host session (2026-12-05), commit 508aca2e06. The two earlier coder attempts (see history: `.agents/` denied; f51e3b0d05 rejected) were not used.

- `/sdd-brief` accepts `--inline`; step 12 runs `parrot sdd launch worker <KEY> --tmux --detach` unless it is given. No tmux falls back to the inline hand-off; any other failure keeps the brief and claim and reports `launch pending`.
- Step 10 writes `ledger_issues` / `claim_actor` for a ledger source and passes `--max-severity` / `--kind` to `write-index`.
- The Output line was worded so the launch command is followed by a comma: the agy twin's second replacement target ends in a comma and had to stay verbatim.
- The Codex skill's step 10 also names the new frontmatter fields and flags (one sentence beyond the blueprint, so the condensed twin does not contradict the full procedure).
- Validation: 69 passed across the four listed test files; `check_asset_sync.py --check` exits 0.
