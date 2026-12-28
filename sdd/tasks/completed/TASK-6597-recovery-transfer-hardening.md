# TASK-6597: Harden recovery transfer: literal pathspecs, symlink behaviour, off-loop lstat and readlink, quoted paths, verified base_ref

**Feature**: FEAT-1050 — sdd-coder engine tech debt 2
**Spec**: `sdd/specs/sdd-coder-engine-tech-debt-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6596
**Assigned-to**: unassigned
**Discovered-from**: `issue:6ceb9b54b06f`

---

## Context

Spec §1 D, §2 M4. Six defects in `recovery.py`: seat paths can carry pathspec magic; the docstring misstates symlink
handling; `os.lstat` / `os.readlink` block the event loop; C-quoted patch header paths are not decoded, so a non-ASCII
(or space-named) patch path cannot transfer; `_materialize` hides a bad `base_ref`; the discard ordering is undocumented.

---

## Scope

**Ladder**: R6 · reuses `_unsafe_reason` (recovery.py:1151), `_git_bytes` `env_extra` (recovery.py:118-126), `asyncio.to_thread` · est. 70 LOC

- D1: `_unsafe_reason` refuses a leading `:`. New `_LITERAL_PATHSPECS` goes as `env_extra` on the four seat/reviewer
  pathspec calls only: `ls-files ... -- *declared` (:170, :468) and base-drift `diff --name-only` (:1120, :1300).
- D2: fix the module docstring (:13-16) and add a symlink test. D6: one comment at the discard release (:900).
- D3: lstat/readlink off the loop: `_inventory` (:176-181), `_capture_locked` (:490, :495), `_materialize` (:1165, `is_symlink`).
- D4: `_git_path` + `_diff_header_paths` in `_patch_sections` (:208-216), `_patch_section` (:1217-1219), `_materialize` (:1183-1186).
- D5: `_materialize` verifies `<base>^{commit}` before `git show`; a `git show` failure is a new file only for a
  `new file mode` section, else `recovery_stale`.
- Five tests appended to `test_delivery_recovery.py`.

**NOT in scope**: other blocking I/O in async paths (`_private_dir`, `os.chmod`, `read_bytes`); `_safe_relpath` and capture's
declared filter; setting `core.quotePath`; engine.py; handoff, AC5 and metrics work (TASK-6594, TASK-6595, TASK-6596).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | D1-D6 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | MODIFY | five new tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `origin/dev` @ `32640939fa` (code identical to `fa8b022ce9`). Line numbers are dev's.
> TASK-6594/6595/6596 run first and shift them: locate every edit by its anchor text.

### Verified Imports
```python
import asyncio, hashlib, os, re  # recovery.py:21, :23, :26, :27 — all already imported; add none
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple  # recovery.py:33
from parrot.flows.dev_loop.procs import git_env  # recovery.py:35 (sets no pathspec or quoting variable)
from parrot.flows.dev_loop.sdd_coder import recovery as recovery_mod  # test_delivery_recovery.py:15
from parrot.flows.dev_loop.sdd_coder.recovery import RecoveryCaptureError, RecoveryReviewError, RecoveryStore  # :27
```

### Existing Signatures to Use
```python
GIT_CAPTURE_TIMEOUT_S = 120.0  # recovery.py:50
async def _git_bytes(args, cwd, *, cap=MAX_BLOB_BYTES, env_extra: Optional[Dict[str, str]] = None) -> bytes  # :118
    # env={**git_env(), **(env_extra or {})} :126; rc != 0 -> RecoveryCaptureError; only env_extra user today: git apply :1201
async def _inventory(path: str, declared: Sequence[str]) -> str  # :158; awaited by _capture_locked :411, :512
def _patch_sections(layer: str, data: bytes) -> List[Dict[str, Any]]  # :202; called by RecoveryStore._build_items :730
class RecoveryStore:  # :229
    async def _capture_locked(self, *, attempt_uid, task_id, branch, path, base_ref, declared, execution_id)  # :400
        # magic filters: filters = [f":(top,exclude,literal){name}" ...] :451, passed at :456
    async def resolve(self, attempt_uid, execution_id, resolution, *, classify)  # :879; discard release :900-901
    async def transfer(self, attempt_uid, execution_id, resolution, *, base_cwd: str, current_ref: str)  # :994
    async def _transfer_locked(self, attempt_uid, res, base_cwd, current_ref, snapshot, directory)  # :1083; merge-base :1117
    def _unsafe_reason(rel: str) -> str  # :1151 (staticmethod)
    async def _materialize(self, snapshot, directory, cand, layer, rel, base_cwd) -> Dict[str, Any]  # :1160; symlink refused :1175
    def _patch_section(data: bytes, rel: str) -> bytes  # :1215 (staticmethod)
    async def seed_attempt(self, seed, path, attempt_uid) -> str  # :1293
# test helpers: _git :32 · _init_repo :39 · _tree_bytes :47 · OWNER :420 · UID :422 · _read_all :448 · _resolution :458
# _patch_attempt(tmp_path) :682 · _decide(store, reuse, layers=None) :701 (a "reuse" resolution; TASK-6595 adds remaining_work)
```

### Does NOT Exist
- ~~`_LITERAL_PATHSPECS`, `_git_path`, `_diff_header_paths`, `_C_ESCAPES`, `_QUOTED_PATH`, `_stat_digest_sync`~~ — added by this task
- `GIT_LITERAL_PATHSPECS` or `core.quotePath` anywhere under `dev_loop/`. Never add either to `git_env()` or module-wide.
- A `rev-parse ... ^{commit}` check in recovery.py; a base-ref cache or `_verify_base` method (not needed).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#_inventory",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#_patch_sections",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._capture_locked",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore.resolve",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._transfer_locked",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._unsafe_reason",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._materialize",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore._patch_section",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#RecoveryStore.seed_attempt"
  ]
}
```

---

## Implementation Notes

- **Capture's magic stays.** `GIT_LITERAL_PATHSPECS=1` turns off ALL magic in that git process (verified: with it,
  `git ls-files -- ':(top,exclude,literal)README.md'` lists nothing; without it, all but README.md). Capture's credential
  filters (:451, :456) need magic: per call, never module-wide. `test_tracked_credentials_never_enter_patches` (:949) guards it.
- **Git output** (verified, `git diff --no-index`): default `core.quotePath` prints `diff --git "a/\303\251.txt" "b/\303\251.txt"`;
  a spaced name gets a trailing TAB on `---`/`+++` (dev keeps it in the path). Decode both forms; never force a config value.
- **Bytes.** Compares use `rel.encode("utf-8", "surrogateescape")` (as dev, :1183, :1217); display keeps `"replace"`
  (`_canonical` :86 uses `ensure_ascii=False`). The `_materialize` earlier-layer check is a third plain-header site: left
  unparsed, a quoted path also changed in an earlier layer would transfer (fail-open).
- **Base ref.** `transfer()` already refuses an unknown base at `merge-base --is-ancestor` (:1117), so the test calls `_materialize`
  directly. On a verified base only a `new file mode` section may miss `git show`; never parse git's localized stderr.
- **Symlinks: docstring only.** Capture stores a symlink as `kind="symlink"` (:494-497); the report marks it `symlink`
  (:732-733); `_materialize` refuses it (:1175-1176); `_verify_candidate_sync` refuses non-regular entries (:1233).
- `_inventory` keeps its signature: `test_mutation_between_inventory_reads_fails_closed` (:301) monkeypatches it.
- **D6.** `_resolve_sync` writes `decision.json`, then `resolve` releases (:900-901). A failed release keeps the hold
  (`_release_locked` :308-322); an identical replay returns the stored receipt and retries the release.

---

## Implementation Blueprint

### Steps (in order)
1. D1 constant, `_unsafe_reason`, the four calls — *why*: no pathspec magic from seat paths.
2. D4 helpers and the three header sites, then D5 — *why*: quoted paths transfer; a bad base fails closed.
3. D3 thread hops, D2 docstring, D6 comment; then the tests and the Validation Commands.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` (MODIFY)
```python
# D2. occurrences: 1 (verified: grep -cF 'a symlink target outside the root,' recovery.py) — :13 ; REPLACES the paragraph :13-16:
Capture is fail-closed: anything it cannot store (too large, unreadable, a path under a directory that resolves outside
the root, credential-like names, an inventory that changed while reading) is listed explicitly and marks the snapshot
incomplete, and the original work is never touched. A symlink is stored as a link entry (its target text only): it is
never followed, previewed or transferred, so it cannot write outside the candidate. Holds record ownership before work
starts so an interrupted run stays identifiable; a missing hold or snapshot is never permission to delete.

# D1. occurrences: 1 (verified: grep -cF 'GIT_CAPTURE_TIMEOUT_S = 120.0' recovery.py) — :50 ; AFTER it:
_LITERAL_PATHSPECS: Dict[str, str] = {"GIT_LITERAL_PATHSPECS": "1"}
"""Only for git calls whose pathspecs a seat or reviewer chose; capture's credential filters need magic."""
# D1. occurrences: 2 (verified: grep -cF '"--exclude-standard", "--", *declared], path' recovery.py) — :170, :468 ; REPLACE BOTH:
                    ["ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--", *declared],
                    path,
                    env_extra=_LITERAL_PATHSPECS,
# D1. occurrences: 1 (verified: grep -cF 'snapshot.base_ref, current_ref, "--", *by_path], base_cwd' recovery.py) — :1120
# D1. occurrences: 1 (verified: grep -cF '"HEAD", "--", *transfer["files"]], path' recovery.py) — :1300
#     REPLACE each the same way (list, cwd, env_extra=_LITERAL_PATHSPECS). merge-base (:1117) and all other calls unchanged.
# D1. occurrences: 1 (verified: grep -cF 'or rel.startswith(".git/") or "/.git/" in rel' recovery.py) — :1156 ; REPLACES it:
        if any(ch in rel for ch in "*?[]\\") or rel.startswith((".git/", ":")) or "/.git/" in rel or rel == ".git":

# D4. occurrences: 1 (verified: grep -cF 'def _patch_sections(layer: str, data: bytes)' recovery.py) — :202 ; BEFORE it:
_C_ESCAPES = {b"a": b"\a", b"b": b"\b", b"t": b"\t", b"n": b"\n", b"v": b"\v", b"f": b"\f", b"r": b"\r"}
_QUOTED_PATH = rb'"(?:[^"\\]|\\.)*"'

def _git_path(token: bytes) -> bytes:
    """One path as git prints it in a patch header (C-quoted or plain), minus the TAB git adds after a space."""
    token = token.rstrip(b"\t")
    if len(token) >= 2 and token.startswith(b'"') and token.endswith(b'"'):
        def _one(m: "re.Match[bytes]") -> bytes:
            esc = m.group(1)
            return bytes([int(esc, 8) & 0xFF]) if len(esc) == 3 else _C_ESCAPES.get(esc, esc)
        token = re.sub(rb"\\([0-7]{3}|.)", _one, token[1:-1], flags=re.DOTALL)
    return token

def _diff_header_paths(line: bytes) -> Optional[Tuple[bytes, bytes]]:
    """``(a, b)`` of a ``diff --git`` line, decoded, without ``a/`` / ``b/``; None when it cannot be split."""
    if not line.startswith(b"diff --git "):
        return None
    rest = line[len(b"diff --git ") :]
    m = re.fullmatch(rb"(%s) (%s|.+)|(.+?) (%s)" % (_QUOTED_PATH, _QUOTED_PATH, _QUOTED_PATH), rest, flags=re.DOTALL)
    half = len(rest) // 2
    if m:
        a, b = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
    elif len(rest) % 2 == 1 and rest[half : half + 1] == b" ":
        a, b = rest[:half], rest[half + 1 :]  # plain "a/X b/X": the same name on both sides
    else:
        return None
    a, b = _git_path(a), _git_path(b)
    return (a[2:], b[2:]) if a.startswith(b"a/") and b.startswith(b"b/") else None

# D4 _patch_sections. occurrences: 1 (verified: grep -cF 'head = chunk.split(b"\n", 1)[0].decode' recovery.py) — :208
#     and 1 (verified: grep -cF 'path = head.rsplit(" b/", 1)' recovery.py) — :216. REPLACE :208-216 with:
        head = chunk.split(b"\n", 1)[0]
        plus = re.search(rb"(?m)^\+\+\+ (.+)$", chunk)
        rename = re.search(rb"(?m)^rename to (.+)$", chunk)
        plus_path, pair = (_git_path(plus.group(1)) if plus else b""), _diff_header_paths(head)
        if plus_path.startswith(b"b/"):
            raw = plus_path[2:]
        else:
            raw = _git_path(rename.group(1)) if rename else (pair[1] if pair else head)
        path = raw.decode("utf-8", "replace")
# D4 _patch_section. occurrences: 1 (verified: grep -cF 'if chunk.split(b"\n", 1)[0] != wanted:' recovery.py) — :1219 ; REPLACE :1217-1219:
        want = rel.encode("utf-8", "surrogateescape")
        for chunk in re.split(rb"(?m)^(?=diff --git )", data):
            if _diff_header_paths(chunk.split(b"\n", 1)[0]) != (want, want):
# D4 _materialize. occurrences: 1 (verified: grep -cF 'header = f"diff --git a/{rel} b/{rel}"' recovery.py) — :1183, and 1
#     (verified: grep -cF 'header in (directory / other.blob).read_bytes()' recovery.py) — :1186 ; REPLACE :1183-1186 with:
        want = rel.encode("utf-8", "surrogateescape")
        for earlier in _PATCH_LAYER_ORDER[: _PATCH_LAYER_ORDER.index(layer)] if layer in _PATCH_LAYER_ORDER else ():
            other = next((b for b in snapshot.blobs if b.layer == earlier and b.kind == "patch"), None)
            if other is not None and any(
                _diff_header_paths(h) == (want, want)
                for h in re.findall(rb"(?m)^diff --git [^\n]*", (directory / other.blob).read_bytes())
            ):

# D5. occurrences: 1 (verified: grep -cF 'base = b""  # a file the attempt created' recovery.py) — :1194 ; REPLACE :1191-1194:
        try:
            await _git_bytes(["rev-parse", "--verify", "--quiet", f"{snapshot.base_ref}^{{commit}}"], base_cwd)
        except RecoveryCaptureError as exc:
            raise RecoveryReviewError("recovery_stale", f"{rel}: the recorded base is not a commit: {exc}") from exc
        creates = re.search(rb"(?m)^new file mode ", section) is not None
        try:
            base = await _git_bytes(["show", f"{snapshot.base_ref}:{rel}"], base_cwd)
        except RecoveryCaptureError as exc:
            if not creates:
                raise RecoveryReviewError("recovery_stale", f"{rel}: the base version cannot be read: {exc}") from exc
            base = b""  # absent at the verified base: a file the attempt created
# D3. occurrences: 1 (verified: grep -cF 'st = os.lstat(full)' recovery.py) — :490 ; REPLACES it:
                st = await asyncio.to_thread(os.lstat, full)
# D3. occurrences: 1 (verified: grep -cF 'target = os.readlink(full)' recovery.py) — :495 ; REPLACES it:
                target = await asyncio.to_thread(os.readlink, full)
# D3. occurrences: 1 (verified: grep -cF 'if dest.exists() or dest.is_symlink():' recovery.py) — :1165 ; REPLACES it:
        if await asyncio.to_thread(os.path.lexists, dest):
# D3 _inventory. occurrences: 1 (verified: grep -cF '    h = hashlib.sha256()' recovery.py) — :174, through '    return h.hexdigest()'
#     (occurrences: 1) — :182. MOVE :174-182 into the helper below; REPLACE them with:
    return await asyncio.to_thread(_stat_digest_sync, path, head, index, names)
# The helper goes BEFORE "async def _inventory(path: str, declared: Sequence[str]) -> str:" (occurrences: 1) — :158
def _stat_digest_sync(path: str, head: bytes, index: bytes, names: Set[str]) -> str:
    """Digest of HEAD, the index and the lstat of every name (blocking; called through ``asyncio.to_thread``)."""
    # FILL IN: the moved lines :174-182, unchanged (AC-3)

# D6. occurrences: 1 (verified: grep -cF 'if receipt.decision == "discard":' recovery.py) — :900 ; BEFORE it:
            # decision.json is written before the hold is released. If the release fails, the hold stays held and an
            # identical replay returns the stored receipt and retries the release, so this order is safe.
```
**Why**: one parser for every header site; literal pathspecs only where a seat or reviewer chose the paths.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` (MODIFY)
Append the five tests after the last test (TASK-6594..6596 append too; keep theirs). Reuse `_init_repo`, `_git`,
`_tree_bytes`, `_read_all`, `_decide`, `_patch_attempt`, `OWNER`, `UID`.

### FILL IN checklist
- [ ] `_stat_digest_sync` body: the moved lines, unchanged (AC-3)
- [ ] the five test bodies, as their docstrings say (AC-1 to AC-5)

---

## Acceptance Criteria

- [ ] AC-1 `_unsafe_reason` refuses a leading `:`; only the four seat-path calls pass `env_extra=_LITERAL_PATHSPECS`; capture's
      magic filters still work (`test_tracked_credentials_never_enter_patches` green).
- [ ] AC-2 The docstring matches symlink behaviour; reusing an outside-root symlink is refused, nothing lands outside the candidate.
- [ ] AC-3 `grep -nE 'os\.(lstat|readlink)\(' recovery.py` matches only inside `_stat_digest_sync`; `_materialize` drops `is_symlink()`.
- [ ] AC-4 All three header sites decode quoted and TAB-suffixed paths via `_diff_header_paths`; non-ASCII and spaced paths transfer.
- [ ] AC-5 `_materialize`: a base that is not a commit → `recovery_stale`; a `git show` failure without `new file mode` → `recovery_stale`.
- [ ] AC-6 The D6 comment is present; every existing test stays green; Validation Commands pass; `ruff check` is clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py
def test_unsafe_reason_rejects_pathspec_magic():
    """":!x", ":(exclude)x" and ":x" are refused; "a:b" is allowed. Fails on dev."""
async def test_quoted_non_ascii_path_transfers(tmp_path):
    """core.quotePath true: staged "é.txt" and unstaged "a b.txt" preview by real name and transfer. Fails on dev."""
async def test_materialize_bad_base_ref_is_refused(tmp_path):
    """Staged new file, base_ref "0" * 40: recovery_stale, nothing written; the real base writes it. Fails on dev."""
async def test_outside_symlink_never_materialized_outside_candidate(tmp_path):
    """Reusing an outside-root symlink is refused, outside dir unchanged; excluding it transfers the file. Green on dev."""
async def test_literal_pathspecs_scoped_to_seat_paths(tmp_path, monkeypatch):
    """Spy _git_bytes: ls-files --ignored / diff --name-only carry GIT_LITERAL_PATHSPECS; filter diffs do not. Fails on dev."""
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug sdd-coder-engine-tech-debt-2 --feature-id FEAT-1050`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/sdd-coder-engine-tech-debt-2.json`
4. **Verify the Codebase Contract** before writing ANY code; if anything changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint, complete every `# FILL IN:` marker, never change a
   signature or path the blueprint fixes
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close <TASK-ID> sdd-coder-engine-tech-debt-2 verified`
   (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6597
- Feature: sdd-coder-engine-tech-debt-2
- Implementation SHA: 2764eaeeec93712b53e36bbaee42e670d3fb58e2
- Closed at (UTC): 2026-12-19T02:03:33+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: ergo · Backend: nova · Model: us.amazon.ergo-1.0 · Attempts: 1 · Duration: 395s · Tokens: 2683179 in / 42371 out |
