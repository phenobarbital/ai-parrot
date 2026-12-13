# TASK-6385: Scope the cyclomatic metric to the task's contract symbols

**Feature**: FEAT-1017 — sdd-coder cyclomatic metric scoped to the task's contract symbols
**Spec**: `sdd/specs/sdd-coder-complexity-collectors-fixes-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:6283a59cac5d`

---

## Context

`_collect_ruff_cyclomatic` reports the maximum C901 value over every function of every `MODIFY`
file. `cyclomatic_max >= 21` is a hard limit, so a task that edits a small helper in a file holding
one complex function is classified `complex` and routed to a strong seat. This task implements
spec §2 and §3 Module 1: count only the functions the task's `contract_symbols` declare, and keep
the whole-file maximum as the fallback.

---

## Scope

**Ladder**: R7 · reuses `ast` and `asyncio.to_thread` (standard library), `ComplexityContract.contract_symbols` (`complexity_models.py:80`) · est. 75 LOC

- Add three module-private functions to `complexity_collectors.py`, immediately above
  `async def _read_bounded(`: `_function_qualnames`, `_declared_qualnames`, `_scope_cyclomatic_values`.
- Replace the inline C901 loop in `_collect_ruff_cyclomatic` with a call to
  `_scope_cyclomatic_values` through `asyncio.to_thread`.
- Extend the `ok` return: the reason keeps its current prefix and gains a suffix; the details dict
  gains `cyclomatic_file_max` and `cyclomatic_scope`.
- Add the twelve tests listed in spec §4 to `test_complexity_collectors.py`.

**NOT in scope**: the thresholds in `ComplexityPolicy`; `complexity.py`; `complexity_models.py`;
the blast, scope and dependency collectors; the wiki page (TASK-6386); any other early return of
`_collect_ruff_cyclomatic`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py` | MODIFY | Three private helpers, one changed call site, extended `ok` return |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py` | MODIFY | Twelve new tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# already at the top of complexity_collectors.py (lines 10-26)
import asyncio
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from parrot.flows.dev_loop.sdd_coder.complexity_models import (
    ComplexityAssessment, ComplexityContract, ComplexityEvidence, ComplexityPolicy, MetricEvidence,
)
logger = logging.getLogger(__name__)   # line 28

# NOT imported yet — add `import ast` in alphabetical position (before `import asyncio`)

# test file, lines 13-27 — already imports these
from parrot.flows.dev_loop.sdd_coder.complexity_collectors import _collect_ruff_cyclomatic, SubprocessResult
from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityContract, ComplexityPolicy, ComplexityTarget
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py
async def _collect_ruff_cyclomatic(                      # line 350
    worktree: Path, contract: ComplexityContract, policy: ComplexityPolicy, semaphore: asyncio.Semaphore
) -> Tuple[Dict[str, MetricEvidence], Dict[str, Optional[str]], Dict[str, str], Dict[str, str], Dict[str, object]]: ...

# inside it, the block this task replaces (lines 493-520):
#     # Extract complexity values from diagnostics
#     for diagnostic in ruff_output:
#         if diagnostic.get("code") == "C901":
#             ...
#             match = re.search(r"\((\d+)\s*>", message)
#             if match:
#                 complexities.append(int(match.group(1)))
#
#     max_complexity = max(complexities) if complexities else 0
#
#     return (
#         {"cyclomatic_max": MetricEvidence(state="ok", value=max_complexity,
#              reason="Maximum cyclomatic complexity from Ruff C901 analysis", source="ruff_cyclomatic")},
#         {}, {}, {"ruff": "unknown"},
#         {"cyclomatic_values": complexities},
#     )

class SubprocessResult:                                  # line 1192
    def __init__(self, returncode: int, stdout: str, stderr: str): ...

async def _read_bounded(...)                                # line 1204

# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py
class ComplexityTarget(BaseModel):                       # line 51
    path: str
    action: Literal["CREATE", "MODIFY"]

class ComplexityContract(BaseModel):                     # line 65
    targets: Tuple[ComplexityTarget, ...]
    contract_symbols: Optional[Tuple[str, ...]] = None   # line 80
```

Ruff C901 diagnostic, as the installed binary prints it (`--output-format json`, a top-level array):
```json
{"code": "C901", "message": "`am` is too complex (2 > 0)", "filename": "/abs/path/file.py",
 "location": {"row": 15, "column": 15}, "end_location": {"row": 15, "column": 17}}
```
`filename` is absolute. `location.row` is the `def` line (not a decorator line) and equals the
`lineno` of the matching `ast.FunctionDef` / `ast.AsyncFunctionDef`.

### Does NOT Exist
- ~~`_function_qualnames`~~, ~~`_declared_qualnames`~~, ~~`_scope_cyclomatic_values`~~ — this task creates them
- ~~`ComplexityContract.modified_symbols`~~ — only `contract_symbols` exists
- ~~`diagnostic["qualname"]`~~ / ~~`diagnostic["symbol"]`~~ — Ruff gives only the bare name inside `message`
- ~~`MetricEvidence.details`~~ — details travel in the fifth tuple element

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py#_collect_ruff_cyclomatic",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py#SubprocessResult",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py#ComplexityContract",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_models.py#ComplexityTarget"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `_scope_cyclomatic_values` reads files: it is synchronous and MUST be called with
  `await asyncio.to_thread(...)`. Never read a file directly inside the coroutine.
- The helper never raises. `OSError`, `UnicodeDecodeError`, `SyntaxError` and `ValueError` while
  reading or parsing one file mean rule `"file"` for that file.
- Tell functions apart by line, never by the bare name in the Ruff message (two classes may both
  define `run`).
- Keep the return tuple shape and every other early return of `_collect_ruff_cyclomatic` as they are.
- Google-style docstrings and type hints on the three helpers; `black` line length 120.

### References in Codebase
- `complexity_collectors.py:707` `_collect_wiki_blast` — how `contract.contract_symbols` is read today
- `test_complexity_collectors.py:666` `test_modify_target_syntax_error_is_unknown_not_zero` — the
  mocking pattern for a direct `_collect_ruff_cyclomatic` call

---

## Implementation Blueprint

### Steps (in order)
1. Add `import ast` — *why*: the line→qualname map needs the parser.
2. Add the three helpers above `async def _read_bounded(` — *why*: private utilities live at the bottom of the module.
3. Replace the inline loop and extend the `ok` return — *why*: this is the behaviour change.
4. Add the tests after `test_modify_target_syntax_error_is_unknown_not_zero` — *why*: keeps the cyclomatic tests together.
5. Run the Validation Commands, `ruff check` and `black --check -l 120` on both files.

### `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/complexity_collectors.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c 'def _read_bounded(' complexity_collectors.py)
# BEFORE — insert above `async def _read_bounded(` (verified: complexity_collectors.py:1204)
def _function_qualnames(source: str) -> Dict[int, str]:
    """Map the line of every `def` / `async def` in `source` to its dotted qualname.

    Methods are `Class.method` and nested functions `outer.inner` (no `<locals>` segment).

    Args:
        source: Python source text.

    Returns:
        `{def line: qualname}` for every function in the module.

    Raises:
        SyntaxError: `source` does not parse.
    """
    qualnames: Dict[int, str] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                qualname = f"{prefix}{child.name}"
                if not isinstance(child, ast.ClassDef):
                    qualnames[child.lineno] = qualname
                visit(child, f"{qualname}.")
            else:
                visit(child, prefix)

    visit(ast.parse(source), "")
    return qualnames


def _declared_qualnames(contract_symbols: Optional[Tuple[str, ...]], path: str) -> Tuple[str, ...]:
    """Return the qualnames `contract_symbols` declares for the file `path`.

    Args:
        contract_symbols: `sym:<repo-relative-path>#<qualname>` entries, or `None` (legacy task).
        path: Repo-relative path of one MODIFY target.

    Returns:
        The qualnames of the entries whose path part equals `path` exactly. `None`, entries
        for other files and malformed entries yield nothing.
    """
    prefix = f"sym:{path}#"
    return tuple(
        symbol[len(prefix) :] for symbol in (contract_symbols or ()) if symbol.startswith(prefix) and symbol != prefix
    )


def _scope_cyclomatic_values(
    worktree: Path, diagnostics: List[dict], contract: ComplexityContract
) -> Tuple[List[int], int, Dict[str, str]]:
    """Select the C901 values that count for the task.

    Args:
        worktree: Worktree root the MODIFY paths are relative to.
        diagnostics: Ruff diagnostics with `code == "C901"`.
        contract: The task's complexity contract.

    Returns:
        `(counted_values, file_max, scope_by_path)`: the values that count, the maximum over
        every C901 value seen (`0` when there are none), and the rule applied to each Python
        MODIFY path (`"symbols"` or `"file"`).
    """
    # FILL IN: implement spec §2 rules 1-6 —
    #   * value of a diagnostic: first integer of `re.search(r"\((\d+)\s*>", message)`; skip a
    #     diagnostic with no match (as the old loop did).
    #   * group diagnostics by MODIFY Python target: match `filename` as given, then relative to
    #     `worktree`, then relative to `worktree.resolve()`; a diagnostic with no `filename`, or one
    #     that matches no target, ALWAYS counts.
    #   * per target: declared = _declared_qualnames(contract.contract_symbols, path).
    #       - declared empty                         -> rule "file"
    #       - read/parse error                       -> rule "file" (logger.debug the reason)
    #       - any diagnostic without location.row, or whose row is not in the qualname map
    #                                                -> rule "file"
    #       - no diagnostic in scope                 -> rule "file"
    #       - else                                   -> rule "symbols": count only in-scope values
    #     in scope: qualname == d or qualname.startswith(d + ".") for some declared d.
    #   * scope_by_path has one entry for EVERY Python MODIFY target, including a target with no
    #     diagnostics (rule "file").
    #   bounded by AC1-AC5.
    raise NotImplementedError
```

```python
# occurrences: 1 (verified: grep -c 'if diagnostic.get("code") == "C901":' complexity_collectors.py)
# REPLACE the block from `# Extract complexity values from diagnostics` (line 493) through
# `max_complexity = max(complexities) if complexities else 0` (line 505) with:
                c901_diagnostics = [d for d in ruff_output if d.get("code") == "C901"]
                complexities, file_max, scope_by_path = await asyncio.to_thread(
                    _scope_cyclomatic_values, worktree, c901_diagnostics, contract
                )
                max_complexity = max(complexities) if complexities else 0
                scoped_files = sum(1 for rule in scope_by_path.values() if rule == "symbols")
```

```python
# occurrences: 1 each (verified: grep -c on lines 512 and 519)
# In the `ok` return that follows, change exactly two lines:
#   reason="Maximum cyclomatic complexity from Ruff C901 analysis",
# becomes
                            reason=(
                                "Maximum cyclomatic complexity from Ruff C901 analysis "
                                f"({scoped_files} of {len(scope_by_path)} MODIFY file(s) scoped to contract "
                                f"symbols; file max {file_max})"
                            ),
#   {"cyclomatic_values": complexities},
# becomes
                    {
                        "cyclomatic_values": complexities,
                        "cyclomatic_file_max": file_max,
                        "cyclomatic_scope": scope_by_path,
                    },
```
**Why this shape**: the helper owns every rule, so `_collect_ruff_cyclomatic` grows by a few lines
only. `complexities = []` earlier in the `try` block becomes unused once the loop is gone — remove
that one assignment. Do not change the syntax-error check above the replaced block.

### `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c 'async def test_modify_target_syntax_error_is_unknown_not_zero():')
# AFTER — insert below the end of that test (it ends at line 693), before the
# `# FEAT-697 / issue:9448f28680e0` banner comment. Add `_declared_qualnames`,
# `_function_qualnames` and `_scope_cyclomatic_values` to the import block at lines 13-26,
# and `import shutil` to the standard-library imports.

_SCOPE_SOURCE = '''\
LIMIT = 3


def small(x):
    return x


def huge(x):
    return x


class Klass:
    def a(self):
        return 1

    def b(self):
        return 2


def outer():
    def inner():
        return 1

    return inner()
'''
# def lines: small=4, huge=8, Klass.a=13, Klass.b=16, outer=20, outer.inner=21


def _c901(filename: str, name: str, value: int, row: int) -> dict:
    """One C901 diagnostic in the shape the installed Ruff prints."""
    return {
        "code": "C901",
        "message": f"`{name}` is too complex ({value} > 0)",
        "filename": filename,
        "location": {"row": row, "column": 5},
    }


async def _run_scoped(worktree: Path, contract: ComplexityContract, diagnostics: list) -> tuple:
    """Call `_collect_ruff_cyclomatic` with Ruff mocked to print `diagnostics`."""
    with patch(
        "parrot.flows.dev_loop.sdd_coder.complexity_collectors._run_subprocess",
        AsyncMock(return_value=SubprocessResult(1, json.dumps(diagnostics), "")),
    ):
        return await _collect_ruff_cyclomatic(worktree, contract, ComplexityPolicy(), asyncio.Semaphore(1))


@pytest.mark.asyncio
async def test_cyclomatic_scoped_to_declared_function(tmp_path):
    """Only the declared function counts; the whole-file maximum is recorded."""
    (tmp_path / "mod.py").write_text(_SCOPE_SOURCE)
    contract = ComplexityContract(
        targets=(ComplexityTarget(path="mod.py", action="MODIFY"),),
        contract_symbols=("sym:mod.py#small",),
    )
    metrics, *_, details = await _run_scoped(
        tmp_path, contract, [_c901("mod.py", "small", 3, 4), _c901("mod.py", "huge", 30, 8)]
    )
    assert metrics["cyclomatic_max"].state == "ok"
    assert metrics["cyclomatic_max"].value == 3
    assert metrics["cyclomatic_max"].reason.startswith("Maximum cyclomatic complexity from Ruff C901 analysis")
    assert details == {
        "cyclomatic_values": [3],
        "cyclomatic_file_max": 30,
        "cyclomatic_scope": {"mod.py": "symbols"},
    }

# FILL IN: the remaining eleven tests of spec §4, same helpers, one behaviour each:
#   test_function_qualnames_methods_nested_async_decorated   (pure, no mock)
#   test_declared_qualnames_filters_by_exact_path            (pure, no mock)
#   test_cyclomatic_declared_class_covers_methods            -> declares Klass; value = max(a, b)
#   test_cyclomatic_declared_function_covers_nested          -> declares outer; counts outer.inner
#   test_cyclomatic_file_rule_when_no_symbol_for_file        -> () and symbols for another file
#   test_cyclomatic_file_rule_when_contract_symbols_none
#   test_cyclomatic_file_rule_when_declared_symbol_is_not_a_function  -> declares LIMIT
#   test_cyclomatic_file_rule_when_file_unreadable           -> mod.py not written
#   test_cyclomatic_mixed_files_takes_max_of_counted_values  -> a.py scoped (4), b.py unscoped (12)
#   test_cyclomatic_absolute_filename_is_matched_to_target   -> filename=str(tmp_path / "mod.py")
#   test_cyclomatic_scope_with_real_ruff                     -> no mock; real file with a function of
#       complexity >= 3 and a declared one-liner; `pytest.skip` unless `shutil.which("ruff")`
```
**Why**: every test builds its own file under `tmp_path`, so none depends on the repository's
sources or on line numbers elsewhere.

### FILL IN checklist
- [ ] `complexity_collectors.py::_scope_cyclomatic_values` — rules 1-6 of spec §2; bounded by AC1-AC5
- [ ] `test_complexity_collectors.py` — eleven remaining tests; bounded by spec §4

---

## Acceptance Criteria

- [ ] AC1. Declaring `sym:<file>#small` for a file that also holds a function of complexity 30
      gives `cyclomatic_max.value == 3`.
- [ ] AC2. A declared class counts its methods; a declared function counts its nested functions.
- [ ] AC3. `contract_symbols` `None`, `()` or without an entry for a file → whole-file maximum.
- [ ] AC4. A non-function declared symbol, an unreadable or unparseable file and an unmappable
      diagnostic fall back to the whole-file maximum; the helper never raises.
- [ ] AC5. The details dict holds `cyclomatic_values`, `cyclomatic_file_max`, `cyclomatic_scope`.
- [ ] AC6. `cyclomatic_max.reason` starts with `Maximum cyclomatic complexity from Ruff C901 analysis`.
- [ ] AC7. Every pre-existing test in the two Validation Command files passes unmodified.
- [ ] `ruff check` and `black --check -l 120` are clean on both changed files.
- [ ] No `NotImplementedError`, `FILL IN` or `TODO` remains in either file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity_collectors.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_complexity.py -q`

---

## Test Specification

The scaffold is in the Implementation Blueprint above (`_SCOPE_SOURCE`, `_c901`, `_run_scoped`,
and the first test in full). Spec §4 lists the twelve tests by name and behaviour.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
2. **Read the spec** at the path listed above for full context
3. **Verify the Codebase Contract** — confirm every line number and anchor before editing; if one
   moved, fix the contract first
4. **Implement** — start from the blueprint blocks and complete every `# FILL IN:` marker
5. **Verify** all acceptance criteria — run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src`
6. **Commit the code** — stage only the two files this task lists
7. **Close the task** with `parrot sdd task close TASK-6385 sdd-coder-complexity-collectors-fixes-2 verified`
8. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6385
- Feature: sdd-coder-complexity-collectors-fixes-2
- Implementation SHA: c6a42cf54e0550883f09c876560aed8d9ed1eb50
- Closed at (UTC): 2026-12-11T23:34:57+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 224s · Tokens: 1188983 in / 11765 out |
