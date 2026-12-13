# TASK-6402: Functional acceptance — curated Python gates, spawn, versioning and bindings

**Feature**: FEAT-1021 — What-If Scenario Evolution — P0/P1/P2/P3
**Spec**: `sdd/specs/whatif-scenario-evolution.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (3–4h)
**Depends-on**: TASK-6401
**Assigned-to**: unassigned

## Context

Implement spec revision 0.2, module M10: Task obligatorio — pruebas funcionales P0/P1/P2/P3. Contract verified at `5620fd6bb24646aa1f5b361b51d585c18a98f334`.
These are implementation instructions, not completed feature validation. All normative spec constraints remain binding.

## Scope

**Ladder**: R7 · reuses DatasetManager real y pytest; N6/N7 · est. 0 (tests) LOC
Module row: serves G4/G5, AC15/AC16/AC19–AC23; new work: Pruebas, oráculos y fixtures curados importables.

Complete the final eight §4 functional rows and retain all predecessor tests. Tests only; report implementation failures to owners.

**NOT in scope**: files outside the table, undeclared public APIs/dependencies, external service writes, or changes to A2UI itself.

**Parallelism**: `parallel: true`. Consumes payroll fixtures and serializes test_whatif_functional.py after TASK-6401; extends the same acceptance file with real A2UI/spawn cases.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/tests/test_whatif_functional.py` | MODIFY | Complete all eight curated acceptance rows without weakening payroll tests |

## Codebase Contract (Anti-Hallucination)

Verified current signatures/anchors at `5620fd6bb24646aa1f5b361b51d585c18a98f334`. Planned imports are explicitly labeled; do not claim them present before their owning task lands.

### Verified Imports

```python
from typing import Mapping  # existing dependency or Python stdlib; spec §7
from pydantic import BaseModel, ConfigDict  # existing dependency or Python stdlib; spec §7
from parrot.outputs.a2ui.recipes.transformers import TransformerRegistry  # verified source: packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py
from parrot_tools.whatif import CuratedTransformRegistration  # verified source: packages/ai-parrot-tools/src/parrot_tools/whatif.py; CuratedTransformRegistration is planned in TASK-6394
```

### Existing Signatures to Use

- `sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#TransformerRegistry` — `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:63`
  `class TransformerRegistry:`
- `sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#TransformerRegistry.register` — `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:104`
  `def TransformerRegistry.register(self, name: str, func: TransformerFunc, *, requires_columns: dict[str, list[str]] | None=None, description: str='', params_schema: dict[str, Any] | None=None) -> RegisteredTransformer:`
- `sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#RegisteredTransformer.__call__` — `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:59`
  `def RegisteredTransformer.__call__(self, inputs: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:`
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

### Does NOT Exist

- CuratedTransformRegistration/list_transformers/runtime are created by prerequisite tasks; they are not current APIs.
- payroll.add_employees is test-registered trusted code, not a builtin.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/tests/test_whatif_functional.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#TransformerRegistry",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#TransformerRegistry.register",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#RegisteredTransformer.__call__",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_dataframe",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_active_dataframes",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit.get_tools",
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit"
  ]
}
```

## Implementation Notes

Use Pydantic v2, strict annotations/docstrings, black (120 columns), and repository Ruff rules. Keep helpers private or excluded from LLM tools. Complete every blueprint gap before delivery; no unfinished placeholders in product or test files.
All new code stays within existing dependencies (§7); no manifest/lock changes. Log technical failures without data rows, code or host paths in user-facing errors.

## Implementation Blueprint

Blueprint blocks are starting points only. MODIFY blocks show edits to existing classes/functions, never replacement of unrelated members or duplicate class declarations. Fill remaining behavior from the bounded criteria below.

### Steps (in order)

1. Add the declared top-level curated_payroll_catalog factory in the same file, using the real A2UI registry and deterministic synthetic functions — spawn must reconstruct it from an importable module.
2. Invoke allowed transforms through discovery and generated tools; assert the 12/36000 result, unchanged 10/30000 base and pinned metadata — a recipe name is not an engine builtin.
3. Test all forbidden references/params/alias/schema outputs and mutation-then-error/oversize behavior — no partial dataset or truncation can masquerade as success.
4. Coordinate real child execution with events/handshakes for revocation, timeout and recovery — do not monkeypatch registry, engine or spawn.
5. Verify code-version/digest changes, immutable history and explicit new-version selection — cached old code must never run under a changed identity.
6. Validate integer count search, seeded salary samples, temporal 17400 and source=result no-replay against direct arithmetic — run the full combined functional suite and save functional-tests.log.

### `packages/ai-parrot-tools/tests/test_whatif_functional.py` (MODIFY)

**Dependency-created edit site:** `packages/ai-parrot-tools/tests/test_whatif_functional.py` is absent at planning HEAD. TASK-6401 creates it with anchor `def payroll_by_department() -> pd.DataFrame:` (expected occurrences: 1).
Before editing, run `grep -Fxc` for that exact anchor after the dependency lands; record the actual line/count in this task. Stop on zero or ambiguous matches. This is a prospective contract, not fabricated verification.

```python
# MODIFY dependency-created anchor: def payroll_by_department() -> pd.DataFrame:
# FILL IN: verify actual anchor count after dependency completion before editing.
from typing import Mapping
from pydantic import BaseModel, ConfigDict
from parrot.outputs.a2ui.recipes.transformers import TransformerRegistry
from parrot_tools.whatif import CuratedTransformRegistration
def curated_payroll_catalog() -> Mapping[str, CuratedTransformRegistration]:
    """Top-level spawn-importable test factory using the real A2UI registry and deterministic payroll functions."""

async def test_curated_hiring_matches_catalog_and_preserves_base() -> None:
    """Discover/invoke an allowed transform through tools and assert 12 people/36,000 payroll and unchanged base."""

async def test_curated_failure_and_oversize_are_atomic() -> None:
    """Mutation-then-error and over-limit output leave baseline/history/catalog intact; never publish truncation."""

async def test_curated_scope_revocation_and_version_pinning() -> None:
    """Reject foreign/revoked names and code drift, including before publication; preserve historical provenance."""

async def test_curated_spawn_timeout_and_recovery() -> None:
    """Resolve the factory in a real child, terminate timed-out work and run the next job without leaked capacity."""

async def test_curated_parameter_search_and_sampling() -> None:
    """Check integer optimum, seeded samples and temporal projection against independent arithmetic without compounding."""
# FILL IN: complete all eight curated matrix rows, including gate variants — AC19–AC23.
```

**Why**: Complete all eight curated acceptance rows without weakening payroll tests. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### FILL IN checklist

- [ ] Add the declared top-level curated_payroll_catalog factory in the same file, using the real A2UI registry and deterministic synthetic functions — spawn must reconstruct it from an importable module.
- [ ] Invoke allowed transforms through discovery and generated tools; assert the 12/36000 result, unchanged 10/30000 base and pinned metadata — a recipe name is not an engine builtin.
- [ ] Test all forbidden references/params/alias/schema outputs and mutation-then-error/oversize behavior — no partial dataset or truncation can masquerade as success.
- [ ] Coordinate real child execution with events/handshakes for revocation, timeout and recovery — do not monkeypatch registry, engine or spawn.
- [ ] Verify code-version/digest changes, immutable history and explicit new-version selection — cached old code must never run under a changed identity.
- [ ] Validate integer count search, seeded salary samples, temporal 17400 and source=result no-replay against direct arithmetic — run the full combined functional suite and save functional-tests.log.
- [ ] Re-verify edited anchors after dependencies, preserve prior implementations and remove every blueprint placeholder.
- [ ] Run the declared task validations and Black/Ruff for changed Python files; retain evidence in artifacts/logs/FEAT-1021/.

## Acceptance Criteria

- [ ] **AC15 (task-owned portion):** task funcional M10 existe como tarea independiente al descomponer y todos sus escenarios pasan sin mocks del motor, credenciales, xfail ni skips.
- [ ] **AC16 (task-owned portion):** Validation Contract completo pasa; Black/Ruff en archivos tocados; evidencia bajo `artifacts/logs/FEAT-1021/`. Pruebas existentes conservan cobertura y los asserts de presentación cambiados se actualizan con justificación.
- [ ] **AC19 (task-owned portion):** `python_transform` referencia una función host registrada en A2UI por nombre/versión y params tipados; `list_transformers` y todas las vías de invocación aplican allowlist del scope, default deny y revocación. Ningún payload puede registrar/importar/ejecutar código fuente ni elegir el digest.
- [ ] **AC20 (task-owned portion):** contratación curada produce 12 empleados/36.000 y delta 6.000; baseline intacto, métricas/publicación coherentes, errores/salidas inválidas o excesivas descartan el lote sin truncar y sin efectos parciales.
- [ ] **AC21 (task-owned portion):** hijo spawn reconstruye registros autorizados, verifica versión/digest/contrato y ejecuta bajo timeout/cancelación; tras fallo libera capacidad y no publica resultados tardíos. El contrato no presenta procesos como sandbox de código no confiable.
- [ ] **AC22 (task-owned portion):** params/referencias versionan la definición; código/contrato/entorno forman parte de procedencia y caché. Cambio de digest bajo la misma versión falla, versión retirada no hace fallback, y históricos permanecen legibles sin reejecutar código.
- [ ] **AC23 (task-owned portion):** optimización/sensibilidad/Monte Carlo validan bindings y dominios declarados, ejecutan una sola secuencia por candidato/muestra sin acumulación y conservan semillas/procedencia. Proyección curada reproduce 17.400 y analizar un resultado no duplica contrataciones.
- [ ] All assigned test cases pass with independent assertions; no mandatory acceptance is skipped, xfailed or satisfied by a mocked solver.
- [ ] Black/Ruff pass for changed Python files; no undeclared public files, symbols or dependencies.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/test_whatif_functional.py -q --timeout=45`

## Test Specification

| Case | Synthetic inputs | Independent expected outcome |
|---|---|---|
| Contratación Python curada | 10 empleados de 3.000; registro test `payroll.add_employees`, count=2 y salario=3.000 | 12 claves únicas/36.000, delta 6.000; base 10/30.000 intacta; resultado real del catálogo coincide; versión/digest/params presentes |
| Gate curado | Payloads con código/rutas, nombre desconocido/no permitido, versión errónea, count no entero, alias/columna faltante y salida inválida | Rechazo identificado; sin ejecución indebida ni publicación; descubrimiento muestra solo registros permitidos y schema correcto |
| Atomicidad curada | Función que muta su input y falla; otra devuelve más filas/bytes que el límite | Baseline/historial intactos, ningún dataset nuevo ni éxito parcial; exceso rechazado sin truncar |
| Scope y revocación | Dos scopes y allowlists distintas; revocar mientras un hijo está activo | Ni descubrimiento ni ejecución cruzados; revocación impide publicación tardía sin revelar otros nombres |
| Código versionado | Ejecutar v1; cambiar params; cambiar digest bajo v1; después registrar v2 | Revisión/caché invalidada; v1 con digest distinto rechazada; v2 exige edición explícita; historial conserva identidad original |
| Spawn y recuperación | Fábrica de módulo, proceso nuevo, función con handshake que excede timeout, trabajo válido posterior | Registro resuelto sin memoria del padre, timeout termina/recolecta hijo; trabajo siguiente finaliza y no publica el anterior |
| Optimización curada | Binding count=n entero n∈[0,5], salario=3.000, base=30.000, techo=37.000 | Óptimo n=2/payroll=36.000; función count=0 conserva base; cada candidato se calcula desde las mismas 10 filas |
| Análisis y calendario curados | count=2, semilla fija para salario muestreado; fechas/onboarding del fixture temporal | Cada muestra payroll=30.000+2×salario; repetición idéntica; con salario fijo 3.000 delta temporal=17.400; source=result no vuelve a contratar |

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

- Task: TASK-6402
- Feature: whatif-scenario-evolution
- Implementation SHA: 186b576fd1e52c49728a5caa4b4aaedf3ea1a876
- Closed at (UTC): 2026-12-13T03:56:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 879.5s · Tokens: n/a |
