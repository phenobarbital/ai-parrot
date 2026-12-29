# TASK-6856: Plan template, shipped asset and scaffold round trip

**Feature**: FEAT-1092 — Plan lane for /sdd-brief (`--plan`)
**Spec**: `sdd/specs/sdd-brief-plan-lane.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6855
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 1 and the template half of Module 6. The plan is the only document of the lane: brief frontmatter plus the headings the task tools parse.

---

## Scope

**Ladder**: R7 · reuses the frontmatter of `sdd/templates/brief.md:1` and the task grammar of `sdd/templates/task.md:35` · est. 55 LOC

- Create `sdd/templates/plan.md`.
- Ship it: packaged copy, manifest, `asset_targets.json`, asset count.
- Add the template tests and the scaffold round trip.

**NOT in scope**: any change to `check_task_graph.py`, `close_task.py` or `write_brief_index`: they already accept the plan.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `sdd/templates/plan.md` | CREATE | the template |
| `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/plan.md` | CREATE | packaged copy, written by the sync script |
| `packages/ai-parrot/src/parrot/sdd/_assets/manifest.json` | MODIFY | one entry, written by the sync script |
| `packages/ai-parrot/tests/sdd/fixtures/asset_targets.json` | MODIFY | one line |
| `tests/sdd_scripts/test_check_asset_sync.py` | MODIFY | asset count 95 to 96 |
| `tests/sdd_scripts/test_brief_template_contract.py` | MODIFY | template tests |
| `tests/sdd_scripts/test_brief_scaffold_integration.py` | MODIFY | round trip |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.sdd.scripts.check_task_graph import check_graph, parse_declared_files  # verified: check_task_graph.py:591, :127
from parrot.flows.dev_loop.test_scope.contract import parse_validation_commands  # verified: test_scope/contract.py:84
from parrot.sdd.scripts import close_task  # verified: packages/ai-parrot/src/parrot/sdd/scripts/close_task.py:206 (main)
```

### Existing Signatures to Use

```python
def check_graph(index_path: Path, root: Path) -> GraphReport: ...      # check_task_graph.py:591
#   GraphReport.errors is a PROPERTY returning list[Finding]            # check_task_graph.py:113
def parse_declared_files(task_md: str) -> dict[str, bool]: ...         # check_task_graph.py:127
def parse_validation_commands(task_md: str) -> list[list[str]]: ...    # test_scope/contract.py:84
def main(argv: Sequence[str] | None = None) -> int: ...                # close_task.py:206, resolves the checkout from the cwd
def _emit_task_closed(start_dir, task_id, feature_slug, verification)  # close_task.py:103, patched out in the test
```

### Does NOT Exist

- `GraphReport.errors()`: it is a property, not a method
- `sdd/templates/plan.md`: this task creates it
- a `kind: plan` frontmatter value: `kind` stays `brief`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "sdd/templates/plan.md",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/plan.md",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/manifest.json",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/fixtures/asset_targets.json",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_check_asset_sync.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_brief_template_contract.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_brief_scaffold_integration.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Acceptance Criteria

- [ ] AC1: the template exists, is tracked, and has every key and heading of the spec.
- [ ] AC2: a filled plan is accepted as the only task file of an index with `validation_contract: required`.
- [ ] AC11: `check_asset_sync.py --check` passes and `asset_targets.json` lists the template.
- [ ] `ruff check` is clean on the changed Python files.
- [ ] No public symbol, file or dependency beyond the ones this task lists.

---

## Validation Commands

- `pytest tests/sdd_scripts/test_brief_template_contract.py -q`
- `pytest tests/sdd_scripts/test_brief_scaffold_integration.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_installer.py -q`

---

## Implementation Blueprint

The code below was applied to a baseline of `dev` at 78b7cd9769 and its tests passed there. Apply it as written unless an anchor has moved.

### Steps (in order)

1. Create the template and stage it with `git add -f` (`.gitignore:274` ignores `templates/`). *Why*: the sync script only packages tracked files.
2. Keep each heading alone on its line. *Why*: the parsers match `^## Files to Create / Modify\s*$`, so a trailing comment on the heading breaks them.
3. Add the `asset_targets.json` line and raise the asset count.
4. Run `python scripts/sdd/check_asset_sync.py --write`, then `--check`, and commit the `_assets/` copies this task lists. *Why*: `test_repo_assets_in_sync` compares the real tree, so a stale copy turns this task red.
5. Add the imports and the tests.

### `sdd/templates/plan.md` (CREATE)

```markdown
---
kind: brief
lane: plan
slug: <slug>
key: <key>
base_branch: <base_branch>
source:
  type: <source_type>
  ref: <source_ref>
  url: <source_url>
jira_issue_key: null
ledger_issue: null
ledger_issues: []
claim_actor: null
created: <created>
approved_at: null
approved_by: null
execution: null
---

# Plan: <Title>

**Status**: pending

<!-- FEAT-1092. One plan = one fix = one task (HOTFIX-<KEY>-1). This document is both the brief and, when the
     session implements it, the task file: keep the heading texts exact and keep a single status line.
     approved_at (UTC ISO-8601), approved_by (git user.name) and execution (inline | worker) are set at the approval. -->

## Problem
<!-- What is broken or missing, for whom, and how it was observed (quote the source). -->

## Root cause
<!-- Research floor: the fetched source, a one-paragraph root-cause statement, and at least one
     verified `path:line` anchor. -->

## Requirements
<!-- Numbered; every step below cites the ones it serves. -->
- R1. <requirement>

## Files to Create / Modify
<!-- One row per file, tests included. Action is CREATE or MODIFY. -->

| File | Action | Description |
|---|---|---|
| `<path/to/file>` | MODIFY | <why> |

## Steps
<!-- In order. Each step cites its requirements and ends with a Demo: an observable check that it works. -->
- [ ] Step 1: <title> (R1)
  - <what changes>
  - **Demo:** <command or behaviour that shows it works>

## Risks
<!-- What the change could break, which step is the riskiest, and the alternatives not taken. -->

## Decisions
<!-- Q&A answers. During implementation: one line per departure from the plan, saying why. -->

## Validation Commands
<!-- Test files or node ids only, never a directory. -->
- `pytest <path/to/test_file.py> -q`

## Completion Note
<!-- Filled in when the task closes: who, when, what was done, departures from the plan. -->
```
**Why this shape**: `kind: brief` keeps the FlowMeta inference working. There is exactly one `**Status**:` line because the close script rewrites the first one. The `Files` and `Validation Commands` headings are task grammar and must not change.

### `packages/ai-parrot/src/parrot/sdd/_assets/sdd/sdd_templates/plan.md` (CREATE) and `packages/ai-parrot/src/parrot/sdd/_assets/manifest.json` (MODIFY)

```bash
python scripts/sdd/check_asset_sync.py --write
python scripts/sdd/check_asset_sync.py --check
```
**Why**: both files are generated; never edit them by hand.

### `packages/ai-parrot/tests/sdd/fixtures/asset_targets.json` (MODIFY)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Insert below `  "sdd/templates/intake.schema.json",` (verified: `asset_targets.json:88`).

```json
  "sdd/templates/plan.md",
```
**Why**: the fixture lists every shipped target.

### `tests/sdd_scripts/test_check_asset_sync.py` (MODIFY)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Replace `        len(targets) == 95` (verified: `test_check_asset_sync.py:172`).

```python
        len(targets) == 96
```
**Why**: one more shipped asset; prepend `FEAT-1092 plan.md template + ` to the comment on the next line.

### `tests/sdd_scripts/test_brief_template_contract.py` (MODIFY)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Insert above `from scripts.sdd.brief_meta import BriefMeta, parse_brief` (verified: `test_brief_template_contract.py:as left by TASK-6855`).

```python
from parrot.flows.dev_loop.test_scope.contract import parse_validation_commands
from parrot.sdd.scripts.check_task_graph import parse_declared_files
```
**Why**: imports of the grammar test.

### `tests/sdd_scripts/test_brief_template_contract.py` (MODIFY)

Append at the end of the file (no anchor).

```python
_PLAN_TEMPLATE = _REPO_ROOT / "sdd/templates/plan.md"
_PLAN_SECTIONS = (
    "## Problem",
    "## Root cause",
    "## Requirements",
    "## Files to Create / Modify",
    "## Steps",
    "## Risks",
    "## Decisions",
    "## Validation Commands",
    "## Completion Note",
)


def _filled_plan() -> str:
    """The plan template with every token the parsers read replaced."""
    replacements = {
        "<slug>": "demo-fix",
        "<key>": "abc123",
        "<base_branch>": "dev",
        "<source_type>": "text",
        "<source_ref>": "demo",
        "<source_url>": "null",
        "<created>": '"2026-12-29T00:00:00+00:00"',
        "<path/to/file>": "src/demo.py",
        "<path/to/test_file.py>": "tests/test_demo.py",
    }
    text = _PLAN_TEMPLATE.read_text(encoding="utf-8")
    for placeholder, value in replacements.items():
        text = text.replace(placeholder, value)
    return text


def test_plan_template_sections_present() -> None:
    """FEAT-1092 AC1: headings, approval keys and exactly one status line."""
    lines = _PLAN_TEMPLATE.read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if line.startswith("## ")] == list(_PLAN_SECTIONS)
    assert [line for line in lines if line.startswith("**Status**")] == ["**Status**: pending"]
    for key in ("lane: plan", "approved_at: null", "approved_by: null", "execution: null"):
        assert key in lines, key


def test_filled_plan_template_parses(tmp_path: Path) -> None:
    """FEAT-1092 AC1/AC3: a filled plan is valid brief metadata in the plan lane."""
    document = tmp_path / "demo-fix.plan.md"
    document.write_text(_filled_plan(), encoding="utf-8")
    meta = parse_brief(document)
    assert (meta.lane, meta.feature_id) == ("plan", "BRIEF-abc123")
    assert meta.brief_path == "sdd/briefs/demo-fix.plan.md"


def test_plan_template_is_task_grammar() -> None:
    """FEAT-1092 AC2: the graph checker's parsers read the plan as a task file."""
    text = _filled_plan()
    assert parse_declared_files(text) == {"src/demo.py": False}
    assert parse_validation_commands(text) == [["pytest", "tests/test_demo.py", "-q"]]
```
**Why**: AC1, and the parser half of AC2.

### `tests/sdd_scripts/test_brief_scaffold_integration.py` (MODIFY)

Occurrences of the anchor: 1 (verified with `grep -cF` on 78b7cd9769). Insert above `from scripts.sdd.brief_meta import BriefMeta, emit_brief_frontmatter, parse_brief, write_brief_index` (verified: `test_brief_scaffold_integration.py:12`).

```python
from parrot.sdd.scripts import close_task
from parrot.sdd.scripts.check_task_graph import check_graph
```
**Why**: imports of the round trip.

### `tests/sdd_scripts/test_brief_scaffold_integration.py` (MODIFY)

Append at the end of the file (no anchor).

```python
def test_plan_scaffold_round_trip(tmp_git_repo: Path, capsys, monkeypatch) -> None:
    """FEAT-1092 AC2: worktree → plan + one-task index → graph clean → closed in place."""
    monkeypatch.chdir(tmp_git_repo)
    assert main(["--slug", "demo-fix", "--brief-key", "abc123", "--base-branch", "dev", "--json"]) == 0
    wt = Path(json.loads(capsys.readouterr().out)["path"])

    text = (_ROOT / "sdd/templates/plan.md").read_text(encoding="utf-8")
    for placeholder, value in {
        "<slug>": "demo-fix",
        "<key>": "abc123",
        "<base_branch>": "dev",
        "<source_type>": "text",
        "<source_ref>": "demo",
        "<source_url>": "null",
        "<created>": '"2026-12-29"',
        "<path/to/file>": "README.md",
        "<path/to/test_file.py>": "tests/test_demo.py",
    }.items():
        text = text.replace(placeholder, value)
    plan = wt / "sdd/briefs/demo-fix.plan.md"
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_text(text, encoding="utf-8")

    meta = parse_brief(plan)
    task = {"id": "HOTFIX-abc123-1", "slug": "demo-fix", "title": "Demo fix", "file": meta.brief_path}
    index = write_brief_index(meta, [task], wt)
    header = json.loads(index.read_text(encoding="utf-8"))
    assert header["spec"] == header["tasks"][0]["file"] == "sdd/briefs/demo-fix.plan.md"

    report = check_graph(index, wt)
    assert report.errors == [], report.errors

    monkeypatch.chdir(wt)
    monkeypatch.setattr(close_task, "_emit_task_closed", lambda *_args: None)
    assert close_task.main(["HOTFIX-abc123-1", "demo-fix", "verified"]) == 0
    assert "**Status**: done" in plan.read_text(encoding="utf-8").splitlines()
    assert json.loads(index.read_text(encoding="utf-8"))["tasks"][0]["status"] == "done"
```
**Why**: AC2 end to end. `_emit_task_closed` is patched so the test never writes to a real ledger.

### FILL IN checklist

- none: every block is complete

---

## Test Specification

The tests are the ones in the blueprint. Inside the worktree run them with
`PYTHONPATH=$PWD/packages/ai-parrot/src:$PWD`; without it the shared environment imports the main checkout.

---

## Agent Instructions

1. Work in the feature worktree: `parrot sdd worktree ensure --slug sdd-brief-plan-lane --feature-id FEAT-1092`.
2. Check that every `Depends-on` task is `done` in `sdd/tasks/index/sdd-brief-plan-lane.json`.
3. Re-run `grep -cF` for every anchor before editing; a count other than 1 means it moved: locate it again.
4. Stage only the files this task lists, commit, then close with `scripts/sdd/close_task.sh TASK-6856 sdd-brief-plan-lane verified` from the worktree.
5. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

- Task: TASK-6856
- Feature: sdd-brief-plan-lane
- Implementation SHA: e30f633275abb0d50f59c778e3cd7cbad5e19c81
- Closed at (UTC): 2026-12-29T00:37:14+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 125s · Tokens: 89162 total |
