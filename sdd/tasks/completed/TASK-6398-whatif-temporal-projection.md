# TASK-6398: Monthly payroll projection and temporal constraints

**Feature**: FEAT-1021 — What-If Scenario Evolution — P0/P1/P2/P3
**Spec**: `sdd/specs/whatif-scenario-evolution.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6395
**Assigned-to**: unassigned

## Context

Implement spec revision 0.2, module M7: Proyección temporal P3. Contract verified at `5620fd6bb24646aa1f5b361b51d585c18a98f334`.
These are implementation instructions, not completed feature validation. All normative spec constraints remain binding.

## Scope

**Ladder**: R7 · reuses pandas fechas; N1/N3 · est. 160 LOC
Module row: serves G3, AC12; new work: Calendario, vigencia y agregación de flujos/stocks.

Create the projection function and connect existing results/constraints. Do not edit runtime or toolkit; M6 invokes solve, which includes this projection once available.

**NOT in scope**: files outside the table, undeclared public APIs/dependencies, external service writes, or changes to A2UI itself.

**Parallelism**: `parallel: true`. Consumes the common solve/evaluator from TASK-6395 and serializes whatif.py. Does not read the runtime created by TASK-6397; solve is invoked by that runtime, so these independent file writers may overlap.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/whatif_temporal.py` | CREATE | Entity-period projection |
| `packages/ai-parrot-tools/src/parrot_tools/whatif.py` | MODIFY | Projection in ScenarioResult and temporal constraint evaluation |
| `packages/ai-parrot-tools/tests/test_whatif_temporal.py` | CREATE | Behavioral tests and independent oracles |

## Codebase Contract (Anti-Hallucination)

Verified current signatures/anchors at `5620fd6bb24646aa1f5b361b51d585c18a98f334`. Planned imports are explicitly labeled; do not claim them present before their owning task lands.

### Verified Imports

```python
from __future__ import annotations  # existing dependency or Python stdlib; spec §7
import pandas as pd  # existing dependency or Python stdlib; spec §7
from parrot_tools.whatif_models import TemporalConfig, MetricDefinition  # planned contract: TASK-6392 creates packages/ai-parrot-tools/src/parrot_tools/whatif_models.py; verify after prerequisites
from parrot_tools.whatif_temporal import project_scenario  # planned contract: TASK-6398 creates packages/ai-parrot-tools/src/parrot_tools/whatif_temporal.py; verify after prerequisites
import pytest  # existing dependency or Python stdlib; spec §7
```

### Existing Signatures to Use

- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioResult` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:113`
  `class ScenarioResult:`
  Existing fields: `scenario_name: str`; `base_df: pd.DataFrame`; `result_df: pd.DataFrame`; `actions: List[Action]`; `optimizer: 'ScenarioOptimizer'`; `calculator: 'MetricsCalculator'`.
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#MetricsCalculator` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:242`
  `class MetricsCalculator:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioOptimizer.check_constraints` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:334`
  `def ScenarioOptimizer.check_constraints(self, df: pd.DataFrame, constraints: List[Constraint]) -> Tuple[bool, List[str]]:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL.solve` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:792`
  `def WhatIfDSL.solve(self, max_actions: int=5, algorithm: str='greedy') -> ScenarioResult:`

### Does NOT Exist

- whatif_temporal.py and project_scenario do not exist; this task creates them.
- Current ScenarioResult has no projection_df or monthly stock/flow semantics.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/whatif_temporal.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/whatif.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/test_whatif_temporal.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioResult",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#MetricsCalculator",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioOptimizer.check_constraints",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL.solve"
  ]
}
```

## Implementation Notes

Use Pydantic v2, strict annotations/docstrings, black (120 columns), and repository Ruff rules. Keep helpers private or excluded from LLM tools. Complete every blueprint gap before delivery; no unfinished placeholders in product or test files.
All new code stays within existing dependencies (§7); no manifest/lock changes. Log technical failures without data rows, code or host paths in user-facing errors.
Retain the module's `shortcut:` comment with its §7 limit and explicit condition for future expansion.

### Contract: P3 temporal and analytical contracts

- Proyección sobre fechas civiles y periodos mensuales cerrados por la izquierda: horizonte `[start, end)`. `start/end` deben ser límites de mes; máximo 120 meses. Fechas de efecto pueden ser cualquier día. Una fila representa una entidad con vigencia `[effective_from, effective_to)`; valores existentes sin fechas se consideran activos durante todo el horizonte solo si esa convención se declara.
- Cada columna temporal se clasifica: `recurring` (importe por mes), `one_time` (importe en fecha de efecto), `stock` (estado al cierre del periodo). Recurring se prorratea por días activos/días reales del mes; one-time aparece una vez en el periodo que contiene su fecha; stock no se suma entre meses. La base y el escenario se proyectan con idéntico calendario. Diferenciar headcount al cierre de FTE medio del periodo.
- `project_scenario` genera un dataframe largo con clave de entidad + `period_start` + métricas base/escenario/delta. El resultado corriente sigue siendo `result_df`; la proyección es `projection_df`, publicada con sufijo `_projection`. Agregación de horizonte: suma de flujos, último stock y ratios recalculados desde sus componentes, nunca suma de ratios o stocks. Presupuestos admiten alcance `overall` o `per_period`.
- Un `DecisionVariable` entero enumera `[lower, upper]` inclusivo con paso entero positivo y selector declarado; pasos continuos se discretizan explícitamente. Para «máximo número de contrataciones», vincular el incremento de headcount y el coste por alta al mismo valor de decisión, mediante `bindings` con coeficientes declarados. No inferir monotonicidad ni redondear una raíz continua para declarar factible un entero.
- Integrar sensibilidad, Monte Carlo y umbral con `analyze_scenario(scenario_id, analysis, parameters)`. Entradas estadísticas se validan con los esquemas existentes extendidos; usan la base o resultado elegido explícitamente, con mismo catálogo, métricas, límites y revisión. No duplicar las tres herramientas.
- Monte Carlo: `seed` de entrada opcional; si se omite, generar y devolver la semilla. Pasarla a `np.random.default_rng(seed)` y devolver versiones numpy/modelo para reproducibilidad dentro del mismo entorno. Misma semilla, definición y snapshot → mismos arrays/resúmenes. Distribuciones existentes independientes; validar parámetros/percentiles. Muestras fuera del dominio o inválidas se cuentan y no se recortan silenciosamente; con ninguna válida devolver error, con algunas inválidas reportar fracción y percentiles condicionados a muestras válidas. Devolver probabilidad empírica de incumplir cada restricción y tamaños de muestra; no presentar percentiles como garantías causales.
- Sensibilidad usa variaciones explícitas de una variable y el evaluador común; preservar ranking/tornado estructurado. Umbral continuo reutiliza `brentq` cuando existe cambio de signo y dominio válido; decisiones enteras usan enumeración acotada y comprobación de restricciones. Un «no encontrado» no se transforma en 0. No añadir una dependencia de optimización.

## Implementation Blueprint

Blueprint blocks are starting points only. MODIFY blocks show edits to existing classes/functions, never replacement of unrelated members or duplicate class declarations. Fill remaining behavior from the bounded criteria below.

### Steps (in order)

1. Implement project_scenario with the fixed monthly [start,end) calendar and explicit active intervals — ambiguous dates/recurrence must fail.
2. Prorate recurring amounts by real days, apply one-time costs at effect date and take closing stock — headcount must not be summed across months.
3. Project baseline/result on the identical calendar and aggregate flows/stocks/ratios as declared — retain current result_df plus a separate long projection_df.
4. Integrate projection and per-period/overall constraints in the existing solve path — runtime callers automatically use the same synchronous computation.
5. Verify April–June 17,400 delta, closing +2, leap February and partial FTE with independent arithmetic — do not infer labor or salary policy.

### `packages/ai-parrot-tools/src/parrot_tools/whatif_temporal.py` (CREATE)

```python
"""Monthly civil-calendar projection for declared recurring, one-time and stock values."""
from __future__ import annotations
import pandas as pd
from parrot_tools.whatif_models import TemporalConfig, MetricDefinition
# new: packages/ai-parrot-tools/src/parrot_tools/whatif_temporal.py
def project_scenario(base_df: pd.DataFrame, result_df: pd.DataFrame,
                     config: TemporalConfig, metrics: list[MetricDefinition]) -> pd.DataFrame:
    """Return entity-period base/scenario/delta data; reject invalid dates, unknown units and ambiguous recurrence."""
```

**Why**: Entity-period projection. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/src/parrot_tools/whatif.py` (MODIFY)

Verified anchor: `class WhatIfDSL:` at `packages/ai-parrot-tools/src/parrot_tools/whatif.py:413`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor: class WhatIfDSL:
# occurrences: 1; verified at packages/ai-parrot-tools/src/parrot_tools/whatif.py:413
from parrot_tools.whatif_temporal import project_scenario
# FILL IN: extend existing ScenarioResult with projection_df; preserve all constructor fields.
# FILL IN: call project_scenario after actions/materialization in solve; evaluate overall/per-period constraints.
# Bound by §2 P3 temporal contract and AC12: current result_df and projection_df remain separate.
```

**Why**: Projection in ScenarioResult and temporal constraint evaluation. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/tests/test_whatif_temporal.py` (CREATE)

```python
"""Behavioral acceptance for temporal; complete bounded cases before delivery."""
from __future__ import annotations
import pandas as pd
import pytest
from parrot_tools.whatif_temporal import project_scenario
from parrot_tools.whatif_models import TemporalConfig, MetricDefinition

def test_monthly_hiring_costs_equal_seventeen_thousand_four_hundred() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

def test_dates_leap_month_recurring_one_time_and_stock() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.
```

**Why**: Behavioral tests and independent oracles. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### FILL IN checklist

- [ ] Implement project_scenario with the fixed monthly [start,end) calendar and explicit active intervals — ambiguous dates/recurrence must fail.
- [ ] Prorate recurring amounts by real days, apply one-time costs at effect date and take closing stock — headcount must not be summed across months.
- [ ] Project baseline/result on the identical calendar and aggregate flows/stocks/ratios as declared — retain current result_df plus a separate long projection_df.
- [ ] Integrate projection and per-period/overall constraints in the existing solve path — runtime callers automatically use the same synchronous computation.
- [ ] Verify April–June 17,400 delta, closing +2, leap February and partial FTE with independent arithmetic — do not infer labor or salary policy.
- [ ] Re-verify edited anchors after dependencies, preserve prior implementations and remove every blueprint placeholder.
- [ ] Run the declared task validations and Black/Ruff for changed Python files; retain evidence in artifacts/logs/FEAT-1021/.

## Acceptance Criteria

- [ ] **AC12 (task-owned portion):** abril–junio del fixture suma 17.400 extra, con onboarding una vez y cierre +2 headcount; restricciones por periodo y stock/flujo correctos.
- [ ] **AC18 (task-owned portion):** no se añaden archivos públicos, símbolos ni dependencias fuera del contrato de §3/§6/§7; los cuatro bloques P0–P3 están entregados.
- [ ] **AC23 (task-owned portion):** optimización/sensibilidad/Monte Carlo validan bindings y dominios declarados, ejecutan una sola secuencia por candidato/muestra sin acumulación y conservan semillas/procedencia. Proyección curada reproduce 17.400 y analizar un resultado no duplica contrataciones.
- [ ] All assigned test cases pass with independent assertions; no mandatory acceptance is skipped, xfailed or satisfied by a mocked solver.
- [ ] Black/Ruff pass for changed Python files; no undeclared public files, symbols or dependencies.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/test_whatif_temporal.py -q --timeout=45`

## Test Specification

| Assigned behavior | Module | Independent oracle / contract |
|---|---|---|
| `test_whatif_temporal.py`: calendario y vigencia | M7 | Intervalos [start,end), febrero bisiesto, alta/baja dentro del mes, one-time una vez y stocks no sumados |

## Agent Instructions

1. Implement in the FEAT-1021 feature worktree, provisioned by sdd-start; never on dev. Read `sdd/specs/whatif-scenario-evolution.spec.md` and this task.
2. Confirm dependencies are done in `sdd/tasks/index/whatif-scenario-evolution.json`. Verify source contracts and dependency-created anchors before editing.
3. Modify only declared files; preserve changes from other tasks. This codebase is shared. Report genuine spec gaps rather than inventing public APIs.
4. Complete all blueprint behavior and run Validation Commands with the activated shared environment and appropriate package PYTHONPATH in the worktree. Store logs under artifacts/logs/FEAT-1021/.
5. Commit implementation files only, then use `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; do not manually move the task or claim unrun checks.
6. Commit only the resulting per-spec SDD state. Product implementation and validation remain future work at task-generation time.

## Completion Note

- Task: TASK-6398
- Feature: whatif-scenario-evolution
- Implementation SHA: 782e3547d4ec5a72b4e313c07630d41565305705
- Closed at (UTC): 2026-12-13T01:12:14+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 637.2s · Tokens: n/a |
