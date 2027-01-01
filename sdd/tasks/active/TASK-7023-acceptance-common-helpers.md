# TASK-7023: Create the shared acceptance helpers module

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Three rules of the FEAT-1093 acceptance flow exist in diverging copies (spec Module 14; the ledger issue is
cited by TASK-7024, which adopts this module):

1. **Strict JSON loading** — `converge._json` and `check_task_graph._read_graph_index` each define the same
   "no repeated key, no nonfinite number" hooks.
2. **Path containment** — `converge._relative` + `_contained` and `check_task_graph._contained_path` apply
   different rules, so a path can pass planning and exit 2 at closeout.
3. **"Required feature"** — decided three ways in `check_task_graph.check_acceptance`, `close_task.update_index`
   and `worktree_status.reconcile_feature`.

This task creates one stdlib-only module with the three rules. It changes no existing file's behaviour.

## Scope

**Ladder**: R7 · reuses `_mask` (`check_spec_criteria.py:94`, used by TASK-7024) · est. 60 LOC

- CREATE `parrot/sdd/scripts/acceptance_common.py` with `StrictJsonError`, `strict_json_loads`,
  `is_portable_relative`, `contained_path`, `acceptance_policy`.
- Unit tests in the existing `test_acceptance_coverage.py`.

**NOT in scope**: changing `converge.py`, `check_task_graph.py`, `close_task.py` or `worktree_status.py`
(TASK-7024); Pydantic models; any import from `parrot.*` inside the new module.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/acceptance_common.py` | CREATE | shared strict JSON, path and policy helpers |
| `packages/ai-parrot/tests/sdd/test_acceptance_coverage.py` | MODIFY | unit tests of the helpers |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# The new module imports the standard library only:
import json
from collections.abc import Mapping
from pathlib import Path
# test_acceptance_coverage.py already has: import json, from pathlib import Path, import pytest
```

### Existing Signatures to Use

The rules being unified (read them; do not edit these files in this task):

- `packages/ai-parrot/src/parrot/sdd/scripts/converge.py:265` — `def _json(raw: str) -> object:` — `json.loads(raw, object_pairs_hook=unique_keys, parse_float=finite_number, parse_constant=finite_number)`; `unique_keys` rejects a repeated key at every depth with the message `"Repeated JSON key."`; `finite_number` converts with `float(...)` and rejects a value outside `(-inf, inf)` with `"Nonfinite JSON number."`.
- `converge.py:24` — `_token(value)`: `bool(value and value.strip() == value and value.isprintable())`; `converge.py:55` — `_relative(value)`: `_token(value)` and no `"\\"`, no `":"`, and no path part in `("", ".", "..")` after `value.split("/")`.
- `converge.py:314` — `_contained(root, value)`: `(root / value).resolve()` must be `is_relative_to(root)`.
- `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:208` — `_contained_path(root, raw)`: raises `ValueError("expected a repository-relative path")` for a non-string, blank, `"\0"`, `"\\"` or drive-letter path, `ValueError("expected a repository-relative path without traversal")` for an absolute path or `..`, and `ValueError("path must stay inside the worktree")` when the resolved path equals `root` or leaves it.
- `check_task_graph.py:771` (`check_acceptance`): an index is *skipped* when `index_path.parent.name == "briefs" or data.get("type") in ("brief", "hotfix")`; otherwise *required* when the key `acceptance_contract` is present (and *invalid* when its value is not `"required"`); otherwise *legacy*.

### Does NOT Exist

- `parrot.sdd.scripts.acceptance_common` — this task creates it.
- `parrot.sdd.scripts.common` / `parrot.sdd.utils` — there is no general helper module to extend.
- A Pydantic model for the policy — the function returns a plain string.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/acceptance_common.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/sdd/test_acceptance_coverage.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/converge.py#_json",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/converge.py#_relative",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/converge.py#_contained",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#_contained_path",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#check_acceptance"
  ]
}
```

## Implementation Blueprint

### CREATE `packages/ai-parrot/src/parrot/sdd/scripts/acceptance_common.py`

```python
"""Rules shared by the acceptance scripts: strict JSON, path containment and the index policy (FEAT-1107).

Standard library only: ``close_task`` imports this module and must stay free of third-party imports.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path


class StrictJsonError(ValueError):
    """A JSON document that repeats a key or carries a nonfinite number. The message holds no input value."""


def strict_json_loads(raw: str) -> object:
    """Read JSON without repeated keys or nonfinite numbers.

    Args:
        raw: The JSON text.

    Returns:
        The decoded value.

    Raises:
        StrictJsonError: For a repeated key (at any depth) or a nonfinite or overflowing number.
        json.JSONDecodeError: For text that is not JSON.
    """

    def unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise StrictJsonError("Repeated JSON key.")
            result[key] = value
        return result

    def finite_number(raw_number: str) -> float:
        value = float(raw_number)
        if not -float("inf") < value < float("inf"):
            raise StrictJsonError("Nonfinite JSON number.")
        return value

    return json.loads(raw, object_pairs_hook=unique_keys, parse_float=finite_number, parse_constant=finite_number)


def is_portable_relative(value: str) -> bool:
    """Recognize a literal, printable, repository-relative POSIX path.

    Rejects an empty or padded value, a non-printable character, ``\\``, ``:`` and any empty, ``.`` or ``..``
    part (so an absolute path and a trailing slash are rejected too).
    """
    return bool(
        value
        and value.strip() == value
        and value.isprintable()
        and "\\" not in value
        and ":" not in value
        and all(part not in ("", ".", "..") for part in value.split("/"))
    )


def contained_path(root: Path, raw: object) -> Path:
    """Resolve ``raw`` under ``root`` and reject traversal and symlink escapes.

    Args:
        root: The worktree root.
        raw: The declared repository-relative path.

    Returns:
        The resolved path, strictly inside the resolved ``root``.

    Raises:
        ValueError: ``expected a repository-relative path`` or ``path must stay inside the worktree``.
    """
    if not isinstance(raw, str) or not is_portable_relative(raw):
        raise ValueError("expected a repository-relative path")
    base = root.resolve()
    resolved = (base / raw).resolve()
    if resolved == base or not resolved.is_relative_to(base):
        raise ValueError("path must stay inside the worktree")
    return resolved


def acceptance_policy(data: Mapping[str, object], index_path: Path | None = None) -> str:
    """Decide how the acceptance contract applies to one per-spec index.

    Args:
        data: The decoded index header.
        index_path: The index file, when known; an index under a ``briefs`` directory is a brief.

    Returns:
        ``"skipped"`` for a brief or hotfix, ``"legacy"`` when the index has no ``acceptance_contract`` key,
        ``"required"`` when the key is ``"required"`` and ``"invalid"`` for any other value.
    """
    if (index_path is not None and index_path.parent.name == "briefs") or data.get("type") in ("brief", "hotfix"):
        return "skipped"
    if "acceptance_contract" not in data:
        return "legacy"
    return "required" if data["acceptance_contract"] == "required" else "invalid"
```

**Why**: the path rule is the stricter union of both existing rules (spec §8), so planning refuses what
closeout would refuse. The policy is the graph's rule: the presence of the key, not the `type`, makes a
feature required (fail closed).

### MODIFY `packages/ai-parrot/tests/sdd/test_acceptance_coverage.py`

Append (and add the import `from parrot.sdd.scripts import acceptance_common` with the other imports):

```python
@pytest.mark.parametrize("raw", ['{"a": 1, "a": 2}', '{"x": {"a": 1, "a": 2}}', '{"a": NaN}', '{"a": 1e999}'])
def test_strict_json_loads_rejects(raw: str) -> None:
    """FEAT-1107 AC18: one strict loader."""
    with pytest.raises(acceptance_common.StrictJsonError):
        acceptance_common.strict_json_loads(raw)
    assert acceptance_common.strict_json_loads('{"a": [1, 2.5]}') == {"a": [1, 2.5]}


@pytest.mark.parametrize("raw", ["", " a", "a/../b", "/abs", "a\\b", "C:/x", "a//b", "a/", ".", "a\nb", None, 3])
def test_contained_path_rejects_unsafe(tmp_path: Path, raw: object) -> None:
    """FEAT-1107 AC18: one path rule, the stricter union."""
    with pytest.raises(ValueError):
        acceptance_common.contained_path(tmp_path, raw)


def test_contained_path_accepts_inside_and_rejects_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "wt"
    (root / "sdd").mkdir(parents=True)
    assert acceptance_common.contained_path(root, "sdd/x.md") == (root / "sdd" / "x.md").resolve()
    (root / "out").symlink_to(tmp_path)
    with pytest.raises(ValueError, match="inside the worktree"):
        acceptance_common.contained_path(root, "out/x.md")


@pytest.mark.parametrize(
    ("data", "path", "expected"),
    [
        ({"type": "feature"}, "sdd/tasks/index/a.json", "legacy"),
        ({"type": "feature", "acceptance_contract": "required"}, "sdd/tasks/index/a.json", "required"),
        ({"acceptance_contract": "required"}, "sdd/tasks/index/a.json", "required"),
        ({"acceptance_contract": "optional"}, "sdd/tasks/index/a.json", "invalid"),
        ({"type": "hotfix", "acceptance_contract": "required"}, "sdd/tasks/index/a.json", "skipped"),
        ({"type": "brief"}, "sdd/tasks/index/a.json", "skipped"),
        ({"type": "feature", "acceptance_contract": "required"}, "sdd/briefs/a.index.json", "skipped"),
    ],
)
def test_acceptance_policy(data: dict[str, Any], path: str, expected: str) -> None:
    """FEAT-1107 AC18: one decision for graph, close and status."""
    assert acceptance_common.acceptance_policy(data, Path(path)) == expected
    if "briefs" not in path:
        assert acceptance_common.acceptance_policy(data) == expected
```

### Steps (in order)

1. Create the module exactly as above. 2. Append the tests. 3. Run the Validation Commands and `ruff check`.

### FILL IN checklist

- [ ] None. If `ruff` asks for docstrings on the two nested functions, add one-line docstrings.

## Acceptance Criteria

Covers: AC18

- [ ] `acceptance_common.py` exists, imports the standard library only and exposes the five names above.
- [ ] The new tests pass; no other file changed.
- [ ] `ruff check` is clean on both files.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_acceptance_coverage.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_strict_json_loads_rejects` | `test_acceptance_coverage.py` | repeated keys, nonfinite numbers |
| `test_contained_path_rejects_unsafe`, `test_contained_path_accepts_inside_and_rejects_symlink_escape` | same | path rule |
| `test_acceptance_policy` | same | policy table |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the two listed files.

## Completion Note

*(filled at close)*
