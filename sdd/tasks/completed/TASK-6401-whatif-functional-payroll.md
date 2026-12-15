# TASK-6401: Functional acceptance — WhatIf P0/P1/P2/P3 payroll and curated Python scenarios (payroll foundation)

**Feature**: FEAT-1021 — What-If Scenario Evolution — P0/P1/P2/P3
**Spec**: `sdd/specs/whatif-scenario-evolution.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (3–4h)
**Depends-on**: TASK-6400
**Assigned-to**: unassigned

## Context

Implement spec revision 0.2, module M10: Task obligatorio — pruebas funcionales P0/P1/P2/P3. Contract verified at `5620fd6bb24646aa1f5b361b51d585c18a98f334`.
These are implementation instructions, not completed feature validation. All normative spec constraints remain binding.

## Scope

**Ladder**: R7 · reuses DatasetManager real y pytest; N6/N7 · est. 0 (tests) LOC
Module row: serves G4/G5, AC15/AC16/AC19–AC23; new work: Pruebas, oráculos y fixtures curados importables.

Implement the first 13 rows of §4's functional matrix. This is the explicit independent M10 acceptance task; the following task extends the same file with all eight curated rows.

**NOT in scope**: files outside the table, undeclared public APIs/dependencies, external service writes, or changes to A2UI itself.

**Parallelism**: `parallel: true`. Tests the generated-tool/PandasAgent/legacy surface from TASK-6400, including its transitive models, runtime, projection and statistics; creates the functional test file.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/tests/test_whatif_functional.py` | CREATE | Independent core functional acceptance and local payroll fixtures |

## Codebase Contract (Anti-Hallucination)

Verified current signatures/anchors at `5620fd6bb24646aa1f5b361b51d585c18a98f334`. Planned imports are explicitly labeled; do not claim them present before their owning task lands.

### Verified Imports

```python
from __future__ import annotations  # existing dependency or Python stdlib; spec §7
import pandas as pd  # existing dependency or Python stdlib; spec §7
import pytest  # existing dependency or Python stdlib; spec §7
from typing import Mapping  # existing dependency or Python stdlib; spec §7
from parrot.tools.dataset_manager import DatasetManager  # verified source: packages/ai-parrot/src/parrot/tools/dataset_manager/__init__.py
from parrot_tools.whatif_toolkit import WhatIfToolkit, integrate_whatif_toolkit  # verified source: packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py
from parrot_tools.whatif import WhatIfTool  # verified source: packages/ai-parrot-tools/src/parrot_tools/whatif.py
```

### Existing Signatures to Use

- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:693`
  `class DatasetManager(AbstractToolkit):`
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_dataframe` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1395`
  `def DatasetManager.add_dataframe(self, name: str, df: pd.DataFrame, description: Optional[str]=None, metadata: Optional[Dict[str, Any]]=None, is_active: bool=True, computed_columns: Optional[List[Any]]=None, usage_guidance: Optional[Dict[str, List[str]]]=None) -> str:`
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_active_dataframes` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2781`
  `def DatasetManager.get_active_dataframes(self) -> Dict[str, pd.DataFrame]:`
- `sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit.get_tools` — `packages/ai-parrot/src/parrot/tools/toolkit.py:544`
  `def AbstractToolkit.get_tools(self, permission_context: Optional['PermissionContext']=None, resolver: Optional['AbstractPermissionResolver']=None) -> list[AbstractTool]:`
- `sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute` — `packages/ai-parrot/src/parrot/tools/abstract.py:1120`
  `async def AbstractTool.execute(self, *args, **kwargs) -> ToolResult:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit` — `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:169`
  `class WhatIfToolkit(AbstractToolkit):`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#integrate_whatif_toolkit` — `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:1173`
  `def integrate_whatif_toolkit(agent, dataset_manager: Optional[Any]=None, pandas_tool: Optional[Any]=None) -> WhatIfToolkit:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfTool` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:973`
  `class WhatIfTool(AbstractTool):`

### Does NOT Exist

- test_whatif_functional.py and payroll_by_department are absent before this task.
- Ignored evaluation probes are not required fixtures and must not be imported.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/tests/test_whatif_functional.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_dataframe",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_active_dataframes",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit.get_tools",
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#integrate_whatif_toolkit",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfTool"
  ]
}
```

## Implementation Notes

Use Pydantic v2, strict annotations/docstrings, black (120 columns), and repository Ruff rules. Keep helpers private or excluded from LLM tools. Complete every blueprint gap before delivery; no unfinished placeholders in product or test files.
All new code stays within existing dependencies (§7); no manifest/lock changes. Log technical failures without data rows, code or host paths in user-facing errors.

## Implementation Blueprint

Blueprint blocks are starting points only. MODIFY blocks show edits to existing classes/functions, never replacement of unrelated members or duplicate class declarations. Fill remaining behavior from the bounded criteria below.

### Steps (in order)

1. Build deterministic aggregate and employee fixtures inside the declared test file using real DatasetManager — no external credentials, fixtures or undeclared files.
2. Exercise describe/add/constraints/simulate/compare through generated tools using dictionary payloads, plus direct/quick/legacy parity — test the public flow an agent actually invokes.
3. Implement every core row of the acceptance matrix using arithmetic independent of MetricsCalculator/ScenarioResult.compare — cached engine output is not an oracle.
4. Retrieve catalog frames and assert rows/dtypes/derived values/base preservation alongside structured summaries — a reported number must be queryable afterward.
5. Interleave sessions/revisions and use real processes for at least one flow; verify failed registration — reject stale/cross-scope publication, not just wrong IDs.
6. Run the entire functional file without skip/xfail or solver mocks and save evidence — implementation defects must go to their owning tasks, not be patched here.

### `packages/ai-parrot-tools/tests/test_whatif_functional.py` (CREATE)

```python
"""Independent end-to-end WhatIf payroll acceptance; synthetic data only."""
from __future__ import annotations
import pandas as pd
import pytest
from typing import Mapping
from parrot.tools.dataset_manager import DatasetManager
from parrot_tools.whatif_toolkit import WhatIfToolkit, integrate_whatif_toolkit
from parrot_tools.whatif import WhatIfTool
pytestmark = pytest.mark.asyncio
def payroll_by_department() -> pd.DataFrame:
    """Independent fixed aggregate fixture: team A has ten employees and 30,000 monthly gross payroll."""

async def test_hire_two_aggregate_and_query_result() -> None:
    """Assert 12 people/36,000 payroll, unchanged other teams and agreement with the real catalog dataframe."""

async def test_hire_two_employee_rows_and_query_result() -> None:
    """Assert two distinct inserted entities, exact cost increase and unchanged original employees."""

async def test_infeasible_budget_preserves_requested_simulation() -> None:
    """Assert hypothetical values are preserved while budget feasibility is false with a specific violation."""

async def test_integer_hiring_budget_and_no_change_candidate() -> None:
    """Prove the maximal feasible integer against direct enumeration and include the zero-change candidate."""

async def test_temporal_hiring_costs_reconcile() -> None:
    """Reconcile prorated recurring cost, one-time onboarding and closing headcount across months."""

async def test_scenario_statistics_are_reproducible() -> None:
    """Use the same seed/snapshot twice and check equality of analytical outputs, not incidental run IDs."""

async def test_scope_and_revision_isolation() -> None:
    """Interleave two real catalogs/scopes and revisions; prohibit stale or cross-scope result publication."""
# FILL IN: all 13 core matrix rows; parameterize or add local tests for cases not named above — AC15.
```

**Why**: Independent core functional acceptance and local payroll fixtures. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### FILL IN checklist

- [ ] Build deterministic aggregate and employee fixtures inside the declared test file using real DatasetManager — no external credentials, fixtures or undeclared files.
- [ ] Exercise describe/add/constraints/simulate/compare through generated tools using dictionary payloads, plus direct/quick/legacy parity — test the public flow an agent actually invokes.
- [ ] Implement every core row of the acceptance matrix using arithmetic independent of MetricsCalculator/ScenarioResult.compare — cached engine output is not an oracle.
- [ ] Retrieve catalog frames and assert rows/dtypes/derived values/base preservation alongside structured summaries — a reported number must be queryable afterward.
- [ ] Interleave sessions/revisions and use real processes for at least one flow; verify failed registration — reject stale/cross-scope publication, not just wrong IDs.
- [ ] Run the entire functional file without skip/xfail or solver mocks and save evidence — implementation defects must go to their owning tasks, not be patched here.
- [ ] Re-verify edited anchors after dependencies, preserve prior implementations and remove every blueprint placeholder.
- [ ] Run the declared task validations and Black/Ruff for changed Python files; retain evidence in artifacts/logs/FEAT-1021/.

## Acceptance Criteria

- [ ] **AC15 (task-owned portion):** task funcional M10 existe como tarea independiente al descomponer y todos sus escenarios pasan sin mocks del motor, credenciales, xfail ni skips.
- [ ] **AC16 (task-owned portion):** Validation Contract completo pasa; Black/Ruff en archivos tocados; evidencia bajo `artifacts/logs/FEAT-1021/`. Pruebas existentes conservan cobertura y los asserts de presentación cambiados se actualizan con justificación.
- [ ] **AC05 (task-owned portion):** incrementos absolutos y dos altas por filas funcionan desde cero y con sueldos diferentes, sin modificar la base.
- [ ] **AC07 (task-owned portion):** simulación fija no omite acciones por límites factibles ni por algoritmo; presupuesto incumplido conserva impacto y declara violación (F04/F05/F15).
- [ ] **AC08 (task-owned portion):** optimización incluye cero decisiones, cumple dominio entero, no empeora frente a una base factible según objetivo normalizado, y solo declara óptimo cuando lo prueba (F14).
- [ ] **AC09 (task-owned portion):** ID único, fingerprint, revisiones, clonado, CAS, invalidación y comparación compatible; missing no equivale a cero; empates completos (F16/F17).
- [ ] **AC10 (task-owned portion):** registros solo en catálogo/scope de origen, limpieza de resultados propios, cuotas y TTL; error de publicación no inventa registro exitoso.
- [ ] **AC12 (task-owned portion):** abril–junio del fixture suma 17.400 extra, con onboarding una vez y cierre +2 headcount; restricciones por periodo y stock/flujo correctos.
- [ ] **AC13 (task-owned portion):** sensibilidad, Monte Carlo con seed y umbral entero/continuo usan métricas comunes, exponen muestras inválidas y son reproducibles según el contrato.
- [ ] **AC14 (task-owned portion):** integración idempotente por sesión, diez herramientas intencionadas y adaptador WhatIfTool mantienen entradas válidas, equivalencia numérica y respuesta legacy. Cambios deliberados se documentan y prueban, no se preservan bugs para satisfacer snapshots antiguos.
- [ ] All assigned test cases pass with independent assertions; no mandatory acceptance is skipped, xfailed or satisfied by a mocked solver.
- [ ] Black/Ruff pass for changed Python files; no undeclared public files, symbols or dependencies.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/test_whatif_functional.py -q --timeout=45`

## Test Specification

| Case | Synthetic inputs | Independent expected outcome |
|---|---|---|
| Contratar dos sobre agregado | A: headcount 10, payroll 30.000; B: 5 y 20.000; A +2 y +6.000 | A=12/36.000; B intacto; total payroll=56.000; ingresos sin cambio |
| Contratar dos con filas por empleado | A: 10 filas a 3.000; altas a 2.500 y 3.500 | 12 claves únicas, payroll 36.000, originales idénticos |
| Equipo inicialmente vacío | Agregado C con 0/0; +2 y +6.000 | C=2/6.000, sin división por cero para crear el cambio |
| Sueldos y carga explícitos | +6.000 bruto y carga ficticia 0,30 | +7.800 coste; encadenar coste → beneficio → margen y reconciliar todas las salidas |
| Presupuesto excedido | Base total 50.000; contratar +6.000; techo 55.000 | Resultado 56.000; `feasible=False`, exceso 1.000, ninguna afirmación de viable |
| Máximo entero | Base 30.000; coste por alta 3.000; techo 37.000; n∈[0,5] | n=2; payroll 36.000; n=3 no factible; n=0 también evaluado |
| Inviabilidad vs búsqueda incompleta | Techo inferior a base, solo incrementos; o presupuesto de evaluaciones corto | Estado de búsqueda y factibilidad honestos; ningún dataset de candidato inexistente |
| Temporalidad | A, 2 altas de 3.000/mes el 16-04-2027; onboarding 1.200 por alta; horizonte [2027-04-01, 2027-07-01) | Abril: +3.000 recurrente +2.400 único; mayo: +6.000; junio: +6.000; delta horizonte=17.400; stock final +2, no +6 |
| Personal parcial | Dos altas FTE=0,5 con salario FTE de 3.000 | +2 headcount, +1 FTE, +3.000 payroll mensual, solo con fórmula declarada |
| Revisión y consulta posterior | Simular, consultar dataframe real, editar y volver a simular | Coincidencia de cifras; revisión anterior conservada; resultado actual invalidado hasta nueva ejecución |
| Sensibilidad y Monte Carlo | Fórmula lineal de payroll/coste/beneficio; seed fijo; distribución uniforme conocida | Sensibilidad coincide con cálculo manual; arrays reproducibles; percentiles ordenados y probabilidad calculada con conteos |
| Sesiones concurrentes | Dos DatasetManager reales con mismo nombre `staff`, scopes distintos | Cada resultado solo en su catálogo; compare/get del scope ajeno falla sin enumerar IDs ajenos |
| Vía rápida/completa/legacy | Misma acción fija válida y mismas métricas | Totales y dataframe equivalentes; serialización distinta solo por contrato de presentación/IDs |

Use real DatasetManager and generated-tool dictionary payloads; inspect catalog frames after publication. No engine/registry/spawn monkeypatching, external APIs, credentials, skip or xfail. Coordinate concurrency with handshakes/events, not arbitrary sleeps. Preserve baseline content/dtypes and verify failure paths leave no new datasets.
Save full combined acceptance output at `artifacts/logs/FEAT-1021/functional-tests.log`. Scope this task to tests; send implementation failures to the owning module with the reproduced case.

## Agent Instructions

1. Implement in the FEAT-1021 feature worktree, provisioned by sdd-start; never on dev. Read `sdd/specs/whatif-scenario-evolution.spec.md` and this task.
2. Confirm dependencies are done in `sdd/tasks/index/whatif-scenario-evolution.json`. Verify source contracts and dependency-created anchors before editing.
3. Modify only declared files; preserve changes from other tasks. This codebase is shared. Report genuine spec gaps rather than inventing public APIs.
4. Complete all blueprint behavior and run Validation Commands with the activated shared environment and appropriate package PYTHONPATH in the worktree. Store logs under artifacts/logs/FEAT-1021/.
5. Commit implementation files only, then use `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; do not manually move the task or claim unrun checks.
6. Commit only the resulting per-spec SDD state. Product implementation and validation remain future work at task-generation time.

## Completion Note

- Task: TASK-6401
- Feature: whatif-scenario-evolution
- Implementation SHA: 432564df4c65fa11ac74494f59c83bc07ae52ece
- Closed at (UTC): 2026-12-13T03:34:52+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 2 · Duration: 1109s · Tokens: n/a |
