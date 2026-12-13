# TASK-5788: Mount the glossary plane in the wiki — namespace, operations, wiki_query preamble

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5787
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 8 (wiki side). The repository plane (`<shared root>/.parrot/glossary/`) becomes part of the
federated wiki: a read-only `glossary` namespace (overlay prefix `term`), five `mount="glossary"` operations
in the transport-neutral registry, and a definitions preamble in `wiki_query`. The plane is mounted **only
when `glossary.db` already exists**, so every existing configuration and golden MCP manifest is unchanged.

---

## Scope

- `transport.py`: `WikiOperationContext.glossary_service`; `_SPECS` entries built from `GLOSSARY_OPERATIONS`;
  `mounted_operation_names` mounts `"glossary"` when a service is present; `_operation_invoke` binds the five
  operations and passes `glossary_dir` to `op_query`.
- `mcp_server.py`: open the repository plane when it exists, attach the namespace, pass the service into the
  operation context.
- `operations.py`: `op_query` prepends `glossary_preamble` when `context["glossary_dir"]` is set.
- Write `packages/ai-parrot/tests/knowledge/wiki/test_glossary_wiki_mount.py`.
- `federation.py` (added 2026-12-01, approved by the user): add `term` to the alternation of `_BARE_ID_KIND_RE`
  (line 77) so a bare `term:` id routes to the `glossary` overlay. That one word is the whole change: do **not**
  add `source`, `schema`, `table` or anything else (tracked separately as issue:608c334fe494).

**NOT in scope**: framework (`parrot_tools`) wrappers and the new golden manifest (TASK-5789);
`wikitoolkit query` CLI preamble (TASK-5793).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/transport.py` | MODIFY | Context field, specs, mount, invoke |
| `packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py` | MODIFY | Open plane, namespace handle, context |
| `packages/ai-parrot/src/parrot/knowledge/wiki/operations.py` | MODIFY | `op_query` preamble |
| `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py` | MODIFY | Add `term` to `_BARE_ID_KIND_RE` only |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_wiki_mount.py` | CREATE | Unit + integration tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.glossary.operations import (            # TASK-5787
    GLOSSARY_OPERATIONS, glossary_preamble, op_glossary_add, op_glossary_define, op_glossary_gaps,
    op_glossary_list, op_glossary_resolve,
)
from parrot.knowledge.wiki.glossary.service import GlossaryService  # TASK-5783
from parrot.knowledge.wiki.glossary.locations import DB_NAME        # TASK-5782
from parrot.knowledge.wiki.federation import NamespaceHandle        # verified: mcp_server.py schema block (:278)
from parrot.knowledge.wiki.project import WikiNamespaceConfig, find_shared_root   # verified: mcp_server.py:266, :279
from parrot.knowledge.wiki.store import estimate_tokens             # verified: operations.py:26 (already imported)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/transport.py
@dataclass(frozen=True)
class _Spec:                                   # line ~112
    mount: str
    input_model: type[BaseModel]
    description: str
_SPECS: dict[str, _Spec] = {...}               # line 121, closes with `}` at line 247 (after the "vault_ingest" entry, line 242)
class WikiOperationContext:                    # line 251
    schema_service: Any | None = None          # line 273
def _operation_invoke(name, ctx) -> Callable[[BaseModel], Awaitable[OperationResult]]:   # line 299
    schema = ctx.schema_service                # line 317
    if name == "wiki_query":
        async def invoke(params): return await op_query(store, params)   # line 322
    ...
    else:
        raise ValueError(f"Unsupported wiki operation: {name}")          # lines 484-485
    return invoke
def mounted_operation_names(ctx) -> list[str]: # line 489
    if procedure_plane_available(ctx.root):    # line 511

# packages/ai-parrot/src/parrot/knowledge/wiki/operations.py
async def op_query(store: BaseWikiStore, params: WikiQueryInput, **context: Any) -> OperationResult:   # line 282
    packed = pack_results(results, budget_tokens=params.budget_tokens)  # line 305
    return OperationResult(text=packed.text)

# packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py — schema mount block to mirror (lines 261-297):
    schema_service = None                                                # line 263
    if ledger_dir is None:
        with contextlib.redirect_stdout(sys.stderr):
            from parrot.knowledge.wiki.project import find_shared_root
            shared_root = find_shared_root(root)
            if shared_root is not None and config.schema_plane.enabled and config.schema_path(shared_root).exists():
                try: schema_service = SchemaPlaneService.from_root(root)
                except Exception as exc:  # noqa: BLE001 — the plane is optional
                    logging.getLogger(__name__).warning("Could not initialize schema plane: %s", exc)
    if schema_service is not None:
        ... schema_config = WikiNamespaceConfig(store=str(schema_dir), description="...", weight=0.5,
                                                overlay_prefixes=["source", "schema", "table"])
        handles.append(NamespaceHandle(name="schema", store=schema_service.store, config=schema_config,
                                       storage_dir=schema_dir, read_only=True))
    if handles or skipped:                                               # line 298
        read_store = FederatedWikiStore(store, config.wiki_name, handles, skipped)
    ... context = WikiOperationContext(..., schema_service=schema_service,   # line 316
```

### Does NOT Exist
- ~~`WikiOperationContext.glossary_service`~~ — added here.
- ~~A glossary namespace in any existing manifest configuration~~ — none of the `test_mcp_manifest_golden.py`
  configurations create `glossary.db`, which is why the mount rule keeps them byte-identical.
- ~~`GlossaryService.from_root` being safe to call unconditionally here~~ — it creates the plane directory;
  check for `glossary.db` first.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/transport.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/operations.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/federation.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_wiki_mount.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/transport.py#WikiOperationContext",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/transport.py#_operation_invoke",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/transport.py#mounted_operation_names",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/operations.py#op_query",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py#abuild_wiki_tools"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. `transport.py`: context field, `_SPECS.update(...)`, mount gate, invoke bindings — *why*: descriptors
   come from the registry for both transports.
2. `operations.py`: preamble in `op_query` — *why*: coding agents read definitions before ranked pages; the
   no-glossary output stays byte-identical.
3. `mcp_server.py`: open the plane only when `glossary.db` exists, attach the namespace, pass the service.
4. Write the tests; run the existing transport / namespace / manifest / operations tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/transport.py` (MODIFY)
```python
# 1) occurrences: 1 (verified: grep -c '    schema_service: Any | None = None' transport.py)
#    AFTER `    schema_service: Any | None = None` (verified: transport.py:273)
    glossary_service: Any | None = None
#    and document it in the class docstring: "glossary_service: Glossary-plane service, or None when no plane is mounted."

# 2) occurrences: 1 (verified: grep -c '    "vault_ingest": _Spec(' transport.py)
#    AFTER the `}` that closes `_SPECS` (line 247 — the entry above it starts at `    "vault_ingest": _Spec(`, line 242)
_SPECS.update(
    {name: _Spec("glossary", model, description) for name, (model, description) in GLOSSARY_OPERATIONS.items()}
)

# 3) occurrences: 1 (verified: grep -c '    if procedure_plane_available(ctx.root):' transport.py)
#    BEFORE `    if procedure_plane_available(ctx.root):` (verified: transport.py:511)
    if ctx.glossary_service is not None:
        names += [name for name, spec in _SPECS.items() if spec.mount == "glossary"]

# 4) occurrences: 1 (verified: grep -c '    schema = ctx.schema_service' transport.py)
#    AFTER `    schema = ctx.schema_service` (verified: transport.py:317)
    glossary = ctx.glossary_service
    glossary_dir = glossary.plane_dir if glossary is not None else None

# 5) occurrences: 1 (verified: grep -c '            return await op_query(store, params)' transport.py)
#    REPLACE `            return await op_query(store, params)` (verified: transport.py:322) with:
            return await op_query(store, params, glossary_dir=glossary_dir)

# 6) occurrences: 2 for the raise line alone — use the 3-line context (unique):
#        else:
#            raise ValueError(f"Unsupported wiki operation: {name}")
#        return invoke
#    BEFORE that `    else:` (verified: transport.py:484) insert:
    elif name in GLOSSARY_OPERATIONS:
        glossary_op = _GLOSSARY_OPS[name]

        async def invoke(params: BaseModel) -> OperationResult:
            return await glossary_op(glossary, params)

# module level, next to the imports:
from parrot.knowledge.wiki.glossary.operations import (  # noqa: E402
    GLOSSARY_OPERATIONS, op_glossary_add, op_glossary_define, op_glossary_gaps, op_glossary_list, op_glossary_resolve,
)
_GLOSSARY_OPS = {
    "glossary_define": op_glossary_define, "glossary_resolve": op_glossary_resolve,
    "glossary_list": op_glossary_list, "glossary_add": op_glossary_add, "glossary_gaps": op_glossary_gaps,
}
```
**Why**: registry order = existing order + glossary appended, so existing descriptor lists keep their order.
Place the import with the module's other `parrot.knowledge.wiki.*` imports (line ~40–90).

### `packages/ai-parrot/src/parrot/knowledge/wiki/operations.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    packed = pack_results(results, budget_tokens=params.budget_tokens)' operations.py)
# REPLACE the last two lines of op_query (verified: operations.py:305-306) with:
    glossary_dir = context.get("glossary_dir")
    preamble = ""
    if glossary_dir is not None:
        from parrot.knowledge.wiki.glossary.operations import glossary_preamble  # lazy: keep op_query light

        preamble = await asyncio.to_thread(
            glossary_preamble, glossary_dir, params.question, budget_tokens=params.budget_tokens
        )
    budget = params.budget_tokens - (estimate_tokens(preamble) if preamble else 0)
    packed = pack_results(results, budget_tokens=max(budget, 1))
    return OperationResult(text=f"{preamble}\n\n{packed.text}" if preamble else packed.text)
```
**Why**: with no `glossary_dir` (or no match) the text and budget are exactly today's. Update the docstring's
`**context` line to mention `glossary_dir`.

### `packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py` (MODIFY)
```python
# 1) occurrences: 1 (verified: grep -c '    if handles or skipped:' mcp_server.py)
#    BEFORE `    if handles or skipped:` (verified: mcp_server.py:298)
    # FEAT-917: mount the repository glossary plane read-only — only when it already exists.
    glossary_service = None
    if ledger_dir is None:
        with contextlib.redirect_stdout(sys.stderr):
            from parrot.knowledge.wiki.glossary.locations import DB_NAME
            from parrot.knowledge.wiki.project import find_shared_root

            shared_root = find_shared_root(root)
            if shared_root is not None and (config.glossary_path(shared_root) / DB_NAME).exists():
                try:
                    from parrot.knowledge.wiki.glossary.service import GlossaryService

                    glossary_service = GlossaryService.from_root(root)
                except Exception as exc:  # noqa: BLE001 — the plane is optional
                    logging.getLogger(__name__).warning("Could not initialize glossary plane: %s", exc)
    if glossary_service is not None:
        # FILL IN: WikiNamespaceConfig(store=str(plane_dir), description="Glossary of internal terms",
        #   weight=0.5, overlay_prefixes=["term"]); handles.append(NamespaceHandle(name="glossary", ...,
        #   read_only=True)) — mirror the schema block exactly

# 2) occurrences: 1 (verified: grep -c '            schema_service=schema_service,' mcp_server.py)
#    AFTER `            schema_service=schema_service,` (verified: mcp_server.py:316)
            glossary_service=glossary_service,
```
**Why**: identical lifecycle and failure policy to the schema plane (optional, warning on failure).

### FILL IN checklist
- [ ] `mcp_server.py` — namespace handle mirroring the schema block
- [ ] `test_glossary_wiki_mount.py` — tests below

---

## Acceptance Criteria

- [ ] Without `glossary.db`, the mounted operation names, the namespaces and every golden manifest are unchanged.
- [ ] With a repository plane, `glossary_define|resolve|list|add|gaps` are mounted and invocable through
      `build_operation_descriptors`.
- [ ] `wiki_query` / `wiki_page` return a term page through the `glossary` namespace with a bare `term:` id.
- [ ] `op_query` without `glossary_dir` returns byte-identical text; with a matching query its text starts with
      the `<glossary>` block and the packed results use the reduced budget.
- [ ] `ruff check` passes on the touched files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_wiki_mount.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_transport_descriptors.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_mcp_server_namespaces.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_mcp_manifest_golden.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_wiki_operations.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_glossary_wiki_mount.py
import subprocess

from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.service import GlossaryService
from parrot.knowledge.wiki.operations import WikiQueryInput, op_query


async def _repo_with_plane(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    svc = GlossaryService.from_root(tmp_path)
    await svc.add_term(GlossaryTerm(name="Fast Lane", definition="The quick SDD path."))
    return svc


async def test_op_query_preamble(tmp_path):
    svc = await _repo_with_plane(tmp_path)
    # FILL IN: build a minimal local store (see test_mcp_manifest_golden._seed_store), then assert:
    #   plain = await op_query(store, WikiQueryInput(question="fast lane"))
    #   same = await op_query(store, WikiQueryInput(question="no glossary words"), glossary_dir=svc.plane_dir)
    #   with_glossary = await op_query(store, WikiQueryInput(question="fast lane"), glossary_dir=svc.plane_dir)
    #   - same.text == (await op_query(store, WikiQueryInput(question="no glossary words"))).text
    #   - with_glossary.text.startswith("<glossary>") and "Fast Lane" in with_glossary.text
    #   - plain.text does not contain "<glossary>"


async def test_glossary_ops_mounted(tmp_path):
    # FILL IN: abuild_wiki_tools(tmp_path, ...) with and without the plane; compare operation names
    #   (mirror test_mcp_manifest_golden._configuration for the arguments it passes)
    ...


async def test_glossary_namespace_federated(tmp_path):
    # FILL IN: with the plane mounted, read_store.get_page("term:fast-lane") returns the term page
    ...
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm TASK-5787 is `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract (re-run every `grep -c` above); set this task `in-progress`; commit only the index.
4. Implement from the blueprint; complete every `# FILL IN:`.
5. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`) and `ruff check`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5788 wiki-glossary-terms verified`.
7. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder gpt-5.6-terra
**Date**: 2026-12-01
**Notes**: Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 (after two earlier empty deliveries in the previous execution) · Duration: 398s · Tokens: n/a. Merge-tier run: 47 passed; the one red (arango backend test in test_mcp_server.py) is a baseline red. 74 federation tests pass. No corrections.

**Deviations from spec**: federation.py added to the file list with user approval: 'term' in _BARE_ID_KIND_RE only
