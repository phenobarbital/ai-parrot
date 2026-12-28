# TASK-6651: Result guards for ontology-guarded tools (NamedGuard / ResultGuard hook)

**Feature**: FEAT-1051 — google-client tech debt
**Spec**: `sdd/specs/google-client-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:896097f250cf`

---

## Context

Spec §1 P7 and §2 M5 (`issue:896097f250cf`, major, remainder). `31111f3f2a` already writes the policy row cap into the
finance SQL as a `LIMIT` and bounds the Jira window to 31 days (`test_company_named_guards` guards it). What remains is the
result-side checks the removed `CompanyPolicyExecutor` (FEAT-1007) did. Today `PolicyGuardedTool._execute`
(`knowledge/ontology/guarded_tools.py:82`) runs guards on arguments only, so no guard can see a result.

**Decision (spec `## Decisions`, `ontology-result-guards`)**: a result-side hook is needed. Ontology-guarded tools run named
result guards after the inner tool and withhold a result a guard refuses. Rejected: arguing the result checks away and
documenting only; a `ToolGrant` schema field for result guards. A named guard factory may now return a `NamedGuard` that
carries an argument guard, a result guard, or both; a plain `Guard` keeps working unchanged.

TASK-6652 (the company example) builds on this API and depends on this task.

---

## Scope

**Ladder**: R6 · extends `PolicyGuardedTool._execute` (`guarded_tools.py:82`), `OntologyToolBuilder._guards_for` (`:389`)
and the `GuardFactory` alias (`:158`) · est. ~35 LOC

- `ResultGuard = Callable[[dict[str, Any], Any], None]` (module level, after `Guard`): receives the call's kwargs (after the
  argument guards rewrote them) and the inner tool's raw result; raises `PermissionError` to withhold the result.
- `@dataclass(frozen=True) class NamedGuard` with `arguments: Guard | None = None` and `result: ResultGuard | None = None`.
- `GuardFactory = Callable[[ToolGrant, Sequence[GraphPolicy], Principal], Guard | NamedGuard]`.
- `PolicyGuardedTool.__init__(inner, guards=(), *, result_guards: Sequence[ResultGuard] = (), policy_note=None)`;
  `_execute` runs the argument guards, awaits the inner tool (unchanged `_current_pctx` handling), then every result guard
  in order, then returns the result. A raising result guard discards the result: the error reaches the caller the same
  way an argument guard's denial does (`ToolResult.status == "error"`).
- `_guards_for` returns `(guards, result_guards, note)` and splits a `NamedGuard` into its parts; the build site (:315-316)
  passes `result_guards=`. The note text stays `named guard '<name>' applies`.
- `wiki/knowledge/ontology-governed-operations.md` documents result guards (Public API names + the Guard kinds table).

**NOT in scope**: any company-example guard (TASK-6652); the `ToolGrant` schema; catalog confinement; the module has no
`__all__` (do not add one).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py` | MODIFY | `ResultGuard`, `NamedGuard`, `result_guards`, `_guards_for` split |
| `packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py` | MODIFY | 2 new tests |
| `wiki/knowledge/ontology-governed-operations.md` | MODIFY | document result guards |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py:3-17 (already present)
from __future__ import annotations
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
# packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py:13-19 imports OntologyToolBuilder, OntologyToolBundle,
#   PolicyGuardedTool, SourceUnavailable, ToolBuildRequest from parrot.knowledge.ontology.guarded_tools — add NamedGuard
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py
Guard = Callable[[dict[str, Any]], None]                                                     # :22
class PolicyGuardedTool(AbstractTool):                                                       # :30
    def __init__(self, inner: AbstractTool, guards: Sequence[Guard] = (), *, policy_note: str | None = None) -> None: ...  # :33
        # :53 self._guards = tuple(guards)
    async def _execute(self, **kwargs: Any) -> Any: ...                                       # :82-93
GuardFactory = Callable[[ToolGrant, Sequence[GraphPolicy], Principal], Guard]                # :158
class OntologyToolBuilder:                                                                    # :164
    async def build(...)                                                                      # :215; :315-316 call _guards_for / PolicyGuardedTool
    def _guards_for(self, grant: ToolGrant, policies: Sequence[GraphPolicy], principal: Principal
                    ) -> tuple[list[Guard], str]: ...                                          # :389; named guards at the end of the method
# callers: only build() calls _guards_for; tests/bots/test_ontology_agent.py:559 monkeypatches it with a raising function
#   (unaffected); tests/knowledge/ontology/test_peer_tools.py:93 builds PolicyGuardedTool(tool) (unaffected)
# packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py helpers
class _RecordingToolkit(AbstractToolkit): ...   # :34; lookup(name) -> name.upper(), records toolkit.calls
def _tool(toolkit, name) -> AbstractTool: ...    # :120
def _ontology(operations) / _operation(group, *grants) / _policy(operation_id, ...) / _principal(...) / _catalog()   # :316-366
async def test_guard_denial_happens_before_inner_tool() -> None: ...   # :212 (denial gives result.status == "error")
async def test_named_guard_runs_after_declared_guards() -> None: ...   # :536 (builder + guard_factories pattern)
```

### Does NOT Exist
- No `NamedGuard`, `ResultGuard` or `result_guards` in `guarded_tools.py`; no `__all__` there.
- No `test_named_result_guard_withholds_result` / `test_named_guard_runs_arguments_then_result`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py", "action": "MODIFY"},
    {"path": "wiki/knowledge/ontology-governed-operations.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py#PolicyGuardedTool",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py#PolicyGuardedTool._execute",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py#OntologyToolBuilder.build",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py#OntologyToolBuilder._guards_for",
    "sym:packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py#test_named_guard_runs_after_declared_guards"
  ]
}
```

---

## Implementation Notes

- `NamedGuard` is a frozen dataclass; factories never return tuples (spec §7).
- Result guards run outside the `try/finally` that resets `_current_pctx`, after the inner call returned.
- The existing argument-only factories (`readonly_sql`, `jql_projects`, test factories) return plain callables and must
  keep working unchanged.

---

## Implementation Blueprint

### Steps (in order)
1. `ResultGuard`, `NamedGuard`, the `GuardFactory` alias — *why*: the API (spec decision).
2. `PolicyGuardedTool` `result_guards` — *why*: the hook.
3. `_guards_for` split + build site — *why*: factories can declare result guards.
4. Tests, then the wiki page.

### `packages/ai-parrot/src/parrot/knowledge/ontology/guarded_tools.py` (MODIFY)
```python
# INSERT after the Guard alias and its docstring (:22-23):
ResultGuard = Callable[[dict[str, Any], Any], None]
"""Check one call's guarded kwargs and the inner tool's raw result; raise PermissionError to withhold it."""


@dataclass(frozen=True)
class NamedGuard:
    """What a GuardFactory may return when its guard also (or only) checks results."""

    arguments: Guard | None = None
    result: ResultGuard | None = None

# :33 signature becomes
    def __init__(
        self,
        inner: AbstractTool,
        guards: Sequence[Guard] = (),
        *,
        result_guards: Sequence[ResultGuard] = (),
        policy_note: str | None = None,
    ) -> None:
# :53 add below self._guards = tuple(guards)
        self._result_guards = tuple(result_guards)

# :82-93 _execute becomes
    async def _execute(self, **kwargs: Any) -> Any:
        """Run every argument guard, the inner tool with this call's permission context, then every result guard."""
        for guard in self._guards:
            guard(kwargs)
        # _execute() is called directly below, so open the inner tool's lazy resources here.
        if self._inner.auto_open:
            await self._inner._ensure_open()
        self._inner._current_pctx = self._current_pctx
        try:
            result = await self._inner._execute(**kwargs)
        finally:
            self._inner._current_pctx = None
        for result_guard in self._result_guards:
            result_guard(kwargs, result)
        return result

# :158
GuardFactory = Callable[[ToolGrant, Sequence[GraphPolicy], Principal], Guard | NamedGuard]
"""Build a named guard (an argument Guard, or a NamedGuard with argument and/or result checks) from one grant."""

# :315-316 in build()
                    guards, result_guards, policy_note = self._guards_for(grant, granting_policies, principal)
                    wrapped = PolicyGuardedTool(original, guards, result_guards=result_guards, policy_note=policy_note)

# _guards_for (:389): return type tuple[list[Guard], list[ResultGuard], str]; docstring mentions result guards;
# REPLACE the named-guard loop and the return with:
        result_guards: list[ResultGuard] = []
        for guard_name in grant.guards:
            built = self._guard_factories[guard_name](grant, policies, principal)
            if isinstance(built, NamedGuard):
                if built.arguments is not None:
                    guards.append(built.arguments)
                if built.result is not None:
                    result_guards.append(built.result)
            else:
                guards.append(built)
            notes.append(f"named guard {guard_name!r} applies")

        return guards, result_guards, "; ".join(notes) or "authorized by an ontology operation"
```

### `wiki/knowledge/ontology-governed-operations.md` (MODIFY)
```markdown
<!-- Public API: add a bullet -->
- [`NamedGuard` / `ResultGuard`](ref:parrot.knowledge.ontology.guarded_tools) — a named guard with argument and/or result checks
<!-- Guard kinds table: extend the Named guard row's Enforcement, then add one paragraph under the table: -->
A named guard factory returns either a plain argument guard or a `NamedGuard(arguments=..., result=...)`. Result guards run
after the tool, in declaration order, see the arguments as the argument guards left them, and raise `PermissionError` to
withhold the result: the model receives an error instead of the data.
```

---

## Acceptance Criteria

- [ ] AC1 (spec AC12) A `GuardFactory` may return a `NamedGuard`; a plain `Guard` keeps working (existing tests green).
- [ ] AC2 (spec AC13) Result guards run after the inner tool, in order, see the rewritten kwargs, and a raising one
      withholds the result (the caller gets an error result).
- [ ] AC3 (spec AC14) `wiki/knowledge/ontology-governed-operations.md` documents result guards.
- [ ] AC4 Every Validation Command passes; `ruff check` is clean on both Python files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_guarded_tools.py -q`
- `pytest packages/ai-parrot/tests/bots/test_ontology_turn_tools.py -q`
- `pytest packages/ai-parrot/tests/bots/test_ontology_agent.py -q`

---

## Test Specification

```python
async def test_named_result_guard_withholds_result() -> None:
    """A raising result guard turns a success into an error result; the inner tool ran exactly once."""
    toolkit = _RecordingToolkit()
    seen: list[dict[str, Any]] = []

    def refuse(kwargs: dict[str, Any], result: Any) -> None:
        seen.append(dict(kwargs))
        raise PermissionError("result outside the policy")

    wrapper = PolicyGuardedTool(_tool(toolkit, "lookup"), result_guards=(refuse,))
    denied = await wrapper.execute(name="public")
    assert denied.status == "error"
    assert toolkit.calls == [("lookup", "public")]
    assert seen == [{"name": "public"}]

    passing = PolicyGuardedTool(_tool(toolkit, "lookup"), result_guards=(lambda kwargs, result: None,))
    allowed = await passing.execute(name="alice")
    assert allowed.status == "success"
    assert allowed.result == "ALICE"


async def test_named_guard_runs_arguments_then_result() -> None:
    """A NamedGuard's argument part runs first; its result part sees the rewritten kwargs."""
    order: list[str] = []

    def named_factory(grant: ToolGrant, policies: Sequence[GraphPolicy], principal: Principal) -> NamedGuard:
        def rewrite(kwargs: dict[str, Any]) -> None:
            order.append("arguments")
            kwargs["name"] = kwargs["name"].lower()

        def check(kwargs: dict[str, Any], result: Any) -> None:
            order.append(f"result:{kwargs['name']}")

        return NamedGuard(arguments=rewrite, result=check)

    async def factory(request: ToolBuildRequest) -> AbstractToolkit:
        return _RecordingToolkit()

    grant = ToolGrant(toolkit="Records", method="lookup", guards=["audit"])
    builder = OntologyToolBuilder(
        _ontology({"read": _operation("records", grant)}),
        _catalog(),
        toolkit_factories={"Records": factory},
        guard_factories={"audit": named_factory},
    )
    bundle = await builder.build({"read": _policy("read")}, _principal())
    result = await bundle.tools[0].execute(name="PUBLIC")
    assert result.status == "success"
    assert order == ["arguments", "result:public"]
    await bundle.cleanup()
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug google-client-tech-debt --feature-id FEAT-1051`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/google-client-tech-debt.json`
4. **Verify the Codebase Contract** before writing ANY code; if anything changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint, complete every `# FILL IN:` marker, never change a
   signature or path the blueprint fixes
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH` naming every changed
   `packages/*/src`; collect client-package tests from their package directory (spec §4 Validation Notes)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6651 google-client-tech-debt verified`
   (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6651
- Feature: google-client-tech-debt
- Implementation SHA: 35c63e0626c989a7f40640cdf893a57e944b6529
- Closed at (UTC): 2026-12-20T18:28:28+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 298.0s · Tokens: n/a |
