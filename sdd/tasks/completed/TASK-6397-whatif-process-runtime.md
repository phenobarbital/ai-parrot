# TASK-6397: Spawn runtime, curated catalog reconstruction and cancellation

**Feature**: FEAT-1021 — What-If Scenario Evolution — P0/P1/P2/P3
**Spec**: `sdd/specs/whatif-scenario-evolution.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (3–4h)
**Depends-on**: TASK-6396
**Assigned-to**: unassigned

## Context

Implement spec revision 0.2, module M6: Ejecución CPU y cancelación P2. Contract verified at `5620fd6bb24646aa1f5b361b51d585c18a98f334`.
These are implementation instructions, not completed feature validation. All normative spec constraints remain binding.

## Scope

**Ladder**: R7 · reuses `multiprocessing`, `asyncio`; patrón spawn en `local_embedding.py:90`; N5/N7 · est. 220 LOC
Module row: serves G2/G5, AC11/AC21; new work: Trabajo aislado, reconstrucción del catálogo curado, cancelación y cola.

Implement spawn lifecycle and wire toolkit simulation. Statistical analyze is added by M8. Processes bound resources and are not a security sandbox.

**NOT in scope**: files outside the table, undeclared public APIs/dependencies, external service writes, or changes to A2UI itself.

**Parallelism**: `parallel: true`. Consumes scoped dispatch/publication from TASK-6396 and curated policy transitively; serializes whatif_toolkit.py and creates ScenarioRuntime.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/whatif_runtime.py` | CREATE | Bounded job-level process runtime |
| `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py` | MODIFY | Private runtime dispatch and lifecycle cleanup |
| `packages/ai-parrot-tools/tests/test_whatif_runtime.py` | CREATE | Behavioral tests and independent oracles |
| `packages/ai-parrot-tools/tests/test_whatif_lifecycle.py` | MODIFY | Make curated-config test visible to spawned children (orchestrator-approved scope extension) |

## Codebase Contract (Anti-Hallucination)

Verified current signatures/anchors at `5620fd6bb24646aa1f5b361b51d585c18a98f334`. Planned imports are explicitly labeled; do not claim them present before their owning task lands.

### Verified Imports

```python
from __future__ import annotations  # existing dependency or Python stdlib; spec §7
from typing import Any, Callable, Mapping  # existing dependency or Python stdlib; spec §7
import pandas as pd  # existing dependency or Python stdlib; spec §7
from parrot_tools.whatif import CuratedTransformRegistration, ScenarioResult, WhatIfObjective, WhatIfConstraint  # verified source: packages/ai-parrot-tools/src/parrot_tools/whatif.py; CuratedTransformRegistration is planned in TASK-6394
from parrot_tools.whatif_models import ExecutionLimits, ScenarioDefinition, TransformProvenance  # planned contract: TASK-6392 creates packages/ai-parrot-tools/src/parrot_tools/whatif_models.py; verify after prerequisites
from parrot_tools.whatif_runtime import ScenarioRuntime  # planned contract: TASK-6397 creates packages/ai-parrot-tools/src/parrot_tools/whatif_runtime.py; verify after prerequisites
from parrot_tools.toolkit import AbstractToolkit  # verified source: packages/ai-parrot-tools/src/parrot_tools/toolkit.py
import pytest  # existing dependency or Python stdlib; spec §7
from parrot_tools.whatif_models import ExecutionLimits  # planned contract: TASK-6392 creates packages/ai-parrot-tools/src/parrot_tools/whatif_models.py; verify after prerequisites
```

### Existing Signatures to Use

- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioResult` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:113`
  `class ScenarioResult:`
  Existing fields: `scenario_name: str`; `base_df: pd.DataFrame`; `result_df: pd.DataFrame`; `actions: List[Action]`; `optimizer: 'ScenarioOptimizer'`; `calculator: 'MetricsCalculator'`.
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL.solve` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:792`
  `def WhatIfDSL.solve(self, max_actions: int=5, algorithm: str='greedy') -> ScenarioResult:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit.simulate` — `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:679`
  `async def WhatIfToolkit.simulate(self, scenario_id: str, algorithm: str='greedy', max_actions: int=5) -> str:`
- `sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit._close` — `packages/ai-parrot/src/parrot/tools/toolkit.py:451`
  `async def AbstractToolkit._close(self) -> None:`
- `sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#TransformerRegistry.get` — `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:148`
  `def TransformerRegistry.get(self, name: str) -> RegisteredTransformer:`
- `sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#RegisteredTransformer.__call__` — `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:59`
  `def RegisteredTransformer.__call__(self, inputs: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:`

### Does NOT Exist

- whatif_runtime.py and ScenarioRuntime do not exist; created here.
- No run_scenario_job API exists or is authorized as a new public interface.
- The embeddings ProcessPoolExecutor is not a reusable cancelable scenario runtime.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/whatif_runtime.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/test_whatif_runtime.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioResult",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL.solve",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit.simulate",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit._close",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#TransformerRegistry.get",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#RegisteredTransformer.__call__"
  ]
}
```

## Implementation Notes

Use Pydantic v2, strict annotations/docstrings, black (120 columns), and repository Ruff rules. Keep helpers private or excluded from LLM tools. Complete every blueprint gap before delivery; no unfinished placeholders in product or test files.
All new code stays within existing dependencies (§7); no manifest/lock changes. Log technical failures without data rows, code or host paths in user-facing errors.

### Contract: P2 execution and budgets

- Una evaluación de métricas por candidato se comparte con objetivos y restricciones. Reutilizar DAG y máscaras mientras la base y selectores no cambien; invalidar al insertar/eliminar filas. Materializar el resultado final una vez, sin recalcular desde la tabla o el veredicto.
- `ExecutionLimits`: `max_evaluations=10000`, `timeout_s=30`, `max_rows=1000000`, `max_input_bytes=268435456`, `max_workers=1`, `queue_size=4`. Límites positivos, internos y configurables por el host; la entrada LLM solo puede reducirlos. Estimar combinaciones antes de ejecutar, generar grupos compatibles directamente y detener por contador o deadline. Si el espacio excede el presupuesto, `SEARCH_SPACE_LIMIT` exige restringirlo o elegir explícitamente greedy; no cambiar de algoritmo silenciosamente.
- Todas las llamadas async a simulación/estadísticas despachan el trabajo CPU a procesos `spawn`; mantener la DSL síncrona para uso programático. Un proceso activo por toolkit y cola limitada, sin pasar catálogo, agente o credenciales al hijo. El límite de entrada se valida antes de serializar.
- No confiar en `Future.cancel()` para detener procesos en Python 3.12. Usar un proceso dedicado al trabajo, canal acotado y señal de cancelación, con polling async; deadline/cancelación terminan el proceso, lo recolectan y liberan recursos. No crear un executor nuevo por candidato. `_close` cancela/recolecta trabajos y llama `super()._close()`.
- El resultado del hijo es calculado internamente; no aceptar pickle aportado por usuarios. Errores del proceso se normalizan a `WORKER_FAILED`/`TIMEOUT`; no publicar resultados de un trabajo cancelado ni mutar la base.

## Implementation Blueprint

Blueprint blocks are starting points only. MODIFY blocks show edits to existing classes/functions, never replacement of unrelated members or duplicate class declarations. Fill remaining behavior from the bounded criteria below.

### Steps (in order)

1. Create a lazy ScenarioRuntime with validated host configuration and importable zero-argument module factory — reject closures/lambdas at configuration without starting a worker.
2. Validate input rows/bytes and capture authorized descriptors before enqueueing — no catalog, agent or host credentials are job arguments.
3. Spawn one dedicated process per job, rebuild the catalog once and verify name/version/code/contract identity — never depend on an inherited singleton or execute payload-supplied code.
4. Use a bounded channel and async polling with deadline/cancellation; terminate and reap before releasing capacity — Future.cancel alone does not stop CPU work.
5. Wire simulate through the private runtime seam, preserve M5 CAS/revocation and implement idempotent _close calling super — children never register datasets.
6. Use real child handshakes, PID checks, parent heartbeat and queue saturation tests — verify recovery after timeout and no late publication.

### `packages/ai-parrot-tools/src/parrot_tools/whatif_runtime.py` (CREATE)

```python
"""Bounded spawn execution for trusted WhatIf jobs."""
from __future__ import annotations
from typing import Any, Callable, Mapping
import pandas as pd
from parrot_tools.whatif import CuratedTransformRegistration, ScenarioResult, WhatIfObjective, WhatIfConstraint
from parrot_tools.whatif_models import ExecutionLimits, ScenarioDefinition, TransformProvenance
class ScenarioRuntime:
    """Bound CPU work and cleanup; do not pass catalogs/credentials as arguments; this is not a security sandbox."""
    def __init__(self, limits: ExecutionLimits, *,
                 transform_catalog_factory: Callable[[], Mapping[str, CuratedTransformRegistration]] | None = None) -> None:
        """Validate the host factory's importability; create lazy state without spawning at construction time."""
    async def run(self, df: pd.DataFrame, definition: ScenarioDefinition, *,
                  objectives: list[WhatIfObjective], constraints: list[WhatIfConstraint],
                  algorithm: str, max_actions: int,
                  authorized_transforms: tuple[TransformProvenance, ...] = ()) -> ScenarioResult:
        """Rebuild/verify approved transforms, run copied snapshot and reap on cancellation, deadline or failure."""
    async def close(self) -> None:
        """Cancel/reap active work and drain queued jobs; remain safe on repeated calls."""
```

**Why**: Bounded job-level process runtime. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py` (MODIFY)

Verified anchor: `class WhatIfToolkit(AbstractToolkit):` at `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:169`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor: class WhatIfToolkit(AbstractToolkit):
# occurrences: 1; verified at packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:169
from parrot_tools.whatif_runtime import ScenarioRuntime
from parrot_tools.toolkit import AbstractToolkit
class WhatIfToolkit(AbstractToolkit):
    async def _close(self) -> None:
        """Release owned runtime/jobs and snapshots, then await the inherited lifecycle hook."""
# FILL IN: connect existing simulate to runtime.run with captured descriptors — AC11/AC21.
```

**Why**: Private runtime dispatch and lifecycle cleanup. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/tests/test_whatif_runtime.py` (CREATE)

```python
"""Behavioral acceptance for runtime; complete bounded cases before delivery."""
from __future__ import annotations
import pandas as pd
import pytest
from parrot_tools.whatif_runtime import ScenarioRuntime
from parrot_tools.whatif_models import ExecutionLimits

@pytest.mark.asyncio
async def test_real_spawn_heartbeat_timeout_cancel_and_recovery() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

@pytest.mark.asyncio
async def test_bounded_queue_and_idempotent_close() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

@pytest.mark.asyncio
async def test_child_reconstructs_and_verifies_curated_catalog() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.
```

**Why**: Behavioral tests and independent oracles. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### FILL IN checklist

- [ ] Create a lazy ScenarioRuntime with validated host configuration and importable zero-argument module factory — reject closures/lambdas at configuration without starting a worker.
- [ ] Validate input rows/bytes and capture authorized descriptors before enqueueing — no catalog, agent or host credentials are job arguments.
- [ ] Spawn one dedicated process per job, rebuild the catalog once and verify name/version/code/contract identity — never depend on an inherited singleton or execute payload-supplied code.
- [ ] Use a bounded channel and async polling with deadline/cancellation; terminate and reap before releasing capacity — Future.cancel alone does not stop CPU work.
- [ ] Wire simulate through the private runtime seam, preserve M5 CAS/revocation and implement idempotent _close calling super — children never register datasets.
- [ ] Use real child handshakes, PID checks, parent heartbeat and queue saturation tests — verify recovery after timeout and no late publication.
- [ ] Re-verify edited anchors after dependencies, preserve prior implementations and remove every blueprint placeholder.
- [ ] Run the declared task validations and Black/Ruff for changed Python files; retain evidence in artifacts/logs/FEAT-1021/.

## Acceptance Criteria

- [ ] **AC11 (task-owned portion):** CPU en proceso, cola y búsqueda acotadas, cancelación real y cierre limpio; fixture 30 candidatos/3 decisiones ≤61 evaluaciones; renderizado añade cero evaluaciones. Registrar mediana/percentiles y memoria para 1k/10k/100k filas sin convertir tiempos locales en SLA.
- [ ] **AC21 (task-owned portion):** hijo spawn reconstruye registros autorizados, verifica versión/digest/contrato y ejecuta bajo timeout/cancelación; tras fallo libera capacidad y no publica resultados tardíos. El contrato no presenta procesos como sandbox de código no confiable.
- [ ] **AC19 (task-owned portion):** `python_transform` referencia una función host registrada en A2UI por nombre/versión y params tipados; `list_transformers` y todas las vías de invocación aplican allowlist del scope, default deny y revocación. Ningún payload puede registrar/importar/ejecutar código fuente ni elegir el digest.
- [ ] **AC18 (task-owned portion):** no se añaden archivos públicos, símbolos ni dependencias fuera del contrato de §3/§6/§7; los cuatro bloques P0–P3 están entregados.
- [ ] All assigned test cases pass with independent assertions; no mandatory acceptance is skipped, xfailed or satisfied by a mocked solver.
- [ ] Black/Ruff pass for changed Python files; no undeclared public files, symbols or dependencies.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/test_whatif_runtime.py -q --timeout=45`

## Test Specification

| Assigned behavior | Module | Independent oracle / contract |
|---|---|---|
| `test_whatif_runtime.py`: proceso real/timeout/cancelación | M6 | Worker ejecuta en PID distinto; no quedan procesos tras cancelación/cierre ni se publican resultados tardíos |
| `test_whatif_runtime.py`: responsiveness/cola/revisión | M6 | Handshake del hijo + heartbeat del padre demuestra avance concurrente; cola llena se rechaza; CAS impide publicar ejecución obsoleta |
| `test_whatif_runtime.py`: catálogo curado en spawn | M6 | Fábrica importable reconstruida en hijo; closures rechazadas; discrepancia padre/hijo de digest/contrato falla; timeout también incluye fábrica/función |

## Agent Instructions

1. Implement in the FEAT-1021 feature worktree, provisioned by sdd-start; never on dev. Read `sdd/specs/whatif-scenario-evolution.spec.md` and this task.
2. Confirm dependencies are done in `sdd/tasks/index/whatif-scenario-evolution.json`. Verify source contracts and dependency-created anchors before editing.
3. Modify only declared files; preserve changes from other tasks. This codebase is shared. Report genuine spec gaps rather than inventing public APIs.
4. Complete all blueprint behavior and run Validation Commands with the activated shared environment and appropriate package PYTHONPATH in the worktree. Store logs under artifacts/logs/FEAT-1021/.
5. Commit implementation files only, then use `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; do not manually move the task or claim unrun checks.
6. Commit only the resulting per-spec SDD state. Product implementation and validation remain future work at task-generation time.

## Completion Note

- Task: TASK-6397
- Feature: whatif-scenario-evolution
- Implementation SHA: 2dc08aa71e32b5922dda2481b5b60aa23821ce9b
- Closed at (UTC): 2026-12-13T02:22:28+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 3 (two empty, hook blocked Bash) · Duration: 2156s · Tokens: n/a |
