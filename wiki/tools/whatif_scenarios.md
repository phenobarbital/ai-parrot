---
title: "What If Scenario Analysis"
summary: Simulate and optimize scoped dataframe scenarios with explicit metrics and trusted curated transforms.
---

# What-If Scenario Analysis

## Purpose

What-If Scenario Analysis answers **counterfactual** questions over tabular data — such as *"what happens to payroll if Team A hires two employees?"*, *"what is the maximum integer number of hires under a 37,000 budget?"*, or *"what is the Q2 cash-flow delta with prorated recurring payroll and one-time onboarding?"* — using declarative, validated contracts instead of ad-hoc pandas mutations.

The subsystem preserves four invariants:

1. **Immutable baselines**: every scenario captures a deduplicated, SHA-256-fingerprinted snapshot (`base_df`). Actions, searches, projections, and statistical samples always run on copies and never mutate the source frame.
2. **Separated execution, feasibility, and optimality**: `ScenarioSummary` reports `execution_status`, `feasible`, `search_complete`, and `optimal` independently. In `mode="simulate"`, a budget violation produces `feasible=False` with explicit `ConstraintEvaluation` records while preserving the hypothetical `result_df`. In `mode="optimize"`, heuristic search never claims global optimality, and an infeasible search returns `result_df=None` rather than disguising the baseline as a solution.
3. **Explicit metrics and scoped state**: derived metrics are validated with a restricted AST evaluator (no `eval`), materialized in topological dependency order, and reduced with declared aggregations (`sum`, `mean`, `weighted_mean`, `ratio_of_sums`, `count`, `nunique`, `last`). Toolkit state is isolated by trusted host scope, versioned by `definition_revision` with compare-and-swap guards, and bounded by execution and retention limits.
4. **Bounded CPU execution and trusted curated Python transforms**: async simulations and analyses execute in dedicated `spawn` worker processes for timeout enforcement and real cancellation. Host deployments may opt in to curated, version-pinned Python transforms registered via the A2UI `TransformerRegistry` with strict Pydantic parameter models and per-scope allowlists. Process isolation bounds CPU time and cleanup; it is **not** a security sandbox for untrusted or hostile code.

| Question | Recommended tool |
|---|---|
| "What is current payroll by team?" | Pandas REPL (descriptive query on actual data). |
| "What if Acme's expenses rise 15%?" | `quick_impact` (single fixed change, creates a queryable scenario). |
| "What if Team A hires 2 employees (+6,000) under a 55,000 cap?" | `describe_scenario` → `add_actions` → `set_constraints` → `simulate(mode="simulate")`. |
| "What is the maximum integer hire count `n in [0, 5]` under 37,000?" | `ScenarioDefinition` with `DecisionVariable` + `simulate(mode="optimize", algorithm="exhaustive")`. |
| "How sensitive is payroll to salary assumptions (seed=7)?" | `analyze_scenario(..., analysis="monte_carlo" | "sensitivity" | "threshold")`. |
| "Which of two solved plans performs better?" | `compare_scenarios([sc_a, sc_b])` (same base, metadata, horizon, and metric definitions). |

## Public API

- [`WhatIfDSL`, `MetricsCalculator`, `ScenarioOptimizer`, `ScenarioResult`, `CuratedTransformRegistration`, `WhatIfTool`, `DerivedMetric`, `WhatIfAction`, `WhatIfObjective`, `WhatIfConstraint`](ref:parrot_tools.whatif) — synchronous scenario DSL, AST metric engine, candidate evaluator/solvers, host-side curated transform policy, and legacy single-tool adapter.
- [`WhatIfToolkit`, `RetentionPolicy`, `WhatIfToolkitError`, `integrate_whatif_toolkit`, `inject_whatif_system_prompt`, `WHATIF_TOOLKIT_SYSTEM_PROMPT`](ref:parrot_tools.whatif_toolkit) — 10-tool async agent toolkit, scoped revisioned state, snapshot deduplication, and `PandasAgent` integration.
- [`ScenarioDefinition`, `ScenarioAction`, `RowFilter`, `MetricDefinition`, `DecisionVariable`, `ExecutionLimits`, `TemporalConfig`, `PythonTransformRef`, `TransformParameterBinding`, `TransformParameterDomain`, `TransformProvenance`, `MetricDelta`, `ConstraintEvaluation`, `ScenarioSummary`](ref:parrot_tools.whatif_models) — strict Pydantic v2 JSON contracts (`extra="forbid"`, finite numbers only).
- [`ScenarioRuntime`](ref:parrot_tools.whatif_runtime) — bounded `spawn`-process execution for `run()` and `analyze()`, with queue capacity, cancellation, reaping, and child-side curated catalog verification.
- [`project_scenario`](ref:parrot_tools.whatif_temporal) — monthly civil-calendar `[start, end)` projection for `recurring`, `one_time`, and `stock` columns.

Curated Python transforms reuse `TransformerRegistry` and `RegisteredTransformer` from the host A2UI registry without adding a second registry or plugin loader.

## Configuration & Parameters

### Quick changes and derived rates

`quick_impact` accepts `parameters={"scale": 1.1}` for `adjust_metric`,
`scale_entity`, and `scale_proportional`: the factor means +10%. The equivalent
percentage form is `{"min_pct": 10, "max_pct": 10}`. Do not mix the two forms.
The multi-step `add_actions` workflow accepts the same factor.

For `scale_proportional`, each affected column needs a declared relation named
`<affected_column>_per_<driver>`, for example `completed_per_visits` with formula
`completed / visits`. Missing relations now produce an explicit error before
execution; affected columns are never silently left unchanged. Base ratios stay
aligned with their original rows after exclusions.

`derived_metrics` accepts the aggregation fields of `MetricDefinition` in both
`describe_scenario` and `quick_impact`. The legacy default remains `sum`; declare
rates explicitly to calculate them from totals:

```python
parameters = {
    "scale": 1.1,
    "derived_metrics": [{
        "name": "visit_score",
        "formula": "completed / visits",
        "aggregation": "ratio_of_sums",
        "numerator": "completed",
        "denominator": "visits",
    }],
}
```

With 72 completed visits out of 100, the baseline score is `0.72`. Increasing
visits alone by 10% gives `72 / 110`. Simulation summaries and subsequent
statistical analyses use the same aggregation. Invalid declared aggregations
raise an error rather than falling back to summing row values.

### Execution Modes, Algorithms, and Objective Scoring

`WhatIfDSL.solve(max_actions=5, algorithm="greedy", *, mode="auto", limits=None)` and `WhatIfToolkit.simulate(scenario_id, algorithm="greedy", max_actions=5, *, mode="auto", expected_revision=None, output_format="text")` share one execution contract:

| Parameter | Values | Behavior |
|---|---|---|
| `mode` | `"auto"` (default), `"simulate"`, `"optimize"` | `"auto"` resolves to `"optimize"` only when objectives or decisions are declared, and `"simulate"` otherwise. Constraints alone never trigger optimization. Non-degenerate percentage ranges without objectives or decisions raise `AMBIGUOUS_ACTION`. |
| `algorithm` | `"greedy"` (default), `"exhaustive"`, `"genetic"` (deprecated alias) | `"greedy"` is heuristic (`search_complete=False`, `optimal=False`) and never proves global optimality or infeasibility. `"exhaustive"` enumerates compatible combinations (including the empty / zero-decision candidate) and sets `optimal=True` only when the full space finishes. `"genetic"` emits a `DeprecationWarning` and runs `"exhaustive"`. |
| `max_actions` | positive `int` (default `5`) | Caps legacy actions / greedy rounds in optimization and legacy simulation. |
| `limits` | `ExecutionLimits` | Bounds evaluations, timeout, input rows, and input bytes. If an exhaustive search space exceeds `limits.max_evaluations`, `SEARCH_SPACE_LIMIT` is raised instead of silently switching algorithms. |

**Objective scoring**: the legacy implicit `action.cost * 10` penalty is removed. Each `Objective` specifies `weight > 0` and an optional positive `scale` (default `max(abs(baseline), 1.0)`, exposed under `summary.assumptions["objective_scale.<metric>"]`). Contributions sum `weight * direction * (value - baseline) / scale` (or `-abs(value - target_value) / scale` for `target`). Ties break deterministically by fewer active decisions, then lexicographic ID order.

### Canonical Models and Operations (`parrot_tools.whatif_models`)

Every model in `parrot_tools.whatif_models` sets `extra="forbid"` and rejects `NaN`, `Inf`, and nested mutable objects.

#### `ScenarioAction` operations

| `operation` | Required / key fields | Semantics |
|---|---|---|
| `scale` | `column`, `value >= 0`, optional `where` | Multiplies matching rows by `value`. Legacy percentages normalize once to `1 + pct / 100`. |
| `increment` | `column`, `value`, `scope` (`per_row` \| `per_group` \| `total`), optional `where`, `group_by`, `allocation` (`equal` \| `weighted`), `weight_column` | Adds a delta per row, per group, or as a total distributed by `allocation`. `per_group`/`total` require `allocation`; `weighted` requires finite non-negative weights with a positive sum. Totals are never silently applied per row. |
| `set_value` | `column`, `value`, optional `where` | Sets each matching row's value directly (does not set a column sum). |
| `insert_rows` | `rows` (non-empty list of base-schema dicts) | Requires `ScenarioDefinition.entity_key`. Rejects derived columns, unknown columns, duplicate keys, and collisions with existing keys. |
| `remove_rows` | `where`, `allow_empty=False` | Removes matching rows. Emptying the frame requires explicit `allow_empty=True`. |
| `scale_proportional` | `column` (driver), `value`, `effects: dict[affected_col, derived_ratio_metric]`, optional `where` | Scales driver and recomputes each affected column from base-anchored per-unit ratios aligned by `entity_key` (or index). Missing base ratios raise `NO_MATCH`. |
| `python_transform` | `python: PythonTransformRef`, optional `compose`, `allow_empty` | Invokes a host-registered A2UI transform by name and version on a deep scalar copy. Action fields `where`, `column`, `value`, `rows`, `effects`, `allocation`, and `group_by` must be omitted; pass business filters via typed `python.params`. |

**Typed selectors (`RowFilter`)**: `where` is a conjunctive list of `RowFilter(column, operator, value)` with `operator` in `{"eq", "in", "gt", "ge", "lt", "le", "is_null"}`. An empty list selects all rows; zero matching rows raise `NO_MATCH`.

#### Metrics and AST formulas (`MetricDefinition`, `MetricsCalculator`)

- **Formula validation**: parsed with `ast.parse(mode="eval")` (no `eval`). Allowed syntax: column/metric names, finite numeric constants, `+ - * /`, unary `+ -`, vectorized comparisons (`< <= > >= == !=`), and functions `abs`, `minimum`, `maximum`, `where`, `clip`, `sqrt`, `log`, `exp` (plus exact `np.<name>` aliases). Keyword arguments, comprehensions, lambdas, subscripts, and arbitrary attributes/calls raise `FORMULA_REJECTED`. Resource caps: **4,096 characters**, **256 AST nodes**, **depth 32**.
- **Dependency graph**: derived columns materialize in topological order on a copy, replacing any pre-existing column of the same name. Cycles raise `METRIC_CYCLE`; missing references raise `UNKNOWN_REFERENCE`.
- **Aggregations**: `sum` (default for base columns / legacy metrics), `mean`, `weighted_mean` (requires `weight_column`), `ratio_of_sums` (requires `numerator` and `denominator`), `count`, `nunique`, `last`. Ratio formulas registered without an explicit `MetricDefinition` aggregation are rejected with `MISSING_AGGREGATION` instead of summing row ratios.
- **Nulls and metadata**: `null_policy="error"` (default) raises `NULL_VALUES` on nulls in referenced columns; `null_policy="skip"` omits nulls during aggregation (all nulls → `None` / undefined). `unit`, `currency`, `domain` (`integer` \| `real`), `report`, and `horizon_aggregation` (`sum` \| `last` \| `ratio_of_sums`) participate in comparison compatibility and projection.

#### Temporal projection (`TemporalConfig`, `project_scenario`)

| Field | Type / default | Rule |
|---|---|---|
| `start`, `end` | `datetime.date` | Half-open monthly horizon `[start, end)`. Both must be the 1st of a month, `start < end`, max **120 months**. |
| `frequency` | `Literal["MS"] = "MS"` | Monthly civil periods using actual calendar days (including leap years). |
| `entity_key` | `list[str]` | Non-empty unique key columns identifying each entity across base and scenario. |
| `effective_from`, `effective_to` | `str \| None` | Timezone-free civil date column names defining `[effective_from, effective_to)` per entity. |
| `column_kinds` | `dict[str, "recurring" \| "one_time" \| "stock"]` | `recurring` prorates by `active_days / days_in_month`; `one_time` lands once in the period containing `effective_from`; `stock` samples the closing day (`period_end - 1 day`) and aggregates across the horizon with `last`, never `sum`. |
| `assume_active_for_horizon` | `bool = False` | Must be `True` to treat rows with missing `effective_from` as active across the full horizon (`one_time` non-zero values still require an explicit `effective_from`). |

Constraints support `scope="overall"` (default) and `scope="per_period"` (checked for every projected month, recording `period` on each `ConstraintEvaluation`).

### The 10 Toolkit Tools (`WhatIfToolkit`)

| # | Tool | Signature | Notes |
|---|---|---|---|
| 1 | `describe_scenario` | `(df_name, scenario_description, derived_metrics=None, *, definition=None, output_format="text")` | Resolves dataset (name, alias `df1`, or case-insensitive), snapshots base, validates metrics/definition, returns `sc_<12-hex>` and revision `1`. |
| 2 | `add_actions` | `(scenario_id, actions, *, expected_revision=None, output_format="text")` | Validates the entire batch atomically (accepts legacy `WhatIfAction` and canonical `ScenarioAction` dicts/models, including `python_transform`). Replacing an existing canonical `id` updates it in place. Increments `definition_revision` and invalidates current solution. |
| 3 | `set_constraints` | `(scenario_id, objectives=None, constraints=None, *, expected_revision=None, output_format="text")` | Validates metric names and ratio references atomically; appends objectives/constraints, increments revision, invalidates current solution. |
| 4 | `simulate` | `(scenario_id, algorithm="greedy", max_actions=5, *, mode="auto", expected_revision=None, output_format="text")` | Dispatches to `ScenarioRuntime`, checks compare-and-swap revision and live transform authorization before publishing `whatif_<scenario_id>_r<revision>_<run_id>_result` to the origin catalog. |
| 5 | `quick_impact` | `(df_name, action_description, action_type, target, parameters=None, *, output_format="text")` | Fast-path single fixed action (`exclude_values`, `scale_entity`, `adjust_metric`, `scale_proportional`, `close_region`). Creates a queryable scenario and returns both `scenario_id` and `run_id`. |
| 6 | `compare_scenarios` | `(scenario_ids, *, output_format="text")` | Requires ≥ 2 solved scenarios in the same scope with identical base fingerprint, metadata, horizon, and metric definitions. Reports missing values as `n/a`, never `0`, and returns all tied winners (`winners: list[str]`). |
| 7 | `get_scenario` | `(scenario_id, revision=None)` | Returns structured definition snapshot, run summaries, and warnings for the current or a historical `revision` without re-running code or exposing raw rows. |
| 8 | `clone_scenario` | `(scenario_id, description)` | Clones definition and immutable base reference into a new `scenario_id` at revision `1` (`solved=False`), re-verifying curated transforms in the current scope. |
| 9 | `list_transformers` | `()` | Lists only host-authorized curated transforms for the current scope (`name`, `version`, `code_digest`/`digest`, `contract_digest`, `description`, `params_schema`, `requires_columns`/`aliases`, `writes_columns`, `output_dtypes`, `changes_rows`, `optimizable_params`). Never exposes code, paths, or callables. |
| 10 | `analyze_scenario` | `(scenario_id, analysis, parameters, *, source="result", output_format="text")` | Runs `"sensitivity"`, `"monte_carlo"`, or `"threshold"` (also accepts `"montecarlo"`, `"breakeven"`, `"break_even"`) in `ScenarioRuntime` without publishing a new dataset. `source="result"` varies the solved frame and applies no action again; `source="base"` varies the input and then runs the declared actions once per sample. `parameter_bindings` require `source="base"`. |

Tools 1–6 and 10 accept `output_format="text"` (default, raises `WhatIfToolkitError` on error) or `output_format="structured"` (returns JSON dicts, with errors formatted as `{"status": "error", "error": {"code", "field", "message"}}`). Tools 7–9 always return structured JSON dicts/lists.

### Host Providers, Scopes, Limits, and Retention

Host-only constructor dependencies on `WhatIfToolkit(...)` are **never** exposed in LLM tool schemas:

| Argument | Default | Purpose |
|---|---|---|
| `dataset_manager` / `dataset_manager_provider` | `None` | Live catalog resolved per call (`dataset_manager_provider` takes precedence over fixed manager and agent fallback; no global fallback when provider answers). |
| `pandas_tool` / `pandas_tool_provider` | `None` | REPL synced via `sync_from_manager()` after result publication/cleanup. |
| `scope_provider` | host ContextVars | Returns `(tenant, memory_key_id, user_id, session_id)`. Defaults to `parrot.observability.context` (`current_tenant`, `current_memory_key_id`, `current_user_id`, `current_session_id`), or a private `("", "", "", "instance:<uuid>")` namespace when all four are unset. |
| `transform_catalog_factory` | `None` | Importable module-level zero-argument callable returning `Mapping[str, CuratedTransformRegistration]`. Lambdas, closures, and `__main__` functions are rejected at construction with `INVALID_TRANSFORM_CONFIG`. |
| `allowed_transformers_provider` | `None` (deny all) | Per-call callable returning `frozenset[str]` of permitted transform names for the current scope. Omitting it enables **zero** transforms; provider exceptions fail closed. |
| `execution_limits` | `ExecutionLimits()` | `max_evaluations=10000`, `timeout_s=30.0`, `max_rows=1000000`, `max_input_bytes=268435456` (256 MiB), `max_workers=1`, `queue_size=4`. |
| `retention` | `RetentionPolicy()` | `max_scenarios=100`, `max_runs_per_scenario=20`, `max_bytes=268435456` (256 MiB), `ttl_s=3600.0`. Exceeding quotas raises `RESOURCE_LIMIT` without evicting active runs. |
| `clock` | `time.monotonic` | Injectable monotonic clock for deterministic TTL testing. |

### Agent Wiring (`integrate_whatif_toolkit` & `WhatIfTool`)

- `PandasAgent(..., enable_scenarios=True)` calls `integrate_whatif_toolkit(self)` once, registering the 10 toolkit tools (with default-deny curated transforms) and injecting `WHATIF_TOOLKIT_SYSTEM_PROMPT`.
- `integrate_whatif_toolkit(agent, dataset_manager=None, pandas_tool=None, *, transform_catalog_factory=None, allowed_transformers_provider=None)` is **idempotent**: calling it again on the same agent returns the existing toolkit. Changing `transform_catalog_factory` or `allowed_transformers_provider` is permitted only while no scenarios exist; once scenarios exist, reconfiguration raises `INVALID_TRANSFORM_CONFIG`.
- `inject_whatif_system_prompt(agent, prompt=WHATIF_TOOLKIT_SYSTEM_PROMPT)` tries `agent.add_system_prompt`, `agent.prompt_builder` (layer `"whatif_toolkit"`), and `agent.system_prompt_template` in order, returning the mechanism used or `None`.
- `WhatIfTool` (`name="whatif_scenario"`) preserves its no-arg constructor and `ToolResult` contract as an adapter over `integrate_whatif_toolkit(self._parent_agent)`.

### Stable Error Codes & Migration from Legacy APIs

| Error code(s) | Meaning |
|---|---|
| `INVALID_ACTION`, `UNSUPPORTED_PARAMETER`, `AMBIGUOUS_ACTION`, `UNKNOWN_OPERATION` | Malformed action payload, unknown parameter key, or ambiguous percentage range in simulate mode. |
| `UNKNOWN_COLUMN`, `UNKNOWN_METRIC`, `UNKNOWN_REFERENCE`, `NO_MATCH`, `DUPLICATE_KEY`, `DUPLICATE_COLUMN`, `INVALID_DOMAIN` | Schema mismatch, zero selector matches, duplicate keys/columns, or out-of-domain / invalid date value. |
| `FORMULA_REJECTED`, `METRIC_CYCLE`, `MISSING_AGGREGATION`, `NULL_VALUES`, `UNDEFINED_METRIC` | Formula violates AST/size limits, dependency cycle, unaggregated ratio, nulls under `null_policy="error"`, or zero denominator / zero baseline. |
| `SCENARIO_NOT_FOUND`, `STALE_REVISION`, `REVISION_NOT_FOUND`, `SCENARIO_NOT_SOLVED`, `INCOMPATIBLE_SCENARIOS`, `SCOPE_CHANGED` | Missing or foreign-scope scenario (same `SCENARIO_NOT_FOUND` code to avoid enumeration), CAS mismatch, unsolved revision, or incompatible comparison inputs. |
| `RESOURCE_LIMIT`, `SEARCH_SPACE_LIMIT`, `TIMEOUT`, `WORKER_FAILED`, `CANCELLED` | Quota/row/byte/queue exhaustion, exhaustive search budget exceeded, deadline expiry, child crash, or runtime shutdown. |
| `TRANSFORM_NOT_AVAILABLE`, `TRANSFORM_VERSION_MISMATCH`, `TRANSFORM_INVALID_PARAMS`, `TRANSFORM_INVALID_OUTPUT`, `TRANSFORM_FAILED`, `INVALID_TRANSFORM_CONFIG` | Unknown/unauthorized/revoked curated transform, version or digest/contract drift, strict Pydantic param failure, output integrity violation, sanitized runtime failure, or non-importable factory. |

**Deliberate breaking changes from the legacy 6-tool API**:

1. **10 tools instead of 6**: adds `get_scenario`, `clone_scenario`, `list_transformers`, and `analyze_scenario`.
2. **Atomic validation**: `add_actions` and `set_constraints` reject the entire batch if any entry is invalid (no partial acceptance; malformed JSON is not coerced into `{}`).
3. **Explicit ranges and ratios**: non-degenerate percentage ranges without objectives/decisions raise `AMBIGUOUS_ACTION`; ratio metrics require an explicit `MetricDefinition(aggregation="ratio_of_sums", ...)` instead of summing row ratios.
4. **Versioned IDs and result names**: scenario IDs are `sc_<12-hex>` and published datasets are `whatif_<scenario_id>_r<revision>_<run_id>_result` (including for `quick_impact`). Always read the returned IDs instead of hardcoding `sc_1` or `whatif_quick_*`.
5. **Truthful feasibility**: `simulate` preserves infeasible `result_df` with `feasible=False`; `optimize` returns `result_df=None` when no feasible candidate exists; `algorithm="genetic"` is deprecated in favor of `"exhaustive"`.
6. **No separate legacy cache**: `WhatIfTool.scenarios_cache` is now a read-only view of the solved scenarios the toolkit retains for the current scope, so it follows `RetentionPolicy` (quotas, TTL, `cleanup()`) instead of growing for the life of the process. Writing to the returned dict has no effect.

## Usage Examples

### 1. Aggregate Payroll Hiring, Infeasible Budget, and Chained Ratios

Demonstrates `increment` on team aggregates (`10 -> 12` headcount, `30,000 -> 36,000` payroll, Team B unchanged), an infeasible budget check (`56,000 > 55,000` preserving the hypothetical result with `feasible=False`), and explicit `ratio_of_sums` margin aggregation (`0.18`):

```python
import pandas as pd
from parrot_tools.whatif import WhatIfDSL
from parrot_tools.whatif_models import (
    MetricDefinition,
    RowFilter,
    ScenarioAction,
    ScenarioDefinition,
)

# Aggregate payroll by team: A has 10 employees / 30,000; B has 5 / 20,000 (total 50,000)
teams_df = pd.DataFrame(
    {
        "team": ["A", "B"],
        "headcount": [10, 5],
        "payroll": [30_000.0, 20_000.0],
        "revenue": [100_000.0, 60_000.0],
    }
)

definition = ScenarioDefinition(
    entity_key=["team"],
    granularity="team_monthly",
    mode="simulate",
    metrics=[
        MetricDefinition(name="loaded_cost", formula="payroll * 1.30", aggregation="sum", currency="USD"),
        MetricDefinition(name="profit", formula="revenue - loaded_cost", aggregation="sum", currency="USD"),
        MetricDefinition(
            name="profit_margin",
            aggregation="ratio_of_sums",
            numerator="profit",
            denominator="revenue",
        ),
    ],
    actions=[
        ScenarioAction(
            id="hire_team_a_headcount",
            operation="increment",
            where=[RowFilter(column="team", operator="eq", value="A")],
            column="headcount",
            value=2,
            scope="per_row",
        ),
        ScenarioAction(
            id="hire_team_a_payroll",
            operation="increment",
            where=[RowFilter(column="team", operator="eq", value="A")],
            column="payroll",
            value=6_000.0,
            scope="per_row",
        ),
    ],
)

dsl = WhatIfDSL(teams_df, name="hire_two_team_a", definition=definition)
dsl.constrain_max("payroll", 55_000.0)
result = dsl.solve(mode="simulate")

# Team A is 12 / 36,000; Team B stays 5 / 20,000; total payroll is 56,000
assert result.result_df.loc[result.result_df["team"] == "A", "headcount"].item() == 12.0
assert result.result_df.loc[result.result_df["team"] == "A", "payroll"].item() == 36_000.0
assert result.result_df.loc[result.result_df["team"] == "B", "payroll"].item() == 20_000.0

# Hypothetical result is preserved even though the 55,000 payroll cap is violated
summary = result.summary_cache
assert summary.feasible is False
assert summary.metrics["payroll"].value == 56_000.0
assert summary.metrics["loaded_cost"].change == 7_800.0  # 6,000 * 1.30
assert summary.constraints[0].status == "violated"

# Baseline DataFrame is untouched
assert teams_df["payroll"].sum() == 50_000.0
```

Explicit `ratio_of_sums` prevents summing row margins (for revenues `[900, 100]` and profits `[90, 90]`, row margins are `0.10` and `0.90`, whereas aggregate margin is `180 / 1000 = 0.18`):

```python
import pandas as pd
from parrot_tools.whatif import MetricsCalculator
from parrot_tools.whatif_models import MetricDefinition

df = pd.DataFrame({"revenue": [900.0, 100.0], "profit": [90.0, 90.0]})
calc = MetricsCalculator()
calc.register_definition(
    MetricDefinition(
        name="margin",
        aggregation="ratio_of_sums",
        numerator="profit",
        denominator="revenue",
    )
)
assert abs(calc.aggregate(df, "margin") - 0.18) < 1e-12
```

### 2. Employee-Level Row Insertion (`insert_rows`)

Adds two distinct employee entities with different salaries (`2,500` and `3,500`) to a 10-employee team at `3,000` each (`12` unique keys, `36,000` payroll, original employees unchanged):

```python
import pandas as pd
from parrot_tools.whatif import WhatIfDSL
from parrot_tools.whatif_models import ScenarioAction, ScenarioDefinition

employees_df = pd.DataFrame(
    {
        "employee_id": [f"emp_{i}" for i in range(10)],
        "team": ["A"] * 10,
        "salary": [3_000.0] * 10,
    }
)

definition = ScenarioDefinition(
    entity_key=["employee_id"],
    granularity="employee_monthly",
    mode="simulate",
    actions=[
        ScenarioAction(
            id="insert_two_hires",
            operation="insert_rows",
            rows=[
                {"employee_id": "new_1", "team": "A", "salary": 2_500.0},
                {"employee_id": "new_2", "team": "A", "salary": 3_500.0},
            ],
        )
    ],
)

result = WhatIfDSL(employees_df, name="hire_two_rows", definition=definition).solve(mode="simulate")
assert len(result.result_df) == 12
assert result.result_df["employee_id"].nunique() == 12
assert result.result_df["salary"].sum() == 36_000.0
assert len(employees_df) == 10
```

### 3. Bounded Integer Decision Search (`n = 2` Optimum)

Links both headcount and payroll increments to one integer `DecisionVariable` `n in [0, 5]` (base payroll `30,000`, cost `3,000` per hire, budget cap `37,000`). Exhaustive search evaluates every candidate including `n = 0` and proves `optimal=True` at `n = 2` (`payroll = 36,000`, since `n = 3` yields `39,000 > 37,000`):

```python
import pandas as pd
from parrot_tools.whatif import WhatIfDSL
from parrot_tools.whatif_models import (
    DecisionVariable,
    RowFilter,
    ScenarioAction,
    ScenarioDefinition,
)

team_a_df = pd.DataFrame({"team": ["A"], "headcount": [10], "payroll": [30_000.0]})

definition = ScenarioDefinition(
    entity_key=["team"],
    mode="optimize",
    actions=[
        ScenarioAction(
            id="add_headcount",
            operation="increment",
            where=[RowFilter(column="team", operator="eq", value="A")],
            column="headcount",
            value=0,
            scope="per_row",
        ),
        ScenarioAction(
            id="add_payroll",
            operation="increment",
            where=[RowFilter(column="team", operator="eq", value="A")],
            column="payroll",
            value=0.0,
            scope="per_row",
        ),
    ],
    decisions=[
        DecisionVariable(
            id="hires",
            domain="integer",
            lower=0,
            upper=5,
            step=1,
            bindings=[
                {"action_id": "add_headcount", "coefficient": 1.0},
                {"action_id": "add_payroll", "coefficient": 3_000.0},
            ],
        )
    ],
)

dsl = WhatIfDSL(team_a_df, name="max_integer_hires", definition=definition)
dsl.maximize("headcount", weight=1.0)
dsl.constrain_max("payroll", 37_000.0)
result = dsl.solve(algorithm="exhaustive", mode="optimize")

assert result.summary_cache.optimal is True
assert result.summary_cache.search_complete is True
assert result.decision_values["hires"] == 2
assert result.summary_cache.metrics["payroll"].value == 36_000.0
```

### 4. Monthly Calendar Projection (`17,400` Horizon Delta & Stock vs Flow)

Two employees start on `2027-04-16` at `3,000/month` (`recurring`) with `1,200` onboarding (`one_time`) each over `[2027-04-01, 2027-07-01)`:

- **April** (15 active days out of 30): `+3,000` recurring + `+2,400` one-time = `+5,400`
- **May**: `+6,000` recurring
- **June**: `+6,000` recurring
- **Horizon total flow delta**: `17,400`; **closing headcount stock delta**: `+2` (not `+6`).

```python
from datetime import date
import pandas as pd
from parrot_tools.whatif import WhatIfDSL
from parrot_tools.whatif_models import (
    MetricDefinition,
    ScenarioAction,
    ScenarioDefinition,
    TemporalConfig,
)
from parrot_tools.whatif_temporal import project_scenario

base = pd.DataFrame(
    {
        "employee_id": ["emp_0"],
        "effective_from": [date(2027, 1, 1)],
        "effective_to": [None],
        "payroll": [3_000.0],
        "onboarding": [0.0],
        "headcount": [1.0],
    }
)

temporal = TemporalConfig(
    start=date(2027, 4, 1),
    end=date(2027, 7, 1),
    entity_key=["employee_id"],
    effective_from="effective_from",
    effective_to="effective_to",
    column_kinds={"payroll": "recurring", "onboarding": "one_time", "headcount": "stock"},
)

metrics = [
    MetricDefinition(name="payroll", horizon_aggregation="sum"),
    MetricDefinition(name="onboarding", horizon_aggregation="sum"),
    MetricDefinition(name="headcount", horizon_aggregation="last"),
]

definition = ScenarioDefinition(
    entity_key=["employee_id"],
    mode="simulate",
    temporal=temporal,
    actions=[
        ScenarioAction(
            id="hire_mid_april",
            operation="insert_rows",
            rows=[
                {
                    "employee_id": "new_1",
                    "effective_from": "2027-04-16",
                    "effective_to": None,
                    "payroll": 3_000.0,
                    "onboarding": 1_200.0,
                    "headcount": 1.0,
                },
                {
                    "employee_id": "new_2",
                    "effective_from": "2027-04-16",
                    "effective_to": None,
                    "payroll": 3_000.0,
                    "onboarding": 1_200.0,
                    "headcount": 1.0,
                },
            ],
        )
    ],
)

dsl = WhatIfDSL(base, name="q2_hiring", definition=definition)
dsl.constrain_max("payroll", 10_000.0, scope="per_period")
result = dsl.solve(mode="simulate")

# Direct projection_df reconciliation
by_period = result.projection_df.groupby("period_start", sort=True).sum(numeric_only=True)
assert by_period["payroll_delta"].tolist() == [3_000.0, 6_000.0, 6_000.0]
assert by_period["onboarding_delta"].tolist() == [2_400.0, 0.0, 0.0]
assert float(by_period["payroll_delta"].sum() + by_period["onboarding_delta"].sum()) == 17_400.0
assert result.summary_cache.metrics["headcount"].change == 2.0  # closing stock, never summed across months
assert result.summary_cache.feasible is True

# project_scenario can also be invoked standalone on any (base_df, result_df) pair
standalone = project_scenario(result.base_df, result.result_df, temporal, metrics)
assert len(standalone) == 9  # 3 entities x 3 monthly periods
```

### 5. Complete Curated Python Transform Recipe

> **Important**: `payroll.add_employees` below is an **application-defined host transform**, not a built-in transform shipped by AI-Parrot. By default (`allowed_transformers_provider=None`), zero transforms are enabled. Curated transforms are **trusted code deployed by the host** — the `spawn` worker bounds runtime and cleanup and is **not** a security sandbox for untrusted code.

#### Step A: Define the host module (spawn-importable)

Place the Pydantic parameter model, pure transform function, real A2UI `TransformerRegistry.register(...)` call, and zero-argument catalog factory at **module top level** (never inside `__main__`, a lambda, or a closure):

```python
# my_app/whatif_transforms.py  (must be importable by a spawned Python process)
from __future__ import annotations

import hashlib
import inspect
from typing import Any, Mapping

import pandas as pd
from pydantic import BaseModel, ConfigDict

from parrot.outputs.a2ui.recipes.transformers import TransformerRegistry
from parrot_tools.whatif import CuratedTransformRegistration
from parrot_tools.whatif_models import TransformParameterDomain


class AddEmployeesParams(BaseModel):
    """Strict host-validated parameters (extra keys forbidden)."""

    model_config = ConfigDict(extra="forbid")

    count: int
    monthly_salary: float


def add_employees_v1(inputs: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """Append ``count`` employees on team A at ``monthly_salary``."""
    frame = inputs["payroll"].copy()
    count = params["count"]
    if count == 0:
        return {"result": frame}
    added = pd.DataFrame(
        {
            "employee_id": [f"new_{i}" for i in range(count)],
            "team": ["A"] * count,
            "salary": [float(params["monthly_salary"])] * count,
        }
    )
    return {"result": pd.concat([frame, added], ignore_index=True)}


# In production, compute code_digest from your deployed artifact / release manifest.
V1_DIGEST = hashlib.sha256(inspect.getsource(add_employees_v1).encode("utf-8")).hexdigest()


def build_payroll_catalog() -> Mapping[str, CuratedTransformRegistration]:
    """Zero-argument module-level factory rebuilt inside every spawned worker."""
    registry = TransformerRegistry()  # dedicated registry without A2UI builtins
    registered = registry.register(
        "payroll.add_employees",
        add_employees_v1,
        requires_columns={"payroll": ["employee_id", "team", "salary"]},
        description="Append synthetic employees to the payroll snapshot.",
        params_schema=AddEmployeesParams.model_json_schema(),
    )
    return {
        "payroll.add_employees": CuratedTransformRegistration(
            registered=registered,
            version="1",
            code_digest=V1_DIGEST,
            params_model=AddEmployeesParams,
            writes_columns=frozenset(),
            output_dtypes={},
            changes_rows=True,
            optimizable_params={
                "count": TransformParameterDomain(domain="integer", lower=0, upper=5, step=1),
                "monthly_salary": TransformParameterDomain(domain="real", lower=0.0, upper=20_000.0, step=1.0),
            },
        )
    }
```

#### Step B: Wire contextual allowlist, discover, simulate, optimize with bindings, and analyze

```python
import pandas as pd
from parrot.tools.dataset_manager import DatasetManager
from parrot_tools.whatif_models import (
    DecisionVariable,
    ExecutionLimits,
    PythonTransformRef,
    ScenarioAction,
    ScenarioDefinition,
    TransformParameterBinding,
)
from parrot_tools.whatif_toolkit import WhatIfToolkit
from my_app.whatif_transforms import build_payroll_catalog

payroll_df = pd.DataFrame(
    {
        "employee_id": [f"emp_{i}" for i in range(10)],
        "team": ["A"] * 10,
        "salary": [3_000.0] * 10,
    }
)
dm = DatasetManager()
dm.add_dataframe("payroll", payroll_df, description="Team A employees")

# Host-controlled per-scope allowlist (returning frozenset() revokes access)
granted: set[str] = {"payroll.add_employees"}
toolkit = WhatIfToolkit(
    dataset_manager=dm,
    transform_catalog_factory=build_payroll_catalog,
    allowed_transformers_provider=lambda: frozenset(granted),
    execution_limits=ExecutionLimits(timeout_s=30.0),
)

try:
    # 1. Discover only authorized transforms (no code, paths, or callables)
    catalog_view = await toolkit.list_transformers()
    assert [entry["name"] for entry in catalog_view] == ["payroll.add_employees"]
    assert catalog_view[0]["version"] == "1"

    # 2. Fixed simulation: hire 2 employees at 3,000 -> 12 employees / 36,000 payroll
    created = await toolkit.describe_scenario(
        "payroll",
        "Curated hire two",
        definition=ScenarioDefinition(
            entity_key=["employee_id"],
            actions=[
                ScenarioAction(
                    id="hire",
                    operation="python_transform",
                    python=PythonTransformRef(
                        transformer="payroll.add_employees",
                        version="1",
                        input_alias="payroll",
                        output="result",
                        params={"count": 2, "monthly_salary": 3_000.0},
                    ),
                )
            ],
        ),
        output_format="structured",
    )
    sid = created["scenario_id"]
    sim = await toolkit.simulate(sid, mode="simulate", expected_revision=1, output_format="structured")
    assert sim["status"] == "ok"
    assert sim["summary"]["metrics"]["salary"]["value"] == 36_000.0
    assert sim["summary"]["transforms"][0]["code_digest"] == catalog_view[0]["code_digest"]

    # Published dataset matches the summary and baseline is untouched
    published = dm.get_active_dataframes()[sim["result_dataset"]]
    assert len(published) == 12
    assert len(payroll_df) == 10

    # 3. Curated parameter binding in optimization: maximize count under 37,000 -> n=2
    opt_created = await toolkit.describe_scenario(
        "payroll",
        "Optimize curated hires",
        definition=ScenarioDefinition(
            entity_key=["employee_id"],
            mode="optimize",
            actions=[
                ScenarioAction(
                    id="hire",
                    operation="python_transform",
                    python=PythonTransformRef(
                        transformer="payroll.add_employees",
                        version="1",
                        input_alias="payroll",
                        output="result",
                        params={"count": 0, "monthly_salary": 3_000.0},
                    ),
                )
            ],
            decisions=[
                DecisionVariable(
                    id="n_hires",
                    domain="integer",
                    lower=0,
                    upper=5,
                    step=1,
                    transform_bindings=[
                        TransformParameterBinding(
                            variable_id="n_hires",
                            action_id="hire",
                            parameter="count",
                            offset=0.0,
                            coefficient=1.0,
                        )
                    ],
                )
            ],
        ),
        output_format="structured",
    )
    opt_sid = opt_created["scenario_id"]
    await toolkit.set_constraints(
        opt_sid,
        objectives=[{"type": "maximize", "metric": "salary", "weight": 1.0}],
        constraints=[{"type": "max_value", "metric": "salary", "value": 37_000.0}],
        output_format="structured",
    )
    opt = await toolkit.simulate(opt_sid, algorithm="exhaustive", mode="optimize", output_format="structured")
    assert opt["summary"]["optimal"] is True
    assert opt["summary"]["assumptions"]["decision.n_hires"] == 2
    assert opt["summary"]["metrics"]["salary"]["value"] == 36_000.0

    # 4. Seeded Monte Carlo over curated params (source="base" replays once per sample)
    mc = await toolkit.analyze_scenario(
        sid,
        "monte_carlo",
        {
            "target_metrics": ["salary"],
            "variables": [
                {
                    "variable_id": "salary_sample",
                    "distribution": "uniform",
                    "sampling_mode": "value",
                    "params": {"min": 3_500.0, "max": 3_500.0},
                }
            ],
            "parameter_bindings": [
                {"variable_id": "salary_sample", "action_id": "hire", "parameter": "monthly_salary"}
            ],
            "n_simulations": 8,
            "confidence_levels": [0.5],
            "seed": 7,
        },
        source="base",
        output_format="structured",
    )
    assert mc["result"]["samples"]["salary"] == [37_000.0] * 8  # 30,000 + 2 * 3,500

    # source="result" forbids parameter_bindings so hires cannot compound
    bad = await toolkit.analyze_scenario(
        sid,
        "monte_carlo",
        {
            "target_metrics": ["salary"],
            "variables": [
                {
                    "variable_id": "salary_sample",
                    "distribution": "uniform",
                    "sampling_mode": "value",
                    "params": {"min": 3_500.0, "max": 3_500.0},
                }
            ],
            "parameter_bindings": [
                {"variable_id": "salary_sample", "action_id": "hire", "parameter": "monthly_salary"}
            ],
            "n_simulations": 8,
            "seed": 7,
        },
        source="result",
        output_format="structured",
    )
    assert bad["status"] == "error"
    assert bad["error"]["code"] == "UNSUPPORTED_PARAMETER"
finally:
    await toolkit._close()
```

#### Step C: Version upgrades, digest drift, and atomic failure

- **Digest drift under the same version**: if a deployment changes `code_digest` while keeping `version="1"`, `simulate()` rejects with `TRANSFORM_VERSION_MISMATCH` and invalidates the current solution (no silent re-execution under the new digest). Historical runs remain readable via `await toolkit.get_scenario(scenario_id, revision=1)` without re-running code.
- **Explicit upgrade to `"2"`**: when the catalog publishes `version="2"`, update the action via `add_actions(..., expected_revision=...)` reusing the same canonical `id="hire"` with `version="2"`. Retired versions never fall back to another version.
- **Atomic failure**: if a curated function mutates its `inputs["payroll"]` copy and raises, or returns a DataFrame exceeding `max_rows` / `max_input_bytes`, the batch fails with `TRANSFORM_FAILED` or `RESOURCE_LIMIT` (never `head()` truncation), leaving the baseline, prior history, and catalog intact.

### 6. Seeded Sensitivity, Monte Carlo, and Threshold Analysis

```python
import pandas as pd
from parrot.tools.dataset_manager import DatasetManager
from parrot_tools.whatif_models import ScenarioAction, ScenarioDefinition
from parrot_tools.whatif_toolkit import WhatIfToolkit

df = pd.DataFrame({"team": ["A"], "payroll": [30_000.0], "revenue": [100_000.0]})
dm = DatasetManager()
dm.add_dataframe("finance", df)
toolkit = WhatIfToolkit(dataset_manager=dm)

try:
    created = await toolkit.describe_scenario(
        "finance",
        "Baseline + 6,000 payroll",
        definition=ScenarioDefinition(
            entity_key=["team"],
            actions=[
                ScenarioAction(
                    id="bump",
                    operation="increment",
                    column="payroll",
                    value=6_000.0,
                    scope="per_row",
                )
            ],
        ),
        output_format="structured",
    )
    sid = created["scenario_id"]
    await toolkit.simulate(sid, mode="simulate", output_format="structured")

    # Reproducible Monte Carlo on the solved result (identical seed -> identical samples)
    params = {
        "target_metrics": ["payroll"],
        "variables": [
            {"column": "payroll", "distribution": "uniform", "params": {"min_pct": -10, "max_pct": 10}}
        ],
        "n_simulations": 64,
        "confidence_levels": [0.05, 0.50, 0.95],
        "seed": 42,
    }
    run_a = await toolkit.analyze_scenario(sid, "monte_carlo", params, source="result", output_format="structured")
    run_b = await toolkit.analyze_scenario(sid, "monte_carlo", params, source="result", output_format="structured")
    assert run_a["result"]["samples"] == run_b["result"]["samples"]

    # Explicit sensitivity tornado ranking (works even on zero-baseline columns with variation_mode="absolute")
    sens = await toolkit.analyze_scenario(
        sid,
        "sensitivity",
        {"target_metric": "payroll", "variations": {"payroll": [-2_000.0, 2_000.0]}, "variation_mode": "absolute"},
        source="result",
        output_format="structured",
    )
    assert sens["result"]["ranking"][0]["low_impact"] == -2_000.0
    assert sens["result"]["ranking"][0]["high_impact"] == 2_000.0

    # Threshold analysis: integer domain uses exact enumeration (never rounds a continuous root)
    thresh = await toolkit.analyze_scenario(
        sid,
        "threshold",
        {
            "variable": "payroll",
            "target_metric": "payroll",
            "target_value": 40_000.0,
            "domain": {"type": "real", "lower": 30_000.0, "upper": 50_000.0, "step": 1.0},
        },
        source="result",
        output_format="structured",
    )
    assert thresh["result"]["found"] is True
    assert abs(thresh["result"]["threshold"] - 40_000.0) < 1e-6
finally:
    await toolkit._close()
```

**Choosing `source`** — the two sources answer different questions. Take a 30,000 payroll, a scenario that hires two people at 3,000 each, and a +10% variation of the `salary` column:

| `source` | What runs per sample | Payroll |
|---|---|---|
| `"result"` (default) | The solved 36,000 frame is varied; no action is applied again. | 39,600 |
| `"base"` | The 30,000 input is varied first, then the declared actions run once. | 39,000 |

With `source="base"`:

- Canonical and legacy actions both run. A legacy percentage *range* (`min_pct != max_pct`) has no single value to apply and fails with `AMBIGUOUS_ACTION`; use `source="result"` on the solved scenario instead.
- Actions run with their declared parameters. Only a variable that is sampled or varied through `parameter_bindings` replaces one of them.
- Sensitivity `base_value` is the unvaried *scenario* (36,000 above), so an impact never includes the effect of the actions themselves.

### 7. Wiring into `PandasAgent`

```python
from parrot.bots.data import PandasAgent
from parrot.clients.factory import LLMFactory
from parrot_tools.whatif_toolkit import integrate_whatif_toolkit

agent = PandasAgent(
    llm=LLMFactory.create(llm="anthropic", model="claude-sonnet-4-5"),
    name="FinOpsAnalyst",
    df={"payroll": payroll_df},
    enable_scenarios=True,  # wires the 10-tool WhatIfToolkit with default-deny transforms
)

# Optional: attach a host curated transform catalog before any scenarios are created
integrate_whatif_toolkit(
    agent,
    transform_catalog_factory=build_payroll_catalog,
    allowed_transformers_provider=lambda: frozenset({"payroll.add_employees"}),
)
await agent.configure()
```

Verify the implementation locally (use `PYTHONPATH` inside git worktrees so the shared venv imports the worktree packages):

```bash
PYTHONPATH=packages/ai-parrot-tools/src:packages/ai-parrot/src pytest \
    packages/ai-parrot-tools/tests/test_whatif_contracts.py \
    packages/ai-parrot-tools/tests/test_whatif_metrics.py \
    packages/ai-parrot-tools/tests/test_whatif_operations.py \
    packages/ai-parrot-tools/tests/test_whatif_curated.py \
    packages/ai-parrot-tools/tests/test_whatif_solver.py \
    packages/ai-parrot-tools/tests/test_whatif_lifecycle.py \
    packages/ai-parrot-tools/tests/test_whatif_runtime.py \
    packages/ai-parrot-tools/tests/test_whatif_temporal.py \
    packages/ai-parrot-tools/tests/test_whatif_statistics.py \
    -q

# Deterministic E2E smoke script (no LLM credentials required)
PYTHONPATH=packages/ai-parrot-tools/src:packages/ai-parrot/src python examples/data/whatif_scenario_e2e.py
```

## Gotchas

- **Undefined numeric values never silently pass**: `pct_change` on a zero baseline with non-zero change returns `None` (`reason="ZERO_BASELINE"`). Division by zero in `ratio_of_sums` or all-null `skip` aggregations returns `None` (`UNDEFINED_METRIC`). `NaN` and `Inf` are never emitted in JSON, and any constraint over an undefined metric evaluates to `status="undefined"` (infeasible).
- **Composition requires `compose=True`**: two actions writing the same column — or two row-mutating actions (`insert_rows`, `remove_rows`, or a `python_transform` with `changes_rows=True`) — raise `INVALID_ACTION` unless all conflicting actions explicitly declare `compose=True`. Curated transforms conservatively reserve their entire `writes_columns` set across all rows.
- **Revisions, CAS, and comparisons**: any edit via `add_actions` or `set_constraints` increments `definition_revision` and clears the current solution while keeping historical runs readable via `get_scenario(id, revision=...)`. Pass `expected_revision` to guard against concurrent edits (`STALE_REVISION`). `compare_scenarios` requires all scenarios to be solved at their current revision on the same base fingerprint, unit/granularity metadata, temporal horizon, and metric definitions.
- **Resource limits never truncate**: exceeding `ExecutionLimits.max_rows`, `max_input_bytes`, `max_evaluations`, `queue_size`, or `RetentionPolicy` quotas raises `RESOURCE_LIMIT` or `SEARCH_SPACE_LIMIT` — never silent `head()` truncation or algorithm fallback. Always call `await toolkit._close()` (or close the owning agent) on shutdown so active `spawn` workers and owned datasets are reaped cleanly.
- **Spawn factory rules**: `transform_catalog_factory` is re-imported by name inside every `spawn` child process. Lambdas, local closures, and functions defined in `__main__` are rejected at toolkit/runtime construction with `INVALID_TRANSFORM_CONFIG`.
- **Known shortcuts in this release**:
  - Scenario state and revision history live in memory only (bounded by `RetentionPolicy` quotas and TTL); state does not persist across process restarts.
  - Temporal projection supports monthly civil calendars with actual days only (`frequency="MS"`, max 120 months); it is accounting projection of declared events, not a legal payroll or forecasting engine.
  - Monte Carlo random variables are sampled independently (no correlated joint distributions).
  - Each `python_transform` consumes one input DataFrame (`input_alias`) and returns one selected DataFrame (`output`), with no extra dataset lookups or I/O.
- **Trust boundary**: the AST formula engine eliminates Python `eval` for derived metrics, and `ScenarioRuntime` isolates CPU execution in `spawn` processes for timeouts and cleanup. However, **processes are not a security sandbox for untrusted code**: curated transforms remain host-deployed, code-reviewed trusted Python functions, and end-user payloads can never supply source code, module paths, callables, or digests.

## Related

- [DatasetManager design](datasetmanager_design.md) — catalog and session dataset lifecycle used for snapshots and published results.
- [PandasAgent capabilities](../bots/pandas-agent-capabilities.md) — host agent integrating `WhatIfToolkit` via `enable_scenarios=True`.
- [Tools and toolkits](tools-and-toolkits.md) — `AbstractTool`, `AbstractToolkit`, and tool registration conventions.
- [WhatIf engine (`whatif.py`)](https://github.com/phenobarbital/ai-parrot/blob/09492a48ea5ffa4c36a57929abad3a1abc9e5598/packages/ai-parrot-tools/src/parrot_tools/whatif.py) — `WhatIfDSL`, `MetricsCalculator`, `ScenarioOptimizer`, `CuratedTransformRegistration`, and `WhatIfTool`.
- [WhatIf toolkit (`whatif_toolkit.py`)](https://github.com/phenobarbital/ai-parrot/blob/09492a48ea5ffa4c36a57929abad3a1abc9e5598/packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py) — 10-tool async toolkit, scopes, revisions, retention, and agent integration.
- [WhatIf contracts (`whatif_models.py`)](https://github.com/phenobarbital/ai-parrot/blob/09492a48ea5ffa4c36a57929abad3a1abc9e5598/packages/ai-parrot-tools/src/parrot_tools/whatif_models.py) — canonical Pydantic v2 models.
- [WhatIf CPU runtime (`whatif_runtime.py`)](https://github.com/phenobarbital/ai-parrot/blob/09492a48ea5ffa4c36a57929abad3a1abc9e5598/packages/ai-parrot-tools/src/parrot_tools/whatif_runtime.py) — bounded `spawn` worker execution and analysis dispatch.
- [WhatIf temporal projection (`whatif_temporal.py`)](https://github.com/phenobarbital/ai-parrot/blob/09492a48ea5ffa4c36a57929abad3a1abc9e5598/packages/ai-parrot-tools/src/parrot_tools/whatif_temporal.py) — monthly civil-calendar projection.
- [A2UI transformer registry (`transformers.py`)](https://github.com/phenobarbital/ai-parrot/blob/09492a48ea5ffa4c36a57929abad3a1abc9e5598/packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py) — reused `TransformerRegistry` and `RegisteredTransformer`.
- [End-to-end verification script (`whatif_scenario_e2e.py`)](https://github.com/phenobarbital/ai-parrot/blob/09492a48ea5ffa4c36a57929abad3a1abc9e5598/examples/data/whatif_scenario_e2e.py) — deterministic and live-LLM smoke verification.
- [Feature specification (`whatif-scenario-evolution.spec.md`)](https://github.com/phenobarbital/ai-parrot/blob/09492a48ea5ffa4c36a57929abad3a1abc9e5598/sdd/specs/whatif-scenario-evolution.spec.md) — normative FEAT-1021 contracts and acceptance matrix.
