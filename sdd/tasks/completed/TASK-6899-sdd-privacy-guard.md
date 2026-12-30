# TASK-6899: Inspect private paths and sensitive SDD additions

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6888, TASK-6898
**Assigned-to**: unassigned

## Context

Content-only checks miss empty and binary files. Checking just the final diff also misses a leak that was reverted before publication.

## Scope

**Ladder**: R7 · reuses `load_secrets` and `published_lines` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:82` and `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:130`. Does NOT Exist `check_sdd_privacy` (query: `git grep -n check_sdd_privacy -- packages scripts .github`) · est. ~190 LOC

- Implement staged and history checks with redacted findings.
- Cover path-only commits, content boundaries, failures and reverted history.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/check_sdd_privacy.py` | CREATE | Implement staged and history checks with redacted findings |
| `packages/ai-parrot/tests/sdd/test_check_sdd_privacy.py` | CREATE | Cover path-only commits, content boundaries, failures and reverted history |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Stdlib argparse, logging, os, re, subprocess, collections.abc (Collection, Iterable, Sequence), dataclasses.dataclass, pathlib.Path and __future__.annotations. Existing pytest. `from parrot.sdd.scripts.check_secret_leaks import added_lines, load_secrets, published_patches` and `from parrot.sdd.scripts.worktree_environment import RESEARCH_DIR, repository_paths` use the two prerequisites. Tests use `from parrot.sdd.scripts import check_sdd_privacy as guard` from this task.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:55` — `def repository_paths(cwd: Path) -> tuple[Path, Path | None]`
- `packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py:82` — `def load_secrets(env_dir: Path) -> tuple[dict[str, set[str]], int]`

### Does NOT Exist

- No guard module, operator list, email detector in parrot.sdd.audit or privacy CLI registration is available at baseline.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/check_sdd_privacy.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_check_sdd_privacy.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py#repository_paths",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_secret_leaks.py#load_secrets"
  ]
}
```

## Implementation Notes

TASK-6888 defines RESEARCH_DIR and the common-root policy. TASK-6898 provides published_patches and added_lines.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Collect changed destinations independently with NUL-delimited Git output, including empty, binary, copied, type-changed and renamed destinations. Ignore deletions. Reject the exact terms file and the research, local scratch and state trees including replacements. Exempt only jira-auto and jira-auto-deferred children of state, keeping both in content scope.
2. In staged mode inspect the index first, including unborn HEAD. Block a staged terms file before reading any list. Use cached patches, never working files. For --base walk every published patch and its destinations, including side branches and merge resolutions, then check all final HEAD names. Use rename detection without color, external diffs or textconv. Fail closed on incomplete reads.
3. Load primary env/ secrets via load_secrets and use the returned mapping keys. A configured SDD_PRIVATE_TERMS, including empty, overrides the primary file. CI must never fall back to checkout terms. Give one notice per missing check. Keep path checks independent.
4. Scan added sdd/ lines only. Allow reserved example.com, example.net, example.org and their subdomains, .example, .test, .invalid, .localhost, users.noreply.github.com, the single noreply mailbox at anthropic.com and Git SSH user forms. Distinguish package versions. Match terms case-insensitively except adjacent word characters, slash, hyphen or a word-joining dot. Sentence punctuation permits a match.
5. Skip email checks in ledger and experience exports. Warn for terms there and always block credentials. Verify synthetic histories, an initial commit, a staged/worktree mismatch, a final inherited forbidden path and add-then-remove cases separately. Capture both streams for every error class.

### `packages/ai-parrot/src/parrot/sdd/scripts/check_sdd_privacy.py` (CREATE)

```python
"""Check private destinations and sensitive SDD additions without reporting content."""
from __future__ import annotations

import argparse
import logging
import os
import re
import subprocess
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from parrot.sdd.scripts.check_secret_leaks import added_lines, load_secrets, published_patches
from parrot.sdd.scripts.worktree_environment import RESEARCH_DIR, repository_paths

logger = logging.getLogger(__name__)
TERMS_FILE = Path(".parrot") / "private-terms.txt"
TERMS_ENV = "SDD_PRIVATE_TERMS"

@dataclass(frozen=True)
class PrivacyFinding:
    """Carry location and classification only."""
    path: str
    line: int
    kind: str
    blocking: bool
    commit: str | None = None

def load_terms(primary: Path) -> list[str]:
    """Prefer the environment even when empty. Report invalid line numbers only."""
    # FILL IN: AC8 skip blanks and comments. Reject terms shorter than three characters.

def forbidden_paths(paths: Iterable[str]) -> list[PrivacyFinding]:
    """Check exact private names and protected path components without opening files."""
    # FILL IN: AC7 and AC16 produce blocking line-zero findings, including tree replacements.

def scan_lines(
    lines: Iterable[tuple[str, int, str]], *, terms: Sequence[str], secrets: Collection[str]
) -> list[PrivacyFinding]:
    """Examine only new SDD text and apply generated-folder exceptions."""
    # FILL IN: AC8 and AC9 classify without retaining or logging matches.

def main(argv: Sequence[str] | None = None) -> int:
    """Inspect staged objects or published history. Return 0 clean, 1 blocking, 2 incomplete."""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--base")
    args = parser.parse_args(argv)
    # FILL IN: AC7–AC10, AC12, AC16 and AC18 implement the ordered checks in this task.
    # Report only path, line, kind and optional commit. Sanitize Git errors too.

if __name__ == "__main__":
    raise SystemExit(main())
```

**Why** — Separate path discovery from text policy and keep only locations on findings. A missing list cannot disable path checks.

### `packages/ai-parrot/tests/sdd/test_check_sdd_privacy.py` (CREATE)

```python
"""Exercise both privacy modes against synthetic Git repositories."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from parrot.sdd.scripts import check_sdd_privacy as guard

@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate Git identity, config, working directory and private inputs."""
    monkeypatch.delenv(guard.TERMS_ENV, raising=False)
    # FILL IN: AC16 create a temporary repository before invoking the guard.

def test_forbidden_paths(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Check exact paths, prefix lookalikes, Jira and artifact exceptions."""
    # FILL IN: assert the behavior above and safe diagnostics under AC7–AC10, AC12 and AC16.

def test_history_failures_block(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Return two for a shallow range, missing base or Git failure."""
    # FILL IN: assert the behavior above and safe diagnostics under AC7–AC10, AC12 and AC16.

def test_email_domains(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Check permitted domains, SSH, generated paths and version strings."""
    # FILL IN: assert the behavior above and safe diagnostics under AC7–AC10, AC12 and AC16.

def test_terms_whole_word_any_case(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Distinguish sentence punctuation from slug, schema and path components."""
    # FILL IN: assert the behavior above and safe diagnostics under AC7–AC10, AC12 and AC16.

def test_term_in_generated_folder_warns(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Warn on generated terms while blocking credentials."""
    # FILL IN: assert the behavior above and safe diagnostics under AC7–AC10, AC12 and AC16.

def test_finding_never_prints_the_match(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Check both streams for all three synthetic match kinds."""
    # FILL IN: assert the behavior above and safe diagnostics under AC7–AC10, AC12 and AC16.

def test_rename_is_not_an_addition(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Allow pure moves and reject a new violation in a moved file."""
    # FILL IN: assert the behavior above and safe diagnostics under AC7–AC10, AC12 and AC16.

def test_short_term_is_an_error(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Reject invalid configuration by line number alone."""
    # FILL IN: assert the behavior above and safe diagnostics under AC7–AC10, AC12 and AC16.

def test_missing_terms_prints_notice(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Emit one notice for each skipped check."""
    # FILL IN: assert the behavior above and safe diagnostics under AC7–AC10, AC12 and AC16.

def test_private_history_survives_removal(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Detect reverted additions, merge resolutions, roots, binaries and empty renames."""
    # FILL IN: assert the behavior above and safe diagnostics under AC7–AC10, AC12 and AC16.

def test_private_path_only_commit_is_blocked(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Block isolated terms and scratch paths with no configuration."""
    # FILL IN: assert the behavior above and safe diagnostics under AC7–AC10, AC12 and AC16.
```

**Why** — Isolate each violation so one blocking rule cannot mask another. Test worktree and primary paths with fake terms only.

### FILL IN checklist

- [ ] `check_sdd_privacy.py` — Implement staged and history checks with redacted findings. Check AC7, AC8, AC9, AC10, AC12, AC16, AC18 as applicable.
- [ ] `test_check_sdd_privacy.py` — Cover path-only commits, content boundaries, failures and reverted history. Check AC7, AC8, AC9, AC10, AC12, AC16, AC18 as applicable.

## Acceptance Criteria

Covers: AC7, AC8, AC9, AC10, AC12, AC16, AC18

- [ ] Private destinations block independently of content or configuration. Deletion, similar prefixes and ordinary artifacts pass.
- [ ] Added text follows the documented scope, boundaries, email exceptions and generated-folder rules.
- [ ] Blocking findings return 1, clean and warning-only runs 0, invalid or incomplete inspection 2. Output never includes matched values.
- [ ] Staged and history modes catch path-only changes, including the terms file, and history preserves origin IDs after a revert.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_check_sdd_privacy.py -q`

## Test Specification

Skip email checks in ledger and experience exports. Warn for terms there and always block credentials. Verify synthetic histories, an initial commit, a staged/worktree mismatch, a final inherited forbidden path and add-then-remove cases separately. Capture both streams for every error class. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6899
- Feature: private-sdd-research
- Implementation SHA: e115d437ed2957c90c1214af41e95f1861cdad1f
- Closed at (UTC): 2026-12-30T01:10:17+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 679s · Tokens: n/a |
