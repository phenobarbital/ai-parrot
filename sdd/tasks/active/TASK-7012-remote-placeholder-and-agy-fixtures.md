# TASK-7012: Refuse remote `<NNN>` additions over existing files; hermetic `agy` fixtures

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:5e02e31f588c`

## Context

Three small defects in the Antigravity dispatchers (spec Module 3):

1. **Remote overwrite** (third entry point of the `<NNN>` creation rule, ledger issue cited by TASK-7010):
   `build_baseline` never uploads a file that only a `<NNN>` declaration matches, so the remote agent does
   not see `migrations/001_init.sql`, may create a file with that taken number, `validate_remote_diff`
   accepts it as *added*, and `_write_remote_files` overwrites the local file.
2. **`RemoteEntry.size`** accepts negative values; `validate_remote_diff` hides that with `max(entry.size, 0)`.
3. **Test fixtures** `_dispatcher()` (`test_antigravity_review_guards.py`) and `dispatcher`
   (`test_google_coding_dispatcher.py`) resolve `agy` from `PATH` and run the real preflight; with
   `/snap/bin/agy` first on `PATH` they fail on the snap refusal.

## Scope

**Ladder**: R7 · reuses `match_declared_paths` (`antigravity_remote.py:27` import) · est. 25 LOC

- New function `refuse_existing_placeholder_targets` in `antigravity_remote.py`, called in
  `GoogleAntigravityDispatcher._run_remote_sync` before `_write_remote_files`.
- `RemoteEntry.size: int = Field(ge=0)`; drop the `max(..., 0)` mask.
- Both fixtures set `resolved_bin` to a fake executable under `tmp_path`.

**NOT in scope**: `build_baseline`, `diff_manifests`, the check order inside `validate_remote_diff`,
`google_coding.py`, `feature_launcher.py`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py` | MODIFY | new refusal function; `size` constraint |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py` | MODIFY | call the refusal before writing |
| `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py` | MODIFY | unit tests |
| `packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py` | MODIFY | sync-level test |
| `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py` | MODIFY | fake `agy` under `tmp_path` |
| `packages/ai-parrot/tests/flows/dev_loop/test_google_coding_dispatcher.py` | MODIFY | fake `agy` under `tmp_path` |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# antigravity_remote.py today:
from pathlib import Path, PurePosixPath                      # line 19
from typing import Dict, List, Literal, Sequence             # line 20
from pydantic import BaseModel                               # line 22  -> becomes: from pydantic import BaseModel, Field
from parrot.flows.dev_loop.sdd_coder.fidelity import (       # line 25
    has_path_placeholder, match_declared_paths, validate_path_placeholder,
)
# google_antigravity.py line 28 (multi-line import from antigravity_remote) — add the new name to it:
from parrot.flows.dev_loop.dispatchers.antigravity_remote import (
    PROJECT_ROOT, RemoteEntry, RemoteFidelityError, RemoteManifest, SCRATCH_ROOT,
    build_baseline, diff_manifests, validate_remote_diff,
)
```

### Existing Signatures to Use

- `antigravity_remote.py:37` — `class RemoteFidelityError(DispatchExecutionError)`, `__init__(self, code: str, message: str)`; attribute `.code`; its message is `"<code>: <message>"`.
- `antigravity_remote.py:49` — `class RemoteEntry(BaseModel)`: `path: str`, `sha256: str`, `size: int`, `writable: bool`, `kind: Literal["file", "link", "other"] = "file"`.
- `antigravity_remote.py:64` — `class RemoteDiff(BaseModel)`: `added: List[str]`, `modified: List[str]`, `deleted: List[str]`.
- `antigravity_remote.py:187` — `def validate_remote_diff(diff, baseline, remote, *, writable: Sequence[str], max_files: int, max_bytes: int) -> List[str]:`; it matches with `match_declared_paths(writable, [*diff.added, *diff.modified])` (returns `{candidate: declaration}`).
- `antigravity_remote.py:219` — `    total = sum(max(entry.size, 0) for entry in remote.entries.values())`.
- `google_antigravity.py:291` (inside `async def _run_remote_sync`) — `            await asyncio.to_thread(self._write_remote_files, cwd, approved, contents)`; local names `cwd: str`, `diff`, `writable`, `approved` exist there.
- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py:299-300` — the constructor sets `self.resolved_bin = shutil.which(self.agy_bin) or shutil.which("agy") or self.agy_bin`; `resolved_bin` is a plain `str` attribute that tests may overwrite.
- Test helpers in `test_antigravity_remote_manifest.py`: `_baseline(tmp_path)`, `_entry(path, content="changed", *, kind="file")`, `_remote(baseline, *changes, drop=())`, `_validate(baseline, remote, writable=...)`, constants `TARGET`, `PLACEHOLDER`, `CONCRETE`.
- `test_google_antigravity_dispatcher.py`: fixtures `dispatcher`, `sync_inputs` → `(cwd, writable, read_only)`; `FakeGeminiEnvironments({})` with `client.remote_updates["project/<rel>"] = b"..."`; model test `test_remote_sync_applies_only_declared` (line 182).

### Does NOT Exist

- `refuse_existing_placeholder_targets` — this task creates it.
- `validate_remote_diff(..., cwd=)` — it is pure (no filesystem access); do not add a `cwd` argument.
- `GoogleCodingDispatcher(resolved_bin=...)` — there is no such constructor argument; assign the attribute after construction.
- A `RemoteFidelityError` code `placeholder_exists` — reuse `undeclared_change` (the code set in the class docstring is closed).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_google_coding_dispatcher.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py#RemoteEntry",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py#RemoteDiff",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py#RemoteFidelityError",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py#validate_remote_diff",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py#GoogleAntigravityDispatcher._run_remote_sync"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py`

```python
# 1. line 22: from pydantic import BaseModel, Field
# 2. class RemoteEntry: replace `    size: int` with
    size: int = Field(ge=0)
# 3. anchor `    total = sum(max(entry.size, 0) for entry in remote.entries.values())`
#    (verified: antigravity_remote.py:219, occurrences: 1) becomes
    total = sum(entry.size for entry in remote.entries.values())
# 4. Append at the end of the module:
def refuse_existing_placeholder_targets(cwd: str, diff: RemoteDiff, *, writable: Sequence[str]) -> None:
    """Refuse a remote addition that only a ``<NNN>`` declaration authorizes when the file exists locally.

    ``build_baseline`` uploads no file for a placeholder declaration, so the remote agent cannot see the
    numbers already taken. Blocking (reads the filesystem): call it through ``asyncio.to_thread``.

    Args:
        cwd: Local checkout the approved files would be written to.
        diff: Changes returned by ``diff_manifests``.
        writable: Files the task declares as CREATE or MODIFY.

    Raises:
        RemoteFidelityError: ``undeclared_change`` for the first such path.
    """
    matched = match_declared_paths(writable, [*diff.added, *diff.modified])
    root = Path(cwd)
    for path in diff.added:
        declared = matched.get(path)
        if declared is None or not has_path_placeholder(declared):
            continue
        target = root / path
        if target.exists() or target.is_symlink():
            raise RemoteFidelityError(
                "undeclared_change", f"<NNN> placeholder matched a file that already exists locally: {path}"
            )
```

**Why**: the match uses the same candidate list as `validate_remote_diff`, so both pick the same
declaration for each path.

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py`

```python
# 1. add `refuse_existing_placeholder_targets,` to the import block at line 28 (keep it sorted as the block is).
# 2. BEFORE the anchor `            await asyncio.to_thread(self._write_remote_files, cwd, approved, contents)`
#    (verified: google_antigravity.py:291, occurrences: 1) insert:
            await asyncio.to_thread(refuse_existing_placeholder_targets, cwd, diff, writable=writable)
```

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py`

Add `refuse_existing_placeholder_targets` to the import block (line 11) and append:

```python
def test_refuse_existing_placeholder_target(tmp_path: Path) -> None:
    """FEAT-1107 AC3: a remote addition may not take a migration number that exists locally."""
    baseline = _baseline(tmp_path)
    existing = tmp_path / CONCRETE
    existing.parent.mkdir(parents=True, exist_ok=True)
    existing.write_text("local migration\n")
    diff = diff_manifests(baseline, _remote(baseline, _entry(CONCRETE)))
    assert diff.added == [CONCRETE]
    with pytest.raises(RemoteFidelityError) as excinfo:
        refuse_existing_placeholder_targets(str(tmp_path), diff, writable=[TARGET, PLACEHOLDER])
    assert excinfo.value.code == "undeclared_change"
    existing.unlink()
    refuse_existing_placeholder_targets(str(tmp_path), diff, writable=[TARGET, PLACEHOLDER])  # free number: accepted


def test_remote_entry_rejects_negative_size() -> None:
    """FEAT-1107 AC5: a manifest entry cannot carry a negative size."""
    with pytest.raises(ValueError):
        RemoteEntry(path=TARGET, sha256="0" * 64, size=-1, writable=True)
```

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py`

After `test_remote_sync_applies_only_declared` add `test_remote_sync_refuses_placeholder_over_existing_file`:
same shape; `writable = [*writable, "migrations/<NNN>_init.sql"]`; create `cwd / "migrations" / "001_init.sql"`
with `"local\n"`; set `client.remote_updates["project/migrations/001_init.sql"] = b"remote\n"`; expect
`pytest.raises(RemoteFidelityError, match="undeclared_change")`; assert the local file still reads `"local\n"`.

### MODIFY the two fixture files

```python
# test_antigravity_review_guards.py — anchor `def _dispatcher() -> GoogleCodingDispatcher:` (occurrences: 1)
def _dispatcher(tmp_path: Path) -> GoogleCodingDispatcher:
    """Return a dispatcher whose binary is a fake file under ``tmp_path`` (never the ``agy`` on ``PATH``)."""
    dispatcher = GoogleCodingDispatcher(
        max_concurrent=1, redis_url="redis://localhost:6379/0", stream_ttl_seconds=60, agy_bin="agy"
    )
    fake = tmp_path / "bin" / "agy"
    fake.parent.mkdir(parents=True, exist_ok=True)
    fake.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake.chmod(0o755)
    dispatcher.resolved_bin = str(fake)
    return dispatcher
# then change each of the 7 `_dispatcher()` calls to `_dispatcher(tmp_path)`; add `tmp_path: Path` to a test
# signature that lacks it.

# test_google_coding_dispatcher.py — anchor `def dispatcher(monkeypatch):` (occurrences: 1)
def dispatcher(monkeypatch, tmp_path):
    # ...existing body..., and before `return disp` the same four `fake` lines plus `disp.resolved_bin = str(fake)`
```

### Steps (in order)

1. `antigravity_remote.py`, then `google_antigravity.py`.
2. The three new tests.
3. The two fixtures; then run all four test files.

### FILL IN checklist

- [ ] A test in the two fixture files that asserts the launched binary name must compare with
  `dispatcher.resolved_bin`, not with the literal `"agy"` — bounded by AC5.
- [ ] If an existing test builds a `RemoteEntry` with a negative size on purpose, change it to expect the
  validation error — bounded by AC5.
- [ ] In the sync-level test, if the fake client needs the directory listing to include the new remote file,
  follow what `test_remote_sync_applies_only_declared` does with `remote_updates` — bounded by AC3.

## Acceptance Criteria

Covers: AC3, AC5

- [ ] The bridge raises `RemoteFidelityError` (`undeclared_change`) before writing when a placeholder-only addition exists locally; the local file is unchanged.
- [ ] `RemoteEntry(size=-1)` fails validation and `validate_remote_diff` no longer masks sizes.
- [ ] Neither fixture calls the `agy` found on `PATH`: `resolved_bin` is a file under `tmp_path`.
- [ ] `ruff check` is clean on the six files.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_google_coding_dispatcher.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_refuse_existing_placeholder_target` | `test_antigravity_remote_manifest.py` | refusal and free-number acceptance |
| `test_remote_entry_rejects_negative_size` | `test_antigravity_remote_manifest.py` | `ge=0` |
| `test_remote_sync_refuses_placeholder_over_existing_file` | `test_google_antigravity_dispatcher.py` | no local overwrite |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the six listed files.

## Completion Note

*(filled at close)*
