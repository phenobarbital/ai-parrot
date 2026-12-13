# TASK-6396: Scoped scenario revisions, publication and transform discovery

**Feature**: FEAT-1021 — What-If Scenario Evolution — P0/P1/P2/P3
**Spec**: `sdd/specs/whatif-scenario-evolution.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (3–4h)
**Depends-on**: TASK-6395
**Assigned-to**: unassigned

## Context

Implement spec revision 0.2, module M5: Estado, comparación y publicación P1. Contract verified at `5620fd6bb24646aa1f5b361b51d585c18a98f334`.
These are implementation instructions, not completed feature validation. All normative spec constraints remain binding.

## Scope

**Ladder**: R7 · reuses `ScenarioState`/`_register_result` — `whatif_toolkit.py:39/350`; N4/N7 · est. 290 LOC
Module row: serves G1/G2/G5, AC09/AC10/AC19/AC22; new work: Revisiones, scope, cuotas, procedencia y descubrimiento autorizado.

Own nine current/planned methods (the tenth, analyze_scenario, arrives in M8), state, discovery and publication. Keep the CPU dispatch seam private for M6; no second public execution API.

**NOT in scope**: files outside the table, undeclared public APIs/dependencies, external service writes, or changes to A2UI itself.

**Parallelism**: `parallel: true`. Consumes solve/ScenarioResult and bounded execution semantics from TASK-6395; owns toolkit state/publication independently of temporal projection.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py` | MODIFY | ScenarioState and toolkit public/state APIs |
| `packages/ai-parrot-tools/tests/test_whatif_lifecycle.py` | CREATE | Behavioral tests and independent oracles |
| `packages/ai-parrot-tools/tests/test_whatif_result_registration.py` | MODIFY | Update existing assertion to the run-unique result name (orchestrator-approved scope extension) |
| `packages/ai-parrot-tools/tests/test_whatif_integration.py` | MODIFY | Update registered tool list to nine names (orchestrator-approved scope extension) |

## Codebase Contract (Anti-Hallucination)

Verified current signatures/anchors at `5620fd6bb24646aa1f5b361b51d585c18a98f334`. Planned imports are explicitly labeled; do not claim them present before their owning task lands.

### Verified Imports

```python
from __future__ import annotations  # existing dependency or Python stdlib; spec §7
from typing import Any, Callable, Mapping  # existing dependency or Python stdlib; spec §7
import pandas as pd  # existing dependency or Python stdlib; spec §7
from parrot_tools.toolkit import AbstractToolkit  # verified source: packages/ai-parrot-tools/src/parrot_tools/toolkit.py
from parrot_tools.whatif import CuratedTransformRegistration, DerivedMetric, WhatIfAction, WhatIfObjective, WhatIfConstraint  # verified source: packages/ai-parrot-tools/src/parrot_tools/whatif.py; CuratedTransformRegistration is planned in TASK-6394
from parrot_tools.whatif_models import ExecutionLimits, ScenarioDefinition  # planned contract: TASK-6392 creates packages/ai-parrot-tools/src/parrot_tools/whatif_models.py; verify after prerequisites
import pytest  # existing dependency or Python stdlib; spec §7
from parrot.tools.dataset_manager import DatasetManager  # verified source: packages/ai-parrot/src/parrot/tools/dataset_manager/__init__.py
from parrot_tools.whatif_toolkit import WhatIfToolkit  # verified source: packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py
```

### Existing Signatures to Use

- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#ScenarioState` — `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:39`
  `class ScenarioState:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit` — `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:169`
  `class WhatIfToolkit(AbstractToolkit):`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit.__init__` — `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:176`
  `def WhatIfToolkit.__init__(self, dataset_manager: Optional[Any]=None, pandas_tool: Optional[Any]=None, **kwargs):`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit._resolve_dataframe` — `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:275`
  `async def WhatIfToolkit._resolve_dataframe(self, df_name: str) -> Tuple[str, pd.DataFrame]:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit._register_result` — `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:350`
  `async def WhatIfToolkit._register_result(self, name: str, df: pd.DataFrame, description: str) -> bool:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit.simulate` — `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:679`
  `async def WhatIfToolkit.simulate(self, scenario_id: str, algorithm: str='greedy', max_actions: int=5) -> str:`
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_dataframe` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1395`
  `def DatasetManager.add_dataframe(self, name: str, df: pd.DataFrame, description: Optional[str]=None, metadata: Optional[Dict[str, Any]]=None, is_active: bool=True, computed_columns: Optional[List[Any]]=None, usage_guidance: Optional[Dict[str, List[str]]]=None) -> str:`
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.remove` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2685`
  `def DatasetManager.remove(self, name: str) -> str:`
- `sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_active_dataframes` — `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2781`
  `def DatasetManager.get_active_dataframes(self) -> Dict[str, pd.DataFrame]:`
- `sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/models.py#TransformerManifest` — `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/models.py:313`
  `class TransformerManifest(BaseModel):`
  Existing fields: `name: str`; `description: str`; `requires_columns: dict[str, list[str]] = Field(default_factory=dict)`; `params_schema: dict[str, Any] = Field(default_factory=dict)`.

### Does NOT Exist

- No get_scenario/clone_scenario/list_transformers, revision/CAS, scope providers or transform factory currently exists in WhatIfToolkit.
- Global catalog fallback is not authorization for a session dataset.
- Context scope uses `packages/ai-parrot/src/parrot/observability/context.py:72/74/80/85`: current_user_id/current_session_id/current_memory_key_id/current_tenant. These are host ContextVars, never tool payload fields.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/test_whatif_lifecycle.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#ScenarioState",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit.__init__",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit._resolve_dataframe",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit._register_result",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit.simulate",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.add_dataframe",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.remove",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.get_active_dataframes",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/models.py#TransformerManifest"
  ]
}
```

## Implementation Notes

Use Pydantic v2, strict annotations/docstrings, black (120 columns), and repository Ruff rules. Keep helpers private or excluded from LLM tools. Complete every blueprint gap before delivery; no unfinished placeholders in product or test files.
All new code stays within existing dependencies (§7); no manifest/lock changes. Log technical failures without data rows, code or host paths in user-facing errors.
Retain the module's `shortcut:` comment with its §7 limit and explicit condition for future expansion.

### Contract: Scenario state, catalog and compatibility

- ID de escenario `sc_<uuid>`; `definition_revision` incrementa al cambiar acciones, métricas, objetivos o restricciones. Cada ejecución obtiene `run_id`; nombre de resultado `whatif_<scenario_id>_r<revision>_<run_id>_result`. `quick_impact` crea también un escenario consultable y devuelve ambos IDs. No sobrescribir ejecuciones anteriores.
- Fingerprint de base: valores, índice/clave, esquema/dtypes y metadatos de unidad/granularidad, mediante SHA-256 y `pandas.util.hash_pandas_object`. Solo columnas escalares soportadas; rechazar objetos mutables anidados. Repetir definición y snapshot produce valores y huella de definición iguales, aunque el run ID sea distinto.
- El fingerprint de definición incluye procedencia curada de §2; comparar escenarios con transformaciones distintas sigue permitido si se cumplen los contratos de base/métricas, exponiendo sus identidades y parámetros sin mezclarlos en caché.
- Conservar resultados históricos por revisión y marcar la definición actual como no resuelta tras editar. Publicación de una ejecución concurrente verifica compare-and-swap de revisión: si cambió, `STALE_REVISION`, sin registrar como resultado actual. Clonar mantiene la misma base/fingerprint, con ID nuevo.
- Comparación requiere misma base/fingerprint, metadatos, horizonte y definición de las métricas comparadas. Si falta una métrica mostrar `n/a`, no cero. Ganadores son una lista; empates completos/parciales y distancia igual a un target no eligen arbitrariamente el primero.
- La respuesta estructurada es `ScenarioSummary`; los seis métodos existentes conservan retorno de texto por defecto y admiten `output_format="structured"` → diccionario JSON. Un único resumen alimenta tabla y veredicto; `get_scenario` permite recuperar definición/revisión/estado. Errores estructurados incluyen código estable, campo y explicación; las envolturas textuales lo representan sin anunciar éxito.
- Instancia de toolkit con proveedores host de catálogo, REPL y scope, resueltos en cada llamada. `integrate_whatif_toolkit` usa el `_dataset_manager` y `_get_python_pandas_tool()` activos de PandasAgent, no un catálogo capturado al construir la instancia. Capturar ese catálogo de origen antes del `await` y usarlo al publicar. Sin catálogo no anunciar un dataset inexistente.
- Scope confiable `(tenant, memory_key_id, user_id, session_id)` desde ContextVars del host; nunca argumento de herramienta. Para uso programático sin contexto, namespace privado de instancia. Con sesión de servidor, no recurrir al catálogo global si falta una fuente en el catálogo de sesión. El scope controla consulta, edición, comparación y publicación; no basta con hacer IDs difíciles de adivinar.
- Retención predeterminada: 100 escenarios, 20 ejecuciones por escenario, 256 MiB de snapshots/resultados retenidos y TTL de inactividad 3.600 s por scope, configurables desde el host. Rechazar crecimiento sobre cuota con `RESOURCE_LIMIT`, sin expulsar ejecuciones activas. Limpieza TTL explícita/oportunista solo elimina datasets propiedad del toolkit y registrados en su catálogo original. Snapshots deduplicados por huella y con conteo de referencias, nunca referencias mutables compartidas con consumidores.
- `WhatIfTool` conserva nombre, import, constructor sin argumentos y forma `ToolResult`; se convierte en adaptador al mismo motor/toolkit. PandasAgent con `enable_scenarios=True` registra solo el toolkit nuevo por defecto. `integrate_whatif_toolkit` es idempotente. No tocar `clients/base.py`, ToolManager ni el sistema de autorización.

### Contract: Curated Python transformations — normative

1. **Código de confianza:** funciones síncronas con contrato A2UI `(inputs: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]`, registradas mediante `TransformerRegistry.register`. El host aporta una fábrica importable, de nivel de módulo, sin argumentos, que construye un mapping de nombre a `CuratedTransformRegistration`. Puede usar un registro A2UI dedicado sin builtins o seleccionar explícitamente entradas del existente. No habilitar todos sus builtins ni aceptar código/módulos/rutas desde el payload. No crear un loader de plugins ni cambiar el contrato A2UI.
2. **Autorización:** `transform_catalog_factory` y `allowed_transformers_provider` son dependencias host, nunca campos de herramienta. El proveedor devuelve los nombres habilitados en el scope confiable actual; sin proveedor se habilitan cero. Resolverlo al descubrir, agregar/editar, clonar y ejecutar, y comprobarlo de nuevo antes de publicar para impedir publicar tras revocación. Capturar autorización y catálogo del mismo contexto antes del `await`; no resolver otra sesión al reanudar. Nombres desconocidos/no autorizados producen el mismo `TRANSFORM_NOT_AVAILABLE`, sin enumerar el catálogo global. La DSL síncrona admite un mapping explícito de registros ya autorizados, con responsabilidad de autorización en su llamador.
3. **Descubrimiento:** `list_transformers()` expone solo nombre, versión, digest, descripción, schema de parámetros, alias, columnas requeridas/escritas, tipos de salida, cambio de filas y parámetros optimizables habilitados. Nunca devuelve código, rutas, modelos Python ni callables. La fábrica no se ejecuta por cada candidato; se carga una vez por trabajo y su resultado es estable durante ese trabajo.
4. **Referencia:** `ScenarioAction(operation="python_transform", python=PythonTransformRef(...))` contiene nombre, versión explícita, params JSON, `input_alias` y `output` explícito, predeterminado `result`. El host fija `code_digest` al aceptar la revisión; el cliente no puede elegirlo ni reemplazarlo. Solo una entrada y una salida seleccionada DataFrame en esta entrega; `where`, `column`, `value`, `rows`, `effects`, `allocation` y `group_by` de la acción deben estar vacíos/no aplicables. La función recibe el snapshot completo; filtros de negocio se declaran en sus parámetros tipados.
5. **Parámetros y datos:** `params_model` es un `type[BaseModel]` suministrado por el host, con `extra="forbid"`; validar con `model_validate(..., strict=True)` y rechazar valores no JSON/NaN/Inf antes de ejecutar. Usar `model_json_schema()` para descubrimiento y params normalizados mediante `model_dump(mode="json")`. El `params_schema` de A2UI es descriptivo y no sustituye esta validación. Comprobar el alias y `manifest.requires_columns` sobre la entrada efectiva de cada acción. No invocar la función durante descubrimiento o validación inicial. Validar todas las referencias antes del lote, y cada salida antes de continuar.
6. **Salida e integridad:** entregar una copia profunda con celdas escalares del frame y una copia de params. Exigir mapping con la clave `output` y valor DataFrame; otras salidas no se publican. Validar tamaño/bytes, esquema, claves y dominios antes de adoptar el resultado. Conservar columnas base; cambios de valores/dtypes y columnas nuevas solo en `writes_columns`, con dtypes declarados en `output_dtypes` para cambios de tipo/columnas nuevas. Las columnas derivadas pertenecen al motor y se recalculan. Con `changes_rows=False`, preservar conjunto de claves y cardinalidad; con `True`, exigir clave de entidad y unicidad, como insert/remove. Una salida vacía requiere `allow_empty=True` explícito en la acción. Rechazar objetos mutables anidados. Sobrepasar límites produce `RESOURCE_LIMIT`, nunca `head()` ni éxito parcial.
7. **Composición:** considerar conservadoramente que la función escribe sus columnas declaradas en todas las filas; los conflictos con otras acciones requieren `compose=True` y orden explícito. Una función con cambio de filas entra en conflicto con otra mutación de filas salvo composición explícita. Validar que columnas no declaradas permanecen iguales por clave en las filas conservadas. La cadena se ejecuta en el orden de acciones, antes de métricas/restricciones y de proyección temporal. Los nuevos registros temporales deben aportar fechas/valores conforme a `TemporalConfig`. Cualquier fallo descarta el lote y no altera baseline, revisión resuelta ni catálogo.
8. **Identidad:** `version` no vacía y digest SHA-256 del artefacto curado y sus dependencias relevantes, generado por el despliegue confiable. No basta con hashear `repr(func)` ni su nombre. Incluir versión/digest, params normalizados, contrato de salida y versiones del entorno en fingerprint/procedencia. Cambiar params/referencia incrementa revisión; cambiar el digest de un registro invalida su solución actual y caché sin reescribir históricos. Para ejecutar con código nuevo exigir editar explícitamente a una versión nueva; misma versión con digest diferente da `TRANSFORM_VERSION_MISMATCH`. Una versión retirada no hace fallback a otra.
9. **Ejecución:** M6 entrega al hijo la fábrica importable del host y las referencias autorizadas fijadas por el padre. Rechazar lambdas/closures/fábricas no reconstruibles al configurar, no durante el primer cálculo. El hijo reconstruye el catálogo y comprueba nombre, versión, digest y contrato contra el descriptor del padre antes de ejecutar. No serializar registros/callables aportados por usuarios ni confiar en un singleton heredado con `spawn`. Una fábrica/función curada también puede fallar: aplicar deadline, cancelación, límites y errores sin volcar datos. El proceso separado controla recursos; no es una frontera de seguridad para código hostil ni elimina por sí solo el acceso al entorno del host.
10. **Pureza, búsqueda y análisis:** las funciones curadas deben ser deterministas, sin I/O ni efectos externos; la curación garantiza este contrato, el registro no demuestra pureza. En `optimize`, sensibilidad y Monte Carlo, cada candidato/muestra reconstruye la secuencia desde su snapshot, nunca desde la salida del candidato anterior. `optimizable_params` declara límites/tipo/paso para parámetros numéricos escalares; `TransformParameterBinding` vincula explícitamente una decisión con el parámetro de una acción mediante `offset + coefficient * valor`, validando el dominio y el modelo completos antes de ejecutar. Ningún parámetro se optimiza por inferencia. Las acciones referenciadas se ejecutan una sola vez por candidato con los params resueltos; no se aplican además como acción fija preliminar. Cero representa los params de offset y no implica identidad: conservar también el candidato de cero decisiones según la semántica general. Para Monte Carlo/sensibilidad, `parameter_bindings` usa el mismo contrato con `variable_id` en vez del ID de decisión; sin bindings, se varían inputs tabulares como antes. Toda aleatoriedad proviene del muestreador del motor; una función que la necesite recibe una semilla explícita como parámetro validado.

Ejemplo propuesto: acción `{"id":"hire","operation":"python_transform","python":{"transformer":"payroll.add_employees","version":"1","input_alias":"payroll","output":"result","params":{"count":2,"monthly_salary":3000}}}`. La función la aporta el host; no se promete un builtin de ese nombre. El test funcional registra su propia implementación sintética.

En análisis, `parameter_bindings` requiere `source="base"`: reconstruir acciones con cada muestra desde la base original. Sin bindings y con `source="base"`, variar el input y ejecutar la secuencia una vez; con `source="result"`, variar el resultado resuelto sin reaplicar acciones ya incorporadas. Un binding con `source="result"` devuelve `UNSUPPORTED_PARAMETER` indicando la fuente requerida. Registrar en el análisis procedencia de la revisión, bindings, semilla y params de muestras/decisiones de forma acotada; el resumen de una optimización expone los params efectivamente elegidos.

El candidato de cero decisiones usa `offset` para cada binding curado y cero para incrementos; debe satisfacer los dominios declarados, o se rechaza la definición antes de buscar. Para parámetros enteros, offset/coefficient/valor deben producir un entero exacto; convertirlo al tipo JSON int sin redondear. La fábrica/política es inmutable durante un trabajo; la aprobación de código, su digest y sus dependencias son responsabilidad del despliegue, no una inferencia del agente.

## Implementation Blueprint

Blueprint blocks are starting points only. MODIFY blocks show edits to existing classes/functions, never replacement of unrelated members or duplicate class declarations. Fill remaining behavior from the bounded criteria below.

### Steps (in order)

1. Convert internal ScenarioState to a Pydantic model retaining prior attributes and immutable snapshots — DataFrames must stay outside the JSON summary.
2. Add UUID/revisions/run IDs, scoped lookups, fingerprints, CAS and historical results — edits invalidate current solutions without rewriting history.
3. Resolve trusted catalog/REPL/scope/allowlist providers per invocation and capture them before await — publication must return to the original authorized scope.
4. Implement list_transformers with strict params/effects metadata and default deny; pin code/contract/environment identity — unknown and unauthorized names must be indistinguishable.
5. Route full and quick APIs through the same validated pipeline and one summary; implement get/clone/compatible comparisons with ties — multiple entities and missing values cannot silently change meaning.
6. Implement bounded retention/TTL, reference-counted snapshots and owned dataset cleanup, plus failure/revocation checks before publication — never claim an unregistered or stale result.

### `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py` (MODIFY)

Verified anchor: `class WhatIfToolkit(AbstractToolkit):` at `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:169`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor: class WhatIfToolkit(AbstractToolkit):
# occurrences: 1; verified at packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:169
from __future__ import annotations
from typing import Any, Callable, Mapping
import pandas as pd
from parrot_tools.toolkit import AbstractToolkit
from parrot_tools.whatif import CuratedTransformRegistration, DerivedMetric, WhatIfAction, WhatIfObjective, WhatIfConstraint
from parrot_tools.whatif_models import ExecutionLimits, ScenarioDefinition
# MODIFY verified: packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:169
class WhatIfToolkit(AbstractToolkit):
    """Manage validated, scoped and versioned scenarios; resolve catalog providers on every call."""
    def __init__(self, dataset_manager: Any = None, pandas_tool: Any = None, *,
                 dataset_manager_provider: Callable[[], Any] | None = None,
                 pandas_tool_provider: Callable[[], Any] | None = None,
                 scope_provider: Callable[[], tuple[str, str, str, str]] | None = None,
                 transform_catalog_factory: Callable[[], Mapping[str, CuratedTransformRegistration]] | None = None,
                 allowed_transformers_provider: Callable[[], frozenset[str]] | None = None,
                 execution_limits: ExecutionLimits | None = None, **kwargs: Any):
        """Host-only providers/factory; default deny transforms and reject factories incompatible with spawn."""
    async def describe_scenario(self, df_name: str, scenario_description: str,
                                derived_metrics: list[DerivedMetric] | None = None, *,
                                definition: ScenarioDefinition | None = None,
                                output_format: str = "text") -> str | dict:
        """Validate schema/metrics and snapshot the authorized dataset; report missing assumptions explicitly."""
    async def add_actions(self, scenario_id: str, actions: list[WhatIfAction], *,
                          expected_revision: int | None = None, output_format: str = "text") -> str | dict:
        """Validate the entire batch atomically, increment revision and invalidate the current solution."""
    async def set_constraints(self, scenario_id: str, objectives: list[WhatIfObjective] | None = None,
                              constraints: list[WhatIfConstraint] | None = None, *,
                              expected_revision: int | None = None, output_format: str = "text") -> str | dict:
        """Validate metric/reference/unit and revision; retain append semantics and invalidate prior results."""
    async def simulate(self, scenario_id: str, algorithm: str = "greedy", max_actions: int = 5, *,
                       mode: str = "auto", expected_revision: int | None = None,
                       output_format: str = "text") -> str | dict:
        """Execute in captured scope; publish only a non-stale, completed result to its original catalog."""
    async def quick_impact(self, df_name: str, action_description: str, action_type: str, target: str,
                           parameters: dict[str, Any] | None = None, *, output_format: str = "text") -> str | dict:
        """Use the common pipeline for one logical fixed action; never truncate entities or ignore parameters."""
    async def compare_scenarios(self, scenario_ids: list[str], *, output_format: str = "text") -> str | dict:
        """Require same scope and compatible solved revisions; return all tied winners and explicit missing values."""
    async def get_scenario(self, scenario_id: str, revision: int | None = None) -> dict:
        """Return authorized definition, metadata and summary; omit raw rows and foreign-scope identifiers."""
    async def clone_scenario(self, scenario_id: str, description: str) -> dict:
        """Clone the definition and immutable base in the same scope, with a new ID and no solved result."""
    async def list_transformers(self) -> list[dict[str, Any]]:
        """Discover only authorized names/versions/schemas/effects; never expose code, paths or foreign entries."""
```

**Why**: ScenarioState and toolkit public/state APIs. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/tests/test_whatif_lifecycle.py` (CREATE)

```python
"""Behavioral acceptance for lifecycle; complete bounded cases before delivery."""
from __future__ import annotations
import pandas as pd
import pytest
from parrot.tools.dataset_manager import DatasetManager
from parrot_tools.whatif_toolkit import WhatIfToolkit

@pytest.mark.asyncio
async def test_revisions_clone_cas_and_compatible_comparison() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

@pytest.mark.asyncio
async def test_scoped_catalog_retention_and_registration_failures() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

@pytest.mark.asyncio
async def test_curated_discovery_revocation_and_version_identity() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.
```

**Why**: Behavioral tests and independent oracles. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### FILL IN checklist

- [ ] Convert internal ScenarioState to a Pydantic model retaining prior attributes and immutable snapshots — DataFrames must stay outside the JSON summary.
- [ ] Add UUID/revisions/run IDs, scoped lookups, fingerprints, CAS and historical results — edits invalidate current solutions without rewriting history.
- [ ] Resolve trusted catalog/REPL/scope/allowlist providers per invocation and capture them before await — publication must return to the original authorized scope.
- [ ] Implement list_transformers with strict params/effects metadata and default deny; pin code/contract/environment identity — unknown and unauthorized names must be indistinguishable.
- [ ] Route full and quick APIs through the same validated pipeline and one summary; implement get/clone/compatible comparisons with ties — multiple entities and missing values cannot silently change meaning.
- [ ] Implement bounded retention/TTL, reference-counted snapshots and owned dataset cleanup, plus failure/revocation checks before publication — never claim an unregistered or stale result.
- [ ] Re-verify edited anchors after dependencies, preserve prior implementations and remove every blueprint placeholder.
- [ ] Run the declared task validations and Black/Ruff for changed Python files; retain evidence in artifacts/logs/FEAT-1021/.

## Acceptance Criteria

- [ ] **AC01 (task-owned portion):** desconocidos/JSON inválido/NaN/Inf/parámetros ignorados/lotes parcialmente inválidos se rechazan con código y sin mutar el escenario (F08–F11).
- [ ] **AC02 (task-owned portion):** cada entrada pública normaliza modelos y dicts idénticamente; schema/operaciones/domain/scope no pueden ser inventados por el LLM; ayudas describen campos obligatorios.
- [ ] **AC09 (task-owned portion):** ID único, fingerprint, revisiones, clonado, CAS, invalidación y comparación compatible; missing no equivale a cero; empates completos (F16/F17).
- [ ] **AC10 (task-owned portion):** registros solo en catálogo/scope de origen, limpieza de resultados propios, cuotas y TTL; error de publicación no inventa registro exitoso.
- [ ] **AC19 (task-owned portion):** `python_transform` referencia una función host registrada en A2UI por nombre/versión y params tipados; `list_transformers` y todas las vías de invocación aplican allowlist del scope, default deny y revocación. Ningún payload puede registrar/importar/ejecutar código fuente ni elegir el digest.
- [ ] **AC22 (task-owned portion):** params/referencias versionan la definición; código/contrato/entorno forman parte de procedencia y caché. Cambio de digest bajo la misma versión falla, versión retirada no hace fallback, y históricos permanecen legibles sin reejecutar código.
- [ ] **AC18 (task-owned portion):** no se añaden archivos públicos, símbolos ni dependencias fuera del contrato de §3/§6/§7; los cuatro bloques P0–P3 están entregados.
- [ ] All assigned test cases pass with independent assertions; no mandatory acceptance is skipped, xfailed or satisfied by a mocked solver.
- [ ] Black/Ruff pass for changed Python files; no undeclared public files, symbols or dependencies.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/test_whatif_lifecycle.py -q --timeout=45`

## Test Specification

| Assigned behavior | Module | Independent oracle / contract |
|---|---|---|
| `test_whatif_lifecycle.py`: revisión/clonado/comparación | M5 | F16/F17; editar invalida, clonar conserva base; IDs únicos; incompatibles fallan y empates no inventan ganador |
| `test_whatif_lifecycle.py`: cuotas/TTL/scope | M5 | Reloj controlado, limpieza solo de datasets propios; catálogo/scope ajeno invisible |
| `test_whatif_lifecycle.py`: descubrimiento/procedencia | M5 | Default deny, no enumeración global, revocación antes de publicar, versión/digest/contrato en caché, historial inmutable y cambio explícito de versión |

## Agent Instructions

1. Implement in the FEAT-1021 feature worktree, provisioned by sdd-start; never on dev. Read `sdd/specs/whatif-scenario-evolution.spec.md` and this task.
2. Confirm dependencies are done in `sdd/tasks/index/whatif-scenario-evolution.json`. Verify source contracts and dependency-created anchors before editing.
3. Modify only declared files; preserve changes from other tasks. This codebase is shared. Report genuine spec gaps rather than inventing public APIs.
4. Complete all blueprint behavior and run Validation Commands with the activated shared environment and appropriate package PYTHONPATH in the worktree. Store logs under artifacts/logs/FEAT-1021/.
5. Commit implementation files only, then use `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; do not manually move the task or claim unrun checks.
6. Commit only the resulting per-spec SDD state. Product implementation and validation remain future work at task-generation time.

## Completion Note

- Task: TASK-6396
- Feature: whatif-scenario-evolution
- Implementation SHA: d93490b38c90801620f1ed321b9e774bcc2d898f
- Closed at (UTC): 2026-12-13T01:38:02+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 2 (first empty, hook blocked Bash) · Duration: 1288s · Tokens: n/a |
