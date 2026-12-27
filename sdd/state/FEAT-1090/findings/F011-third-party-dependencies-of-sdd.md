---
id: F011
query_id: Q023
type: grep
intent: "Dependencies SDD needs that core declares only for SDD (candidates to move to the new pyproject)."
executed_at: 2026-12-27T13:52:41Z
duration_ms: 1119
parent_id: null
depth: 0
lane_ids: [FC-014]
---

# F011 — Third-party imports of parrot.sdd and where core declares them

## Summary

The raw pattern returns 638 import lines under `packages/ai-parrot/src/parrot/sdd` (overwhelmingly stdlib). An AST pass that drops stdlib and `parrot.*` leaves 72 statements: 46 third-party over 10 import roots, and 26 bare sibling/path imports (`test_scope`, `worktree_environment`, `native_claude_sandbox`, `procedure_advice`, `procedure_sources`, `shell_prefix`) used in script mode. Third-party roots: `pydantic`, `click`, `yaml`, `jinja2`, `griffe`, `jsonschema`, `pathspec`, `aiohttp`, `psutil`, `navconfig`. Only `griffe` is imported nowhere else in core: it is declared (with `jinja2`) in core's optional extra `techwiki` and used only by `sdd/techwiki/api.py`. Every other root is also imported by non-SDD core modules, so none is a core dependency that exists solely for SDD.

| Import root | Statements | module / lazy / TYPE_CHECKING | SDD files |
|---|---|---|---|
| `pydantic` | 25 | 24 / 1 / 0 | 24 files |
| `click` | 5 | 5 / 0 / 0 | 5 files |
| `yaml` | 5 | 5 / 0 / 0 | 5 files |
| `jinja2` | 4 | 0 / 3 / 1 | `techwiki/bundle.py`, `techwiki/api.py` |
| `griffe` | 2 | 0 / 1 / 1 | `techwiki/api.py` |
| `pathspec` | 1 | 1 / 0 / 0 | `deny_rules.py` |
| `aiohttp` | 1 | 1 / 0 / 0 | `scripts/closeout_builtins.py` |
| `navconfig` | 1 | 0 / 1 / 0 | `scripts/closeout_builtins.py` |
| `jsonschema` | 1 | 1 / 0 / 0 | `scripts/spec_tools.py` |
| `psutil` | 1 | 0 / 1 / 0 | `scripts/dangerous_actions.py` |

Other core users (outside `sdd/`) of the narrower roots: `jsonschema` — 6 files (`roost/endpoint.py`, `outputs/a2ui/catalog/{export,_conformance,__init__}.py`, `bots/flows/authoring/schemas.py`, `bots/flows/flow/actions.py`); `pathspec` — 3 files under `knowledge/graphindex/`; `psutil` — `tools/repl_worker/{observer,pool}.py`; `jinja2` — `template/engine.py`, `knowledge/ontology/tool_dispatcher.py`; `griffe` — none.

## Citations

- path: `packages/ai-parrot/pyproject.toml`
  lines: 54, 58, 77, 97, 108, 149, 208
  symbol: core `[project] dependencies` entries for roots SDD imports
  excerpt: |
    "pydantic>=2.12.5,<3",
    "PyYAML>=6.0.2",
    "psutil>=5.9",
    "jsonschema>=4.20",
    "navconfig[default]>=2.5.2",
    "click>=8.1.7",
    "pathspec>=0.12",

- path: `packages/ai-parrot/pyproject.toml`
  lines: 362-368
  symbol: optional extra `techwiki`
  excerpt: |
    # TechWiki — GitHub Wiki technical reference pipeline (FEAT-801).
    # griffe powers the API-reference generator, jinja2 renders its page templates;
    # the mkdocs set validates the legacy mkdocs.yml after migration. Heavy, so opt-in.
    techwiki = [
        "griffe>=2.4,<3",
        "jinja2>=3.1",
        "mkdocs>=1.6",

- path: `packages/ai-parrot/src/parrot/sdd/techwiki/api.py`
  lines: 17-18, 51, 583, 674
  symbol: `griffe` / `jinja2` imports (TYPE_CHECKING at 17-18, lazy at 51, 583, 674)

- path: `packages/ai-parrot/src/parrot/sdd/techwiki/bundle.py`
  lines: 358
  symbol: lazy `jinja2` import

- path: `packages/ai-parrot/src/parrot/sdd/deny_rules.py`
  lines: 24
  symbol: module-level `pathspec` import

- path: `packages/ai-parrot/src/parrot/sdd/scripts/spec_tools.py`
  lines: 19
  symbol: module-level `jsonschema` import

- path: `packages/ai-parrot/src/parrot/sdd/scripts/closeout_builtins.py`
  lines: 15, 59
  symbol: module-level `aiohttp` import (15); lazy `navconfig` import (59)

- path: `packages/ai-parrot/src/parrot/sdd/scripts/dangerous_actions.py`
  lines: 346
  symbol: lazy `psutil` import

- path: `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py`
  lines: 29, 176, 220, 260, 302-305, 514, 521, 532, 550, 595, 717, 752
  symbol: bare `test_scope` imports (path-loaded core kernel)
  excerpt: |
        import test_scope  # noqa: PLC0415 — path-dependent import

- path: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py`
  lines: 554, 761, 770, 833
  symbol: bare sibling imports (`test_scope.guard`, `native_claude_sandbox`, `procedure_advice`, `shell_prefix`)

- path: `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py`
  lines: 31
  symbol: bare `worktree_environment` import (script-mode branch)

- path: `packages/ai-parrot/src/parrot/sdd/scripts/shell_prefix.py`
  lines: 26
  symbol: bare `worktree_environment` import (script-mode branch)

- path: `packages/ai-parrot/src/parrot/sdd/scripts/procedure_advice.py`
  lines: 20
  symbol: bare `procedure_sources` import (script-mode branch)

- path: `packages/ai-parrot/src/parrot/sdd/scripts/cache_test_contract.py`
  lines: 27, 39
  symbol: bare `test_scope` imports

- path: `packages/ai-parrot/src/parrot/sdd/scripts/test_report.py`
  lines: 25
  symbol: bare `test_scope.report` import

- path: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_baseline.py`
  lines: 41
  symbol: bare `test_scope.baseline` import

## Notes

- The aiohttp line matched in pyproject (151-153) is for `aiohttp-swagger3`, `aiohttp-sse-client`, `aiohttp-cors`; the line declaring `aiohttp` itself was not located by this grep (it may arrive transitively, e.g. via navigator-api — not verified). `jinja2` also appears at pyproject line 497 and `click` at 841 inside other extras whose names were not read.
- `pydantic` accounts for 25 of the third-party statements across SDD; `click` (5) and `yaml` (5) follow — a minimal `parrot-sdd` runtime set by import evidence is pydantic, click, PyYAML, pathspec, jsonschema, aiohttp, with jinja2/griffe/psutil/navconfig only on lazy paths.
- Many SDD scripts are written to run with the stdlib only (`python -S`, "never `import parrot`" at `select_tests.py:26`), so SDD's dependency on core is partly by file path rather than by import; see FC-002 and FC-008.
- Counts come from an AST walk of every `.py` under `sdd/` (including any `.py` under `_assets`); stdlib membership used `sys.stdlib_module_names` of the repo venv's Python.
