---
id: FEAT-1019
title: DataAnalystAgent tools-first sobre PandasAgent y vocabulario analítico de Chart, por reutilización
slug: data-analyst-agent
type: feature
mode: enrichment
status: review
source:
  kind: inline
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-12
  summary_oneline: DataAnalystAgent híbrido tools-first (análisis, forecasting, capa semántica, data-catalog) + vocabulario analítico de Chart, priorizando reuso
overall_confidence: medium
base_branch: dev
projects: [ai-parrot, ai-parrot-tools, ai-parrot-visualizations, ai-parrot-semantic]
tags: [data-analyst, pandas-agent, viz-toolkit, a2ui, chart, forecasting, skills]
research_state: sdd/state/FEAT-1019/
created: 2026-12-12
updated: 2026-12-12
---

# FEAT-1019 — DataAnalystAgent tools-first sobre PandasAgent y vocabulario analítico de Chart

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: `inline` (con dos documentos de referencia en `artifacts/analysis/`)
> **Audit**: [`sdd/state/FEAT-1019/`](../state/FEAT-1019/)

---

## 0. Origin

> data-analyst-agent -- Usar `artifacts/analysis/DataAnalystAgent.md` como referencia de investigacion para construir un
> agente hibrido con prioridad a las herramientas, skills y funcionalidades de analysis, forecasting, capa semántica y
> data-catalog integrados, hacer uso de `artifacts/analysis/VizToolkit.proposa.md` para la construcción de un vocabulario
> analitico de visualizacion de entidades, todo esto debe investigarse contra el codebase actual, enfocandose en la
> no-inversión en nuevo código, en la reutilización del código y/o en el refactor para ampliar funcionalidades antes de
> construir algo nuevo.

**Initial signals** (extracted, not interpreted):
- Verbs: construir, reutilizar, refactor, integrar.
- Named entities: PandasAgent, DatasetManager, capa semántica, data-catalog, forecasting, skills, VizToolkit, Chart.
- Components / labels: ninguno (fuente inline).
- Acceptance criteria provided: no. Restricción explícita: no código nuevo → reutilizar → refactor para ampliar → construir.

Los dos documentos de referencia se leyeron enteros. `DataAnalystAgent.md` declara que no leyó el código (solo PRs y
commits). `VizToolkit.proposa.md` se verificó contra el commit `5f600de`.

---

## 1. Synthesis Summary

Se pide un agente analista híbrido con prioridad a herramientas deterministas y un vocabulario analítico para `Chart`,
construido con el menor código nuevo posible. La investigación contra HEAD muestra que la mayor parte de lo que el
informe propone construir ya existe: el agente de un solo loop es `PandasAgent`; hay nueve tools analíticas en
`parrot_tools` (entre ellas `StatisticalTestsTool`, `SeasonalDetectionTool` y `ProphetForecastTool`); existen
`ToolResult`, `ArtifactStore`, el perfilado de `DatasetManager`, la capa semántica (`SemanticLayerToolkit`), el data
catalog (`DataCatalog`), `MetricsToolkit` y `SkillRegistryMixin`. Lo que falta es metodología dentro de esas tools
(selección de test, correcciones, baseline y validación), unas pocas piezas nuevas (el agente como composición, seis
skills, `explain_change`, anomalías, verifier numérico) y el vocabulario de Chart (bandas, anotaciones, boxplot) con su
`VizToolkit`. La recomendación es una propuesta y dos specs: primero Chart + VizToolkit sobre `StructuredChartConfig`,
después el agente.

---

## 2. Codebase Findings

> Todas las entradas se apoyan en los findings de `sdd/state/FEAT-1019/findings/`. Las 223 citas se comprobaron contra
> HEAD `5979732741` con un script (archivo existe, rango dentro del archivo, símbolo en el rango): 221 verificadas y 2
> falsos positivos del comprobador (el símbolo citado era la clase contenedora). Las citas sin rango de líneas, que
> vienen del wiki, solo se comprobaron por existencia del archivo.

### 2.1 Localization

**Agente y metodología**

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `packages/ai-parrot/src/parrot/bots/data.py` | `PandasAgent` | 492 | agente base de un solo loop; el analista deriva de él | F001, F011 |
| 2 | `packages/ai-parrot/src/parrot/bots/data.py` | `PandasAgent._get_default_tools` | 848-906 | cablea `PythonPandasTool`, `ProphetForecastTool`, `ToJsonTool` y las tools de `DatasetManager` | F001 |
| 3 | `packages/ai-parrot/src/parrot/bots/data.py` | `_collect_deferred_data_tools` | 3140 | bundle de tools por petición del router FEAT-931 | F001, F010 |
| 4 | `packages/ai-parrot/src/parrot/bots/data.py` | `_guard_answer` | 1835 | veredicto de salida (FEAT-893); enganche del verifier numérico | F001, F010 |
| 5 | `packages/ai-parrot/src/parrot/bots/data.py` | `_build_pandas_prompt_builder` | 269-275 | `PromptBuilder` con tres capas de dominio | F001 |
| 6 | `packages/ai-parrot/src/parrot/bots/prompts/data.py` | (texto del prompt) | 212 | anuncia statsmodels y prophet para el REPL | F001, F009 |
| 7 | `packages/ai-parrot/src/parrot/skills/mixin.py` | `SkillRegistryMixin` | — | skills compuestas `SKILL.md` + `/trigger` | F015 |
| 8 | `packages/ai-parrot/src/parrot/bots/mixins/infographic_authoring.py` | `InfographicAuthoringMixin.generate_infographic` | — | composición de informes ya existente | F015 |
| 9 | `packages/ai-parrot/src/parrot/security/python_sanitizer.py` | `_GENERAL_IMPORTS` | 65-86 | allowlist del REPL | F009 |

**Tools analíticas y resultado**

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 10 | `packages/ai-parrot-tools/src/parrot_tools/statistical_tests.py` | `StatisticalTestsTool` | 17-74 | t-test, ANOVA, chi², Mann-Whitney, Kruskal, normalidad; devuelve prosa | F002, F010 |
| 11 | `packages/ai-parrot-tools/src/parrot_tools/seasonaldetection.py` | `SeasonalDetectionTool` | 90-581 | ADF, KPSS, `seasonal_decompose`, inferencia de frecuencia | F002 |
| 12 | `packages/ai-parrot-tools/src/parrot_tools/prophetforecast.py` | `ProphetForecastTool` | 24-160 | pronóstico; devuelve filas y un PNG | F002, F010 |
| 13 | `packages/ai-parrot-tools/src/parrot_tools/quickeda.py` | `EdaUtils.detect_outliers` | 798-899 | outliers por IQR, z-score o IsolationForest | F002 |
| 14 | `packages/ai-parrot-tools/src/parrot_tools/__init__.py` | `TOOL_REGISTRY` | 23-233 | registro con las nueve tools analíticas | F002 |
| 15 | `packages/ai-parrot/src/parrot/tools/abstract.py` | `ToolResult` | 392-419 | envelope existente: `result` + `metadata` libre | F003 |
| 16 | `packages/ai-parrot/src/parrot/interfaces/artifact_store.py` | `ArtifactStore` | 152-403 | almacén versionado y acotado (Protocol) | F003 |
| 17 | `packages/ai-parrot/src/parrot/tools/working_memory/tool.py` | `WorkingMemoryToolkit.compute_and_store` | 653-714 | DSL declarativo sin código | F003, F010 |

**Datos, catálogo y capa semántica**

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 18 | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | `DatasetInfo` | 159-225 | ficha del dataset para el LLM | F004 |
| 19 | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | `DatasetEntry` | 231-311 | entrada de catálogo; recibe `chart_hint` | F004 |
| 20 | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | `DatasetManager.add_dataframe` | 1395-1404 | registro de resultados por referencia | F004 |
| 21 | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | `_generate_eda_summary` | 2901-2971 | EDA y estadísticas por columna | F004, F010 |
| 22 | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | `DatasetManager.add_semantic` | 1704-1730 | modelo semántico como dataset (FEAT-880) | F004, F006 |
| 23 | `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | `load_catalog` | 2477-2515 | integración con el data catalog | F004, F006 |
| 24 | `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py` | `MetricsToolkit.query_metric` | 189-222 | métrica por periodo, dimensión y comparación | F005 |
| 25 | `packages/ai-parrot-tools/src/parrot_tools/metrics/executors.py` | `executor_for` | 314-323 | `semantic_metric` lanza `MetricSourceUnavailable` | F010 |
| 26 | `packages/ai-parrot/src/parrot/metrics/models.py` | `MetricDefinition` | 179-210 | `unit`, `format`, `dimensions` | F005 |
| 27 | `packages/ai-parrot-semantic/src/parrot/semantic/toolkit.py` | `SemanticLayerToolkit` | 39-785 | capa semántica gobernada, 10 tools `sl_*` | F006 |
| 28 | `packages/ai-parrot/src/parrot/datacatalog/catalog.py` | `DataCatalog` | 234-383 | data catalog (FEAT-988) | F006 |
| 29 | `packages/ai-parrot/src/parrot/interfaces/duckdb_engine.py` | `DuckDBEngine` | 94-202 | DuckDB in-process sobre Arrow | F006 |

**Chart y A2UI**

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 30 | `packages/ai-parrot/src/parrot/models/outputs.py` | `ChartType` | 304-321 | gana `boxplot` | F007 |
| 31 | `packages/ai-parrot/src/parrot/models/outputs.py` | `ChartSeriesStyle` | 364-369 | `seriesStyles` ya existe como dict por columna | F007 |
| 32 | `packages/ai-parrot/src/parrot/models/outputs.py` | `StructuredChartConfig` | 372-411 | modelo a ampliar | F007, F013 |
| 33 | `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | `CHART_SCHEMA` | 27-37 | schema derivado por construcción | F008 |
| 34 | `packages/ai-parrot/src/parrot/outputs/a2ui/adapters/structured.py` | `chart_to_surface` | 176-201 | constructor snapshot; trunca en silencio | F008 |
| 35 | `packages/ai-parrot/src/parrot/outputs/a2ui/builders.py` | `_validate_axes` | 611 | validación de columnas en surfaces linked | F008 |
| 36 | `packages/ai-parrot/src/parrot/outputs/a2ui/builders.py` | `build_linked_surface` | 687 | constructor linked | F008 |
| 37 | `packages/ai-parrot/src/parrot/outputs/a2ui/renderers/__init__.py` | `RendererCapabilities` | 51-108 | gana `supported_chart_features` | F008 |
| 38 | `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/echarts.py` | `EChartsRenderer` | 76-107 | sin marks, boxplot ni `seriesStyles` | F008, F013 |
| 39 | `packages/ai-parrot/src/parrot/outputs/a2ui/linked/dsl.py` | `apply_transform` | 34-144 | DSL de transformación | F008 |
| 40 | `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` | `validate_envelope` | 116-1232 | bloque de origen LLM | F008 |
| 41 | `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/viz_core/__init__.py` | `VIZ_CORE_INSTRUCTIONS` | — | catálogo viz-core; solo `Graph` construido | F008 |

**Mapa de reutilización** (fila del informe → qué hacer)

| El informe propone | Estado en HEAD | Acción | Evidence |
|---|---|---|---|
| Agente de un loop con REPL de fallback | `PandasAgent` | reutilizar; subclase | F001 |
| Capa de metodología SKILL.md | `SkillRegistryMixin` | reutilizar; solo contenido | F015 |
| `ToolResult` / `ArtifactStore` | existen | reutilizar; cifras en `metadata` | F003 |
| `Provenance`, `ArtifactRef` | no existen | diferir | F003 |
| DatasetCard / `profile_dataset` | `DatasetInfo`, `_generate_eda_summary`, `check_data_quality` | ampliar con grano, claves, columna temporal | F004, F010 |
| Capa semántica propia + importers | `SemanticLayerToolkit`, `add_semantic` | reutilizar | F006 |
| Catálogo de datos | `DataCatalog`, `load_catalog` | reutilizar; configuración | F006 |
| QueryToolkit con DuckDB | `sl_query_metrics`, DSL de working memory, `DuckDBEngine` | diferir | F003, F006 |
| `run_hypothesis_test`, `compare_groups` | `StatisticalTestsTool` | refactor: selector, correcciones, cifras | F002, F010 |
| `decompose_series`, ADF/KPSS | `SeasonalDetectionTool` | refactor: resultado uniforme | F002 |
| `forecast` | `ProphetForecastTool` | refactor + motor statsforecast | F002, F010 |
| `detect_anomalies` | solo `EdaUtils.detect_outliers` | nuevo, pequeño | F002 |
| `explain_change` | entradas en `query_metric` | nuevo, pequeño | F005 |
| `compose_report` | `InfographicAuthoringMixin` | reutilizar | F015 |
| Verifier numérico | hook `_guard_answer` | nuevo sobre el hook | F001, F010 |
| `seriesStyles` (VizToolkit M1) | existe con otra forma | quitar de M1 | F007 |
| `bands`, `annotations`, `box`, `ChartHint` | no existen | nuevo (VizToolkit M1, M7, M8) | F007 |

### 2.2 Constraints Discovered

- **El data catalog es la única vía a datos.** `packages/ai-parrot/src/parrot/datacatalog/catalog.py` resuelve vistas por
  llamante y la spec FEAT-988 lo declara vía única para las tools de consulta.
  *Implication*: ninguna tool analítica abre fuentes; opera sobre frames que `DatasetManager` ya materializó.
  *Evidence*: F006

- **La vía gobernada falla cerrada.** `SemanticLayerToolkit` exige el contexto de permisos del llamante.
  *Implication*: el analista propaga `permission_context` en `ask()`.
  *Evidence*: F006

- **Router por petición.** FEAT-931 inyecta las tools de datos desde `_collect_deferred_data_tools`.
  *Implication*: las tools analíticas entran en ese bundle o se pierden en turnos de datos.
  *Evidence*: F001, F010, F015

- **`data.py` es un punto caliente.** 47 commits en 60 días sobre `packages/ai-parrot/src/parrot/bots/data.py`.
  *Implication*: derivar por subclase y mixins; pocas ediciones y pequeñas en ese archivo.
  *Evidence*: F011

- **`seriesStyles` ya existe.** Es `dict[str, ChartSeriesStyle]` con `extra="forbid"`.
  *Implication*: el wire del borrador (`["solid", "dashed"]`) es inválido hoy; `ChartHint.series_styles` usa la forma existente.
  *Evidence*: F007

- **Tests de paridad del schema.** Todo alias de `StructuredChartConfig` debe aparecer en `CHART_SCHEMA`, y el modelo no
  puede ganar `drill` ni `interactions`.
  *Implication*: los campos nuevos llegan al wire solos y deben mantener esos tests verdes.
  *Evidence*: F001, F008

- **Anclas derivadas.** El Codebase Contract del borrador VizToolkit quedó desfasado en `outputs.py` (337 → 372),
  `catalog/__init__.py` (763 → 1024), `builders.py` (605 → 611) y `dataset_manager/tool.py` (1291 → 1395), entre otros.
  *Implication*: la spec re-ancla todo contra HEAD; las firmas no cambiaron.
  *Evidence*: F004, F007, F008, F013

- **Límite de skills.** El cuerpo de una skill se corta a 1500 tokens por defecto, no los 5k que asume el informe.
  *Implication*: skills breves con el procedimiento en assets, o `skill_max_tokens` en el agente.
  *Evidence*: F015

- **Allowlist del REPL.** `packages/ai-parrot/src/parrot/security/python_sanitizer.py` permite scipy y sklearn, pero no
  statsmodels, prophet, polars ni duckdb; el prompt anuncia los dos primeros.
  *Implication*: ese cálculo solo puede ocurrir en tools, y el prompt se corrige.
  *Evidence*: F009, F001

- **`ToolResult` ya existe.** Vive en `packages/ai-parrot/src/parrot/tools/abstract.py`.
  *Implication*: no se crea otra clase con ese nombre; cifras citables, avisos y procedencia viajan en `metadata`.
  *Evidence*: F003

### 2.3 Recent History (Relevant)

| Commit | When | Message | Touched files |
|--------|------|---------|---------------|
| `c1f8562920` | 2026-12-11 | fix(basebot-invoke-parity): PandasAgent invoke() | `bots/data.py` |
| `bb16d6210e` | 2026-12-04 | fix(agenttalk-dataset-context-profiles): aislar contextos de dataset | `bots/data.py` |
| `00a70cd0e8` | 2026-12-03 | feat(a2ui-catalog-system-a-interactions): TASK-5967 props de Chart | `models/outputs.py` |
| `a63832725b` | 2026-12-05 | TASK-6146 props de estilo de Chart (`seriesStyles`) | `models/outputs.py` |
| `f2a6677a61` | 2026-12-07 | TASK-6190 campos de paridad del modelo | `models/outputs.py` |
| `56634ccc06` | 2026-12-02 | fix(pandas-agent-latency-and-dataset-router): TASK-5854 frames de Prophet por petición | `bots/data.py` |
| `8ddda27f22` | 2026-12-08 | feat(data-catalog): TASK-6233 | `parrot_tools/metrics` |

`5f600de` es ancestro de HEAD. `echarts.py`, `adapters/structured.py`, `renderers/__init__.py`, `linked/dsl.py` y
`metrics/models.py` no cambiaron desde entonces. No hay ramas ni PRs abiertos que colisionen (F013, F014); la lista de
ramas sale de refs en caché.

---

## 3. Probable Scope

La propuesta se parte en dos specs. **Spec A** (vocabulario de Chart + VizToolkit) va primero porque los resultados de
pronóstico y anomalías de **Spec B** (DataAnalystAgent) se dibujan con ella.

### What's New

**Spec A — Chart analítico y VizToolkit**

- **`ChartBand`, `ChartAnnotation`, `ChartBox` y tipo `boxplot`** en `StructuredChartConfig`. *If not built*: los
  intervalos de pronóstico, las anomalías y las distribuciones no se pueden expresar en el wire A2UI.
- **`ChartHint`, `select_chart`, `validate_chart_data` y `VizToolkit.build_chart`** en `parrot_tools.analysis.viz`.
  *If not built*: las tools analíticas siguen emitiendo PNG/HTML o el LLM elige y arma el gráfico.
- **`RendererCapabilities.supported_chart_features`** y dibujo de bandas, anotaciones, boxplot y `seriesStyles` en
  `EChartsRenderer`. *If not built*: el renderer Python ignora en silencio las props nuevas, como ya hace con las de
  System A.

**Spec B — DataAnalystAgent**

- **`DataAnalystAgent`**: `SkillRegistryMixin` + `PandasAgent`, con capa de identidad de analista y bundle analítico
  por defecto. *If not built*: no existe el agente pedido; cada despliegue compone a mano mixins, tools y prompt.
- **Seis skills compuestas** (`summarize-dataset`, `explain-metric-change`, `compare-groups`, `forecast-series`,
  `detect-anomalies`, `ab-test-readout`). *If not built*: las tools existen pero el LLM improvisa el método.
- **Selector determinista de test y validadores puros** (supuestos, tamaño muestral, comparaciones múltiples).
  *If not built*: persiste el fallo silencioso que motiva el diseño.
- **`explain_change`**: descomposición mix/rate sobre `MetricsToolkit.query_metric`. *If not built*: "¿por qué cambió
  X?" cae al REPL con código libre.
- **Detección de anomalías** sobre el residuo de la descomposición, con statsmodels ya declarado. *If not built*: la
  skill `detect-anomalies` y el intent `anomalies` de Chart no tienen productor.
- **Motor statsforecast** detrás del mismo contrato de forecast, junto a Prophet (decisión U2). Dependencia nueva en
  el extra `forecasting`. *If not built*: no hay modelos estadísticos clásicos (ETS, ARIMA, Theta) ni segunda opinión
  frente a Prophet.
- **Verifier numérico** enganchado en `_guard_answer`, que en la v1 solo registra el veredicto (decisión U4).
  *If not built*: las cifras del texto siguen sin respaldo comprobable.

### What Changes

**Spec A**

- **`packages/ai-parrot/src/parrot/models/outputs.py`**::`StructuredChartConfig` — añade `bands`, `annotations`, `box`,
  `boxplot`, `ChartIntent` y `ChartHint`. `seriesStyles` no se toca.  *Evidence*: F007
- **`packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py`** — instrucciones y lowering de bandas,
  anotaciones y caja.  *Evidence*: F008
- **`packages/ai-parrot/src/parrot/outputs/a2ui/builders.py`**::`_validate_axes` — valida columnas de `bands` y `box`.
  *Evidence*: F008
- **`packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py`**::`validate_envelope` — veta `annotations` de
  origen LLM.  *Evidence*: F008
- **`packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`**::`DatasetEntry`, `add_dataframe` — atributo y
  parámetro `chart_hint`.  *Evidence*: F004

**Spec B**

- **`packages/ai-parrot-tools/src/parrot_tools/statistical_tests.py`**::`StatisticalTestsTool` — cifras estructuradas
  en `ToolResult.metadata` (estadístico, p, tamaño de efecto, IC, n), Levene/Welch, Holm/BH y modo `auto`.
  *Evidence*: F002, F010
- **`packages/ai-parrot-tools/src/parrot_tools/prophetforecast.py`**::`ProphetForecastTool` — baseline seasonal-naive
  y validación de origen rodante; registra la tabla del pronóstico como dataset con `chart_hint`; el PNG deja de ser
  la salida.  *Evidence*: F002, F010
- **`packages/ai-parrot-tools/src/parrot_tools/seasonaldetection.py`**::`SeasonalDetectionTool` — `ToolResult`
  uniforme y componentes de la descomposición como columnas.  *Evidence*: F002
- **`packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`**::`DatasetInfo` — grano, claves candidatas, columna
  temporal y frecuencia inferida.  *Evidence*: F004
- **`packages/ai-parrot/src/parrot/bots/prompts/data.py`** — alinea las librerías anunciadas con la allowlist.
  *Evidence*: F001, F009
- **`packages/ai-parrot/src/parrot/bots/data.py`** — mínimo: bundle analítico en `_collect_deferred_data_tools` y paso
  del verifier en `_guard_answer`, sobrescritos desde la subclase cuando sea posible.  *Evidence*: F001, F010, F011

### What's Untouched (Non-Goals)

- `parrot.datacatalog`, `parrot.semantic` y `parrot.metrics`: se consumen tal cual.
- `WorkingMemoryToolkit` y su DSL.
- `PythonREPLTool` y el sanitizer: la allowlist no se amplía.
- `ArtifactStore` e `InfographicToolkit`.
- `parrot/clients/base.py`.
- Specs de Vega-Lite, Altair, Plotly u opciones ECharts en el wire.
- Deferred: TSFMs (Chronos-2, TimesFM) — cuando Prophet y statsforecast pierdan en la evaluación o haga falta
  forecasting de panel a escala.
- Deferred: QueryToolkit con SQL libre sobre DuckDB — cuando una operación necesaria no sea expresable con
  `sl_query_metrics`, el DSL de working memory o `TransformSpec`.
- Deferred: clases `ArtifactRef` y `Provenance` — cuando haga falta caché o replay por clave de procedencia.
- Deferred: `AnalysisPlan` como DAG tipado visible y editable — cuando los análisis largos necesiten revisión humana.
- Deferred: executor para `SemanticMetricSource` — cuando una métrica registrada deba definirse sobre un modelo
  semántico.
- Deferred: vocabulario analítico en viz-core — cuando exista la spec de charts de viz-core (decisión U1).
- Deferred: bloqueo y turno de reparación del verifier — cuando la tolerancia de emparejamiento esté calibrada
  (decisión U4).
- Deferred: pandera, ruptures (changepoints), inferencia causal, AutoML, crew multi-agente, sandbox E2B, polars en el
  REPL — fases posteriores del roadmap del informe.
- Deferred: harness de benchmarks públicos (DABench, BLADE, GIFT-Eval) — cuando exista un set interno de preguntas con
  respuesta conocida.
- Deferred: renderer Svelte, color y tamaño en scatter, outliers de boxplot, anotaciones linked — ya diferidos en el
  borrador VizToolkit.

### Patterns to Follow

- Composición por mixins sobre `PandasAgent`, como `NarrativeMixin`, `AgentStudioAgent` y `FirefliesInsightsAgent`.
  *Evidence*: F001, F015
- Sub-capacidad tipada junto a `tool.py` en lugar de crecer el archivo de 5.8k líneas.  *Evidence*: F004
- Campos de Chart opcionales con alias camelCase y schema derivado.  *Evidence*: F007, F008
- Resultado por referencia: `store_dataframe`, `add_dataframe` y `save_result_as_dataset` devuelven un nombre.
  *Evidence*: F004, F006
- Args Pydantic planos como `ProphetForecastArgs`; los contratos anidados del informe (`ForecastInput` →
  `SeriesSpec` → `DatasetRef`) se aplanan.  *Evidence*: F002

### Integration Risks

- **Cambio de retorno en tools registradas**: rompe agentes que ya las usan. Mitigación: cambios aditivos; la prosa de
  `result` se conserva y las cifras van en `metadata`.  *Evidence*: F002, F010
- **Dos productores de charts**: `metrics/shapes.py` usa `build_chart` sin las props ricas y VizToolkit usará
  `chart_to_surface`. Mitigación: la spec decide si `shapes.py` adopta `select_chart`; por defecto queda fuera.
  *Evidence*: F010, F005
- **Dos espacios de handles** (nombres de `DatasetManager` y claves de working memory). Mitigación: las tools
  analíticas resuelven solo por `DatasetManager`.  *Evidence*: F003, F004
- **Snapshot de una fuente semántica**: podría saltarse la gobernanza. Mitigación: VizToolkit materializa siempre por
  `DatasetEntry.materialize` bajo la identidad del llamante.  *Evidence*: F006
- **Validadores de modelo nuevos** (`boxplot` ⇔ `box`) se ejecutan para todos los productores de Chart. Mitigación:
  campos opcionales y fixtures de envelopes sin diferencias.  *Evidence*: F007, F008
- **IsolationForest necesita scikit-learn**, declarado solo en `ai-parrot-advisors`. Mitigación: anomalías por residuo
  y MAD, sin sklearn.  *Evidence*: F002
- **statsforecast es una dependencia nueva**: su licencia (Apache-2.0 según el informe) y el peso de numba no se
  verificaron en esta investigación. Mitigación: extra opcional e import perezoso, como Prophet.  *Evidence*: F002

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | `PandasAgent` ya cablea REPL, `ProphetForecastTool`, ToJson y `DatasetManager`; no tiene subclases ni `SkillRegistryMixin` | F001, F010 | high | lectura directa y grep sin recorte |
| C2 | Nueve tools analíticas existen en `parrot_tools` y en `TOOL_REGISTRY`, con extras `stats` y `forecasting` | F002 | high | citas con línea verificadas |
| C3 | `StatisticalTestsTool` devuelve prosa y no tiene selector, Levene/Welch, corrección múltiple ni IC | F010, F002 | high | grep directo del archivo |
| C4 | `ToolResult` y `ArtifactStore` existen; `Provenance` y `ArtifactRef` no | F003 | high | definiciones leídas; negativo con conteo sin recorte |
| C5 | La clase concreta de `storage/artifacts.py` implementa el Protocol `ArtifactStore` | F003 | low | vocabularios de métodos distintos; cuerpo no leído |
| C6 | `DatasetManager` cubre la mayor parte del DatasetCard; faltan grano, claves candidatas, columna temporal y frecuencia | F004, F010 | medium | campos vistos por grep y docstrings; `get_metadata` no leído entero |
| C7 | Data catalog, capa semántica y `add_semantic` están publicados e integrados con `DatasetManager` | F006, F014, F004 | high | código, índices completos e historial coinciden |
| C8 | El registro de métricas no ejecuta métricas definidas sobre la capa semántica | F010 | high | `executor_for` lanza `MetricSourceUnavailable` |
| C9 | `query_metric` devuelve filas por dimensión para ambos periodos, suficientes para mix/rate | F005 | medium | firma leída; `QueryMetricResult` y executors no |
| C10 | `seriesStyles` ya existe con forma de dict y choca con M1 del borrador | F007 | high | lectura directa del modelo |
| C11 | `bands`, `annotations`, `box`, `boxplot`, `ChartHint` y `ChartIntent` no existen | F007 | high | conteo sin recorte en `packages` |
| C12 | Todas las funciones que VizToolkit reutiliza existen con la misma forma; solo cambiaron las anclas | F008, F013 | high | grep de firmas y diffstat |
| C13 | Ningún renderer Python dibuja `seriesStyles`, `thresholds` ni las demás props de System A | F008 | medium | ausencia por grep; `ssr_html` e `interactive_html` no leídos |
| C14 | El sanitizer bloquea statsmodels, prophet, polars y duckdb mientras el prompt los anuncia | F009, F001 | medium | allowlist leída; no se comprobó el perfil que usa `PandasAgent` ni el modo inprocess |
| C15 | No hay trabajo en curso que colisione | F014 | medium | refs remotas en caché, sin fetch completo |
| C16 | El DSL de working memory cubre agregaciones, pivots, ventanas y correlación sin código | F003, F010 | medium | enum y ejecutores vistos; semántica de cada operación no leída |
| C17 | `ProphetForecastTool` ya devuelve las filas del pronóstico; baseline y CV son extensión de la misma tool | F010, F002 | medium | retorno visto por grep; columnas de intervalo no confirmadas |
| C18 | Ampliar el Chart de Parrot se aparta de la dirección aceptada de viz-core | F008 | medium | brainstorm y reglas leídos vía wiki; viz-core solo tiene `Graph` |
| C19 | El vocabulario nuevo debe entrar por el mecanismo de gates del catálogo A2UI | F013, F010 | low | inferido de mensajes de commit; los símbolos no se localizaron |

Distribution: **9** high, **8** medium, **2** low.

Las dos afirmaciones `low` no sostienen la conclusión: C5 solo importa si se persiste en `ArtifactStore` (diferido) y
C19 es un detalle de cómo se publica el vocabulario.

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] **U1 — ¿El vocabulario analítico va al Chart de Parrot o a viz-core?** — *Resolved*: Chart de Parrot ahora
  (`StructuredChartConfig`); el port a viz-core queda diferido.
  *Resolves claims*: C18
- [x] **U2 — ¿Prophet ampliado o statsforecast?** — *Resolved*: añadir statsforecast junto a Prophet, como segundo
  motor detrás del mismo contrato.
  *Resolves claims*: C17
- [x] **U3 — ¿Una feature o dos specs?** — *Resolved*: una propuesta, dos specs; Chart + VizToolkit primero.
- [x] **U4 — ¿El verifier bloquea desde la v1?** — *Resolved*: la v1 solo registra el veredicto.

### Unresolved (defer to spec / implementation)

Ninguna de estas necesita al usuario; se resuelven leyendo código al escribir cada spec.

- [ ] **Contrato de `LinkedDataSource` tras FEAT-972** (`tenant`, `is_multiquery`, `DerivedDataSource`,
  `HostDataSource`) para el constructor linked de VizToolkit — *Owner*: spec A (es la Q8 del borrador)
- [ ] **Cómo dibujan `Chart` los renderers `ssr_html`, `interactive_html` y `pdf`** — *Owner*: spec A (Q3 del borrador)
  *Blocks claims*: C13
- [ ] **Símbolos del mecanismo de gates del catálogo** y si el vocabulario nuevo necesita gate y subida de versión —
  *Owner*: spec A
  *Blocks claims*: C19
- [ ] **Campos exactos de `get_metadata` y de `QueryMetricResult`** — *Owner*: spec B
  *Blocks claims*: C6, C9
- [ ] **Perfil del sanitizer que usa `PandasAgent`** y si el modo inprocess lo evita — *Owner*: spec B
  *Blocks claims*: C14

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-1019`** para la **spec A** (vocabulario de Chart + VizToolkit) — *Rationale*: los documentos de
referencia ya hicieron el análisis de opciones, las cuatro decisiones de alcance están tomadas y casi todo es extensión
de código localizado. El borrador `artifacts/analysis/VizToolkit.proposa.md` sirve de base con tres cambios: quitar
`seriesStyles` de M1, re-anclar el Codebase Contract contra HEAD y tachar `ToolResult` y `ArtifactStore` de "Does NOT
Exist". La **spec B** (DataAnalystAgent) se escribe después con un `/sdd-spec` propio, que reserva su FEAT-ID.

### Alternatives

- **`/sdd-brainstorm FEAT-1019`** — si se quiere comparar refactor en sitio de las tools analíticas frente a un
  `AnalysisToolkit` nuevo que las envuelva.
- **Manual review** — de los findings F003 y F008 si se duda de las afirmaciones C5 o C13.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-1019/state.json` |
| Source (raw) | `sdd/state/FEAT-1019/source.md` |
| Research plan | `sdd/state/FEAT-1019/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-1019/findings/F001-*.md` … `F015-*.md` |
| Lane originals | `sdd/state/FEAT-1019/findings/.audit/` |
| Citation probe | `sdd/state/FEAT-1019/citation_probe.json` |
| Synthesis (JSON) | `sdd/state/FEAT-1019/synthesis.json` |

**Budget consumed** (perfil `default`, tres lanes en paralelo):
- Files read: 23 / 40
- Grep calls: 21 / 25
- Git calls: 12 / 10 (la lane de git se pasó en 2)
- Wall time: unos 370 s / 300 s (las tres lanes superaron su límite de 255 s)
- Truncated: **no** — las 44 consultas se ejecutaron; Q037 quedó en listado de archivos y se completó con un grep
  posterior (F010)

**Desviaciones del procedimiento**:
- El plan de investigación se mostró pero no se esperó su aprobación; la revisión de la síntesis sí se hizo con el
  usuario.
- La comprobación de citas se hizo con un script en línea, no con el agente `sdd-contract-probe`. Es más laxa: no
  compara firmas ni extractos.
- La consulta a expertos (§4e) no se ejecutó.
- El FEAT-ID se reservó desde un clon limpio porque el checkout principal tenía un cambio sin confirmar de otra sesión.

**Mode determination**: `auto` → `enrichment` (verbos de construcción e integración; ninguna negación).

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal v1.0` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md v1.0` |
| Plan prompt | `sdd/templates/research_plan.prompt.md v1.0` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Jesus Lara / Claude Code |
