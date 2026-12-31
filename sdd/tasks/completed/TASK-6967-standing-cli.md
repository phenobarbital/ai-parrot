# TASK-6967: Add standing index, lint and offline ADR lookup

**Feature**: FEAT-1104 - Standing store and installer-generated conventions
**Spec**: `sdd/specs/memory-design-standing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6957, TASK-6960, TASK-6958
**Assigned-to**: unassigned

## Context

§3 M9 · `wikitoolkit standing`. Only the lazy CLI imports Click. Import pack and ADR dependencies within functions.

TASK-6957 supplies lint_store and public standing exports. TASK-6960 supplies all available pack note ids. TASK-6958 supplies tracked_files.

## Scope

**Ladder**: R7 · reuses `LazyGroup` registration — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py:2750`; `parse_adr` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/decisions/parser.py:252`; `discover_repo_files` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/repo_scan.py:369`. Does NOT Exist a `standing` group (query: `grep -l standing packages/ai-parrot/src/parrot/knowledge/wiki/cli.py`) · est. ~95 LOC

- Manage standing notes without opening a wiki store.
- Register the lazy command after standup.
- Contract tests for standing index writes and checks.

**NOT in scope** — Changes outside the declared targets, new dependencies and the Spec 2 proposal or prompt APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/standing/cli.py` | CREATE | Manage standing notes without opening a wiki store |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | Register the lazy command after standup |
| `packages/ai-parrot/tests/memory/standing/test_cli.py` | CREATE | Contract tests for standing index writes and checks |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing imports where present. New module imports are contracts from §3, provided by the listed dependencies or this task. Standard library and declared package dependencies only.

```python
from collections.abc import Callable
from pathlib import Path
import click
from .store import StandingStore
from .lint import lint_store
from .render import render_index
from parrot.knowledge.wiki.decisions.models import DecisionConfig
from parrot.knowledge.wiki.decisions.parser import parse_adr
import pytest
from click.testing import CliRunner
from parrot.memory.standing.cli import adr_status_resolver, standing
from parrot.knowledge.wiki.repo_scan import is_wiki_relevant, discover_repo_files
from parrot.knowledge.wiki.lazy_commands import LazyGroup
from parrot.sdd.conventions.packs import load_packs
from parrot.sdd.conventions.detect import tracked_files
import subprocess
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py:1504` · `wiki` · `def wiki(ctx: click.Context, verbose: bool) -> None:`
- `packages/ai-parrot/src/parrot/knowledge/wiki/lazy_commands.py:10` · `LazyGroup` · `class LazyGroup(click.Group):`
- `packages/ai-parrot/src/parrot/knowledge/wiki/decisions/parser.py:252` · `parse_adr` · `def parse_adr( rel_path: str, text: str, known_prefixes: frozenset[str] | None = None ) -> tuple[DecisionRecord | None, list[DecisionDiagnostic]]:`
- `packages/ai-parrot/src/parrot/knowledge/wiki/decisions/models.py:88` · `DecisionConfig` · `class DecisionConfig(_Strict):`
- `packages/ai-parrot/src/parrot/knowledge/wiki/decisions/models.py:224` · `DecisionRecord` · `class DecisionRecord(_Strict):`
- `packages/ai-parrot/src/parrot/knowledge/wiki/repo_scan.py:216` · `is_wiki_relevant` · `def is_wiki_relevant( rel_path: str, suffixes: Iterable[str] | None = None, exclude_dirs: Iterable[str] | None = None, ) -> bool:`
- `packages/ai-parrot/src/parrot/knowledge/wiki/repo_scan.py:369` · `discover_repo_files` · `def discover_repo_files( root: Path, suffixes: Iterable[str] | None = None, exclude_dirs: Iterable[str] | None = None, use_git: bool = True, ) -> list[str]:`

### Does NOT Exist

- No standing command or special note category exists. The resolver must not import the installer or open a wiki store.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/memory/standing/cli.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/cli.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/memory/standing/test_cli.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/cli.py#wiki",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/lazy_commands.py#LazyGroup",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/decisions/parser.py#parse_adr",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/decisions/models.py#DecisionConfig",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/decisions/models.py#DecisionRecord",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/repo_scan.py#is_wiki_relevant",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/repo_scan.py#discover_repo_files"
  ]
}
```

## Implementation Notes

Use the approved §3 interfaces and §7 constraints. Keep writes confined to the declared paths.

## Implementation Blueprint

Complete each docstring-only body and every FILL IN item using the steps and acceptance criteria. Keep all fixed signatures and wiring.

### Steps (in order)

1. Use function-local load_packs and tracked_files with the full store and ADR resolver for both commands. Index repair may tolerate only index-drift among errors.
2. Ensure --check never writes, reject symlinked or escaping index paths and handle absent versus header-only projections. Send warnings separately so --json remains parseable.
3. Test Click status and output, accepted and proposed decisions, tracked Markdown discovery and is_wiki_relevant without adding ingestion machinery.

### `packages/ai-parrot/src/parrot/memory/standing/cli.py` (CREATE)

```python
"""Manage standing notes without opening a wiki store."""

from collections.abc import Callable
from pathlib import Path

import click
from .store import StandingStore
from .lint import lint_store
from .render import render_index


@click.group(name="standing")
def standing() -> None:
    """Standing notes: index and lint."""

@standing.command("index")
@click.option("--path", "path_", type=click.Path(file_okay=False), default=".")
@click.option("--check", is_flag=True)
def index_cmd(path_: str, check: bool) -> None:
    """Write `sdd/standing/INDEX.md`. Validate source notes as in M7 before writing and refuse
    unsafe paths. With `--check`, write nothing and exit 1 on drift. A missing notes
    directory and missing index together are clean. A remaining index must reflect zero
    active notes after retirement or deletion."""
    # FILL IN: validate all sources before comparing or safely refreshing the projection (AC23).

@standing.command("lint")
@click.option("--path", "path_", type=click.Path(file_okay=False), default=".")
@click.option("--json", "as_json", is_flag=True)
def lint_cmd(path_: str, as_json: bool) -> None:
    """Run `lint_store` with the packs' note ids, the ADR resolver and the tracked files.
    Prints one `<severity> <code> <note_id>: <message>` line per finding. Exit 0 when the
    report is ok, 1 otherwise."""
    # FILL IN: keep structured output free of human-readable warnings (AC24).

def adr_status_resolver(root: Path) -> Callable[[str], str | None]:
    """Map decision id → `source_status` by running `parse_adr` over the files matched by
    `DecisionConfig().adr_globs`. No wiki store is opened."""
    from parrot.knowledge.wiki.decisions.models import DecisionConfig
    from parrot.knowledge.wiki.decisions.parser import parse_adr
    # FILL IN: parse the configured Markdown files once and return the status lookup.
```

**Why** — Only the lazy CLI imports Click. Import pack and ADR dependencies within functions.

### `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` (MODIFY)

- `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py:2750` · occurrences: 7 (verified with `grep -Fc` for ``wiki.add_command(``).
  Use this unique context inside the named target.

    wiki.add_command(
        LazyGroup(
            name="standup",

```python
wiki.add_command(
    LazyGroup(
        name="standing",
        import_path="parrot.memory.standing.cli",
        attr="standing",
        help="Standing notes: index and lint.",
    )
)
# FILL IN: insert after the complete standup registration, before entity (AC23 and AC24).
```

**Why** — Resolve subcommands only on demand so unrelated wiki calls stay light.

### `packages/ai-parrot/tests/memory/standing/test_cli.py` (CREATE)

```python
"""Contract tests for standing index writes and checks."""

from pathlib import Path

import pytest
from click.testing import CliRunner
from parrot.memory.standing.cli import adr_status_resolver, standing
from parrot.knowledge.wiki.repo_scan import is_wiki_relevant, discover_repo_files


# FILL IN: isolate pack lookup under tmp_path. Test unsafe index destinations, empty stores, invalid sources and deletion of the last note.

def test_standing_index_writes_and_checks(tmp_path: Path) -> None:
    """Standing index writes and checks."""
    # FILL IN: writes; `--check` exits 1 on drift


def test_standing_lint_exit_codes_and_json(tmp_path: Path) -> None:
    """Standing lint exit codes and json."""
    # FILL IN: 0 clean, 1 with an error finding


def test_adr_status_resolver_reads_decision_files(tmp_path: Path) -> None:
    """Adr status resolver reads decision files."""
    # FILL IN: accepted and proposed ADR fixtures


def test_standing_note_is_wiki_relevant(tmp_path: Path) -> None:
    """Standing note is wiki relevant."""
    # FILL IN: `is_wiki_relevant("sdd/standing/notes/x.md", ...)` is true
```

**Why** — Exercise the boundary through isolated fixtures so a developer’s configuration cannot change the result.

### FILL IN checklist

- [ ] `cli.py` — Manage standing notes without opening a wiki store. Follow M9 and the criteria below.
- [ ] `cli.py` — Register the lazy command after standup. Follow M9 and the criteria below.
- [ ] `test_cli.py` — Contract tests for standing index writes and checks. Follow M9 and the criteria below.

## Acceptance Criteria

Covers: AC23, AC24, AC25, AC37

- [ ] Index and lint meet the specified output and exit contracts, including empty inputs, drift, unsafe destinations and invalid notes.
- [ ] Resolver output agrees with accepted and proposed Markdown fixtures, without a wiki store. Tracked note Markdown passes discovery.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/standing/test_cli.py -q`

## Test Specification

- `test_standing_index_writes_and_checks` — writes; `--check` exits 1 on drift
- `test_standing_lint_exit_codes_and_json` — 0 clean, 1 with an error finding
- `test_adr_status_resolver_reads_decision_files` — accepted and proposed ADR fixtures
- `test_standing_note_is_wiki_relevant` — `is_wiki_relevant("sdd/standing/notes/x.md", ...)` is true

## Agent Instructions

1. Read the spec and confirm dependencies are done in `sdd/tasks/index/memory-design-standing.json`. Use the feature checkout and the shared environment with `PYTHONPATH=packages/ai-parrot/src`.
2. Recheck anchors after dependencies land. Follow the active SDD workflow to mark the task in progress. Resolve every blueprint gap within its listed criteria.
3. Run the focused checks above and apply Black and Ruff to changed Python files. Keep test logs in artifacts/logs/.
4. Commit only declared deliverables. Record completion with `parrot sdd task finalize` using real evidence and the implementation HEAD. Leave SDD state updates to the orchestrator when delegated.

## Completion Note

- Task: TASK-6967
- Feature: memory-design-standing
- Implementation SHA: df8827ae537883972380a18182e9415ef4b38a6c
- Closed at (UTC): 2026-12-31T20:25:07+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 178s · Tokens: n/a |
