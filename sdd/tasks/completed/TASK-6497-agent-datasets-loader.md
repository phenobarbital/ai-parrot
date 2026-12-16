# TASK-6497: Validate and merge per-agent dataset files

**Feature**: FEAT-1033 - Per-Agent `datasets.yaml`
**Spec**: `sdd/specs/agent-datasets-yaml.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Validate the entire optional mapping before exposing any configuration so a bad sibling cannot partially register. Independent loader and unit tests own agent_file.py and test_agent_file.py.

## Scope

**Ladder**: M1 · Loader and merge · R7 · Manifest expansion, DatasetManagerConfig, ToolkitSpec · Read and validate the file, build a compatible merged spec with sanitized diagnostics

- A missing or empty file contributes nothing. Reject an unreadable file, invalid YAML, a circular
  alias or a top-level value other than a mapping. Validate all entries with `DatasetManagerConfig`
  before merging. Use the manifest grammar for environment references in string values except
  datasource names, including names in contexts. Those names are literal, public diagnostic
  identifiers. Reject interpolation in them. Mapping keys are literal.
- Report one rejection under `dataset_manager:datasets.yaml`. Derive fixed messages from error types
  and use allowlisted schema fields and list indexes for locations. Replace arbitrary location
  components with placeholders. Omit raw Pydantic messages and context, parser excerpts, exception
  text and tracebacks. Report unset variables by syntactically valid variable name. Only validated
  datasource identifiers, escaped as single-line text, appear in shadowing and replay diagnostics.


- Append file datasources after inline ones and exclude colliding names. Definition contexts
  win by name. File scalar flags and `data_catalog` contribute only explicitly set values for
  keys absent from the definition. Preserve the original slug, indexed vault paths, secret owner and
  user-override metadata. Validate the merged projection onto `DatasetManagerConfig.model_fields`.
  Preserve other definition keys for existing constructor and server-managed filtering, including
  supported options such as `expose_admin_tools`. Check catalog compatibility with admin tools
  and contexts. Keep the original spec when there is no contribution or the merge fails.

**NOT in scope**: New datasource kinds, endpoints, hot reload, dependency changes or edits outside the following table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/agent_file.py` | CREATE | Define the loader, typed failure and pure merge. |
| `packages/ai-parrot/tests/tools/dataset_manager/test_agent_file.py` | CREATE | Exercise both functions using temporary assets. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from pathlib import Path
import yaml
from parrot.tools.dataset_manager.config import DatasetManagerConfig
from parrot.tools.spec import ToolkitSpec
import pytest
from parrot.tools.dataset_manager.agent_file import AgentDatasetsFileError, load_agent_datasets_file, merge_agent_datasets
```
The final import is the new test dependency created here.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:137
class DatasetManagerConfig(BaseModel):
# packages/ai-parrot/src/parrot/tools/spec.py:21
class ToolkitSpec(BaseModel):
# packages/ai-parrot/src/parrot/auth/manifest.py:154
def _expand_env_vars(mapping: Dict[str, Any]) -> Dict[str, Any]:
```

### Does NOT Exist

No pre-existing agent_file module. Manifest expansion alone does not enforce name or cycle rules.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/agent_file.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/tools/dataset_manager/test_agent_file.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/config.py#DatasetManagerConfig",
    "sym:packages/ai-parrot/src/parrot/tools/spec.py#ToolkitSpec",
    "sym:packages/ai-parrot/src/parrot/auth/manifest.py#_expand_env_vars"
  ]
}
```

## Implementation Notes

Preserve public signatures and typed docstrings. Keep all I/O off the event loop. See §2 for failure semantics and §8 for locked defaults.

## Implementation Blueprint

### Steps (in order)

1. Validate the entire optional mapping before exposing any configuration so a bad sibling cannot partially register.
2. Use safe YAML parsing and an active traversal stack for alias cycles. Follow manifest grammar while excluding keys and rejecting interpolation in names.
3. Project merged configuration onto schema fields for validation and preserve original metadata and unmodeled inline options.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/agent_file.py` (CREATE)

Define the loader, typed failure and pure merge.
Start with the verified Path, yaml and model imports above. Use this module order and contract.

```python
"""Load and merge optional agent datasets without registering tools."""
class AgentDatasetsFileError(ValueError):
    """Expose only sanitized location and fixed error category."""

def load_agent_datasets_file(assets_dir: Path) -> DatasetManagerConfig | None:
    """Read datasets.yaml synchronously. Return None for absence or empty input."""
    # FILL IN: distinguish missing from unreadable, expand then validate safely.

def merge_agent_datasets(spec: ToolkitSpec | None, file_config: DatasetManagerConfig) -> tuple[ToolkitSpec | None, list[str]]:
    """Return the effective spec and shadowed names without mutating the input."""
    # FILL IN: use model_dump(exclude_unset=True, mode="python") to preserve absence.
```
Use slug dataset_manager when creating a spec. Preserve input identity for no contribution. Suppress raw exception chaining at the public boundary.

### `packages/ai-parrot/tests/tools/dataset_manager/test_agent_file.py` (CREATE)

Exercise both functions using temporary assets.
Use Path, pytest, ToolkitSpec and the new API imports above. Organize the file as follows.
```python
"""Regression tests for whole-file validation and merge precedence."""
def test_rejection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Check safe public failure without exposing input."""
    # FILL IN: parameterize rejection and sentinel cases.

def test_merge(tmp_path: Path) -> None:
    """Verify explicit values, identity and stable secret paths."""
    # FILL IN: compare original and effective dumps and shadowed names.
```

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/tools/dataset_manager/agent_file.py` — Project merged configuration onto schema fields for validation and preserve original metadata and unmodeled inline options.
- [ ] Verify the cases below against the actual public entry points and remove any planning markers.

## Acceptance Criteria

- [ ] The file accepts only schema-supported keys and datasource kinds.
- [ ] Environment references expand as defined in §2, with literal datasource names.
- [ ] Merge preserves inline precedence, indexed vault paths and compatible legacy options.

## Validation Commands

- `pytest -q packages/ai-parrot/tests/tools/dataset_manager/test_agent_file.py`

## Test Specification

Exercise missing and empty inputs, malformed YAML, denied reads, scalars, cycles, invalid kinds and duplicates. Cover defaults, unset variables, nested contexts, rejected identifier interpolation, literal keys and sentinel-free diagnostics. Assert explicit false, compatible admin options, collisions, fully shadowed files and incompatible catalogs.

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug agent-datasets-yaml --feature-id FEAT-1033`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/agent-datasets-yaml.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/agent-datasets-yaml.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6497 agent-datasets-yaml verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---


## Completion Note


- Task: TASK-6497
- Feature: agent-datasets-yaml
- Implementation SHA: 28b40e1df1142da33b441ad80984c0862ec86e64
- Closed at (UTC): 2026-12-16T00:47:50+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 362.6s · Tokens: 2259421 in/13421 out |
