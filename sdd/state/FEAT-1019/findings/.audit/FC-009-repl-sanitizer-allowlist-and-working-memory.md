---
id: FC-009
query_id: Q036,Q037
type: grep
intent: "PythonREPLTool / PythonPandasTool / sanitizer allowlist; working-memory toolkit operators"
executed_at: 2026-12-12T02:26:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FC-009 — REPL escape hatch: scipy and sklearn are importable, statsmodels / prophet / polars / duckdb are not; working memory has a task_memory layer with artifacts

## Summary

`PythonREPLTool` (`parrot/tools/pythonrepl.py:109`) and `PythonPandasTool(PythonREPLTool)` (`parrot/tools/pythonpandas.py:43`) live in core.
The AST import gate in `parrot/security/python_sanitizer.py` allows `pandas, numpy, altair, plotly, scipy, sklearn` (general profile) plus
`pandas.core, numpy.core, numexpr, tabulate` (data-analysis profile); it is default-deny on the import root. `polars`, `duckdb`,
`statsmodels` and `prophet` have zero occurrences in the file. The working-memory package has `tool.py`/`internals.py`/`models.py` and a
`task_memory/` sub-package (artifacts, blob, snapshots, recall, repl, retention, reducer, service, store, tools, validators). Q037's
operator-level outline was NOT executed (grep budget exhausted) — only the file listing is evidence here.

## Citations

- path: `packages/ai-parrot/src/parrot/security/python_sanitizer.py`
  lines: 65-86
  symbol: `_GENERAL_IMPORTS`, `_DATA_ANALYSIS_IMPORTS`
  excerpt: |
    _GENERAL_IMPORTS: FrozenSet[str] = frozenset({"pandas", "numpy", "altair", "plotly", "scipy", "sklearn"})
    #: Extra imports permitted in the data-analysis profile.
    _DATA_ANALYSIS_IMPORTS: FrozenSet[str] = frozenset({"pandas.core", "numpy.core", "numexpr", "tabulate"})

- path: `packages/ai-parrot/src/parrot/security/python_sanitizer.py`
  lines: 282-304
  symbol: (profiles)
  excerpt: |
    allowed_imports=_BASELINE_IMPORTS | _GENERAL_IMPORTS,
    allowed_imports=_BASELINE_IMPORTS | _GENERAL_IMPORTS | _DATA_ANALYSIS_IMPORTS,

- path: `packages/ai-parrot/src/parrot/security/python_sanitizer.py`
  lines: 455-455
  symbol: (gate)
  excerpt: |
    if p.default_deny and root not in p.allowed_imports:

- path: `packages/ai-parrot/src/parrot/tools/pythonrepl.py`
  lines: 109-109
  symbol: `PythonREPLTool`

- path: `packages/ai-parrot/src/parrot/tools/pythonpandas.py`
  lines: 43-43
  symbol: `PythonPandasTool`

- path: `packages/ai-parrot/src/parrot/bots/prompts/data.py`
  lines: 28-28
  symbol: (prompt text)
  excerpt: |
    - You have access to several python libraries installed as scipy, numpy, altair, plotly, reportlab, pandas, numba, g...

- path: `packages/ai-parrot/src/parrot/bots/prompts/data.py`
  lines: 212-212
  symbol: (prompt text)
  excerpt: |
    You can use: pandas, numpy, altair, plotly, scipy, statsmodels, scikit-learn, pmdarima, prophet, geopandas, sentence-transformers, nltk, spacy, and others if needed.

- path: `packages/ai-parrot/src/parrot/tools/working_memory/tool.py`
  lines: 1-1
  symbol: (module; not outlined)

- path: `packages/ai-parrot/src/parrot/tools/working_memory/task_memory/artifacts.py`
  lines: 1-1
  symbol: (module; not outlined)

- path: `packages/ai-parrot/src/parrot/tools/working_memory/task_memory/repl.py`
  lines: 206-206
  symbol: `describe` (async method)

## Notes

- CONFIRMS DataAnalystAgent.md §3: "el gate de imports AST está en `parrot/security/python_sanitizer.py`, que no permite polars" — verified
  (`grep -c "polars\|duckdb\|statsmodels\|prophet"` on the file = 0).
- ADDS: the gate also blocks `statsmodels` and `prophet`, while two prompt strings (`prompts/data.py:28`, `:212`) tell the model it may use
  statsmodels/pmdarima/prophet/geopandas/reportlab/numba. In worker mode the LLM is thus invited to write code the sanitizer rejects — a
  concrete argument FOR the tools-first design (statsmodels work must go through tools like `SeasonalDetectionTool`, not the REPL) and a
  prompt fix the spec can include at zero new-code cost. Caveat: I did not check which profile PandasAgent's REPL uses, nor whether
  `execution_mode="inprocess"` bypasses the gate.
- For the doc's decision "the REPL output is wrapped in `ToolResult` with `warnings=[unverified_method]`": the REPL tools already return
  through `AbstractTool` → `ToolResult` (FC-003); tagging is a `metadata` key, not a new wrapper.
- NOT VERIFIED (budget): whether `WorkingMemoryToolkit` operators (compute_and_store / merge / summarize) overlap the proposed deterministic
  operator layer; the `parrot-memory` MCP tool names (`wm_compute_and_store`, `wm_merge_stored`, `wm_summarize_stored`,
  `wm_import_from_tool`, `wm_list_tool_dataframes`) suggest they do.
- [cross-lane: type=wiki_page, intent=file:packages/ai-parrot/src/parrot/tools/working_memory/tool.py — operator list and whether results are DataFrames addressable by key (alternative handle store to DatasetManager)]
- [cross-lane: type=wiki_page, intent=file:packages/ai-parrot/src/parrot/tools/working_memory/task_memory/artifacts.py — relation to interfaces/artifact_store.ArtifactStore]
