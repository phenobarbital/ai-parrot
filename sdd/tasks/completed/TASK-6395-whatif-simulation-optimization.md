# TASK-6395: Fixed simulation, bounded optimization and shared evaluation

**Feature**: FEAT-1021 — What-If Scenario Evolution — P0/P1/P2/P3
**Spec**: `sdd/specs/whatif-scenario-evolution.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (3–4h)
**Depends-on**: TASK-6394
**Assigned-to**: unassigned

## Context

Implement spec revision 0.2, module M4: Semántica, búsqueda y presupuesto P0/P2/P3. Contract verified at `5620fd6bb24646aa1f5b361b51d585c18a98f334`.
These are implementation instructions, not completed feature validation. All normative spec constraints remain binding.

## Scope

**Ladder**: R7 · reuses `ScenarioOptimizer`/solvers — `whatif.py:295/834/919`; N3/N7 · est. 270 LOC
Module row: serves G0/G2/G3/G5, AC07/AC08/AC23; new work: Factibilidad, decisiones/params, evaluación compartida y presupuesto.

Implement execution modes, candidate search and numeric budgets; process lifecycle belongs to M6. Preserve genetic as a deprecated exhaustive alias.

**NOT in scope**: files outside the table, undeclared public APIs/dependencies, external service writes, or changes to A2UI itself.

**Parallelism**: `parallel: true`. Consumes action replay and CuratedTransformRegistration from TASK-6394; serializes whatif.py solver edits.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/whatif.py` | MODIFY | ScenarioOptimizer, solve and solvers |
| `packages/ai-parrot-tools/tests/test_whatif_solver.py` | CREATE | Behavioral tests and independent oracles |
| `packages/ai-parrot-tools/tests/test_whatif_performance.py` | CREATE | Behavioral tests and independent oracles |

## Codebase Contract (Anti-Hallucination)

Verified current signatures/anchors at `5620fd6bb24646aa1f5b361b51d585c18a98f334`. Planned imports are explicitly labeled; do not claim them present before their owning task lands.

### Verified Imports

```python
import pandas as pd  # existing dependency or Python stdlib; spec §7
from parrot_tools.whatif_models import ExecutionLimits  # planned contract: TASK-6392 creates packages/ai-parrot-tools/src/parrot_tools/whatif_models.py; verify after prerequisites
from __future__ import annotations  # existing dependency or Python stdlib; spec §7
import pytest  # existing dependency or Python stdlib; spec §7
from parrot_tools.whatif import WhatIfDSL  # verified source: packages/ai-parrot-tools/src/parrot_tools/whatif.py
from parrot_tools.whatif_models import ScenarioDefinition, ExecutionLimits  # planned contract: TASK-6392 creates packages/ai-parrot-tools/src/parrot_tools/whatif_models.py; verify after prerequisites
```

### Existing Signatures to Use

- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioOptimizer` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:295`
  `class ScenarioOptimizer:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioOptimizer.evaluate_scenario` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:313`
  `def ScenarioOptimizer.evaluate_scenario(self, df: pd.DataFrame) -> Dict[str, Dict]:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioOptimizer.check_constraints` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:334`
  `def ScenarioOptimizer.check_constraints(self, df: pd.DataFrame, constraints: List[Constraint]) -> Tuple[bool, List[str]]:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioOptimizer.objective_function` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:382`
  `def ScenarioOptimizer.objective_function(self, df: pd.DataFrame, objectives: List[Objective]) -> float:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL.solve` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:792`
  `def WhatIfDSL.solve(self, max_actions: int=5, algorithm: str='greedy') -> ScenarioResult:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL._solve_greedy` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:834`
  `def WhatIfDSL._solve_greedy(self, max_actions: int) -> ScenarioResult:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL._solve_genetic` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:919`
  `def WhatIfDSL._solve_genetic(self, max_actions: int) -> ScenarioResult:`

### Does NOT Exist

- Current solve has no mode or ExecutionLimits argument.
- No transform parameter binding resolution or truthful partial-search summary exists.
- There is no `WhatIfDSL._solve_exhaustive` method at this HEAD; the existing exhaustive implementation is `_solve_genetic`. Preserve its compatibility alias while implementing the declared `algorithm="exhaustive"` behavior.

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
      "path": "packages/ai-parrot-tools/tests/test_whatif_solver.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/tests/test_whatif_performance.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioOptimizer",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioOptimizer.evaluate_scenario",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioOptimizer.check_constraints",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioOptimizer.objective_function",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL.solve",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL._solve_greedy",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL._solve_genetic"
  ]
}
```

## Implementation Notes

Use Pydantic v2, strict annotations/docstrings, black (120 columns), and repository Ruff rules. Keep helpers private or excluded from LLM tools. Complete every blueprint gap before delivery; no unfinished placeholders in product or test files.
All new code stays within existing dependencies (§7); no manifest/lock changes. Log technical failures without data rows, code or host paths in user-facing errors.

### Contract: Execution semantics — normative

1. **`mode="simulate"`:** aplicar todas las acciones fijas, en el orden declarado, a una copia. Evaluar las restricciones sobre el resultado final. Un presupuesto incumplido produce `feasible=False` y sus razones, conservando el resultado hipotético; nunca sustituirlo por la base. Validar todas las acciones antes de cualquier mutación. Una acción inválida invalida el lote; no publicar resultados parciales.
2. **`mode="optimize"`:** aplicar primero las acciones fijas obligatorias, luego elegir alternativas dentro de límites declarados. La combinación vacía de decisiones es candidata, pero mantiene las acciones fijas. Cada combinación se evalúa desde la misma base, con el orden definido, y las restricciones se comprueban al final; un estado intermedio no factible no descarta una combinación final factible. Una acción con parámetros vinculados a decisiones es una plantilla obligatoria parametrizada: resolver los valores del candidato antes de ejecutar la secuencia completa una vez; no ejecutarla primero con sus params originales ni reordenarla respecto a otras acciones.
3. **`mode="auto"` para compatibilidad:** sin objetivos/decisiones, resolver a `simulate`; con objetivos o decisiones, a `optimize`. Restricciones por sí solas no activan optimización. Rangos porcentuales no degenerados sin objetivo ni decisión explícita devuelven `AMBIGUOUS_ACTION`, en vez de elegir el primer porcentaje.
4. `greedy` conserva su condición heurística: nunca declarar optimalidad global ni inviabilidad demostrada si simplemente no encuentra solución. `exhaustive` considera combinaciones compatibles y la opción vacía; solo declara `optimal=True` si terminó el espacio completo. `genetic` queda como alias de `exhaustive`, con aviso de deprecación. El mismo conjunto de acciones fijas da igual resultado con ambos nombres de algoritmo.
5. El coste interno anterior `action.cost * 10` deja de penalizar objetivos sin autorización. Cada objetivo especifica `weight > 0` y una escala positiva; en ausencia de escala, usar `max(abs(baseline), 1)` y devolverla como supuesto visible. Sumar contribuciones normalizadas; desempatar con menos decisiones y luego orden lexicográfico estable de IDs. Costes empresariales son métricas/fórmulas explícitas, no esa heurística.
6. Separar `execution_status`, `feasible`, `search_complete` y `optimal`. `limit_reached` puede incluir el mejor candidato factible hallado, etiquetado como parcial. `no_feasible_candidate` solo describe el espacio efectivamente explorado; sin candidato factible `result_df=None` y no se publica una base ficticia como resultado.

### Contract: P2 execution and budgets

- Una evaluación de métricas por candidato se comparte con objetivos y restricciones. Reutilizar DAG y máscaras mientras la base y selectores no cambien; invalidar al insertar/eliminar filas. Materializar el resultado final una vez, sin recalcular desde la tabla o el veredicto.
- `ExecutionLimits`: `max_evaluations=10000`, `timeout_s=30`, `max_rows=1000000`, `max_input_bytes=268435456`, `max_workers=1`, `queue_size=4`. Límites positivos, internos y configurables por el host; la entrada LLM solo puede reducirlos. Estimar combinaciones antes de ejecutar, generar grupos compatibles directamente y detener por contador o deadline. Si el espacio excede el presupuesto, `SEARCH_SPACE_LIMIT` exige restringirlo o elegir explícitamente greedy; no cambiar de algoritmo silenciosamente.
- Todas las llamadas async a simulación/estadísticas despachan el trabajo CPU a procesos `spawn`; mantener la DSL síncrona para uso programático. Un proceso activo por toolkit y cola limitada, sin pasar catálogo, agente o credenciales al hijo. El límite de entrada se valida antes de serializar.
- No confiar en `Future.cancel()` para detener procesos en Python 3.12. Usar un proceso dedicado al trabajo, canal acotado y señal de cancelación, con polling async; deadline/cancelación terminan el proceso, lo recolectan y liberan recursos. No crear un executor nuevo por candidato. `_close` cancela/recolecta trabajos y llama `super()._close()`.
- El resultado del hijo es calculado internamente; no aceptar pickle aportado por usuarios. Errores del proceso se normalizan a `WORKER_FAILED`/`TIMEOUT`; no publicar resultados de un trabajo cancelado ni mutar la base.

Curated bindings: validate numeric host domains, use offset + coefficient * value, reject duplicate targets, require exact integers without rounding. Zero uses valid offsets and need not be identity. Replay each action exactly once from the same base. Analysis bindings require source=base; source=result varies the solved frame without replay. Pin and return bounded provenance, chosen params and seed (§2).

## Implementation Blueprint

Blueprint blocks are starting points only. MODIFY blocks show edits to existing classes/functions, never replacement of unrelated members or duplicate class declarations. Fill remaining behavior from the bounded criteria below.

### Steps (in order)

1. Resolve auto/simulate/optimize explicitly — constraints alone must not suppress fixed actions or select an ambiguous range.
2. Evaluate each candidate from the immutable baseline, resolving parameter bindings before a single ordered action replay — curated actions cannot be applied twice or compound across candidates.
3. Include the zero-decision candidate, validate integer/domain limits and check final-state constraints — feasible final combinations may have infeasible intermediate states.
4. Share materialization across objectives/constraints/result and use normalized weighted objectives with deterministic tie breaks — remove the implicit action.cost*10 penalty.
5. Estimate search space and enforce count/deadline without changing algorithms silently — distinguish partial, no feasible candidate, heuristic and proven optimal states.
6. Test independent enumeration, offsets/non-identity zero bindings and evaluation counts; record 1k/10k/100k observations — no wall-time SLA or fabricated result.

### `packages/ai-parrot-tools/src/parrot_tools/whatif.py` (MODIFY)

Verified anchor: `class WhatIfDSL:` at `packages/ai-parrot-tools/src/parrot_tools/whatif.py:413`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor: class WhatIfDSL:
# occurrences: 1; verified at packages/ai-parrot-tools/src/parrot_tools/whatif.py:413
import pandas as pd
from parrot_tools.whatif_models import ExecutionLimits
# MODIFY verified: packages/ai-parrot-tools/src/parrot_tools/whatif.py:295
class ScenarioOptimizer:
    """Evaluate candidates once and report explicit constraints, feasibility and normalized objectives."""
    def evaluate_scenario(self, df: pd.DataFrame) -> dict[str, dict]:
        """Legacy metrics shape backed by one materialization; zero/undefined policies follow §2."""
    def check_constraints(self, df: pd.DataFrame, constraints: list[Constraint]) -> tuple[bool, list[str]]:
        """Reuse a candidate evaluation; undefined constraints cannot silently pass."""

# MODIFY verified: packages/ai-parrot-tools/src/parrot_tools/whatif.py:792
class WhatIfDSL:
    """Existing class; this skeleton adds the execution contract, not another class declaration."""
    def solve(self, max_actions: int = 5, algorithm: str = "greedy", *,
              mode: str = "auto", limits: ExecutionLimits | None = None) -> ScenarioResult:
        """Apply fixed actions or optimize bounded choices; return truthful partial/no-solution status."""
```

**Why**: ScenarioOptimizer, solve and solvers. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/tests/test_whatif_solver.py` (CREATE)

```python
"""Behavioral acceptance for solver; complete bounded cases before delivery."""
from __future__ import annotations
import pandas as pd
import pytest
from parrot_tools.whatif import WhatIfDSL
from parrot_tools.whatif_models import ScenarioDefinition, ExecutionLimits

def test_fixed_simulation_and_constraint_status() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

def test_search_matches_independent_integer_enumeration() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

def test_curated_bound_actions_run_once_per_candidate() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.
```

**Why**: Behavioral tests and independent oracles. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/tests/test_whatif_performance.py` (CREATE)

```python
"""Behavioral acceptance for performance; complete bounded cases before delivery."""
from __future__ import annotations
import pandas as pd
import pytest
from parrot_tools.whatif import WhatIfDSL
from parrot_tools.whatif_models import ScenarioDefinition, ExecutionLimits

def test_thirty_candidates_three_decisions_evaluate_at_most_sixty_one_times() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

def test_rendering_does_not_evaluate_again() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

def test_resource_bounds_and_scale_observations() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.
```

**Why**: Behavioral tests and independent oracles. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### FILL IN checklist

- [ ] Resolve auto/simulate/optimize explicitly — constraints alone must not suppress fixed actions or select an ambiguous range.
- [ ] Evaluate each candidate from the immutable baseline, resolving parameter bindings before a single ordered action replay — curated actions cannot be applied twice or compound across candidates.
- [ ] Include the zero-decision candidate, validate integer/domain limits and check final-state constraints — feasible final combinations may have infeasible intermediate states.
- [ ] Share materialization across objectives/constraints/result and use normalized weighted objectives with deterministic tie breaks — remove the implicit action.cost*10 penalty.
- [ ] Estimate search space and enforce count/deadline without changing algorithms silently — distinguish partial, no feasible candidate, heuristic and proven optimal states.
- [ ] Test independent enumeration, offsets/non-identity zero bindings and evaluation counts; record 1k/10k/100k observations — no wall-time SLA or fabricated result.
- [ ] Re-verify edited anchors after dependencies, preserve prior implementations and remove every blueprint placeholder.
- [ ] Run the declared task validations and Black/Ruff for changed Python files; retain evidence in artifacts/logs/FEAT-1021/.

## Acceptance Criteria

- [ ] **AC07 (task-owned portion):** simulación fija no omite acciones por límites factibles ni por algoritmo; presupuesto incumplido conserva impacto y declara violación (F04/F05/F15).
- [ ] **AC08 (task-owned portion):** optimización incluye cero decisiones, cumple dominio entero, no empeora frente a una base factible según objetivo normalizado, y solo declara óptimo cuando lo prueba (F14).
- [ ] **AC11 (task-owned portion):** CPU en proceso, cola y búsqueda acotadas, cancelación real y cierre limpio; fixture 30 candidatos/3 decisiones ≤61 evaluaciones; renderizado añade cero evaluaciones. Registrar mediana/percentiles y memoria para 1k/10k/100k filas sin convertir tiempos locales en SLA.
- [ ] **AC23 (task-owned portion):** optimización/sensibilidad/Monte Carlo validan bindings y dominios declarados, ejecutan una sola secuencia por candidato/muestra sin acumulación y conservan semillas/procedencia. Proyección curada reproduce 17.400 y analizar un resultado no duplica contrataciones.
- [ ] **AC18 (task-owned portion):** no se añaden archivos públicos, símbolos ni dependencias fuera del contrato de §3/§6/§7; los cuatro bloques P0–P3 están entregados.
- [ ] All assigned test cases pass with independent assertions; no mandatory acceptance is skipped, xfailed or satisfied by a mocked solver.
- [ ] Black/Ruff pass for changed Python files; no undeclared public files, symbols or dependencies.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/test_whatif_solver.py packages/ai-parrot-tools/tests/test_whatif_performance.py -q --timeout=45`

## Test Specification

| Assigned behavior | Module | Independent oracle / contract |
|---|---|---|
| `test_whatif_solver.py`: fijo + restricción | M4 | F04/F05/F15; presupuesto factible no suprime +10%; incumplido se explica; algoritmo no altera acciones fijas |
| `test_whatif_solver.py`: baseline y búsqueda completa/incompleta | M4 | F14; minimizar payroll jamás fuerza aumento; distinguir heurística, óptimo e inconcluso |
| `test_whatif_solver.py`: enteros y múltiples decisiones | M4 | Comparar contra enumeración independiente de espacios pequeños, incluidas combinaciones con intermedios inviables |
| `test_whatif_solver.py`: parámetros curados | M4 | Dominio host acota bindings; resolver cada acción una vez; candidato cero/offset explícito y ausencia de acumulación entre candidatos |
| `test_whatif_performance.py`: trabajo numérico/copia/limites | M4/M6 | Máximo 61 evaluaciones en fixture de 30 candidatos/3 decisiones; tabla/veredicto agregan cero evaluaciones |

Record evaluation counts plus median/percentiles/RSS for 1k/10k/100k frames in artifacts/logs/FEAT-1021/. Fixed resource/count assertions are gates; timing measurements are evidence, not machine-speed thresholds.

## Agent Instructions

1. Implement in the FEAT-1021 feature worktree, provisioned by sdd-start; never on dev. Read `sdd/specs/whatif-scenario-evolution.spec.md` and this task.
2. Confirm dependencies are done in `sdd/tasks/index/whatif-scenario-evolution.json`. Verify source contracts and dependency-created anchors before editing.
3. Modify only declared files; preserve changes from other tasks. This codebase is shared. Report genuine spec gaps rather than inventing public APIs.
4. Complete all blueprint behavior and run Validation Commands with the activated shared environment and appropriate package PYTHONPATH in the worktree. Store logs under artifacts/logs/FEAT-1021/.
5. Commit implementation files only, then use `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; do not manually move the task or claim unrun checks.
6. Commit only the resulting per-spec SDD state. Product implementation and validation remain future work at task-generation time.

## Completion Note

- Task: TASK-6395
- Feature: whatif-scenario-evolution
- Implementation SHA: 65d9e8a8be9b95dc1d377d3da1831d413b37a533
- Closed at (UTC): 2026-12-13T00:57:42+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 598s · Tokens: n/a |
