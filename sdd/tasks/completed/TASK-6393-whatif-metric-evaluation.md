# TASK-6393: Consistent metrics, restricted formulas and aggregation

**Feature**: FEAT-1021 — What-If Scenario Evolution — P0/P1/P2/P3
**Spec**: `sdd/specs/whatif-scenario-evolution.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (3–4h)
**Depends-on**: TASK-6392
**Assigned-to**: unassigned

## Context

Implement spec revision 0.2, module M2: Métricas coherentes P0/P1. Contract verified at `5620fd6bb24646aa1f5b361b51d585c18a98f334`.
These are implementation instructions, not completed feature validation. All normative spec constraints remain binding.

## Scope

**Ladder**: R7 · reuses `MetricsCalculator` — `whatif.py:242`; ast/graphlib; N2 · est. 220 LOC
Module row: serves G0/G1, AC03/AC04; new work: Validación de expresiones, DAG y agregación.

Extend MetricsCalculator and ScenarioResult only. Consume MetricDefinition/MetricDelta/ScenarioSummary from M1; retain register_metric/get_base_value compatibility.

**NOT in scope**: files outside the table, undeclared public APIs/dependencies, external service writes, or changes to A2UI itself.

**Parallelism**: `parallel: true`. Consumes MetricDefinition/MetricDelta/ScenarioSummary from TASK-6392; serializes the shared whatif.py writer.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/whatif.py` | MODIFY | MetricsCalculator and cached ScenarioResult evaluation |
| `packages/ai-parrot-tools/tests/test_whatif_metrics.py` | CREATE | Behavioral tests and independent oracles |

## Codebase Contract (Anti-Hallucination)

Verified current signatures/anchors at `5620fd6bb24646aa1f5b361b51d585c18a98f334`. Planned imports are explicitly labeled; do not claim them present before their owning task lands.

### Verified Imports

```python
import pandas as pd  # existing dependency or Python stdlib; spec §7
from parrot_tools.whatif_models import MetricDefinition  # planned contract: TASK-6392 creates packages/ai-parrot-tools/src/parrot_tools/whatif_models.py; verify after prerequisites
from __future__ import annotations  # existing dependency or Python stdlib; spec §7
import pytest  # existing dependency or Python stdlib; spec §7
from parrot_tools.whatif import MetricsCalculator  # verified source: packages/ai-parrot-tools/src/parrot_tools/whatif.py
```

### Existing Signatures to Use

- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#MetricsCalculator` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:242`
  `class MetricsCalculator:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#MetricsCalculator.register_metric` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:249`
  `def MetricsCalculator.register_metric(self, name: str, formula: str, description: str=''):`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#MetricsCalculator.calculate` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:254`
  `def MetricsCalculator.calculate(self, df: pd.DataFrame, metric_name: str) -> pd.Series:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#MetricsCalculator.add_to_dataframe` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:277`
  `def MetricsCalculator.add_to_dataframe(self, df: pd.DataFrame) -> pd.DataFrame:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#MetricsCalculator.get_base_value` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:284`
  `def MetricsCalculator.get_base_value(self, df: pd.DataFrame, metric_name: str) -> float:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioResult` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:113`
  `class ScenarioResult:`
  Existing fields: `scenario_name: str`; `base_df: pd.DataFrame`; `result_df: pd.DataFrame`; `actions: List[Action]`; `optimizer: 'ScenarioOptimizer'`; `calculator: 'MetricsCalculator'`.
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioResult.compare` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:122`
  `def ScenarioResult.compare(self) -> Dict:`

### Does NOT Exist

- No restricted AST/DAG evaluator exists in WhatIf; calculate currently uses eval.
- register_definition and aggregate are planned interfaces, not existing methods.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/whatif.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/test_whatif_metrics.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#MetricsCalculator",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#MetricsCalculator.register_metric",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#MetricsCalculator.calculate",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#MetricsCalculator.add_to_dataframe",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#MetricsCalculator.get_base_value",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioResult",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioResult.compare"
  ]
}
```

## Implementation Notes

Use Pydantic v2, strict annotations/docstrings, black (120 columns), and repository Ruff rules. Keep helpers private or excluded from LLM tools. Complete every blueprint gap before delivery; no unfinished placeholders in product or test files.
All new code stays within existing dependencies (§7); no manifest/lock changes. Log technical failures without data rows, code or host paths in user-facing errors.

### Contract: Metrics and formulas — normative

- Materializar las métricas derivadas en orden topológico sobre el dataframe ya modificado; reemplazar columnas derivadas preexistentes. Informe, restricciones, objetivos, estadísticas y dataset publicado usan esa misma evaluación.
- Agregaciones explícitas: `sum`, `mean`, `weighted_mean`, `ratio_of_sums`, `count`, `nunique`, `last`. `ratio_of_sums` identifica numerador y denominador; `weighted_mean` identifica pesos. No sumar ratios, identificadores ni headcount a través de periodos por inferencia de nombre.
- Las columnas numéricas aditivas de llamadas antiguas conservan `sum`; las métricas con división requieren agregación explícita si se reportan, optimizan o restringen. Las fórmulas `<affected>_per_<base>` pueden actuar como auxiliares no reportadas. El mensaje de validación explica cómo declarar su agregación.
- `pct_change = (scenario - baseline) / abs(baseline) * 100`; base cero y cambio cero → 0; base cero y cambio distinto de cero → `None` con `ZERO_BASELINE`. Un límite porcentual sobre ese cambio no se cumple automáticamente: estado `undefined`, tratado como no factible. Un ratio con denominador cero tiene la misma política. No emitir NaN/Inf en JSON ni asumir que son cero.
- Política predeterminada de nulos: `error` para columnas usadas en acciones/fórmulas/objetivos/restricciones. Alternativa explícita `skip` solo en agregaciones, reportando conteos válidos y omitidos; todos nulos → indefinido. No imputar valores. Duplicados de nombres de columnas y claves de entidad → error. Dtypes deben conservarse salvo conversión declarada; dominio entero rechaza fracciones, sin redondeo oculto.
- Fórmulas: `ast.parse(mode="eval")` y evaluación de nodos permitidos, sin `eval` general. Nombres de columnas, constantes numéricas finitas, `+ - * /`, signos unarios, comparaciones vectoriales y funciones enumeradas `abs`, `minimum`, `maximum`, `where`, `clip`, `sqrt`, `log`, `exp`; aceptar los equivalentes `np.<nombre>` como alias validado exacto. Rechazar otros atributos, subscripts, comprehensions, lambdas, imports y llamadas arbitrarias. Límite 4.096 caracteres, 256 nodos y profundidad 32; dependencias desconocidas o ciclos fallan antes de ejecutar. Las funciones con dominio inválido siguen la política de valores no finitos.
- Metadatos de unidad/moneda y periodo forman parte del contrato de comparación. No realizar conversiones implícitas. Dinero: cálculo sin redondeos intermedios, presentación a precisión declarada y pruebas con tolerancia de 0,01; no convertir errores de factibilidad mayores que esa tolerancia en aprobaciones.

## Implementation Blueprint

Blueprint blocks are starting points only. MODIFY blocks show edits to existing classes/functions, never replacement of unrelated members or duplicate class declarations. Fill remaining behavior from the bounded criteria below.

### Steps (in order)

1. Prepare a dependency DAG from validated metric definitions and evaluate a bounded AST — reject unknown references, cycles and arbitrary Python before evaluation.
2. Materialize derived columns in topological order, replacing stale existing columns in a copy — published data and reported metrics must agree.
3. Implement all declared aggregations, null/zero policies and metadata compatibility — ratios require explicit aggregation rather than sum.
4. Make ScenarioResult.compare consume the cached evaluation while preserving legacy keys — rendering must not perform another calculation.
5. Use the F01/F02/F03/F06/F07 numeric oracles and rejection cases — independent arithmetic detects the failures missed by existing tests.

### `packages/ai-parrot-tools/src/parrot_tools/whatif.py` (MODIFY)

Verified anchor: `class WhatIfDSL:` at `packages/ai-parrot-tools/src/parrot_tools/whatif.py:413`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor: class WhatIfDSL:
# occurrences: 1; verified at packages/ai-parrot-tools/src/parrot_tools/whatif.py:413
import pandas as pd
from parrot_tools.whatif_models import MetricDefinition
# MODIFY verified: packages/ai-parrot-tools/src/parrot_tools/whatif.py:242
class MetricsCalculator:
    """Validate formulas and compute dependency-ordered metrics with declared aggregation."""
    def register_definition(self, definition: MetricDefinition) -> None:
        """Register a validated metric; reject cycles/unknown dependencies when preparing the schema."""
    def add_to_dataframe(self, df: pd.DataFrame) -> pd.DataFrame:
        """Materialize all derived columns in a copy; reject invalid arithmetic and preserve index alignment."""
    def aggregate(self, df: pd.DataFrame, metric_name: str) -> float | None:
        """Aggregate a materialized metric according to its definition; never sum an undeclared ratio."""
    def get_base_value(self, df: pd.DataFrame, metric_name: str) -> float:
        """Legacy entry point over the same evaluator; undefined values raise a coded ValueError."""

# MODIFY verified: packages/ai-parrot-tools/src/parrot_tools/whatif.py:113
class ScenarioResult:
    """Internal result with base_df, result_df, projection_df, actions and a cached ScenarioSummary."""
    def compare(self) -> dict:
        """Return the legacy comparison shape plus status from the cached evaluation, without recalculation."""
```

**Why**: MetricsCalculator and cached ScenarioResult evaluation. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/tests/test_whatif_metrics.py` (CREATE)

```python
"""Behavioral acceptance for metrics; complete bounded cases before delivery."""
from __future__ import annotations
import pandas as pd
import pytest
from parrot_tools.whatif import MetricsCalculator
from parrot_tools.whatif_models import MetricDefinition

def test_materialized_metrics_match_independent_arithmetic() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

def test_ratio_weighted_null_zero_and_dag_contracts() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

def test_formula_allowlist_and_resource_limits() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.
```

**Why**: Behavioral tests and independent oracles. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### FILL IN checklist

- [ ] Prepare a dependency DAG from validated metric definitions and evaluate a bounded AST — reject unknown references, cycles and arbitrary Python before evaluation.
- [ ] Materialize derived columns in topological order, replacing stale existing columns in a copy — published data and reported metrics must agree.
- [ ] Implement all declared aggregations, null/zero policies and metadata compatibility — ratios require explicit aggregation rather than sum.
- [ ] Make ScenarioResult.compare consume the cached evaluation while preserving legacy keys — rendering must not perform another calculation.
- [ ] Use the F01/F02/F03/F06/F07 numeric oracles and rejection cases — independent arithmetic detects the failures missed by existing tests.
- [ ] Re-verify edited anchors after dependencies, preserve prior implementations and remove every blueprint placeholder.
- [ ] Run the declared task validations and Black/Ruff for changed Python files; retain evidence in artifacts/logs/FEAT-1021/.

## Acceptance Criteria

- [ ] **AC03 (task-owned portion):** DAG, métricas y dataframe materializado coinciden; cadena coste/beneficio funciona y ciclo falla (F01/F02).
- [ ] **AC04 (task-owned portion):** ratio global 0,18 del fixture, pesos/nulos/unidades correctos, base cero y denominador cero nunca pasan silenciosamente (F03/F06/F07).
- [ ] **AC18 (task-owned portion):** no se añaden archivos públicos, símbolos ni dependencias fuera del contrato de §3/§6/§7; los cuatro bloques P0–P3 están entregados.
- [ ] All assigned test cases pass with independent assertions; no mandatory acceptance is skipped, xfailed or satisfied by a mocked solver.
- [ ] Black/Ruff pass for changed Python files; no undeclared public files, symbols or dependencies.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/test_whatif_metrics.py -q --timeout=45`

## Test Specification

| Assigned behavior | Module | Independent oracle / contract |
|---|---|---|
| `test_whatif_metrics.py`: columna derivada existente/nueva | M2 | F01; beneficio 50.000 → 45.000 en informe y dataframe tras payroll +10% |
| `test_whatif_metrics.py`: DAG, referencia y ciclo | M2 | F02; coste cargado 65.000, beneficio 35.000; ciclo/referencia ausente falla antes de mutar |
| `test_whatif_metrics.py`: ratios, ponderación, cero/nulos | M2 | F03/F06/F07; ingresos [900,100], beneficio [90,90] → margen 0,18; indefinidos no pasan restricciones |
| `test_whatif_metrics.py`: fórmulas rechazadas y límites AST | M2 | Atributos/calls arbitrarios y expresiones sobredimensionadas rechazados; operaciones permitidas vectorizadas |

## Agent Instructions

1. Implement in the FEAT-1021 feature worktree, provisioned by sdd-start; never on dev. Read `sdd/specs/whatif-scenario-evolution.spec.md` and this task.
2. Confirm dependencies are done in `sdd/tasks/index/whatif-scenario-evolution.json`. Verify source contracts and dependency-created anchors before editing.
3. Modify only declared files; preserve changes from other tasks. This codebase is shared. Report genuine spec gaps rather than inventing public APIs.
4. Complete all blueprint behavior and run Validation Commands with the activated shared environment and appropriate package PYTHONPATH in the worktree. Store logs under artifacts/logs/FEAT-1021/.
5. Commit implementation files only, then use `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; do not manually move the task or claim unrun checks.
6. Commit only the resulting per-spec SDD state. Product implementation and validation remain future work at task-generation time.

## Completion Note

- Task: TASK-6393
- Feature: whatif-scenario-evolution
- Implementation SHA: b0d6c4af1b86e8e1930b426795191e8553d88404
- Closed at (UTC): 2026-12-13T00:36:38+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 2 · Duration: 680.8s · Tokens: 6638984 in / 33105 out |
