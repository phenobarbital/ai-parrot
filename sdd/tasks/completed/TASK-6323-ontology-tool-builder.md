# TASK-6323: Guarded tools II — OntologyToolBuilder, factories and declarative guards

**Feature**: FEAT-1007 — OntologyAgent declarativo
**Spec**: `sdd/specs/declarative-ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6321, TASK-6322
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4 (second half). The builder replaces the per-chapter branches of the example's
`build_ontology_tools` (agents/ontology_agent_support/tools.py:248) with **one loop over declared
`ToolGrant`s**: for the policies authorized this turn it builds each needed toolkit once through a
registered factory, wraps each granted method in `PolicyGuardedTool` with the composed guards
(`allowed_from`, `principal_argument`, `max_rows_argument`, then named guards), and returns an
`OntologyToolBundle`. Security-relevant; not delegation-eligible.

---

## Scope

**Ladder**: R3 · replaces the branches of `build_ontology_tools` (tools.py:248) with one loop; reuses `AbstractToolkit.get_tools` (toolkit.py:544, `_method_name` at :636) and the TASK-6322 wrapper/bundle · est. ~330 LOC for all of M4 (this half ~160)

- Append to `guarded_tools.py`: `ToolBuildRequest` (dataclass), `ToolkitFactory` and `GuardFactory`
  type aliases, and `OntologyToolBuilder` (`__init__`, `build`) with private guard builders.
- `__init__` validation: unknown toolkit factory, unknown named guard, incompatible shared grants —
  `ValueError` at construction (AC10, AC40), even without the merger.
- `build()` behaviour exactly as the spec skeleton docstring (materialize=False, one factory call
  per toolkit with only its granting policies, local-manager ownership, status strings, missing
  method / write / remote / duplicate-name errors, partial-resource cleanup).
- Append the builder tests to `test_guarded_tools.py`.

**NOT in scope**: the wrapper and bundle (TASK-6322); the company factories and named guards
(TASK-6331); the agent's handling of build errors (TASK-6329).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py` | MODIFY | `ToolBuildRequest`, `ToolkitFactory`, `GuardFactory`, `OntologyToolBuilder` |
| `packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py` | MODIFY | builder and guard tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.ontology.guarded_tools import Guard, OntologyToolBundle, PolicyGuardedTool, SourceUnavailable  # TASK-6322
from parrot.knowledge.ontology.policy import GraphPolicy, PolicyCatalog          # TASK-6321
from parrot.knowledge.ontology.principal import Principal                        # TASK-6320
from parrot.knowledge.ontology.schema import MergedOntology, ToolGrant           # schema.py:454; ToolGrant from TASK-6319
from parrot.knowledge.ontology.merger import _grant_signature                    # TASK-6319 private helper — same compatibility rule
from parrot.tools.toolkit import AbstractToolkit                                 # toolkit.py:232
from parrot.tools.manager import ToolManager                                     # manager.py:303
```

### Existing Signatures to Use
```python
# tools/toolkit.py
class AbstractToolkit:                                                           # :232
    def get_tools(self, permission_context=None, resolver=None) -> list[AbstractTool]   # :544
    # each generated tool carries tool._method_name (:636) and tool._from_prefixed_toolkit (:637)
# tools/manager.py
class ToolManager:                                                               # :303
    def __init__(self, logger=None, debug=False, include_search_tool: bool = False, ...)  # :313
    def add_tool(self, tool, name=None) -> None                                  # :931 — registers the ORIGINAL ToolkitTool (ownership)
    async def cleanup_toolkits(self) -> None                                     # :3184
# knowledge/ontology/policy.py (TASK-6321)
class PolicyCatalog:
    def role_authorized(self, policy: GraphPolicy, principal: Principal) -> bool
class GraphPolicy:  operation_id: str; scope: dict[str, list[str]]; max_rows: int
# knowledge/ontology/schema.py (TASK-6319)
class MergedOntology:  operations: dict[str, OperationDef]  # OperationDef.group, .tools: list[ToolGrant]
# knowledge/ontology/guarded_tools.py (TASK-6322)
class PolicyGuardedTool(AbstractTool): def __init__(self, inner, guards=(), *, policy_note=None)  # raises ValueError for write/remote
class OntologyToolBundle: tools, toolkits, local_managers, source_status, authorized_tool_names; async def cleanup()
```

### Does NOT Exist
- ~~`build_ontology_tools`~~ in core — the example's function is not imported or copied
- ~~`ToolManager.register_toolkit(toolkit)` for ownership~~ — use a local `ToolManager(include_search_tool=False)` plus `add_tool(original)` for each original tool the toolkit exposes (or reuse a manager the factory already appended to `request.local_managers`)
- ~~first-grant / last-grant precedence~~ — incompatible declarations are errors, never resolved by order (Q9)
- ~~exception text in a generic `unavailable` status~~ — only `SourceUnavailable` messages are user-visible (AC12)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit.get_tools",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.add_tool",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.cleanup_toolkits",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#MergedOntology"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Guard order per tool: `allowed_from` → `principal_argument` → `max_rows_argument` → named guards (AC9, `test_named_guard_runs_after_declared_guards`).
  - `allowed_from`: for each `arg -> key`, the value must be in the **union** of `policy.scope[key]` over the policies granting that exact `(toolkit, method)` (AC9).
  - `principal_argument`: value must equal `principal.entity_key`, unless `catalog.role_authorized(policy, principal)` holds for a granting policy.
  - `max_rows_argument`: value absent, or an `int` that is not a `bool` and `<=` the **largest** `max_rows` of the granting policies.
- Guard factories receive the single compatible grant and only the policies granting that exact `(toolkit, method)` — not every policy of the toolkit or group.
- `source_status` per group: `'available'`; `'overview_only'` when the group's authorized operations grant no tool; `'unavailable: <SourceUnavailable message>'`; or the fixed `'unavailable: source is currently unavailable.'` for any other factory exception (logged by type name only — AC12).
- Resource ownership: before publishing wrappers, keep the toolkit's original tools in exactly one local manager (reuse one the factory registered in `request.local_managers`; never register a toolkit in two managers). Only wrappers go to `bundle.tools`.
- On any error or cancellation while building, `await bundle.cleanup()` (or the partial managers) **before** propagating.
- `materialize=False`: no factory call; `authorized_tool_names` = sorted `'<toolkit>.<method>'`; every group with a grant is `'available'`.

---

## Implementation Blueprint

### Steps (in order)
1. Append the types and builder below to `guarded_tools.py` — *why*: fixed by the spec skeleton.
2. Fill `__init__` validation — *why*: AC10/AC40 must fail at `configure()`, never at call time.
3. Fill `build()` — grouping, factory calls, ownership, wrapping, statuses, cleanup on failure — *why*: AC7, AC9, AC11, AC12.
4. Fill the three private guard builders — *why*: AC9 composition.
5. Append the builder tests — *why*: spec §4 M4 builder rows.

### `packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py` (MODIFY)
```python
# Add to the imports: from collections.abc import Awaitable, Mapping; from parrot.knowledge.ontology.merger import _grant_signature;
#   from parrot.knowledge.ontology.policy import GraphPolicy, PolicyCatalog;
#   from parrot.knowledge.ontology.principal import Principal; from parrot.knowledge.ontology.schema import MergedOntology, ToolGrant
# APPEND at the end of the module (after class OntologyToolBundle):


@dataclass
class ToolBuildRequest:
    """What a toolkit factory receives for one turn."""

    principal: Principal
    policies: Mapping[str, GraphPolicy]          # authorized policies that grant this toolkit
    local_managers: list[ToolManager]            # register resource ownership before an await can fail


ToolkitFactory = Callable[[ToolBuildRequest], Awaitable[AbstractToolkit]]
"""Returns a request-owned toolkit, never a pooled/shared one. Registers its resource-owning
manager in ``local_managers`` before fallible setup awaits; cleans partial acquisitions it cannot
register yet."""

GuardFactory = Callable[[ToolGrant, Sequence[GraphPolicy], Principal], Guard]
"""Builds a named guard for one tool from the policies that grant it."""

_GENERIC_UNAVAILABLE = "unavailable: source is currently unavailable."


class OntologyToolBuilder:
    """Builds the guarded tools the authorized policies grant, for one turn."""

    def __init__(
        self,
        ontology: MergedOntology,
        catalog: PolicyCatalog,
        *,
        toolkit_factories: Mapping[str, ToolkitFactory],
        guard_factories: Mapping[str, GuardFactory] | None = None,
    ) -> None:
        """Validate every declared grant against the registered factories.

        Raises:
            ValueError: When a ToolGrant names a toolkit or a named guard with no factory, or grants
                sharing (toolkit, method) have incompatible declarations.
        """
        self._ontology = ontology
        self._catalog = catalog
        self._toolkit_factories = dict(toolkit_factories)
        self._guard_factories = dict(guard_factories or {})
        # FILL IN: walk ontology.operations; unknown toolkit / guard -> ValueError naming operation;
        #          compatibility via _grant_signature across all operations -> ValueError — AC10, AC40

    async def build(
        self, policies: Mapping[str, GraphPolicy], principal: Principal, *, materialize: bool = True
    ) -> OntologyToolBundle:
        """Tools granted by the authorized policies (see the spec M4 skeleton docstring)."""
        bundle = OntologyToolBundle()
        # FILL IN: group grants by (toolkit, method) over the operations of `policies`, remembering the
        #          granting policies per pair and the groups per toolkit; groups with no grant -> 'overview_only'
        if not materialize:
            # FILL IN: authorized_tool_names + 'available' statuses, no factory call — AC20 support
            return bundle
        try:
            for toolkit_name in sorted({pair[0] for pair in ()}):  # FILL IN: iterate the needed toolkits
                ...  # FILL IN: factory(ToolBuildRequest(...)) once; SourceUnavailable / other Exception -> statuses;
                #      ownership manager; match methods on _method_name (else name) — missing method,
                #      duplicate exposed name -> ValueError; wrap with PolicyGuardedTool(inner, guards, policy_note=...)
        except BaseException:
            await bundle.cleanup()
            raise
        return bundle

    def _guards_for(
        self, grant: ToolGrant, policies: Sequence[GraphPolicy], principal: Principal
    ) -> tuple[list[Guard], str]:
        """Composed guards (declared order) and the policy note for one tool."""
        # FILL IN: _allowed_from_guard, _principal_guard, _max_rows_guard, then named guard factories;
        #          note states allowed values, the self-service rule and the row cap
        raise NotImplementedError
```
**Why this shape**: public names and signatures are fixed by the spec skeleton; `_guards_for` and
the three per-kind guard builders are private. Use `_grant_signature` from the merger so the
compatibility rule has one definition. The `for toolkit_name in sorted({pair[0] for pair in ()})`
line is a placeholder for the iteration you build — replace it.

### `packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py` (MODIFY)
```python
# AFTER — append at the end of the file (TASK-6322 created it); reuse its _RecordingToolkit.
def test_guard_allowed_from_denies_outside_scope() -> None: ...           # FILL IN: PermissionError; inner not called
def test_guard_principal_argument_self_only() -> None: ...                # FILL IN: own key ok; other key denied; role-authorized ok
def test_guard_max_rows() -> None: ...                                    # FILL IN: above cap, bool, non-int denied; absent ok
async def test_shared_tool_unions_scope_and_takes_largest_cap() -> None: ...  # FILL IN
def test_builder_rejects_incompatible_shared_grants() -> None: ...         # FILL IN: direct construction; unrelated policies add no scope
def test_named_guard_runs_after_declared_guards() -> None: ...            # FILL IN: order; unknown name rejected at construction
async def test_builder_materialize_false_calls_no_factory() -> None: ...  # FILL IN: names as Toolkit.method
async def test_builder_source_unavailable_and_factory_error() -> None: ...# FILL IN: both statuses; no exception text in the generic one
async def test_builder_only_builds_granted_toolkits() -> None: ...        # FILL IN: unauthorized op's factory never called; at most once per turn
async def test_builder_cleans_partial_resources() -> None: ...            # FILL IN: factory/guard/missing-method/name-collision failure and cancellation
```

### FILL IN checklist
- [ ] `__init__` validation; bounded by AC10, AC40
- [ ] `build` grouping, materialize=False, factory calls, ownership, wrapping, statuses, cleanup; bounded by AC7, AC9, AC11, AC12
- [ ] `_guards_for` + per-kind guard builders; bounded by AC9 and Key Constraints
- [ ] ten tests with real bodies

---

## Acceptance Criteria

- [ ] AC7: a tool reaches the bundle only when an authorized policy grants it.
- [ ] AC9: a tool granted by several policies is guarded with the union of their scopes and the largest `max_rows`.
- [ ] AC10: a `ToolGrant` naming an unregistered toolkit or guard fails at construction.
- [ ] AC11: a toolkit factory is called only for granted toolkits, at most once per turn.
- [ ] AC12: a `source_status` reason never contains exception text unless a factory raised `SourceUnavailable`.
- [ ] AC40 (builder half): incompatible shared grants fail before materialization.
- [ ] `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py -q`

---

## Test Specification

See the MODIFY block above (spec §4, M4 builder rows).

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
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6323 declarative-ontology-agent verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6323
- Feature: declarative-ontology-agent
- Implementation SHA: a77ef383c5f8019de7fada70d229f862243ac6c3
- Closed at (UTC): 2026-12-11T00:27:16+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 607s · Tokens: n/a |
