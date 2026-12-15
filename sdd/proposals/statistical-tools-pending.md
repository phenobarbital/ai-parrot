# Statistical analysis tools: pending report and resolution on `fix/statistical-tools`

## Resolution — 2026-12-15

Items 1–4 below are implemented on `fix/statistical-tools`:

- `ToolManager.add_registration_hook()` binds existing and later tool instances; `clone()` copies
  its hook list independently. `PandasAgent` installs an idempotent binder using the live request
  context. Covered after `configure()`, through `register_tools`, `register_tool`, `add_tool`,
  registry loading, and concurrent cloned-manager dispatch with different session datasets.
- `sensitivity_analysis`, `montecarlo`, and `breakeven` inherit `AnalysisDataTool`, resolve names/aliases
  without a fake parent, and return consistent failure flags/statuses.
- Native `correlation_analysis` accepts dataset names/aliases and direct Python DataFrames. Its
  LLM schema advertises a string dataset argument. Results include `dataset`, `rows`, `pairwise_n`,
  and per-coefficient `n`/`reason` in JSON/table records.
- Undefined coefficients remain `null`, with reasons in `undefined_correlations`; they do not
  enter summaries or charts. Positive/negative extrema require the matching sign. Threshold
  filtering retains undefined diagnostics, and every output format is JSON-safe.
- Removed `DatasetCorrelationTool` and `_json_safe` from downstream
  `navigator/navigator-agent-server/agents/verizon_analyst.py`. The agent now instantiates
  `CorrelationAnalysisTool` directly; `VerizonCorrelationArgs` only preserves Spearman/JSON defaults.
  Updated downstream tests accordingly. The approved external patch matches the tested copy exactly.

Validation: **135 passed** in `artifacts/logs/statistical_tools_pending_pytest.log`; **18 passed**
for the prepared Verizon agent/tests in `artifacts/logs/statistical_tools_verizon_staged_pytest.log`.
Black, Ruff and whitespace checks passed. No dependencies added.

The original report below is retained as historical reproduction context. A standalone tool with
no injected frames/provider still cannot resolve `stores`; register it with the agent or supply
`dataframes={"stores": df}` when testing named-dataset resolution outside an agent.

---

Left on 2026-12-15 by a navigator-agent-server session that wires these tools into a `PandasAgent`
(`agents/verizon_analyst.py`: store-visit data to be combined with sales). Verified against the working tree of
`fix/statistical-tools` (HEAD `c103ed41e2` plus uncommitted changes) at the time of writing.

Already handled by this branch, not repeated here: the `AnalysisDataTool` binding (name, alias, case, ambiguity),
`PandasAgent._sync_analysis_tools`, `regression_analysis` (complete `predict_at`, categorical predictors,
coefficient intervals) and `statistical_tests` (explicit pair for two-sample tests, expected frequencies,
Bonferroni).

## 1. Tools registered after `configure()` stay unbound

`_sync_analysis_tools` (`packages/ai-parrot/src/parrot/bots/data.py:3957`) runs only from `__init__` and
`configure()` (`data.py:698`, `data.py:1413`). A tool registered later never gets a
`context_provider`, so it falls back to its own empty `dataframes`:

- `agent.register_tools([StatisticalTestsTool()])` after `await agent.configure()` returns
  `Dataset 'stores' not found. Available datasets: []`.
- The same tool registered on `agent.tool_manager.clone()` fails the same way. That is the per-session path of the
  server: `packages/ai-parrot-server/src/parrot/handlers/agent.py:1744` clones the manager and
  `agent.py:1770` registers toolkits on the clone.

Bind at registration time (or resolve the agent lazily per call) and cover both paths with tests.

## 2. `sensitivity_analysis`, `montecarlo` and `breakeven` still use the dead `_parent_agent` hook

They still subclass `AbstractTool` and set `self._parent_agent = None`
(`packages/ai-parrot-tools/src/parrot_tools/sensitivity_analysis.py:82`, `montecarlo.py:143`,
`breakeven.py:82`). Nothing in the framework sets it, so every call from an agent fails with
"Dataset not found"; their unit tests pass only because they inject a fake parent. Move them to
`AnalysisDataTool` as `regression_analysis` and `statistical_tests` were.

## 3. `correlation_analysis` cannot be called by an LLM

`CorrelationAnalysisArgs.dataframe` is `Any` (`packages/ai-parrot-tools/src/parrot_tools/correlationanalysis.py:38`)
and `_execute` rejects anything but a DataFrame (`correlationanalysis.py:283`): a dataset name returns
`Input must be a pandas DataFrame`. Move it to `AnalysisDataTool` so it accepts a dataset name or alias, and keep
accepting a DataFrame for Python callers (`examples/tools/correlation.py`, the crew tool catalog in
`packages/ai-parrot-server/src/parrot/handlers/crew/tool_catalog.py`). Also return, per coefficient, the number of
rows where both columns have a value, so callers can enforce minimum sample sizes.

## 4. `correlation_analysis` reports undefined correlations as 0.0

- A NaN coefficient (constant column, too few pairs) and any per-column exception are stored as `0.0`
  (`correlationanalysis.py:152`, `correlationanalysis.py:158`). "Undefined" becomes "no correlation"
  and enters the summary statistics.
- `highest_negative_correlation` (`correlationanalysis.py:346`) is the minimum even when no coefficient is
  negative. Reproduced: a constant column came back as `{'column': 'constant', 'value': 0.0}`.

Report undefined coefficients as `null` with a reason, keep them out of the summary, and fill
`highest_negative_correlation` only with a value below zero.

## Reproduction

```python
import asyncio
import pandas as pd
from parrot.bots.data import PandasAgent
from parrot_tools.statistical_tests import StatisticalTestsTool
from parrot_tools.correlationanalysis import CorrelationAnalysisTool


async def main():
    df = pd.DataFrame({"sales": [3, 5, 7, 9, 11, 14], "visits": [1, 2, 3, 4, 5, 6],
                       "constant": [1] * 6, "g": list("ababab")})
    agent = PandasAgent(name="probe", df={"stores": df})
    await agent.configure()
    agent.register_tools([StatisticalTestsTool()])  # item 1
    tool = agent.tool_manager.get_tool("statistical_tests")
    print(await tool.execute(df_name="stores", test_type="mann_whitney", target_column="sales",
                             group_column="g", groups=["a", "b"]))
    corr = CorrelationAnalysisTool()
    print(await corr.execute(dataframe="stores", key_column="sales"))  # item 3
    result = await corr.execute(dataframe=df, key_column="sales", output_format="json")
    print(result.result["analysis_summary"]["highest_negative_correlation"])  # item 4


if __name__ == "__main__":
    asyncio.run(main())
```

## Downstream workaround to remove afterwards

navigator-agent-server `agents/verizon_analyst.py` wraps `CorrelationAnalysisTool` as `DatasetCorrelationTool`
(name and alias resolution through `_prophet_context`, rows per coefficient, numpy and NaN made JSON-safe). Drop it
once items 3 and 4 land.
