# TASK-6500: Bind durable Studio assets and preserve authorized AgentTalk tools

**Feature**: FEAT-1033 - Per-Agent `datasets.yaml`
**Spec**: `sdd/specs/agent-datasets-yaml.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6499
**Assigned-to**: unassigned

## Context

Bind the durable UUID directory before configure so runtime cleanup cannot remove the operator’s file. TASK-6499 consumes _agent_datasets_dir and publishes _agent_datasets_contributed and the effective revision.

## Scope

**Ladder**: M3 · Server integration · R6 · StudioAgentBuilder and AgentTalk overrides · Durable Studio path and preservation of authorized request dataset tools

Class-based and YAML-defined bots use `bot.assets_dir / "datasets.yaml"`. For database-backed Studio,
the builder stamps `_agent_datasets_dir = AGENTS_DIR / str(snapshot.record.agent_id)` before
configuration. The durable UUID directory takes precedence over asset overrides and the runtime
directory. Perform one lookup. Operators provision and control access to the Studio file because it
can execute SQL and use host credentials. Only a new agent build reads updates.


- Mark a contributing build with private `_agent_datasets_contributed`. AgentTalk skips generic
  DatasetManager overrides before hydration or construction. On changed revisions, remove any
  previous generic DatasetManager override owner and restore tools from the current authorized
  session dataset manager, or from the current bot when there is no session manager. Identify the
  prior override owner separately so unrelated tools stay registered. Saved DatasetManager overrides
  remain dormant for file-backed builds. Catalog-backed sessions remain catalog-authoritative.

**NOT in scope**: New datasource kinds, endpoints, hot reload, dependency changes or edits outside the following table.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/manager/studio_builder.py` | MODIFY | Stamp the agent directory after the identity assignment. |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Filter file-backed overrides before hydration. |
| `packages/ai-parrot-server/tests/manager/test_studio_builder.py` | MODIFY | Add a sibling async builder regression. |
| `packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py` | MODIFY | Add sibling async override regressions. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use the existing builder and handler imports and local test fixtures. Additional verified imports:
```python
from pathlib import Path
from parrot.conf import AGENTS_DIR
from parrot.tools.manager import get_toolkit_owner
```

### Existing Signatures to Use

```python
# packages/ai-parrot-server/src/parrot/manager/studio_builder.py:171
    def _stamp_and_bind(
        bot: "AbstractBot", snapshot: StudioAgentSnapshot, app: Any, part: StudioPartition, directory: Path
    ) -> None:
# packages/ai-parrot-server/src/parrot/handlers/agent.py:1719
    async def _apply_user_toolkit_overrides(
        self, agent: AbstractBot, request_session: Any, tool_manager: Optional[ToolManager]
    ) -> Optional[ToolManager]:
# packages/ai-parrot/src/parrot/tools/manager.py:68
def get_toolkit_owner(tool: Any) -> Optional["AbstractToolkit"]:
```

### Does NOT Exist

No durable file stamp in StudioAgentBuilder. No new request endpoint or override store is needed.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/manager/studio_builder.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/manager/test_studio_builder.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/manager/studio_builder.py#StudioAgentBuilder._stamp_and_bind",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._apply_user_toolkit_overrides",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#get_toolkit_owner"
  ]
}
```

## Implementation Notes

Preserve public signatures and typed docstrings. Keep all I/O off the event loop. See §2 for failure semantics and §8 for locked defaults.

## Implementation Blueprint

### Steps (in order)

1. Bind the durable UUID directory before configure so runtime cleanup cannot remove the operator’s file.
2. Distinguish the old generic override owner from session and bot owners before the revision fast path can leave stale tools.
3. Verify saved overrides remain dormant while catalog-scoped session tools retain authority.

### `packages/ai-parrot-server/src/parrot/manager/studio_builder.py` (MODIFY)

Anchor :180 (occurrences: 1, grep -Fc verified)

```python
        bot._studio_agent_id = rec.agent_id
```

Stamp the agent directory after the identity assignment.
Insert `bot._agent_datasets_dir = Path(AGENTS_DIR) / str(rec.agent_id)` before policy binding. Preserve the runtime directory for other resources.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

Anchor :1719 (occurrences: 1, grep -Fc verified)

```python
    async def _apply_user_toolkit_overrides(
```

Filter file-backed overrides before hydration.
Respect the existing signature. On a revision change drop only tools belonging to the previous generic dataset override. Rebind authorized session tools first, otherwise bot tools. Keep unrelated overrides and saved records.

### `packages/ai-parrot-server/tests/manager/test_studio_builder.py` (MODIFY)

Anchor :178 (occurrences: 1, grep -Fc verified)

```python
async def test_kb_and_skills_written_where_the_core_hooks_read_them(configure, root):
```

Add a sibling async builder regression.
Reuse configure and root. Write the UUID file outside runtime assets, build, clean up, edit and rebuild a new version. Assert policy refusal prevents application.

### `packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py` (MODIFY)

Anchor :73 (occurrences: 1, grep -Fc verified)

```python
async def test_replace_not_duplicate(agent, talk, monkeypatch):
```

Add sibling async override regressions.
Use agent, talk and monkeypatch to observe hydration and owner identity across changed revisions with and without a session catalog. Include the unchanged no-file path.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/src/parrot/manager/studio_builder.py` — Verify saved overrides remain dormant while catalog-scoped session tools retain authority.
- [ ] Verify the cases below against the actual public entry points and remove any planning markers.

## Acceptance Criteria

- [ ] The database Studio UUID path remains readable across version rebuilds.
- [ ] AgentTalk cannot replace file-backed dataset tools with a generic override.
      Stale replacements are resolved and unrelated overrides still work.

## Validation Commands

- `pytest -q packages/ai-parrot-server/tests/manager/test_studio_builder.py packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py`

## Test Specification

Run the builder and override tests with conflicting runtime and UUID fixtures. Assert one durable lookup, fresh version behavior, no generic hydration, stale-owner removal, unrelated tool retention and no grant expansion.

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
9. **Close the task** with `parrot sdd task close TASK-6500 agent-datasets-yaml verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---


## Completion Note


- Task: TASK-6500
- Feature: agent-datasets-yaml
- Implementation SHA: 2d05c87bb329ef123f5a1430e7839827fe2b486d
- Closed at (UTC): 2026-12-16T02:21:03+00:00
- Fix commits: 2d05c87bb329ef123f5a1430e7839827fe2b486d

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review_fix | Merge-tier outcome=failed; compared with base by swapping changed src files: one regression (test_tooling_identity, unconditional _resolve_spec_class) fixed in 2d05c87; remaining reds also fail at base. Feedback id coder-feedback:a063b06fa31fff6ac2cdf0e2 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 323.1s · Tokens: 3388076 in/10338 out |
