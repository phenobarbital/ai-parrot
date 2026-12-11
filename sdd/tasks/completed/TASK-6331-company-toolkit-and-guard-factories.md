# TASK-6331: Example — company toolkit factories and named guards

**Feature**: FEAT-1007 — OntologyAgent declarativo
**Spec**: `sdd/specs/declarative-ontology-agent.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6323
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 8 (first, additive half). With the core builder (TASK-6323), the company example no
longer hand-builds tools per chapter (`build_ontology_tools`, agents/ontology_agent_support/tools.py:248).
It only registers **how to build** each toolkit (`ToolkitFactory`) and its two domain-specific
guards (`GuardFactory`): `readonly_sql` and `jql_projects`. The dataset allowlist, the labor
self-service rule and the Jira row cap become YAML declarations (`allowed_from`,
`principal_argument`, `max_rows_argument`) handled by core.

This task only **adds** `company_toolkit_factories` and `company_guard_factories` next to the old
code, so the example keeps working; TASK-6332 switches the agent over and deletes the old code.

---

## Scope

**Ladder**: R2 · reuses `_validate_readonly_sql` / `_extract_jql_projects` / `_JQL_NEGATED_PROJECT` (tools.py:58, :42, :36), `configure_finance_datasets` (bootstrap.py:720), `DemoWorkforceToolkit`, `JiraToolkit.set_tool_manager` (parrot_tools/jiratoolkit.py:1456) · est. ~90 LOC

- Add to `agents/ontology_agent_support/tools.py`:
  `company_toolkit_factories(config, assets_dir) -> dict[str, ToolkitFactory]` and
  `company_guard_factories() -> dict[str, GuardFactory]`, exactly as the spec M8 skeleton.
- Add `test_company_toolkit_factories` and `test_company_named_guards` to
  `packages/ai-parrot/tests/bots/test_ontology_company_agent.py`.

**NOT in scope**: deleting `PolicyGuardedTool`, `OntologyToolBundle`, `build_ontology_tools` or the
old guards (TASK-6332); changing the agent, YAML or seed (TASK-6332).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `agents/ontology_agent_support/tools.py` | MODIFY | add the two factory registries |
| `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` | MODIFY | factory and guard tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# already imported in agents/ontology_agent_support/tools.py
from parrot.tools.dataset_manager import DatasetManager           # tools.py:15
from parrot.tools.manager import ToolManager                      # tools.py:16
from parrot_tools.demo_workforce import DemoWorkforceToolkit      # tools.py:17
from .bootstrap import configure_finance_datasets                 # tools.py:19
from .models import CompanyAgentConfig                            # tools.py:20 (with CompanyPolicy — leave that import for TASK-6332)
# new
from parrot.knowledge.ontology.guarded_tools import (GuardFactory, SourceUnavailable, ToolBuildRequest,
    ToolkitFactory)                                               # TASK-6322 / TASK-6323
from parrot.knowledge.ontology.policy import GraphPolicy          # TASK-6321
from parrot.knowledge.ontology.principal import Principal         # TASK-6320
from parrot.knowledge.ontology.schema import ToolGrant            # TASK-6319
# lazy, inside the Jira factory (as today, tools.py:374):
from parrot_tools.jiratoolkit import JiraToolkit
```

### Existing Signatures to Use
```python
# agents/ontology_agent_support/tools.py
_JQL_NEGATED_PROJECT = re.compile(r"""\bproject\s*(?:!=|not\s+in\b)""", re.IGNORECASE)   # :36
def _extract_jql_projects(jql: str) -> set[str]                                         # :42 — upper-cased keys
def _validate_readonly_sql(sql: str) -> None                                            # :58 — ValueError empty; PermissionError otherwise
async def _read_json_asset(assets_dir: Path, relative_path: str) -> dict[str, Any]      # :243
#   current behaviours to reproduce: DatasetManager(generate_guide=False, expose_admin_tools=False) +
#   configure_finance_datasets (:288-289); DemoWorkforceToolkit(fixture) from workforce.fixture.json (:342-343);
#   Jira: ToolManager(include_search_tool=False); JiraToolkit(verify_credentials=False); set_tool_manager (:376-378);
#   demo mode -> "Jira is not connected in demo mode." (:369); _jira_guard JQL rules (:207-221)

# agents/ontology_agent_support/bootstrap.py
async def configure_finance_datasets(manager: DatasetManager, config: CompanyAgentConfig, assets_dir: Path) -> None   # :720

# parrot_tools/jiratoolkit.py
def set_tool_manager(self, manager: ToolManager)                                       # :1456

# TASK-6323: ToolBuildRequest(principal, policies: Mapping[str, GraphPolicy], local_managers: list[ToolManager])
#   ToolkitFactory = Callable[[ToolBuildRequest], Awaitable[AbstractToolkit]]
#   GuardFactory = Callable[[ToolGrant, Sequence[GraphPolicy], Principal], Guard]
```

### Does NOT Exist
- ~~a `max_results` check in `jql_projects`~~ — the row cap is the declarative `max_rows_argument` (core)
- ~~a dataset allowlist guard~~ — `allowed_from: {name: datasets}` (core)
- ~~a labor self-service guard~~ — `principal_argument: employee_id` (core)
- ~~a shared/pooled toolkit~~ — every factory call returns a new, request-owned toolkit

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "agents/ontology_agent_support/tools.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_ontology_company_agent.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Jira factory: outside `config.mode == "connected"` raise `SourceUnavailable("Jira is not connected in demo mode.")`
  before creating anything. In connected mode create the local `ToolManager`, **append it to
  `request.local_managers` first**, then build `JiraToolkit` and call `set_tool_manager` — the
  builder reuses that owner instead of registering the toolkit twice.
- `jql_projects`: allowed projects = upper-cased union of `policy.scope.get("projects", [])` over
  the granting policies. The guard rejects a non-str/blank `jql` (`ValueError`), any negated
  project filter, and any JQL whose referenced projects are empty or not a subset (`PermissionError`),
  with the current messages (:212-219).
- `readonly_sql`: `sql = kwargs.get("sql")`; `None` passes; non-str → `ValueError`; else
  `_validate_readonly_sql(sql)`.

---

## Implementation Blueprint

### Steps (in order)
1. Add the imports — *why*: types for the factory maps.
2. Append the two functions before `__all__` and add their names to `__all__` — *why*: the agent (TASK-6332) imports them.
3. Add the tests — *why*: these guards replace denials covered by the deleted executor tests.

### `agents/ontology_agent_support/tools.py` (MODIFY)
```python
# AFTER — insert above `__all__ = [` (verified: tools.py:429)
# occurrences: 1 (verified: grep -c '^__all__ = \[' agents/ontology_agent_support/tools.py)
def company_toolkit_factories(config: CompanyAgentConfig, assets_dir: Path) -> dict[str, ToolkitFactory]:
    """Request-owned toolkit factories for the company ontology's ToolGrants."""

    async def _datasets(request: ToolBuildRequest) -> DatasetManager:
        datasets = DatasetManager(generate_guide=False, expose_admin_tools=False)
        await configure_finance_datasets(datasets, config, assets_dir)
        return datasets

    async def _workforce(request: ToolBuildRequest) -> DemoWorkforceToolkit:
        return DemoWorkforceToolkit(await _read_json_asset(assets_dir, "workforce.fixture.json"))

    async def _jira(request: ToolBuildRequest) -> Any:
        # FILL IN — Key Constraints (Jira factory)
        raise NotImplementedError

    return {"DatasetManager": _datasets, "DemoWorkforceToolkit": _workforce, "JiraToolkit": _jira}


def company_guard_factories() -> dict[str, GuardFactory]:
    """Named guards the company ontology references: ``readonly_sql`` and ``jql_projects``."""

    def _readonly_sql(grant: ToolGrant, policies: Sequence[GraphPolicy], principal: Principal) -> Callable[[dict[str, Any]], None]:
        def _check(kwargs: dict[str, Any]) -> None:
            # FILL IN — Key Constraints (readonly_sql)
            raise NotImplementedError

        return _check

    def _jql_projects(grant: ToolGrant, policies: Sequence[GraphPolicy], principal: Principal) -> Callable[[dict[str, Any]], None]:
        allowed = frozenset(p.upper() for policy in policies for p in policy.scope.get("projects", []))
        # FILL IN: _check(kwargs) — Key Constraints (jql_projects)
        raise NotImplementedError

    return {"readonly_sql": _readonly_sql, "jql_projects": _jql_projects}
```
Add `from collections.abc import Sequence` to the imports and `"company_guard_factories"`,
`"company_toolkit_factories"` to `__all__`.

### `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` (MODIFY)
```python
# AFTER — append at the end of the file (after `def test_seed_allows_nav_and_not_finance_for_jira` at :697)
@pytest.mark.asyncio
async def test_company_toolkit_factories(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Demo: datasets and workforce build request-owned toolkits; Jira raises SourceUnavailable without side effects."""
    # FILL IN: load support through _load_agent_module(monkeypatch); build a CompanyAgentConfig(mode="demo", ...)


def test_company_named_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    """readonly_sql and jql_projects deny mutating SQL, multi-statements, negated/unauthorized projects."""
    # FILL IN: one assertion per denial the deleted executor tests covered (SQL mutation, multiple statements,
    #          non-SELECT, empty JQL, negated project, project outside scope, no project filter)
```

### FILL IN checklist
- [ ] Jira factory; bounded by Key Constraints
- [ ] two guard bodies; bounded by Key Constraints
- [ ] two tests with real bodies

---

## Acceptance Criteria

- [ ] AC12 (example half): the Jira factory's `SourceUnavailable` text is the only reason shown to users.
- [ ] The existing tests of `test_ontology_company_agent.py` still pass (old code untouched).
- [ ] `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_ontology_company_agent.py -q`

---

## Test Specification

`test_company_toolkit_factories`, `test_company_named_guards` (spec §4 Integration Tests:
"replace deleted selector-only assertions with guard/validation regressions").

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug declarative-ontology-agent --feature-id FEAT-1007`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/declarative-ontology-agent.json`
4. **Verify the Codebase Contract** before writing any code; update it first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:`; never change a fixed signature or path
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6331 declarative-ontology-agent verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6331
- Feature: declarative-ontology-agent
- Implementation SHA: c34ac64a5a7788ec152d3aa58651ffe065ca6bc0
- Closed at (UTC): 2026-12-11T00:43:16+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 159s · Tokens: 135341 in / 13167 out |
