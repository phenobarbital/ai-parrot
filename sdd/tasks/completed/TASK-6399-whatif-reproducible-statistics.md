# TASK-6399: Scenario sensitivity, Monte Carlo and bounded threshold analysis

**Feature**: FEAT-1021 — What-If Scenario Evolution — P0/P1/P2/P3
**Spec**: `sdd/specs/whatif-scenario-evolution.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (3–4h)
**Depends-on**: TASK-6397, TASK-6398
**Assigned-to**: unassigned

## Context

Implement spec revision 0.2, module M8: Sensibilidad, Monte Carlo y umbrales P3. Contract verified at `5620fd6bb24646aa1f5b361b51d585c18a98f334`.
These are implementation instructions, not completed feature validation. All normative spec constraints remain binding.

## Scope

**Ladder**: R7 · reuses Herramientas existentes, `_run_simulations` — `montecarlo.py:117`; N3/N7 · est. 200 LOC
Module row: serves G3/G5, AC13/AC23; new work: Semillas, contexto, bindings curados y resultados consistentes.

Extend only the listed statistics/runtime/toolkit files. Existing statistical suites remain feature regression; this task's own validation is test_whatif_statistics.py.

**NOT in scope**: files outside the table, undeclared public APIs/dependencies, external service writes, or changes to A2UI itself.

**Parallelism**: `parallel: true`. Consumes ScenarioRuntime and serializes runtime/toolkit writes after TASK-6397; consumes project_scenario and temporal result semantics from TASK-6398 for scenario analyses.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/montecarlo.py` | MODIFY | Seeded sampling with common evaluator |
| `packages/ai-parrot-tools/src/parrot_tools/sensitivity_analysis.py` | MODIFY | Explicit scenario context and parameter variations |
| `packages/ai-parrot-tools/src/parrot_tools/breakeven.py` | MODIFY | Continuous and integer threshold semantics |
| `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py` | MODIFY | analyze_scenario tool |
| `packages/ai-parrot-tools/src/parrot_tools/whatif_runtime.py` | MODIFY | Known-analysis process entry point |
| `packages/ai-parrot-tools/tests/test_whatif_statistics.py` | CREATE | Behavioral tests and independent oracles |
| `packages/ai-parrot-tools/tests/test_whatif_integration.py` | MODIFY | Existing tool-list assertion gains analyze_scenario (orchestrator-approved scope extension) |

## Codebase Contract (Anti-Hallucination)

Verified current signatures/anchors at `5620fd6bb24646aa1f5b361b51d585c18a98f334`. Planned imports are explicitly labeled; do not claim them present before their owning task lands.

### Verified Imports

```python
from pydantic import BaseModel  # existing dependency or Python stdlib; spec §7
import numpy as np  # existing dependency or Python stdlib; spec §7
import pandas as pd  # existing dependency or Python stdlib; spec §7
from parrot_tools.abstract import AbstractTool  # verified source: packages/ai-parrot-tools/src/parrot_tools/abstract.py
from parrot_tools.whatif import MetricsCalculator  # verified source: packages/ai-parrot-tools/src/parrot_tools/whatif.py
from typing import Any  # existing dependency or Python stdlib; spec §7
from parrot_tools.abstract import AbstractTool, ToolResult  # verified source: packages/ai-parrot-tools/src/parrot_tools/abstract.py
from parrot_tools.toolkit import AbstractToolkit  # verified source: packages/ai-parrot-tools/src/parrot_tools/toolkit.py
from parrot_tools.whatif_models import ScenarioDefinition, TransformProvenance  # planned contract: TASK-6392 creates packages/ai-parrot-tools/src/parrot_tools/whatif_models.py; verify after prerequisites
from __future__ import annotations  # existing dependency or Python stdlib; spec §7
import pytest  # existing dependency or Python stdlib; spec §7
from parrot_tools.whatif_toolkit import WhatIfToolkit  # verified source: packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py
from parrot_tools.montecarlo import MonteCarloInput, MonteCarloSimulationTool  # verified source: packages/ai-parrot-tools/src/parrot_tools/montecarlo.py
```

### Existing Signatures to Use

- `sym:packages/ai-parrot-tools/src/parrot_tools/montecarlo.py#VariableDistribution` — `packages/ai-parrot-tools/src/parrot_tools/montecarlo.py:17`
  `class VariableDistribution(BaseModel):`
- `sym:packages/ai-parrot-tools/src/parrot_tools/montecarlo.py#MonteCarloInput` — `packages/ai-parrot-tools/src/parrot_tools/montecarlo.py:35`
  `class MonteCarloInput(BaseModel):`
- `sym:packages/ai-parrot-tools/src/parrot_tools/montecarlo.py#MonteCarloSimulationTool._sample_multiplier` — `packages/ai-parrot-tools/src/parrot_tools/montecarlo.py:88`
  `def MonteCarloSimulationTool._sample_multiplier(rng: np.random.Generator, var: VariableDistribution) -> float:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/montecarlo.py#MonteCarloSimulationTool._run_simulations` — `packages/ai-parrot-tools/src/parrot_tools/montecarlo.py:117`
  `def MonteCarloSimulationTool._run_simulations(self, df: pd.DataFrame, variables: List[VariableDistribution], n_simulations: int, target_metrics: List[str], calculator: MetricsCalculator) -> Dict[str, np.ndarray]:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/sensitivity_analysis.py#SensitivityAnalysisTool._execute` — `packages/ai-parrot-tools/src/parrot_tools/sensitivity_analysis.py:71`
  `async def SensitivityAnalysisTool._execute(self, **kwargs) -> ToolResult:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/breakeven.py#BreakEvenAnalysisTool._build_objective` — `packages/ai-parrot-tools/src/parrot_tools/breakeven.py:71`
  `def BreakEvenAnalysisTool._build_objective(self, df: pd.DataFrame, variable: str, target_metric: str, target_value: float, fixed_changes: Dict[str, float], calculator: MetricsCalculator, current_var_sum: float):`
- `sym:packages/ai-parrot-tools/src/parrot_tools/breakeven.py#BreakEvenAnalysisTool._execute` — `packages/ai-parrot-tools/src/parrot_tools/breakeven.py:132`
  `async def BreakEvenAnalysisTool._execute(self, **kwargs) -> ToolResult:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit` — `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:169`
  `class WhatIfToolkit(AbstractToolkit):`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#MetricsCalculator` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:242`
  `class MetricsCalculator:`

### Does NOT Exist

- MonteCarloInput.seed and _run_simulations seed keyword do not exist yet.
- analyze_scenario/analyze are prospective interfaces; ScenarioRuntime itself is created by M6.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/montecarlo.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/sensitivity_analysis.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/breakeven.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/whatif_runtime.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/test_whatif_statistics.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/montecarlo.py#VariableDistribution",
    "sym:packages/ai-parrot-tools/src/parrot_tools/montecarlo.py#MonteCarloInput",
    "sym:packages/ai-parrot-tools/src/parrot_tools/montecarlo.py#MonteCarloSimulationTool._sample_multiplier",
    "sym:packages/ai-parrot-tools/src/parrot_tools/montecarlo.py#MonteCarloSimulationTool._run_simulations",
    "sym:packages/ai-parrot-tools/src/parrot_tools/sensitivity_analysis.py#SensitivityAnalysisTool._execute",
    "sym:packages/ai-parrot-tools/src/parrot_tools/breakeven.py#BreakEvenAnalysisTool._build_objective",
    "sym:packages/ai-parrot-tools/src/parrot_tools/breakeven.py#BreakEvenAnalysisTool._execute",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#MetricsCalculator"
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

Curated bindings: validate numeric host domains, use offset + coefficient * value, reject duplicate targets, require exact integers without rounding. Zero uses valid offsets and need not be identity. Replay each action exactly once from the same base. Analysis bindings require source=base; source=result varies the solved frame without replay. Pin and return bounded provenance, chosen params and seed (§2).

## Implementation Blueprint

Blueprint blocks are starting points only. MODIFY blocks show edits to existing classes/functions, never replacement of unrelated members or duplicate class declarations. Fill remaining behavior from the bounded criteria below.

### Steps (in order)

1. Extend existing input schemas with declared metric/context/seed parameters, keeping legacy outputs — reuse the three tools instead of duplicating analyses.
2. Use default_rng with an explicit or returned generated seed, validate distributions/percentiles and count invalid samples — report conditional percentiles and empirical constraint violations, never silently clip.
3. Resolve explicit parameter_bindings for source=base and replay the action sequence once per sample — source=result must not rehire and forbids bindings.
4. Reuse common metrics and projection; preserve structured tornado ranking and use brentq only on a valid sign-changing continuous domain — enumerate integers rather than round roots.
5. Add ScenarioRuntime.analyze and WhatIfToolkit.analyze_scenario using the same scope, pinned transforms, deadlines and cleanup — no arbitrary callable dispatch registry.
6. Test repeatable arrays, zero drivers, invalid domains, bounded provenance and manual payroll=30000+2*salary — ensure each sample starts from its declared snapshot.

### `packages/ai-parrot-tools/src/parrot_tools/montecarlo.py` (MODIFY)

Verified anchor: `class MonteCarloSimulationTool(AbstractTool):` at `packages/ai-parrot-tools/src/parrot_tools/montecarlo.py:59`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor: class MonteCarloSimulationTool(AbstractTool):
# occurrences: 1; verified at packages/ai-parrot-tools/src/parrot_tools/montecarlo.py:59
from pydantic import BaseModel
import numpy as np
import pandas as pd
from parrot_tools.abstract import AbstractTool
from parrot_tools.whatif import MetricsCalculator
class MonteCarloInput(BaseModel):
    """Existing input, extended with optional seed and explicit metric definitions; validate domain/percentiles."""
    seed: int | None = None

class MonteCarloSimulationTool(AbstractTool):
    def _run_simulations(self, df: pd.DataFrame, variables: list[VariableDistribution],
                         n_simulations: int, target_metrics: list[str], calculator: MetricsCalculator, *,
                         seed: int | None = None) -> dict[str, np.ndarray]:
        """Use an explicit generator and common metric semantics; track invalid samples without silent clipping."""
```

**Why**: Seeded sampling with common evaluator. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/src/parrot_tools/sensitivity_analysis.py` (MODIFY)

Verified anchor: `class SensitivityAnalysisTool(AbstractTool):` at `packages/ai-parrot-tools/src/parrot_tools/sensitivity_analysis.py:42`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor: class SensitivityAnalysisTool(AbstractTool):
# occurrences: 1; verified at packages/ai-parrot-tools/src/parrot_tools/sensitivity_analysis.py:42
from typing import Any
from parrot_tools.abstract import AbstractTool, ToolResult
class SensitivityAnalysisTool(AbstractTool):
    async def _execute(self, **kwargs: Any) -> ToolResult:
        """Preserve inputs/outputs while using validated scenario metrics and bounded CPU dispatch."""
```

**Why**: Explicit scenario context and parameter variations. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/src/parrot_tools/breakeven.py` (MODIFY)

Verified anchor: `class BreakEvenAnalysisTool(AbstractTool):` at `packages/ai-parrot-tools/src/parrot_tools/breakeven.py:43`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor: class BreakEvenAnalysisTool(AbstractTool):
# occurrences: 1; verified at packages/ai-parrot-tools/src/parrot_tools/breakeven.py:43
from typing import Any
from parrot_tools.abstract import AbstractTool, ToolResult
class BreakEvenAnalysisTool(AbstractTool):
    async def _execute(self, **kwargs: Any) -> ToolResult:
        """Preserve continuous thresholds; integer domains enumerate and validate feasible candidates."""
```

**Why**: Continuous and integer threshold semantics. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py` (MODIFY)

Verified anchor: `class WhatIfToolkit(AbstractToolkit):` at `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:169`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor: class WhatIfToolkit(AbstractToolkit):
# occurrences: 1; verified at packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:169
from typing import Any
from parrot_tools.toolkit import AbstractToolkit
class WhatIfToolkit(AbstractToolkit):
    async def analyze_scenario(self, scenario_id: str, analysis: str, parameters: dict[str, Any], *,
                               source: str = "result", output_format: str = "text") -> str | dict:
        """Validate analysis/bindings and authorized revision; avoid reapplying curated actions to an already solved source."""
```

**Why**: analyze_scenario tool. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/src/parrot_tools/whatif_runtime.py` (MODIFY)

**Dependency-created edit site:** `packages/ai-parrot-tools/src/parrot_tools/whatif_runtime.py` is absent at planning HEAD. TASK-6397 creates it with anchor `class ScenarioRuntime:` (expected occurrences: 1).
Before editing, run `grep -Fxc` for that exact anchor after the dependency lands; record the actual line/count in this task. Stop on zero or ambiguous matches. This is a prospective contract, not fabricated verification.

```python
# MODIFY dependency-created anchor: class ScenarioRuntime:
# FILL IN: verify actual anchor count after dependency completion before editing.
from typing import Any
import pandas as pd
from parrot_tools.whatif_models import ScenarioDefinition, TransformProvenance
class ScenarioRuntime:
    async def analyze(self, df: pd.DataFrame, definition: ScenarioDefinition, *,
                      analysis: str, parameters: dict[str, Any],
                      authorized_transforms: tuple[TransformProvenance, ...] = ()) -> dict:
        """Run known analyses with verified transforms, per-sample snapshots, deadlines and cleanup (§2)."""
```

**Why**: Known-analysis process entry point. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/tests/test_whatif_statistics.py` (CREATE)

```python
"""Behavioral acceptance for statistics; complete bounded cases before delivery."""
from __future__ import annotations
import pandas as pd
import pytest
from parrot_tools.whatif_toolkit import WhatIfToolkit
from parrot_tools.montecarlo import MonteCarloInput, MonteCarloSimulationTool

@pytest.mark.asyncio
async def test_seeded_statistics_match_independent_oracle() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

@pytest.mark.asyncio
async def test_invalid_samples_and_integer_thresholds_are_explicit() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

@pytest.mark.asyncio
async def test_curated_binding_sources_do_not_compound() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.
```

**Why**: Behavioral tests and independent oracles. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### FILL IN checklist

- [ ] Extend existing input schemas with declared metric/context/seed parameters, keeping legacy outputs — reuse the three tools instead of duplicating analyses.
- [ ] Use default_rng with an explicit or returned generated seed, validate distributions/percentiles and count invalid samples — report conditional percentiles and empirical constraint violations, never silently clip.
- [ ] Resolve explicit parameter_bindings for source=base and replay the action sequence once per sample — source=result must not rehire and forbids bindings.
- [ ] Reuse common metrics and projection; preserve structured tornado ranking and use brentq only on a valid sign-changing continuous domain — enumerate integers rather than round roots.
- [ ] Add ScenarioRuntime.analyze and WhatIfToolkit.analyze_scenario using the same scope, pinned transforms, deadlines and cleanup — no arbitrary callable dispatch registry.
- [ ] Test repeatable arrays, zero drivers, invalid domains, bounded provenance and manual payroll=30000+2*salary — ensure each sample starts from its declared snapshot.
- [ ] Re-verify edited anchors after dependencies, preserve prior implementations and remove every blueprint placeholder.
- [ ] Run the declared task validations and Black/Ruff for changed Python files; retain evidence in artifacts/logs/FEAT-1021/.

## Acceptance Criteria

- [ ] **AC13 (task-owned portion):** sensibilidad, Monte Carlo con seed y umbral entero/continuo usan métricas comunes, exponen muestras inválidas y son reproducibles según el contrato.
- [ ] **AC23 (task-owned portion):** optimización/sensibilidad/Monte Carlo validan bindings y dominios declarados, ejecutan una sola secuencia por candidato/muestra sin acumulación y conservan semillas/procedencia. Proyección curada reproduce 17.400 y analizar un resultado no duplica contrataciones.
- [ ] **AC11 (task-owned portion):** CPU en proceso, cola y búsqueda acotadas, cancelación real y cierre limpio; fixture 30 candidatos/3 decisiones ≤61 evaluaciones; renderizado añade cero evaluaciones. Registrar mediana/percentiles y memoria para 1k/10k/100k filas sin convertir tiempos locales en SLA.
- [ ] **AC18 (task-owned portion):** no se añaden archivos públicos, símbolos ni dependencias fuera del contrato de §3/§6/§7; los cuatro bloques P0–P3 están entregados.
- [ ] All assigned test cases pass with independent assertions; no mandatory acceptance is skipped, xfailed or satisfied by a mocked solver.
- [ ] Black/Ruff pass for changed Python files; no undeclared public files, symbols or dependencies.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/test_whatif_statistics.py -q --timeout=45`

## Test Specification

| Assigned behavior | Module | Independent oracle / contract |
|---|---|---|
| `test_whatif_statistics.py`: semilla/dominio/percentiles | M8 | Dos runs iguales; invalid samples contadas; sin todas válidas no inventar resultado; probabilidad basada en conteos |
| `test_whatif_statistics.py`: sensibilidad/umbral | M8 | Modelo lineal independiente; cero como driver admite cambio absoluto; dominio entero nunca usa redondeo de raíz |
| `test_whatif_statistics.py`: parámetros curados y fuente | M8 | Repetibilidad por semilla, params inválidos contados, bindings requieren base; source=result no reaplica contrataciones |

## Agent Instructions

1. Implement in the FEAT-1021 feature worktree, provisioned by sdd-start; never on dev. Read `sdd/specs/whatif-scenario-evolution.spec.md` and this task.
2. Confirm dependencies are done in `sdd/tasks/index/whatif-scenario-evolution.json`. Verify source contracts and dependency-created anchors before editing.
3. Modify only declared files; preserve changes from other tasks. This codebase is shared. Report genuine spec gaps rather than inventing public APIs.
4. Complete all blueprint behavior and run Validation Commands with the activated shared environment and appropriate package PYTHONPATH in the worktree. Store logs under artifacts/logs/FEAT-1021/.
5. Commit implementation files only, then use `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; do not manually move the task or claim unrun checks.
6. Commit only the resulting per-spec SDD state. Product implementation and validation remain future work at task-generation time.

## Completion Note

- Task: TASK-6399
- Feature: whatif-scenario-evolution
- Implementation SHA: b22317a7a3a4824bfdb304db9cbca7910c5f41f9
- Closed at (UTC): 2026-12-13T02:48:32+00:00
- Fix commits: b22317a7a3a4824bfdb304db9cbca7910c5f41f9

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 (after 1 empty native attempt) · Duration: 946.7s · Tokens: n/a · feedback coder-feedback:f7e7ea88eba9ad90254f0eea |
