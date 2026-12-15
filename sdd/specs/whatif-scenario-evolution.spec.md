---
type: feature
base_branch: dev
projects: [ai-parrot-tools, ai-parrot]
tags: [whatif, scenarios, payroll, optimization, functional-tests, curated-python]
docs:
  policy: required
  pages: [wiki/tools/whatif_scenarios.md]
  api_modules: [parrot_tools.whatif, parrot_tools.whatif_toolkit, parrot_tools.whatif_models, parrot_tools.whatif_runtime, parrot_tools.whatif_temporal]
---

# Feature Specification: What-If Scenario Evolution — P0/P1/P2/P3

**Feature ID**: FEAT-1021
**Date**: 2026-12-12
**Author**: Jesus Lara / Codex
**Status**: approved
**Target version**: next

## 1. Motivation & Business Requirements

### Problem Statement

El simulador debe transformar un dataframe para responder preguntas como «¿qué pasa con el payroll si contratamos dos empleados?», preservando la base y haciendo explícitos cambios, supuestos, límites y resultados. Hoy WhatIfDSL/WhatIfToolkit sirven para porcentajes y exclusiones, pero faltan cambios absolutos y altas de entidades; existen incoherencias entre métricas publicadas y calculadas, validaciones silenciosas y diferencias entre simular y optimizar.

Origen: evaluación funcional de esta conversación y `artifacts/whatif_functional_evaluation.md` (2026-12-12; evaluación inicial sobre `26a12cbde2`). Pasaron 130 pruebas existentes y 60 comprobaciones deterministas; 18 contratos adicionales incumplidos quedaron reproducidos. Los artefactos están ignorados por Git: esta spec contiene los contratos y los oráculos necesarios para implementarlos sin depender de esos archivos locales. Evoluciona FEAT-065; su código actual, no su diseño histórico, es la referencia de compatibilidad.

### Goals

- **G0 / P0:** corregir los 18 hallazgos aplicables mediante validación estricta, métricas consistentes, factibilidad explícita y contratos separados de simulación y optimización.
- **G1 / P1:** soportar cambios absolutos, inserción/eliminación de filas, selectores precisos, dependencias de métricas, agregaciones correctas, escenarios versionados y seguimiento de resultados.
- **G2 / P2:** eliminar evaluaciones repetidas, limitar búsqueda y memoria, ejecutar trabajo CPU fuera del event loop y unificar la integración con PandasAgent y la herramienta anterior.
- **G3 / P3:** incluir fechas de efecto, costes recurrentes/únicos, sensibilidad, Monte Carlo reproducible y búsqueda de decisiones enteras; reutilizar las herramientas estadísticas existentes.
- **G4:** entregar una tarea obligatoria de pruebas funcionales P0–P3, con datasets sintéticos, oráculos independientes y validación del dataframe publicado.
- **G5 / P0–P3:** admitir transformaciones Python escritas, curadas y desplegadas por el usuario desarrollador, referenciadas por nombre y versión; reutilizar el registro A2UI con autorización, parámetros validados, ejecución acotada y resultados reproducibles. Ampliación solicitada y confirmada por el usuario el 2026-12-12 tras revisar A2UI.

### Non-Goals (explicitly out of scope)

- Ejecutar altas reales de empleados, modificar la fuente de negocio o calcular obligaciones fiscales/laborales.
- Inferir salarios, productividad, causalidad, divisas o tasas sin un dato o supuesto explícito.
- Sustituir Prophet por un modelo predictivo: P3 es proyección contable de eventos conocidos, no forecasting.
- Recibir código fuente, rutas de importación o callables mediante herramientas/escenarios, instalar plugins en ejecución o proporcionar un sandbox para código de usuarios no confiables. La curación y el despliegue pertenecen al host.
- Deferred: UI específica — justificar con un requerimiento de interacción adicional; los resultados serán estructurados y renderizables por consumidores existentes.
- Deferred: optimizador MILP externo, GPU y distribuciones correlacionadas — justificar con problemas que excedan la búsqueda discreta acotada de esta entrega.
- Deferred: almacenamiento durable compartido de escenarios — esta entrega acota y aísla el estado en memoria; persistencia entre reinicios requiere un contrato de almacenamiento y retención propio.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:deb766458f3e7d18dfe2e2a054c7b20e75f0b2ea7e7176014c3465a394cd4b93 evaluation_digest=sha256:e6431b79cec128004f160690fc2443f5dd7d8cf0856774ee15033de7c1ca29d5 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Conservar `WhatIfDSL`, `MetricsCalculator`, `ScenarioOptimizer`, `ScenarioResult` y `WhatIfToolkit` como puntos de entrada. Añadir solo tres archivos de producto: contratos Pydantic (`whatif_models.py`), ejecución CPU acotada (`whatif_runtime.py`) y proyección temporal (`whatif_temporal.py`). Las herramientas estadísticas existentes consumen el mismo cálculo. Para Python curado reutilizar `TransformerRegistry` y `RegisteredTransformer` de A2UI, con metadatos/validación propios de WhatIf en los archivos anteriores y `whatif.py`; no crear un segundo motor ni un framework de plugins. No modificar A2UI ni reutilizar su adaptador linked basado en hilos y truncamiento.

La implementación contiene los cuatro bloques; P3 no queda diferido. El orden de entregas es P0 → P1 → P2 → P3, pero las dependencias de tareas se derivan de símbolos consumidos y escritores sobre el mismo archivo, no de etiquetas de prioridad.

```mermaid
flowchart LR
    Agent[PandasAgent / llamadas programáticas] --> Toolkit[WhatIfToolkit / adaptador WhatIfTool]
    Toolkit --> Snapshot[DatasetManager de la sesión: snapshot + definición]
    Snapshot --> Runtime[Proceso CPU acotado]
    Runtime --> DSL[WhatIfDSL: acciones fijas o decisiones]
    Host[Registro A2UI y funciones curadas del host] --> Runtime
    DSL --> Curated[python_transform: referencia validada y copia aislada]
    Curated --> Metrics
    DSL --> Metrics[MetricsCalculator: dependencias y agregación]
    DSL --> Time[Proyección temporal P3]
    Runtime --> Stats[Sensibilidad / Monte Carlo / umbral existentes]
    Metrics --> Result[ScenarioResult y resumen coherentes]
    Time --> Result
    Stats --> Result
    Result --> Catalog[Resultado versionado en catálogo de origen]
```

### Execution semantics — normative

1. **`mode="simulate"`:** aplicar todas las acciones fijas, en el orden declarado, a una copia. Evaluar las restricciones sobre el resultado final. Un presupuesto incumplido produce `feasible=False` y sus razones, conservando el resultado hipotético; nunca sustituirlo por la base. Validar todas las acciones antes de cualquier mutación. Una acción inválida invalida el lote; no publicar resultados parciales.
2. **`mode="optimize"`:** aplicar primero las acciones fijas obligatorias, luego elegir alternativas dentro de límites declarados. La combinación vacía de decisiones es candidata, pero mantiene las acciones fijas. Cada combinación se evalúa desde la misma base, con el orden definido, y las restricciones se comprueban al final; un estado intermedio no factible no descarta una combinación final factible. Una acción con parámetros vinculados a decisiones es una plantilla obligatoria parametrizada: resolver los valores del candidato antes de ejecutar la secuencia completa una vez; no ejecutarla primero con sus params originales ni reordenarla respecto a otras acciones.
3. **`mode="auto"` para compatibilidad:** sin objetivos/decisiones, resolver a `simulate`; con objetivos o decisiones, a `optimize`. Restricciones por sí solas no activan optimización. Rangos porcentuales no degenerados sin objetivo ni decisión explícita devuelven `AMBIGUOUS_ACTION`, en vez de elegir el primer porcentaje.
4. `greedy` conserva su condición heurística: nunca declarar optimalidad global ni inviabilidad demostrada si simplemente no encuentra solución. `exhaustive` considera combinaciones compatibles y la opción vacía; solo declara `optimal=True` si terminó el espacio completo. `genetic` queda como alias de `exhaustive`, con aviso de deprecación. El mismo conjunto de acciones fijas da igual resultado con ambos nombres de algoritmo.
5. El coste interno anterior `action.cost * 10` deja de penalizar objetivos sin autorización. Cada objetivo especifica `weight > 0` y una escala positiva; en ausencia de escala, usar `max(abs(baseline), 1)` y devolverla como supuesto visible. Sumar contribuciones normalizadas; desempatar con menos decisiones y luego orden lexicográfico estable de IDs. Costes empresariales son métricas/fórmulas explícitas, no esa heurística.
6. Separar `execution_status`, `feasible`, `search_complete` y `optimal`. `limit_reached` puede incluir el mejor candidato factible hallado, etiquetado como parcial. `no_feasible_candidate` solo describe el espacio efectivamente explorado; sin candidato factible `result_df=None` y no se publica una base ficticia como resultado.

### Metrics and formulas — normative

- Materializar las métricas derivadas en orden topológico sobre el dataframe ya modificado; reemplazar columnas derivadas preexistentes. Informe, restricciones, objetivos, estadísticas y dataset publicado usan esa misma evaluación.
- Agregaciones explícitas: `sum`, `mean`, `weighted_mean`, `ratio_of_sums`, `count`, `nunique`, `last`. `ratio_of_sums` identifica numerador y denominador; `weighted_mean` identifica pesos. No sumar ratios, identificadores ni headcount a través de periodos por inferencia de nombre.
- Las columnas numéricas aditivas de llamadas antiguas conservan `sum`; las métricas con división requieren agregación explícita si se reportan, optimizan o restringen. Las fórmulas `<affected>_per_<base>` pueden actuar como auxiliares no reportadas. El mensaje de validación explica cómo declarar su agregación.
- `pct_change = (scenario - baseline) / abs(baseline) * 100`; base cero y cambio cero → 0; base cero y cambio distinto de cero → `None` con `ZERO_BASELINE`. Un límite porcentual sobre ese cambio no se cumple automáticamente: estado `undefined`, tratado como no factible. Un ratio con denominador cero tiene la misma política. No emitir NaN/Inf en JSON ni asumir que son cero.
- Política predeterminada de nulos: `error` para columnas usadas en acciones/fórmulas/objetivos/restricciones. Alternativa explícita `skip` solo en agregaciones, reportando conteos válidos y omitidos; todos nulos → indefinido. No imputar valores. Duplicados de nombres de columnas y claves de entidad → error. Dtypes deben conservarse salvo conversión declarada; dominio entero rechaza fracciones, sin redondeo oculto.
- Fórmulas: `ast.parse(mode="eval")` y evaluación de nodos permitidos, sin `eval` general. Nombres de columnas, constantes numéricas finitas, `+ - * /`, signos unarios, comparaciones vectoriales y funciones enumeradas `abs`, `minimum`, `maximum`, `where`, `clip`, `sqrt`, `log`, `exp`; aceptar los equivalentes `np.<nombre>` como alias validado exacto. Rechazar otros atributos, subscripts, comprehensions, lambdas, imports y llamadas arbitrarias. Límite 4.096 caracteres, 256 nodos y profundidad 32; dependencias desconocidas o ciclos fallan antes de ejecutar. Las funciones con dominio inválido siguen la política de valores no finitos.
- Metadatos de unidad/moneda y periodo forman parte del contrato de comparación. No realizar conversiones implícitas. Dinero: cálculo sin redondeos intermedios, presentación a precisión declarada y pruebas con tolerancia de 0,01; no convertir errores de factibilidad mayores que esa tolerancia en aprobaciones.

### Operations and scope — normative

Operaciones canónicas: `scale`, `increment`, `set_value`, `insert_rows`, `remove_rows`, `scale_proportional`. Los nombres antiguos se normalizan a estas operaciones. `where` es una lista conjuntiva de filtros tipados (`eq`, `in`, `gt`, `ge`, `lt`, `le`, `is_null`), sin expresiones ejecutables. Lista vacía selecciona todo. Cero coincidencias devuelve `NO_MATCH`; una operación sin efecto debe declararse como tal, nunca contarse como cambio aplicado.

- `scale`: multiplicador declarado; los porcentajes antiguos se convierten una vez a multiplicador.
- `increment`: delta por fila, por grupo o total. Para `scope=total/per_group`, distribuir por `allocation="equal"` o una columna de pesos explícita; pesos finitos no negativos y suma positiva. No repartir un total silenciosamente como delta por fila.
- `set_value`: valor por fila seleccionada; no confundirlo con fijar una suma total. Los totales se expresan mediante incremento y distribución.
- `insert_rows`: filas completas con el mismo esquema base; las columnas derivadas se calculan y no se aceptan como entradas. Exigir clave de entidad definida en el escenario; claves sintéticas deterministas del escenario/revisión/posición cuando se soliciten, rechazando colisiones. No copiar IDs de empleados existentes.
- `remove_rows`: retirar filas seleccionadas; `allow_empty=False` por defecto. Con `allow_empty=True`, sumas/conteos son cero y otras agregaciones indefinidas, con evaluación de restricciones normal.
- `scale_proportional`: relaciones explícitas entre driver y columnas afectadas. Adaptar la convención antigua `_per_` y fallar si falta una relación. Ratio por unidad anclado a la base, alineado por clave; filas nuevas requieren ratio explícito. Rechazar conflictos con otra escritura sobre la misma columna/fila salvo que el usuario declare `compose=True`; entonces el orden y el resultado quedan en el registro de acciones. Dos columnas distintas de la misma entidad no son alternativas por defecto.
- Una acción lógica sobre A y B aplica a ambas entidades. `max_actions` limita decisiones de optimización; para simulación fija es un guard de tamaño que rechaza exceso, nunca trunca. `quick_impact` acepta una acción lógica con varias entidades; `group_by` heredado en esa vía devuelve `UNSUPPORTED_PARAMETER` con indicación de usar un selector o el flujo completo.
- La receta de contratación usa `increment` sobre agregados, `insert_rows` sobre empleados o un `python_transform` habilitado por el host. No añadir una operación nativa ficticia `hire_employees`; un nombre como `payroll.add_employees` es una función curada registrada, con su contrato descubrible, no una operación implícita del motor.

### Curated Python transformations — normative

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

### Scenario state, catalog and compatibility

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

### P2 execution and budgets

- Una evaluación de métricas por candidato se comparte con objetivos y restricciones. Reutilizar DAG y máscaras mientras la base y selectores no cambien; invalidar al insertar/eliminar filas. Materializar el resultado final una vez, sin recalcular desde la tabla o el veredicto.
- `ExecutionLimits`: `max_evaluations=10000`, `timeout_s=30`, `max_rows=1000000`, `max_input_bytes=268435456`, `max_workers=1`, `queue_size=4`. Límites positivos, internos y configurables por el host; la entrada LLM solo puede reducirlos. Estimar combinaciones antes de ejecutar, generar grupos compatibles directamente y detener por contador o deadline. Si el espacio excede el presupuesto, `SEARCH_SPACE_LIMIT` exige restringirlo o elegir explícitamente greedy; no cambiar de algoritmo silenciosamente.
- Todas las llamadas async a simulación/estadísticas despachan el trabajo CPU a procesos `spawn`; mantener la DSL síncrona para uso programático. Un proceso activo por toolkit y cola limitada, sin pasar catálogo, agente o credenciales al hijo. El límite de entrada se valida antes de serializar.
- No confiar en `Future.cancel()` para detener procesos en Python 3.12. Usar un proceso dedicado al trabajo, canal acotado y señal de cancelación, con polling async; deadline/cancelación terminan el proceso, lo recolectan y liberan recursos. No crear un executor nuevo por candidato. `_close` cancela/recolecta trabajos y llama `super()._close()`.
- El resultado del hijo es calculado internamente; no aceptar pickle aportado por usuarios. Errores del proceso se normalizan a `WORKER_FAILED`/`TIMEOUT`; no publicar resultados de un trabajo cancelado ni mutar la base.

### P3 temporal and analytical contracts

- Proyección sobre fechas civiles y periodos mensuales cerrados por la izquierda: horizonte `[start, end)`. `start/end` deben ser límites de mes; máximo 120 meses. Fechas de efecto pueden ser cualquier día. Una fila representa una entidad con vigencia `[effective_from, effective_to)`; valores existentes sin fechas se consideran activos durante todo el horizonte solo si esa convención se declara.
- Cada columna temporal se clasifica: `recurring` (importe por mes), `one_time` (importe en fecha de efecto), `stock` (estado al cierre del periodo). Recurring se prorratea por días activos/días reales del mes; one-time aparece una vez en el periodo que contiene su fecha; stock no se suma entre meses. La base y el escenario se proyectan con idéntico calendario. Diferenciar headcount al cierre de FTE medio del periodo.
- `project_scenario` genera un dataframe largo con clave de entidad + `period_start` + métricas base/escenario/delta. El resultado corriente sigue siendo `result_df`; la proyección es `projection_df`, publicada con sufijo `_projection`. Agregación de horizonte: suma de flujos, último stock y ratios recalculados desde sus componentes, nunca suma de ratios o stocks. Presupuestos admiten alcance `overall` o `per_period`.
- Un `DecisionVariable` entero enumera `[lower, upper]` inclusivo con paso entero positivo y selector declarado; pasos continuos se discretizan explícitamente. Para «máximo número de contrataciones», vincular el incremento de headcount y el coste por alta al mismo valor de decisión, mediante `bindings` con coeficientes declarados. No inferir monotonicidad ni redondear una raíz continua para declarar factible un entero.
- Integrar sensibilidad, Monte Carlo y umbral con `analyze_scenario(scenario_id, analysis, parameters)`. Entradas estadísticas se validan con los esquemas existentes extendidos; usan la base o resultado elegido explícitamente, con mismo catálogo, métricas, límites y revisión. No duplicar las tres herramientas.
- Monte Carlo: `seed` de entrada opcional; si se omite, generar y devolver la semilla. Pasarla a `np.random.default_rng(seed)` y devolver versiones numpy/modelo para reproducibilidad dentro del mismo entorno. Misma semilla, definición y snapshot → mismos arrays/resúmenes. Distribuciones existentes independientes; validar parámetros/percentiles. Muestras fuera del dominio o inválidas se cuentan y no se recortan silenciosamente; con ninguna válida devolver error, con algunas inválidas reportar fracción y percentiles condicionados a muestras válidas. Devolver probabilidad empírica de incumplir cada restricción y tamaños de muestra; no presentar percentiles como garantías causales.
- Sensibilidad usa variaciones explícitas de una variable y el evaluador común; preservar ranking/tornado estructurado. Umbral continuo reutiliza `brentq` cuando existe cambio de signo y dominio válido; decisiones enteras usan enumeración acotada y comprobación de restricciones. Un «no encontrado» no se transforma en 0. No añadir una dependencia de optimización.

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `MetricsCalculator` / `ScenarioOptimizer` / `WhatIfDSL` | extend | Un motor numérico común, sin wrappers redundantes |
| `DatasetManager.add_dataframe/remove` | use | Solo copias de resultados y limpieza de nombres propios |
| `PandasAgent.session_dataset_manager_scope` | reuse | Resolver catálogo de la petición y evitar capturas globales |
| `AbstractToolkit._close/get_tools` | reuse | Ciclo de vida y exposición explícita de métodos públicos |
| `SensitivityAnalysisTool`, `MonteCarloSimulationTool`, `BreakEvenAnalysisTool` | extend/reuse | Cálculo existente con métricas y contexto de escenario |
| `WhatIfTool` | compatibility adapter | Una implementación del contrato, preservando la API anterior |
| `TransformerRegistry` / `RegisteredTransformer` | reuse | Registro host A2UI y contrato callable; validación/versión/autorización WhatIf en M1/M3/M5/M6 |

### Data Models

Todos los nuevos modelos en `parrot_tools.whatif_models` son Pydantic v2 con `extra="forbid"`, validación de finitos, límites y discriminadores. Los DataFrames permanecen en `ScenarioResult`/`ScenarioState` internos; no se serializan dentro de `ScenarioSummary`. No importar `whatif` desde `whatif_models` (evitar ciclo).

| Modelo / contrato público nuevo | Campos normativos |
|---|---|
| `RowFilter` | `column: str`, `operator: Literal[eq,in,gt,ge,lt,le,is_null]`, `value: scalar or list[scalar]`; aridad validada por operador |
| `MetricDefinition` | `name`, `formula: str or None`, `aggregation`, `numerator/denominator/weight_column: str or None`, `unit/currency: str or None`, `domain: integer or real`, `null_policy: error or skip`, `report: bool=True`, `horizon_aggregation: sum or last or ratio_of_sums` |
| `ScenarioAction` | `id`, `operation` (incluye `python_transform`), `where: list[RowFilter]`, `column: str or None`, `value: scalar or None`, `scope: per_row or per_group or total`, `group_by: list[str]`, `allocation: equal or weighted or None`, `weight_column`, `rows: list[dict]`, `effects: dict[str,str]`, `compose=False`, `allow_empty=False`, `python: PythonTransformRef or None`; combinación de campos validada por operación |
| `PythonTransformRef` | `transformer`, `version`, `params: dict[str,JSONValue]`, `input_alias="source"`, `output="result"`; nombres no vacíos y payload sin código/rutas/digest del cliente |
| `TransformParameterBinding` | `variable_id`, `action_id`, `parameter`, `offset: float=0`, `coefficient: float=1`; parámetro numérico escalar permitido por el registro; prohibir bindings duplicados sobre el mismo parámetro |
| `TransformParameterDomain` | `domain: integer or real`, `lower/upper/step` finitos, paso positivo; límites host que los candidatos solo pueden restringir |
| `TransformProvenance` | `action_id`, `transformer`, `version`, `code_digest`, `params` normalizados, `input_alias`, `output`, `contract_digest` SHA-256 y `environment_versions: dict[str,str]`; fijado por host, expuesto en resultados |
| `DecisionVariable` | `id`, `domain: integer or real`, `lower/upper/step`, `bindings: list[dict]` (acción de incremento y coeficiente) y `transform_bindings: list[TransformParameterBinding]`; al menos un binding, IDs coherentes; incrementos usan cero como no cambio, transformaciones aplican offset según §2 |
| `ExecutionLimits` | Límites P2 definidos arriba; tipo entero/float positivo según corresponda |
| `TemporalConfig` | `start/end: date`, `frequency: Literal[MS]`, `entity_key: list[str]`, `effective_from/effective_to: str or None`, `column_kinds: dict[str, Literal[recurring,one_time,stock]]`, `assume_active_for_horizon: bool=False` |
| `ScenarioDefinition` | `schema_version=1`, `description`, `dataset_name`, `entity_key`, `granularity`, `mode`, `metrics: list[MetricDefinition]`, `actions: list[ScenarioAction]`, `decisions: list[DecisionVariable]`, `assumptions: dict[str,scalar]`, `temporal: TemporalConfig or None`; objetivos/restricciones existentes se normalizan en el motor |
| `MetricDelta` | `baseline/value/change/pct_change: float or None`, `unit/currency`, `valid_count/omitted_count`, `reason: str or None` |
| `ConstraintEvaluation` | `metric`, `scope`, `period: date or None`, `status: satisfied or violated or undefined`, `actual/limit: float or None`, `reason` |
| `ScenarioSummary` | `schema_version`, `scenario_id`, `run_id`, `revision`, `baseline_fingerprint`, `execution_status`, `feasible: bool or None`, `search_complete`, `optimal`, `metrics: dict[str,MetricDelta]`, `constraints`, `actions_requested/applied/rejected`, `assumptions`, `warnings`, `evaluations`, `elapsed_s`, `result_dataset/projection_dataset: str or None`, `transforms: list[TransformProvenance]` |

Modelo host **`CuratedTransformRegistration`**, definido en `whatif.py` por M3 (no importarlo desde modelos JSON): Pydantic con `extra="forbid"`, `arbitrary_types_allowed=True`, `frozen=True`; campos `registered: RegisteredTransformer`, `version: str`, `code_digest: str`, `params_model: type[BaseModel]`, `writes_columns: frozenset[str]`, `output_dtypes: dict[str,str]`, `changes_rows: bool=False`, `optimizable_params: dict[str,TransformParameterDomain]`. Nunca serializarlo al LLM. El nombre lo aporta `registered.manifest.name` y debe coincidir con la clave del mapping. Derivar `contract_digest` de schema Pydantic, columnas, dtypes, alias y dominios normalizados; validar el registro al construirlo. No redefinir `RegisteredTransformer` ni hacer otra implementación del registro.

`DerivedMetric`, `WhatIfAction`, `WhatIfObjective`, `WhatIfConstraint` siguen exportados desde `whatif.py`. Añadir campos opcionales compatibles para agregación, escala, selector y alcance; normalizar a los modelos anteriores. Parámetros JSON inválidos dejan de convertirse a `{}`. El modo estructurado acepta dicts JSON y modelos, con idéntica validación por la capa de herramientas.

Compatibilidad curada en `add_actions`/`quick_impact`/legacy: `WhatIfAction.type` o `action_type` vale `python_transform`, `target` contiene el nombre registrado y `parameters` admite exactamente `version`, `params`, `input_alias`, `output`, `compose` y `allow_empty`. El normalizador construye `ScenarioAction.python`, ubica compose/allow_empty en la acción y asigna su ID determinista; rechazar campos duplicados/inventados. La vía legacy sin configuración host conserva default deny.

### New Public Interfaces

Solo se añaden a la superficie LLM `get_scenario`, `clone_scenario`, `analyze_scenario` y `list_transformers`; los seis métodos existentes permanecen: diez herramientas. Helpers CPU, registro host, normalización, limpieza y selección de scope son privados o declarados en `exclude_tools`. Firmas exactas en §3; nombres de modelos definidos exclusivamente en esta sección/§3.

## 3. Module Breakdown

#### Necessity Ladder

R7 se refiere al comportamiento restante que necesita código, aunque reutilice clases existentes. Búsquedas N1–N7 y alternativas examinadas se documentan en §6. No se propone ninguna dependencia nueva.

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Contratos | R7 | Pydantic; `WhatIfAction` — `whatif.py:218`; N1/N7 | G0/G1/G5, AC01/AC02/AC19 | Modelos y normalización discriminada, referencias y procedencia curada | 320 |
| M2: Métricas | R7 | `MetricsCalculator` — `whatif.py:242`; ast/graphlib; N2 | G0/G1, AC03/AC04 | Validación de expresiones, DAG y agregación | 220 |
| M3: Operaciones | R7 | `WhatIfDSL._apply_action` — `whatif.py:708`; `TransformerRegistry`/`RegisteredTransformer` — `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:63/46`; N3/N7 | G0/G1/G5, AC05/AC06/AC19/AC20 | Operaciones, registro host tipado y validación de ejecución curada | 360 |
| M4: Simular/optimizar | R7 | `ScenarioOptimizer`/solvers — `whatif.py:295/834/919`; N3/N7 | G0/G2/G3/G5, AC07/AC08/AC23 | Factibilidad, decisiones/params, evaluación compartida y presupuesto | 270 |
| M5: Estado y resultados | R7 | `ScenarioState`/`_register_result` — `whatif_toolkit.py:39/350`; N4/N7 | G1/G2/G5, AC09/AC10/AC19/AC22 | Revisiones, scope, cuotas, procedencia y descubrimiento autorizado | 290 |
| M6: Runtime CPU | R7 | `multiprocessing`, `asyncio`; patrón spawn en `local_embedding.py:90`; N5/N7 | G2/G5, AC11/AC21 | Trabajo aislado, reconstrucción del catálogo curado, cancelación y cola | 220 |
| M7: Proyección temporal | R7 | pandas fechas; N1/N3 | G3, AC12 | Calendario, vigencia y agregación de flujos/stocks | 160 |
| M8: Análisis estadístico | R7 | Herramientas existentes, `_run_simulations` — `montecarlo.py:117`; N3/N7 | G3/G5, AC13/AC23 | Semillas, contexto, bindings curados y resultados consistentes | 200 |
| M9: Integración y compatibilidad | R7 | `integrate_whatif_toolkit` — `whatif_toolkit.py:1173`; `data.py:848/694`; N4/N7 | G2/G5, AC14/AC19 | Adaptador legacy y wiring host por sesión | 120 |
| M10: Pruebas funcionales | R7 | DatasetManager real y pytest; N6/N7 | G4/G5, AC15/AC16/AC19–AC23 | Pruebas, oráculos y fixtures curados importables | 0 (tests) |
| M11: Documentación | R6 | `wiki/tools/whatif_scenarios.md:5` | AC17 | Actualizar la página existente | 0 |

Totals: 11 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 10 · deferred 3 · est. new LOC 2160 (sin tests; estimación, no cuota; registro A2UI reutilizado dentro de módulos R7).

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | Modelos §2, rechazo de extras y códigos §7 | — |
| M2 | yes | AST permitido, DAG, políticas numéricas y firmas siguientes | — |
| M3 | yes | Operaciones/alcance §2, CuratedTransformRegistration y copia/validación estrictas | — |
| M4 | yes | Modos, puntuación, límites, factibilidad y bindings de params §2 | — |
| M5 | yes | IDs/revisiones/CAS, scopes, procedencia, descubrimiento y publicación §2 | — |
| M6 | yes | spawn, fábrica host importable, autorización fijada, cancelación y limpieza §2 | — |
| M7 | yes | Calendario mensual, prorrateo y tipos temporales §2 | — |
| M8 | yes | Herramientas existentes, seed, bindings y snapshots por muestra §2 | — |
| M9 | yes | Proveedores dinámicos, adaptador único, pruebas por sesión | — |
| M10 | yes | Oráculos y task funcional detallados §4 | — |
| M11 | yes | Página y contenido §10 | — |

### Module 1: Contratos validados P0/P1

- **Paths:** CREATE `packages/ai-parrot-tools/src/parrot_tools/whatif_models.py`; MODIFY `packages/ai-parrot-tools/src/parrot_tools/whatif.py` (modelos de entrada).
- **Responsibility:** implementar todos los modelos de §2, validación cruzada y normalización de formatos previos. Los tipos literales de la tabla son valores de enum, no nombres importables ya existentes.
- **Depends on:** Pydantic existente.
- **Tests:** CREATE `packages/ai-parrot-tools/tests/test_whatif_contracts.py`.
- **Interface Skeleton:**

```python
# new: parrot_tools.whatif_models; cada modelo de la tabla §2 hereda BaseModel.
class ScenarioDefinition(BaseModel):
    """Validated schema-versioned definition; reject unknown operations, fields and invalid limits."""

class ScenarioSummary(BaseModel):
    """JSON-safe execution and feasibility result; never serialize a dataframe or non-finite float."""

class PythonTransformRef(BaseModel):
    """Name/version/params reference only; forbid source code, imports and client-supplied digests."""

class TransformParameterBinding(BaseModel):
    """Bind one declared numeric parameter to a decision/sample; reject duplicate targets and invalid domains."""

class TransformParameterDomain(BaseModel):
    """Finite host-declared bounds and positive step; candidates cannot widen them."""

class TransformProvenance(BaseModel):
    """Immutable JSON execution identity and normalized params; never expose Python objects or host paths."""

# MODIFY verified: packages/ai-parrot-tools/src/parrot_tools/whatif.py:218
class WhatIfAction(BaseModel):
    """Preserve type/target/parameters; validate and normalize only supported operation contracts."""
    def to_scenario_action(self) -> ScenarioAction:
        """Return the canonical action or raise a coded validation error without applying any mutation."""
```

### Module 2: Métricas coherentes P0/P1

- **Paths:** MODIFY `packages/ai-parrot-tools/src/parrot_tools/whatif.py` (MetricsCalculator y ScenarioResult).
- **Responsibility:** AST restringido, dependencias, agregaciones, definición numérica y materialización común. Conservar llamadas existentes a `register_metric` y `get_base_value`; las nuevas métricas usan `register_definition`.
- **Depends on:** M1 (`MetricDefinition`, `MetricDelta`, `ScenarioSummary`); escritura compartida en whatif.py.
- **Tests:** CREATE `packages/ai-parrot-tools/tests/test_whatif_metrics.py`.
- **Interface Skeleton:**

```python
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

### Module 3: Operaciones y granularidad P0/P1

- **Paths:** MODIFY `packages/ai-parrot-tools/src/parrot_tools/whatif.py` (WhatIfDSL/Action).
- **Responsibility:** aplicar primitivas y Python curado de §2 sobre snapshot, selecciones y claves; mantener los `can_*` como adaptadores. Reutilizar el registro A2UI y añadir `CuratedTransformRegistration`, normalización de params, comprobación de salida/efectos y copias. Validador previo evita efectos parciales, columnas faltantes y conflictos silenciosos. No añadir una herramienta que registre código.
- **Depends on:** M1 y M2; escritura compartida en whatif.py.
- **Tests:** CREATE `packages/ai-parrot-tools/tests/test_whatif_operations.py` y `packages/ai-parrot-tools/tests/test_whatif_curated.py`.
- **Interface Skeleton:**

```python
# new in existing whatif.py; reused type verified: packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:46
class CuratedTransformRegistration(BaseModel):
    """Host-only policy: validate params/digest/effects; shortcut: one input/output until an authorized multi-input contract."""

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

### Module 4: Semántica, búsqueda y presupuesto P0/P2/P3

- **Paths:** MODIFY `packages/ai-parrot-tools/src/parrot_tools/whatif.py` (ScenarioOptimizer/solvers).
- **Responsibility:** modos separados, métricas una vez, candidatos factibles, cero decisiones, coste normalizado, dominios enteros y límites de búsqueda. Resolver `transform_bindings` antes de aplicar la secuencia una vez por candidato; validar dominios permitidos, nunca acumular cambios entre candidatos. No asumir que greedy demuestra inviabilidad/optimalidad.
- **Depends on:** M1–M3; consume acciones normalizadas y `MetricsCalculator`.
- **Tests:** CREATE `packages/ai-parrot-tools/tests/test_whatif_solver.py` y `test_whatif_performance.py` en el mismo directorio.
- **Interface Skeleton:**

```python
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

### Module 5: Estado, comparación y publicación P1

- **Paths:** MODIFY `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py`.
- **Responsibility:** validar lotes, normalizar rutas rápida/completa, revisiones y snapshots, scope confiable, retención, comparación compatible y salida estructurada. Añadir descubrimiento autorizado, procedencia y invalidación por cambios del catálogo curado. `ScenarioState` pasa a modelo Pydantic interno con tipos DataFrame permitidos, preservando sus atributos previos; retiene las referencias curadas fijadas por revisión.
- **Depends on:** M1–M4; M6 se conecta después mediante un helper privado, sin introducir una segunda API de ejecución.
- **Tests:** CREATE `packages/ai-parrot-tools/tests/test_whatif_lifecycle.py`.
- **Interface Skeleton:**

```python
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

### Module 6: Ejecución CPU y cancelación P2

- **Paths:** CREATE `packages/ai-parrot-tools/src/parrot_tools/whatif_runtime.py`; MODIFY `whatif_toolkit.py` para conexión y `_close`.
- **Responsibility:** procesos spawn de trabajos completos, entrada limitada, cola, resultado, timeout/cancelación y limpieza. Reconstruir el catálogo curado mediante fábrica host importable y verificar las referencias autorizadas fijadas por el padre. Proyección/estadística siguen usando funciones internas concretas; las transformaciones son registros curados, nunca callables arbitrarios enviados por una herramienta.
- **Depends on:** M1/M3/M4/M5; consume `CuratedTransformRegistration`, devuelve `ScenarioResult` y no registra datasets.
- **Tests:** CREATE `packages/ai-parrot-tools/tests/test_whatif_runtime.py`.
- **Interface Skeleton:**

```python
# new: packages/ai-parrot-tools/src/parrot_tools/whatif_runtime.py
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

# MODIFY verified: whatif_toolkit.py:169; lifecycle inherited from parrot/tools/toolkit.py:451
class WhatIfToolkit(AbstractToolkit):
    async def _close(self) -> None:
        """Release owned runtime/jobs and snapshots, then await the inherited lifecycle hook."""
```

### Module 7: Proyección temporal P3

- **Paths:** CREATE `packages/ai-parrot-tools/src/parrot_tools/whatif_temporal.py`; MODIFY `whatif.py` para incluir proyección en resultado.
- **Responsibility:** calendario, prorrateo, importes únicos, stock y restricciones por periodo sobre los dos estados.
- **Depends on:** M1–M4 (`TemporalConfig`, métricas, acciones); consumir M6 desde el toolkit, sin crear otro proceso.
- **Tests:** CREATE `packages/ai-parrot-tools/tests/test_whatif_temporal.py`.
- **Interface Skeleton:**

```python
# new: packages/ai-parrot-tools/src/parrot_tools/whatif_temporal.py
def project_scenario(base_df: pd.DataFrame, result_df: pd.DataFrame,
                     config: TemporalConfig, metrics: list[MetricDefinition]) -> pd.DataFrame:
    """Return entity-period base/scenario/delta data; reject invalid dates, unknown units and ambiguous recurrence."""
```

### Module 8: Sensibilidad, Monte Carlo y umbrales P3

- **Paths:** MODIFY `sensitivity_analysis.py`, `montecarlo.py`, `breakeven.py`, `whatif_toolkit.py` y `whatif_runtime.py` bajo `packages/ai-parrot-tools/src/parrot_tools/`.
- **Responsibility:** introducir entradas de contexto/semilla y reutilizar las implementaciones existentes dentro del runtime, usando métricas materializadas y límites comunes. Aplicar `parameter_bindings` validados de §2 a cada muestra/variación, con procedencia y snapshot independiente. Factorizar solo el cálculo necesario en helpers privados de esos archivos.
- **Depends on:** M1/M2/M3/M4/M5/M6/M7.
- **Tests:** CREATE `packages/ai-parrot-tools/tests/test_whatif_statistics.py`; conservar tests estadísticos existentes como regresión.
- **Interface Skeleton:**

```python
# MODIFY verified: packages/ai-parrot-tools/src/parrot_tools/montecarlo.py:35
class MonteCarloInput(BaseModel):
    """Existing input, extended with optional seed and explicit metric definitions; validate domain/percentiles."""
    seed: int | None = None

# MODIFY verified: packages/ai-parrot-tools/src/parrot_tools/montecarlo.py:117
class MonteCarloSimulationTool(AbstractTool):
    def _run_simulations(self, df: pd.DataFrame, variables: list[VariableDistribution],
                         n_simulations: int, target_metrics: list[str], calculator: MetricsCalculator, *,
                         seed: int | None = None) -> dict[str, np.ndarray]:
        """Use an explicit generator and common metric semantics; track invalid samples without silent clipping."""

# MODIFY verified: sensitivity_analysis.py:71 and breakeven.py:132
class SensitivityAnalysisTool(AbstractTool):
    async def _execute(self, **kwargs: Any) -> ToolResult:
        """Preserve inputs/outputs while using validated scenario metrics and bounded CPU dispatch."""
class BreakEvenAnalysisTool(AbstractTool):
    async def _execute(self, **kwargs: Any) -> ToolResult:
        """Preserve continuous thresholds; integer domains enumerate and validate feasible candidates."""

# MODIFY verified: whatif_toolkit.py:169; new method, not present today
class WhatIfToolkit(AbstractToolkit):
    async def analyze_scenario(self, scenario_id: str, analysis: str, parameters: dict[str, Any], *,
                               source: str = "result", output_format: str = "text") -> str | dict:
        """Validate analysis/bindings and authorized revision; avoid reapplying curated actions to an already solved source."""

# MODIFY new runtime from M6; one additional entry point, no arbitrary task/plugin registry
class ScenarioRuntime:
    async def analyze(self, df: pd.DataFrame, definition: ScenarioDefinition, *,
                      analysis: str, parameters: dict[str, Any],
                      authorized_transforms: tuple[TransformProvenance, ...] = ()) -> dict:
        """Run known analyses with verified transforms, per-sample snapshots, deadlines and cleanup (§2)."""
```

### Module 9: Integración PandasAgent y API anterior P2

- **Paths:** MODIFY `packages/ai-parrot/src/parrot/bots/data.py`, `packages/ai-parrot-tools/src/parrot_tools/whatif.py` y `whatif_toolkit.py`.
- **Responsibility:** registrar el toolkit una sola vez; proveedores por invocación y configuración host del catálogo curado; adaptador legacy usa el mismo motor y resume `ScenarioSummary` con claves antiguas. Inyectar prompt de supuestos/modos y descubrimiento curado sin registrar helpers como herramientas. `enable_scenarios=True` por sí solo no habilita transformadores. `integrate_whatif_toolkit` admite configurar el toolkit ya creado si no contiene escenarios; con escenarios existentes, rechazar cambiar fábrica/proveedor y conservar configuración. Repetir integración con las mismas dependencias sigue siendo idempotente; omitir los nuevos argumentos no borra una configuración existente.
- **Depends on:** M1–M8; consume superficie pública completa y escritura compartida.
- **Tests/examples:** CREATE `packages/ai-parrot/tests/unit/bots/test_whatif_toolkit_wiring.py`; MODIFY `packages/ai-parrot-tools/tests/test_whatif_result_registration.py` para sustituir nombres fijos por IDs devueltos, `packages/ai-parrot-tools/tests/test_whatif_integration.py` para comprobar las diez herramientas, y `examples/data/whatif_scenario_e2e.py` para validar lotes atómicos/IDs. Mantener las comprobaciones matemáticas y de registro/fallos.
- **Interface Skeleton:**

```python
# MODIFY verified: packages/ai-parrot-tools/src/parrot_tools/whatif.py:1058
class WhatIfTool(AbstractTool):
    async def _execute(self, **kwargs: Any) -> ToolResult:
        """Adapt legacy input to the common pipeline and preserve success/result/error response shape."""

# MODIFY verified: packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:1173
def integrate_whatif_toolkit(agent: Any, dataset_manager: Any = None, pandas_tool: Any = None, *,
                            transform_catalog_factory: Callable[[], Mapping[str, CuratedTransformRegistration]] | None = None,
                            allowed_transformers_provider: Callable[[], frozenset[str]] | None = None) -> WhatIfToolkit:
    """Wire trusted providers and ten tools once; reject reconfiguration of a populated toolkit (§2/§3)."""

# MODIFY verified: packages/ai-parrot/src/parrot/bots/data.py:848
class PandasAgent:
    def _get_default_tools(self, tools: list | None = None, use_tools: bool = True) -> list[AbstractTool]:
        """Use WhatIfToolkit for enable_scenarios; preserve router/session behavior and avoid duplicate legacy tools."""
```

### Module 10: Task obligatorio — pruebas funcionales P0/P1/P2/P3

- **Path:** CREATE `packages/ai-parrot-tools/tests/test_whatif_functional.py`.
- **Responsibility:** tarea separada de aceptación, nunca absorbida en documentación o sustituida por tests mock del solver. Contrato completo y escenarios en §4.
- **Depends on:** M1–M9, porque consume modelos, ejecución, proyección, estadísticas, publicación y adaptación legacy.
- **Interface Skeleton:**

```python
# new: packages/ai-parrot-tools/tests/test_whatif_functional.py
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
```

### Module 11: Documentación

- **Path:** MODIFY `wiki/tools/whatif_scenarios.md`.
- **Responsibility:** actualizar la página existente según §10 y reflejar cambios intencionales de validación.
- **Depends on:** M1–M9, que crean o cambian todos los símbolos documentados.
- **Interface Skeleton:** sin símbolo Python; conservar el título `# What-If Scenario Analysis` y documentar las firmas de §3, campos de §2 y errores de §7. Una única tarea de documentación al descomponer.

## 4. Test Specification

### Unit Tests

Nuevos archivos bajo `packages/ai-parrot-tools/tests/`; cada grupo prueba comportamiento añadido, no internals de dependencias reutilizadas.

| Archivo / comportamiento | Module | Oráculo / contrato |
|---|---|---|
| `test_whatif_contracts.py`: operaciones, parámetros y JSON inválido | M1 | F08/F09; rechazar desconocidos, extras, NaN/Inf, límites negativos, dominios inválidos y lote parcialmente válido |
| `test_whatif_metrics.py`: columna derivada existente/nueva | M2 | F01; beneficio 50.000 → 45.000 en informe y dataframe tras payroll +10% |
| `test_whatif_metrics.py`: DAG, referencia y ciclo | M2 | F02; coste cargado 65.000, beneficio 35.000; ciclo/referencia ausente falla antes de mutar |
| `test_whatif_metrics.py`: ratios, ponderación, cero/nulos | M2 | F03/F06/F07; ingresos [900,100], beneficio [90,90] → margen 0,18; indefinidos no pasan restricciones |
| `test_whatif_metrics.py`: fórmulas rechazadas y límites AST | M2 | Atributos/calls arbitrarios y expresiones sobredimensionadas rechazados; operaciones permitidas vectorizadas |
| `test_whatif_operations.py`: suma absoluta/asignación | M3 | Delta total +2 no se transforma en +2 por cada fila; reparto entero imposible se rechaza |
| `test_whatif_operations.py`: filas, claves y base cero | M3 | Dos altas distintas, sin colisión; nueva unidad vacía puede recibir altas; input intacto |
| `test_whatif_operations.py`: selección/composición | M3 | F10/F11/F13; misma entidad, columnas distintas compatibles; varios valores se aplican completos |
| `test_whatif_operations.py`: alineación/propagación | M3 | F12/F18; exclusión + proporcional produce 24.000 para B, o dependencia ausente falla antes de mutar |
| `test_whatif_curated.py`: registro host y params | M1/M3 | Reutilizar registro A2UI real; rechazar refs/params extra, no finitos, alias/columnas incorrectos; no ejecutar durante validación/descubrimiento |
| `test_whatif_curated.py`: salida/composición/atomicidad | M3 | Preservar baseline tras mutación y excepción; rechazar exceso de filas/bytes, dtypes/columnas no declarados, claves duplicadas y conflictos no compuestos |
| `test_whatif_solver.py`: fijo + restricción | M4 | F04/F05/F15; presupuesto factible no suprime +10%; incumplido se explica; algoritmo no altera acciones fijas |
| `test_whatif_solver.py`: baseline y búsqueda completa/incompleta | M4 | F14; minimizar payroll jamás fuerza aumento; distinguir heurística, óptimo e inconcluso |
| `test_whatif_solver.py`: enteros y múltiples decisiones | M4 | Comparar contra enumeración independiente de espacios pequeños, incluidas combinaciones con intermedios inviables |
| `test_whatif_solver.py`: parámetros curados | M4 | Dominio host acota bindings; resolver cada acción una vez; candidato cero/offset explícito y ausencia de acumulación entre candidatos |
| `test_whatif_lifecycle.py`: revisión/clonado/comparación | M5 | F16/F17; editar invalida, clonar conserva base; IDs únicos; incompatibles fallan y empates no inventan ganador |
| `test_whatif_lifecycle.py`: cuotas/TTL/scope | M5 | Reloj controlado, limpieza solo de datasets propios; catálogo/scope ajeno invisible |
| `test_whatif_lifecycle.py`: descubrimiento/procedencia | M5 | Default deny, no enumeración global, revocación antes de publicar, versión/digest/contrato en caché, historial inmutable y cambio explícito de versión |
| `test_whatif_runtime.py`: proceso real/timeout/cancelación | M6 | Worker ejecuta en PID distinto; no quedan procesos tras cancelación/cierre ni se publican resultados tardíos |
| `test_whatif_runtime.py`: responsiveness/cola/revisión | M6 | Handshake del hijo + heartbeat del padre demuestra avance concurrente; cola llena se rechaza; CAS impide publicar ejecución obsoleta |
| `test_whatif_runtime.py`: catálogo curado en spawn | M6 | Fábrica importable reconstruida en hijo; closures rechazadas; discrepancia padre/hijo de digest/contrato falla; timeout también incluye fábrica/función |
| `test_whatif_temporal.py`: calendario y vigencia | M7 | Intervalos [start,end), febrero bisiesto, alta/baja dentro del mes, one-time una vez y stocks no sumados |
| `test_whatif_statistics.py`: semilla/dominio/percentiles | M8 | Dos runs iguales; invalid samples contadas; sin todas válidas no inventar resultado; probabilidad basada en conteos |
| `test_whatif_statistics.py`: sensibilidad/umbral | M8 | Modelo lineal independiente; cero como driver admite cambio absoluto; dominio entero nunca usa redondeo de raíz |
| `test_whatif_statistics.py`: parámetros curados y fuente | M8 | Repetibilidad por semilla, params inválidos contados, bindings requieren base; source=result no reaplica contrataciones |
| `test_whatif_performance.py`: trabajo numérico/copia/limites | M4/M6 | Máximo 61 evaluaciones en fixture de 30 candidatos/3 decisiones; tabla/veredicto agregan cero evaluaciones |
| `test_whatif_toolkit_wiring.py` (core): rutas/contexto | M9 | Registro único de diez herramientas, catálogo/REPL dinámico, configuración curada host, prompt una vez, adaptador legacy y sesiones intercaladas |
| `test_whatif_functional.py`: aceptación independiente | M10 | Matriz siguiente; no sustituir por mocks del cálculo |

### Integration Tests — task de pruebas funcionales obligatorio

**Nombre de tarea al descomponer:** `Functional acceptance — WhatIf P0/P1/P2/P3 payroll and curated Python scenarios`.
**Tipo:** integración funcional determinista, sin llamadas LLM.
**Propietario de archivos:** exclusivamente `packages/ai-parrot-tools/tests/test_whatif_functional.py`; no arreglar implementación dentro de esta tarea. Si un contrato falla, registrar el fallo y devolverlo al módulo propietario.
**Dependencias:** M1–M9, consumiendo la API ya integrada. **Estimación:** 4–6 h con el alcance curado, una vez implementados los módulos y sus fixtures unitarios; al descomponer, dividir por casos si excede el presupuesto de una tarea, conservando una tarea explícita de aceptación funcional y todas las dependencias/validaciones.
**No asignar TASK-NNN a mano:** esta es la definición de tarea dentro de la spec; `$sdd-task` reservará su identidad junto con el grafo después de revisión/aprobación.

| Caso funcional | Inputs sintéticos | Resultado esperado |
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
| Contratación Python curada | 10 empleados de 3.000; registro test `payroll.add_employees`, count=2 y salario=3.000 | 12 claves únicas/36.000, delta 6.000; base 10/30.000 intacta; resultado real del catálogo coincide; versión/digest/params presentes |
| Gate curado | Payloads con código/rutas, nombre desconocido/no permitido, versión errónea, count no entero, alias/columna faltante y salida inválida | Rechazo identificado; sin ejecución indebida ni publicación; descubrimiento muestra solo registros permitidos y schema correcto |
| Atomicidad curada | Función que muta su input y falla; otra devuelve más filas/bytes que el límite | Baseline/historial intactos, ningún dataset nuevo ni éxito parcial; exceso rechazado sin truncar |
| Scope y revocación | Dos scopes y allowlists distintas; revocar mientras un hijo está activo | Ni descubrimiento ni ejecución cruzados; revocación impide publicación tardía sin revelar otros nombres |
| Código versionado | Ejecutar v1; cambiar params; cambiar digest bajo v1; después registrar v2 | Revisión/caché invalidada; v1 con digest distinto rechazada; v2 exige edición explícita; historial conserva identidad original |
| Spawn y recuperación | Fábrica de módulo, proceso nuevo, función con handshake que excede timeout, trabajo válido posterior | Registro resuelto sin memoria del padre, timeout termina/recolecta hijo; trabajo siguiente finaliza y no publica el anterior |
| Optimización curada | Binding count=n entero n∈[0,5], salario=3.000, base=30.000, techo=37.000 | Óptimo n=2/payroll=36.000; función count=0 conserva base; cada candidato se calcula desde las mismas 10 filas |
| Análisis y calendario curados | count=2, semilla fija para salario muestreado; fechas/onboarding del fixture temporal | Cada muestra payroll=30.000+2×salario; repetición idéntica; con salario fijo 3.000 delta temporal=17.400; source=result no vuelve a contratar |

**Pasos de la tarea funcional:**

1. Construir fixtures locales con pandas y datos constantes; usar DatasetManager real en memoria.
2. Ejecutar mediante herramientas generadas (`get_tools()`/`execute`) al menos el flujo describe → add → constraints → simulate → compare, con payloads dict equivalentes a los de un LLM, además de casos directos programáticos.
3. Calcular expectativas con aritmética independiente; no usar `MetricsCalculator` ni `ScenarioResult.compare()` como oráculo.
4. Recuperar el dataframe publicado y contrastar filas, dtypes, métricas derivadas, unidades, alcance y copia de la base.
5. Incluir intercalado de sesiones/revisiones y fallo de registro; datos y fórmulas no deben aparecer en errores de otro scope.
6. Ejecutar las validaciones de la tarea y guardar salida en `artifacts/logs/FEAT-1021/functional-tests.log`. No usar `xfail`/skip para cubrir una aceptación obligatoria.
7. Registrar funciones sintéticas mediante el registro A2UI real y fábrica de módulo importable en el propio archivo de test; probar `list_transformers` y la invocación por referencia mediante herramientas generadas. No monkeypatchear la ejecución Python, el registro ni el arranque spawn para satisfacer la aceptación. Coordinar timeout/revocación con eventos/handshake, no sleeps arbitrarios.

**Acceptance Criteria de esta tarea:** todos los casos de la matriz pasan, sin API externa/credenciales, con valores esperados explícitos; el motor no se mockea; ejecución por procesos validada al menos en un caso real; registros y hashes de base no cambian inesperadamente.

**Validation Commands de esta tarea:**

- `pytest packages/ai-parrot-tools/tests/test_whatif_functional.py -q --timeout=45`

Las pruebas con proveedor real son opcionales y separadas: selección correcta de herramienta, pregunta de salario/fecha faltante y consulta posterior. No condicionan la aceptación determinista ni se anuncian como ejecutadas sin evidencia.

### Validation Contract

tests:
- packages/ai-parrot-tools/tests/test_whatif_contracts.py
- packages/ai-parrot-tools/tests/test_whatif_metrics.py
- packages/ai-parrot-tools/tests/test_whatif_operations.py
- packages/ai-parrot-tools/tests/test_whatif_curated.py
- packages/ai-parrot-tools/tests/test_whatif_solver.py
- packages/ai-parrot-tools/tests/test_whatif_lifecycle.py
- packages/ai-parrot-tools/tests/test_whatif_runtime.py
- packages/ai-parrot-tools/tests/test_whatif_temporal.py
- packages/ai-parrot-tools/tests/test_whatif_statistics.py
- packages/ai-parrot-tools/tests/test_whatif_functional.py
- packages/ai-parrot-tools/tests/test_whatif_performance.py
- packages/ai-parrot-tools/tests/test_whatif.py
- packages/ai-parrot-tools/tests/test_whatif_compounding.py
- packages/ai-parrot-tools/tests/test_whatif_compare.py
- packages/ai-parrot-tools/tests/test_whatif_resolution.py
- packages/ai-parrot-tools/tests/test_whatif_integration.py
- packages/ai-parrot-tools/tests/test_whatif_result_registration.py
- packages/ai-parrot/tests/unit/bots/test_whatif_toolkit_wiring.py
- tests/tools/test_sensitivity_analysis.py
- tests/tools/test_montecarlo.py
- tests/tools/test_breakeven.py
markers: none

### Validation execution notes

Los archivos nuevos son entregables de módulos anteriores; la descomposición asignará validaciones por tarea sin ejecutar archivos aún no creados. La aceptación funcional se hace con pytest; no se añade un plan `parrot-e2e` ni metadata de gate E2E sin necesidad. Los tests históricos de whatif bajo `tests/tools/` no constituyen contratos válidos para resultados que esta spec cambia intencionalmente (seis vs diez tools, aceptación parcial, nombres fijos); cualquier fallo de suite amplia debe clasificarse y migrarse de forma explícita, nunca ignorarse como fallo del entorno.

### Test Data / Fixtures

La tabla funcional fija los datos y expectativas. F01–F18 se transcriben como regresiones normales en los módulos correspondientes; no depender del archivo ignorado `artifacts/logs/whatif_functional_evaluation/test_functional_contracts.py`. Usar reloj inyectado/monkeypatch para TTL, semillas explícitas para Monte Carlo y sincronización de procesos para concurrencia. Nada de `time.sleep` en código async ni umbrales de benchmark dependientes de velocidad de CI.

## 5. Acceptance Criteria

- [ ] **AC01:** desconocidos/JSON inválido/NaN/Inf/parámetros ignorados/lotes parcialmente inválidos se rechazan con código y sin mutar el escenario (F08–F11).
- [ ] **AC02:** cada entrada pública normaliza modelos y dicts idénticamente; schema/operaciones/domain/scope no pueden ser inventados por el LLM; ayudas describen campos obligatorios.
- [ ] **AC03:** DAG, métricas y dataframe materializado coinciden; cadena coste/beneficio funciona y ciclo falla (F01/F02).
- [ ] **AC04:** ratio global 0,18 del fixture, pesos/nulos/unidades correctos, base cero y denominador cero nunca pasan silenciosamente (F03/F06/F07).
- [ ] **AC05:** incrementos absolutos y dos altas por filas funcionan desde cero y con sueldos diferentes, sin modificar la base.
- [ ] **AC06:** selector exacto, múltiples entidades, conflictos explícitos y alineación después de exclusión (F10–F13/F18).
- [ ] **AC07:** simulación fija no omite acciones por límites factibles ni por algoritmo; presupuesto incumplido conserva impacto y declara violación (F04/F05/F15).
- [ ] **AC08:** optimización incluye cero decisiones, cumple dominio entero, no empeora frente a una base factible según objetivo normalizado, y solo declara óptimo cuando lo prueba (F14).
- [ ] **AC09:** ID único, fingerprint, revisiones, clonado, CAS, invalidación y comparación compatible; missing no equivale a cero; empates completos (F16/F17).
- [ ] **AC10:** registros solo en catálogo/scope de origen, limpieza de resultados propios, cuotas y TTL; error de publicación no inventa registro exitoso.
- [ ] **AC11:** CPU en proceso, cola y búsqueda acotadas, cancelación real y cierre limpio; fixture 30 candidatos/3 decisiones ≤61 evaluaciones; renderizado añade cero evaluaciones. Registrar mediana/percentiles y memoria para 1k/10k/100k filas sin convertir tiempos locales en SLA.
- [ ] **AC12:** abril–junio del fixture suma 17.400 extra, con onboarding una vez y cierre +2 headcount; restricciones por periodo y stock/flujo correctos.
- [ ] **AC13:** sensibilidad, Monte Carlo con seed y umbral entero/continuo usan métricas comunes, exponen muestras inválidas y son reproducibles según el contrato.
- [ ] **AC14:** integración idempotente por sesión, diez herramientas intencionadas y adaptador WhatIfTool mantienen entradas válidas, equivalencia numérica y respuesta legacy. Cambios deliberados se documentan y prueban, no se preservan bugs para satisfacer snapshots antiguos.
- [ ] **AC15:** task funcional M10 existe como tarea independiente al descomponer y todos sus escenarios pasan sin mocks del motor, credenciales, xfail ni skips.
- [ ] **AC16:** Validation Contract completo pasa; Black/Ruff en archivos tocados; evidencia bajo `artifacts/logs/FEAT-1021/`. Pruebas existentes conservan cobertura y los asserts de presentación cambiados se actualizan con justificación.
- [ ] **AC17:** página §10 actualizada; `parrot sdd techwiki check --spec sdd/specs/whatif-scenario-evolution.spec.md --root .` valida los entregables documentales.
- [ ] **AC18:** no se añaden archivos públicos, símbolos ni dependencias fuera del contrato de §3/§6/§7; los cuatro bloques P0–P3 están entregados.
- [ ] **AC19:** `python_transform` referencia una función host registrada en A2UI por nombre/versión y params tipados; `list_transformers` y todas las vías de invocación aplican allowlist del scope, default deny y revocación. Ningún payload puede registrar/importar/ejecutar código fuente ni elegir el digest.
- [ ] **AC20:** contratación curada produce 12 empleados/36.000 y delta 6.000; baseline intacto, métricas/publicación coherentes, errores/salidas inválidas o excesivas descartan el lote sin truncar y sin efectos parciales.
- [ ] **AC21:** hijo spawn reconstruye registros autorizados, verifica versión/digest/contrato y ejecuta bajo timeout/cancelación; tras fallo libera capacidad y no publica resultados tardíos. El contrato no presenta procesos como sandbox de código no confiable.
- [ ] **AC22:** params/referencias versionan la definición; código/contrato/entorno forman parte de procedencia y caché. Cambio de digest bajo la misma versión falla, versión retirada no hace fallback, y históricos permanecen legibles sin reejecutar código.
- [ ] **AC23:** optimización/sensibilidad/Monte Carlo validan bindings y dominios declarados, ejecutan una sola secuencia por candidato/muestra sin acumulación y conservan semillas/procedencia. Proyección curada reproduce 17.400 y analizar un resultado no duplica contrataciones.

### Traceability of the reproduced findings

| Findings | Owner | Acceptance |
|---|---|---|
| F01/F02/F03/F06/F07 | M1/M2 | AC03/AC04 |
| F04/F05/F14/F15 | M4 | AC07/AC08 |
| F08/F09 | M1/M3/M5 | AC01/AC02 |
| F10/F11/F12/F13/F18 | M3/M5 | AC01/AC06 |
| F16/F17 | M5 | AC09 |
| Solicitud de Python curado aceptada el 2026-12-12 | M1/M3/M4/M5/M6/M8/M9/M10/M11 | G5, AC19–AC23 |

## 6. Codebase Contract

Verificado contra **`cd1394a08079f4f0fab5322d4b5e3f76392fc19e`**. Los paths abreviados de §3 se expanden siempre bajo `packages/ai-parrot-tools/src/parrot_tools/` salvo indicación explícita. Los símbolos nuevos son propuestas, no imports actualmente disponibles. Ampliación curada basada en revisión de las implementaciones A2UI y 40 pruebas existentes verdes (`test_transformers`, `test_pytransform`, `test_python_transform_models`, `test_executor_python`, `test_service_python`); evidencia local en `artifacts/logs/whatif_curated_python_review/a2ui_transformers.log`, no aceptación de la funcionalidad futura.

### Verified Imports

```python
from parrot_tools.whatif import (
    WhatIfDSL, MetricsCalculator, ScenarioOptimizer, ScenarioResult,
    DerivedMetric, WhatIfAction, WhatIfObjective, WhatIfConstraint, WhatIfTool,
)  # verified: whatif.py:413/242/295/113/183/218/190/198/973
from parrot_tools.whatif_toolkit import WhatIfToolkit, integrate_whatif_toolkit
# verified: packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:169/1173
from parrot.tools.dataset_manager import DatasetManager
# verified: tests/test_whatif_resolution.py:14; parrot/tools/dataset_manager/tool.py:693
from parrot_tools.toolkit import AbstractToolkit
# verified re-export: packages/ai-parrot-tools/src/parrot_tools/toolkit.py:2
from parrot_tools.abstract import AbstractTool, ToolResult
# verified re-export: packages/ai-parrot-tools/src/parrot_tools/abstract.py:2
from parrot_tools.sensitivity_analysis import SensitivityAnalysisTool
# verified: packages/ai-parrot-tools/src/parrot_tools/sensitivity_analysis.py:42
from parrot_tools.montecarlo import MonteCarloSimulationTool, VariableDistribution, MonteCarloInput
# verified: packages/ai-parrot-tools/src/parrot_tools/montecarlo.py:59/17/35
from parrot_tools.breakeven import BreakEvenAnalysisTool
# verified: packages/ai-parrot-tools/src/parrot_tools/breakeven.py:43
from parrot.observability.context import current_tenant, current_memory_key_id, current_user_id, current_session_id
# verified: packages/ai-parrot/src/parrot/observability/context.py:85/80/72/74
from parrot.outputs.a2ui.recipes.transformers import TransformerRegistry, RegisteredTransformer
# verified: packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:63/46
# Re-export verified in recipes/__init__.py:43; prefer the defining module for clarity.
```

### Existing Class Signatures

```python
# packages/ai-parrot-tools/src/parrot_tools/whatif.py (current, before changes)
MetricsCalculator.register_metric(self, name: str, formula: str, description: str = "")  # :249
MetricsCalculator.calculate(self, df: pd.DataFrame, metric_name: str) -> pd.Series  # :254
MetricsCalculator.add_to_dataframe(self, df: pd.DataFrame) -> pd.DataFrame  # :277
MetricsCalculator.get_base_value(self, df: pd.DataFrame, metric_name: str) -> float  # :284
WhatIfDSL.__init__(self, df: pd.DataFrame, name: str = "scenario")  # :416
WhatIfDSL.initialize_optimizer(self)  # :435
WhatIfDSL.solve(self, max_actions: int = 5, algorithm: str = "greedy") -> ScenarioResult  # :792
# packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py
WhatIfToolkit.__init__(self, dataset_manager: Optional[Any] = None, pandas_tool: Optional[Any] = None, **kwargs)  # :176
async WhatIfToolkit._resolve_dataframe(self, df_name: str) -> Tuple[str, pd.DataFrame]  # :275
async WhatIfToolkit._register_result(self, name: str, df: pd.DataFrame, description: str) -> bool  # :350
async WhatIfToolkit.simulate(self, scenario_id: str, algorithm: str = "greedy", max_actions: int = 5) -> str  # :679
# packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
DatasetManager.add_dataframe(self, name: str, df: pd.DataFrame, description=None, metadata=None,
                             is_active=True, computed_columns=None, usage_guidance=None) -> str  # :1395
DatasetManager.remove(self, name: str) -> str  # :2685
DatasetManager.get_active_dataframes(self) -> Dict[str, pd.DataFrame]  # :2781
# packages/ai-parrot/src/parrot/bots/data.py
PandasAgent._bound_session_dataset_manager(self) -> Optional[DatasetManager]  # :670
PandasAgent.session_dataset_manager_scope(self, dm: DatasetManager) -> Iterator[DatasetManager]  # :694, context manager
PandasAgent._get_default_tools(self, tools: list = None, use_tools: bool = True) -> List[AbstractTool]  # :848
PandasAgent._get_python_pandas_tool(self) -> Optional[PythonPandasTool]  # :3162
# packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py
TransformerRegistry.__init__(self, *, builtins_module: str | None = None) -> None  # :73
TransformerRegistry.register(self, name: str, func: TransformerFunc, *,
                             requires_columns: dict[str, list[str]] | None = None,
                             description: str = "", params_schema: dict[str, Any] | None = None) -> RegisteredTransformer  # :104
TransformerRegistry.get(self, name: str) -> RegisteredTransformer  # :148
RegisteredTransformer.__call__(self, inputs: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]  # :59
# RegisteredTransformer.func / .manifest: lines 56–57; TransformerFunc is the callable alias at :42.
```

### Integration Points

| New/changed component | Connects to | Via | Verified at |
|---|---|---|---|
| M5/M9 | Catálogo de sesión | Evaluar `agent._dataset_manager` en cada llamada, proveedor host | `packages/ai-parrot/src/parrot/bots/data.py:676` |
| M5 | Publicación/limpieza | `add_dataframe(name, df, metadata=...)` / `remove(name)` | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:1395/2685` |
| M5/M9 | REPL activo | proveedor `agent._get_python_pandas_tool`, sincronización existente `_register_result` | `packages/ai-parrot/src/parrot/bots/data.py:3162`; `whatif_toolkit.py:350` |
| M6 | Lifecycle | `_close` y `super()._close()` | `packages/ai-parrot/src/parrot/tools/toolkit.py:451` |
| M8 | Muestreo existente | `_sample_multiplier`, `_run_simulations` | `packages/ai-parrot-tools/src/parrot_tools/montecarlo.py:88/117` |
| M8 | Root finding existente | `_build_objective`, `brentq` | `packages/ai-parrot-tools/src/parrot_tools/breakeven.py:71/201` |
| M9 | Registro y prompt | `get_tools`, `inject_whatif_system_prompt` | `packages/ai-parrot/src/parrot/tools/toolkit.py:544`; `whatif_toolkit.py:1112` |
| M3/M6 | Registro Python curado | `TransformerRegistry.register/get`; `RegisteredTransformer.__call__` | `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:104/148/59` |
| M3/M5 | Contrato descubrible | `registered.manifest.name/description/requires_columns/params_schema` | `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/models.py:313` |

**Límites de la reutilización A2UI:** `PythonTransform` en `packages/ai-parrot/src/parrot/outputs/a2ui/linked/models.py:178` es el precedente de nombre/params/alias/output, no una operación WhatIf ya disponible. Su gate en `linked/pytransform.py:36` valida nombre/alias, no los valores contra `params_schema`; `recipes/transformers.py:229` valida columnas para recipes. `linked/pytransform.py:94` ejecuta en `asyncio.to_thread`, entrega el frame original y recorta con `head(max_rows)`: no usarlo como runtime de WhatIf. M3 añade solo la validación y política faltantes alrededor del registro existente; sus tipos de política no se incorporan a A2UI.

### Does NOT Exist (Anti-Hallucination)

- **N1:** `ScenarioDefinition`, `MetricDefinition`, `DecisionVariable`, `ExecutionLimits`, `TemporalConfig`, `ScenarioSummary` y los otros modelos de §2 no existen en WhatIf. Búsqueda: `rg -n 'class (ScenarioDefinition|MetricDefinition|DecisionVariable|ExecutionLimits|TemporalConfig|ScenarioSummary)' packages/ai-parrot-tools/src/parrot_tools` sin coincidencias. Pydantic valida modelos, pero no define este contrato de dominio.
- **N2:** no hay evaluador de métricas vectoriales con DAG/AST limitado en WhatIf. `MetricsCalculator` usa `eval` (`whatif.py:270`). Se examinó `_safe_arithmetic` en `scraping/advanced_actions.py:81`: solo literales/operadores y retorno string; no cubre Series, nombres de columnas ni agregación. `ComputedColumnDef` en `parrot/tools/dataset_manager/computed.py:49` registra funciones de columnas, no fórmulas/escenarios; reutilizarlo no resuelve el contrato. Usar `ast`/`graphlib` y pandas, sin importar helpers privados de scraping.
- **N3:** no existen `WhatIfDSL.add_action`, `add_decision`, `project_scenario` ni un `hire_employees` ejecutable. Búsqueda de métodos/símbolos y outline de whatif.py/whatif_toolkit.py; solo `can_*`, porcentajes/exclusiones y ramal interno set_value. Las herramientas de sensibilidad/Monte Carlo/breakeven existen, pero no tienen semilla/definition/resultado de escenario común.
- **N4:** no existen get/clone/analyze de escenario, revisiones, CAS ni proveedores dinámicos en `WhatIfToolkit`; las declaraciones actuales están en `whatif_toolkit.py:169–1108`. `WhatIfTool` no delega: mantiene su `_execute` propio en `whatif.py:1058`. DatasetManager ya soporta catálogo y scopes de PandasAgent: no crear otro gestor.
- **N5:** no existe `ScenarioRuntime`/`run_scenario_job` en `parrot_tools`; búsqueda `rg -n 'class ScenarioRuntime|def run_scenario_job' packages/ai-parrot-tools/src/parrot_tools` vacía. Patrón spawn verificado en `parrot/memory/episodic/local_embedding.py:90`, pero ese proveedor está ligado a embeddings y no es un runtime de escenarios cancelable. Usar primitivas multiprocessing/asyncio, sin dependencia entre dominios.
- **N6:** los archivos `test_whatif_contracts/metrics/operations/curated/solver/lifecycle/runtime/temporal/statistics/functional/performance.py` y el test core de wiring no existen; `rg --files packages/ai-parrot-tools/tests packages/ai-parrot/tests` filtrado por esos nombres no devuelve coincidencias. Los tests existentes no cubren la matriz funcional solicitada.
- **N7:** `rg -n 'CuratedTransformRegistration|PythonTransformRef|TransformParameterBinding|list_transformers|transform_catalog_factory' packages/ai-parrot-tools/src/parrot_tools/whatif.py packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py` no devuelve coincidencias. El registro A2UI sí existe y se reutiliza: faltan política de autorización por scope, params Pydantic obligatorios, versión/digest, efectos tabulares, bindings y reconstrucción del catálogo en spawn. `TransformerManifest` actual no contiene estos campos. La stdlib cubre hashing/importabilidad/procesos y Pydantic validación; ninguna de ellas define la semántica de acción/resultado de WhatIf. No inventar un registro alternativo ni un import `parrot_tools.whatif_transforms`.

### Edit Sites (Blueprint Anchors)

Verificado sobre el commit indicado arriba. Las cuentas se obtienen con `grep -Fxc` de las líneas exactas; §3 reutiliza estos anchors, y `$sdd-task` debe volver a verificarlos. Cada fila CREATE pertenece a un módulo R7.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/whatif.py` | MODIFY | `class WhatIfDSL:` | `:413` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py` | MODIFY | `class WhatIfToolkit(AbstractToolkit):` | `:169` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/montecarlo.py` | MODIFY | `class MonteCarloSimulationTool(AbstractTool):` | `:59` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/sensitivity_analysis.py` | MODIFY | `class SensitivityAnalysisTool(AbstractTool):` | `:42` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/breakeven.py` | MODIFY | `class BreakEvenAnalysisTool(AbstractTool):` | `:43` | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `    def _get_default_tools(self, tools: list = None, use_tools: bool = True) -> List[AbstractTool]:` | `:848` | 1 |
| `packages/ai-parrot-tools/tests/test_whatif_result_registration.py` | MODIFY | `async def test_quick_impact_reports_the_dataset_it_registered(clients_df):` | `:144` | 1 |
| `packages/ai-parrot-tools/tests/test_whatif_integration.py` | MODIFY | `def test_integrate_registers_tools_and_injects_prompt():` | `:164` | 1 |
| `examples/data/whatif_scenario_e2e.py` | MODIFY | `class Checks:` | `:191` | 1 |
| `wiki/tools/whatif_scenarios.md` | MODIFY | `# What-If Scenario Analysis` | `:5` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/whatif_models.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/whatif_runtime.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/whatif_temporal.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/test_whatif_contracts.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/test_whatif_metrics.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/test_whatif_operations.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/test_whatif_curated.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/test_whatif_solver.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/test_whatif_performance.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/test_whatif_lifecycle.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/test_whatif_runtime.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/test_whatif_temporal.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/test_whatif_statistics.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/tests/test_whatif_functional.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/unit/bots/test_whatif_toolkit_wiring.py` | CREATE | — | — | — |

M9 también es propietario de la adaptación del test de registro de herramientas (diez tools en vez de seis) y del ejemplo E2E a validación atómica/IDs publicados. Solo modificar esos contratos intencionadamente cambiados; no eliminar comprobaciones matemáticas ni claims de registro. A2UI se reutiliza sin modificar sus archivos; por eso sus fuentes no son Edit Sites.

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Mantener módulos concretos en `parrot_tools`, async-first, Pydantic v2, tipos/docstrings y logger; black a 120 y Ruff. Tests nuevos junto al paquete. Ninguna llamada directa a proveedores LLM ni cambios a `clients/base.py`.
- Runtime y modelos son concretos; no introducir bases abstractas o Protocols con una sola implementación. Los esqueletos son contratos de diseño, no archivos de implementación incompletos.
- Solo aceptar fuentes/snapshots ya autorizados; los providers son dependencias host y no forman parte del schema generado para herramientas. Registrar y limpiar resultados en el mismo catálogo capturado.
- Errores estables mínimos: `INVALID_ACTION`, `UNSUPPORTED_PARAMETER`, `AMBIGUOUS_ACTION`, `UNKNOWN_COLUMN`, `UNKNOWN_METRIC`, `NO_MATCH`, `DUPLICATE_KEY`, `INVALID_DOMAIN`, `INVALID_FORMULA`, `CYCLIC_METRIC`, `UNDEFINED_METRIC`, `INCOMPATIBLE_SCENARIOS`, `STALE_REVISION`, `SCENARIO_NOT_FOUND`, `RESOURCE_LIMIT`, `SEARCH_SPACE_LIMIT`, `TIMEOUT`, `WORKER_FAILED`. `SCENARIO_NOT_FOUND` cubre también scope no autorizado sin revelar existencia ajena.
- Errores curados: `TRANSFORM_NOT_AVAILABLE` (desconocido/no permitido/revocado), `TRANSFORM_VERSION_MISMATCH` (versión/digest/contrato distinto al fijado), `TRANSFORM_INVALID_PARAMS`, `TRANSFORM_INVALID_OUTPUT` (tipo/esquema/efectos/claves), `TRANSFORM_FAILED` (excepción saneada de la función) y `INVALID_TRANSFORM_CONFIG` (configuración host/fábrica). Límites usan `RESOURCE_LIMIT`/`TIMEOUT`. No propagar traceback, código, rutas ni filas al LLM; detalles técnicos solo al logger conforme a la política de datos.
- APIs textuales conservan forma y errores manejables; la forma estructurada agrega semántica. Los cambios intencionales respecto del motor antiguo son validación estricta, rechazo de rangos ambiguos, agregación de ratios, IDs únicos, atomicidad y estados honestos. Documentar la migración sin conservar caminos inseguros.
- En tasks con escritura sobre el mismo archivo, establecer dependencias de orden; no permitir que dos implementadores sustituyan mutuamente cambios en whatif.py/whatif_toolkit.py.

### Known Risks / Gotchas

- La evaluación previa mostró todos los tests existentes verdes, pero no los contratos nuevos: no usar el conteo histórico como evidencia de corrección de esta feature.
- La búsqueda exhaustiva crece combinatoriamente; las decisiones enteras y la temporalidad multiplican el espacio. Contadores/deadlines tienen prioridad sobre encontrar óptimo; estado parcial es obligatorio.
- El dataframe puede contener datos personales; errores/logs deben identificar columnas/IDs de acción sin volcar filas o fórmulas completas del usuario. Mantener el scope del resultado también durante cancelación/fallo de publicación.
- Pickling/copia de DataFrames consume CPU/memoria; validar bytes y número de filas antes de despachar y medir RSS además de latencia. No usar `asyncio.to_thread` como solución al cálculo CPU.
- El calendario propuesto no es un motor legal de nómina. La política de días, salarios FTE y tasas son explícitas, y otras convenciones se rechazan hasta ser modeladas.
- El agregado base no permite inventar distribuciones por empleado. Una inserción solo se usa con granularidad de entidad; agregados usan incrementos con reparto declarado.
- El adaptador de la herramienta anterior importa el toolkit de forma local para evitar el ciclo `whatif_toolkit → whatif → whatif_toolkit`.
- Aislar cachés por versión/fingerprint/scope; no reutilizar máscaras después de cambiar filas. La base deduplicada nunca se entrega por referencia al consumidor.
- Python curado es código de confianza del despliegue. Un proceso spawn conserva acceso a recursos/entorno del sistema salvo restricciones externas: no prometer sandbox ni bloqueo de I/O; pureza y dependencias se revisan al curar el paquete. No ejecutar código enviado por usuarios finales.
- Registro global y lambdas/closures no se reconstruyen automáticamente con spawn; validar la fábrica de módulo y verificar identidades en el hijo. `params_schema` A2UI no aplica validación de valores; conservar el modelo Pydantic host como autoridad. Copiar registros/políticas al fijar un trabajo para evitar mutación concurrente de sus dicts internos.

### External Dependencies

| Package | Existing declaration | Use |
|---|---|---|
| ai-parrot | `packages/ai-parrot-tools/pyproject.toml:29`, `>=3.0.0` | Registro A2UI existente; no añadir paquete de plugins |
| pandas | `packages/ai-parrot-tools/pyproject.toml:60`, `>=2.0` | Dataframes, alineación, fechas, hashes |
| numpy | `packages/ai-parrot-tools/pyproject.toml:60`, `>=1.26` | Cálculo y generator con seed |
| pydantic | `packages/ai-parrot/pyproject.toml:54`, `>=2.12.5,<3` | Contratos y validación |
| scipy | `packages/ai-parrot-tools/pyproject.toml:114`, `>=1.11` (stats extra) | Root finding ya utilizado por BreakEven |
| pytest / pytest-asyncio / pytest-timeout | `pyproject.toml:64/65/77` | Tests deterministas y límites |
| stdlib | Python 3.11.5–3.13 soportado | ast, graphlib, asyncio, multiprocessing, hashlib, uuid, datetime |

Sin cambios a manifests/lockfile. Si el extra estadístico no está instalado, devolver error de capacidad requerido para ese análisis; no instalar dependencias desde el runtime.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M5 | Estado versionado solo en memoria | No sobrevive a reinicios; TTL/cuotas explícitos | Requerimiento aprobado de escenarios compartidos/durables |
| M7 | Calendario mensual/días reales | No periodos semanales ni convenios laborales específicos | Casos funcionales aprobados de otro calendario |
| M8 | Variables aleatorias independientes | No correlaciones ni causalidad inferida | Especificación estadística explícita con oráculos verificables |
| M3 | Una entrada DataFrame y una salida seleccionada por transformación curada | No joins con datasets adicionales obtenidos por la función; no I/O | Caso aprobado multi-input con autorización/snapshot explícitos de cada fuente |

Las implementaciones de estos módulos llevan un comentario `shortcut:` con este límite y condición de ampliación, como exige la Necessity Ladder.

## Worktree Strategy

- **Isolation:** per-spec; un worktree de feature FEAT-1021, con sub-worktrees de tareas según el motor SDD. No crear worktree durante esta etapa de spec.
- **Dependency graph:** M2→M1; M3→M1/M2; M4→M1/M2/M3; M5→M1/M2/M3/M4; M6→M1/M3/M4/M5; M7→M1/M2/M3/M4; M8→M1/M2/M3/M4/M5/M6/M7; M9→M1–M8; M10→M1–M9; M11→M1–M9. M3 aporta `CuratedTransformRegistration` a M6 y M8; las demás aristas consumen los símbolos indicados en §3. Escritores compartidos añaden el orden indicado abajo.
- **Shared files:** `whatif.py`: M1→M2→M3→M4→M7→M9. `whatif_toolkit.py`: M5→M6→M8→M9. `whatif_runtime.py`: M6→M8. Los tests separados no justifican dependencias adicionales entre sí.
- **Exclusive resources:** ninguno fuera de archivos declarados; no compilaciones, migraciones, cambios de lockfile ni escrituras a servicios externos.
- **Cross-feature dependencies:** ninguna pendiente identificada; reutiliza las APIs presentes en el commit verificado.

## Consequences

<!-- decision-audit: input_digest=sha256:deb766458f3e7d18dfe2e2a054c7b20e75f0b2ea7e7176014c3465a394cd4b93 evaluation_digest=sha256:e6431b79cec128004f160690fc2443f5dd7d8cf0856774ee15033de7c1ca29d5 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/whatif-scenario-evolution.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: curated-python, functional-tests, optimization, payroll, scenarios, whatif
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "curated-python",
      "functional-tests",
      "optimization",
      "payroll",
      "scenarios",
      "whatif"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/whatif-scenario-evolution.spec.md"
    }
  ],
  "evaluation_digest": "sha256:e6431b79cec128004f160690fc2443f5dd7d8cf0856774ee15033de7c1ca29d5",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:deb766458f3e7d18dfe2e2a054c7b20e75f0b2ea7e7176014c3465a394cd4b93",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Alcance — solicitud del usuario: incluir P0, P1, P2 y P3 y un task de pruebas funcionales. Los cuatro quedan dentro de esta feature; M10 es obligatorio.
- [x] Datos reales — no aportados; usar los datasets sintéticos y cifras de §4, sin inferir salarios/tasas de una organización.
- [x] Simular frente a optimizar — decisión de diseño propuesta en esta spec: acciones fijas siempre se aplican; las alternativas se buscan; factibilidad y optimalidad se reportan por separado.
- [x] Reutilización — extender las herramientas estadísticas y catálogos de sesión existentes; sin dependencia externa nueva.
- [x] Calendario inicial — decisión de diseño propuesta: meses civiles, días reales, intervalo [start,end); otros calendarios quedan fuera de esta entrega.
- [x] Estado/versionado — decisión de diseño propuesta: memoria acotada y resultados históricos por revisión; no persistencia durable entre reinicios.
- [x] Tarea funcional — incluida como M10 y contrato de tarea en §4; su TASK-ID se reserva en la descomposición, no se inventa en la spec.
- [x] Python curado — el usuario confirmó «sí, incorpóralo» tras revisar la reutilización A2UI. Incluido en G5, operación `python_transform`, registro host, descubrimiento autorizado, runtime de procesos, procedencia y aceptación M10/AC19–AC23. La confirmación amplía esta spec; no inicia implementación.
- No hay preguntas bloqueantes para revisar esta especificación. Los `[x]` de diseño indican decisiones propuestas documentadas, no aprobación del usuario para implementar.

## 9. Design Research Cross-Check

Status: skipped (entrada directa del usuario con evaluación funcional previa; no existe brainstorm/proposal formal con status accepted ni intake rounds_complete, precondiciones del paso opcional). No se invocó un revisor independiente ni se presenta esta revisión propia como independiente.

### Lean Review

L1–L10: cobertura de 11 módulos/11 filas; anchors y dependencias verificados; N1–N7 justifican nuevo comportamiento; tres archivos de producto nuevos; tests asignados a cada módulo R7; ningún paquete nuevo; registro A2UI reutilizado sin alterar sus consumidores. No se recortan validación, scope, cancelación, capacidades P0–P3 ni Python curado solicitado. Los tres diferidos están en Non-Goals. AC01–AC23, F01–F18 y la matriz de transformaciones curadas son la trazabilidad obligatoria para la revisión.

## 10. Documentation

- **Policy:** required.
- **Pages:** `wiki/tools/whatif_scenarios.md` — update: diferencias simulate/optimize; schema y operaciones; contratación agregada/por empleado; métricas/ratios; revisión y consulta; calendario y supuestos; incertidumbre/seed; límites/cancelación; scopes; errores y migración de APIs/nombres anteriores. Incluir receta completa de registro Python curado con modelo Pydantic, fábrica importable, allowlist por contexto, descubrimiento/invocación, identidad del código y límites de confianza; ejemplos de bindings, versión nueva y fallos atómicos. No presentar `payroll.add_employees` como builtin disponible.
- **API modules:** `parrot_tools.whatif`, `parrot_tools.whatif_toolkit`, `parrot_tools.whatif_models`, `parrot_tools.whatif_runtime`, `parrot_tools.whatif_temporal`.
- Una tarea documental M11, dependiente de todos los módulos con símbolos documentados. Validación: `parrot sdd techwiki check --spec sdd/specs/whatif-scenario-evolution.spec.md --root .`.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-12 | Jesus Lara / Codex | Spec P0–P3 con contratos, evidencia de 18 brechas y task funcional obligatorio |
| 0.2 | 2026-12-12 | Jesus Lara / Codex | Python curado reutilizando A2UI: referencia/versionado, params, allowlist, spawn, bindings, diez herramientas y aceptación funcional AC19–AC23 |
