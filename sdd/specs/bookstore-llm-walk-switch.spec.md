---
type: feature
base_branch: dev
projects: [ai-parrot]  # FEAT-576 — only core files are touched (knowledge/bookstore, knowledge/wiki host assets)
tags: [bookstore, pageindex, llm-walk, configuration, mcp]  # FEAT-576
docs:
  policy: required
  pages: [wiki/knowledge/bookstore-codex.md, wiki/knowledge/bookstore-agentic-retrieval.md]
  api_modules: [parrot.knowledge.bookstore._llm, parrot.knowledge.bookstore.mcp_server]
---

# Feature Specification: Bookstore Switch for the PageIndex LLM Walk

**Feature ID**: FEAT-1011
**Date**: 2026-12-11
**Author**: Jesus Lara (with Claude)
**Status**: draft
**Target version**: 2.4.0

---

## 1. Motivation & Business Requirements

### Problem Statement

FEAT-1010 (`sdd/specs/pageindex-llm-walk-guided-descent.spec.md`) turns the PageIndex LLM
walk into a bounded guided descent and makes it **off by default**, including in the
bookstore: `Bookstore(use_llm_walk=False)`. It deliberately deferred the operator-facing
switch.

After FEAT-1010 merges, the two ways people actually run the bookstore cannot turn the walk
on:

- the **CLI** builds its store in `_open_bookstore` (`bookstore/cli.py:58`) with no walk
  argument, while `bookstore search --llm` still advertises itself as the
  *"LLM spec 'provider:model' for tree-walk search"* (`bookstore/cli.py:409`) — a flag that
  would no longer walk;
- the **MCP server** builds its store in `create_bookstore_mcp_server`
  (`bookstore/mcp_server.py:88`) the same way, and is configured only through environment
  variables.

The host skill texts shipped to Claude Code, Codex and Google also say that search is
BM25-only *"without `PARROT_BOOKSTORE_LLM`"* (`knowledge/wiki/*/bookstore_assets.py`), which
stops being the whole truth: with an LLM configured and the walk off, in-book search is still
BM25-only.

### Goals

- **G1** — One environment variable, `PARROT_BOOKSTORE_LLM_WALK`, enables the walk for the
  bookstore CLI and the bookstore MCP server, following the existing
  `PARROT_BOOKSTORE_LLM` / `PARROT_BOOKSTORE_LLM_LIGHT` convention.
- **G2** — `bookstore search` gets an explicit `--llm-walk / --no-llm-walk` flag that wins
  over the environment variable, and the `--llm` help text stops promising a tree walk.
- **G3** — With nothing set, behaviour is exactly FEAT-1010's default: no walk.
- **G4** — The host skill texts and the wiki state the real rule: in-book and cross-book
  search are BM25 unless the walk is enabled, and how to enable it.

### Non-Goals (explicitly out of scope)

- Anything inside `PageIndexToolkit`, `HybridPageIndexSearch` or `Bookstore` itself —
  FEAT-1010 owns `Bookstore(use_llm_walk=...)`; this spec only passes a value to it.
- `LibraryPageIndexToolkit` (`parrot mcp-local`): FEAT-1010 already gives it a
  `use_llm_walk` constructor argument and a per-call `search(use_llm_walk=...)`.
- The knowledge-upload target (`integrations/knowledge_upload/targets/bookstore.py`): it only
  ingests, it never searches.
- Deferred: environment variables for the walk budgets (`LLMWalkSettings`) — build them when
  a deployment needs budgets different from the defaults.
- Deferred: a walk switch in `bookstore agentic-eval` (`agentic_eval._make_bookstore`) —
  build it when the walk's quality is measured against the BM25-only default.
- Deferred: making an explicit `bookstore search --llm <spec>` imply the walk — an explicit
  flag is clearer; see §8.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:bb48aeca3cc4339c95afcae8af7b9ae3b8d3965d1f78a6c494dc9234b800112b evaluation_digest=sha256:644e7c6c581d68d42b125fe0b82c0e3be360e3f0621c20751e46ddd388682d56 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

A small resolver in `bookstore/_llm.py`, next to `resolve_adapter`, turns an explicit value
or `PARROT_BOOKSTORE_LLM_WALK` into a boolean. The two process entry points call it and pass
the result to `Bookstore(use_llm_walk=...)`:

- **CLI** — `_open_bookstore` gains an optional `llm_walk` argument; `bookstore search`
  passes its `--llm-walk / --no-llm-walk` flag (`None` when neither is given). Every other
  command keeps calling `_open_bookstore` without it, so they follow the environment.
- **MCP server** — `main` resolves the environment variable and passes it to
  `create_bookstore_mcp_server(use_llm_walk=...)`.

`Bookstore` already ignores the flag when no real LLM is configured (FEAT-1010 passes
`use_llm_walk and has_llm` to its toolkits), so the resolver does not need to know about the
adapter.

Accepted truthy values, case-insensitive: `1`, `true`, `yes`, `on`. Anything else, including
unset and empty, is false. The environment is read on every call, never cached at import
time — the contract `bookstore/config.py` already documents for its own variables.

### Component Diagram

```
PARROT_BOOKSTORE_LLM_WALK ─┐
bookstore search --llm-walk ┼─► _llm.resolve_llm_walk(explicit) ─► bool
                            │
        cli._open_bookstore(llm_walk=) ──────────────► Bookstore(use_llm_walk=)   (FEAT-1010)
        mcp_server.main ─► create_bookstore_mcp_server(use_llm_walk=) ─► Bookstore(use_llm_walk=)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `bookstore._llm` | extended | new constant + resolver beside `resolve_adapter` |
| `bookstore.cli._open_bookstore` | modified | new optional argument, forwarded to `Bookstore` |
| `bookstore.cli.search` | modified | new flag; `--llm` help text corrected |
| `bookstore.mcp_server` | modified | new argument on the factory; `main` resolves the env |
| `Bookstore(use_llm_walk=...)` | uses | **provided by FEAT-1010 — not on `dev` yet** |
| host skill assets (3) | modified | wording of the degraded-search paragraph |

### Data Models

None.

### New Public Interfaces

```python
ENV_LLM_WALK = "PARROT_BOOKSTORE_LLM_WALK"
def resolve_llm_walk(explicit: Optional[bool] = None) -> bool: ...
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Walk resolver | R7 | env-constant convention `ENV_LLM_LIGHT` — verified: `bookstore/_llm.py:42`. Nothing parses a boolean env flag in the bookstore: Does NOT Exist `resolve_llm_walk` / `ENV_LLM_WALK` (query: `grep -nE "PARROT_NO_AUTO_LLM\|def _truthy\|def _env_flag\|getboolean" packages/ai-parrot/src/parrot/knowledge/bookstore/*.py` — only the bare-truthiness `PARROT_NO_AUTO_LLM` check at `_llm.py:74`) | G1, G3, AC1–AC3 | 1 constant, 1 function | ~12 |
| M2: CLI switch | R6 | `_open_bookstore` — verified: `bookstore/cli.py:34`; `search` command — verified: `bookstore/cli.py:402` | G1, G2, AC4–AC6 | one argument, one click option, one help string | ~12 |
| M3: MCP server switch | R6 | `create_bookstore_mcp_server` — verified: `bookstore/mcp_server.py:62`; `main` — verified: `bookstore/mcp_server.py:115` | G1, AC7–AC8 | one argument, two call-site changes | ~8 |
| M4: Skill texts and wiki | R6 | host assets — verified: `knowledge/wiki/claude_code/bookstore_assets.py:46`, `codex/bookstore_assets.py:46`, `google/bookstore_assets.py:62`; `wiki/knowledge/bookstore-codex.md:114` | G4, AC9–AC10 | prose | ~0 |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 3 · new 1 · deferred 3 · est. new LOC 32

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Walk resolver | yes | name, signature, accepted values and precedence fixed in the skeleton | — |
| M2: CLI switch | yes | option name, default and call site fixed in §6 Edit Sites | — |
| M3: MCP server switch | yes | argument name and call sites fixed in §6 Edit Sites | — |
| M4: Skill texts and wiki | yes | the rule to state is fixed in §10 | — |

### Module 1: Walk resolver
- **Path**: `packages/ai-parrot/src/parrot/knowledge/bookstore/_llm.py`
- **Responsibility**: one place that decides whether the bookstore runs the LLM walk.
- **Depends on**: nothing.
- **Interface Skeleton**:
  ```python
  # bookstore/_llm.py  (modifies — add after ENV_LLM_LIGHT, verified: _llm.py:42)
  ENV_LLM_WALK = "PARROT_BOOKSTORE_LLM_WALK"

  def resolve_llm_walk(explicit: Optional[bool] = None) -> bool:
      """Whether the bookstore should run the PageIndex LLM walk.

      ``explicit`` wins when it is not None. Otherwise reads ``PARROT_BOOKSTORE_LLM_WALK``
      on every call: ``1``, ``true``, ``yes`` and ``on`` (case-insensitive, surrounding
      whitespace ignored) mean True; anything else, unset or empty means False. Never raises.
      """
  ```
  The module docstring gains one bullet for the new variable.

### Module 2: CLI switch
- **Path**: `packages/ai-parrot/src/parrot/knowledge/bookstore/cli.py`
- **Responsibility**: the CLI store honours the switch; `search` exposes it.
- **Depends on**: Module 1; FEAT-1010 (`Bookstore(use_llm_walk=...)`).
- **Interface Skeleton**:
  ```python
  # bookstore/cli.py  (modifies cli.py:34 and cli.py:402)
  def _open_bookstore(
      llm_spec: Optional[str] = None,
      require_exists: bool = False,
      scope_needed: Optional[str] = None,
      use_llm: bool = True,
      llm_walk: Optional[bool] = None,
  ) -> Any:
      """Build a Bookstore for the CLI invocation; ``llm_walk`` is resolved with
      ``resolve_llm_walk`` (None = environment) and passed as ``use_llm_walk``."""

  # `bookstore search` gains:
  #   @click.option("--llm-walk/--no-llm-walk", "llm_walk", default=None,
  #                 help="Run the LLM tree walk on top of BM25 (default: PARROT_BOOKSTORE_LLM_WALK).")
  # and its `--llm` help becomes: "LLM spec 'provider:model' (overrides PARROT_BOOKSTORE_LLM)."
  def search(query: str, book_id: Optional[str], catalog_only: bool, llm: Optional[str],
             llm_walk: Optional[bool]) -> None: ...
  ```

### Module 3: MCP server switch
- **Path**: `packages/ai-parrot/src/parrot/knowledge/bookstore/mcp_server.py`
- **Responsibility**: the MCP server honours the environment variable.
- **Depends on**: Module 1; FEAT-1010.
- **Interface Skeleton**:
  ```python
  # bookstore/mcp_server.py  (modifies mcp_server.py:62 and mcp_server.py:137)
  def create_bookstore_mcp_server(
      locations: list[LibraryLocation],
      adapter: Optional[object] = None,
      lightweight_model: Optional[str] = None,
      use_llm_walk: bool = False,
  ) -> StdioMCPServer:
      """As today; ``use_llm_walk`` is passed to ``Bookstore``."""
  ```
  `main` calls `resolve_llm_walk()` and passes the result.

### Module 4: Skill texts and wiki
- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/bookstore_assets.py`,
  `.../codex/bookstore_assets.py`, `.../google/bookstore_assets.py`,
  `wiki/knowledge/bookstore-codex.md`, `wiki/knowledge/bookstore-agentic-retrieval.md`
- **Responsibility**: state the real search rule and the new variable.
- **Depends on**: Modules 1–3.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_resolve_llm_walk_env_values` | M1 | `1`/`true`/`YES`/` on ` → True; unset, empty, `0`, `false`, garbage → False |
| `test_resolve_llm_walk_explicit_wins` | M1 | explicit `False` beats a truthy env; explicit `True` beats an unset env |
| `test_resolve_llm_walk_reads_env_each_call` | M1 | changing the env between two calls changes the result |
| `test_open_bookstore_passes_walk_flag` | M2 | `_open_bookstore(llm_walk=True)` builds `Bookstore(use_llm_walk=True)`; `None` follows the env |
| `test_search_cli_walk_flag` | M2 | `bookstore search --llm-walk` / `--no-llm-walk` / neither reach `_open_bookstore` as True / False / None |
| `test_mcp_server_passes_walk_flag` | M3 | `create_bookstore_mcp_server(..., use_llm_walk=True)` builds `Bookstore(use_llm_walk=True)`; default is False |
| `test_skill_text_states_walk_rule` | M4 | each host asset names `PARROT_BOOKSTORE_LLM_WALK` |

### Integration Tests
None — the walk itself is covered by FEAT-1010.

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/bookstore/test_llm.py
- packages/ai-parrot/tests/knowledge/bookstore/test_cli.py
- packages/ai-parrot/tests/knowledge/bookstore/test_mcp_server.py
- packages/ai-parrot/tests/knowledge/bookstore/test_skill_text.py
markers: none

### Test Data / Fixtures
Existing fixtures only: `seeded_locations` and `fake_adapter`
(`tests/knowledge/bookstore/test_mcp_server.py:35`, `:48`), `CliRunner`
(`tests/knowledge/bookstore/test_cli.py:7`), `monkeypatch.setenv`.

---

## 5. Acceptance Criteria

- [ ] **AC1** — `PARROT_BOOKSTORE_LLM_WALK` set to `1`, `true`, `yes` or `on` (any case)
      resolves to True; unset, empty or any other value resolves to False.
- [ ] **AC2** — An explicit boolean passed to `resolve_llm_walk` wins over the environment.
- [ ] **AC3** — The environment is read on every call, not at import time.
- [ ] **AC4** — With nothing set, the CLI builds its store with the walk off.
- [ ] **AC5** — `bookstore search --llm-walk` enables the walk; `--no-llm-walk` disables it
      even when the environment variable is truthy.
- [ ] **AC6** — `bookstore search --help` no longer describes `--llm` as a tree-walk option.
- [ ] **AC7** — `bookstore mcp` started with a truthy `PARROT_BOOKSTORE_LLM_WALK` builds its
      store with the walk on; without it, off.
- [ ] **AC8** — `create_bookstore_mcp_server` keeps working when called with its three
      existing arguments.
- [ ] **AC9** — The three host skill assets name `PARROT_BOOKSTORE_LLM_WALK` and no longer
      state that configuring `PARROT_BOOKSTORE_LLM` alone changes in-book search.
- [ ] **AC10** — Documentation pages declared in §10 are updated (`parrot sdd techwiki check`).
- [ ] **AC11** — All tests in the Validation Contract pass.
- [ ] **AC12** — No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit
      Sites and §7 External Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> Paths below are relative to `packages/ai-parrot/src/parrot/knowledge/` unless they start
> with `packages/` or `wiki/`.

### Verified Imports
```python
from parrot.knowledge.bookstore._llm import resolve_adapter, ENV_LLM, ENV_LLM_LIGHT  # verified: bookstore/_llm.py:54, :41, :42
from parrot.knowledge.bookstore.library import Bookstore, BookstoreError             # verified: bookstore/cli.py:42 (same import)
from parrot.knowledge.bookstore.mcp_server import create_bookstore_mcp_server        # verified: bookstore/mcp_server.py:62
```

### Existing Class Signatures
```python
# bookstore/_llm.py
ENV_LLM = "PARROT_BOOKSTORE_LLM"                 # line 41
ENV_LLM_LIGHT = "PARROT_BOOKSTORE_LLM_LIGHT"     # line 42
def resolve_adapter(llm_spec: Optional[str] = None, lightweight_model: Optional[str] = None,
                    ) -> tuple[Optional[Any], Optional[str], Optional[Any]]: ...   # line 54
# line 74: `if not os.environ.get("PARROT_NO_AUTO_LLM"):` — bare truthiness, not a parsed flag

# bookstore/cli.py
def _open_bookstore(llm_spec: Optional[str] = None, require_exists: bool = False,
                    scope_needed: Optional[str] = None, use_llm: bool = True) -> Any: ...  # line 34
# line 58:  `        return Bookstore(locations, adapter=adapter, lightweight_model=light)`
@bookstore.command("search")                      # line 402
def search(query: str, book_id: Optional[str], catalog_only: bool, llm: Optional[str]) -> None: ...  # line 411
# line 409: `    help="LLM spec 'provider:model' for tree-walk search.",`
# line 420: `    store = _open_bookstore(llm_spec=llm, require_exists=True, use_llm=not catalog_only)`

# bookstore/mcp_server.py
def create_bookstore_mcp_server(locations: list[LibraryLocation], adapter: Optional[object] = None,
                                lightweight_model: Optional[str] = None) -> StdioMCPServer: ...  # line 62
# line 88:  `        store = Bookstore(locations, adapter=adapter, lightweight_model=lightweight_model)`
def main() -> None: ...                           # line 115
# line 134: `    adapter, lightweight_model, client = resolve_adapter()`
# line 137: `        server = create_bookstore_mcp_server(locations, adapter=adapter, lightweight_model=lightweight_model)`

# bookstore/library.py  — ON dev TODAY (FEAT-1010 not merged yet)
class Bookstore:
    def __init__(self, locations: list[LibraryLocation], adapter: Optional[Any] = None,
                 lightweight_model: Optional[str] = None, *, reindex_lock_timeout_s: float = 5.0) -> None: ...  # line 323
# AFTER FEAT-1010 (sdd/specs/pageindex-llm-walk-guided-descent.spec.md, Module 5):
#   ... *, reindex_lock_timeout_s: float = 5.0, use_llm_walk: bool = False) -> None
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `resolve_llm_walk` | `os.environ` | read per call | pattern: `bookstore/_llm.py:71` |
| `_open_bookstore` | `Bookstore(use_llm_walk=...)` | keyword argument | `bookstore/cli.py:58` (keyword lands with FEAT-1010) |
| `create_bookstore_mcp_server` | `Bookstore(use_llm_walk=...)` | keyword argument | `bookstore/mcp_server.py:88` (keyword lands with FEAT-1010) |

### Does NOT Exist (Anti-Hallucination)
- ~~`Bookstore(use_llm_walk=...)` on `dev` at `70367cee57`~~ — it is added by FEAT-1010; this
  feature's worktree must be created after FEAT-1010 is merged (see Worktree Strategy)
- ~~`resolve_llm_walk`, `ENV_LLM_WALK`, `PARROT_BOOKSTORE_LLM_WALK`~~ — no such names anywhere
  in `packages/*/src` or `wiki/`
- ~~a boolean env-flag helper in the bookstore (`_truthy`, `_env_flag`, `getboolean`)~~ — none
- ~~`bookstore search --llm-walk`~~ — no such option today
- ~~`create_bookstore_mcp_server(use_llm_walk=...)`~~ — no such parameter today
- ~~a `bookstore` entry in `scripts/sdd/check_asset_sync.py`~~ — the host skill texts are not
  regenerated by that script; they are plain strings in the three `bookstore_assets.py` files

### Edit Sites (Blueprint Anchors)

Verified against: `70367cee57` (origin/dev)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/bookstore/_llm.py` | MODIFY | `ENV_LLM_LIGHT = "PARROT_BOOKSTORE_LLM_LIGHT"` | `_llm.py:42` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/cli.py` | MODIFY | `    use_llm: bool = True,` | `cli.py:38` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/cli.py` | MODIFY | `        return Bookstore(locations, adapter=adapter, lightweight_model=light)` | `cli.py:58` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/cli.py` | MODIFY | `    help="LLM spec 'provider:model' for tree-walk search.",` | `cli.py:409` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/cli.py` | MODIFY | `    store = _open_bookstore(llm_spec=llm, require_exists=True, use_llm=not catalog_only)` | `cli.py:420` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/mcp_server.py` | MODIFY | `    lightweight_model: Optional[str] = None,` | `mcp_server.py:65` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/mcp_server.py` | MODIFY | `        store = Bookstore(locations, adapter=adapter, lightweight_model=lightweight_model)` | `mcp_server.py:88` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/mcp_server.py` | MODIFY | `        server = create_bookstore_mcp_server(locations, adapter=adapter, lightweight_model=lightweight_model)` | `mcp_server.py:137` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/bookstore_assets.py` | MODIFY | ``- Without `PARROT_BOOKSTORE_LLM`, in-book/cross-book search is BM25-only and`` | `bookstore_assets.py:46` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/codex/bookstore_assets.py` | MODIFY | ``- Without `PARROT_BOOKSTORE_LLM`, in-book/cross-book search is BM25-only and`` | `bookstore_assets.py:46` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/google/bookstore_assets.py` | MODIFY | ``- Without `PARROT_BOOKSTORE_LLM`, in-book/cross-book search is BM25-only and`` | `bookstore_assets.py:62` | 1 |
| `wiki/knowledge/bookstore-codex.md` | MODIFY | ``uses `PARROT_BOOKSTORE_LLM="provider:model"`; the lightweight model is an ID`` | `bookstore-codex.md:115` | 1 |
| `wiki/knowledge/bookstore-agentic-retrieval.md` | MODIFY | ``- `Bookstore.agentic_retrieve` (`parrot.knowledge.bookstore.library`) — stage-1 search plus the bounded reading loop.`` | `bookstore-agentic-retrieval.md:18` | 1 |

Existing test files extended by the module that changes the behaviour:
`tests/knowledge/bookstore/test_llm.py` (M1), `test_cli.py` (M2), `test_mcp_server.py` (M3),
`test_skill_text.py` (M4).

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Environment variables are module constants named `ENV_*` in `bookstore/_llm.py` and are
  read inside the function, never at import time.
- `bookstore/_llm.py` stays import-light: no heavy `parrot` import at module level (the MCP
  server relies on that for stdout purity). `resolve_llm_walk` uses only `os`.
- CLI boolean pairs use click's `--flag/--no-flag` form with `default=None` so "not given"
  stays distinguishable from `False`.

### Known Risks / Gotchas
- **Hard dependency on FEAT-1010.** Until it is merged, `Bookstore(...)` rejects
  `use_llm_walk` with `TypeError`. Do not start this feature's worktree before then.
- **No LLM configured.** `Bookstore` drops the flag when it has no real adapter
  (FEAT-1010: `use_llm_walk and has_llm`), so a truthy variable on a degraded store is a
  silent no-op, not an error. Say so in the wiki.
- **`--catalog-only`.** `bookstore search --catalog-only --llm-walk` opens the store without
  an LLM (`use_llm=not catalog_only`); the walk flag is then a no-op. Do not add a
  validation error for the combination.
- **Skill-text test.** `tests/knowledge/bookstore/test_skill_text.py` pins wording of the
  host assets; update it together with the three files, keeping them in agreement.
- **MCP stdout purity.** `mcp_server.main` must not print; `resolve_llm_walk` never logs to
  stdout.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:bb48aeca3cc4339c95afcae8af7b9ae3b8d3965d1f78a6c494dc9234b800112b evaluation_digest=sha256:644e7c6c581d68d42b125fe0b82c0e3be360e3f0621c20751e46ddd388682d56 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/bookstore-llm-walk-switch.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: configuration, llm-walk
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "configuration",
      "llm-walk"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/bookstore-llm-walk-switch.spec.md"
    }
  ],
  "evaluation_digest": "sha256:644e7c6c581d68d42b125fe0b82c0e3be360e3f0621c20751e46ddd388682d56",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:bb48aeca3cc4339c95afcae8af7b9ae3b8d3965d1f78a6c494dc9234b800112b",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [ ] Should an explicit `bookstore search --llm <spec>` imply the walk, since its help text
      has always called it the tree-walk option? This spec says no (explicit
      `--llm-walk`, help text corrected). — *Owner: Jesus Lara*
- [ ] Is `PARROT_BOOKSTORE_LLM_WALK` the right name? — *Owner: Jesus Lara*

---

## 9. Design Research Cross-Check

> Status: skipped (no accepted exploration document and no intake run — the spec is the
> follow-up FEAT-1010 deferred in its Non-Goals)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/knowledge/bookstore-codex.md` — update: add `PARROT_BOOKSTORE_LLM_WALK` beside the
    two LLM variables; in-book and cross-book search are BM25 unless the walk is enabled; a
    truthy variable without an LLM is a no-op.
  - `wiki/knowledge/bookstore-agentic-retrieval.md` — update: stage-1 search of
    `agentic_retrieve` runs the walk only when the switch is on.
- **API modules** (informational):
  - `parrot.knowledge.bookstore._llm`
  - `parrot.knowledge.bookstore.mcp_server`

---

## Worktree Strategy

- **Isolation**: one feature worktree for the spec; the `sdd-coder` engine gives each task its
  own sub-worktree inside it.
- **Module dependency graph**:
  - M2 → M1 (`cli.py` imports `resolve_llm_walk`)
  - M3 → M1 (`mcp_server.py` imports `resolve_llm_walk`)
  - M4 → M1 (documents the variable's name and accepted values)
  M2, M3 and M4 have no edge between them and are expected to run concurrently.
- **Shared files**: none — each file is modified by exactly one module.
- **Exclusive resources**: none.
- **Cross-feature dependencies**: **FEAT-1010 (`pageindex-llm-walk-guided-descent`) must be
  merged into `dev` first** — it adds `Bookstore(use_llm_walk=...)`, which M2 and M3 call.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-11 | Jesus Lara (with Claude) | Initial draft |
