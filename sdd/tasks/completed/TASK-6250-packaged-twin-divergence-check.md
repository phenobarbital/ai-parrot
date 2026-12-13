# TASK-6250: `check_asset_sync --check` compares `PACKAGED_ONLY` twins

**Feature**: FEAT-992 — SDD installer asset gates in PR CI
**Spec**: `sdd/specs/sdd-test-installer-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Discovered-from**: `issue:0faa53a0bf7b`
**Assigned-to**: unassigned

---

## Context

Spec §2 D1, §3 Module 1, AC1–AC3. For a `PACKAGED_ONLY` entry, `find_problems()` only checks that the packaged copy
exists and is clean. It never compares the copy with the repo-side twin, so FEAT-966 changed `docs/sdd/AGY.md`
without the packaged copy and CI stayed green. All four twins are byte-identical today, so enforcing equality starts
green.

---

## Scope

**Ladder**: R6 · reuses `find_problems`, `packaged_bytes`, `baked_hook_problems` (`scripts/sdd/check_asset_sync.py:227`,
`:184`, `:194`) · est. 20 LOC

- New constant `PACKAGED_TWIN_EXEMPT: frozenset[str] = frozenset()`.
- In `find_problems()`'s `PACKAGED_SOURCES` branch: when the asset exists and `root / entry.target` is a file (and is
  not exempt), report a baked twin as `baked-source`, and a `packaged_bytes(twin) != asset_bytes` mismatch as
  `packaged-twin-diverged: <source> differs from <target>`.
- In `main()`: print the twin hint for that kind. The `--write` hint prints only for problems that are neither
  `baked-source` nor `packaged-twin-diverged`.
- Update the `PACKAGED_ONLY` comment, the `find_problems` docstring and the module docstring.
- Tests in `tests/sdd_scripts/test_check_asset_sync.py`.

**NOT in scope**: `write_assets()` (it keeps skipping `PACKAGED_SOURCES`), `check_wheel()`, `PACKAGED_ONLY` membership,
`ci.yml`, `test_installer.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `scripts/sdd/check_asset_sync.py` | MODIFY | twin comparison + exempt set + hint |
| `tests/sdd_scripts/test_check_asset_sync.py` | MODIFY | five new tests + a packaged-only fixture |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from scripts.sdd import check_asset_sync as cas     # tests/sdd_scripts/test_check_asset_sync.py:13
import subprocess                                   # :6 (already imported)
from pathlib import Path                            # :9 (already imported)
import pytest                                       # :11 (already imported)
```

### Existing Signatures to Use
| File | Anchor | Line | Count |
|---|---|---|---|
| `scripts/sdd/check_asset_sync.py` | `PACKAGED_SOURCES: frozenset[str] = frozenset(source for _target, source, _hosts in PACKAGED_ONLY)` | 63 | 1 |
| `scripts/sdd/check_asset_sync.py` | `        if entry.source in PACKAGED_SOURCES:` | 243 (`find_problems`), 282 (`write_assets`) | **2**: edit only the one in `find_problems` |
| `scripts/sdd/check_asset_sync.py` | `                problems.extend(baked_hook_problems(entry.target, asset.read_bytes()))` | 248 | 1 |
| `scripts/sdd/check_asset_sync.py` | `    if any(not problem.startswith("baked-source:") for problem in problems):` | 353 | 1 |
| `tests/sdd_scripts/test_check_asset_sync.py` | `def _agent(exe: str) -> str:` | 227 | 1 |

```python
# scripts/sdd/check_asset_sync.py
ASSETS_DIR = Path("packages/ai-parrot/src/parrot/sdd/_assets")                         # :26
PACKAGED_ONLY = (
    (".claude/agents/code-reviewer.md", "claude/agents/code-reviewer.md", ("claude",)),
    (".claude/agents/qa-runner.md", "claude/agents/qa-runner.md", ("claude",)),
    ("docs/sdd/CODEX.md", "sdd/CODEX.md", ("codex", "google")),
    ("docs/sdd/AGY.md", "sdd/AGY.md", ("codex", "google")),
)                                                                                       # :57-62
def expected_entries(root: Path) -> list[AssetEntry]: ...   # :149; PACKAGED_ONLY only when (root / ASSETS_DIR).is_dir()
def packaged_bytes(data: bytes) -> bytes: ...               # :184
def baked_hook_problems(target: str, data: bytes, kind: str = "baked-hook") -> list[str]: ...  # :194
def find_problems(root: Path, assets_dir: Path) -> list[str]: ...                       # :227
def main(argv: list[str] | None = None) -> int: ...                                     # :324

# tests/sdd_scripts/test_check_asset_sync.py
def mini_repo(tmp_path: Path) -> Path: ...    # :19 fixture (5 ASSET_SOURCES files, git add -A, no commit)
def _agent(exe: str) -> str: ...              # :227 agent text with a guard hook line using <exe>
```

### Does NOT Exist
- ~~a `--write` path for `PACKAGED_ONLY`~~: `write_assets()` skips them by design. Never make it copy either way.
- ~~`PACKAGED_TWIN_EXEMPT`~~ before this task.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "scripts/sdd/check_asset_sync.py", "action": "MODIFY"},
    {"path": "tests/sdd_scripts/test_check_asset_sync.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:scripts/sdd/check_asset_sync.py#find_problems",
    "sym:scripts/sdd/check_asset_sync.py#main",
    "sym:scripts/sdd/check_asset_sync.py#PACKAGED_ONLY"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Stdlib only; never import `parrot` in the script.
- The existing `test_baked_guard_hook_source_ships_bare` asserts `"SDD assets out of sync" not in err` when only a
  `baked-source` problem exists. Keep that true.
- `test_repo_assets_in_sync` must stay green on the real tree (twins are identical today).

---

## Implementation Blueprint

### Steps (in order)
1. Add `PACKAGED_TWIN_EXEMPT` after `PACKAGED_SOURCES`, and rewrite the `PACKAGED_ONLY` comment.
2. Extend the `find_problems` branch, because AC1/AC2 need the comparison there and only there.
3. Split the hints in `main()` (AC3).
4. Add the tests.

### `scripts/sdd/check_asset_sync.py` (MODIFY)
```python
# INSERT after line 63 `PACKAGED_SOURCES: frozenset[str] = ...` (occurrences 1):
#: Install targets whose repo-side twin may legitimately differ from the packaged copy (FEAT-992). Every other
#: PACKAGED_ONLY target that also exists in the repo must stay byte-identical (`packaged-twin-diverged`).
PACKAGED_TWIN_EXEMPT: frozenset[str] = frozenset()

# REPLACE in find_problems (the occurrence at line 243 — the one followed by `if not asset.is_file():` and
# `problems.append(f"missing: {entry.source} (packaged-only asset)")`; NOT the one in write_assets at 282):
        if entry.source in PACKAGED_SOURCES:
            if not asset.is_file():
                problems.append(f"missing: {entry.source} (packaged-only asset)")
            else:
                asset_bytes = asset.read_bytes()
                problems.extend(monorepo_path_problems(entry.target, asset_bytes))
                problems.extend(baked_hook_problems(entry.target, asset_bytes))
                twin = root / entry.target
                if twin.is_file() and entry.target not in PACKAGED_TWIN_EXEMPT:
                    raw_twin = twin.read_bytes()
                    problems.extend(baked_hook_problems(entry.target, raw_twin, kind="baked-source"))
                    if packaged_bytes(raw_twin) != asset_bytes:
                        problems.append(f"packaged-twin-diverged: {entry.source} differs from {entry.target}")
            continue

# REPLACE in main (line 353, occurrences 1) the `--write` hint block with:
    if any(problem.startswith("packaged-twin-diverged:") for problem in problems):
        sys.stderr.write(
            "Packaged-only twin diverged: make the repo copy and its _assets/ copy byte-identical "
            "(--write never touches packaged-only assets)\n"
        )
    if any(not problem.startswith(("baked-source:", "packaged-twin-diverged:")) for problem in problems):
        sys.stderr.write("SDD assets out of sync — run: python scripts/sdd/check_asset_sync.py --write\n")
```
**Why**: the packaged copy is the source of truth for `PACKAGED_ONLY`. A twin that differs is a drift that a human must
reconcile, so `--write` is the wrong hint for it.
- FILL IN: add `packaged-twin-diverged` (a repo twin of a packaged-only asset differs) to the `find_problems` docstring's
  problem-kind list and one clause to the module docstring — bounded by: wording only.

### `tests/sdd_scripts/test_check_asset_sync.py` (MODIFY)
```python
# APPEND at the end of the file:
@pytest.fixture
def packaged_repo(mini_repo: Path) -> Path:
    """mini_repo plus the real ASSETS_DIR, every PACKAGED_ONLY asset and an identical repo twin, then --write."""
    assets = mini_repo / cas.ASSETS_DIR
    for target, source, _hosts in cas.PACKAGED_ONLY:
        body = _agent("parrot") if target.endswith(".md") and "/agents/" in target else f"# {target}\n"
        for path in (assets / source, mini_repo / target):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=mini_repo, check=True)
    assert cas.main(["--write", "--root", str(mini_repo), "--assets-dir", str(assets)]) == 0
    return mini_repo


def _check(repo: Path) -> int:
    return cas.main(["--check", "--root", str(repo), "--assets-dir", str(repo / cas.ASSETS_DIR)])


def test_identical_packaged_twins_pass(packaged_repo: Path) -> None:
    assert _check(packaged_repo) == 0


def test_packaged_twin_divergence_is_reported(packaged_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # FILL IN: write "changed\n" to packaged_repo / "docs/sdd/AGY.md"; capsys.readouterr(); assert _check(...) == 1;
    #   err has "packaged-twin-diverged: sdd/AGY.md differs from docs/sdd/AGY.md", has "Packaged-only twin diverged",
    #   and has no "SDD assets out of sync" — bounded by AC1, AC3.
    ...


def test_missing_repo_twin_is_not_compared(packaged_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # FILL IN: git rm --cached -q docs/sdd/AGY.md and unlink it; assert no "packaged-twin-diverged" in stderr — AC2.
    ...


def test_exempt_packaged_twin_is_not_compared(
    packaged_repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # FILL IN: monkeypatch.setattr(cas, "PACKAGED_TWIN_EXEMPT", frozenset({"docs/sdd/AGY.md"})); change the twin;
    #   assert _check(...) == 0 — AC2.
    ...


@pytest.mark.parametrize("exe", _BAKED_EXES)
def test_baked_packaged_twin_reports_baked_source_only(
    packaged_repo: Path, capsys: pytest.CaptureFixture[str], exe: str
) -> None:
    # FILL IN: write _agent(exe) to packaged_repo / ".claude/agents/qa-runner.md"; assert _check(...) == 1; stderr has
    #   "baked-source: .claude/agents/qa-runner.md:" and no "packaged-twin-diverged" — AC2.
    ...
```
**Why**: `expected_entries()` only adds `PACKAGED_ONLY` when `root / ASSETS_DIR` is a directory. The fixture builds that
real layout, so the production code path runs unchanged.

### FILL IN checklist
- [ ] The four test bodies (each asserts the exit code and the stderr lines named above).
- [ ] Docstring wording in the script.

---

## Acceptance Criteria

- [ ] A differing `PACKAGED_ONLY` repo twin → `packaged-twin-diverged: <source> differs from <target>`, exit 1 (spec AC1).
- [ ] A missing twin, an exempt target, or a baked twin whose bare form matches → no `packaged-twin-diverged` (spec AC2).
- [ ] A twin divergence prints the twin hint, not the `--write` hint (spec AC3).
- [ ] `python scripts/sdd/check_asset_sync.py --check` exits 0 on the real tree (spec AC9).

---

## Validation Commands

- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`

---

## Test Specification

See the blueprint test block: one fixture, five tests (the baked one parametrized over `_BAKED_EXES`).

---

## Agent Instructions

1. Work inside the FEAT-992 feature worktree, never on `dev`.
2. Mark the task `in-progress` in `sdd/tasks/index/sdd-test-installer-fixes.json`.
3. Follow the blueprint. Run the Validation Commands from the worktree root, and commit only the two listed files:
   `feat(sdd-test-installer-fixes): TASK-6250 — compare PACKAGED_ONLY twins in check_asset_sync`.
4. Close with the worktree-safe close script and fill in the Completion Note.

---

## Completion Note


- Task: TASK-6250
- Feature: sdd-test-installer-fixes
- Implementation SHA: 291ee58d2a621ed0da4b2115a30ac54e99b37a99
- Closed at (UTC): 2026-12-08T16:18:37+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 292.4s · Tokens: n/a |
