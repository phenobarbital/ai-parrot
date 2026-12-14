# TASK-6400: PandasAgent session wiring and legacy compatibility

**Feature**: FEAT-1021 — What-If Scenario Evolution — P0/P1/P2/P3
**Spec**: `sdd/specs/whatif-scenario-evolution.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (3–4h)
**Depends-on**: TASK-6399
**Assigned-to**: unassigned

## Context

Implement spec revision 0.2, module M9: Integración PandasAgent y API anterior P2. Contract verified at `5620fd6bb24646aa1f5b361b51d585c18a98f334`.
These are implementation instructions, not completed feature validation. All normative spec constraints remain binding.

## Scope

**Ladder**: R7 · reuses `integrate_whatif_toolkit` — `whatif_toolkit.py:1173`; `data.py:848/694`; N4/N7 · est. 120 LOC
Module row: serves G2/G5, AC14/AC19; new work: Adaptador legacy y wiring host por sesión.

Own only assigned wiring and intentional compatibility migrations. Do not modify ToolManager, clients/base.py, authorization infrastructure or dependency manifests.

**NOT in scope**: files outside the table, undeclared public APIs/dependencies, external service writes, or changes to A2UI itself.

**Parallelism**: `parallel: true`. Consumes analyze_scenario and the complete ten-tool surface from TASK-6399; its ancestor path includes prior whatif.py/toolkit writers, so integration is serialized.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | Default toolkit and dynamic session providers |
| `packages/ai-parrot-tools/src/parrot_tools/whatif.py` | MODIFY | WhatIfTool compatibility adapter |
| `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py` | MODIFY | Idempotent integration and prompt |
| `packages/ai-parrot/tests/unit/bots/test_whatif_toolkit_wiring.py` | CREATE | Session wiring acceptance |
| `packages/ai-parrot-tools/tests/test_whatif_result_registration.py` | MODIFY | Returned unique dataset IDs |
| `packages/ai-parrot-tools/tests/test_whatif_integration.py` | MODIFY | Ten-tool contract and prompt idempotency |
| `examples/data/whatif_scenario_e2e.py` | MODIFY | Atomic batches and returned IDs in runnable example |

## Codebase Contract (Anti-Hallucination)

Verified current signatures/anchors at `5620fd6bb24646aa1f5b361b51d585c18a98f334`. Planned imports are explicitly labeled; do not claim them present before their owning task lands.

### Verified Imports

```python
from typing import Any  # existing dependency or Python stdlib; spec §7
from parrot_tools.abstract import AbstractTool, ToolResult  # verified source: packages/ai-parrot-tools/src/parrot_tools/abstract.py
from __future__ import annotations  # existing dependency or Python stdlib; spec §7
from typing import Any, Callable, Mapping  # existing dependency or Python stdlib; spec §7
import pandas as pd  # existing dependency or Python stdlib; spec §7
from parrot_tools.whatif import CuratedTransformRegistration  # verified source: packages/ai-parrot-tools/src/parrot_tools/whatif.py; CuratedTransformRegistration is planned in TASK-6394
from parrot.tools.abstract import AbstractTool  # verified source: packages/ai-parrot/src/parrot/tools/abstract.py
from parrot_tools.whatif_toolkit import integrate_whatif_toolkit  # verified source: packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py
import pytest  # existing dependency or Python stdlib; spec §7
from parrot.bots.data import PandasAgent  # verified source: packages/ai-parrot/src/parrot/bots/data.py
from parrot.tools.dataset_manager import DatasetManager  # verified source: packages/ai-parrot/src/parrot/tools/dataset_manager/__init__.py
```

### Existing Signatures to Use

- `sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._bound_session_dataset_manager` — `packages/ai-parrot/src/parrot/bots/data.py:670`
  `def PandasAgent._bound_session_dataset_manager(self) -> Optional[DatasetManager]:`
- `sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.session_dataset_manager_scope` — `packages/ai-parrot/src/parrot/bots/data.py:694`
  `def PandasAgent.session_dataset_manager_scope(self, dm: DatasetManager) -> Iterator[DatasetManager]:`
- `sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._get_default_tools` — `packages/ai-parrot/src/parrot/bots/data.py:848`
  `def PandasAgent._get_default_tools(self, tools: list=None, use_tools: bool=True) -> List[AbstractTool]:`
- `sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._get_python_pandas_tool` — `packages/ai-parrot/src/parrot/bots/data.py:3162`
  `def PandasAgent._get_python_pandas_tool(self) -> Optional[PythonPandasTool]:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#integrate_whatif_toolkit` — `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:1173`
  `def integrate_whatif_toolkit(agent, dataset_manager: Optional[Any]=None, pandas_tool: Optional[Any]=None) -> WhatIfToolkit:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#inject_whatif_system_prompt` — `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:1112`
  `def inject_whatif_system_prompt(agent: Any, prompt: str=WHATIF_TOOLKIT_SYSTEM_PROMPT) -> Optional[str]:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfTool` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:973`
  `class WhatIfTool(AbstractTool):`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfTool._execute` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:1058`
  `async def WhatIfTool._execute(self, **kwargs) -> ToolResult:`
- `sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit.get_tools` — `packages/ai-parrot/src/parrot/tools/toolkit.py:544`
  `def AbstractToolkit.get_tools(self, permission_context: Optional['PermissionContext']=None, resolver: Optional['AbstractPermissionResolver']=None) -> list[AbstractTool]:`
- `sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute` — `packages/ai-parrot/src/parrot/tools/abstract.py:1120`
  `async def AbstractTool.execute(self, *args, **kwargs) -> ToolResult:`

### Does NOT Exist

- enable_scenarios currently registers the old WhatIfTool, not WhatIfToolkit.
- Current integrate_whatif_toolkit has no factory/allowlist arguments or populated-toolkit reconfiguration guard.
- Context scope uses `packages/ai-parrot/src/parrot/observability/context.py:72/74/80/85`: current_user_id/current_session_id/current_memory_key_id/current_tenant. These are host ContextVars, never tool payload fields.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/data.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/whatif.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/bots/test_whatif_toolkit_wiring.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/tests/test_whatif_result_registration.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/test_whatif_integration.py",
      "action": "MODIFY"
    },
    {
      "path": "examples/data/whatif_scenario_e2e.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._bound_session_dataset_manager",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.session_dataset_manager_scope",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._get_default_tools",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._get_python_pandas_tool",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#integrate_whatif_toolkit",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#inject_whatif_system_prompt",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfTool",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfTool._execute",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit.get_tools",
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool.execute"
  ]
}
```

## Implementation Notes

Use Pydantic v2, strict annotations/docstrings, black (120 columns), and repository Ruff rules. Keep helpers private or excluded from LLM tools. Complete every blueprint gap before delivery; no unfinished placeholders in product or test files.
All new code stays within existing dependencies (§7); no manifest/lock changes. Log technical failures without data rows, code or host paths in user-facing errors.

registrar el toolkit una sola vez; proveedores por invocación y configuración host del catálogo curado; adaptador legacy usa el mismo motor y resume `ScenarioSummary` con claves antiguas. Inyectar prompt de supuestos/modos y descubrimiento curado sin registrar helpers como herramientas. `enable_scenarios=True` por sí solo no habilita transformadores. `integrate_whatif_toolkit` admite configurar el toolkit ya creado si no contiene escenarios; con escenarios existentes, rechazar cambiar fábrica/proveedor y conservar configuración. Repetir integración con las mismas dependencias sigue siendo idempotente; omitir los nuevos argumentos no borra una configuración existente.

## Implementation Blueprint

Blueprint blocks are starting points only. MODIFY blocks show edits to existing classes/functions, never replacement of unrelated members or duplicate class declarations. Fill remaining behavior from the bounded criteria below.

### Steps (in order)

1. Replace the enable_scenarios default registration with the integrated toolkit while preserving deferred router and active session behavior — exactly ten intentional tools must be exposed.
2. Resolve DatasetManager/REPL and trusted context providers on each invocation, including post-await publication — shared agents must not capture another session's data.
3. Keep WhatIfTool import/name/zero-argument constructor/ToolResult through a local-import adapter to the common pipeline — avoid a toolkit-to-whatif import cycle.
4. Make integrate_whatif_toolkit idempotent; allow host curated configuration only before scenarios exist and retain omitted configuration — enable_scenarios alone remains default deny.
5. Update the prompt and the explicitly assigned registration/integration/example assertions — preserve mathematics, failure and actual-registration checks while migrating IDs/atomicity/tool counts.
6. Test generated tool schema and execution, interleaved catalogs/REPLs, repeated integration and legacy parity — no provider calls or credentials are required.

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)

Verified anchor: `    def _get_default_tools(self, tools: list = None, use_tools: bool = True) -> List[AbstractTool]:` at `packages/ai-parrot/src/parrot/bots/data.py:848`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor:     def _get_default_tools(self, tools: list = None, use_tools: bool = True) -> List[AbstractTool]:
# occurrences: 1; verified at packages/ai-parrot/src/parrot/bots/data.py:848
from parrot.tools.abstract import AbstractTool
from parrot_tools.whatif_toolkit import integrate_whatif_toolkit
class PandasAgent:
    def _get_default_tools(self, tools: list | None = None, use_tools: bool = True) -> list[AbstractTool]:
        """Use WhatIfToolkit for enable_scenarios; preserve router/session behavior and avoid duplicate legacy tools."""
```

**Why**: Default toolkit and dynamic session providers. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/src/parrot_tools/whatif.py` (MODIFY)

Verified anchor: `class WhatIfDSL:` at `packages/ai-parrot-tools/src/parrot_tools/whatif.py:413`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor: class WhatIfDSL:
# occurrences: 1; verified at packages/ai-parrot-tools/src/parrot_tools/whatif.py:413
from typing import Any
from parrot_tools.abstract import AbstractTool, ToolResult
class WhatIfTool(AbstractTool):
    async def _execute(self, **kwargs: Any) -> ToolResult:
        """Adapt legacy input to the common pipeline and preserve success/result/error response shape."""
```

**Why**: WhatIfTool compatibility adapter. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py` (MODIFY)

Verified anchor: `class WhatIfToolkit(AbstractToolkit):` at `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:169`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor: class WhatIfToolkit(AbstractToolkit):
# occurrences: 1; verified at packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:169
from __future__ import annotations
from typing import Any, Callable, Mapping
import pandas as pd
from parrot_tools.whatif import CuratedTransformRegistration
def integrate_whatif_toolkit(agent: Any, dataset_manager: Any = None, pandas_tool: Any = None, *,
                            transform_catalog_factory: Callable[[], Mapping[str, CuratedTransformRegistration]] | None = None,
                            allowed_transformers_provider: Callable[[], frozenset[str]] | None = None) -> WhatIfToolkit:
    """Wire trusted providers and ten tools once; reject reconfiguration of a populated toolkit (§2/§3)."""
```

**Why**: Idempotent integration and prompt. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot/tests/unit/bots/test_whatif_toolkit_wiring.py` (CREATE)

```python
"""WhatIf/PandasAgent session and compatibility wiring acceptance."""
from __future__ import annotations
import pandas as pd
import pytest
from parrot.bots.data import PandasAgent
from parrot.tools.dataset_manager import DatasetManager
from parrot_tools.whatif_toolkit import integrate_whatif_toolkit
@pytest.mark.asyncio
async def test_ten_tools_session_providers_and_legacy_parity() -> None:
    """Verify single registration, active catalogs/REPLs and equivalent legacy numeric results."""
    # FILL IN: generated tool calls and interleaved sessions — AC14/AC19.
def test_curated_host_reconfiguration_rules() -> None:
    """Verify empty-only reconfiguration, idempotency and default-deny enable_scenarios."""
    # FILL IN: reject changes after scenarios exist; omitted args retain config — §3 M9.
```

**Why**: Session wiring acceptance. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/tests/test_whatif_result_registration.py` (MODIFY)

Verified anchor: `async def test_quick_impact_reports_the_dataset_it_registered(clients_df):` at `packages/ai-parrot-tools/tests/test_whatif_result_registration.py:144`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor: async def test_quick_impact_reports_the_dataset_it_registered(clients_df):
# occurrences: 1; verified at packages/ai-parrot-tools/tests/test_whatif_result_registration.py:144
# Preserve existing fixtures and registration-failure assertions.
# FILL IN: use structured scenario_id/run_id/result_dataset or retrieve get_scenario after text calls.
# Assert the returned dataset exists in manager.stored and is reported to the caller — AC10/AC14.
# Keep sync/async manager and REPL synchronization cases; no fixed quick-impact result name.
```

**Why**: Returned unique dataset IDs. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/tests/test_whatif_integration.py` (MODIFY)

Verified anchor: `def test_integrate_registers_tools_and_injects_prompt():` at `packages/ai-parrot-tools/tests/test_whatif_integration.py:164`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor: def test_integrate_registers_tools_and_injects_prompt():
# occurrences: 1; verified at packages/ai-parrot-tools/tests/test_whatif_integration.py:164
# Preserve HostAgent and prompt-injection fixtures.
# FILL IN: expected tool names = add_actions, analyze_scenario, clone_scenario, compare_scenarios,
# describe_scenario, get_scenario, list_transformers, quick_impact, set_constraints, simulate.
# Verify repeated integration leaves exactly one tool/prompt registration — AC14/AC19.
```

**Why**: Ten-tool contract and prompt idempotency. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `examples/data/whatif_scenario_e2e.py` (MODIFY)

Verified anchor: `class Checks:` at `examples/data/whatif_scenario_e2e.py:191`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor: class Checks:
# occurrences: 1; verified at examples/data/whatif_scenario_e2e.py:191
# Preserve Checks and independent expected numeric calculations.
# FILL IN: replace fixed dataset names with returned result IDs; require invalid batches to fail atomically.
# Retain valid arithmetic/registration checks and make new diagnostics use logging — AC14/AC16.
```

**Why**: Atomic batches and returned IDs in runnable example. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### FILL IN checklist

- [ ] Replace the enable_scenarios default registration with the integrated toolkit while preserving deferred router and active session behavior — exactly ten intentional tools must be exposed.
- [ ] Resolve DatasetManager/REPL and trusted context providers on each invocation, including post-await publication — shared agents must not capture another session's data.
- [ ] Keep WhatIfTool import/name/zero-argument constructor/ToolResult through a local-import adapter to the common pipeline — avoid a toolkit-to-whatif import cycle.
- [ ] Make integrate_whatif_toolkit idempotent; allow host curated configuration only before scenarios exist and retain omitted configuration — enable_scenarios alone remains default deny.
- [ ] Update the prompt and the explicitly assigned registration/integration/example assertions — preserve mathematics, failure and actual-registration checks while migrating IDs/atomicity/tool counts.
- [ ] Test generated tool schema and execution, interleaved catalogs/REPLs, repeated integration and legacy parity — no provider calls or credentials are required.
- [ ] Re-verify edited anchors after dependencies, preserve prior implementations and remove every blueprint placeholder.
- [ ] Run the declared task validations and Black/Ruff for changed Python files; retain evidence in artifacts/logs/FEAT-1021/.

## Acceptance Criteria

- [ ] **AC14 (task-owned portion):** integración idempotente por sesión, diez herramientas intencionadas y adaptador WhatIfTool mantienen entradas válidas, equivalencia numérica y respuesta legacy. Cambios deliberados se documentan y prueban, no se preservan bugs para satisfacer snapshots antiguos.
- [ ] **AC19 (task-owned portion):** `python_transform` referencia una función host registrada en A2UI por nombre/versión y params tipados; `list_transformers` y todas las vías de invocación aplican allowlist del scope, default deny y revocación. Ningún payload puede registrar/importar/ejecutar código fuente ni elegir el digest.
- [ ] **AC16 (task-owned portion):** Validation Contract completo pasa; Black/Ruff en archivos tocados; evidencia bajo `artifacts/logs/FEAT-1021/`. Pruebas existentes conservan cobertura y los asserts de presentación cambiados se actualizan con justificación.
- [ ] **AC18 (task-owned portion):** no se añaden archivos públicos, símbolos ni dependencias fuera del contrato de §3/§6/§7; los cuatro bloques P0–P3 están entregados.
- [ ] All assigned test cases pass with independent assertions; no mandatory acceptance is skipped, xfailed or satisfied by a mocked solver.
- [ ] Black/Ruff pass for changed Python files; no undeclared public files, symbols or dependencies.

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_whatif_toolkit_wiring.py packages/ai-parrot-tools/tests/test_whatif_result_registration.py packages/ai-parrot-tools/tests/test_whatif_integration.py -q --timeout=45`

## Test Specification

| Assigned behavior | Module | Independent oracle / contract |
|---|---|---|
| `test_whatif_toolkit_wiring.py` (core): rutas/contexto | M9 | Registro único de diez herramientas, catálogo/REPL dinámico, configuración curada host, prompt una vez, adaptador legacy y sesiones intercaladas |

Retain existing registration failure/sync assertions and prompt idempotency. Validate exactly ten tool names; helpers/factory/authorization never appear in tool schemas. Test empty-toolkit reconfiguration, rejection once populated, omitted-config preservation, active session catalog/REPL and zero-argument legacy parity.

## Agent Instructions

1. Implement in the FEAT-1021 feature worktree, provisioned by sdd-start; never on dev. Read `sdd/specs/whatif-scenario-evolution.spec.md` and this task.
2. Confirm dependencies are done in `sdd/tasks/index/whatif-scenario-evolution.json`. Verify source contracts and dependency-created anchors before editing.
3. Modify only declared files; preserve changes from other tasks. This codebase is shared. Report genuine spec gaps rather than inventing public APIs.
4. Complete all blueprint behavior and run Validation Commands with the activated shared environment and appropriate package PYTHONPATH in the worktree. Store logs under artifacts/logs/FEAT-1021/.
5. Commit implementation files only, then use `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; do not manually move the task or claim unrun checks.
6. Commit only the resulting per-spec SDD state. Product implementation and validation remain future work at task-generation time.

## Completion Note

- Task: TASK-6400
- Feature: whatif-scenario-evolution
- Implementation SHA: 87d1b886c78a675f956b756c473332b7ec737c4d
- Closed at (UTC): 2026-12-13T03:09:13+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 800.5s · Tokens: n/a |
