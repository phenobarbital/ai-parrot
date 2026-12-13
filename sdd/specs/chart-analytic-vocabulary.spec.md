---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-tools, ai-parrot-visualizations]
tags: [a2ui, chart, viz-toolkit, data-analyst]
docs:
  policy: required
  pages: [wiki/outputs/a2ui-analytic-charts.md]
  api_modules: [parrot_tools.analysis.viz]
---

# Feature Specification: Vocabulario analítico de Chart y VizToolkit

**Feature ID**: FEAT-1020
**Date**: 2026-12-12
**Author**: Jesus Lara
**Status**: approved
**Target version**: por definir

Spec A de la propuesta `sdd/proposals/data-analyst-agent.proposal.md` (FEAT-1019). La spec B (DataAnalystAgent)
conserva FEAT-1019, que pertenece al slug `data-analyst-agent`.

---

## 1. Motivation & Business Requirements

### Problem Statement

El agente analista necesita mostrar pronósticos con intervalo, anomalías, changepoints y distribuciones, y el
componente `Chart` del catálogo parrot no puede expresarlos. `StructuredChartConfig` describe columnas `x`/`y`, marcas
por serie, `seriesStyles` y un `trendline` que el renderer calcula por su cuenta; no tiene bandas, anotaciones ni
boxplot.

La salida de visualización de ai-parrot es una surface A2UI que cada renderer interpreta. Emitir specs de Vega-Lite,
Plotly o ECharts desde un tool rompería ese contrato. La solución es ampliar el vocabulario semántico de `Chart` y dar
al analista un toolkit que lo emita de forma determinista. Hoy las tools analíticas devuelven PNG o HTML
(`ProphetForecastTool`) o dejan que el LLM arme el gráfico.

### Goals

- **G1**: `StructuredChartConfig` expresa bandas de intervalo, anotaciones y boxplot con campos opcionales, sin cambiar
  ningún envelope existente.
- **G2**: los campos nuevos llegan al wire por construcción vía `derive_schema`, sin esquema mantenido a mano.
- **G3**: un `VizToolkit` convierte una tabla del catálogo de datasets en un `CreateSurface` de origen TOOL, con cero
  tokens de LLM en la construcción del gráfico.
- **G4**: la elección de tipo de gráfico es una función pura y testeable (`select_chart`), no una decisión del LLM.
- **G5**: toda cifra visible en un gráfico del `VizToolkit` existe en las filas del dataset de origen; el renderer no
  deriva números.
- **G6**: un renderer Python que no dibuja una capacidad nueva lo registra en `metadata["degraded"]`; nunca la omite
  en silencio ni lanza excepción.
- **G7**: el vocabulario nuevo no se ofrece al LLM ni cambia el artefacto exportado del catálogo mientras el frontend
  no lo dibuje (gate `analytic-charts`, cerrado).

### Non-Goals (explicitly out of scope)

- Emitir o aceptar specs de Vega-Lite, Altair, Plotly u opciones ECharts en el wire.
- Cambiar `seriesStyles`: ya existe como `dict[str, ChartSeriesStyle]` (FEAT-977) y se reutiliza tal cual.
- Histograma como tipo nuevo: el tool productor calcula los bins y emite `bar`.
- Heatmap: ya funciona para matrices anchas (`x` = etiqueta de fila, `y` = columnas).
- Los toolkits que producen los datos (forecast, anomalías, estadística): son la spec B (FEAT-1019).
- `metrics/shapes.py` sigue usando `build_chart` de `a2ui/builders.py`; no adopta `select_chart` aquí.
- Deferred: entrega linked desde `VizToolkit` — cuando `QuerySourceToolkit._build_linked_source` (validación de
  request, condiciones forzadas por tenant, params bloqueados) sea reutilizable fuera de ese toolkit. Hoy un Chart
  linked sobre un slug lo emite `qs_build_linked_surface`, que ya acepta las props nuevas tras M4.
- Deferred: abrir el gate `analytic-charts` y el renderer Svelte — spec compañera en navigator-svelte, una vez estable
  el wire.
- Deferred: vocabulario analítico en viz-core — cuando exista la spec de charts de viz-core (decisión U1 de la
  propuesta).
- Deferred: codificación de color y tamaño en `scatter` — cuando un análisis de segmentación lo pida.
- Deferred: outliers individuales en boxplot — cuando un tool los devuelva por referencia.
- Deferred: anotaciones enlazadas a un path del data model — cuando haga falta refrescarlas en surfaces linked.
- Deferred: downsampling de series largas — cuando las series diarias de varios años sean un caso habitual (ver §7
  Known Shortcuts).

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:0caface869c520eaad6c483d63077c8c15a6eb712bd7dde8bc7795033dcb81c2 evaluation_digest=sha256:6c4a4539598946dea25d4ea6b62cc31ce004e1cc8c061c3e3f8792825453126a rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

La feature tiene dos mitades. La primera amplía `StructuredChartConfig` con tres campos opcionales (`bands`,
`annotations`, `box`) y el tipo `boxplot`; el schema del componente `Chart` se regenera solo, un gate nuevo
(`analytic-charts`, cerrado) los oculta de lo que se ofrece al LLM y del artefacto exportado, y cada renderer Python
declara qué capacidades dibuja. La segunda añade en `ai-parrot-tools` un `VizToolkit` que recibe el nombre de un
dataset, toma el `ChartHint` que el tool productor adjuntó, elige el gráfico con una función pura, valida la config
contra las filas y construye una surface snapshot con `chart_to_surface`.

Los tools analíticos calculan todos los números y los entregan como columnas (`yhat`, `lo_95`, `hi_95`). El `Chart`
solo referencia columnas por nombre. Las anotaciones son la única vía de literales: solo llegan dentro de un hint
emitido por un tool, se validan contra las filas y se rechazan en envelopes de origen LLM.

Con el gate cerrado, una surface de origen TOOL conserva las props nuevas en el wire y `validate_envelope` registra un
aviso `UNKNOWN_PROP` (severidad soft). Es el comportamiento actual de las props de `dashboard-parity`, comprobado en
HEAD con `tone`.

### Component Diagram

```
Tool analítico (spec B) ── add_dataframe(name, df, chart_hint=hint) ──→ DatasetManager
                                                                            │
LLM ── build_chart(source=name, intent="auto") ──→ VizToolkit ──────────────┘ get_dataset_entry + materialize
                                                      │
                          apply_transform (opcional) ─┤
                                                      ▼
                        select_chart(hint, profile) ──→ StructuredChartConfig
                                                      │
                        validate_chart_data(cfg, frame)   (V1–V11)
                                                      ▼
                        chart_to_surface(cfg, rows) ──→ CreateSurface (origin=TOOL)
                                                      │
              ┌───────────────────────┬───────────────┴────────────┐
              ▼                       ▼                            ▼
       EChartsRenderer          ssr_html / pdf              interactive_html
       (dibuja las 4            (resumen de texto +         (Chart.js sin la capacidad
        capacidades)             degradation_record)         + degradation_record)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `StructuredChartConfig` | extends | 3 campos opcionales; `ChartType` gana `boxplot` |
| `derive_schema` / `CHART_SCHEMA` | uses | Sin cambios de código |
| `offered_schema` / `render_instructions` | modifies | Gate `analytic-charts` |
| `ChartComponent.lower()` | modifies | Nodos `Text` para bandas, anotaciones y caja |
| `_validate_axes` | modifies | Valida columnas de `bands` y `box` en surfaces linked |
| `RendererCapabilities` | extends | Campo `supported_chart_features` |
| `EChartsRenderer` | modifies | Dibuja bandas, anotaciones, boxplot y `seriesStyles` |
| `ssr_html`, `interactive_html` | modifies | Registran la degradación |
| `chart_to_surface` | uses | Único constructor del `VizToolkit` |
| `apply_transform` / `TransformSpec` | uses | Agregación declarativa previa al gráfico |
| `DatasetManager` / `DatasetEntry` | extends | Atributo `chart_hint` |
| `validate_envelope` | modifies | Origen LLM no puede emitir `annotations` |
| `MetricDefinition.unit` | uses | Origen de `ChartHint.units`; lo copia el tool productor |

### Data Models

Todos los campos nuevos son opcionales con valor por defecto `None`: un envelope existente se serializa igual.

```python
# parrot/models/outputs.py
ChartType = Literal[..., "heatmap", "treemap", "boxplot"]   # + "boxplot"

AnnotationKind = Literal["point", "line", "range"]
AnnotationRole = Literal["anomaly", "changepoint", "reference", "threshold", "event", "forecast_start"]


class ChartBand(BaseModel):
    """Banda entre dos columnas numéricas (intervalo de predicción o de confianza)."""
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    lower: str                                   # columna del límite inferior
    upper: str                                   # columna del límite superior
    series: Optional[str] = None                 # columna de `y` a la que pertenece
    label: Optional[str] = None                  # "IC 95%"
    level: Optional[float] = Field(default=None, gt=0, lt=100)


class ChartAnnotation(BaseModel):
    """Marca literal sobre el gráfico; solo válida en surfaces de origen TOOL."""
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    kind: AnnotationKind
    x: Optional[Union[str, float]] = None        # valor del eje x (ISO 8601 si es tiempo)
    x_end: Optional[Union[str, float]] = Field(default=None, alias="xEnd")
    y: Optional[float] = None
    series: Optional[str] = None                 # columna de `y` sobre la que se ancla
    label: Optional[str] = Field(default=None, max_length=80)
    role: Optional[AnnotationRole] = None        # semántica; el renderer decide el estilo


class ChartBox(BaseModel):
    """Columnas del resumen de cinco números, una fila por grupo."""
    model_config = ConfigDict(extra="forbid")

    min: str
    q1: str
    median: str
    q3: str
    max: str


class StructuredChartConfig(BaseModel):
    # ... campos existentes sin cambios, incluido series_styles ...
    bands: Optional[List[ChartBand]] = Field(default=None, max_length=4)
    annotations: Optional[List[ChartAnnotation]] = Field(default=None, max_length=50)
    box: Optional[ChartBox] = None
```

Validaciones de forma dentro de los modelos (sin datos):

| Modelo | Regla |
|---|---|
| `ChartAnnotation` | `point` exige `x` e `y`; `line` exige exactamente uno de `x` o `y`; `range` exige `x` y `xEnd` |
| `StructuredChartConfig` | `type == "boxplot"` si y solo si `box` está presente, y entonces `y == [box.median]` |
| `StructuredChartConfig` | `band.series` y `annotation.series`, cuando se dan, pertenecen a `y` |

Con `y == [box.median]`, un renderer sin boxplot sigue pudiendo dibujar la mediana como barra.

**`trendline` queda fuera del `VizToolkit`.** `EChartsRenderer` ajusta la recta en el propio renderer. En surfaces del
toolkit la tendencia es una columna calculada por el tool, con `seriesStyles: {"trend": {"line": "dashed"}}`.

Ejemplo de wire para un pronóstico (filas abreviadas):

```json
{
  "surfaceId": "chart-3fa1c2d9",
  "catalogId": "https://parrot.dev/catalogs/v1",
  "components": [{
    "id": "root", "component": "Chart",
    "type": "line", "x": "ds", "y": ["y", "yhat"],
    "xAxisMode": "time",
    "seriesStyles": {"yhat": {"line": "dashed"}},
    "bands": [{"lower": "lo_95", "upper": "hi_95", "series": "yhat", "label": "IC 95%", "level": 95}],
    "annotations": [{"kind": "line", "x": "2026-11-30", "role": "forecast_start", "label": "Inicio del pronóstico"}],
    "data": {"path": "/rows"}
  }],
  "dataModel": {"rows": [
    {"ds": "2026-11-23", "y": 1280, "yhat": null, "lo_95": null, "hi_95": null},
    {"ds": "2026-12-07", "y": null, "yhat": 1315.4, "lo_95": 1190.2, "hi_95": 1440.6}
  ]}
}
```

### New Public Interfaces

```python
# parrot/models/outputs.py
ChartIntent = Literal["trend", "compare", "distribution", "relationship", "composition",
                      "contribution", "forecast", "anomalies", "correlation"]

class ChartHint(BaseModel):
    """Lo que un tool analítico declara sobre su tabla de salida."""
    intent: ChartIntent
    x: str
    y: list[str]
    x_is_time: bool = False
    units: dict[str, str] = {}                   # columna -> MetricDefinition.unit; decide seriesAxes
    series_styles: dict[str, ChartSeriesStyle] | None = None
    bands: list[ChartBand] = []
    annotations: list[ChartAnnotation] = []
    box: ChartBox | None = None
    title: str | None = None


# parrot_tools/analysis/viz/select.py
class ChartError(Exception):
    """Error accionable: code, message, suggestions."""

class FrameProfile(BaseModel):
    n_rows: int
    n_categories: int                            # valores distintos de x
    has_negative: bool                           # algún valor negativo en y

def select_chart(hint: ChartHint, profile: FrameProfile) -> StructuredChartConfig: ...
def validate_chart_data(cfg: StructuredChartConfig, frame: "pd.DataFrame", *,
                        row_limit: int = DEFAULT_ROW_LIMIT) -> None: ...


# parrot_tools/analysis/viz/toolkit.py
class VizToolkit(AbstractToolkit):
    def __init__(self, dataset_manager: DatasetManager, **kwargs: Any) -> None: ...

    async def build_chart(self, source: str, intent: ChartIntent | Literal["auto"] = "auto",
                          x: str | None = None, y: list[str] | None = None, title: str | None = None,
                          transform: TransformSpec | None = None) -> dict[str, Any]: ...
```

Contrato de `build_chart`:

- `source` es el nombre o alias de un dataset de `DatasetManager`. Un nombre desconocido devuelve `unknown_dataset`
  con nombres parecidos.
- `intent="auto"` usa el `ChartHint` de `DatasetEntry.chart_hint`. Sin hint y sin `intent`, `x` e `y` explícitos
  devuelve `missing_hint`; el toolkit no adivina.
- El LLM puede fijar `intent`, `x`, `y` y `title`. No puede aportar `bands`, `annotations` ni `box`: solo llegan
  dentro de un hint emitido por un tool (G5).
- `surface_id = "chart-" + sha256(hash del frame | config | transform)[:8]`, sin uuid ni reloj: salida idempotente.
- Devuelve `{"a2ui_envelope": <CreateSurface serializado>, "artifacts": [{"type": "a2ui_chart_surface",
  "surface_id", "dataset"}], "chart_type", "summary"}`, la misma forma que `qs_build_linked_surface`. `summary`
  describe el gráfico ("line, x=ds, y=[y, yhat], banda lo_95–hi_95, 1 anotación") y no repite datos.
- Los errores salen como `ChartError` con `code` y `suggestions`.

`ChartHint.units` usa las unidades del registro de métricas: el tool productor copia `MetricDefinition.unit` de cada
columna que corresponde a una métrica. Una columna sin entrada se trata como unidad propia. `select_chart` compara las
cadenas tal cual y el `VizToolkit` no consulta el registro.

Contrato de `transform`:

- Solo `ops` inline. `ref` y `python` devuelven `unsupported_transform`.
- Operaciones admitidas: `select`, `rename`, `filter`, `group_by`, `sort`, `limit`, `derive`, `pivot`. `join` y
  `union` referencian fuentes hermanas que `build_chart` no tiene y devuelven `unsupported_transform`.
- Con `transform`, el hint almacenado se ignora y `intent`, `x` e `y` son obligatorios, referidos a las columnas
  resultantes.
- Un `TransformError` de `apply_transform` sale como `ChartError("transform_error")` con el índice de la operación y
  las columnas disponibles.

**Tabla de selección de `select_chart`:**

| Intent | Condición | `type` | Extras |
|---|---|---|---|
| `forecast` | — | `line` | `xAxisMode=time`; `seriesStyles`, `bands` y anotaciones del hint |
| `trend` | `x_is_time` | `line` | Segunda unidad en `units` → `seriesAxes=right`; tres o más → `splitSeries` |
| `anomalies` | — | `line` | `xAxisMode=time` + anotaciones `point` del hint |
| `compare` | ≤ 12 categorías | `bar` | — |
| `compare` | 13–30 categorías | `horizontalBar` | — |
| `compare` | > 30 categorías | error `too_many_categories` | Sugiere top-N con `transform` |
| `distribution` | `box` presente | `boxplot` | `y=[box.median]` |
| `distribution` | sin `box` (filas pre-binadas) | `bar` | `x` = etiqueta del bin |
| `relationship` | — | `scatter` | — |
| `composition` | ≤ 6 partes, una `y`, sin negativos | `donut` | — |
| `composition` | resto | `bar` | `stacked=true` |
| `contribution` | — | `waterfall` | — |
| `correlation` | — | `heatmap` | `x` = variable, `y` = variables |

`select_chart` no reordena filas: el orden lo fija el tool productor o un `sort` en `transform`.

**Reglas de `validate_chart_data`:**

| ID | Regla | Código de error |
|---|---|---|
| V1 | `x`, `y`, columnas de `bands` y de `box` existen en la tabla | `unknown_column` |
| V2 | `y`, `bands` y `box` son numéricas | `type_mismatch` |
| V3 | Con `xAxisMode=time`, `x` es ISO 8601 y ascendente | `invalid_time_axis` |
| V4 | En cada fila no nula, `lower ≤ upper` | `invalid_band` |
| V5 | En cada fila, `min ≤ q1 ≤ median ≤ q3 ≤ max` | `invalid_box` |
| V6 | El `x` de cada anotación cae dentro del dominio de `x` | `annotation_out_of_domain` |
| V7 | El `y` de cada anotación `point` coincide con el valor de `series` en esa `x` | `annotation_value_mismatch` |
| V8 | `pie`/`donut` sin negativos y con ≤ 6 categorías | `invalid_composition` |
| V9 | `trendline` no está activado | `renderer_derived_value` |
| V10 | Filas ≤ `row_limit` (1000) | `too_many_rows` |
| V11 | Ningún valor infinito en columnas dibujadas (los nulos y `NaN` se serializan como `null`) | `non_finite_value` |

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: modelos de Chart | R6 | `StructuredChartConfig` — verified: `packages/ai-parrot/src/parrot/models/outputs.py:372`; `ChartSeriesStyle` — `:364`; `_validate_chart_constraints` — `:636` | G1, G5 | 4 modelos, 3 campos, 2 validadores | ~120 |
| M2: schema de wire | R2 | `derive_schema` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_derive.py:88`; `CHART_SCHEMA` — `catalog/parrot/chart.py:27` | G2 | ninguno | 0 |
| M3: gate, instrucciones y lowering | R6 | `offered_schema` — verified: `catalog/parrot/_interactions.py:517`; `_drop_enum_values` — `:505`; `render_instructions` — `:628`; `ChartComponent.lower` — `chart.py:93` | G6, G7 | 1 constante, 1 bloque de gate, texto, 3 bloques de nodos `Text` | ~60 |
| M4: validación de ejes linked | R6 | `_validate_axes` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/builders.py:611` | G5 | columnas de `bands` y `box` | ~20 |
| M5: capacidades de renderer | R6 | `RendererCapabilities` — verified: `packages/ai-parrot/src/parrot/outputs/a2ui/renderers/__init__.py:51`; `degradation_record` — `renderers/degrade.py:46` | G6 | 1 campo, 1 helper | ~25 |
| M6: EChartsRenderer | R7 | `EChartsRenderer._build_option` — verified: `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/echarts.py:192`. Nada dibuja marcas ni caja: Does NOT Exist `markLine`/`markPoint`/`markArea`/`boxplot` en `echarts.py` (query: `grep -n "markLine\|markPoint\|markArea\|boxplot\|seriesStyles" echarts.py`) | G1, G6 | 4 métodos privados | ~170 |
| M7: degradación en renderers estáticos | R6 | rama `Chart` — verified: `a2ui_renderers/ssr_html.py:341`; `_render_chart` — `a2ui_renderers/interactive_html.py:1421` | G6 | 2 llamadas a `missing_chart_features` | ~25 |
| M8: selector y validación | R7 | `StructuredChartConfig` (M1). Does NOT Exist `parrot_tools.analysis` (query: `ls packages/ai-parrot-tools/src/parrot_tools/analysis`) | G4, G5 | 2 funciones puras, 1 excepción, 1 modelo | ~220 |
| M9: VizToolkit | R7 | `AbstractToolkit` — verified: `packages/ai-parrot/src/parrot/tools/toolkit.py:232`; `chart_to_surface` — `a2ui/adapters/structured.py:176`; `apply_transform` — `a2ui/linked/dsl.py:144`; `frame_to_records` — `dsl.py:97`; `DatasetManager.get_dataset_entry` — `tools/dataset_manager/tool.py:2805`. Does NOT Exist `VizToolkit` (query: `grep -rn "class VizToolkit" packages/`) | G3 | 1 clase, 1 tool | ~130 |
| M10: hint en DatasetEntry | R6 | `DatasetEntry.__init__` — verified: `tools/dataset_manager/tool.py:246`; `DatasetManager.add_dataframe` — `:1395` | G3, G5 | 1 atributo, 1 parámetro | ~15 |
| M11: anotaciones vetadas en origen LLM | R6 | bloque `INLINE_DATA_NOT_ALLOWED_FOR_LLM` — verified: `a2ui/catalog/__init__.py:1226`; constante — `catalog/base.py:85` | G5 | 1 constante, 1 comprobación | ~15 |

Totals: 11 modules — reuse 1 · stdlib/platform 0 · dependency 0 · single change 7 · new 3 · deferred 7 · est. new LOC ~800

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not here goes
  back to the spec; it is not added during implementation.
- "Est. LOC" is new non-test lines, rough.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | Modelos y reglas de forma fijados en §2 Data Models | |
| M3 | yes | Gate `analytic-charts`; props ocultas `bands`, `annotations`, `box`; enum `boxplot`; roles `parrot_role`: `band`, `annotation`, `box` | |
| M4 | yes | Mismo `validate_column(..., numeric=True)` que `y` | |
| M5 | yes | Nombre y valores del campo fijados en Module 5 | |
| M6 | no | | El mapeo de bandas a ECharts y el orden de capas piden criterio visual |
| M7 | yes | Texto del `reason` fijado en Module 7 | |
| M8 | yes | Tabla de selección y reglas V1–V11 de §2 | |
| M9 | yes | Contrato de `build_chart` y de `transform` de §2 | |
| M10 | yes | Atributo `chart_hint` y parámetro homónimo, fijados en Module 10 | |
| M11 | yes | Mismo patrón que `INLINE_DATA_NOT_ALLOWED_FOR_LLM`; código fijado en Module 11 | |

### Module 1: Modelos de Chart

- **Path**: `packages/ai-parrot/src/parrot/models/outputs.py`
- **Responsibility**: `ChartBand`, `ChartAnnotation`, `ChartBox`, `boxplot` en `ChartType`, los tres campos nuevos con
  sus validadores de forma, y `ChartIntent` + `ChartHint`. El hint vive en el core porque `DatasetEntry` lo referencia
  y el core no importa `parrot_tools`.
- **Depends on**: nada.
- **Interface Skeleton**: los modelos de §2 Data Models y `ChartIntent`/`ChartHint` de §2 New Public Interfaces, más:
  ```python
  # modifies packages/ai-parrot/src/parrot/models/outputs.py
  class ChartAnnotation(BaseModel):
      @model_validator(mode="after")
      def _validate_shape(self) -> "ChartAnnotation":
          """Aplica la regla por `kind` de §2. Raises ValueError."""

  class StructuredChartConfig(BaseModel):                      # verified: outputs.py:372
      @model_validator(mode="after")
      def _validate_chart_constraints(self) -> "StructuredChartConfig":   # verified: outputs.py:636
          """Conserva la regla de `mapName` y añade boxplot <=> box, y == [box.median], y
          band.series / annotation.series dentro de `y`. No valida columnas contra datos."""
  ```

### Module 2: Schema de wire

- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` (sin cambios de código)
- **Responsibility**: comprobar con un test que `CHART_SCHEMA` expone `bands`, `annotations`, `box` y `boxplot`, y que
  `$defs` lleva `xEnd` en camelCase.
- **Depends on**: M1.
- **Interface Skeleton**: ninguno; reutiliza `derive_schema(StructuredChartConfig, binding_fields=("data",), ...)` —
  verified: `chart.py:27`.

### Module 3: Gate, instrucciones y lowering

- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py`,
  `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py`
- **Responsibility**: declarar el gate `analytic-charts` (no entra en `ENABLED_FEATURES`); mientras esté cerrado,
  `offered_schema("Chart", ...)` quita `bands`, `annotations`, `box`, el valor `boxplot` de `type` y los `$defs`
  `ChartBand`, `ChartAnnotation`, `ChartBox`. Documentar el vocabulario en `CHART_INSTRUCTIONS` dentro de un segmento
  `⟦analytic-charts|…⟧`, indicando que `annotations` es solo de origen TOOL. Añadir a `lower()` un `Text` por banda
  ("IC 95%: lo_95 – hi_95"), uno por anotación ("anomaly @ 2026-10-14: 412") y uno para la caja.
- **Depends on**: M1.
- **Interface Skeleton**:
  ```python
  # modifies catalog/parrot/_interactions.py
  #: Bandas, anotaciones y boxplot de Chart (cerrado hasta que navigator-svelte los dibuje).
  ANALYTIC_CHARTS: Final[str] = "analytic-charts"
  _ANALYTIC_CHART_PROPS: Final[tuple[str, ...]] = ("bands", "annotations", "box")
  _ANALYTIC_CHART_DEFS: Final[tuple[str, ...]] = ("ChartBand", "ChartAnnotation", "ChartBox")

  def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]:   # verified: _interactions.py:517
      """... además, con `analytic-charts` cerrado, oculta las props, el enum y los $defs de arriba."""
  ```

### Module 4: Validación de ejes linked

- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/builders.py`
- **Responsibility**: en la rama `Chart` de `_validate_axes`, validar como numéricas las columnas de
  `bands[*].lower/upper` y de `box`.
- **Depends on**: M1.
- **Interface Skeleton**: sin símbolos nuevos; usa `validate_column(prop, column, numeric=True)` — verified:
  `builders.py:634`.

### Module 5: Capacidades de renderer

- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/renderers/__init__.py`
- **Responsibility**: declarar qué capacidades de `Chart` dibuja cada renderer y calcular las que faltan.
- **Depends on**: nada.
- **Interface Skeleton**:
  ```python
  ChartFeature = Literal["bands", "annotations", "seriesStyles", "boxplot"]

  class RendererCapabilities(BaseModel):                       # verified: renderers/__init__.py:51
      supported_chart_features: set[ChartFeature] = Field(default_factory=set)

  def missing_chart_features(props: Mapping[str, Any],
                             capabilities: RendererCapabilities) -> list[ChartFeature]:
      """Capacidades que el Chart usa (prop presente y no vacía, o type == "boxplot") y el
      renderer no declara, en orden estable."""
  ```

### Module 6: EChartsRenderer

- **Path**: `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/echarts.py`
- **Responsibility**: dibujar las cuatro capacidades y declararlas en `supported_chart_features`.
- **Depends on**: M1, M5.
- **Interface Skeleton**:
  ```python
  class EChartsRenderer(AbstractA2UIRenderer):                 # verified: echarts.py:107
      def _band_series(self, band: dict[str, Any], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
          """Dos series apiladas auxiliares (base transparente + ancho relleno), fuera de leyenda;
          el tooltip lee `lower` y `upper` de las filas. Los nulos no se rellenan."""
      def _apply_annotations(self, series: list[dict[str, Any]], annotations: list[dict[str, Any]]) -> None:
          """point -> markPoint, line -> markLine, range -> markArea sobre la serie ancla
          (`series` de la anotación, o la primera)."""
      def _apply_series_styles(self, series: list[dict[str, Any]], styles: dict[str, Any]) -> None:
          """`lineStyle.type` por nombre de serie, desde `seriesStyles[col].line`."""
      def _boxplot_series(self, box: dict[str, Any], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
          """Una serie `boxplot` con [min, q1, median, q3, max] por fila."""
  ```

### Module 7: Degradación en renderers estáticos

- **Path**: `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/ssr_html.py`,
  `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/interactive_html.py`
- **Responsibility**: en la rama `Chart` de cada renderer, añadir un `degradation_record` por capacidad que falte, con
  `reason = "<surface> does not draw chart feature '<feature>'"`. `pdf` hereda los registros de `ssr_html` (verified:
  `a2ui_renderers/pdf.py:170`) y no cambia.
- **Depends on**: M5.
- **Interface Skeleton**: sin símbolos nuevos; llama a `missing_chart_features` (M5) y a `degradation_record` —
  verified: `renderers/degrade.py:46`.

### Module 8: Selector y validación

- **Path**: `packages/ai-parrot-tools/src/parrot_tools/analysis/viz/select.py`
- **Responsibility**: `ChartError`, `FrameProfile`, `select_chart`, `validate_chart_data`. Funciones puras: sin reloj,
  uuid, red ni LLM.
- **Depends on**: M1.
- **Interface Skeleton**:
  ```python
  class ChartError(Exception):
      """Error accionable del VizToolkit."""
      def __init__(self, code: str, message: str, suggestions: list[str] | None = None) -> None: ...

  class FrameProfile(BaseModel):
      n_rows: int
      n_categories: int
      has_negative: bool

  def select_chart(hint: ChartHint, profile: FrameProfile) -> StructuredChartConfig:
      """Aplica la tabla de selección de §2. Misma entrada, misma config.
      Raises ChartError("too_many_categories")."""

  def validate_chart_data(cfg: StructuredChartConfig, frame: "pd.DataFrame", *,
                          row_limit: int = DEFAULT_ROW_LIMIT) -> None:   # DEFAULT_ROW_LIMIT verified: adapters/structured.py:77
      """Aplica V1–V11 en orden y lanza ChartError con el código de la primera que falla;
      `unknown_column` lleva en `suggestions` las columnas parecidas."""
  ```

### Module 9: VizToolkit

- **Path**: `packages/ai-parrot-tools/src/parrot_tools/analysis/viz/toolkit.py`
- **Responsibility**: resolver el dataset, aplicar el `transform` si viene, perfilar el frame, llamar a
  `select_chart` y `validate_chart_data` y construir la surface con `chart_to_surface`. El trabajo de pandas corre en
  `asyncio.to_thread`.
- **Depends on**: M1, M8, M10.
- **Interface Skeleton**:
  ```python
  class VizToolkit(AbstractToolkit):                           # verified: parrot/tools/toolkit.py:232
      """Gráficos A2UI deterministas a partir de datasets del catálogo."""

      def __init__(self, dataset_manager: DatasetManager, **kwargs: Any) -> None:
          """dataset_manager: catálogo del agente; única vía a los datos."""

      async def build_chart(self, source: str, intent: ChartIntent | Literal["auto"] = "auto",
                            x: str | None = None, y: list[str] | None = None, title: str | None = None,
                            transform: TransformSpec | None = None) -> dict[str, Any]:
          """Construye un Chart A2UI de origen TOOL a partir de un dataset por nombre.

          Valida la config contra las filas antes de construir (V1–V11) y nunca trunca: más de
          1000 filas devuelve `too_many_rows`. Errores: ChartError con `unknown_dataset`,
          `missing_hint`, `unsupported_transform`, `transform_error` o un código de V1–V11.
          """
  ```

### Module 10: Hint en DatasetEntry

- **Path**: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
- **Responsibility**: dar al hint un atributo propio en la entrada del catálogo, separado de `metadata`, y una vía de
  registro.
- **Depends on**: M1.
- **Interface Skeleton**:
  ```python
  class DatasetEntry:                                          # verified: tool.py:231
      def __init__(self, name: str, ..., protected: bool = False,          # verified: tool.py:264
                   chart_hint: Optional[ChartHint] = None) -> None:
          """chart_hint: declaración del tool que produjo la tabla; None en datasets sin hint."""

  class DatasetManager(AbstractToolkit):                       # verified: tool.py:693
      def add_dataframe(self, name: str, df: pd.DataFrame, ...,            # verified: tool.py:1395
                        usage_guidance: Optional[Dict[str, List[str]]] = None,
                        chart_hint: Optional[ChartHint] = None) -> str:
          """Propaga chart_hint a la DatasetEntry creada."""
  ```
  `chart_hint` no se expone al LLM: `add_dataframe` no es un tool del LLM con ese parámetro en su schema. Si el
  generador de tools lo expone, el task lo excluye del schema y lo anota en su Completion Note.

### Module 11: Anotaciones vetadas en origen LLM

- **Path**: `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py`,
  `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py`
- **Responsibility**: `validate_envelope(origin=LLM)` rechaza un `Chart` con `annotations`, igual que rechaza filas
  inline. Las surfaces de origen TOOL no cambian. Vale con el gate abierto o cerrado.
- **Depends on**: M1.
- **Interface Skeleton**:
  ```python
  # catalog/base.py — junto a INLINE_DATA_NOT_ALLOWED_FOR_LLM (verified: base.py:85), exportado en __all__
  ANNOTATIONS_NOT_ALLOWED_FOR_LLM = "ANNOTATIONS_NOT_ALLOWED_FOR_LLM"

  # catalog/__init__.py — dentro del bloque de origen LLM (verified: __init__.py:1226)
  # si comp.component == "Chart" y extra.get("annotations"): issue con ese código y path=comp.id
  ```

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_new_fields_default_none_and_omitted` | M1 | Una config sin campos nuevos serializa igual que antes |
| `test_annotation_shape_by_kind` | M1 | `point` sin `y`, `line` con `x` e `y`, `range` sin `xEnd` fallan |
| `test_boxplot_requires_box_and_median_y` | M1 | `boxplot` sin `box`, `box` sin `boxplot`, `y != [median]` fallan |
| `test_band_and_annotation_series_in_y` | M1 | `series` ajena a `y` falla |
| `test_chart_schema_has_new_fields` | M2 | `CHART_SCHEMA` contiene `bands`, `annotations`, `box`, `boxplot` y `$defs` con `xEnd` |
| `test_analytic_charts_gate_closed_hides_vocabulary` | M3 | `offered_schema("Chart")` no lleva las props, el enum ni los `$defs`; las instrucciones no los nombran |
| `test_analytic_charts_gate_open_offers_vocabulary` | M3 | Con el gate abierto (monkeypatch) aparecen los tres |
| `test_lower_emits_band_annotation_box_text` | M3 | El árbol lowered lleva los roles `band`, `annotation`, `box` y valida contra `agent_to_renderer.json` |
| `test_validate_axes_band_and_box_columns` | M4 | Columna de banda inexistente o no numérica lanza `ValueError` |
| `test_missing_chart_features` | M5 | Devuelve solo las capacidades usadas y no declaradas |
| `test_echarts_band_series` | M6 | Dos series auxiliares apiladas, fuera de leyenda |
| `test_echarts_annotations_marks` | M6 | `point`/`line`/`range` producen `markPoint`/`markLine`/`markArea` en la serie ancla |
| `test_echarts_series_styles` | M6 | `{"yhat": {"line": "dashed"}}` produce `lineStyle.type == "dashed"` en esa serie |
| `test_echarts_boxplot_series` | M6 | Serie `boxplot` con los cinco valores por fila |
| `test_echarts_option_unchanged_without_new_props` | M6 | Un Chart sin props nuevas produce la misma opción que antes |
| `test_static_renderers_record_missing_features` | M7 | `ssr_html` e `interactive_html` dibujan el resto y añaden un registro por capacidad a `metadata["degraded"]` |
| `test_select_chart_table` | M8 | Un caso parametrizado por fila de la tabla de selección |
| `test_select_chart_is_pure` | M8 | Dos llamadas con la misma entrada dan configs idénticas |
| `test_select_chart_axes_from_units` | M8 | Dos unidades dan `seriesAxes` right en la segunda; misma unidad, un solo eje |
| `test_validate_chart_data_rules` | M8 | Un caso por regla V1–V11 que demuestra que dispara, con su código |
| `test_build_chart_unknown_dataset` | M9 | Nombre inexistente devuelve `unknown_dataset` con sugerencias |
| `test_build_chart_missing_hint` | M9 | Sin hint ni argumentos explícitos devuelve `missing_hint` |
| `test_build_chart_signature_has_no_literal_props` | M9 | La firma del tool no acepta `bands`, `annotations` ni `box` |
| `test_build_chart_idempotent_surface_id` | M9 | Mismo frame y config producen el mismo envelope |
| `test_build_chart_rejects_over_row_limit` | M9 | 1001 filas devuelven `too_many_rows` en lugar de truncar |
| `test_build_chart_transform_applies_ops` | M9 | `group_by` produce el frame agregado y exige `intent`, `x`, `y` |
| `test_build_chart_rejects_ref_python_join_union` | M9 | Cada forma no admitida devuelve `unsupported_transform` |
| `test_dataset_entry_chart_hint_roundtrip` | M10 | `add_dataframe(chart_hint=...)` deja el hint en `entry.chart_hint` y no toca `metadata` |
| `test_llm_origin_rejects_chart_annotations` | M11 | Un Chart con `annotations` y `origin=LLM` produce `ANNOTATIONS_NOT_ALLOWED_FOR_LLM` |
| `test_tool_origin_allows_chart_annotations` | M11 | El mismo envelope con `origin=TOOL` valida |

### Integration Tests

| Test | Description |
|---|---|
| `test_forecast_frame_to_rendered_echarts` | DataFrame de pronóstico + hint → `add_dataframe` → `build_chart` → `EChartsRenderer.render`; la opción contiene banda, serie discontinua y `markLine` |

El artefacto exportado ya lo vigila un test existente (`catalog/test_coverage_parity_gate.py:128` compara
`render_artifact()` con `parrot_catalog.json` y `version.lock`); con el gate cerrado debe seguir pasando sin regenerar.

### Validation Contract

tests:
- packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py
- packages/ai-parrot/tests/outputs/a2ui/test_components_chart_datatable_map.py
- packages/ai-parrot/tests/outputs/a2ui/test_builders.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py
- packages/ai-parrot/tests/outputs/a2ui/conformance/test_all_emitters.py
- packages/ai-parrot/tests/outputs/a2ui/catalog/test_analytic_charts.py
- packages/ai-parrot/tests/tools/dataset_manager/test_chart_hint.py
- packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_echarts_props.py
- packages/ai-parrot-visualizations/tests/outputs/a2ui_renderers/test_echarts_analytics.py
- packages/ai-parrot-tools/tests/analysis/viz/test_select.py
- packages/ai-parrot-tools/tests/analysis/viz/test_toolkit.py
markers: none

Son nuevos `test_analytic_charts.py`, `test_chart_hint.py`, `test_echarts_analytics.py`, `test_select.py` y
`test_toolkit.py`; el resto existe y recibe casos adicionales.

### Test Data / Fixtures

```python
@pytest.fixture
def forecast_frame() -> pd.DataFrame:
    """8 semanas de histórico + 4 de pronóstico: ds, y, yhat, lo_95, hi_95."""

@pytest.fixture
def forecast_hint() -> ChartHint:
    return ChartHint(intent="forecast", x="ds", y=["y", "yhat"], x_is_time=True,
                     series_styles={"yhat": ChartSeriesStyle(line="dashed")},
                     bands=[ChartBand(lower="lo_95", upper="hi_95", series="yhat", level=95)])

@pytest.fixture
def five_number_frame() -> pd.DataFrame:
    """Una fila por grupo: group, min, q1, median, q3, max."""
```

Sin superficie E2E: se omite la subsección de escenarios y la clave `e2e` del frontmatter.

---

## 5. Acceptance Criteria

- [ ] Pasan todos los tests del Validation Contract de §4.
- [ ] Ningún envelope existente cambia: los fixtures de `linked/contract/fixtures/envelopes/` validan y se serializan
      sin diferencias.
- [ ] `CHART_SCHEMA` expone `bands`, `annotations`, `box` y `boxplot` sin editar el schema a mano.
- [ ] Con el gate `analytic-charts` cerrado, `python -m parrot.outputs.a2ui.catalog.export --check
      packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/spec/parrot_catalog.json` no detecta deriva.
- [ ] La forma lowered de un `Chart` con cada capacidad nueva valida contra `agent_to_renderer.json`.
- [ ] `select_chart` y `build_chart` son deterministas: misma entrada, mismo envelope.
- [ ] Cada regla V1–V11 tiene un test que demuestra que dispara con su código de error.
- [ ] Un renderer Python sin una capacidad dibuja el resto y deja un registro en `metadata["degraded"]`; no lanza
      excepción.
- [ ] Un `Chart` con `annotations` de origen LLM se rechaza con `ANNOTATIONS_NOT_ALLOWED_FOR_LLM`.
- [ ] `parrot_tools.analysis.viz` no importa `altair`, `vega`, `plotly` ni construye opciones ECharts.
- [ ] `seriesStyles` conserva su forma `dict[str, ChartSeriesStyle]`.
- [ ] Documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies
      (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor.** Verificado contra `26a12cbde2`. Rutas relativas a
> `packages/ai-parrot/src/` salvo indicación.

### Verified Imports

```python
from parrot.models.outputs import StructuredChartConfig, ChartSeriesStyle   # parrot/models/outputs.py:372, :364
from parrot.outputs.a2ui.adapters.structured import (
    chart_to_surface,                                            # adapters/structured.py:176
    DEFAULT_ROW_LIMIT,                                           # adapters/structured.py:77  (1000)
    ROWS_PATH,                                                   # adapters/structured.py:67  ("/rows")
)
from parrot.outputs.a2ui.catalog.parrot._derive import derive_schema        # _derive.py:88
from parrot.outputs.a2ui.catalog.base import ProducerOrigin, BasicNode      # usados en structured.py:47, chart.py:22
from parrot.outputs.a2ui.renderers import RendererCapabilities              # renderers/__init__.py:51
from parrot.outputs.a2ui.renderers.degrade import degradation_record        # renderers/degrade.py:46
from parrot.outputs.a2ui.linked.dsl import apply_transform, frame_to_records, TransformError   # dsl.py:144, :97, :34
from parrot.outputs.a2ui.linked.models import TransformSpec                 # linked/models.py:192
from parrot.tools.toolkit import AbstractToolkit                            # parrot/tools/toolkit.py:232
from parrot.tools.dataset_manager.tool import DatasetManager, DatasetEntry  # tool.py:693, :231
```

### Existing Class Signatures

```python
# parrot/models/outputs.py
ChartType = Literal["bar", "horizontalBar", "line", "area", "scatter", "pie", "donut", "radar",
                    "map", "gauge", "funnel", "waterfall", "heatmap", "treemap"]   # line 304
SeriesMark = Literal["bar", "line", "area"]                                        # line 333
SeriesAxis = Literal["left", "right"]                                              # line 334

class ChartSeriesStyle(BaseModel):                                                 # line 364
    model_config = ConfigDict(populate_by_name=True, extra="forbid")
    line: Literal["solid", "dashed", "dotted"] = "solid"                           # line 369

class StructuredChartConfig(BaseModel):                                            # line 372
    model_config = ConfigDict(populate_by_name=True)                               # line 405
    type: ChartType                                                                # line 407
    x: str
    y: List[str]
    trendline: Optional[bool]                                                      # line 411
    split_series: Optional[bool]                                                   # alias splitSeries, line 412
    x_axis_mode: Optional[XAxisMode]                                               # alias xAxisMode, line 422
    series_types: Optional[List[Optional[SeriesMark]]]                             # alias seriesTypes, line 427
    series_axes: Optional[List[Optional[SeriesAxis]]]                              # alias seriesAxes, line 447
    data: List[dict]                                                               # line 509 (input-only)
    series_styles: Optional[dict[str, ChartSeriesStyle]]                           # alias seriesStyles, line 569
    legend_values: Optional[Literal["value", "pct", "value-pct"]]                  # line 592 (último campo)
    def _validate_chart_constraints(self) -> "StructuredChartConfig":              # line 636 (solo mapName)

# parrot/outputs/a2ui/adapters/structured.py
def chart_to_surface(cfg: StructuredChartConfig, rows: list[dict[str, Any]], *,
                     surface_id: str, row_limit: int = DEFAULT_ROW_LIMIT) -> CreateSurface:   # line 176
    # line 201: data_model = {"rows": list(rows[:row_limit])}  -> trunca sin avisar

# parrot/outputs/a2ui/catalog/parrot/chart.py
CHART_SCHEMA: dict[str, Any] = derive_schema(StructuredChartConfig, binding_fields=("data",), ...)   # line 27
CHART_INSTRUCTIONS = (...)                                                         # line 39
class ChartComponent:                                                              # line 87
    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree:   # line 93

# parrot/outputs/a2ui/catalog/parrot/_interactions.py
ENABLED_FEATURES: frozenset[str] = frozenset({...})                                # line 42
REPORT_PARITY: Final[str] = "report-parity"                                        # line 108
def _gate_open(feature: str) -> bool:                                              # line 143
def _drop_enum_values(prop: Any, values: tuple[str, ...]) -> None:                 # line 505
def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]:      # line 517
def render_instructions(text: str) -> str:                                         # line 628  (segmentos ⟦feature|texto⟧)

# parrot/outputs/a2ui/builders.py
def _validate_axes(component: dict[str, Any], keys: Collection[str], frames: Mapping[str, Any]) -> None:   # line 611
    def validate_column(prop: str, column: Any, *, numeric: bool = False) -> None:   # line 634

# parrot/outputs/a2ui/renderers/__init__.py
class RendererCapabilities(BaseModel):                                             # line 51
    supported_components: set[str] = Field(default_factory=set)                    # line 75

# parrot/outputs/a2ui/renderers/degrade.py
def degradation_record(node: BasicNode, reason: str) -> dict[str, Any]:            # line 46

# parrot/outputs/a2ui/catalog/base.py
INLINE_DATA_NOT_ALLOWED_FOR_LLM = "INLINE_DATA_NOT_ALLOWED_FOR_LLM"                # line 85

# parrot/outputs/a2ui/catalog/__init__.py
_STRUCTURED_INLINE_DATA_COMPONENTS = frozenset({"Chart", "DataTable", "Map"})      # line 116
def validate_envelope(envelope, *, origin: ProducerOrigin = ProducerOrigin.TOOL, ...,
                      props_mode: Literal["report", "raise"] = "report", ...) -> None:   # line 1024
    # if origin is ProducerOrigin.LLM and comp.component in _STRUCTURED_INLINE_DATA_COMPONENTS:   # line 1226

# parrot/outputs/a2ui/catalog/export.py
def render_artifact(catalog_id: str = DEFAULT_CATALOG_ID) -> tuple[str, str]:      # line 381

# parrot/outputs/a2ui/linked/models.py
class TransformSpec(BaseModel):                                                    # line 192 — exactamente uno de:
    ops: list[TransformOp] | None = None                                           # line 196
    ref: TransformRef | None = None                                                # line 197
    python: PythonTransform | None                                                 # line 198
class Join(BaseModel): op: Literal["join"]                                         # line 159
class Union_(BaseModel): op: Literal["union"]                                      # line 167

# parrot/outputs/a2ui/linked/dsl.py
class TransformError(Exception):                                                   # line 34  (source_key, op_index)
def frame_to_records(...)                                                          # line 97
def apply_transform(frame: "pd.DataFrame", spec: TransformSpec | None, *,
                    frames: Mapping[str, "pd.DataFrame"]) -> "pd.DataFrame":       # line 144

# parrot/tools/dataset_manager/tool.py
class DatasetEntry:                                                                # line 231
    def __init__(self, name: str, description=None, source=None, metadata=None, is_active=True,
                 auto_detect_types=True, cache_ttl=3600, no_cache=False, df=None, query_slug=None,
                 computed_columns=None, usage_guidance=None, protected: bool = False) -> None:   # line 246
    async def materialize(self, force: bool = False, **params) -> pd.DataFrame:    # line 438
class DatasetManager(AbstractToolkit):                                             # line 693
    def add_dataframe(self, name: str, df: pd.DataFrame, description=None, metadata=None, is_active=True,
                      computed_columns=None, usage_guidance=None) -> str:          # line 1395
    def get_dataset_entry(self, name: str) -> Optional[DatasetEntry]:              # line 2805

# parrot/metrics/models.py
class MetricDefinition(BaseModel):                                                 # line 179
    unit: str | None = None                                                        # line 190

# packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/echarts.py
_SERIES_TYPE = {...}                                                               # line 76
_ROW_NATIVE_TYPES = frozenset({"gauge", "funnel", "treemap", "heatmap", "waterfall", "radar"})   # line 93
# RendererCapabilities(..., supported_components={"Chart", "Graph"})               # line 98-105
class EChartsRenderer(AbstractA2UIRenderer):                                       # line 107
    def _build_option(self, props: dict[str, Any]) -> dict[str, Any]:              # line 192
    # bucle de series: lines 275-300; lee seriesTypes/seriesAxes (270-273), no seriesStyles

# packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/ssr_html.py
_UNSUPPORTED_CHART_TYPES = frozenset({...})                                        # line 93
#   if comp.component == "Chart":  -> degradations.append(degradation_record(...))   # line 341-350

# packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/interactive_html.py
_UNSUPPORTED_CHART_TYPES = frozenset({...})                                        # line 236
    def _render_chart(self, props: dict[str, Any], degradations: list[dict[str, Any]]) -> str:   # line 1421

# packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py
#   return {"a2ui_envelope": envelope.model_dump(mode="json", by_alias=True, exclude_none=True),
#           "artifacts": artifacts}                                                # line 481-484
    def _build_linked_source(self, spec, detail: SlugDetail, *, key: str) -> LinkedDataSource:   # line 714 (privado)
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `VizToolkit.build_chart` | `chart_to_surface()` | llamada | `adapters/structured.py:176` |
| `VizToolkit.build_chart` | `DatasetManager.get_dataset_entry()` + `DatasetEntry.materialize()` | llamada | `tool.py:2805`, `tool.py:438` |
| `VizToolkit.build_chart` | `apply_transform(frame, spec, frames={})` | llamada | `linked/dsl.py:144` |
| Campos nuevos de la config | `CHART_SCHEMA` | `derive_schema` | `catalog/parrot/chart.py:27` |
| Gate `analytic-charts` | `offered_schema` | bloque nuevo junto al de `REPORT_PARITY` | `_interactions.py:592` |
| `supported_chart_features` | `EChartsRenderer` | `register_a2ui_renderer(..., RendererCapabilities(...))` | `echarts.py:96` |
| `ChartHint` | `DatasetEntry.chart_hint` | parámetro de `add_dataframe` | `tool.py:1395` |

### Does NOT Exist (Anti-Hallucination)

- ~~`StructuredChartConfig.bands` / `.annotations` / `.box`~~ — los crea M1.
- ~~`seriesStyles` como lista paralela a `y`~~ — es `dict[str, ChartSeriesStyle]`; no existe `SeriesStyle` como alias.
- ~~`ChartType` `"boxplot"` o `"histogram"`~~ — `boxplot` lo crea M1; `histogram` no se crea.
- ~~`ChartBand`, `ChartAnnotation`, `ChartBox`, `ChartHint`, `ChartIntent`~~ — los crea M1.
- ~~`RendererCapabilities.supported_chart_features` / `missing_chart_features`~~ — los crea M5.
- ~~`ANALYTIC_CHARTS` / gate `"analytic-charts"`~~ — lo crea M3; no se añade a `ENABLED_FEATURES`.
- ~~`parrot_tools.analysis`~~ — el paquete no existe; lo crean M8 y M9.
- ~~`VizToolkit`, `select_chart`, `validate_chart_data`, `ChartError`, `FrameProfile`~~ — los crean M8 y M9.
- ~~`DatasetEntry.chart_hint` / `add_dataframe(..., chart_hint=...)`~~ — los crea M10.
- ~~`ANNOTATIONS_NOT_ALLOWED_FOR_LLM`~~ — lo crea M11.
- ~~`markLine` / `markPoint` / `markArea` / serie `boxplot` / lectura de `seriesStyles` en `echarts.py`~~ — ninguna
  ocurrencia.
- ~~`LinkedDataSource(kind="sql")`~~ — `kind` solo admite `"query_slug"`; esta spec no construye fuentes linked.
- ~~`build_chart(..., series_types=...)` en `a2ui/builders.py`~~ — ese builder (`builders.py:140`) no acepta props
  ricas; usar `chart_to_surface`.
- ~~`FrameResolver`, `ResolvedFrame`, `ChartResult`, `DatasetManagerResolver`~~ — figuraban en el borrador; no se
  crean. `VizToolkit` recibe el `DatasetManager` y devuelve un dict.
- ~~`ArtifactRef`, `Provenance`~~ — no existen y esta spec no depende de ellos. `ToolResult`
  (`parrot/tools/abstract.py`) y `ArtifactStore` (`parrot/interfaces/artifact_store.py`) sí existen y no se usan aquí.

### Edit Sites (Blueprint Anchors)

Verified against: `26a12cbde2`.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | `    "treemap",` | `outputs.py:318` | 1 |
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | `class StructuredChartConfig(BaseModel):` | `outputs.py:372` | 1 |
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | `    legend_values: Optional[Literal["value", "pct", "value-pct"]] = Field(` | `outputs.py:592` | 1 |
| `packages/ai-parrot/src/parrot/models/outputs.py` | MODIFY | `    def _validate_chart_constraints(self) -> "StructuredChartConfig":` | `outputs.py:636` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | `REPORT_PARITY: Final[str] = "report-parity"` | `_interactions.py:108` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/_interactions.py` | MODIFY | `    if component == "Chart" and not _gate_open(REPORT_PARITY):` | `_interactions.py:592` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | MODIFY | `CHART_INSTRUCTIONS = (` | `chart.py:39` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/parrot/chart.py` | MODIFY | `        if props.get("trendline"):` | `chart.py:131` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/builders.py` | MODIFY | `                validate_column("y", column, numeric=True)` | `builders.py:650` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/renderers/__init__.py` | MODIFY | `    supported_components: set[str] = Field(default_factory=set)` | `__init__.py:75` | 1 |
| `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/echarts.py` | MODIFY | `        supported_components={"Chart", "Graph"},` | `echarts.py:104` | 1 |
| `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/echarts.py` | MODIFY | `    def _build_option(self, props: dict[str, Any]) -> dict[str, Any]:` | `echarts.py:192` | 1 |
| `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/ssr_html.py` | MODIFY | `            if comp.component == "Chart":` | `ssr_html.py:341` | 1 |
| `packages/ai-parrot-visualizations/src/parrot/outputs/a2ui_renderers/interactive_html.py` | MODIFY | `        original_type = props.get("type", "bar")` | `interactive_html.py:1440` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `        protected: bool = False,` | `tool.py:264` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `    def add_dataframe(` | `tool.py:1395` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py` | MODIFY | `INLINE_DATA_NOT_ALLOWED_FOR_LLM = "INLINE_DATA_NOT_ALLOWED_FOR_LLM"` | `base.py:85` | 1 |
| `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py` | MODIFY | `        if origin is ProducerOrigin.LLM and comp.component in _STRUCTURED_INLINE_DATA_COMPONENTS:` | `__init__.py:1226` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/analysis/__init__.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/analysis/viz/__init__.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/analysis/viz/select.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/analysis/viz/toolkit.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Vocabulario tipado con `Literal`, como `SeriesMark`: el JSON Schema derivado rechaza `"Dashed"` en lugar de
  degradarlo en silencio.
- Modelos anidados con `extra="forbid"` y alias camelCase explícitos, como `ChartSeriesStyle` y `ToneThresholds`.
- Gate de catálogo con el patrón de `REPORT_PARITY`: constante, bloque en `offered_schema`, segmento `⟦gate|…⟧` en las
  instrucciones.
- Selector y validador son funciones puras: sin reloj, uuid, red ni LLM.
- Regla de import en un solo sentido: `parrot.outputs.a2ui` no importa `parrot_tools`; `parrot_tools.analysis.viz` sí
  importa el core.
- Resultado del tool con la forma `{"a2ui_envelope", "artifacts"}` de `qs_build_linked_surface`.
- Trabajo de pandas dentro de `build_chart` vía `asyncio.to_thread`.

### Known Risks / Gotchas

- **Alias en modelos anidados.** `derive_schema` solo convierte a camelCase las propiedades de primer nivel; los
  `$defs` se copian tal cual. `ChartAnnotation.x_end` necesita `alias="xEnd"` explícito.
- **Truncado silencioso.** `chart_to_surface` hace `rows[:row_limit]` sin avisar (`structured.py:201`). V10 se ejecuta
  antes de llamarlo.
- **Aviso con el gate cerrado.** Cada surface del `VizToolkit` con props nuevas registra un `UNKNOWN_PROP` soft en el
  log de `validate_envelope`. Las props se conservan. El aviso desaparece al abrir el gate.
- **`props_mode="raise"`.** Con el gate cerrado, un llamante que valide en modo `raise` rechaza las props nuevas. El
  `VizToolkit` usa `chart_to_surface`, que valida en modo `report`.
- **Validadores de modelo nuevos.** `boxplot` ⇔ `box` se ejecuta para todos los productores de `Chart`. Ningún
  productor actual emite `boxplot` ni `box`, así que no cambia envelopes existentes; lo cubre
  `test_new_fields_default_none_and_omitted`.
- **Banda en ECharts.** Las dos series auxiliares apiladas dibujan `upper - lower`; esa resta es geometría, no una
  cifra mostrada. El tooltip lee `lower` y `upper` de las filas.
- **Anotaciones con literales.** Son el único punto donde un número viaja fuera de las filas. V6 y V7 lo atan a los
  datos en el `VizToolkit`; M11 las rechaza en envelopes de origen LLM.
- **Nulos en series de pronóstico.** Histórico y pronóstico comparten filas con `null` en la columna que no aplica; el
  renderer no conecta ni rellena huecos.
- **Identidad del llamante.** `VizToolkit` materializa siempre por `DatasetEntry.materialize`; no abre fuentes ni
  guarda frames entre peticiones. Ver §8 Q1.
- **Frontend.** El renderer Svelte ignora las props nuevas hasta su spec compañera; por eso el gate nace cerrado.

### External Dependencies

Ninguna nueva. `pandas` ya es dependencia de `ai-parrot-tools`.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M8 | Error `too_many_rows` en lugar de downsampling | 1000 filas por gráfico | Las series diarias de varios años sean un caso habitual |
| M1 | Anotaciones como lista literal, máximo 50 | Suficiente para anomalías y changepoints de una serie | Haga falta refrescarlas en surfaces linked |
| M6 | Boxplot sin outliers individuales | Solo bigotes min/max | Un tool devuelva outliers por referencia |
| M9 | Solo entrega snapshot | Las surfaces del toolkit no se refrescan | `_build_linked_source` sea reutilizable fuera de `QuerySourceToolkit` |

---

## Decisions

```yaml
schema_version: 1
document_id: chart-analytic-vocabulary
entries:
  - id: chart-wire-is-semantic
    statement: El componente Chart describe semántica (columnas, bandas, anotaciones) y nunca transporta specs de una librería de gráficos.
    relation: forbids
    about: [outputs]
    targets: ["sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig"]
    contradicts: []
    supersedes: []
    rationale: Las surfaces A2UI se interpretan según el renderer.
    rejected_alternatives: ["Emitir Vega-Lite vía Altair", "Pasar opciones ECharts en extensions"]
  - id: analyst-charts-carry-producer-numbers
    statement: En surfaces construidas por un tool analítico toda cifra visible procede de las filas del dataset; el renderer no calcula valores mostrados.
    relation: requires
    about: [outputs, tools]
    targets: ["sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig"]
    contradicts: []
    supersedes: []
    rationale: Permite verificar el texto del analista contra los datos.
    rejected_alternatives: ["Usar trendline del renderer"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:0caface869c520eaad6c483d63077c8c15a6eb712bd7dde8bc7795033dcb81c2 evaluation_digest=sha256:6c4a4539598946dea25d4ea6b62cc31ce004e1cc8c061c3e3f8792825453126a rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:chart-analytic-vocabulary#chart-wire-is-semantic@1; scope: sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig; message: sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig impacts 11 dependent(s): sym:packages/ai-parrot/tests/integration/test_structured_artifact_envelope_e2e.py#test_e2e_chart_definition_excludes_data, sym:packages/ai-parrot/tests/integration/test_structured_artifact_envelope_e2e.py#test_e2e_chart_envelope_end_to_end, sym:packages/ai-parrot/tests/integration/test_structured_artifact_envelope_e2e.py#test_storage_models_table_and_from_structured_config, sym:packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py#test_fields_by_alias_and_name, sym:packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py#test_chart_aliases_and_limits, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_invalid_chart_type_rejected, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_invalid_layout_rejected, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_layout_defaults_to_none, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_layout_field_validates, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_new_chart_types_validate, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_previously_supported_types_still_validate
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:chart-analytic-vocabulary#analyst-charts-carry-producer-numbers@1; scope: sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig; message: sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig impacts 11 dependent(s): sym:packages/ai-parrot/tests/integration/test_structured_artifact_envelope_e2e.py#test_e2e_chart_definition_excludes_data, sym:packages/ai-parrot/tests/integration/test_structured_artifact_envelope_e2e.py#test_e2e_chart_envelope_end_to_end, sym:packages/ai-parrot/tests/integration/test_structured_artifact_envelope_e2e.py#test_storage_models_table_and_from_structured_config, sym:packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py#test_fields_by_alias_and_name, sym:packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py#test_chart_aliases_and_limits, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_invalid_chart_type_rejected, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_invalid_layout_rejected, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_layout_defaults_to_none, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_layout_field_validates, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_new_chart_types_validate, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_previously_supported_types_still_validate
- `potential-conflict` [advisory]; waived_by: not recorded; participants: adr:spec:chart-analytic-vocabulary#analyst-charts-carry-producer-numbers@1, adr:spec:chart-analytic-vocabulary#chart-wire-is-semantic@1; scope: sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig; message: adr:spec:chart-analytic-vocabulary#analyst-charts-carry-producer-numbers (requires) and adr:spec:chart-analytic-vocabulary#chart-wire-is-semantic (forbids) govern overlapping scope

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: chart, data-analyst, viz-toolkit
- Targets resolved: 1/1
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
    "targets_resolved": 1,
    "targets_total": 1,
    "unmapped_tags": [
      "chart",
      "data-analyst",
      "viz-toolkit"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:6c4a4539598946dea25d4ea6b62cc31ce004e1cc8c061c3e3f8792825453126a",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:498f2037868efe1b11922d623bba845ec552022ab0bb16aef60aa4a80348fa35",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig impacts 11 dependent(s): sym:packages/ai-parrot/tests/integration/test_structured_artifact_envelope_e2e.py#test_e2e_chart_definition_excludes_data, sym:packages/ai-parrot/tests/integration/test_structured_artifact_envelope_e2e.py#test_e2e_chart_envelope_end_to_end, sym:packages/ai-parrot/tests/integration/test_structured_artifact_envelope_e2e.py#test_storage_models_table_and_from_structured_config, sym:packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py#test_fields_by_alias_and_name, sym:packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py#test_chart_aliases_and_limits, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_invalid_chart_type_rejected, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_invalid_layout_rejected, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_layout_defaults_to_none, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_layout_field_validates, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_new_chart_types_validate, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_previously_supported_types_still_validate",
      "participants": [
        {
          "decision_id": "adr:spec:chart-analytic-vocabulary#chart-wire-is-semantic",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:da6010f4ec4a3f417bbe76acd685a7626f6c8b9b2046e8fed7df285f9aeedc01",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig impacts 11 dependent(s): sym:packages/ai-parrot/tests/integration/test_structured_artifact_envelope_e2e.py#test_e2e_chart_definition_excludes_data, sym:packages/ai-parrot/tests/integration/test_structured_artifact_envelope_e2e.py#test_e2e_chart_envelope_end_to_end, sym:packages/ai-parrot/tests/integration/test_structured_artifact_envelope_e2e.py#test_storage_models_table_and_from_structured_config, sym:packages/ai-parrot/tests/outputs/a2ui/catalog/test_coverage_parity_gate.py#test_fields_by_alias_and_name, sym:packages/ai-parrot/tests/outputs/a2ui/catalog/test_system_a_props.py#test_chart_aliases_and_limits, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_invalid_chart_type_rejected, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_invalid_layout_rejected, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_layout_defaults_to_none, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_layout_field_validates, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_new_chart_types_validate, sym:packages/ai-parrot/tests/unit/models/test_structured_chart_config_types.py#test_previously_supported_types_still_validate",
      "participants": [
        {
          "decision_id": "adr:spec:chart-analytic-vocabulary#analyst-charts-carry-producer-numbers",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:774a7ea21035efccc6e074ca50660ecb1e60af6f3870a6f2701a2254562c8a08",
      "kind": "potential-conflict",
      "message": "adr:spec:chart-analytic-vocabulary#analyst-charts-carry-producer-numbers (requires) and adr:spec:chart-analytic-vocabulary#chart-wire-is-semantic (forbids) govern overlapping scope",
      "participants": [
        {
          "decision_id": "adr:spec:chart-analytic-vocabulary#analyst-charts-carry-producer-numbers",
          "revision": 1
        },
        {
          "decision_id": "adr:spec:chart-analytic-vocabulary#chart-wire-is-semantic",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/models/outputs.py#StructuredChartConfig"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:0caface869c520eaad6c483d63077c8c15a6eb712bd7dde8bc7795033dcb81c2",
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
    "structural_revision": "sha256:e3dad925a5b751cdbad1ded65aaa7b79b9912587ba786a7c95751a4a5532ceb0",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] **U1 — ¿El vocabulario va al Chart de Parrot o a viz-core?** — *Resolved in proposal*: Chart de Parrot ahora
  (`StructuredChartConfig`); el port a viz-core queda diferido.
- [x] **U3 — ¿Una feature o dos specs?** — *Resolved in proposal*: una propuesta, dos specs; Chart + VizToolkit
  primero. Esta es la spec A.
- [x] **Contrato de `LinkedDataSource` para el constructor linked (Q8 del borrador)** — *Resolved in spec*: el
  `VizToolkit` no construye surfaces linked. `_build_linked_source` (`querysource/toolkit.py:714`) valida el request
  y aplica condiciones forzadas por tenant con estado privado de `QuerySourceToolkit`; duplicarlo abriría una segunda
  vía sin esa gobernanza. Queda diferido en §1.
- [x] **Cómo dibujan `Chart` los renderers `ssr_html`, `interactive_html` y `pdf` (Q3 del borrador)** — *Resolved in
  spec*: `ssr_html` usa el resumen de texto de `ChartComponent.lower()`; `interactive_html` dibuja con Chart.js en
  `_render_chart`; `pdf` dibuja barras SVG y hereda los registros de `ssr_html`. `missing_chart_features` se llama en
  dos sitios (M7).
- [x] **Gates del catálogo: ¿el vocabulario necesita gate y subida de versión?** — *Resolved in spec*: gate
  `analytic-charts` cerrado (M3). Con él cerrado el artefacto exportado y `version.lock` no cambian.
- [x] **¿Los tipos TypeScript del frontend se regeneran (Q4 del borrador)?** — *Resolved in spec*: no en esta feature.
  Con el gate cerrado `parrot_catalog.json` no cambia, y `packages/ai-parrot-server/ui/schemas/` no contiene el schema
  de `Chart`.
- [ ] **Q1** — ¿`DatasetEntry.materialize()` llamado desde un toolkit externo respeta las copias request-scoped de RLS
  (FEAT-738), o hay que entrar por `DatasetManager.materialize` (`tool.py:4714`)? No verificado en esta spec. — *Owner:
  task de M9, antes de implementar*
- [ ] **Q2** — Con varias bandas (80% y 95%), ¿el renderer gradúa la opacidad por `level` o por orden en la lista? —
  *Owner: Jesus (criterio visual de M6); por defecto, por `level`*

---

## 9. Design Research Cross-Check

> Status: skipped (la propuesta tiene `status: review`, no `accepted`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/outputs/a2ui-analytic-charts.md` — create: vocabulario analítico de `Chart` (bandas, anotaciones, boxplot),
    gate `analytic-charts`, `ChartHint` y uso de `VizToolkit.build_chart`.
- **API modules**:
  - `parrot_tools.analysis.viz`

---

## Worktree Strategy

- **Isolation**: un worktree de feature para la spec; el engine `sdd-coder` da a cada task su sub-worktree.
- **Module dependency graph**:
  - M2, M3, M4, M10, M11 → M1 (usan los campos y modelos nuevos de `outputs.py`).
  - M6 → M1, M5 (lee las props nuevas y declara `supported_chart_features`).
  - M7 → M5 (llama a `missing_chart_features`).
  - M8 → M1 (devuelve `StructuredChartConfig`, recibe `ChartHint`).
  - M9 → M1, M8, M10 (usa el selector y `DatasetEntry.chart_hint`).
  - M5 no depende de ninguno. M2, M3, M4, M8, M10 y M11 son concurrentes entre sí una vez cerrado M1; M6 y M7 lo son
    tras M5.
- **Shared files**: `catalog/parrot/chart.py` lo tocan M2 (solo test) y M3; `_interactions.py` solo M3. Ningún otro
  archivo lo modifican dos módulos.
- **Exclusive resources**: ninguno. No hay lockfile, migración ni extensión compilada. El artefacto
  `parrot_catalog.json` no se regenera.
- **Cross-feature dependencies**: ninguna. FEAT-1019 (spec B) depende de esta.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-12 | Jesus Lara | Borrador inicial desde la propuesta FEAT-1019 y `artifacts/analysis/VizToolkit.proposa.md` |
