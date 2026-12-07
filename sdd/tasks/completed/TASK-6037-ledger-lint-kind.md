# TASK-6037: Add the `lint` ledger issue kind

**Feature**: FEAT-965 — /sdd-brief and /sdd-fix build through sdd-worker + sdd-coder seats
**Spec**: `sdd/specs/sdd-brief-worker-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 1 (`ledger-lint-kind`), Goal G7. A linter-autofixable finding needs its own ledger kind so
the fix planner (TASK-6038) can route it inline instead of delegating a worker. The kind vocabulary is a
`Literal` in `events.py`; the CLI `--kind` choices and two MCP input-field descriptions spell it out by hand,
and the golden MCP manifests freeze the resulting schema.

---

## Scope

**Ladder**: R6 · reuses `IssueKind` (`events.py:22`), the four `click.Choice` lists (`cli.py:3369`, `:3420`, `:3448`, `:3636`), the two field descriptions (`operations.py:31`, `:43`) · est. ~10 LOC

- Add `"lint"` as the LAST value of `IssueKind`.
- Add `"lint"` as the last choice of the four `--kind` `click.Choice` lists in `wikitoolkit ledger` (`open`, `ready`, `list`, `plan-fix`).
- Append `|lint` to the two `kind` field descriptions in `ledger/operations.py`.
- Regenerate the four golden MCP manifests with `UPDATE_GOLDEN=1` and confirm the diff only adds `lint`.
- Update the existing enum assertion in `tests/knowledge/wiki/test_ledger_tools.py` and add `test_ledger_open_accepts_lint_kind`.

**NOT in scope**: planner lane/execution rules (TASK-6038); the `sdd-worker` prompt's `--kind` list (TASK-6042);
`parrot.knowledge.lint.routing` (wiki-lint findings keep filing `bug`/`tech_debt` — a different "lint").

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` | MODIFY | `IssueKind` gains `"lint"` |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | four `--kind` choice lists gain `"lint"` |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py` | MODIFY | two field descriptions gain `lint` |
| `packages/ai-parrot/tests/knowledge/wiki/golden/mcp_manifests/glossary_present.json` | MODIFY | regenerated |
| `packages/ai-parrot/tests/knowledge/wiki/golden/mcp_manifests/ledger.json` | MODIFY | regenerated |
| `packages/ai-parrot/tests/knowledge/wiki/golden/mcp_manifests/schema_absent.json` | MODIFY | regenerated |
| `packages/ai-parrot/tests/knowledge/wiki/golden/mcp_manifests/schema_present.json` | MODIFY | regenerated |
| `tests/knowledge/wiki/test_ledger_tools.py` | MODIFY | enum assertion + `test_ledger_open_accepts_lint_kind` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.ledger.events import IssueKind          # verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:22
from parrot.knowledge.wiki.tools import LedgerOpenInput            # verified: tests/knowledge/wiki/test_ledger_tools.py:153 (re-export)
from parrot.knowledge.wiki.cli import ledger                       # verified: tests/knowledge/wiki/test_cli_plan_fix.py:13
from click.testing import CliRunner                                # verified: tests/knowledge/wiki/test_cli_plan_fix.py:11
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:22
IssueKind = Literal["bug", "tech_debt", "feature_gap", "vulnerability"]

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py
class LedgerOpenInput(BaseModel):                                                     # line 27
    kind: IssueKind = Field(default="bug", description="Issue kind: bug|tech_debt|feature_gap|vulnerability")  # line 31
class LedgerReadyInput(BaseModel):                                                    # line 41
    kind: IssueKind | None = Field(
        default=None, description="Filter by issue kind: bug|tech_debt|feature_gap|vulnerability"            # line 43
    )

# packages/ai-parrot/src/parrot/knowledge/wiki/cli.py
@click.option("--kind", type=click.Choice(["bug", "tech_debt", "feature_gap", "vulnerability"]), default="bug")   # line 3369 (ledger open)
@click.option("--kind", type=click.Choice(["bug", "tech_debt", "feature_gap", "vulnerability"]), default=None)    # lines 3420, 3448, 3636

# packages/ai-parrot/tests/knowledge/wiki/test_mcp_manifest_golden.py:137
#   if os.environ.get("UPDATE_GOLDEN") == "1": ... golden_path.write_text(...)   — the regeneration switch

# tests/knowledge/wiki/test_ledger_tools.py:156
#   assert props["kind"]["enum"] == ["bug", "tech_debt", "feature_gap", "vulnerability"]
```

### Does NOT Exist
- ~~an issue kind `lint`~~ — not yet; this task adds it
- ~~a shared `KIND_CHOICES` constant in `cli.py`~~ — each option spells its own list; do not introduce one (R6: change the existing sites only)
- ~~a script to regenerate the golden manifests~~ — the test itself writes them under `UPDATE_GOLDEN=1`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/cli.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/golden/mcp_manifests/glossary_present.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/golden/mcp_manifests/ledger.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/golden/mcp_manifests/schema_absent.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/golden/mcp_manifests/schema_present.json", "action": "MODIFY"},
    {"path": "tests/knowledge/wiki/test_ledger_tools.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py#IssueKind",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py#LedgerOpenInput",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py#LedgerReadyInput"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Append `lint` LAST everywhere so existing enum order (and golden diffs) change minimally.
- Never hand-edit a golden manifest; regenerate, then read the diff: only `"lint"` additions are allowed.
- In a worktree, run pytest with `PYTHONPATH=packages/ai-parrot/src` (the shared venv is editable-installed against the main checkout).

---

## Implementation Blueprint

### Steps (in order)
1. Edit `IssueKind` — *why*: every schema, validator and planner filter derives from this `Literal`.
2. Edit the four `click.Choice` lists and the two descriptions — *why*: they are hand-spelled copies of the vocabulary.
3. Run `UPDATE_GOLDEN=1 PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/knowledge/wiki/test_mcp_manifest_golden.py -q`, then `git diff --stat` the golden dir — *why*: the MCP schema embeds the enum; the diff must touch only these four files and only add `lint`.
4. Update the test enum assertion and add the new test — *why*: AC1.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'IssueKind = Literal\["bug", "tech_debt", "feature_gap", "vulnerability"\]' events.py)
# REPLACE line 22 with:
IssueKind = Literal["bug", "tech_debt", "feature_gap", "vulnerability", "lint"]
```
**Why**: G7 — `lint` means "a finding the repository's configured linter fixes by itself (for example `ruff check --fix`)".

### `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` (MODIFY)
```python
# occurrences: 4 (verified: grep -c 'click.Choice(\["bug", "tech_debt", "feature_gap", "vulnerability"\])' cli.py)
# ALL FOUR are changed (lines 3369, 3420, 3448, 3636) — replace the list literal in each with:
click.Choice(["bug", "tech_debt", "feature_gap", "vulnerability", "lint"])
```
**Why**: the anchor is intentionally replaced at every occurrence; keep each option's own `default=`.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/operations.py` (MODIFY)
```python
# occurrences: 2 (verified: grep -c 'bug|tech_debt|feature_gap|vulnerability' operations.py)
# BOTH are changed (lines 31 and 43): "bug|tech_debt|feature_gap|vulnerability" -> "bug|tech_debt|feature_gap|vulnerability|lint"
```

### `tests/knowledge/wiki/test_ledger_tools.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'assert props\["kind"\]\["enum"\] == \["bug", "tech_debt", "feature_gap", "vulnerability"\]' test_ledger_tools.py)
# REPLACE line 156 with:
        assert props["kind"]["enum"] == ["bug", "tech_debt", "feature_gap", "vulnerability", "lint"]

# APPEND (module level, end of file before any `if __name__` block):
def test_ledger_open_accepts_lint_kind() -> None:
    """AC1: the MCP input model and the CLI both accept the `lint` kind."""
    from click.testing import CliRunner

    from parrot.knowledge.wiki.cli import ledger
    from parrot.knowledge.wiki.tools import LedgerOpenInput

    model = LedgerOpenInput(title="t", body="b", kind="lint", discovered_from="task:TASK-1")
    assert model.kind == "lint"
    for verb in ("open", "ready", "list", "plan-fix"):
        result = CliRunner().invoke(ledger, [verb, "--help"])
        assert result.exit_code == 0, result.output
        # FILL IN: assert "lint" appears in this verb's --kind choices in result.output — bounded by AC1
```

### FILL IN checklist
- [ ] `test_ledger_open_accepts_lint_kind` — the help-output assertion (click renders choices as `[bug|tech_debt|...|lint]`); bounded by AC1.

---

## Acceptance Criteria

- [ ] `wikitoolkit ledger open --kind lint …` is accepted; `ready`, `list`, `plan-fix` accept `--kind lint` (spec AC1).
- [ ] MCP `ledger_open` / `ledger_ready` schemas list `lint`; the four goldens match.
- [ ] `ruff check` clean on the three modified source files.

---

## Validation Commands

- `pytest tests/knowledge/wiki/test_ledger_tools.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_mcp_manifest_golden.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_groups.py -q`

---

## Test Specification

See the blueprint block for `tests/knowledge/wiki/test_ledger_tools.py`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug sdd-brief-worker-coder --feature-id FEAT-965`), never on `dev`.
2. Read spec §3 Module 1; verify every Codebase Contract entry before editing.
3. Set this task `in-progress` in `sdd/tasks/index/sdd-brief-worker-coder.json` and commit only that file.
4. Implement from the blueprint; run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
5. Commit only the files listed above; close with `parrot sdd task close TASK-6037 sdd-brief-worker-coder verified` (from a worktree, `close_task.sh` with absolute paths if the CLI resolves to the main checkout); fill in the Completion Note.

---

## Completion Note

Delivered by seat gpt-5.6-terra (codex `gpt-5.6-terra`), 1 attempt, 214s; merged as 58526a812f. No reviewer
corrections. Review: `coder-review:5aee06ae73e59f54a79cf37a`.

Task validation commands run by the orchestrator: 24, 23 and 6 passed; `ruff check` clean.

Merge-tier validation was **red**, not green: `tests/sdd/test_launch_worker.py::test_legacy_mode_uses_bubblewrap_hook_and_ignores_domains`
failed (1 failed, 239 passed in that group; other groups passed). The failure is environmental: the sandbox cannot
provide a launcher state root (read-only `~/.local/state`; a `$TMPDIR` override is refused as session-writable). The
test and `parrot/sdd/` sources are identical to `origin/dev`. Filed as `issue:2baf30373588`. Because there is no green
engine validation receipt, the task was closed with `close_task.sh` instead of `parrot sdd task finalize`.
