# TASK-6243: agy `/sdd-brief` and `/sdd-fix` launch delegated workers with `--host google`

**Feature**: FEAT-991 — Antigravity twins finish a delegated fix
**Spec**: `sdd/specs/fixgroup-74bab832a88c.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Discovered-from**: `issue:95aadeff7ce0`
**Assigned-to**: unassigned

---

## Context

Spec §2 decision D2, §3 Module 2, AC3/AC4/AC5. Step 12 of the agy `/sdd-brief` twin says "launch the worker
yourself, detached" but then shows a manual `Open <wt> in agy and ask: …` note, while the next sentence expects a
tmux session. The agy `/sdd-fix` twin runs `parrot sdd launch worker … --tmux --detach` without `--host`, so from an
agy session it starts a Claude worker. `parrot sdd launch worker` already accepts `--host google` with
`--tmux --detach` (`packages/ai-parrot/src/parrot/sdd/launch_cli.py`), and it is the supported unattended agy
worker. Each agy launch therefore becomes `parrot sdd launch worker <KEY> --host google --tmux --detach`.

---

## Scope

- `.agent/workflows/sdd-brief.md`: the step 12 fence becomes a `bash` command with `--host google`, and the Output
  line names the same command.
- `.agent/workflows/sdd-fix.md`: insert `--host google ` before `--tmux --detach` at its three launch sites.
- Regenerate both packaged copies (`check_asset_sync.py --write`).
- Update the parity tests that pin both twins.

**NOT in scope**: the Claude and Codex twins (`.claude/commands/*`, `.agents/skills/*`), which stay unchanged.
Also out of scope: `/sdd-done` (TASK-6242), the wiki page (TASK-6244), and any launcher code.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.agent/workflows/sdd-brief.md` | MODIFY | step 12 fence + Output line → `--host google` launch |
| `.agent/workflows/sdd-fix.md` | MODIFY | three launch sites gain `--host google` |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md` | MODIFY | regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md` | MODIFY | regenerated |
| `tests/sdd_scripts/test_sdd_brief_twin_contract.py` | MODIFY | new replacement targets in `test_agy_preserves_full_procedure_with_native_handoff` |
| `tests/sdd/test_ledger_workflow_twins.py` | MODIFY | `TestFixTwins`: normalise the agy host adaptation; per-host launch tokens |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import re                  # tests/sdd/test_ledger_workflow_twins.py:12 (already imported)
from pathlib import Path   # both test files already import it
```

### Existing Signatures to Use
| File | Anchor | Line | Count |
|---|---|---|---|
| `.agent/workflows/sdd-brief.md` | ```` ```text ```` / `Open <wt> in agy and ask: Use the sdd-worker subagent to implement <KEY>.` / ```` ``` ```` | 185-187 | 1 |
| `.agent/workflows/sdd-brief.md` | ``  open `<wt>` in agy and ask the `sdd-worker` subagent to implement `<KEY>`, or manual implementation with `--inline` —`` | 208 | 1 |
| `.claude/commands/sdd-brief.md` | `parrot sdd launch worker <KEY> --tmux --detach` (fenced at 182, Output at 204) | 182, 204 | 2 |
| `.agent/workflows/sdd-fix.md` | `parrot sdd launch worker <issue-short-id> --tmux --detach` | 95 | 1 |
| `.agent/workflows/sdd-fix.md` | `parrot sdd launch worker FEAT-<NNN> --tmux --detach` | 119 | 1 |
| `.agent/workflows/sdd-fix.md` | `parrot sdd launch worker … --tmux --detach` | 143 | 1 |
| `.agent/workflows/sdd-fix.md` | ` --tmux --detach` (all sites) | 95, 119, 143 | 3 |
| `tests/sdd_scripts/test_sdd_brief_twin_contract.py` | `def test_agy_preserves_full_procedure_with_native_handoff() -> None:` | 39-52 | 1 |
| `tests/sdd/test_ledger_workflow_twins.py` | `body = content.split("\n", 1)[1].replace("$sdd-", "/sdd-").strip()` | 227 | 1 |
| `tests/sdd/test_ledger_workflow_twins.py` | `"parrot sdd launch worker <issue-short-id> --tmux --detach",` | 238 | 1 |
| `tests/sdd/test_ledger_workflow_twins.py` | `"parrot sdd launch worker FEAT-<NNN> --tmux --detach",` | 239 | 1 |

```python
# tests/sdd/test_ledger_workflow_twins.py
class TestFixTwins:                                   # L210
    CLAUDE = ".claude/commands/sdd-fix.md"
    ANTIGRAVITY = ".agent/workflows/sdd-fix.md"
    CODEX = ".agents/skills/sdd-fix/SKILL.md"
    ALL = (CLAUDE, ANTIGRAVITY, CODEX)
    def test_complete_procedure_is_identical_across_hosts(self) -> None: ...   # L218-231
    def test_all_twins_delegate_to_a_detached_worker(self): ...               # L233-249
```

`parrot sdd launch worker FEATURE [--tmux] [--detach] [--host claude|google]`: `--detach` requires `--tmux`.
`--host` defaults to `claude` (env `PARROT_SDD_HOST`), and `--host google` with `--tmux` starts the agy worker in
the tmux session (`feature_launcher._launch`).

### Does NOT Exist
- ~~`PARROT_SDD_HOST` exported automatically in agy sessions~~: nothing sets it, which is why the text spells out `--host google`.
- ~~a separate agy procedure for `/sdd-brief` step 12~~: the agy twin is the Claude text plus the two replacements.
- ~~`--host` on `parrot sdd launch workers --json`~~: that slot query has no host and stays unchanged.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": ".agent/workflows/sdd-brief.md", "action": "MODIFY"},
    {"path": ".agent/workflows/sdd-fix.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md", "action": "MODIFY"},
    {"path": "tests/sdd_scripts/test_sdd_brief_twin_contract.py", "action": "MODIFY"},
    {"path": "tests/sdd/test_ledger_workflow_twins.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Pattern to Follow
The agy `/sdd-brief` twin stays "agy frontmatter + Claude text with a declared replacement list". Only the
replacement targets change. The agy `/sdd-fix` keeps the body identical to its siblings, plus one declared host
adaptation that the identity test normalises.

### Key Constraints
- Keep the ```` ```bash ```` fence in agy step 12: it is a command again, not a manual `text` note.
- Leave the rest of step 12 alone ("print the tmux session it names", the no-`tmux` fallback, `launch pending`).
  It is right once the command launches.
- Exactly five text edits in the two twins. No other wording changes.
- Then `python scripts/sdd/check_asset_sync.py --write`. It rewrites only the two agy copies.
- Run tests with `PYTHONPATH` set to every `packages/*/src` of the worktree.

---

## Implementation Blueprint

### Steps (in order)
1. Edit the agy `/sdd-brief` (two sites), because AC3 requires the twin to equal the Claude text with the two
   `--host google` replacements.
2. Edit the agy `/sdd-fix` (three sites), because AC4 requires every delegated agy launch to start an agy worker.
3. Update the two tests, because they pin the twins' exact text.
4. Run `check_asset_sync.py --write`, then the Validation Commands, and commit only the six listed files.

### `.agent/workflows/sdd-brief.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c 'Open <wt> in agy and ask: Use the sdd-worker subagent to implement <KEY>.' .agent/workflows/sdd-brief.md)
     REPLACE lines 185-187 (verified: .agent/workflows/sdd-brief.md:185-187):
       ```text
       Open <wt> in agy and ask: Use the sdd-worker subagent to implement <KEY>.
       ```
     WITH: -->
```bash
parrot sdd launch worker <KEY> --host google --tmux --detach
```

<!-- occurrences: 1 (verified: grep -c 'open `<wt>` in agy and ask the `sdd-worker` subagent to implement `<KEY>`,' .agent/workflows/sdd-brief.md)
     line 208: REPLACE the fragment
       open `<wt>` in agy and ask the `sdd-worker` subagent to implement `<KEY>`,
     WITH
       `parrot sdd launch worker <KEY> --host google --tmux --detach`,
     (keep the two leading spaces and the rest of the line: " or manual implementation with `--inline` —") -->
```
**Why**: the Claude twin's step 12 runs `parrot sdd launch worker <KEY> --tmux --detach` (lines 182 and 204). The
agy twin now runs the agy equivalent, so its "print the tmux session" sentence describes what really happens.

### `.agent/workflows/sdd-fix.md` (MODIFY)
```markdown
<!-- occurrences: 3 (verified: grep -c ' --tmux --detach' .agent/workflows/sdd-fix.md) — each site is unique:
     line 95:  `parrot sdd launch worker <issue-short-id> --tmux --detach` → `parrot sdd launch worker <issue-short-id> --host google --tmux --detach`
     line 119: `parrot sdd launch worker FEAT-<NNN> --tmux --detach`       → `parrot sdd launch worker FEAT-<NNN> --host google --tmux --detach`
     line 143: `parrot sdd launch worker … --tmux --detach`               → `parrot sdd launch worker … --host google --tmux --detach` -->
```
**Why**: without `--host`, the launch from an agy session starts a Claude worker (default host). The other lines
of the body must stay identical to the Claude and Codex twins.

### `tests/sdd_scripts/test_sdd_brief_twin_contract.py` (MODIFY)
```python
# REPLACE lines 39-52 (verified: tests/sdd_scripts/test_sdd_brief_twin_contract.py:39) with:
def test_agy_preserves_full_procedure_with_native_handoff() -> None:
    """Only metadata and the two launch commands (``--host google``, FEAT-991) differ for agy."""
    original = _CLAUDE.read_text(encoding="utf-8")
    expected = original.replace(
        "```bash\nparrot sdd launch worker <KEY> --tmux --detach\n```",
        "```bash\nparrot sdd launch worker <KEY> --host google --tmux --detach\n```",
    ).replace(
        "`parrot sdd launch worker <KEY> --tmux --detach`,",
        "`parrot sdd launch worker <KEY> --host google --tmux --detach`,",
    )
    assert expected != original
    agy = _AGY.read_text(encoding="utf-8")
    assert agy.startswith("---\ndescription:")
    assert agy.split("---\n", 2)[2].lstrip("\n") == expected
    assert "claude --agent" not in agy
    assert "Open <wt> in agy" not in agy
    assert "parrot sdd launch worker <KEY> --host google --tmux --detach" in agy
```
**Why**: the same derivation as before, with the new agy targets. `expected != original` proves that both source
strings still exist in the Claude text.

### `tests/sdd/test_ledger_workflow_twins.py` (MODIFY)
```python
# test_complete_procedure_is_identical_across_hosts — lines 225-227 (verified: tests/sdd/test_ledger_workflow_twins.py:227, occurrences 1)
# REPLACE the comment + `body = …` line with:
            # Host adaptations are limited to the title, the skill invocation prefix, the shared-skill
            # "Full procedure and host adaptations" header (FEAT-847) that links the host contracts, and the
            # agy worker host (`--host google` on `parrot sdd launch worker`, FEAT-991).
            body = (
                content.split("\n", 1)[1]
                .replace("$sdd-", "/sdd-")
                .replace(" --host google --tmux --detach", " --tmux --detach")
                .strip()
            )

# test_all_twins_delegate_to_a_detached_worker — lines 233-249 (verified: :238 and :239, occurrences 1 each)
# REPLACE the method with:
    def test_all_twins_delegate_to_a_detached_worker(self):
        """FEAT-965: delegated groups launch a detached worker and hand the claim off (agy: --host google, FEAT-991)."""
        for path in self.ALL:
            content = read_workflow_file(path)
            host = " --host google" if path == self.ANTIGRAVITY else ""
            for token in (
                f"parrot sdd launch worker <issue-short-id>{host} --tmux --detach",
                f"parrot sdd launch worker FEAT-<NNN>{host} --tmux --detach",
                "parrot sdd launch workers --json",
                "not started (worker cap)",
                "--inline",
                'group.execution == "inline"',
                "handed off to",
                "launch pending",
                "claim_actor",
                'planner_version == "2"',
            ):
                assert token in content, f"{path}: {token}"
            assert 'planner_version == "1"' not in content, path
            if host:
                assert "launch worker <issue-short-id> --tmux" not in content, path
                assert "launch worker FEAT-<NNN> --tmux" not in content, path
```
**Why**: the identity test keeps the three bodies equal apart from declared adaptations. The token test requires
the agy twin to start an agy worker and to leave no host-less launch behind.

### FILL IN checklist
- [ ] Five twin edits exactly as listed; no other text changes.
- [ ] Both assets regenerated; `git status` shows only the six listed files.

---

## Acceptance Criteria

- [ ] The agy `/sdd-brief` equals the Claude text with the two `--host google` replacements, and contains no
      `Open <wt> in agy` (spec AC3).
- [ ] The three delegated launches in the agy `/sdd-fix` carry `--host google --tmux --detach`, and its body is
      otherwise identical to Claude/Codex under `TestFixTwins` (spec AC4).
- [ ] `python scripts/sdd/check_asset_sync.py --check` exits 0 (spec AC5).
- [ ] No `.claude/commands/*` or `.agents/skills/*` file changed (spec AC7).

---

## Validation Commands

- `pytest tests/sdd_scripts/test_sdd_brief_twin_contract.py -q`
- `pytest tests/sdd/test_ledger_workflow_twins.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py packages/ai-parrot/tests/sdd/test_no_repo_script_refs.py -q`

---

## Test Specification

See the two test blocks in the blueprint. Both are complete as written.

---

## Agent Instructions

1. Work inside the FEAT-991 feature worktree, never on `dev`.
2. Mark the task `in-progress` in `sdd/tasks/index/fixgroup-74bab832a88c.json`.
3. Follow the blueprint, run the Validation Commands with `PYTHONPATH` set to the worktree's `packages/*/src`, and
   commit only the six listed files: `feat(fixgroup-74bab832a88c): TASK-6243 — agy twins launch workers with --host google`.
4. Close with the worktree-safe close script and fill in the Completion Note.

---

## Completion Note

**Completed by**: sdd-worker (execution c3d6e889-67aa-48f5-8fff-b5a1edac3b77)
**Date**: 2026-12-08
**Notes**: Implementation `590a868ea39f99340b41327dbeb8caf9cd01523a`. Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 120.9s · Tokens: 590044/4023. Review `coder-review:3a478aa5acf029538820ea7c`: no corrections; merge-tier validation passed (41 + 167 tests).
Closed with `close_task.sh`: `parrot sdd task finalize` refused because the review was recorded after a later commit.

**Deviations from spec**: none
