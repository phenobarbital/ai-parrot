# TASK-6394: Atomic tabular actions and curated A2UI transformations

**Feature**: FEAT-1021 — What-If Scenario Evolution — P0/P1/P2/P3
**Spec**: `sdd/specs/whatif-scenario-evolution.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (3–4h)
**Depends-on**: TASK-6393
**Assigned-to**: unassigned

## Context

Implement spec revision 0.2, module M3: Operaciones y granularidad P0/P1. Contract verified at `5620fd6bb24646aa1f5b361b51d585c18a98f334`.
These are implementation instructions, not completed feature validation. All normative spec constraints remain binding.

## Scope

**Ladder**: R7 · reuses `WhatIfDSL._apply_action` — `whatif.py:708`; `TransformerRegistry`/`RegisteredTransformer` — `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:63/46`; N3/N7 · est. 360 LOC
Module row: serves G0/G1/G5, AC05/AC06/AC19/AC20; new work: Operaciones, registro host tipado y validación de ejecución curada.

Implement primitives and synchronous authorized curated execution. Authorization policy/discovery is M5; process reconstruction is M6. No new plugin framework or source-code tool.

**NOT in scope**: files outside the table, undeclared public APIs/dependencies, external service writes, or changes to A2UI itself.

**Parallelism**: `parallel: true`. Consumes the metric evaluator from TASK-6393 and canonical models transitively; serializes whatif.py operations and adds host curated policy.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/whatif.py` | MODIFY | Action application, CuratedTransformRegistration and DSL wiring |
| `packages/ai-parrot-tools/tests/test_whatif_operations.py` | CREATE | Behavioral tests and independent oracles |
| `packages/ai-parrot-tools/tests/test_whatif_curated.py` | CREATE | Behavioral tests and independent oracles |

## Codebase Contract (Anti-Hallucination)

Verified current signatures/anchors at `5620fd6bb24646aa1f5b361b51d585c18a98f334`. Planned imports are explicitly labeled; do not claim them present before their owning task lands.

### Verified Imports

```python
from __future__ import annotations  # existing dependency or Python stdlib; spec §7
from typing import Any, Callable, Mapping  # existing dependency or Python stdlib; spec §7
import pandas as pd  # existing dependency or Python stdlib; spec §7
from parrot_tools.whatif_models import ScenarioAction, ScenarioDefinition, DecisionVariable, TransformParameterDomain  # planned contract: TASK-6392 creates packages/ai-parrot-tools/src/parrot_tools/whatif_models.py; verify after prerequisites
from pydantic import BaseModel, ConfigDict  # existing dependency or Python stdlib; spec §7
from parrot.outputs.a2ui.recipes.transformers import RegisteredTransformer  # verified source: packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py
import pytest  # existing dependency or Python stdlib; spec §7
from parrot_tools.whatif import WhatIfDSL, CuratedTransformRegistration  # verified source: packages/ai-parrot-tools/src/parrot_tools/whatif.py; CuratedTransformRegistration is planned in TASK-6394
from parrot.outputs.a2ui.recipes.transformers import TransformerRegistry  # verified source: packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py
from parrot_tools.whatif_models import ScenarioAction, ScenarioDefinition  # planned contract: TASK-6392 creates packages/ai-parrot-tools/src/parrot_tools/whatif_models.py; verify after prerequisites
```

### Existing Signatures to Use

- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#Action` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:55`
  `class Action:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:413`
  `class WhatIfDSL:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL.__init__` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:416`
  `def WhatIfDSL.__init__(self, df: pd.DataFrame, name: str='scenario'):`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL._apply_action` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:708`
  `def WhatIfDSL._apply_action(self, action: Action, df: Optional[pd.DataFrame]=None) -> pd.DataFrame:`
- `sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#TransformerRegistry` — `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:63`
  `class TransformerRegistry:`
- `sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#TransformerRegistry.register` — `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:104`
  `def TransformerRegistry.register(self, name: str, func: TransformerFunc, *, requires_columns: dict[str, list[str]] | None=None, description: str='', params_schema: dict[str, Any] | None=None) -> RegisteredTransformer:`
- `sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#TransformerRegistry.get` — `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:148`
  `def TransformerRegistry.get(self, name: str) -> RegisteredTransformer:`
- `sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#RegisteredTransformer` — `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:46`
  `class RegisteredTransformer:`
  Existing fields: `func: TransformerFunc`; `manifest: TransformerManifest = field(compare=False)`.
- `sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#RegisteredTransformer.__call__` — `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:59`
  `def RegisteredTransformer.__call__(self, inputs: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:`
- `sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/models.py#TransformerManifest` — `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/models.py:313`
  `class TransformerManifest(BaseModel):`
  Existing fields: `name: str`; `description: str`; `requires_columns: dict[str, list[str]] = Field(default_factory=dict)`; `params_schema: dict[str, Any] = Field(default_factory=dict)`.

### Does NOT Exist

- WhatIfDSL.add_action/add_decision and CuratedTransformRegistration do not yet exist.
- No native hire_employees operation or parrot_tools.whatif_transforms module exists.
- A2UI registration does not validate params, copy input, or prove purity.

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
      "path": "packages/ai-parrot-tools/tests/test_whatif_operations.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/tests/test_whatif_curated.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#Action",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL.__init__",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL._apply_action",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#TransformerRegistry",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#TransformerRegistry.register",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#TransformerRegistry.get",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#RegisteredTransformer",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#RegisteredTransformer.__call__",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/models.py#TransformerManifest"
  ]
}
```

## Implementation Notes

Use Pydantic v2, strict annotations/docstrings, black (120 columns), and repository Ruff rules. Keep helpers private or excluded from LLM tools. Complete every blueprint gap before delivery; no unfinished placeholders in product or test files.
All new code stays within existing dependencies (§7); no manifest/lock changes. Log technical failures without data rows, code or host paths in user-facing errors.
Retain the module's `shortcut:` comment with its §7 limit and explicit condition for future expansion.

### Contract: Operations and scope — normative

Operaciones canónicas: `scale`, `increment`, `set_value`, `insert_rows`, `remove_rows`, `scale_proportional`. Los nombres antiguos se normalizan a estas operaciones. `where` es una lista conjuntiva de filtros tipados (`eq`, `in`, `gt`, `ge`, `lt`, `le`, `is_null`), sin expresiones ejecutables. Lista vacía selecciona todo. Cero coincidencias devuelve `NO_MATCH`; una operación sin efecto debe declararse como tal, nunca contarse como cambio aplicado.

- `scale`: multiplicador declarado; los porcentajes antiguos se convierten una vez a multiplicador.
- `increment`: delta por fila, por grupo o total. Para `scope=total/per_group`, distribuir por `allocation="equal"` o una columna de pesos explícita; pesos finitos no negativos y suma positiva. No repartir un total silenciosamente como delta por fila.
- `set_value`: valor por fila seleccionada; no confundirlo con fijar una suma total. Los totales se expresan mediante incremento y distribución.
- `insert_rows`: filas completas con el mismo esquema base; las columnas derivadas se calculan y no se aceptan como entradas. Exigir clave de entidad definida en el escenario; claves sintéticas deterministas del escenario/revisión/posición cuando se soliciten, rechazando colisiones. No copiar IDs de empleados existentes.
- `remove_rows`: retirar filas seleccionadas; `allow_empty=False` por defecto. Con `allow_empty=True`, sumas/conteos son cero y otras agregaciones indefinidas, con evaluación de restricciones normal.
- `scale_proportional`: relaciones explícitas entre driver y columnas afectadas. Adaptar la convención antigua `_per_` y fallar si falta una relación. Ratio por unidad anclado a la base, alineado por clave; filas nuevas requieren ratio explícito. Rechazar conflictos con otra escritura sobre la misma columna/fila salvo que el usuario declare `compose=True`; entonces el orden y el resultado quedan en el registro de acciones. Dos columnas distintas de la misma entidad no son alternativas por defecto.
- Una acción lógica sobre A y B aplica a ambas entidades. `max_actions` limita decisiones de optimización; para simulación fija es un guard de tamaño que rechaza exceso, nunca trunca. `quick_impact` acepta una acción lógica con varias entidades; `group_by` heredado en esa vía devuelve `UNSUPPORTED_PARAMETER` con indicación de usar un selector o el flujo completo.
- La receta de contratación usa `increment` sobre agregados, `insert_rows` sobre empleados o un `python_transform` habilitado por el host. No añadir una operación nativa ficticia `hire_employees`; un nombre como `payroll.add_employees` es una función curada registrada, con su contrato descubrible, no una operación implícita del motor.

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

1. Normalize every primitive to typed selectors/scope/allocation and prevalidate the whole action batch — partial edits and implicit per-row distribution are forbidden.
2. Apply changes on copies with entity-key alignment, dtype/domain checks and explicit composition — insert/remove invalidates cached masks, and distinct columns remain compatible.
3. Define the host-only CuratedTransformRegistration around RegisteredTransformer and validate version/digest/schema/effects/domains — reuse the A2UI registry without altering it.
4. Validate params through the host Pydantic model in strict mode and check references without invoking the function — A2UI params_schema is descriptive only.
5. Execute one authorized function on copied scalar data/params, validate its selected DataFrame and undeclared effects before adoption — errors and oversized output discard the batch without truncation.
6. Retain can_* adapters and add_action/add_decision interfaces — every path uses the same canonical operations and independent behavior tests.

### `packages/ai-parrot-tools/src/parrot_tools/whatif.py` (MODIFY)

Verified anchor: `class WhatIfDSL:` at `packages/ai-parrot-tools/src/parrot_tools/whatif.py:413`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor: class WhatIfDSL:
# occurrences: 1; verified at packages/ai-parrot-tools/src/parrot_tools/whatif.py:413
from __future__ import annotations
from typing import Any, Callable, Mapping
import pandas as pd
from parrot_tools.whatif_models import ScenarioAction, ScenarioDefinition, DecisionVariable, TransformParameterDomain
from pydantic import BaseModel, ConfigDict
from parrot.outputs.a2ui.recipes.transformers import RegisteredTransformer
# new in existing whatif.py; reused type verified: packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:46
class CuratedTransformRegistration(BaseModel):
    """Host-only policy: validate params/digest/effects; shortcut: one input/output until an authorized multi-input contract."""
    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True, frozen=True)
    registered: RegisteredTransformer
    version: str
    code_digest: str
    params_model: type[BaseModel]
    writes_columns: frozenset[str]
    output_dtypes: dict[str, str]
    changes_rows: bool = False
    optimizable_params: dict[str, TransformParameterDomain]
    # FILL IN: validate host policy and derive normalized contract digest — §2/AC19/AC20.

# MODIFY verified: packages/ai-parrot-tools/src/parrot_tools/whatif.py:413
class WhatIfDSL:
    """Compose validated tabular changes while preserving the original dataframe."""
    def __init__(self, df: pd.DataFrame, name: str = "scenario", *, definition: ScenarioDefinition | None = None,
                 transforms: Mapping[str, CuratedTransformRegistration] | None = None):
        """Snapshot scalar data and host-authorized registrations; validate references, schema and params (§2)."""
    def add_action(self, action: ScenarioAction) -> "WhatIfDSL":
        """Append a fixed logical action; reject unknown keys, missing matches and conflicting effects."""
    def add_decision(self, decision: DecisionVariable) -> "WhatIfDSL":
        """Register one bounded choice and its dependent effects; require valid domain and finite coefficients."""
    def _apply_action(self, action: Action | ScenarioAction, df: pd.DataFrame | None = None) -> pd.DataFrame:
        """Apply to a copy; reject invalid/oversize curated output, undeclared effects and partial mutation."""
```

**Why**: Action application, CuratedTransformRegistration and DSL wiring. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/tests/test_whatif_operations.py` (CREATE)

```python
"""Behavioral acceptance for operations; complete bounded cases before delivery."""
from __future__ import annotations
import pandas as pd
import pytest
from parrot_tools.whatif import WhatIfDSL, CuratedTransformRegistration
from parrot.outputs.a2ui.recipes.transformers import TransformerRegistry
from parrot_tools.whatif_models import ScenarioAction, ScenarioDefinition

def test_increment_allocation_insert_remove_preserve_base() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

def test_selector_conflicts_and_proportional_key_alignment() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.
```

**Why**: Behavioral tests and independent oracles. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/tests/test_whatif_curated.py` (CREATE)

```python
"""Behavioral acceptance for curated; complete bounded cases before delivery."""
from __future__ import annotations
import pandas as pd
import pytest
from parrot_tools.whatif import WhatIfDSL, CuratedTransformRegistration
from parrot.outputs.a2ui.recipes.transformers import TransformerRegistry
from parrot_tools.whatif_models import ScenarioAction, ScenarioDefinition

def test_curated_params_and_references_validate_without_execution() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

def test_curated_output_effects_limits_and_atomicity() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.
```

**Why**: Behavioral tests and independent oracles. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### FILL IN checklist

- [ ] Normalize every primitive to typed selectors/scope/allocation and prevalidate the whole action batch — partial edits and implicit per-row distribution are forbidden.
- [ ] Apply changes on copies with entity-key alignment, dtype/domain checks and explicit composition — insert/remove invalidates cached masks, and distinct columns remain compatible.
- [ ] Define the host-only CuratedTransformRegistration around RegisteredTransformer and validate version/digest/schema/effects/domains — reuse the A2UI registry without altering it.
- [ ] Validate params through the host Pydantic model in strict mode and check references without invoking the function — A2UI params_schema is descriptive only.
- [ ] Execute one authorized function on copied scalar data/params, validate its selected DataFrame and undeclared effects before adoption — errors and oversized output discard the batch without truncation.
- [ ] Retain can_* adapters and add_action/add_decision interfaces — every path uses the same canonical operations and independent behavior tests.
- [ ] Re-verify edited anchors after dependencies, preserve prior implementations and remove every blueprint placeholder.
- [ ] Run the declared task validations and Black/Ruff for changed Python files; retain evidence in artifacts/logs/FEAT-1021/.

## Acceptance Criteria

- [ ] **AC01 (task-owned portion):** desconocidos/JSON inválido/NaN/Inf/parámetros ignorados/lotes parcialmente inválidos se rechazan con código y sin mutar el escenario (F08–F11).
- [ ] **AC05 (task-owned portion):** incrementos absolutos y dos altas por filas funcionan desde cero y con sueldos diferentes, sin modificar la base.
- [ ] **AC06 (task-owned portion):** selector exacto, múltiples entidades, conflictos explícitos y alineación después de exclusión (F10–F13/F18).
- [ ] **AC19 (task-owned portion):** `python_transform` referencia una función host registrada en A2UI por nombre/versión y params tipados; `list_transformers` y todas las vías de invocación aplican allowlist del scope, default deny y revocación. Ningún payload puede registrar/importar/ejecutar código fuente ni elegir el digest.
- [ ] **AC20 (task-owned portion):** contratación curada produce 12 empleados/36.000 y delta 6.000; baseline intacto, métricas/publicación coherentes, errores/salidas inválidas o excesivas descartan el lote sin truncar y sin efectos parciales.
- [ ] **AC18 (task-owned portion):** no se añaden archivos públicos, símbolos ni dependencias fuera del contrato de §3/§6/§7; los cuatro bloques P0–P3 están entregados.
- [ ] All assigned test cases pass with independent assertions; no mandatory acceptance is skipped, xfailed or satisfied by a mocked solver.
- [ ] Black/Ruff pass for changed Python files; no undeclared public files, symbols or dependencies.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/test_whatif_operations.py packages/ai-parrot-tools/tests/test_whatif_curated.py -q --timeout=45`

## Test Specification

| Assigned behavior | Module | Independent oracle / contract |
|---|---|---|
| `test_whatif_operations.py`: suma absoluta/asignación | M3 | Delta total +2 no se transforma en +2 por cada fila; reparto entero imposible se rechaza |
| `test_whatif_operations.py`: filas, claves y base cero | M3 | Dos altas distintas, sin colisión; nueva unidad vacía puede recibir altas; input intacto |
| `test_whatif_operations.py`: selección/composición | M3 | F10/F11/F13; misma entidad, columnas distintas compatibles; varios valores se aplican completos |
| `test_whatif_operations.py`: alineación/propagación | M3 | F12/F18; exclusión + proporcional produce 24.000 para B, o dependencia ausente falla antes de mutar |
| `test_whatif_curated.py`: registro host y params | M1/M3 | Reutilizar registro A2UI real; rechazar refs/params extra, no finitos, alias/columnas incorrectos; no ejecutar durante validación/descubrimiento |
| `test_whatif_curated.py`: salida/composición/atomicidad | M3 | Preservar baseline tras mutación y excepción; rechazar exceso de filas/bytes, dtypes/columnas no declarados, claves duplicadas y conflictos no compuestos |

## Agent Instructions

1. Implement in the FEAT-1021 feature worktree, provisioned by sdd-start; never on dev. Read `sdd/specs/whatif-scenario-evolution.spec.md` and this task.
2. Confirm dependencies are done in `sdd/tasks/index/whatif-scenario-evolution.json`. Verify source contracts and dependency-created anchors before editing.
3. Modify only declared files; preserve changes from other tasks. This codebase is shared. Report genuine spec gaps rather than inventing public APIs.
4. Complete all blueprint behavior and run Validation Commands with the activated shared environment and appropriate package PYTHONPATH in the worktree. Store logs under artifacts/logs/FEAT-1021/.
5. Commit implementation files only, then use `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; do not manually move the task or claim unrun checks.
6. Commit only the resulting per-spec SDD state. Product implementation and validation remain future work at task-generation time.

## Completion Note

- Task: TASK-6394
- Feature: whatif-scenario-evolution
- Implementation SHA: c1104ff8c0e37983c91f679b5c6b1a79d621be95
- Closed at (UTC): 2026-12-13T00:44:37+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 289.8s · Tokens: 4863986 in / 22694 out |
