# TASK-6096: Re-vendor the FilterBar golden to svelte with an equality check (M7)

**Feature**: FEAT-967 — A2UI FilterBar catalog gate (`filterbar-v2`)
**Spec**: `sdd/specs/a2ui-filterbar-catalog-gate.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6093
**Assigned-to**: unassigned

---

## Context

navigator-svelte FEAT-1078 and ai-parrot share **one** FilterBar golden (Decisions `filterbar-golden-shared`),
the same way FEAT-950 shares the cross-filter golden. `revendor.py --target svelte` must also write the FilterBar
of `EXAMPLES["filterbar_derived"]` to svelte's `__fixtures__/filterbar-derived.json`, and must **refuse** —
exit 1, nothing written anywhere in the target — when a different file is already there, because a mismatch
means the two repositories disagree on the contract. `--target report-builder` is unchanged: the example
travels as `valid/filterbar_derived.json` with the other fixtures. Spec §3 Module 7, AC16.

---

## Scope

**Ladder**: M7 — R6 · reuses `revendor` (`revendor.py:135`), shared-golden pattern (`SHARED_GOLDEN :42`, write `:161-163`) · est. ~30 LOC

- Add `SVELTE_FILTERBAR_GOLDEN = ("filterbar_derived", f"{_SVELTE_A2UI}/__fixtures__/filterbar-derived.json")` and `filterbar_golden() -> dict[str, Any]`.
- In `revendor()`, for `target == "svelte"`, run the equality check **before any write**: if the file exists and its parsed JSON differs from `filterbar_golden()`, raise `SystemExit(1)` after printing both paths to stderr (the script's existing message pattern). After the existing shared-golden write, write the file as `json.dumps(golden, indent=2, sort_keys=True) + "\n"`.
- Test `test_revendor_filterbar_golden` in `test_export_artifact.py`.

**NOT in scope**: running git in the target (never); report-builder layout; the `degrades` per phase entry (spec Deferred).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `scripts/a2ui/revendor.py` | MODIFY | golden constant, helper, pre-write check, write |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py` | MODIFY | `test_revendor_filterbar_golden` |

---

## Codebase Contract (Anti-Hallucination)

Re-verified on `origin/dev` @ `b099654e9f`.

### Verified Imports
```python
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES   # verified: scripts/a2ui/revendor.py:29
import json, sys                                                         # verified: revendor.py:21, :23
from typing import Any                                                   # verified: revendor.py:26
# tests: revendor is loaded by path — `_revendor()` helper at test_export_artifact.py:198
```

### Existing Signatures to Use
```python
# scripts/a2ui/revendor.py
_SVELTE_A2UI = "src/lib/components/agents/canvas/a2ui"                                    # :36
TARGETS = {"svelte": {"schema": f"{_SVELTE_A2UI}/schema", "fixtures": f"{_SVELTE_A2UI}/__fixtures__/agent-output"}, ...}  # :37-41
SHARED_GOLDEN = ("cross_filter", "interactions-agent-authored.json")                     # :42
def revendor(target: str, root: Path, subdir: str | None = None) -> None:                 # :135 — `_layout` :137; first write is schema_dir.mkdir (:138)
    if target == "svelte":                                                                # :161
        shared = fixtures_dir / SHARED_GOLDEN[1]                                          # :162
        shared.write_bytes((fixtures_dir / "valid" / f"{SHARED_GOLDEN[0]}.json").read_bytes())   # :163
def main(argv=None) -> int:                                                               # :169 — prints "revendor: …" to stderr and returns 1 on a bad --path
# packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py
def _revendor():                                                                          # :198 (importlib by path)
```
The svelte golden path is the checkout root + `src/lib/components/agents/canvas/a2ui/__fixtures__/filterbar-derived.json` (spec M7), i.e. **one level above** the `agent-output` fixtures dir.

### Does NOT Exist
- ~~`SVELTE_FILTERBAR_GOLDEN`, `filterbar_golden`~~ — created here.
- ~~A `filterbar-derived.json` in this repository~~ — it exists only in the svelte target.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "scripts/a2ui/revendor.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:scripts/a2ui/revendor.py#revendor",
    "sym:scripts/a2ui/revendor.py#SHARED_GOLDEN",
    "sym:scripts/a2ui/revendor.py#main"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add the constant and helper — *why*: the golden is derived from `EXAMPLES`, never hand-copied.
2. Add the pre-write check at the top of `revendor()` — *why*: "a different existing file → exit 1 and **no** file in the tree changed" (AC16), so it must run before `schema_dir.mkdir` and the artifact copies.
3. Add the write after the shared golden; write the test; run the Validation Commands.

### `scripts/a2ui/revendor.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'SHARED_GOLDEN = ("cross_filter", "interactions-agent-authored.json")' scripts/a2ui/revendor.py)
# AFTER — insert below that line (:42)
#: FEAT-967: the FilterBar shared with navigator-svelte FEAT-1078 (example name, path under the svelte checkout).
SVELTE_FILTERBAR_GOLDEN = ("filterbar_derived", f"{_SVELTE_A2UI}/__fixtures__/filterbar-derived.json")


def filterbar_golden() -> dict[str, Any]:
    """The FilterBar component of ``EXAMPLES['filterbar_derived']`` (the svelte golden)."""
    components = EXAMPLES[SVELTE_FILTERBAR_GOLDEN[0]]["surface"]["createSurface"]["components"]
    return next(c for c in components if c.get("component") == "FilterBar")
```
```python
# in revendor(), first statement block (before `schema_dir, fixtures_dir = _layout(...)` at :137)
    if target == "svelte":
        golden_path = root / SVELTE_FILTERBAR_GOLDEN[1]
        if golden_path.is_file():
            # FILL IN: parse golden_path; on json error or inequality with filterbar_golden(): print
            #   f"revendor: {golden_path} differs from ai-parrot's filterbar_derived golden (guide_examples.py); "
            #   "nothing was written" to stderr and raise SystemExit(1)
            ...
```
```python
# occurrences: 1 (verified: grep -c '        shared.write_bytes((fixtures_dir / "valid" / f"{SHARED_GOLDEN\[0\]}.json").read_bytes())' scripts/a2ui/revendor.py)
# AFTER — insert below that line (:163), inside the same `if target == "svelte":` block
        golden_path = root / SVELTE_FILTERBAR_GOLDEN[1]
        golden_path.parent.mkdir(parents=True, exist_ok=True)
        golden_path.write_text(json.dumps(filterbar_golden(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
```
**Why**: `SystemExit(1)` is what `main()` returns as the process status (the existing `--subdir` errors use the
same mechanism), and the check precedes every write so a refused run leaves the target untouched.

### FILL IN checklist
- [ ] mismatch branch; bounded by AC16.
- [ ] test body.

---

## Acceptance Criteria

- [ ] AC16: `--target svelte` writes `a2ui/__fixtures__/filterbar-derived.json` equal to the golden; an existing equal file is accepted; a different existing file → exit 1 and no file in the target tree changed; `--target report-builder` vendors `valid/filterbar_derived.json` with the artifact.
- [ ] Never runs git; `ruff check scripts/a2ui/revendor.py` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py -q`

---

## Test Specification

```python
# append to packages/ai-parrot/tests/outputs/a2ui/catalog/test_export_artifact.py
def test_revendor_filterbar_golden(tmp_path: Path):
    mod = _revendor()
    # FILL IN: (1) mod.revendor("svelte", tmp_path) → file exists and json equals mod.filterbar_golden();
    # (2) second run with the equal file → no error; (3) overwrite the file with a different FilterBar, snapshot
    #   every file's bytes under tmp_path, run → SystemExit with code 1, snapshot unchanged;
    # (4) mod.revendor("report-builder", tmp_path, "rb") → rb/__fixtures__/agent-output/valid/filterbar_derived.json exists.
    ...
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-filterbar-catalog-gate --feature-id FEAT-967 --spec sdd/specs/a2ui-filterbar-catalog-gate.spec.md --index sdd/tasks/index/a2ui-filterbar-catalog-gate.json`).
2. Read the spec; check TASK-6093 is `done` in `sdd/tasks/index/a2ui-filterbar-catalog-gate.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/ai-parrot/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists. Do not run the script against a real svelte or report-builder checkout here — TASK-6098 does that.
7. Close with `parrot sdd task close TASK-6096 a2ui-filterbar-catalog-gate verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-04
**Notes**: revendor.py writes svelte __fixtures__/filterbar-derived.json after a pre-write equality check (exit 1, nothing written on mismatch); report-builder unchanged. 24 passed.

**Deviations from spec**: none
