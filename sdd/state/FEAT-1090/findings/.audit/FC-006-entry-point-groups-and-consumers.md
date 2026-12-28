---
id: FC-006
query_id: Q015
type: grep
intent: "Existing entry-point consumers and declared groups in core (pattern for the seams)."
executed_at: 2026-12-27T13:52:41Z
duration_ms: 1119
parent_id: null
depth: 0
---

# FC-006 — Entry-point groups declared and consumed in the workspace

## Summary

60 matching lines under `packages`. Three entry-point groups exist: `parrot.clients` (declared by the 16 `ai-parrot-client-*` distributions matched, consumed by `parrot/clients/factory.py`), `parrot.migrations` (declared by core and ai-parrot-server, consumed by `parrot/migrations/catalog.py`) and `navigator_session.vault_targets` (declared by core and ai-parrot-server, consumed outside this repo). Core's own `[project.scripts]` declares four console scripts, all pointing into `parrot.launcher` or `parrot.knowledge`; there is no entry-point group for CLI sub-commands — `parrot sdd` is reached through a hard-coded module-path dispatch table in `parrot/cli/__init__.py` that already lists modules shipped by other distributions.

## Citations

- path: `packages/ai-parrot/pyproject.toml`
  lines: 213-220
  symbol: `[project.scripts]`
  excerpt: |
    [project.scripts]
    parrot = "parrot.launcher:main_parrot"
    # GraphIndex CLI — build an interactive knowledge graph from a code repo.
    parrot-graphindex = "parrot.knowledge.graphindex.cli:main"
    # LLM Wiki CLI — machine-first codebase KB for coding assistants (FEAT-260).
    wikitoolkit = "parrot.launcher:main_wikitoolkit"
    # Bookstore CLI — personal indexed book library over PageIndex trees.
    bookstore = "parrot.launcher:main_bookstore"

- path: `packages/ai-parrot/pyproject.toml`
  lines: 966-973
  symbol: core entry-point groups
  excerpt: |
    [project.entry-points."navigator_session.vault_targets"]
    parrot_user_credentials = "parrot.vault_targets:user_credentials_factory"
    ...
    [project.entry-points."parrot.migrations"]
    bots = "parrot.migrations.providers:bots_set"

- path: `packages/ai-parrot/src/parrot/clients/factory.py`
  lines: 7, 146
  symbol: `parrot.clients` consumer
  excerpt: |
    (``importlib.metadata.entry_points(group="parrot.clients")``): each
        for ep in importlib_metadata.entry_points(group="parrot.clients"):

- path: `packages/ai-parrot/src/parrot/migrations/catalog.py`
  lines: 27-37
  symbol: `_entry_points`
  excerpt: |
    def _entry_points() -> tuple[metadata.EntryPoint, ...]:
        discovered = metadata.entry_points()
        discovered = sorted(_entry_points(), key=lambda entry_point: entry_point.name)

- path: `packages/ai-parrot-server/pyproject.toml`
  lines: 113, 118
  symbol: satellite declaring both groups
  excerpt: |
    [project.entry-points."navigator_session.vault_targets"]
    [project.entry-points."parrot.migrations"]

- path: `packages/ai-parrot-client-anthropic/pyproject.toml`
  lines: 29
  symbol: `parrot.clients` declaration (same header in every `ai-parrot-client-*` pyproject)
  excerpt: |
    [project.entry-points."parrot.clients"]

- path: `packages/ai-parrot-client-anthropic/tests/unit/test_entry_points.py`
  lines: 11
  symbol: per-distribution entry-point test pattern
  excerpt: |
    eps = {e.name: e for e in entry_points(group="parrot.clients")}

- path: `packages/ai-parrot/src/parrot/cli/__init__.py`
  lines: 182-200
  symbol: CLI sub-command dispatch table (module-path strings, not entry points)
  excerpt: |
    "self": "parrot.self_.cli",
    # FEAT-650 — FormDesigner dialect tools, ships in parrot-formdesigner.
    "formdesigner": "parrot_formdesigner.cli",
    # FEAT-633 — SDD flow installer (parrot sdd install|uninstall|status|run).
    "sdd": "parrot.sdd.cli",
    # FEAT-601 — Procedure Graph manuals CLI, ships in ai-parrot-tools.
    "manuals": "parrot_tools.procedures.cli",
    # FEAT-581 — Deterministic E2E gate, ships in ai-parrot-server.
    "e2e": "parrot.e2e.cli",

- path: `packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py`
  lines: 23
  symbol: comment pointing at the `parrot.clients` table
  excerpt: |
    #: See ``[project.entry-points."parrot.clients"]`` in that package's pyproject.toml.

## Notes

- The dispatch table already names CLIs owned by other distributions (`parrot_formdesigner.cli`, `parrot_tools.procedures.cli`, `parrot_tools.jira_cli`, `parrot.e2e.cli`); how a missing module is reported to the user was not read (lines above 180 of `cli/__init__.py`).
- Tests that pin entry-point declarations by reading pyproject files: `packages/ai-parrot/tests/docs/test_getting_started_claims.py:132-178`, `packages/ai-parrot/tests/security/test_vault_targets.py:164`, `packages/ai-parrot-server/tests/migrations/test_packaging.py:74`.
- `packages/ai-parrot-visualizations/README.md:61` states its namespace merge works "without requiring entry-points" — a PEP 420 satellite precedent without an entry-point seam.
