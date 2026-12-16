# TASK-6499: Apply file configuration once and report replay failures

**Feature**: FEAT-1033 - Per-Agent `datasets.yaml`
**Spec**: `sdd/specs/agent-datasets-yaml.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6497, TASK-6498
**Assigned-to**: unassigned

## Context

Serialize the first call before any suspension so cancellation cannot start duplicate configuration. TASK-6497 supplies load_agent_datasets_file and merge_agent_datasets. TASK-6498 supplies redacted fetch paths exercised by the integration tests.

## Scope

**Ladder**: M2 · Core application · R6 · ToolInterface, existing tool ownership, DataCatalog and replay · Serialize discovery and registration, reuse live managers, expose replay failures

**Ladder**: M1 · Loader and merge · R7 · Manifest expansion, DatasetManagerConfig, ToolkitSpec · Read and validate the file, build a compatible merged spec with sanitized diagnostics

For a file-backed build, identify the live manager by combining `_dataset_manager` with owners of
  published dataset tools via `get_toolkit_owner`. Reuse one unique instance. On competing owners,
  reject the file and proceed with the original tooling path. Preserve active tool ownership, entries,
  guards, query loader and callbacks. Live dataset names win over file entries, and live contexts
  win over file contexts behind the inline definition. Inline replay keeps its existing behavior.
- Apply the effective file-only scalar options to a reused manager before replay, including
  `df_prefix`, `generate_guide`, `include_summary_stats`, `auto_detect_types` and `usage_rules`.
  Normalize an added grant via `DataCatalog.from_config`. A file can supply a missing catalog.
  Reject attempts to clear or replace an installed catalog, and validate effective contexts,
  catalog and admin-tool state before publishing or mutating live state. A compatible merge
  contributes to `_tooling_revision`. Apply file configuration only after the tenant pre-check,
  vault hydration and applicable host parameter hook. For reuse, call
  `ToolManager.hooked_toolkit_params` on the effective constructor params and recheck the resulting
  settings. Reject the file if a forced value or tool exclusion cannot be honored on the existing
  instance. Refusal leaves the file settings and descriptors unapplied.
- Record requested names missing from replay as `dataset_manager:<name>` with the fixed message
  `datasource not registered`. For an unnamed malformed legacy descriptor use
  `dataset_manager:datasources.<index>`. Apply this reporting to inline entries even without a file.
  Connection failures do not roll back successful siblings.



- Install a private initialization task per instance before the first await. It owns discovery,
  merge, revision and registration, using the first caller's policy, subject and owner. Concurrent
  callers join it through `asyncio.shield`. Waiter cancellation does not restart the work. Absence
  and rejection are settled outcomes. Later calls return an empty list.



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
- Effective file spec registration errors use the same safe reporting. Parrot's eager SQL and
  query-slug source logs omit SQL, driver values, slugs and connector exception text, including
  debug and close messages. Connector logs outside Parrot are deployment-controlled. Operators
  use schema-marked credential fields for secrets.

**NOT in scope**: New datasource kinds, endpoints, hot reload, dependency changes or edits outside the following table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/interfaces/tools.py` | MODIFY | Wrap initialization in a shielded instance task. |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | Preserve replay’s success-name list. |
| `packages/ai-parrot/tests/interfaces/test_apply_tooling_agent_datasets.py` | CREATE | Exercise the R7 loader through real registration. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Inherit the loader API from TASK-6497.
```python
import asyncio
from pathlib import Path
import pytest
from parrot.tools.dataset_manager.agent_file import AgentDatasetsFileError, load_agent_datasets_file, merge_agent_datasets
from parrot.interfaces.tools import ToolInterface
from parrot.tools.manager import ToolManager, get_toolkit_owner
from parrot.datacatalog.catalog import DataCatalog
from parrot.tools.dataset_manager.tool import DatasetManager
from parrot.tools.dataset_manager.sources.sql import SQLQuerySource
from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/interfaces/tools.py:215
    async def apply_tooling_specs(
        self,
        *,
        tooling_policy: "TenantToolingPolicy | None" = None,
        tooling_subject: "ToolingSubject | None" = None,
        tooling_owner: str | None = None,
    ) -> list[str]:
# packages/ai-parrot/src/parrot/interfaces/tools.py:334
    async def _register_dataset_manager(self, spec: ToolkitSpec, params: dict[str, Any]) -> list[str]:
# packages/ai-parrot/src/parrot/tools/manager.py:68
def get_toolkit_owner(tool: Any) -> Optional["AbstractToolkit"]:
# packages/ai-parrot/src/parrot/tools/manager.py:697
    def hooked_toolkit_params(
        self, slug: str, params: Dict[str, Any], *, phase: Optional[str] = None
    ) -> tuple[Dict[str, Any], tuple[str, ...]]:
# packages/ai-parrot/src/parrot/datacatalog/catalog.py:265
    def from_config(cls, value: DataCatalog | CatalogGrant | dict | None) -> DataCatalog | None:
# packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2909
    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:
```

### Does NOT Exist

No structured replay error result or initialization task exists. The new integration test file covers the R7 loader boundary. Production edits are R6.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/interfaces/tools.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/interfaces/test_apply_tooling_agent_datasets.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/interfaces/tools.py#ToolInterface.apply_tooling_specs",
    "sym:packages/ai-parrot/src/parrot/interfaces/tools.py#ToolInterface._register_dataset_manager",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#get_toolkit_owner",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.hooked_toolkit_params",
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#DataCatalog.from_config",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.replay_datasources"
  ]
}
```

## Implementation Notes

Preserve public signatures and typed docstrings. Keep all I/O off the event loop. See §2 for failure semantics and §8 for locked defaults.

## Implementation Blueprint

### Steps (in order)

1. Serialize the first call before any suspension so cancellation cannot start duplicate configuration.
2. Add async def _merge_agent_datasets_file(self) -> None with a docstring explaining pre-publication validation. Choose _agent_datasets_dir before assets_dir and await asyncio.to_thread(load_agent_datasets_file, directory). Skip bots without an asset location.
3. Stage a compatible merge before revision calculation. Track provenance and retain the original pending specs for rejection. Preserve the tenant, hydration and host hook order before any live mutation.
4. Compare requested identifiers against returned names to expose omissions without rolling back successful siblings.

### `packages/ai-parrot/src/parrot/interfaces/tools.py` (MODIFY)

Anchor :215 (occurrences: 1, grep -Fc verified)

```python
    async def apply_tooling_specs(
```

Wrap initialization in a shielded instance task.
Keep the signature above. Move the existing registration loop behind the task and pass the first caller’s binding. Join pending work via `await asyncio.shield(task)`. A settled call returns an empty list. Publish _agent_datasets_contributed only for effective file contributions. Sanitize file rejection and registration failures per §2.

### `packages/ai-parrot/src/parrot/interfaces/tools.py` (MODIFY)

Anchor :352 (occurrences: 1, grep -Fc verified)

```python
        await dataset_manager.replay_datasources(datasources)
```

Consume replay results in _register_dataset_manager.
Replace the bare await with `replayed = await dataset_manager.replay_datasources(datasources)`. Use _record_tooling_failure for each missing identifier. Reuse only a unique owner and validate effective settings before changing contexts, catalog or flags.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)

Anchor :2909 (occurrences: 1, grep -Fc verified)

```python
    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:
```

Preserve replay’s success-name list.
Retain per-item isolation and listener notification. Sanitize warning paths for unvalidated descriptors and exceptions. Never log the raw item. Leave failure accounting with ToolInterface.

### `packages/ai-parrot/tests/interfaces/test_apply_tooling_agent_datasets.py` (CREATE)

Exercise the R7 loader through real registration.
Start from the local bot pattern in tests/interfaces/test_apply_tooling_specs.py. Use the imports above with local fixtures and no cross-test imports.
```python
"""Integration coverage for agent file discovery and registration."""
@pytest.mark.asyncio
async def test_shared_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cancel a waiter while the off-loop read is paused."""
    # FILL IN: block discovery and check a single settled application.

@pytest.mark.asyncio
async def test_live_owner(tmp_path: Path) -> None:
    """Prove the published tools retain their authorized manager."""
    # FILL IN: compare owner identities and state before and after replay.

@pytest.mark.asyncio
async def test_eager_logs(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """Exercise both fetch paths with only external I/O replaced."""
    # FILL IN: capture debug-level records and assert sentinel absence.
```

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/interfaces/tools.py` — Compare requested identifiers against returned names to expose omissions without rolling back successful siblings.
- [ ] Verify the cases below against the actual public entry points and remove any planning markers.

## Acceptance Criteria

- [ ] Fresh and reused managers serve file datasets through the actual toolkit owners.
      Reused managers retain existing entries and guards and apply eligible file options.
- [ ] No file contribution preserves pending specs, tools and revision. Failed inline
      replay follows AC 10.
- [ ] A rejected file applies none of its configuration, adds one safe failure and allows
      valid inline configuration to proceed.
- [ ] File diagnostics and eager SQL and query-slug logs satisfy the redaction contract.
- [ ] Effective file content contributes to the revision and runs through tenant policy,
      hydration and the host hook. Refusal applies no file settings or datasets.
- [ ] Overlapping applications share one off-loop read and registration per bot instance.
      Waiter cancellation leaves initialization running.
- [ ] Missing replayed datasource names have one failure per name. Unnamed malformed
      descriptors are reported by index. This includes no-file inline replay failures.

## Validation Commands

- `pytest -q packages/ai-parrot/tests/interfaces/test_apply_tooling_agent_datasets.py packages/ai-parrot/tests/interfaces/test_apply_tooling_specs.py packages/ai-parrot/tests/interfaces/test_configure_applies_tooling.py packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py`

## Test Specification

Use fresh class and YAML bots, direct toolkit registration, PandasAgent, competing owners, catalog conflicts and host or tenant refusal. Check guards, callbacks, hook exclusions and revision stability. Exercise missing, rejected, fully shadowed and valid files with two callers and one cancelled waiter. Check successful siblings and unnamed legacy failures with no file. Stub AsyncDB and QuerySource I/O at their lookup sites, inject sentinels in SQL, driver, slug and connector errors, and inspect all captured records including close failures.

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
9. **Close the task** with `parrot sdd task close TASK-6499 agent-datasets-yaml verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---


## Completion Note


- Task: TASK-6499
- Feature: agent-datasets-yaml
- Implementation SHA: 2eb11f05cecc7447e60f121b44a6d7e3bef9bb93
- Closed at (UTC): 2026-12-16T02:06:31+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| merge_tier_note | Merge-tier outcome=failed: remaining reds are MockRequest.method fixture errors in untouched handler tests and read-only FS errors in repl_worker tests; none touch changed files. Baseline tree not buildable in sandbox, so not proven pre-existing. Task validation commands: 31 passed. |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 3 (kimi-k3 x2 salvaged/validation_failed, then codex) · Duration: 663.6s final attempt · Tokens: n/a |
