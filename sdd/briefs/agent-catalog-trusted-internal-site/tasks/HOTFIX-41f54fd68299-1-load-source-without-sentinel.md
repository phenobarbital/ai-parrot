# HOTFIX-41f54fd68299-1: Load agent catalog source definitions without TRUSTED_INTERNAL

**Feature**: BRIEF-41f54fd68299
**Spec**: `sdd/briefs/agent-catalog-trusted-internal-site.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

## Context

`_load_source` in `packages/ai-parrot-server/src/parrot/handlers/agent_catalog.py:163` builds
`SlugCatalog(_qs.default_dsn(), TenantGuard(None), data_catalog=TRUSTED_INTERNAL)` (line 172) and calls only
`SlugCatalog.get`. That method (`packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:207`) never
reads the catalog configuration, so the sentinel changes nothing. It does make the handler a sixth
`TRUSTED_INTERNAL` site, and
`packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py::test_trusted_internal_exemption_sites_and_no_config_deserialization`
allows exactly five, so that test is red on PR #2484. Fixes `issue:41f54fd68299`.

## Scope

Drop the sentinel from `_load_source` and pin the construction with a test.

**NOT in scope**: editing the allowlist or any other line of `test_sql_toolkit_gate.py`; changing
`SlugCatalog`, `user_objects.py` or the authorization done by `source_allowed`; merging `dev` into the branch.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent_catalog.py` | MODIFY | `_load_source` builds `SlugCatalog` without `data_catalog` and no longer imports `TRUSTED_INTERNAL`. |
| `packages/ai-parrot-server/tests/handlers/test_agent_catalog_query_slugs.py` | MODIFY | New tests for how `_load_source` builds and uses the catalog. |

## Codebase Contract (Anti-Hallucination)

Verified at the FEAT-1082 tip `6d5e86f2b1`, which is the base of this worktree.

### Verified Imports

```python
from parrot_tools.querysource import _qs
from parrot_tools.querysource.catalog import SlugCatalog, TenantGuard
from parrot_tools.querysource.errors import SlugNotFoundError
from parrot.handlers import agent_catalog as agent_catalog_module  # alias already used by the test file
```

### Existing Signatures to Use

- `async def _load_source(slug: str, origin: str, tenant: str) -> tuple[Any | None, bool]` at
  `packages/ai-parrot-server/src/parrot/handlers/agent_catalog.py:163`. It imports its dependencies inside the
  function body.
- `SlugCatalog.__init__(self, dsn: str, guard: TenantGuard, *, data_catalog: Any = None, allow_uncataloged: bool = False)`
  at `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:178`.
- `async def get(self, slug: str, *, tenant: str | None = None) -> SlugRecord` at `catalog.py:207`;
  `async def close(self) -> None` at `catalog.py:202`.
- `DataCatalog.from_config(None)` returns `None` (`packages/ai-parrot/src/parrot/datacatalog/catalog.py:350`).

### Does NOT Exist

- No definition-only reader separate from `SlugCatalog`; do not invent one.
- `SlugCatalog.get` takes no `data_catalog` or `trusted` argument.
- `_load_source` does not exist on `dev`; do not look for it there.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent_catalog.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_agent_catalog_query_slugs.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_catalog.py#_load_source",
    "sym:packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py#SlugCatalog.get"
  ]
}
```

## Implementation Blueprint

1. In `_load_source`, remove the `from parrot.datacatalog.models import TRUSTED_INTERNAL` import and build the
   catalog as `SlugCatalog(_qs.default_dsn(), TenantGuard(None))`. Keep everything else: the
   `tenant if origin == "tenant" else None` argument, the `SlugNotFoundError` → `(None, False)` branch, the
   `finally: await source_catalog.close()` and the outer `except Exception` → `(None, True)` with its warning.
2. Confirm that no other `TRUSTED_INTERNAL` reference is left in `agent_catalog.py`.
3. Add tests to `test_agent_catalog_query_slugs.py` that replace `parrot_tools.querysource.catalog.SlugCatalog`
   with a recording stand-in (and `_qs.default_dsn` with a constant) and call the real `_load_source`.
4. If step 1 makes any existing test fail because the read needs the sentinel after all, stop and report it in
   the Completion Note. Do not add the handler to the allowlist in `test_sql_toolkit_gate.py`.

## Acceptance Criteria

- [ ] `agent_catalog.py` contains no `TRUSTED_INTERNAL` reference.
- [ ] `test_trusted_internal_exemption_sites_and_no_config_deserialization` passes with its allowlist unchanged
      (five sites); `git diff` shows no change to `test_sql_toolkit_gate.py`.
- [ ] A test proves `_load_source` builds `SlugCatalog` with no `data_catalog` keyword, passes the tenant only
      for the `tenant` origin (`None` for `public`), and closes the catalog.
- [ ] Tests cover the three outcomes: record found → `(record, False)`; `SlugNotFoundError` → `(None, False)`;
      any other exception → `(None, True)`.
- [ ] Both validation commands pass and lint is clean for the two files.

## Validation Commands

- `pytest packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agent_catalog_query_slugs.py -q`

## Test Specification

Use `monkeypatch.setattr` on the `parrot_tools.querysource.catalog` module so the function-local import in
`_load_source` picks up the stand-in. The stand-in records its constructor arguments and keyword arguments, the
arguments of `get`, and whether `close` ran. Parametrize the origin (`tenant`, `public`) and the three outcomes.
No database or network access.

## Agent Instructions

Work in this worktree; its branch is based on the FEAT-1082 tip, not on `dev`. Run tests with `PYTHONPATH` set to
the worktree's `packages/ai-parrot/src`, `packages/ai-parrot-server/src` and `packages/ai-parrot-tools/src`.
Verify the contract above before editing. Commit only the two listed files. Do not push and do not open a PR:
the host opens it against `feat-FEAT-1082-agenttalk-catalog-query-slugs`.

## Completion Note

