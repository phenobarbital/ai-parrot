# TASK-6804: Implement `<NNN>` Path Placeholder Matcher & Fidelity Gate

**Feature**: FEAT-1085 — Fidelity Gate `<NNN>` Migration Placeholder Support
**Spec**: `sdd/specs/fixgroup-7f66aefbd89a.spec.md`
**Discovered-from**: `issue:4eb8fe5cb5db`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Implements Spec §3 Module 1 (`issue:4eb8fe5cb5db`, AC 1–6). `check_fidelity` in `fidelity.py` currently checks `p not in set(expected)`, rejecting tasks that declare numbered migrations as `migrations/<NNN>_name.sql` once the coder writes `migrations/201_name.sql`. This task creates the single pure placeholder-validation and 1-to-1 matching layer in `fidelity.py` that every downstream consumer imports.

---

## Scope

**Ladder**: R7 · reuses `is_protected_sdd_path` (`fidelity.py:27`) and `is_protected_agent_config` (`protected_paths.py:22`); Does NOT Exist `parrot.flows.dev_loop.sdd_coder.fidelity.match_declared_paths` · est. 85 LOC

- Add `PATH_PLACEHOLDER_TOKEN = "<NNN>"` and six pure stdlib helpers to `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py`:
  - `has_path_placeholder(path: str) -> bool`
  - `validate_path_placeholder(path: str) -> Optional[str]`
  - `matches_declared_path(declared: str, candidate: str) -> bool`
  - `match_declared_paths(expected: Sequence[str], candidates: Sequence[str]) -> Dict[str, str]`
  - `partition_declared_paths(declared: Sequence[str]) -> Tuple[List[str], List[str]]`
  - `is_declared_path(path: str, declared: Sequence[str]) -> bool`
- Update `check_fidelity(expected, changed)` to use `match_declared_paths(expected, changed)` so:
  - `<NNN>` in the file name matches `[0-9]+` (ASCII digits only, `re.ASCII`), keeping all other characters and parent directories exact.
  - Directory-component `<NNN>` and multiple `<NNN>` tokens in one file name are never treated as wildcards (`validate_path_placeholder` returns an error string).
  - Exact declarations match first and never consume a placeholder slot.
  - Each placeholder entry matches at most one unique changed file (1-to-1 matching; delivering two matching files for one placeholder fails fidelity).
  - Protected paths (`sdd/tasks/`, `sdd/ledger/`, `is_protected_agent_config`) remain refused (`ok=False`) even if matched by a placeholder, while preserving existing `r.unexpected == []` semantics for exact protected declarations.
- Add unit tests in `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py` covering match, wrong name, two files for one placeholder, exact-wins, non-digits and Unicode digits, directory placeholder, multiple `<NNN>` tokens, and protected paths.

**NOT in scope**: Engine/recovery consumers (`TASK-6805`), complexity/antigravity consumers (`TASK-6806`), task-graph/lint/finalize consumers (`TASK-6807`), template/workflow docs (`TASK-6808`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` | MODIFY | Add `<NNN>` helpers and update `check_fidelity` |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py` | MODIFY | Add `<NNN>` placeholder unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop.protected_paths import is_protected_agent_config  # verified: packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:22
from parrot.flows.dev_loop.sdd_coder.fidelity import (  # verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:23,27,32,43,70
    PROTECTED_SDD_PREFIXES,
    FidelityReport,
    check_fidelity,
    is_protected_sdd_path,
    parse_task_files,
)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py
PROTECTED_SDD_PREFIXES: tuple[str, ...] = ("sdd/tasks/", "sdd/ledger/")  # line 23
def is_protected_sdd_path(path: str) -> bool: ...  # line 27
class FidelityReport(BaseModel):  # line 32
    ok: bool
    expected: List[str]
    changed: List[str]
    unexpected: List[str]
    sdd_touched: List[str]
    host_protected: List[str]
def parse_task_files(task_md: str) -> List[str]: ...  # line 43
def check_fidelity(expected: List[str], changed: List[str]) -> FidelityReport: ...  # line 70
```

### Does NOT Exist
- ~~`parrot.flows.dev_loop.sdd_coder.fidelity.resolve_task_files`~~ — does not exist; use `match_declared_paths` / `partition_declared_paths`.
- ~~`FidelityReport.matched`~~ — do not add new fields to `FidelityReport`; keep existing schema unchanged.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#check_fidelity"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
- Standard library only (`re`, `posixpath`, `typing.Dict`, `typing.List`, `typing.Optional`, `typing.Sequence`, `typing.Tuple`).
- Compile placeholder regex with `re.escape(before) + r"[0-9]+" + re.escape(after)` anchored `^...$` with `re.ASCII` on the filename only, after confirming parent directory equality (`posixpath.dirname(declared) == posixpath.dirname(candidate)`).
- Keep `match_declared_paths` deterministic: exact declarations match first; remaining unique candidates (in input order) match placeholder slots 1-to-1 (use augmenting-path DFS over placeholder slots so overlapping patterns still find a maximum 1-to-1 assignment without changing earlier-file precedence).

### Key Constraints
- Never treat `*`, `?`, `[`, `]`, `{`, `}` as wildcards (`re.escape` everything except the single `<NNN>` token).
- Never accept non-ASCII digits (`\d` without `re.ASCII` matches Arabic-Indic `٢`; use `[0-9]+` with `re.ASCII`).
- Never mutate `expected` or `changed` inputs.

---

## Implementation Blueprint

### Steps (in order)
1. Add `PATH_PLACEHOLDER_TOKEN` and the six pure helpers (`has_path_placeholder`, `validate_path_placeholder`, `matches_declared_path`, `match_declared_paths`, `partition_declared_paths`, `is_declared_path`) to `fidelity.py` — *why*: centralizes all `<NNN>` rules so downstream modules cannot drift.
2. Update `check_fidelity` to compute `matched = match_declared_paths(expected, changed)` and use `p not in matched` — *why*: preserves exact protected-path reporting while enforcing exact-first 1-to-1 placeholder matching.
3. Append unit tests in `test_fidelity.py` covering every AC 1–6 case — *why*: locks in edge cases (Unicode digits, two files, exact wins, directory placeholder, protected paths).

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def check_fidelity(expected: List[str], changed: List[str]) -> FidelityReport:' packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py)
# BEFORE `def check_fidelity(expected: List[str], changed: List[str]) -> FidelityReport:` (verified: fidelity.py:70)
PATH_PLACEHOLDER_TOKEN: str = "<NNN>"


def has_path_placeholder(path: str) -> bool:
    """Return True when ``path`` contains the literal ``<NNN>`` token."""
    return PATH_PLACEHOLDER_TOKEN in path


def validate_path_placeholder(path: str) -> Optional[str]:
    """Validate ``<NNN>`` placement: allowed at most once, in the file name only.

    Returns:
        ``None`` when valid (including paths without ``<NNN>``), else an error message.
    """
    # FILL IN: split parent/filename with posixpath.split; reject <NNN> in parent or count > 1 in filename — bounded by AC 1, AC 2
    raise NotImplementedError


def _compile_placeholder(declared: str) -> Optional[Tuple[str, re.Pattern[str]]]:
    """Compile a valid placeholder declaration into ``(parent_dir, filename_pattern)``, or ``None``."""
    # FILL IN: return None unless has_path_placeholder(declared) and validate_path_placeholder(declared) is None; escape literal prefix/suffix around <NNN> with [0-9]+ and re.ASCII — bounded by AC 1, AC 2
    raise NotImplementedError


def matches_declared_path(declared: str, candidate: str) -> bool:
    """Return True when concrete ``candidate`` matches ``declared``."""
    # FILL IN: exact match when _compile_placeholder is None; else parent equality and pattern.fullmatch(filename) — bounded by AC 1, AC 2
    raise NotImplementedError


def match_declared_paths(expected: Sequence[str], candidates: Sequence[str]) -> Dict[str, str]:
    """Match unique ``candidates`` against ``expected`` (exact wins; 1-to-1 per placeholder)."""
    # FILL IN: partition exact vs valid placeholders; assign exact matches first; assign remaining unique candidates via 1-to-1 augmenting-path matching so each placeholder matches at most one candidate — bounded by AC 3, AC 4
    raise NotImplementedError


def partition_declared_paths(declared: Sequence[str]) -> Tuple[List[str], List[str]]:
    """Split ``declared`` into ``(exact_paths, placeholder_paths)`` preserving order."""
    exact: List[str] = []
    placeholders: List[str] = []
    for path in declared:
        (placeholders if has_path_placeholder(path) else exact).append(path)
    return exact, placeholders


def is_declared_path(path: str, declared: Sequence[str]) -> bool:
    """Return True when concrete ``path`` matches any entry in ``declared``."""
    return any(matches_declared_path(entry, path) for entry in declared)


def check_fidelity(expected: List[str], changed: List[str]) -> FidelityReport:
    """ok ⇔ changed matches expected (exact-first, 1-to-1 per `<NNN>`), and no protected sdd/ or agent config."""
    matched = match_declared_paths(expected, changed)
    unexpected = [p for p in changed if p not in matched]
    sdd_touched = [p for p in changed if p.startswith("sdd/") and (p not in matched or is_protected_sdd_path(p))]
    host_protected = [p for p in changed if is_protected_agent_config(p)]
    return FidelityReport(
        ok=not unexpected and not sdd_touched and not host_protected,
        expected=list(expected),
        changed=list(changed),
        unexpected=unexpected,
        sdd_touched=sdd_touched,
        host_protected=host_protected,
    )
```
**Why**: Keeping all `<NNN>` validation and 1-to-1 matching in `fidelity.py` ensures every consumer shares identical rules, exact declarations never consume placeholder slots, and protected paths always fail `ok` while preserving existing `FidelityReport` fields.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def test_unparsable_delivery_is_not_labelled_a_banned_import(tmp_path):' packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py)
# AFTER the end of `test_unparsable_delivery_is_not_labelled_a_banned_import` (verified: test_fidelity.py:134)
# FILL IN: add unit tests for match, wrong name, two files for one placeholder, exact wins over placeholder,
# non-digits and Unicode digits, directory placeholder rejected, multiple <NNN> rejected, protected paths
# (sdd/tasks/<NNN>.md, sdd/ledger/<NNN>.jsonl, .claude/agents/<NNN>.md), and partition_declared_paths — bounded by AC 1–6.
```
**Why**: Verifies every acceptance criterion of the core matcher directly without subprocess overhead.

### FILL IN checklist
- [ ] `fidelity.py::validate_path_placeholder` — reject `<NNN>` in directory components or appearing more than once in filename; bounded by AC 1, AC 2
- [ ] `fidelity.py::_compile_placeholder` & `matches_declared_path` — match `[0-9]+` with `re.ASCII`, exact parent & escaped literal name parts; bounded by AC 1, AC 2
- [ ] `fidelity.py::match_declared_paths` — exact-first precedence and 1-to-1 bipartite slot matching; bounded by AC 3, AC 4
- [ ] `test_fidelity.py` — unit tests for all AC 1–6 cases

---

## Acceptance Criteria

- [ ] AC 1: `migrations/<NNN>_name.sql` matches `migrations/201_name.sql` and rejects wrong name/directory.
- [ ] AC 2: Non-digits, Unicode digits, globs, directory `<NNN>`, and multiple `<NNN>` tokens are rejected.
- [ ] AC 3: One placeholder matches at most one changed file (two files fail `check_fidelity`).
- [ ] AC 4: Exact declaration wins over placeholder without consuming the placeholder slot.
- [ ] AC 5: Protected paths (`sdd/tasks/`, `sdd/ledger/`, `.claude/agents/`) stay refused even if matched by `<NNN>`.
- [ ] AC 6: `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py -q` passes with zero ruff errors.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py -q`

---

## Agent Instructions

1. Work in the feature worktree (`feat-FEAT-1085-fixgroup-7f66aefbd89a`).
2. Implement the blueprint in `fidelity.py` and tests in `test_fidelity.py`.
3. Run `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py -q` and `ruff check packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py`.
4. Commit only the two files listed above.

---

## Completion Note


- Task: TASK-6804
- Feature: fixgroup-7f66aefbd89a
- Implementation SHA: 30c9eb47754f85852d3446107eef3bbf0620efb2
- Closed at (UTC): 2026-12-23T16:40:40+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 175.55s · Tokens: 431686/9274 |
