---
type: feature
base_branch: dev
projects:
  - ai-parrot
  - dev-loop
tags:
  - sdd-coder
  - complexity
  - seat-routing
  - ruff
docs:
  policy: required
  pages:
    - wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md
  api_modules:
    - parrot.flows.dev_loop.sdd_coder.complexity_collectors
---

# Feature Specification: sdd-coder cyclomatic metric scoped to the task's contract symbols

**Feature ID**: FEAT-1017
**Date**: 2026-12-12
**Author**: Jesus Lara
**Status**: approved
**Target version**: 3.1.0
**Discovered-from**: `issue:6283a59cac5d`

---

## 1. Motivation & Business Requirements

### Problem Statement

`_collect_ruff_cyclomatic` (`complexity_collectors.py:350`) runs
`ruff check --select C901 --config lint.mccabe.max-complexity=0` over every Python file a task
declares as `MODIFY` and reports the **maximum over every function in those files**
(`max_complexity = max(complexities) if complexities else 0`, line 505). It never looks at which
functions the task touches.

`cyclomatic_max >= 21` is a hard limit in `ComplexityPolicy.hard_limits`: the task is classified
`complex` and can only be dispatched to a seat in `complexity.strong_models`. So any edit to a file
that holds one function of complexity 21 or more is routed to a strong seat, even when the task
changes an unrelated five-line helper in the same file.

Measured on the last 60 recorded executions (`artifacts/logs/sdd-coder-usage/executions/`):
49 of 123 `complex` classifications came from `hard_limit_cyclomatic_max`. In FEAT-1010,
TASK-6356, TASK-6357 and TASK-6358 were `complex` for this reason alone (file maxima 22, 29, 43).

The task's Complexity Contract already declares `contract_symbols`
(`sym:<repo-relative-path>#<qualname>`), the same list the blast-radius collector uses, and every
C901 diagnostic carries the function's file and line. The collector has what it needs to measure
the functions the task declares instead of the whole file.

### Goals

- G1. For a `MODIFY` Python file with at least one function declared in `contract_symbols`,
  `cyclomatic_max` counts only the C901 values of the declared functions (a declared class covers
  its methods; a declared function covers its nested functions).
- G2. For a `MODIFY` Python file with no usable declaration, the collector keeps today's
  behaviour (maximum over the whole file). This is the conservative direction: it can only route
  a task to a stronger seat, never to a weaker one.
- G3. The evidence details record both the counted values and the whole-file maximum, and which
  rule applied to each file, so a routing decision can be audited afterwards.
- G4. Every existing `cyclomatic_max` state (`unknown` for unsupported languages, syntax errors,
  Ruff failures and timeouts; `not_applicable` for documentation/configuration) is unchanged.

### Non-Goals (explicitly out of scope)

- The thresholds in `ComplexityPolicy` (`cyclomatic_max >= 21`, `blast_symbols >= 30`,
  `downstream_tasks >= 5`). This spec changes what is measured, not where the lines are.
- The `downstream_tasks >= 5` hard limit. It is a separate policy question.
- A language server (LSP / pyright). The contract symbols and the Ruff diagnostics are enough.
- Measuring the functions a task *actually changed* from a diff. The metric is computed before
  any coder is dispatched; there is no diff yet.
- Deferred: scoping for non-Python languages — worth building when Ruff-equivalent per-function
  complexity is collected for another language; today those targets are `unknown`.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:0b11116b7ebcdd476f9e7efbe860d700ed8ca440d9eeb364e62aa41282fdfc3d evaluation_digest=sha256:56de636917aa19df0d024ca0a8c571d730c3451c9fdfb5bddd36d562703d0d99 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One module changes: `complexity_collectors.py`. After Ruff's JSON is parsed and the syntax-error
check has passed, the collector no longer appends every C901 value to one list. It hands the C901
diagnostics, the worktree and the contract to a new synchronous helper, run through
`asyncio.to_thread` because it reads the `MODIFY` files.

For each Python `MODIFY` target the helper applies these rules, in order:

1. **Declared qualnames.** From `contract.contract_symbols`, keep the entries whose path part is
   exactly this target's path; the qualname is the text after `#`. `contract_symbols is None`
   (legacy task) declares nothing.
2. **No declaration for this file → rule `file`.** Every C901 value of the file counts.
3. **Map diagnostics to qualnames.** Parse the file with `ast` and build a `line → dotted
   qualname` map of every `def` / `async def` (`Class.method`, `outer.inner`; no `<locals>`
   segment). A C901 diagnostic's `location.row` is the `def` line, the same line `ast` reports as
   `lineno` (verified against the installed Ruff, including decorated, async and nested
   functions).
4. **In scope.** A diagnostic is in scope when its qualname equals a declared qualname or starts
   with a declared qualname followed by `.`.
5. **Fallback to rule `file`** for this file when the file cannot be read or parsed, when any of
   its diagnostics has no row or maps to no `def`, or when no diagnostic is in scope (the declared
   symbols are constants, aliases or a class without methods).
6. **Otherwise rule `symbols`.** Only the in-scope values count.

A diagnostic whose `filename` matches no `MODIFY` target always counts (rule `file`).
`cyclomatic_max` is the maximum of the counted values over all files, `0` when there are none —
the same reduction as today, over a narrower list.

### Component Diagram
```
_collect_ruff_cyclomatic
   │  ruff check --select C901 … <python MODIFY paths>
   │  json.loads → syntax-error check (unchanged)
   └─→ asyncio.to_thread(_scope_cyclomatic_values, worktree, c901_diagnostics, contract)
            ├─→ _declared_qualnames(contract_symbols, path)
            └─→ _function_qualnames(source)          (ast)
       ⇒ counted values, per-file rule, whole-file maximum
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `_collect_ruff_cyclomatic` | modified | calls the new helper in place of the inline loop |
| `ComplexityContract.contract_symbols` | read | same field the blast collector reads |
| `evaluate_complexity` (`complexity.py`) | none | still reads `cyclomatic_max.value`; unchanged |
| `MetricEvidence` | none | no schema change; `reason` text gains a suffix |

### Data Models

No model changes. The fifth element of the collector's return tuple (the details dict) carries:

```python
{
    "cyclomatic_values": [3, 7],          # the values that were counted (meaning unchanged: max() of this list is the metric)
    "cyclomatic_file_max": 30,            # maximum over every function of every MODIFY file
    "cyclomatic_scope": {"pkg/a.py": "symbols", "pkg/b.py": "file"},
}
```

### New Public Interfaces

None. The three new functions are module-private.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Scoped cyclomatic measurement | R7 | `ast` (standard library) for the line→qualname map; `ComplexityContract.contract_symbols` — verified: `complexity_models.py:80`; `asyncio.to_thread` (standard library). Nothing maps a C901 diagnostic to a qualname: Does NOT Exist `_function_qualnames` (query: `grep -rn "def _function_qualnames\|def _scope_cyclomatic" packages/ai-parrot/src/`) | G1–G4, AC1–AC7 | 3 private functions, 1 changed call site | ~75 |
| M2: Documentation | R6 | `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:304` — existing scoring table | AC8 | one table cell and one short paragraph | ~8 |

Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 1 · deferred 1 · est. new LOC ~83

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Scoped cyclomatic measurement | no | — | the helper bodies are logic, not mechanical transcription |
| M2: Documentation | no | — | prose |

### Module 1: Scoped cyclomatic measurement
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py`
- **Responsibility**: count only the C901 values of the functions the task's contract declares,
  per the six rules in §2; record the whole-file maximum and the rule used per file.
- **Depends on**: existing `_collect_ruff_cyclomatic`, `ComplexityContract`
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py
  # (modifies; new helpers go immediately above `def _read_bounded(`, line 1204)

  def _function_qualnames(source: str) -> Dict[int, str]:
      """Map the line of every `def` / `async def` in `source` to its dotted qualname.

      Methods are `Class.method`, nested functions `outer.inner` (no `<locals>` segment).
      Raises `SyntaxError` when `source` does not parse.
      """

  def _declared_qualnames(contract_symbols: Optional[Tuple[str, ...]], path: str) -> Tuple[str, ...]:
      """Return the qualnames `contract_symbols` declares for the file `path`.

      An entry is `sym:<repo-relative-path>#<qualname>`; only entries whose path part equals
      `path` exactly are returned. `None` and malformed entries yield nothing.
      """

  def _scope_cyclomatic_values(
      worktree: Path, diagnostics: List[dict], contract: ComplexityContract
  ) -> Tuple[List[int], int, Dict[str, str]]:
      """Select the C901 values that count for the task.

      Returns `(counted_values, file_max, scope_by_path)`: the values of the functions the
      contract declares (rule `"symbols"`) or of the whole file (rule `"file"`), the maximum
      over every C901 value seen, and the rule applied to each MODIFY Python path. Never
      raises: an unreadable or unparseable file, or a diagnostic that cannot be mapped,
      falls back to rule `"file"` for that file. Blocking (reads files): call through
      `asyncio.to_thread`.
      """
  ```

### Module 2: Documentation
- **Path**: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
- **Responsibility**: state that the cyclomatic signal is measured over the functions declared in
  `contract_symbols`, with the whole-file fallback and the audit fields.
- **Depends on**: Module 1

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_function_qualnames_methods_nested_async_decorated` | M1 | line→qualname for a method, a nested function, an `async def` and a decorated function |
| `test_declared_qualnames_filters_by_exact_path` | M1 | only entries for the given path; `None`, other paths and entries without `#` yield nothing |
| `test_cyclomatic_scoped_to_declared_function` | M1 | file holds `small` (3) and `huge` (30); contract declares `small` → value 3, `cyclomatic_file_max` 30, scope `symbols` |
| `test_cyclomatic_declared_class_covers_methods` | M1 | declaring `Klass` counts `Klass.a` and `Klass.b`, not a module-level function |
| `test_cyclomatic_declared_function_covers_nested` | M1 | declaring `outer` counts `outer.inner` |
| `test_cyclomatic_file_rule_when_no_symbol_for_file` | M1 | symbols declared only for another file, and `contract_symbols=()` → whole-file maximum, scope `file` |
| `test_cyclomatic_file_rule_when_contract_symbols_none` | M1 | legacy contract → whole-file maximum |
| `test_cyclomatic_file_rule_when_declared_symbol_is_not_a_function` | M1 | declared a module constant → whole-file maximum |
| `test_cyclomatic_file_rule_when_file_unreadable` | M1 | MODIFY path missing from the worktree → whole-file maximum, no exception |
| `test_cyclomatic_mixed_files_takes_max_of_counted_values` | M1 | file A scoped (4), file B unscoped (12) → value 12; scope map has both rules |
| `test_cyclomatic_absolute_filename_is_matched_to_target` | M1 | diagnostic `filename` absolute under the worktree is matched to the relative target path |

### Integration Tests
| Test | Description |
|---|---|
| `test_cyclomatic_scope_with_real_ruff` | no mock: a real file in `tmp_path`, the real `ruff` binary; skipped when `ruff` is not on `PATH`. Pins that the diagnostic row is the `def` line |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity.py
markers: none

### Test Data / Fixtures
```python
# Mocked-Ruff tests write the source file under tmp_path (the helper reads it with ast) and
# patch `_run_subprocess` with a SubprocessResult whose stdout is a JSON array of
# {"code": "C901", "message": "`name` is too complex (N > 0)", "filename": "<path>",
#  "location": {"row": <def line>, "column": 5}} — the shape the installed Ruff prints.
```

---

## 5. Acceptance Criteria

- [ ] AC1. A task whose contract declares `sym:<file>#small`, for a `MODIFY` file that also holds
      a function of complexity 30, gets `cyclomatic_max.value == 3` (the value of `small`).
- [ ] AC2. A declared class counts all of its methods; a declared function counts its nested
      functions.
- [ ] AC3. With `contract_symbols` `None`, `()`, or holding no entry for a `MODIFY` file, that
      file's value is the whole-file maximum, exactly as before this change.
- [ ] AC4. A declared symbol that is not a function, an unreadable or unparseable file, and a
      diagnostic that cannot be mapped all fall back to the whole-file maximum; the collector
      never raises and never reports a lower value than rule `symbols` would.
- [ ] AC5. The details dict holds `cyclomatic_values` (counted values), `cyclomatic_file_max`
      and `cyclomatic_scope` (`{path: "symbols" | "file"}`).
- [ ] AC6. `cyclomatic_max.reason` still starts with
      `Maximum cyclomatic complexity from Ruff C901 analysis`.
- [ ] AC7. Every pre-existing test in `test_complexity_collectors.py` and `test_complexity.py`
      passes unmodified.
- [ ] AC8. `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` describes the scoped
      measurement, the fallback and the audit fields (`parrot sdd techwiki check`).
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds).
- [ ] `ruff check` and `black --check` (line length 120) are clean on the changed Python files.

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> This section is the single source of truth for what exists in the codebase.

### Verified Imports
```python
# already imported at the top of complexity_collectors.py (lines 10-26)
import asyncio
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from parrot.flows.dev_loop.sdd_coder.complexity_models import (
    ComplexityAssessment, ComplexityContract, ComplexityEvidence, ComplexityPolicy, MetricEvidence,
)

# NOT yet imported there — add it:
import ast

# tests (packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py:13-27)
from parrot.flows.dev_loop.sdd_coder.complexity_collectors import _collect_ruff_cyclomatic, SubprocessResult
from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityContract, ComplexityPolicy, ComplexityTarget
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py
async def _collect_ruff_cyclomatic(                      # line 350
    worktree: Path, contract: ComplexityContract, policy: ComplexityPolicy, semaphore: asyncio.Semaphore
) -> Tuple[Dict[str, MetricEvidence], Dict[str, Optional[str]], Dict[str, str], Dict[str, str], Dict[str, object]]: ...
#   line 495: `if diagnostic.get("code") == "C901":`  — inline loop to replace
#   line 505: `max_complexity = max(complexities) if complexities else 0`
#   line 512: `reason="Maximum cyclomatic complexity from Ruff C901 analysis",`
#   line 519: `{"cyclomatic_values": complexities},`

class SubprocessResult:                                  # line 1192
    def __init__(self, returncode: int, stdout: str, stderr: str): ...

def _read_bounded(...)                                   # line 1204 — new helpers go above it

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py
class ComplexityTarget(BaseModel):                       # line 51
    path: str
    action: Literal["CREATE", "MODIFY"]

class ComplexityContract(BaseModel):                     # line 65
    schema_version: Literal[1] = 1
    targets: Tuple[ComplexityTarget, ...]
    contract_symbols: Optional[Tuple[str, ...]] = None   # line 80
```

Ruff C901 diagnostic (installed binary, `--output-format json`), one array element per function:
```json
{"code": "C901", "message": "`am` is too complex (2 > 0)", "filename": "/abs/path/file.py",
 "location": {"row": 15, "column": 15}, "end_location": {"row": 15, "column": 17}}
```
`filename` is absolute; `location.row` is the `def` line (not the decorator line).

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_scope_cyclomatic_values` | `_collect_ruff_cyclomatic` | `await asyncio.to_thread(...)` replacing the loop | `complexity_collectors.py:493-505` |
| `_declared_qualnames` | `ComplexityContract.contract_symbols` | attribute read | `complexity_models.py:80` |

### Does NOT Exist (Anti-Hallucination)
- ~~`_function_qualnames`~~, ~~`_declared_qualnames`~~, ~~`_scope_cyclomatic_values`~~ — this spec creates them
- ~~`ComplexityContract.modified_symbols`~~ — there is no "symbols the task edits" field; only `contract_symbols`
- ~~`diagnostic["qualname"]`~~ / ~~`diagnostic["symbol"]`~~ — Ruff gives only the bare name in `message`
- ~~`MetricEvidence.details`~~ — details travel in the collector's fifth tuple element, not on the model

### Edit Sites (Blueprint Anchors)

Verified against: `12cdaec473`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py` | MODIFY | `if diagnostic.get("code") == "C901":` | `complexity_collectors.py:495` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py` | MODIFY | `{"cyclomatic_values": complexities},` | `complexity_collectors.py:519` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py` | MODIFY | `def _read_bounded(` | `complexity_collectors.py:1204` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py` | MODIFY | `async def test_modify_target_syntax_error_is_unknown_not_zero():` | `test_complexity_collectors.py:666` | 1 |
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | `Ruff C901 from MODIFY files only` | `sdd-coder-orchestrator.md:304` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Keep `_collect_ruff_cyclomatic`'s return tuple shape and every existing early return.
- The helper is synchronous and does file I/O: call it with `asyncio.to_thread`, never inline in
  the coroutine (ASYNC lint rules are enforced on this module).
- Match a diagnostic's `filename` to a target by trying, in order: the value as given, the path
  relative to `worktree`, the path relative to `worktree.resolve()`.
- Module logger (`logger.debug`) for a fallback to rule `file`; no `print`.

### Known Risks / Gotchas
- **`contract_symbols` lists what the Codebase Contract verified, not strictly what the task
  edits.** A task that edits an undeclared complex function in a file where it declares a simple
  one is measured low. Mitigations: the task template requires every existing symbol the task
  "extends, calls, or integrates with" to be declared; a file with no declared function keeps the
  whole-file maximum; `cyclomatic_file_max` is recorded, so the gap is visible in the evidence.
- **Evidence hash.** The details dict feeds the evidence snapshot; assessments computed before
  this change will not match a re-collection. That is the intended staleness signal.
- **Bare-name collisions.** Two methods with the same name in different classes are told apart by
  line, not by name — never match on the name in the Ruff message.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:0b11116b7ebcdd476f9e7efbe860d700ed8ca440d9eeb364e62aa41282fdfc3d evaluation_digest=sha256:56de636917aa19df0d024ca0a8c571d730c3451c9fdfb5bddd36d562703d0d99 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/289462167312/scratchpad/dev-clone/sdd/specs/sdd-coder-complexity-collectors-fixes-2.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: complexity, ruff, sdd-coder, seat-routing
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "dev-loop",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "complexity",
      "ruff",
      "sdd-coder",
      "seat-routing"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/289462167312/scratchpad/dev-clone/sdd/specs/sdd-coder-complexity-collectors-fixes-2.spec.md"
    }
  ],
  "evaluation_digest": "sha256:56de636917aa19df0d024ca0a8c571d730c3451c9fdfb5bddd36d562703d0d99",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:0b11116b7ebcdd476f9e7efbe860d700ed8ca440d9eeb364e62aa41282fdfc3d",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

None.

---

## 9. Design Research Cross-Check

> Independent design opinion from the `codex` seat over the **accepted exploration
> doc** (never over this spec). Model: `—` · Status: skipped (ledger-sourced fix, no exploration doc)
> · Transcript: none

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` — update: the cyclomatic row of the
    scoring table (measured over the functions declared in `contract_symbols`; whole-file maximum
    when a `MODIFY` file has no declared function), and the `cyclomatic_file_max` /
    `cyclomatic_scope` audit fields.
- **API modules** (informational — docstring completeness expectation):
  - `parrot.flows.dev_loop.sdd_coder.complexity_collectors`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-12 | Jesus Lara | Initial spec from `issue:6283a59cac5d` |
