# TASK-5789: Framework tool wrappers for the glossary operations and the glossary_present manifest

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5788
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 8 (framework side). The MCP server has two transports; the framework one mounts
`AbstractTool` wrappers from `parrot_tools.wiki`. `test_mcp_manifest_golden.py` asserts that every mounted
descriptor has a wrapper with an identical description and input schema. This task adds the five glossary
wrappers (reading `GLOSSARY_OPERATIONS`, never repeating the strings), passes `glossary_dir` to the framework
`wiki_query` tool so both transports prepend the same preamble, and adds a `glossary_present` golden config.

---

## Scope

- Create `parrot_tools/wiki/glossary.py`: one `AbstractTool` per glossary operation and `create_glossary_tools`.
- `parrot_tools/wiki/tools.py`: `WikiQueryTool(store, glossary_dir=None)` and
  `create_wiki_tools(..., glossary_dir=None)`.
- `mcp_server.py` `build_framework_tools`: pass `glossary_dir`; add glossary tools when a service is mounted.
- `test_mcp_manifest_golden.py`: add the `glossary_present` configuration; generate its golden file.
- Write `packages/ai-parrot/tests/knowledge/wiki/test_glossary_framework_tools.py`.

**NOT in scope**: transport-neutral registration (done in TASK-5788).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/wiki/glossary.py` | CREATE | Five wrappers + factory |
| `packages/ai-parrot-tools/src/parrot_tools/wiki/tools.py` | MODIFY | `glossary_dir` for `WikiQueryTool` |
| `packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py` | MODIFY | Wire wrappers into `build_framework_tools` |
| `packages/ai-parrot/tests/knowledge/wiki/test_mcp_manifest_golden.py` | MODIFY | `glossary_present` config |
| `packages/ai-parrot/tests/knowledge/wiki/golden/mcp_manifests/glossary_present.json` | CREATE | Generated golden |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_framework_tools.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.tools.abstract import AbstractTool, ToolResult          # verified: parrot_tools/wiki/schema.py
from parrot.knowledge.wiki.operations import OperationResult        # verified: operations.py:35
from parrot.knowledge.wiki.glossary.operations import GLOSSARY_OPERATIONS, op_glossary_add, op_glossary_define, \
    op_glossary_gaps, op_glossary_list, op_glossary_resolve         # TASK-5787
from parrot.knowledge.wiki.glossary.service import GlossaryService  # TASK-5783
```

### Existing Signatures to Use
```python
# packages/ai-parrot-tools/src/parrot_tools/wiki/tools.py
def _to_tool_result(result: OperationResult) -> ToolResult          # line 87 — reuse it
class WikiQueryTool(AbstractTool):                                  # line 94
    def __init__(self, store: BaseWikiStore):                       # line 110
        super().__init__(name=self.name, description=self.description); self._store = store
    async def _execute(self, question, budget_tokens=DEFAULT_BUDGET_TOKENS, namespace=None, include_symbols=False) -> str:
        ...; return (await op_query(self._store, params)).text      # line 124
def create_wiki_tools(store, root=None, config=None, ledger_service=None) -> list[AbstractTool]   # line 608
        WikiQueryTool(store),                                       # line 632

# packages/ai-parrot-tools/src/parrot_tools/wiki/schema.py — wrapper template:
class _SchemaTool(AbstractTool):
    def __init__(self, service): super().__init__(name=self.name, description=self.description); self._service = service
class WikiSchemaSearchTool(_SchemaTool):
    name = "wiki_schema_search"; description = __doc__; args_schema = SchemaSearchInput
    async def _execute(self, query: str, limit: int = 20) -> ToolResult: ...

# packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py
def build_framework_tools(context: WikiOperationContext) -> tuple[list[Any], list[Any]]   # line 347
    tools = create_wiki_tools(read_store, root=root, config=config, ledger_service=context.ledger_service)  # line 364
        tools = tools + create_schema_tools(read_store, root, config, context.schema_service)              # line 387

# packages/ai-parrot/tests/knowledge/wiki/test_mcp_manifest_golden.py
CONFIGS = ["minimal_local", "ledger", "decisions", "schema_present", "schema_absent", "federated",
           "bulk_on", "bulk_off", "vault", "remote_proxy"]                                  # line 21
def _configuration(config_name: str, root: Path) -> tuple[WikiProjectConfig, dict[str, Any]]  # elif chain;
    # "schema_present" does (root / ".git").mkdir() and creates the plane; "federated" uses asyncio.run(...)
# Regenerate goldens with UPDATE_GOLDEN=1 (only the new file must change).
```

### Does NOT Exist
- ~~`parrot_tools.wiki.glossary`~~ — created here.
- ~~Literal description strings in the wrappers~~ — set `description = GLOSSARY_OPERATIONS[name][1]` and
  `args_schema = GLOSSARY_OPERATIONS[name][0]`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-tools/src/parrot_tools/wiki/glossary.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-tools/src/parrot_tools/wiki/tools.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_mcp_manifest_golden.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/golden/mcp_manifests/glossary_present.json", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_framework_tools.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/wiki/tools.py#WikiQueryTool",
    "sym:packages/ai-parrot-tools/src/parrot_tools/wiki/tools.py#create_wiki_tools",
    "sym:packages/ai-parrot-tools/src/parrot_tools/wiki/tools.py#_to_tool_result",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py#build_framework_tools"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Create `parrot_tools/wiki/glossary.py` — *why*: framework transport needs one wrapper per descriptor.
2. Add `glossary_dir` to `WikiQueryTool` / `create_wiki_tools` — *why*: both transports must return the same
   `wiki_query` text.
3. Wire both into `build_framework_tools` — *why*: wrappers are mounted only with a glossary service.
4. Add the `glossary_present` configuration and generate only its golden file; run the whole manifest test.
5. Write the unit tests.

### `packages/ai-parrot-tools/src/parrot_tools/wiki/glossary.py` (CREATE)
```python
"""Framework wrappers for the glossary operations (FEAT-917)."""
from __future__ import annotations

from typing import Any

from parrot.knowledge.wiki.glossary.operations import (
    GLOSSARY_OPERATIONS, op_glossary_add, op_glossary_define, op_glossary_gaps, op_glossary_list, op_glossary_resolve,
)
from parrot.knowledge.wiki.glossary.service import GlossaryService
from parrot.tools.abstract import AbstractTool, ToolResult
from parrot_tools.wiki.tools import _to_tool_result


class _GlossaryTool(AbstractTool):
    """Shared plumbing: name/description/schema come from GLOSSARY_OPERATIONS."""

    _operation: Any = None

    def __init__(self, service: GlossaryService) -> None:
        super().__init__(name=self.name, description=self.description)
        self._service = service

    async def _execute(self, **kwargs: Any) -> ToolResult:
        """Validate the arguments with the operation's input model and run it."""
        params = self.args_schema(**kwargs)
        return _to_tool_result(await type(self)._operation(self._service, params))


class GlossaryDefineTool(_GlossaryTool):
    """Define an internal term of this project's glossary."""

    name = "glossary_define"
    args_schema, description = GLOSSARY_OPERATIONS[name]
    _operation = staticmethod(op_glossary_define)

# FILL IN: GlossaryResolveTool, GlossaryListTool, GlossaryAddTool, GlossaryGapsTool — same three lines each


def create_glossary_tools(service: GlossaryService | None) -> list[AbstractTool]:
    """One AbstractTool per glossary operation; [] when no service is mounted."""
    if service is None:
        return []
    return [GlossaryDefineTool(service)]  # FILL IN: all five, in GLOSSARY_OPERATIONS order
```
**Why this shape**: the class docstrings are for humans; `description` must equal the descriptor's, so it is
read from `GLOSSARY_OPERATIONS`. A generic `_execute(**kwargs)` is correct: `AbstractTool.execute` validates
against `args_schema` and then calls `self._execute(*args, **resolved_kwargs)`
(verified: `parrot/tools/abstract.py:1008-1011`, `:1077`).

### `packages/ai-parrot-tools/src/parrot_tools/wiki/tools.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class WikiQueryTool(AbstractTool):' tools.py) — inside it:
    def __init__(self, store: BaseWikiStore, glossary_dir: Path | None = None):
        super().__init__(name=self.name, description=self.description)
        self._store = store
        self._glossary_dir = glossary_dir

# occurrences: 1 (verified: grep -c '        return (await op_query(self._store, params)).text' tools.py)
# REPLACE (tools.py:124):
        return (await op_query(self._store, params, glossary_dir=self._glossary_dir)).text

# create_wiki_tools (tools.py:608): add keyword `glossary_dir: Path | None = None` (document it) and
# replace `        WikiQueryTool(store),` (tools.py:632, occurrences: 1) with:
        WikiQueryTool(store, glossary_dir=glossary_dir),
```

### `packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    tools = create_wiki_tools(read_store, root=root, config=config, ledger_service=context.ledger_service)' mcp_server.py)
# REPLACE (mcp_server.py:364):
    glossary = context.glossary_service
    tools = create_wiki_tools(
        read_store, root=root, config=config, ledger_service=context.ledger_service,
        glossary_dir=glossary.plane_dir if glossary is not None else None,
    )

# occurrences: 1 (verified: grep -c '        tools = tools + create_schema_tools(read_store, root, config, context.schema_service)' mcp_server.py)
# AFTER that line (mcp_server.py:387), as a new block:
    # FEAT-917: glossary-plane tools; [] when no plane is mounted.
    with contextlib.redirect_stdout(sys.stderr):
        from parrot_tools.wiki.glossary import create_glossary_tools

        tools = tools + create_glossary_tools(context.glossary_service)
```

### `packages/ai-parrot/tests/knowledge/wiki/test_mcp_manifest_golden.py` (MODIFY)
```python
# Add "glossary_present" to CONFIGS (after "schema_absent") and a branch to _configuration:
    elif config_name == "glossary_present":
        (root / ".git").mkdir()
        service = GlossaryService.from_root(root)
        asyncio.run(service.add_term(GlossaryTerm(name="Fast Lane", definition="The quick SDD path.")))
# then: UPDATE_GOLDEN=1 pytest .../test_mcp_manifest_golden.py -k glossary_present  (only that file is written)
```

### FILL IN checklist
- [ ] the four remaining wrapper classes and the full factory list
- [ ] golden generated for `glossary_present` only; other goldens unchanged (`git diff --stat` shows one new file)
- [ ] `test_glossary_framework_tools.py` below

---

## Acceptance Criteria

- [ ] `create_glossary_tools(None) == []`; with a service it returns five tools named like the descriptors.
- [ ] Each wrapper's `description` and `args_schema.model_json_schema()` equal the descriptor's.
- [ ] The framework `wiki_query` with a glossary returns the same text as the SDK transport.
- [ ] All `test_mcp_manifest_golden.py` cases pass, including `glossary_present` on both transports; no
      existing golden file changes.
- [ ] `ruff check` passes on the touched files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_framework_tools.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_mcp_manifest_golden.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_mcp_server_namespaces.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_glossary_framework_tools.py
from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.operations import GLOSSARY_OPERATIONS
from parrot.knowledge.wiki.glossary.service import GlossaryService
from parrot_tools.wiki.glossary import create_glossary_tools


def test_factory_empty_without_service():
    assert create_glossary_tools(None) == []


async def test_wrappers_match_operations(tmp_path):
    svc = GlossaryService.from_dir(tmp_path / "plane", read_only=False)
    await svc.add_term(GlossaryTerm(name="Sábana", definition="Weekly report."))
    tools = create_glossary_tools(svc)
    assert [t.name for t in tools] == list(GLOSSARY_OPERATIONS)
    for tool in tools:
        model, description = GLOSSARY_OPERATIONS[tool.name]
        assert tool.description == description and tool.args_schema is model
    define = next(t for t in tools if t.name == "glossary_define")
    # FILL IN: execute define with term="sabana" through the AbstractTool public call path; assert success
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm TASK-5788 is `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract; set this task `in-progress`; commit only the index.
4. Implement from the blueprint; complete every `# FILL IN:`.
5. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src`) and `ruff check`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5789 wiki-glossary-terms verified`.
7. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder gpt-5.6-terra
**Date**: 2026-12-01
**Notes**: Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 360s · Tokens: n/a. Merge-tier run passed (34 passed in the glossary/manifest group; only baseline reds). No corrections.

**Deviations from spec**: none
