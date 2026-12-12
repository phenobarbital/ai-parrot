---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-tools]
tags: [data-analyst, pandas-agent, forecasting, skills, statistics]
docs:
  policy: required
  pages: [wiki/bots/data-analyst-agent.md]
  api_modules: [parrot.bots.analyst, parrot_tools.analysis]
---

# Feature Specification: DataAnalystAgent tools-first sobre PandasAgent

**Feature ID**: FEAT-1019
**Date**: 2026-12-12
**Author**: Jesus Lara
**Status**: approved
**Target version**: por definir

Spec B de la propuesta `sdd/proposals/data-analyst-agent.proposal.md`. La spec A es
`sdd/specs/chart-analytic-vocabulary.spec.md` (FEAT-1020) y debe estar fusionada antes de implementar esta.

---

## 1. Motivation & Business Requirements

### Problem Statement

Se pide un agente analista híbrido con prioridad a herramientas deterministas: el LLM elige la metodología y redacta,
y el código calcula y valida. El modo de fallo que se quiere evitar es el resultado plausible pero incorrecto que no
reporta error.

Casi todas las piezas existen, pero sin metodología ni contrato común:

- `StatisticalTestsTool` devuelve prosa. No elige el test, no comprueba supuestos, no corrige comparaciones múltiples
  ni reporta intervalo de confianza.
- `ProphetForecastTool` no tiene baseline ni validación, y devuelve al contexto del LLM todas las filas del pronóstico
  más un PNG.
- `SeasonalDetectionTool` declara su argumento `dataframe` como objeto, que un LLM no puede pasar.
- No hay detección de anomalías sobre series ni explicación de por qué cambió una métrica.
- `PandasAgent` no carga skills, y su prompt anuncia librerías (`statsmodels`, `prophet`) que el sanitizer del REPL
  rechaza.
- Ninguna cifra del texto final se comprueba contra los resultados de las tools.

### Goals

- **G1**: existe `DataAnalystAgent`, una subclase de `PandasAgent` con skills, capa de identidad de analista y el
  bundle analítico por defecto, sin editar `bots/data.py`.
- **G2**: la elección de test estadístico es una función pura; el resultado declara qué test se usó y por qué.
- **G3**: todo resultado de hipótesis lleva tamaño de efecto, intervalo de confianza y `n` por grupo en
  `ToolResult.metadata`; las comparaciones por pares se corrigen (Holm por defecto).
- **G4**: un pronóstico solo se reporta como mejor que el baseline si lo supera en validación de origen rodante; el
  baseline seasonal-naive se calcula siempre.
- **G5**: statsforecast es un segundo motor de pronóstico junto a Prophet, detrás del mismo contrato (decisión U2).
- **G6**: las tools analíticas entregan sus tablas por referencia (dataset registrado con `chart_hint`) y un resumen
  compacto; no vuelcan filas al contexto.
- **G7**: existen `detect_anomalies` sobre una serie y `explain_change` sobre una métrica registrada.
- **G8**: seis skills compuestas guían el método; el árbol de decisión vive en código y la skill lo referencia.
- **G9**: cada respuesta del analista lleva un veredicto de verificación numérica; la v1 lo registra y no bloquea
  (decisión U4).
- **G10**: los cambios en tools ya registradas son aditivos: los agentes que las usan hoy reciben la misma prosa.

### Non-Goals (explicitly out of scope)

- Editar `parrot/bots/data.py`: es un punto caliente (47 commits en 60 días); todo entra por subclase.
- `parrot.datacatalog`, `parrot.semantic` y `parrot.metrics` se consumen tal cual. `SemanticLayerToolkit` y
  `MetricsToolkit` se pasan al agente por `tools=`; el agente no los construye.
- Ampliar la allowlist del REPL: statsmodels, prophet y statsforecast corren solo dentro de tools.
- Cambiar `ProphetForecastTool`: sigue igual para los agentes que ya la usan.
- Clases nuevas de envelope: se reutiliza `ToolResult` (`parrot/tools/abstract.py`).
- Deferred: bloqueo y turno de reparación del verifier — cuando la tolerancia de emparejamiento esté calibrada con
  respuestas reales (decisión U4).
- Deferred: descomposición mix/rate en `explain_change` — cuando el registro de métricas exponga numerador y
  denominador de una métrica de ratio. La v1 da contribución aditiva por valor de dimensión.
- Deferred: TSFMs (Chronos-2, TimesFM) — cuando Prophet y statsforecast pierdan en la evaluación o haga falta
  forecasting de panel a escala.
- Deferred: reconciliación jerárquica y pronóstico de panel (varias series por llamada) — cuando un caso real pida
  "por tienda" sobre cientos de series.
- Deferred: `AnalysisPlan` como DAG tipado visible — cuando los análisis largos necesiten revisión humana.
- Deferred: QueryToolkit con SQL libre sobre DuckDB — cuando una operación no sea expresable con `sl_query_metrics`,
  el DSL de working memory o `TransformSpec`.
- Deferred: executor para `SemanticMetricSource` — cuando una métrica registrada deba definirse sobre un modelo
  semántico.
- Deferred: clases `ArtifactRef` y `Provenance`, caché por clave de procedencia — cuando haga falta replay.
- Deferred: changepoints (ruptures), inferencia causal, AutoML, bayesiano, crew multi-agente, pandera — fases
  posteriores del informe de referencia.
- Deferred: harness de benchmarks públicos (DABench, BLADE, GIFT-Eval) — cuando exista un set interno de preguntas con
  respuesta conocida.
- Deferred: grano del dataset como campo calculado — cuando una heurística fiable lo justifique; hoy lo redacta el LLM
  a partir de las claves candidatas.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:d508855932d89c9686fc012b96d1de35bf19e30853b40d12973a12e2758f1764 evaluation_digest=sha256:cd0b43611702877c99276b8ac417e12e27229b91f2ca2f87442227316b3b04b7 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

`DataAnalystAgent` es `SkillRegistryMixin` + `PandasAgent`. No introduce un loop nuevo: reutiliza el de `PandasAgent`
con su router de tools por petición, su REPL como vía de escape y su gancho de veredicto de salida. Sobrescribe tres
puntos: `_get_default_tools` (añade el bundle analítico), el `PromptBuilder` (añade la capa de identidad) y
`_guard_answer` (añade la verificación numérica).

El bundle analítico son tools de `ai-parrot-tools`, refactorizadas o nuevas:

- `StatisticalTestsTool`, ampliada en sitio con `test_type="auto"`, Welch, comparaciones por pares corregidas y cifras
  en `metadata`.
- `ForecastTool`, subclase de `ProphetForecastTool` con motores `prophet` y `statsforecast`, baseline y validación.
  Sustituye a la tool de Prophet solo dentro del analista.
- `SeasonalDetectionTool`, que pasa a aceptar el nombre de un dataset.
- `AnomalyDetectionTool`, nueva, sobre el residuo de una descomposición STL.
- `MetricsToolkit.explain_change`, método nuevo del toolkit existente.
- `VizToolkit` (FEAT-1020), para dibujar las tablas que las tools registran.

Todas resuelven sus frames con el mismo patrón que `ProphetForecastTool`: un `context_provider` que devuelve los
dataframes y alias de la petición en curso. Las que producen una tabla la registran con
`DatasetManager.add_dataframe(name, df, chart_hint=hint)` y devuelven el nombre.

La metodología (selección de test, supuestos, corrección, tamaño de efecto) son funciones puras en
`parrot_tools.analysis.methodology`. Las skills describen el procedimiento y remiten a esas tools; no repiten el árbol
de decisión.

### Component Diagram

```
DataAnalystAgent(SkillRegistryMixin, PandasAgent)
 ├─ PromptBuilder: capas de PandasAgent + ANALYST_IDENTITY_LAYER
 ├─ skills/ (6 × SKILL.md, <available_skills> + /trigger)
 ├─ _get_default_tools ──→ REPL · ToJson · DatasetManager tools            (heredados)
 │                         statistical_tests · forecast · seasonal_detection
 │                         detect_anomalies · VizToolkit                     (bundle analítico)
 │                         MetricsToolkit / SemanticLayerToolkit             (si llegan por tools=)
 └─ _guard_answer ──→ super() ──→ verify_numbers(texto, tool_calls) ──→ metadata["numeric_verification"]

Tool analítica ──context_provider──→ frames de la petición
      │  methodology.select_test / check_assumptions / adjust_pvalues
      ▼
ToolResult(result=resumen, metadata={cifras, warnings, rationale, dataset})
      └─ add_dataframe(name, df, chart_hint) ──→ DatasetManager ──→ VizToolkit.build_chart(name)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `PandasAgent` | extends | Subclase; `bots/data.py` no se edita |
| `SkillRegistryMixin` | uses | `skill_paths` apunta a las skills empaquetadas |
| `PromptBuilder` / `_build_pandas_prompt_builder` | uses | Se añade una capa de identidad |
| `PandasAgent._guard_answer` | extends | Override que llama a `super()` |
| `PandasAgent._get_default_tools` | extends | Override que llama a `super()` |
| `ToolResult` | uses | Cifras, avisos y rationale en `metadata` |
| `StatisticalTestsTool` | modifies | Aditivo |
| `ProphetForecastTool` | extends | `ForecastTool` hereda resolución y preparación del frame |
| `SeasonalDetectionTool` | modifies | Acepta nombre de dataset |
| `MetricsToolkit` | extends | Método `explain_change` |
| `DatasetInfo` / `DatasetEntry.to_info` | extends | Columna temporal, frecuencia, claves candidatas |
| `DatasetManager.add_dataframe(chart_hint=)` | uses | De FEAT-1020 |
| `VizToolkit`, `ChartHint` | uses | De FEAT-1020 |
| `statsmodels` (`STL`, `multipletests`) | uses | Ya en el extra `stats` |

### Data Models

No hay clase de envelope nueva. Cada tool analítica devuelve `ToolResult` con este contenido en `metadata`:

```python
# Convención de metadata de las tools analíticas (claves presentes según la tool)
{
    "figures": {"statistic": 2.41, "p_value": 0.018, "effect_size": 0.52, "ci_low": 0.09, "ci_high": 0.95},
    "warnings": [{"code": "small_sample", "message": "..."}],       # códigos de la tabla de guardrails
    "rationale": ["Levene p=0.003 → varianzas desiguales", "..."],  # por qué se eligió el método
    "dataset": "sales_forecast",                                    # tabla registrada, si la hay
    "n_per_group": {"A": 41, "B": 38},
}
```

`figures` es un dict plano nombre → número. Es la fuente de cifras citables del verifier.

```python
# parrot_tools/analysis/methodology.py
TestName = Literal["student_t", "welch_t", "mann_whitney", "anova", "kruskal_wallis", "chi_square"]
Correction = Literal["holm", "fdr_bh", "none"]
WarningCode = Literal["assumption_violated", "small_sample", "multiple_testing",
                      "irregular_frequency", "no_better_than_baseline", "non_additive"]

class TestSpec(BaseModel):
    test: TestName
    rationale: list[str]

class AssumptionReport(BaseModel):
    normal_ok: bool
    equal_var_ok: bool
    min_n: int
    rationale: list[str]


# parrot/bots/analyst/verifier.py
class NumericVerification(BaseModel):
    verdict: Literal["verified", "unverified", "no_numbers"]
    checked: int
    unsupported: list[str]            # literales del texto sin respaldo, tal como aparecen
```

Guardrails deterministas de esta spec:

| Guardrail | Regla | Acción |
|---|---|---|
| Tamaño muestral | `n` mínimo por grupo < 20 | Warning `small_sample`; `auto` no elige tests paramétricos si además no hay normalidad |
| Supuestos | Shapiro por grupo, Levene entre grupos | `auto` cambia a Welch, Mann-Whitney o Kruskal; queda en `rationale` |
| Comparaciones múltiples | Más de una comparación por pares en una llamada | `p_adjusted` con Holm por defecto; warning `multiple_testing` si `correction="none"` |
| Reporte | Tamaño de efecto e IC 95% | Siempre en `figures` para tests de dos grupos |
| Series | Frecuencia inferida y huecos | Warning `irregular_frequency`; no se rellena en silencio |
| Forecast | Baseline seasonal-naive + CV de origen rodante | `beats_baseline` en `figures`; warning `no_better_than_baseline` |

### New Public Interfaces

```python
# parrot/bots/analyst/agent.py
class DataAnalystAgent(SkillRegistryMixin, PandasAgent):
    def __init__(self, name: str = "Data Analyst", *, verify_numbers: bool = True, **kwargs: Any) -> None: ...

# parrot/bots/analyst/verifier.py
def extract_numbers(text: str) -> list[tuple[str, float]]: ...
def collect_figures(tool_calls: Sequence[ToolCall]) -> list[float]: ...
def verify_numbers(text: str, tool_calls: Sequence[ToolCall], *, rel_tol: float = 0.005) -> NumericVerification: ...

# parrot_tools/analysis/frames.py
def resolve_named_frame(name: str, dataframes: Mapping[str, pd.DataFrame],
                        alias_map: Mapping[str, str]) -> pd.DataFrame: ...

# parrot_tools/analysis/methodology.py
def check_assumptions(groups: Sequence[np.ndarray], *, alpha: float = 0.05) -> AssumptionReport: ...
def select_test(outcome_kind: Literal["numeric", "categorical"], k_groups: int,
                report: AssumptionReport | None) -> TestSpec: ...
def adjust_pvalues(p_values: Sequence[float], method: Correction) -> list[float]: ...
def mean_difference_ci(a: np.ndarray, b: np.ndarray, *, level: float = 0.95) -> tuple[float, float]: ...

# parrot_tools/analysis/forecast.py
class ForecastArgs(ProphetForecastArgs): ...
class ForecastTool(ProphetForecastTool): ...       # name = "forecast"

# parrot_tools/analysis/anomalies.py
class AnomalyDetectionArgs(AbstractToolArgsSchema): ...
class AnomalyDetectionTool(AbstractTool): ...      # name = "detect_anomalies"

# parrot_tools/metrics/toolkit.py
class MetricsToolkit(AbstractToolkit):
    async def explain_change(self, metric_id: str, dimensions: list[str],
                             period: PeriodPreset | None = None,
                             filters: dict[str, Any] | None = None, top: int = 5) -> dict[str, Any]: ...
```

Árbol de `select_test`:

| Resultado | Grupos | Condición | Test |
|---|---|---|---|
| categórico | cualquiera | — | `chi_square` |
| numérico | 2 | no normal y `min_n` < 30 | `mann_whitney` |
| numérico | 2 | varianzas iguales | `student_t` |
| numérico | 2 | resto | `welch_t` |
| numérico | > 2 | no normal | `kruskal_wallis` |
| numérico | > 2 | resto | `anova` |

Skills (cada una ≤ 1500 tokens de cuerpo, el límite por defecto de `SkillRegistryMixin`):

| Skill | `/trigger` | Tools que ordena |
|---|---|---|
| `summarize-dataset` | `/summarize` | metadata y calidad de `DatasetManager`, `seasonal_detection` si hay columna temporal, `build_chart` |
| `compare-groups` | `/compare` | `statistical_tests(test_type="auto")`, `build_chart` |
| `ab-test-readout` | `/abtest` | `statistical_tests` con `pairwise`, lectura de efecto e IC |
| `forecast-series` | `/forecast` | `seasonal_detection`, `forecast`, `build_chart(intent="auto")` |
| `detect-anomalies` | `/anomalies` | `detect_anomalies`, `build_chart(intent="auto")` |
| `explain-metric-change` | `/why` | `describe_metric`, `explain_change`, `detect_anomalies` |

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: resolución de frames | R7 | Patrón `context_provider` — verified: `packages/ai-parrot-tools/src/parrot_tools/prophetforecast.py:105`. `_resolve_dataframe` (`:189`) es método privado de instancia. Does NOT Exist `parrot_tools.analysis.frames` (query: `grep -rn "def resolve_named_frame" packages/`) | G6 | 1 función | ~25 |
| M2: metodología | R7 | `scipy.stats` — `packages/ai-parrot-tools/pyproject.toml:114`; `statsmodels.stats.multitest.multipletests` — misma línea. Does NOT Exist selector de test (query: `grep -rn "levene\|multipletests\|def select_test" packages/ai-parrot-tools/src`) | G2, G3 | 4 funciones puras, 2 modelos | ~150 |
| M3: StatisticalTestsTool | R6 | `StatisticalTestsTool` — verified: `parrot_tools/statistical_tests.py:53`; `_cohens_d` — `:106`; `TEST_DISPATCH` — `:43` | G2, G3, G10 | 3 campos de entrada, rama `auto`/`welch`/`pairwise`, `metadata` | ~130 |
| M4: ForecastTool | R7 | `ProphetForecastTool` — verified: `parrot_tools/prophetforecast.py:59`; `_current_context` — `:105`; `_prepare_dataframe` — `:211`. Does NOT Exist baseline ni CV (query: `grep -rn "seasonal_naive\|cross_validation\|statsforecast" packages/*/src`) | G4, G5, G6 | 1 clase, 1 schema de args | ~230 |
| M5: SeasonalDetectionTool por nombre | R6 | `SeasonalDetectionArgs.dataframe` — verified: `parrot_tools/seasonaldetection.py:29` | G6, G10 | resolución por nombre | ~25 |
| M6: AnomalyDetectionTool | R7 | `statsmodels.tsa.seasonal.STL` — `pyproject.toml:114`; frecuencia con `pandas.infer_freq`. Solo hay outliers tabulares: `EdaUtils.detect_outliers` — `parrot_tools/quickeda.py:802`. Does NOT Exist detección sobre series (query: `grep -rn "class AnomalyDetection\|def detect_anomalies" packages/`) | G6, G7 | 1 clase, 1 schema de args | ~130 |
| M7: `explain_change` | R7 | `MetricsToolkit._describe` — verified: `parrot_tools/metrics/toolkit.py:103`; `executor_for` — `metrics/executors.py:314`; `resolve_period` — `metrics/periods.py:11`; `comparison_period` — `periods.py:149`. `query_metric` solo devuelve las filas del periodo actual (`toolkit.py:249`). Does NOT Exist (query: `grep -rn "explain_change" packages/`) | G7 | 1 método | ~110 |
| M8: perfil temporal en DatasetInfo | R6 | `DatasetInfo` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:159`; `DatasetEntry.to_info` — `:590` | G8 | 3 campos, 1 función de inferencia | ~50 |
| M9: prompt alineado con el sanitizer | R6 | `data_analysis_profile` — verified: `packages/ai-parrot/src/parrot/security/python_sanitizer.py:291`; líneas del prompt — `bots/prompts/data.py:28`, `:212` | G1 | 2 líneas de texto | ~4 |
| M10: verifier numérico | R7 | `ToolCall.result` — verified: `packages/ai-parrot/src/parrot/models/basic.py:23`. Does NOT Exist (query: `grep -rn "def verify_numbers\|NumericVerification" packages/`) | G9 | 3 funciones puras, 1 modelo | ~150 |
| M11: DataAnalystAgent | R7 | `PandasAgent` — verified: `packages/ai-parrot/src/parrot/bots/data.py:492`; `_get_default_tools` — `:848`; `_guard_answer` — `:1835`; `_build_pandas_prompt_builder` — `:269`; `SkillRegistryMixin` — `skills/mixin.py:52`; patrón de skills empaquetadas — `bots/studio/agent.py:26`, `:141`. `PandasAgent` no tiene subclases (query: `grep -rn "(PandasAgent)\|, PandasAgent)" packages/*/src`) | G1, G9 | 1 clase, 1 capa de prompt | ~140 |
| M12: skills | R7 | Layout compuesto `{dir}/{name}/SKILL.md` — verified: `bots/studio/skills/` | G8 | 6 archivos `SKILL.md` | 0 (contenido) |

Totals: 12 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 4 · new 8 · deferred 11 · est. new LOC ~1150

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not here goes
  back to the spec; it is not added during implementation.
- "Est. LOC" is new non-test lines, rough.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | Firma y errores fijados en Module 1 | |
| M2 | yes | Árbol de `select_test` y umbrales de §2 | |
| M3 | yes | Campos, claves de `figures` y regla aditiva de Module 3 | |
| M4 | no | | La integración con statsforecast y la forma de la CV piden leer su API al implementar |
| M5 | yes | Regla de Module 5 | |
| M6 | yes | Método STL + MAD y umbrales de Module 6 | |
| M7 | yes | Fórmula de contribución y forma del resultado de Module 7 | |
| M8 | yes | Campos y límites de Module 8 | |
| M9 | yes | Test que fija el criterio | |
| M10 | yes | Reglas de extracción y tolerancia de Module 10 | |
| M11 | no | | Los overrides sobre `PandasAgent` con router activo piden leer `data.py` con criterio |
| M12 | no | | El contenido de las skills es redacción de método |

### Module 1: Resolución de frames

- **Path**: `packages/ai-parrot-tools/src/parrot_tools/analysis/frames.py`
- **Responsibility**: resolver un dataset por nombre o alias contra el contexto de la petición.
- **Depends on**: nada. El paquete `parrot_tools.analysis` lo crea FEAT-1020.
- **Interface Skeleton**:
  ```python
  def resolve_named_frame(name: str, dataframes: Mapping[str, pd.DataFrame],
                          alias_map: Mapping[str, str]) -> pd.DataFrame:
      """Devuelve el frame por nombre o por alias (dfN).
      Raises ValueError con los nombres disponibles cuando no existe."""
  ```

### Module 2: Metodología

- **Path**: `packages/ai-parrot-tools/src/parrot_tools/analysis/methodology.py`
- **Responsibility**: funciones puras de método estadístico. Sin I/O, sin reloj, sin LLM.
- **Depends on**: nada.
- **Interface Skeleton**: los modelos de §2 Data Models, más:
  ```python
  def check_assumptions(groups: Sequence[np.ndarray], *, alpha: float = 0.05) -> AssumptionReport:
      """Shapiro por grupo (n entre 3 y 5000; fuera de ese rango cuenta como no comprobado) y
      Levene entre grupos. Cada decisión añade una línea a `rationale`."""

  def select_test(outcome_kind: Literal["numeric", "categorical"], k_groups: int,
                  report: AssumptionReport | None) -> TestSpec:
      """Aplica el árbol de §2. `report` es None solo para `categorical`.
      Raises ValueError si k_groups < 2."""

  def adjust_pvalues(p_values: Sequence[float], method: Correction) -> list[float]:
      """Holm o Benjamini-Hochberg vía `multipletests`; `none` devuelve la entrada."""

  def mean_difference_ci(a: np.ndarray, b: np.ndarray, *, level: float = 0.95) -> tuple[float, float]:
      """IC de la diferencia de medias con varianzas desiguales (Welch-Satterthwaite)."""
  ```

### Module 3: StatisticalTestsTool

- **Path**: `packages/ai-parrot-tools/src/parrot_tools/statistical_tests.py`
- **Responsibility**: añadir `test_type="auto"` y `"welch"`, comparaciones por pares corregidas y cifras
  estructuradas. `result` conserva la prosa actual para los `test_type` existentes (G10).
- **Depends on**: M1, M2.
- **Interface Skeleton**:
  ```python
  class StatisticalTestInput(BaseModel):                       # verified: statistical_tests.py:17
      # test_type admite además 'auto' y 'welch'
      pairwise: bool = Field(default=False, description="Compare every pair of groups, with correction")
      correction: str = Field(default="holm", description="'holm', 'fdr_bh' or 'none'")

  class StatisticalTestsTool(AbstractTool):                    # verified: statistical_tests.py:53
      def __init__(self, context_provider: Optional[Callable[[], Tuple[Dict[str, pd.DataFrame],
                   Dict[str, str]]]] = None, **kwargs) -> None:
          """context_provider: frames de la petición; sin él se usa `_parent_agent.dataframes` como hoy."""
      def _run_auto(self, df: pd.DataFrame, input_data: StatisticalTestInput) -> ToolResult:
          """check_assumptions + select_test, y delega en el `_run_*` elegido."""
      def _run_welch(self, df: pd.DataFrame, input_data: StatisticalTestInput) -> ToolResult: ...
      def _run_pairwise(self, df: pd.DataFrame, input_data: StatisticalTestInput) -> ToolResult:
          """Un test por par de grupos; `figures` lleva p y p_adjusted por par."""
  ```
  Todo `ToolResult` de éxito lleva `metadata` con `figures`, `n_per_group`, `rationale` y `warnings` (§2). Los tests de
  dos grupos añaden `effect_size`, `ci_low` y `ci_high`.

### Module 4: ForecastTool

- **Path**: `packages/ai-parrot-tools/src/parrot_tools/analysis/forecast.py`
- **Responsibility**: pronóstico con baseline y validación, dos motores, salida por referencia.
- **Depends on**: FEAT-1020 (`ChartHint`, `add_dataframe(chart_hint=)`).
- **Interface Skeleton**:
  ```python
  class ForecastArgs(ProphetForecastArgs):                     # verified: prophetforecast.py:24
      engine: Literal["auto", "prophet", "statsforecast"] = "auto"
      cv_windows: int = Field(3, ge=2, le=10)
      level: int = Field(95, ge=50, le=99)
      season_length: Optional[int] = Field(None, ge=2, description="Seasonal period; inferred from freq when omitted")

  class ForecastTool(ProphetForecastTool):                     # verified: prophetforecast.py:59
      """Forecast a series with a seasonal-naive baseline and rolling-origin validation."""
      name = "forecast"
      args_schema = ForecastArgs

      def __init__(self, *, dataset_manager: Optional[DatasetManager] = None, **kwargs: Any) -> None:
          """dataset_manager: donde se registra la tabla del pronóstico; sin él la tool devuelve error."""

      def _run_forecast(self, args: ForecastArgs, dataframes=None, alias_map=None) -> ToolResult:
          """Valida con origen rodante (`cv_windows` ventanas de `periods`), calcula MASE de cada
          motor frente a seasonal-naive, elige el mejor (`auto`) y pronostica. Si ninguno bate al
          baseline devuelve el baseline con warning `no_better_than_baseline`.

          Registra `<dataframe>_forecast` (ds, y, yhat, lo_<level>, hi_<level>) con ChartHint
          intent="forecast". `result` es un resumen de texto; no incluye filas ni PNG.
          Series con menos de 2 * season_length + periods observaciones: error `insufficient_data`.
          """
  ```
  `engine="auto"` usa los motores instalados. Si se pide un motor no instalado, error recuperable que nombra el extra
  `forecasting`. statsforecast se importa de forma perezosa, como Prophet (`prophetforecast.py:160`).
  `figures`: `mase_<motor>`, `mase_baseline`, `beats_baseline` (0/1), `n_obs`, `horizon`.

### Module 5: SeasonalDetectionTool por nombre

- **Path**: `packages/ai-parrot-tools/src/parrot_tools/seasonaldetection.py`
- **Responsibility**: `dataframe` acepta también el nombre o alias de un dataset, resuelto con `resolve_named_frame`
  y un `context_provider` opcional. Un `DataFrame` sigue funcionando.
- **Depends on**: M1.
- **Interface Skeleton**:
  ```python
  class SeasonalDetectionTool(AbstractTool):                   # verified: seasonaldetection.py:90
      def __init__(self, context_provider: Optional[Callable[[], Tuple[Dict[str, pd.DataFrame],
                   Dict[str, str]]]] = None, **kwargs) -> None: ...   # verified: seasonaldetection.py:109
  ```

### Module 6: AnomalyDetectionTool

- **Path**: `packages/ai-parrot-tools/src/parrot_tools/analysis/anomalies.py`
- **Responsibility**: marcar anomalías de una serie por residuo STL y MAD; entregar la tabla por referencia.
- **Depends on**: M1; FEAT-1020.
- **Interface Skeleton**:
  ```python
  class AnomalyDetectionArgs(AbstractToolArgsSchema):
      dataframe: str = Field(..., description="Name or alias of the dataset")
      time_column: str = Field(..., description="Datetime column")
      value_column: str = Field(..., description="Numeric column to scan")
      sensitivity: Literal["low", "medium", "high"] = "medium"     # umbral 4.5 / 3.5 / 2.5 MAD
      season_length: Optional[int] = Field(None, ge=2)

  class AnomalyDetectionTool(AbstractTool):
      """Flag anomalies in a time series from the residual of an STL decomposition."""
      name = "detect_anomalies"
      args_schema = AnomalyDetectionArgs

      def __init__(self, *, dataset_manager: Optional[DatasetManager] = None,
                   context_provider: Optional[Callable[[], Tuple[Dict[str, pd.DataFrame], Dict[str, str]]]] = None,
                   **kwargs: Any) -> None: ...

      async def _execute(self, **kwargs: Any) -> ToolResult:
          """Registra `<dataframe>_anomalies` (ds, y, expected, residual, is_anomaly) con ChartHint
          intent="anomalies" y una anotación `point` por anomalía (máximo 50, las de mayor residuo).
          Frecuencia irregular: warning `irregular_frequency`, sin rellenar huecos.
          Menos de 2 * season_length observaciones: error `insufficient_data`."""
  ```
  `figures`: `n_anomalies`, `n_obs`, `threshold_mad`, `max_abs_residual`.

### Module 7: `explain_change`

- **Path**: `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py`
- **Responsibility**: descomponer el cambio de una métrica entre un periodo y su comparación por valor de dimensión.
- **Depends on**: nada.
- **Interface Skeleton**:
  ```python
  class MetricsToolkit(AbstractToolkit):                       # verified: metrics/toolkit.py:39
      async def explain_change(self, metric_id: str, dimensions: list[str],
                               period: PeriodPreset | None = None,
                               filters: dict[str, Any] | None = None, top: int = 5) -> dict[str, Any]:
          """Explain why a metric changed versus its comparison period, by dimension value.

          Para cada dimensión declarada obtiene las filas de ambos periodos con el mismo executor que
          `query_metric` y calcula `contribution = current - previous` por valor. Devuelve
          {"metric_id", "period", "comparison_period", "delta", "drivers": {dim: [{"value",
          "current", "previous", "contribution", "share_of_delta"}]}, "warnings"}, con los `top`
          valores por |contribution|.

          Raises ValueError: dimensión no declarada, o métrica sin política de comparación.
          Una métrica cuya agregación no es suma lleva warning `non_additive` y `share_of_delta` nulo.
          """
  ```
  Reutiliza la resolución de tenant y de identidad de `query_metric`; no abre otra vía a los datos.

### Module 8: Perfil temporal en DatasetInfo

- **Path**: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
- **Responsibility**: exponer al LLM la columna temporal, la frecuencia inferida y las claves candidatas de un dataset
  cargado. Se calcula una vez por materialización y se guarda en la entrada.
- **Depends on**: nada.
- **Interface Skeleton**:
  ```python
  class DatasetInfo(BaseModel):                                # verified: tool.py:159
      time_column: Optional[str] = Field(default=None, description="Main datetime column, when one exists")
      inferred_freq: Optional[str] = Field(default=None, description="Pandas frequency of time_column, when regular")
      candidate_keys: List[str] = Field(default_factory=list,
                                        description="Single columns with unique, non-null values")
  ```
  Límites: claves de una sola columna; no se calculan con más de 200 000 filas; como máximo 5.

### Module 9: Prompt alineado con el sanitizer

- **Path**: `packages/ai-parrot/src/parrot/bots/prompts/data.py`
- **Responsibility**: las dos listas de librerías del prompt nombran solo módulos que `data_analysis_profile()`
  permite importar. Un test lo fija.
- **Depends on**: nada.
- **Interface Skeleton**: sin símbolos; edita las líneas 28 y 212.

### Module 10: Verifier numérico

- **Path**: `packages/ai-parrot/src/parrot/bots/analyst/verifier.py`
- **Responsibility**: comprobar que cada número del texto final existe en los resultados de las tools del turno.
  Funciones puras; no llama a un LLM.
- **Depends on**: nada.
- **Interface Skeleton**:
  ```python
  def extract_numbers(text: str) -> list[tuple[str, float]]:
      """Literales numéricos del texto con su valor: separadores de miles y decimal en formato
      inglés y español, signo, %, y sufijos k/K/M/B. Ignora años de cuatro dígitos entre 1900 y
      2100, ordinales, y enteros de 0 a 12 sin unidad (conteos y enumeraciones)."""

  def collect_figures(tool_calls: Sequence[ToolCall]) -> list[float]:
      """Todos los números finitos alcanzables en `result` y `arguments` de cada tool call,
      recorriendo dicts, listas, modelos Pydantic y `ToolResult.metadata`; incluye los que
      aparecen dentro de cadenas."""

  def verify_numbers(text: str, tool_calls: Sequence[ToolCall], *, rel_tol: float = 0.005) -> NumericVerification:
      """Un número del texto está respaldado si coincide con una cifra, o con esa cifra × 100
      (porcentajes) o redondeada a los decimales con que aparece en el texto, dentro de `rel_tol`.
      Sin números: `no_numbers`. Con alguno sin respaldo: `unverified`."""
  ```

### Module 11: DataAnalystAgent

- **Path**: `packages/ai-parrot/src/parrot/bots/analyst/__init__.py`,
  `packages/ai-parrot/src/parrot/bots/analyst/agent.py`
- **Responsibility**: componer el agente. No edita `bots/data.py`.
- **Depends on**: M3, M4, M5, M6, M10, M12; FEAT-1020 (`VizToolkit`).
- **Interface Skeleton**:
  ```python
  _SKILLS_DIR = Path(__file__).parent / "skills"              # patrón verified: bots/studio/agent.py:26

  ANALYST_IDENTITY_LAYER = PromptLayer(name="analyst_identity", ...)
  """Reglas: usa una tool analítica antes que el REPL; no afirmes una cifra que no esté en un
  resultado de tool; reporta tamaño de efecto e IC; no uses lenguaje causal sobre resultados
  correlacionales; cita los warnings de las tools."""

  class DataAnalystAgent(SkillRegistryMixin, PandasAgent):     # verified: skills/mixin.py:52, bots/data.py:492
      """Analista de datos tools-first: PandasAgent + skills + bundle analítico + verifier."""
      enable_skill_registry: bool = False
      skill_paths: ClassVar[list[Path]] = [_SKILLS_DIR]        # patrón verified: bots/studio/agent.py:141

      def __init__(self, name: str = "Data Analyst", *, verify_numbers: bool = True, **kwargs: Any) -> None:
          """verify_numbers: False desactiva la verificación numérica."""

      def _get_default_tools(self, tools: list = None, use_tools: bool = True) -> List[AbstractTool]:   # verified: data.py:848
          """Llama a super() y sustituye ProphetForecastTool por ForecastTool; añade statistical_tests,
          seasonal_detection, detect_anomalies y las tools de VizToolkit. Con el router de datasets
          activo las coloca en `_deferred_data_tools`; si no, en la lista devuelta."""

      async def _guard_answer(self, response: AIMessage, data_response: Optional[PandasAgentResponse] = None,
                              method: str = "ask") -> AIMessage:          # verified: data.py:1835
          """Llama a super() y, si verify_numbers, escribe
          response.metadata["numeric_verification"] = NumericVerification(...).model_dump().
          Nunca bloquea ni cambia el texto."""
  ```
  Las tools analíticas reciben `context_provider=self._prophet_context` (verified: `data.py:3717`) y
  `dataset_manager=self._dataset_manager`. `ForecastTool` es subclase de `ProphetForecastTool`, así que
  `_get_prophet_tool` (`data.py:3701`) la sigue encontrando.

### Module 12: Skills

- **Path**: `packages/ai-parrot/src/parrot/bots/analyst/skills/<name>/SKILL.md` (seis, tabla de §2)
- **Responsibility**: procedimiento, checklist de validez y formato de findings de cada análisis. Referencian las
  tools por nombre; no reimplementan el árbol de decisión.
- **Depends on**: los nombres de tool de M3–M7.
- **Interface Skeleton**: frontmatter `name`, `description`, `trigger`; cuerpo con las secciones *Procedure*,
  *Validity checklist* y *Findings format*, de menos de 1500 tokens.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_resolve_named_frame_by_name_and_alias` | M1 | Resuelve por nombre y por `dfN`; un nombre desconocido lista los disponibles |
| `test_select_test_tree` | M2 | Un caso por fila del árbol de §2 |
| `test_check_assumptions_flags_unequal_variance` | M2 | Grupos con varianza 1 y 25 dan `equal_var_ok=False` y una línea de rationale |
| `test_adjust_pvalues_holm_and_bh` | M2 | Coincide con valores de referencia calculados a mano |
| `test_mean_difference_ci_covers_known_effect` | M2 | Con diferencia plantada de 2.0 el IC 95% la contiene |
| `test_existing_test_types_keep_prose` | M3 | `ttest`, `anova`, `chi_square` devuelven el mismo `result` que antes |
| `test_auto_switches_to_welch_and_reports_rationale` | M3 | Varianzas desiguales → `welch_t` en `metadata["rationale"]` |
| `test_two_group_result_has_effect_and_ci` | M3 | `figures` lleva `effect_size`, `ci_low`, `ci_high`, `p_value` |
| `test_pairwise_applies_holm` | M3 | Tres grupos → tres pares con `p_adjusted` ≥ `p` |
| `test_pairwise_without_correction_warns` | M3 | `correction="none"` añade `multiple_testing` |
| `test_small_sample_warns` | M3 | Grupo con n=8 añade `small_sample` |
| `test_forecast_registers_dataset_with_hint` | M4 | La tabla queda en `DatasetManager` con `ChartHint(intent="forecast")` y bandas |
| `test_forecast_result_has_no_rows` | M4 | `result` es texto y no contiene las filas |
| `test_forecast_beats_baseline_on_trend_series` | M4 | Serie con tendencia y estacionalidad plantadas: `beats_baseline == 1` |
| `test_forecast_falls_back_to_baseline_on_noise` | M4 | Ruido blanco: baseline + warning `no_better_than_baseline` |
| `test_forecast_insufficient_data` | M4 | Serie corta devuelve `insufficient_data` |
| `test_forecast_missing_engine_is_recoverable` | M4 | Motor no instalado: error que nombra el extra |
| `test_seasonal_detection_accepts_dataset_name` | M5 | Un nombre se resuelve; un `DataFrame` sigue funcionando |
| `test_anomalies_finds_planted_spikes` | M6 | Serie estacional con 3 picos plantados: los 3 quedan con `is_anomaly` |
| `test_anomalies_hint_annotations_match_rows` | M6 | Cada anotación `point` coincide con una fila de la tabla |
| `test_anomalies_irregular_frequency_warns` | M6 | Serie con huecos: warning, sin relleno |
| `test_explain_change_contributions_sum_to_delta` | M7 | Métrica de suma: las contribuciones de una dimensión suman `delta` |
| `test_explain_change_rejects_undeclared_dimension` | M7 | `ValueError` con las dimensiones declaradas |
| `test_explain_change_non_additive_warns` | M7 | Métrica de promedio: warning y `share_of_delta` nulo |
| `test_dataset_info_time_profile` | M8 | Frame diario con id único: `time_column`, `inferred_freq="D"`, `candidate_keys=["id"]` |
| `test_dataset_info_skips_keys_on_large_frame` | M8 | Más de 200 000 filas: `candidate_keys` vacío |
| `test_prompt_libraries_are_importable_under_profile` | M9 | Cada librería que el prompt anuncia pasa el sanitizer con `data_analysis_profile()` |
| `test_extract_numbers_locales_and_suffixes` | M10 | `1,234.5`, `1.234,5`, `12%`, `3.2M`, `-0.4`; ignora `2026` y `3 grupos` |
| `test_verify_numbers_supported_and_rounded` | M10 | `0.0184` en tools respalda `0.018` y `1.8%` en el texto |
| `test_verify_numbers_flags_unsupported` | M10 | Un número ausente da `unverified` y aparece en `unsupported` |
| `test_verify_numbers_no_numbers` | M10 | Texto sin cifras da `no_numbers` |
| `test_analyst_bundle_tools` | M11 | Están `forecast`, `statistical_tests`, `seasonal_detection`, `detect_anomalies` y `build_chart`; no `prophet_forecast` |
| `test_analyst_bundle_with_dataset_router` | M11 | Con `dataset_router=True` el bundle va en `_deferred_data_tools` |
| `test_analyst_guard_records_verification` | M11 | `_guard_answer` deja `metadata["numeric_verification"]` y no cambia el texto |
| `test_analyst_verify_numbers_off` | M11 | `verify_numbers=False` no escribe la clave |
| `test_analyst_skills_discovered` | M12 | Las seis skills cargan, con cuerpo bajo el límite y su `/trigger` |

### Integration Tests

| Test | Description |
|---|---|
| `test_forecast_to_chart_envelope` | `ForecastTool` sobre un frame → dataset registrado → `VizToolkit.build_chart(name)` devuelve un envelope con banda |
| `test_pandas_agent_unchanged` | `PandasAgent` sigue cableando `prophet_forecast` y los tests existentes de `tests/bots/test_pandasagent_*` pasan |

### Validation Contract

tests:
- packages/ai-parrot-tools/tests/analysis/test_frames.py
- packages/ai-parrot-tools/tests/analysis/test_methodology.py
- packages/ai-parrot-tools/tests/analysis/test_statistical_tests.py
- packages/ai-parrot-tools/tests/analysis/test_forecast.py
- packages/ai-parrot-tools/tests/analysis/test_seasonal_by_name.py
- packages/ai-parrot-tools/tests/analysis/test_anomalies.py
- packages/ai-parrot-tools/tests/metrics/test_metrics_toolkit.py
- packages/ai-parrot/tests/tools/dataset_manager/test_time_profile.py
- packages/ai-parrot/tests/bots/test_data_prompts_no_matplotlib.py
- packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py
- packages/ai-parrot/tests/bots/analyst/test_verifier.py
- packages/ai-parrot/tests/bots/analyst/test_agent.py
markers: none

Existen `test_metrics_toolkit.py`, `test_data_prompts_no_matplotlib.py` y `test_pandasagent_dataset_router.py`; el
resto son nuevos. Los tests de `ForecastTool` que necesitan Prophet o statsforecast se saltan con `importorskip`.

### Test Data / Fixtures

```python
@pytest.fixture
def seasonal_series() -> pd.DataFrame:
    """730 días: tendencia lineal + estacionalidad semanal + ruido con semilla fija; columnas ds, y."""

@pytest.fixture
def spiked_series(seasonal_series) -> pd.DataFrame:
    """La misma serie con 3 picos de +8 desviaciones en fechas conocidas."""

@pytest.fixture
def two_groups_unequal_variance() -> pd.DataFrame:
    """Columnas group (A/B), value: n=40 por grupo, medias 10 y 12, desviaciones 1 y 5, semilla fija."""
```

Sin superficie E2E: se omite la subsección de escenarios y la clave `e2e` del frontmatter.

---

## 5. Acceptance Criteria

- [ ] Pasan todos los tests del Validation Contract de §4.
- [ ] `git diff --stat origin/dev -- packages/ai-parrot/src/parrot/bots/data.py` no muestra cambios.
- [ ] `PandasAgent` conserva sus tools: `prophet_forecast` sigue registrada y devuelve lo mismo que antes.
- [ ] `StatisticalTestsTool` devuelve el mismo `result` para los `test_type` existentes.
- [ ] `select_test` es pura y su árbol está cubierto fila por fila.
- [ ] Todo resultado de dos grupos lleva `effect_size`, `ci_low` y `ci_high` en `metadata["figures"]`.
- [ ] `ForecastTool` calcula siempre el baseline y nunca reporta `beats_baseline` sin validación de origen rodante.
- [ ] `ForecastTool` y `AnomalyDetectionTool` no devuelven filas en `result`; registran un dataset con `chart_hint`.
- [ ] `explain_change` usa el mismo executor y la misma resolución de tenant que `query_metric`.
- [ ] El prompt de datos no anuncia ninguna librería que el sanitizer rechace.
- [ ] `DataAnalystAgent` carga seis skills, cada una con cuerpo bajo 1500 tokens.
- [ ] Cada respuesta de `DataAnalystAgent` lleva `metadata["numeric_verification"]`; el texto no se altera ni se
      bloquea por ese veredicto.
- [ ] statsforecast es opcional: sin el extra `forecasting`, `import parrot_tools.analysis.forecast` funciona.
- [ ] Documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies
      (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor.** Verificado contra `3d42313682`. Los símbolos de FEAT-1020 se listan
> aparte: no existen hasta que esa feature se fusione.

### Verified Imports

```python
from parrot.bots.data import PandasAgent, PandasAgentResponse           # bots/data.py:492, :138
from parrot.skills.mixin import SkillRegistryMixin                       # skills/mixin.py:52
from parrot.models.basic import ToolCall                                 # models/basic.py:23
from parrot.security.python_sanitizer import data_analysis_profile, PythonCodeSanitizer   # :291, :318
from parrot.tools.dataset_manager.tool import DatasetManager, DatasetInfo                 # tool.py:693, :159
from parrot_tools.abstract import AbstractTool, ToolResult               # como statistical_tests.py:14 (`.abstract`)
from parrot_tools.prophetforecast import ProphetForecastTool, ProphetForecastArgs         # :59, :24
from parrot_tools.statistical_tests import StatisticalTestsTool         # :53
from parrot_tools.seasonaldetection import SeasonalDetectionTool        # :90
from parrot_tools.metrics.toolkit import MetricsToolkit                 # metrics/toolkit.py:39
from parrot_tools.metrics.periods import resolve_period, comparison_period               # periods.py:11, :149
from parrot_tools.metrics.executors import executor_for                 # executors.py:314
from scipy import stats as scipy_stats                                   # como statistical_tests.py:12
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/bots/data.py  (3833 líneas; NO se edita)
def _build_pandas_prompt_builder() -> PromptBuilder:                     # line 269
class PandasAgent(IntentRouterMixin, BasicAgent):                        # line 492
    def __init__(self, name: str = "Pandas Agent", ..., dataset_router: bool = False, **kwargs):   # line 533
    def dataframes(self) -> Dict[str, pd.DataFrame]:                     # line 732 (property)
    def _get_default_tools(self, tools: list = None, use_tools: bool = True) -> List[AbstractTool]:   # line 848
        # core_tools = [pandas_tool, prophet_tool, ToJsonTool()]         # line 891
        # if self._dataset_router_enabled: self._deferred_data_tools = core_tools; return tools   # line 892-895
    async def _guard_answer(self, response: AIMessage, data_response: Optional[PandasAgentResponse] = None,
                            method: str = "ask") -> AIMessage:           # line 1835
        # sin guardrails OUTPUT devuelve `response` sin tocar            # line 1869-1870
    def _collect_deferred_data_tools(self) -> List[AbstractTool]:        # line 3140
    def _get_prophet_tool(self) -> Optional[ProphetForecastTool]:        # line 3701 (isinstance)
    def _prophet_context(self) -> Tuple[Dict[str, pd.DataFrame], Dict[str, str]]:   # line 3717
    # ask() ya llama a los ganchos de skills: _skill_turn_for, _enter_skill_tenant   # line 2135, 2194

# packages/ai-parrot/src/parrot/skills/mixin.py
class SkillRegistryMixin:                                                # line 52
    skill_max_tokens: Optional[int] = None                               # line 84
    skill_paths: List[Path] = []                                         # line 94
    def __init__(self, *args: Any, **kwargs: Any) -> None:               # line 124

# packages/ai-parrot/src/parrot/bots/studio/agent.py  (precedente de skills empaquetadas)
_SKILLS_DIR = Path(__file__).parent / "skills"                           # line 26
    skill_paths: ClassVar[list[Path]] = [_SKILLS_DIR]                    # line 141

# packages/ai-parrot/src/parrot/bots/prompts/domain_layers.py
STRICT_GROUNDING_LAYER = PromptLayer(name="strict_grounding", priority=LayerPriority.BEHAVIOR - 5,
                                     phase=RenderPhase.CONFIGURE, template=...)   # line 67
DATA_INSTRUCTIONS_LAYER = PromptLayer(name="data_instructions", ...)     # line 594

# packages/ai-parrot/src/parrot/models/basic.py
class ToolCall(BaseModel):                                               # line 23
    id: str; name: str; arguments: Dict[str, Any]
    result: Optional[Any] = None                                         # line 28

# packages/ai-parrot/src/parrot/security/python_sanitizer.py
_DATA_ANALYSIS_IMPORTS = frozenset({"pandas.core", "numpy.core", "numexpr", "tabulate"})   # line 78
def data_analysis_profile() -> PythonExecutionPolicy:                    # line 291
# scipy y sklearn están en _GENERAL_IMPORTS (line 72-73); statsmodels y prophet no figuran.

# packages/ai-parrot/src/parrot/bots/prompts/data.py
#  line 28:  "- You have access to several python libraries installed as scipy, numpy, altair, ... prophet, statsmodels, scikit-learn"
#  line 212: "You can use: pandas, numpy, altair, plotly, scipy, statsmodels, scikit-learn, pmdarima, prophet, ..."

# packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
class DatasetInfo(BaseModel):                                            # line 159
    columns: List[str]; column_types: Optional[Dict[str, str]]           # line 186-187
    usage_dont: List[str]                                                # line 222 (último campo)
class DatasetEntry:                                                      # line 231
    def to_info(self, alias: Optional[str] = None) -> DatasetInfo:       # line 590

# packages/ai-parrot-tools/src/parrot_tools/statistical_tests.py
class StatisticalTestInput(BaseModel):                                   # line 17
    df_name: str; test_type: str; target_column: str
    group_column: Optional[str]; groups: Optional[List[str]]
    alpha: float = 0.05; alternative: str = "two-sided"
TEST_DISPATCH = {"ttest": "_run_ttest", "anova": ..., "chi_square": ..., "mann_whitney": ...,
                 "kruskal_wallis": ..., "normality": ...}               # line 43
class StatisticalTestsTool(AbstractTool):                                # line 53
    def __init__(self, **kwargs):                                        # line 63  (self._parent_agent = None, line 73)
    def _get_dataframe(self, df_name: str) -> pd.DataFrame:              # line 75
    def _extract_groups(self, df, input_data):                           # line 83  -> (groups, group_names)
    def _cohens_d(...)                                                   # line 106
    def _run_ttest(self, df, input_data) -> ToolResult:                  # line 150 -> ToolResult(success=True, result=<prosa>)
    async def _execute(self, **kwargs) -> ToolResult:                    # line 340

# packages/ai-parrot-tools/src/parrot_tools/prophetforecast.py
class ProphetForecastArgs(AbstractToolArgsSchema):                       # line 24
    dataframe: str; ds_column: str; y_column: str; periods: int = 365; freq: str = "D"; include_history: bool = True
class ProphetForecastTool(AbstractTool):                                 # line 59
    name = "prophet_forecast"                                            # line 62
    context_provider: Optional[Callable[[], Tuple[Dict[str, pd.DataFrame], Dict[str, str]]]] = None   # line 69
    def _current_context(self) -> Tuple[Dict[str, pd.DataFrame], Dict[str, str]]:   # line 105
    async def _execute(self, **kwargs: Any) -> ToolResult:               # line 112 (run_in_executor)
    def _run_forecast(self, args, dataframes=None, alias_map=None) -> ToolResult:    # line 119
        # result = {"forecast": forecast.to_dict(orient="records"), ..., "figure_path": ...}   # line 173-179
    def _resolve_dataframe(...)                                          # line 189
    def _prepare_dataframe(...)                                          # line 211

# packages/ai-parrot-tools/src/parrot_tools/seasonaldetection.py
class SeasonalDetectionArgs(BaseModel):                                  # line 26
    dataframe: Any                                                       # line 29
class SeasonalDetectionTool(AbstractTool):                               # line 90
    def __init__(...)                                                    # line 109
    def _infer_frequency(...)                                            # line 398
    async def _execute(...)                                              # line 581 -> dict analysis_results (line 716)

# packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py
class MetricsToolkit:                                                    # line 39
    async def _describe(self, metric_id)                                 # line 103
    async def query_metric(self, metric_id: str, period: PeriodPreset | None = None, by: str | None = None,
                           filters: dict[str, Any] | None = None, compare: bool | None = None, ...
                           ) -> QueryMetricResult:                       # line 189
        # executor = executor_for(definition.source, querysource=..., runner=self._recipe_runner,
        #                         pctx_provider=self._pctx_provider)     # line 221-226
        # current_frame = await executor.fetch(definition, period=..., dimension=..., filters=...,
        #                                      tenant=self._call_tenant)  # line 227-233
        # previous_period = comparison_period(resolved_period, definition.comparison)   # line 239
    async def explain_metric(...)                                        # line 317

# packages/ai-parrot-tools/src/parrot_tools/metrics/executors.py
class SourceFrame(BaseModel): rows: list[dict[str, Any]]                 # line 31, 34

# packages/ai-parrot-tools/pyproject.toml
# stats = ["scipy>=1.11", "statsmodels>=0.14"]                           # line 114
# forecasting = ["prophet==1.2.1"]                                       # line 115

# packages/ai-parrot-tools/src/parrot_tools/__init__.py  (TOOL_REGISTRY)
#   "prophet_forecast": "parrot_tools.prophetforecast.ProphetForecastTool",   # line 98
#   "statistical_tests": "parrot_tools.statistical_tests.StatisticalTestsTool",   # line 123
```

Símbolos que aporta FEAT-1020 (verificar en `origin/dev` antes de usar):

```python
from parrot.models.outputs import ChartHint, ChartBand, ChartAnnotation, ChartSeriesStyle
from parrot_tools.analysis.viz.toolkit import VizToolkit
# DatasetManager.add_dataframe(name, df, ..., chart_hint: Optional[ChartHint] = None) -> str
# paquete parrot_tools/analysis/__init__.py
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `DataAnalystAgent` | `PandasAgent._get_default_tools` | override + `super()` | `bots/data.py:848` |
| `DataAnalystAgent` | `PandasAgent._guard_answer` | override + `super()` | `bots/data.py:1835` |
| Tools analíticas | frames de la petición | `context_provider=self._prophet_context` | `bots/data.py:3717` |
| `ForecastTool` | `ProphetForecastTool` | herencia | `prophetforecast.py:59` |
| `ForecastTool`, `AnomalyDetectionTool` | `DatasetManager.add_dataframe` | llamada con `chart_hint` | `tool.py:1395` |
| `explain_change` | `executor_for(...).fetch(...)` | mismo camino que `query_metric` | `metrics/toolkit.py:221-233` |
| `verify_numbers` | `AIMessage.tool_calls` | lectura | `models/responses.py:158` |

### Does NOT Exist (Anti-Hallucination)

- ~~`parrot.bots.analyst`~~ — el paquete no existe; lo crean M10, M11 y M12.
- ~~`DataAnalystAgent`, `ANALYST_IDENTITY_LAYER`, `NumericVerification`, `verify_numbers`~~ — los crean M10 y M11.
- ~~Subclases de `PandasAgent`~~ — no hay ninguna en `packages/*/src`.
- ~~`PandasAgent` con `SkillRegistryMixin`~~ — no lo mezcla; `ask()` solo llama a sus ganchos si existen.
- ~~`parrot_tools.analysis.frames` / `.methodology` / `.forecast` / `.anomalies`~~ — los crean M1, M2, M4, M6.
- ~~`ForecastTool`, `AnomalyDetectionTool`, `select_test`, `check_assumptions`~~ — idem.
- ~~`statsforecast` en algún `pyproject.toml`~~ — no está declarado; lo añade M4.
- ~~Levene, Welch, `multipletests` o intervalos de confianza en `statistical_tests.py`~~ — ninguna ocurrencia.
- ~~`StatisticalTestsTool.context_provider` / `set_parent_agent`~~ — solo existe el atributo `_parent_agent`.
- ~~`MetricsToolkit.explain_change`~~ — existe `explain_metric` (`toolkit.py:317`), que explica cómo se calcula, no
  por qué cambió.
- ~~`QueryMetricResult` con filas del periodo anterior~~ — `rows` son solo las del periodo actual.
- ~~`DatasetInfo.time_column` / `.inferred_freq` / `.candidate_keys` / `.grain`~~ — los tres primeros los crea M8;
  `grain` no se crea.
- ~~`ToolResult.metrics` / `.warnings` / `.artifacts` / `.provenance`~~ — `ToolResult` tiene `result` y `metadata`
  libre; las cifras van en `metadata["figures"]`.
- ~~`ArtifactRef`, `Provenance`, `DatasetCard`, `AnalysisPlan`~~ — figuran en el informe de referencia; no se crean.
- ~~statsmodels o prophet importables en el REPL~~ — el sanitizer los rechaza; solo corren dentro de tools.

### Edit Sites (Blueprint Anchors)

Verified against: `3d42313682`.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/statistical_tests.py` | MODIFY | `class StatisticalTestInput(BaseModel):` | `statistical_tests.py:17` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/statistical_tests.py` | MODIFY | `TEST_DISPATCH = {` | `statistical_tests.py:43` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/statistical_tests.py` | MODIFY | `    def _get_dataframe(self, df_name: str) -> pd.DataFrame:` | `statistical_tests.py:75` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/seasonaldetection.py` | MODIFY | `class SeasonalDetectionArgs(BaseModel):` | `seasonaldetection.py:26` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py` | MODIFY | `    async def explain_metric(` | `toolkit.py:317` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/__init__.py` | MODIFY | `    "prophet_forecast": "parrot_tools.prophetforecast.ProphetForecastTool",` | `__init__.py:98` | 1 |
| `packages/ai-parrot-tools/pyproject.toml` | MODIFY | `forecasting = ["prophet==1.2.1"]` | `pyproject.toml:115` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `class DatasetInfo(BaseModel):` | `tool.py:159` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `    def to_info(self, alias: Optional[str] = None) -> DatasetInfo:` | `tool.py:590` | 1 |
| `packages/ai-parrot/src/parrot/bots/prompts/data.py` | MODIFY | `You can use: pandas, numpy, altair, plotly, scipy, statsmodels, scikit-learn, pmdarima, prophet,` | `data.py:212` | 1 |
| `packages/ai-parrot/pyproject.toml` | MODIFY | `[tool.setuptools.package-data]` | `pyproject.toml:1029` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/analysis/frames.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/analysis/methodology.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/analysis/forecast.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/analysis/anomalies.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/bots/analyst/__init__.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/bots/analyst/agent.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/bots/analyst/verifier.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/bots/analyst/skills/<name>/SKILL.md` (×6) | CREATE | — | — | — |

La fila de `packages/ai-parrot/pyproject.toml` añade las skills a los datos del paquete. Cómo se empaquetan hoy las de
`bots/studio/skills/` no se verificó (ver §8 Q3).

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Composición por mixins sobre el agente base, como `AgentStudioAgent(SkillRegistryMixin, Agent)`.
- Skills empaquetadas junto al agente con `skill_paths` absoluto, como `bots/studio`.
- Frames por petición con `context_provider`, como `ProphetForecastTool`: el contexto se resuelve en el hilo que
  llama, antes de `run_in_executor`, porque el executor no hereda ContextVars (`prophetforecast.py:114`).
- Args Pydantic planos, como `ProphetForecastArgs`.
- Resultado por referencia: la tool devuelve el nombre del dataset registrado.
- Dependencias pesadas con import perezoso dentro del método, como `from prophet import Prophet`.
- Cálculo CPU-bound fuera del event loop (`run_in_executor`, como `ProphetForecastTool._execute`).

### Known Risks / Gotchas

- **Tools registradas.** `statistical_tests` y `seasonal_detection` están en `TOOL_REGISTRY` y las usan otros agentes.
  Los cambios son aditivos y `test_existing_test_types_keep_prose` lo fija.
- **Router de datasets.** Con `dataset_router=True`, `_get_default_tools` guarda las tools en `_deferred_data_tools` y
  devuelve la lista sin ellas. El override debe colocar el bundle en el mismo sitio o se pierde en turnos de datos.
- **MRO.** `SkillRegistryMixin.__init__` consume `tenant_based` y `tenant_id` y llama a `super().__init__`; debe ir
  antes de `PandasAgent` en las bases.
- **`_guard_answer` sale pronto.** Sin guardrails OUTPUT, el método base devuelve sin hacer nada. El override ejecuta
  el verifier después de `super()` en ambos casos.
- **Falsos "unverified".** Un número calculado por el LLM a partir de dos cifras (una resta, un ratio) no tiene
  respaldo literal. Es correcto que salga `unverified`; por eso la v1 no bloquea.
- **Forma de `ToolCall.result`.** Puede ser un `ToolResult`, su `result` o una cadena. `collect_figures` recorre
  cualquier forma; no depende de un contrato.
- **Límite de skills.** El cuerpo se corta a 1500 tokens por defecto. Las skills se escriben por debajo.
- **statsforecast.** Dependencia nueva con numba: primera llamada lenta por compilación. Su licencia (Apache-2.0 según
  el informe de referencia) no se verificó; se comprueba al añadirla (§8 Q2).
- **Pronóstico de Prophet bajo CV.** Reajustar Prophet por ventana es lento; `cv_windows` por defecto es 3.
- **Tabla ya registrada.** `add_dataframe` rechaza sobrescribir datasets protegidos (`tool.py:1433`). Los nombres
  `<dataframe>_forecast` y `<dataframe>_anomalies` se sobrescriben entre llamadas; no son protegidos.
- **Gobernanza.** Las tools operan sobre frames que `DatasetManager` ya materializó bajo la identidad del llamante;
  no abren fuentes. `explain_change` pasa por el executor del registro de métricas.

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| `statsforecast` | `>=2.0` | Segundo motor de pronóstico (AutoETS, AutoARIMA, AutoTheta, SeasonalNaive), decisión U2. Va en el extra `forecasting` de `ai-parrot-tools`. R2–R5 no lo cubren: el repo solo tiene Prophet, y statsmodels no ofrece selección automática de ETS/ARIMA/Theta con un contrato común |

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M7 | Contribución aditiva en lugar de mix/rate | Exacta solo para métricas de suma | El registro exponga numerador y denominador |
| M4 | Una serie por llamada | Sin panel ni jerarquía | Haya que pronosticar cientos de series |
| M8 | Claves candidatas de una columna, hasta 200 000 filas | No detecta claves compuestas | Un análisis de joins las necesite |
| M10 | Verifier que solo registra | No bloquea respuestas | La tolerancia esté calibrada |
| M6 | Umbral fijo por `sensitivity` | Tres niveles | La evaluación pida ajuste por serie |

---

## Decisions

```yaml
schema_version: 1
document_id: data-analyst-agent
entries:
  - id: analyst-extends-pandas-agent-by-subclass
    statement: DataAnalystAgent amplía PandasAgent por subclase y mixins; parrot/bots/data.py no recibe lógica del analista.
    relation: requires
    about: [bots]
    targets: ["sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent"]
    contradicts: []
    supersedes: []
    rationale: data.py es un punto caliente y lo usan agentes en producción.
    rejected_alternatives: ["Renombrar PandasAgent", "Añadir el bundle analítico a PandasAgent"]
  - id: analytic-figures-come-from-tools
    statement: Todo cálculo estadístico o de pronóstico del analista ocurre en una tool determinista que devuelve sus cifras en ToolResult.metadata; el REPL es vía de escape.
    relation: requires
    about: [tools]
    targets: ["sym:packages/ai-parrot-tools/src/parrot_tools/statistical_tests.py#StatisticalTestsTool"]
    contradicts: []
    supersedes: []
    rationale: El fallo dominante de los agentes de datos es el resultado plausible e incorrecto sin error.
    rejected_alternatives: ["Código libre en el REPL como camino principal", "Un crew de especialistas"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:d508855932d89c9686fc012b96d1de35bf19e30853b40d12973a12e2758f1764 evaluation_digest=sha256:cd0b43611702877c99276b8ac417e12e27229b91f2ca2f87442227316b3b04b7 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:data-analyst-agent#analyst-extends-pandas-agent-by-subclass@1; scope: sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent; message: sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent impacts 127 dependent(s): sym:agents/finance_reporter.py#FinanceReporter, sym:agents/flex_dashboard.py#FlexDashboard, sym:agents/pokemon_finance.py#PokemonFinance, sym:examples/agents/a2ui/a2ui_dashboard_walkthrough.py#A2UIDashboardAgent, sym:examples/agents/a2ui/a2ui_dashboard_walkthrough.py#step1_agent, sym:examples/data/scenario_test.py#main, sym:examples/data/whatif_scenario_e2e.py#main, sym:examples/data/whatif_scenario_e2e.py#stage_agent, sym:packages/ai-parrot-integrations/tests/telegram/test_singleton_tool_manager_scope.py#_SwitchingAgent, sym:packages/ai-parrot-integrations/tests/telegram/test_singleton_tool_manager_scope.py#_agent, sym:packages/ai-parrot-integrations/tests/telegram/test_singleton_tool_manager_scope.py#test_failed_message_leaves_the_shared_agent_alone, sym:packages/ai-parrot-integrations/tests/telegram/test_singleton_tool_manager_scope.py#test_secondary_client_follows_the_user_tools_only_inside_the_message, sym:packages/ai-parrot-integrations/tests/telegram/test_singleton_tool_manager_scope.py#test_timed_out_message_leaves_the_shared_agent_alone, sym:packages/ai-parrot-integrations/tests/telegram/test_singleton_tool_manager_scope.py#test_user_tool_manager_is_invisible_outside_the_message, sym:packages/ai-parrot-server/src/parrot/handlers/agents/data.py#DataAnalystHandler.post, sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#_SwitchingAgent, sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#_agent, sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#_switching_agent, sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#test_failed_turn_leaves_the_shared_agent_alone, sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#test_hitl_resume_runs_with_the_user_tool_manager, sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#test_patch_object_and_del_keep_working, sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#test_task_outliving_the_binding_reads_the_shared_value, sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#test_user_tool_manager_is_invisible_outside_the_request, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#_composite_agent, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#_pandas_agent, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_chat_turn_refused_when_policy_cannot_be_evaluated, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_composite_reads_components_from_the_session_catalog, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_composites_are_rebound_behind_a_dataplane_guard, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_context_catalog_survives_a_deny_all_evaluation, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_datasets_handler_builds_uninstantiated_agent, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_datasets_handler_denied_agent_403, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_datasets_handler_honours_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_default_catalog_keeps_agent_filters_and_new_datasets, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_extra_slugs_survive_a_session_reload, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_hitl_resume_binds_the_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_hitl_resume_without_key_uses_suspended_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_inprocess_repl_clone_drops_base_frames, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_ordinary_turn_does_not_write_turn_records, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_activates_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_clear_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_context_with_extra_slugs, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_invalid_payload_400, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_mixed_body_accepts_tool_branch_keys, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_mixed_tool_failure_leaves_no_dataset_state, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_pbac_action_by_body, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_switch_context_keeps_each_catalog, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_tools_only_unchanged, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_unknown_context_404, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_unknown_key_400, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_pbac_removes_composites_of_denied_datasets, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_pbac_removes_lazy_protected_datasets, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_explicit_context_wins, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_stale_pointer_falls_back, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_turn_serves_dataset_tools_from_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_uses_active_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_refused_patch_leaves_the_session_alone, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_registered_dataset_tools_read_the_bound_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_removing_a_component_drops_joined_rows, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_second_question_during_resume_suspends_the_turn_again, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_session_repl_is_invisible_to_other_callers, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#_agent, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#test_agenttalk_concurrent_sessions_keep_their_dataset_managers, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#test_agenttalk_non_data_turn_after_analytical_has_no_repl, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#test_agenttalk_router_disabled_redirects_registered_tool, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#test_agenttalk_router_session_dataset_manager_attach, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#test_agenttalk_router_session_tools, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#test_agenttalk_session_dataset_manager_never_reaches_shared_repl, sym:packages/ai-parrot/tests/bots/test_intent_router_component_routes.py#TestAskWiring._agent, sym:packages/ai-parrot/tests/bots/test_intent_router_component_routes.py#TestAskWiring.test_explicit_a2ui_mode_keeps_component_hint, sym:packages/ai-parrot/tests/bots/test_intent_router_component_routes.py#TestAskWiring.test_explicit_component_injects_prompt_in_single_llm_call, sym:packages/ai-parrot/tests/bots/test_intent_router_component_routes.py#TestAskWiring.test_explicit_output_mode_wins_over_component_hint, sym:packages/ai-parrot/tests/bots/test_intent_router_component_routes.py#TestAskWiring.test_non_string_component_degrades_without_raising, sym:packages/ai-parrot/tests/bots/test_intent_router_component_routes.py#TestAskWiring.test_unregistered_component_degrades_without_raising, sym:packages/ai-parrot/tests/bots/test_intent_router_component_routes.py#TestDefaultBankAndConfigure.test_configure_keeps_explicit_routing_config, sym:packages/ai-parrot/tests/bots/test_intent_router_component_routes.py#TestDefaultBankAndConfigure.test_configure_resolves_and_forwards_global_and_tenant_banks, sym:packages/ai-parrot/tests/bots/test_internal_llm_call_guard.py#test_pandas_ask_inside_guard_skips_output_mode, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#_agent, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#_routed_agent, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_dataset_catalog_summary_is_bounded, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_concurrent_conversational_and_analytical_turns, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_deferred_tool_policy_denial_ask, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_mixed_entrypoint_isolation, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_router_conversational_skips_tools_and_schema, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_router_data_analysis_injects_dm_tools, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_router_disabled_by_default, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_router_fail_open_on_timeout_and_error, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_router_non_data_tools_omits_dm_tools, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_router_tier0_is_conversational_without_llm, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_router_enabled_defers_data_tools, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_router_preserves_output_overrides, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_router_rejects_unsupported_effective_client, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_router_respects_caller_tool_disable, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_router_short_circuits_for_schema_and_visual_modes, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_router_tier1_arguments_and_history_snippets, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_session_data_tool_scope_overrides_and_restores, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_session_dataset_manager_scope_is_request_local, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_session_dataset_manager_scope_restores_agent_state, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_session_scope_mirrors_and_prophet_are_request_local, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_session_scope_sync_never_writes_shared_state, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_tier0_does_not_capture_analytical_greeting, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_tier0_introduction_with_data_request_is_not_conversational, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_tier0_matches_spec_introductions, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#_router_agent, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#test_pandas_agent_deferred_tool_policy_denial_stream, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#test_prepare_routed_request_returns_request_tool_preparation, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#test_router_disabled_pandas_agent_stream_is_unchanged, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#test_router_streaming_public_entrypoint, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#test_router_streaming_rejects_unsupported_client, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#test_router_streaming_respects_caller_tool_disable, sym:packages/ai-parrot/tests/integration/observability/test_agent_tenant_attribution.py#_run_agent, sym:packages/ai-parrot/tests/integration/observability/test_agent_tenant_attribution.py#test_llm_call_metrics_and_span_carry_agent_and_tenant, sym:packages/ai-parrot/tests/integration/observability/test_agent_tenant_attribution.py#test_missing_tenant_is_unknown_sentinel, sym:packages/ai-parrot/tests/integration/test_flex_dashboard_e2e.py#wired_agent, sym:packages/ai-parrot/tests/memory/agent_memory/test_lifecycle.py#test_pandas_agent_single_lifecycle, sym:packages/ai-parrot/tests/test_pythonrepl_executor.py#TestDedicatedExecutor.test_pandas_agent_forwards_executor_size, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#_pandas, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_pandas_agent_persisted_text_carries_an_output_verdict, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_pandas_agent_persists_through_the_shared_step, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_pandas_agent_refuses_a_deleted_session, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_pandas_agent_save_failure_returns_the_answer_and_is_logged_at_error, sym:packages/ai-parrot/tests/unit/bots/test_flex_dashboard_agent.py#flex_agent, sym:packages/ai-parrot/tests/unit/bots/test_infographic_authoring_mixin.py#_AuthoringAgent, sym:packages/ai-parrot/tests/unit/bots/test_infographic_authoring_mixin.py#agent, sym:packages/ai-parrot/tests/unit/test_skill_turn_wiring.py#test_data_agent_appends_to_cached_prompt_segments, sym:packages/ai-parrot/tests/unit/test_skill_turn_wiring.py#test_data_agent_cleans_skill_after_early_failure, sym:packages/ai-parrot/tests/unit/test_skill_turn_wiring.py#test_data_agent_resets_request_state_on_invalid_tenant, sym:packages/ai-parrot/tests/unit/test_tool_activity_guard.py#test_tool_activity_guard_injected_when_history_contains_tool_activity; inferred: sym:packages/ai-parrot/tests/integration/test_finance_reporter_narrative_e2e.py#wired_agent

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: data-analyst, forecasting, pandas-agent, statistics
- Targets resolved: 2/2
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
    "targets_resolved": 2,
    "targets_total": 2,
    "unmapped_tags": [
      "data-analyst",
      "forecasting",
      "pandas-agent",
      "statistics"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:cd0b43611702877c99276b8ac417e12e27229b91f2ca2f87442227316b3b04b7",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:54446fdc40b260b7967f84d9de368da2cac96a7f9ee57071904904fc8c7d1cec",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent impacts 127 dependent(s): sym:agents/finance_reporter.py#FinanceReporter, sym:agents/flex_dashboard.py#FlexDashboard, sym:agents/pokemon_finance.py#PokemonFinance, sym:examples/agents/a2ui/a2ui_dashboard_walkthrough.py#A2UIDashboardAgent, sym:examples/agents/a2ui/a2ui_dashboard_walkthrough.py#step1_agent, sym:examples/data/scenario_test.py#main, sym:examples/data/whatif_scenario_e2e.py#main, sym:examples/data/whatif_scenario_e2e.py#stage_agent, sym:packages/ai-parrot-integrations/tests/telegram/test_singleton_tool_manager_scope.py#_SwitchingAgent, sym:packages/ai-parrot-integrations/tests/telegram/test_singleton_tool_manager_scope.py#_agent, sym:packages/ai-parrot-integrations/tests/telegram/test_singleton_tool_manager_scope.py#test_failed_message_leaves_the_shared_agent_alone, sym:packages/ai-parrot-integrations/tests/telegram/test_singleton_tool_manager_scope.py#test_secondary_client_follows_the_user_tools_only_inside_the_message, sym:packages/ai-parrot-integrations/tests/telegram/test_singleton_tool_manager_scope.py#test_timed_out_message_leaves_the_shared_agent_alone, sym:packages/ai-parrot-integrations/tests/telegram/test_singleton_tool_manager_scope.py#test_user_tool_manager_is_invisible_outside_the_message, sym:packages/ai-parrot-server/src/parrot/handlers/agents/data.py#DataAnalystHandler.post, sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#_SwitchingAgent, sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#_agent, sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#_switching_agent, sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#test_failed_turn_leaves_the_shared_agent_alone, sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#test_hitl_resume_runs_with_the_user_tool_manager, sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#test_patch_object_and_del_keep_working, sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#test_task_outliving_the_binding_reads_the_shared_value, sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#test_user_tool_manager_is_invisible_outside_the_request, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#_composite_agent, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#_pandas_agent, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_chat_turn_refused_when_policy_cannot_be_evaluated, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_composite_reads_components_from_the_session_catalog, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_composites_are_rebound_behind_a_dataplane_guard, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_context_catalog_survives_a_deny_all_evaluation, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_datasets_handler_builds_uninstantiated_agent, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_datasets_handler_denied_agent_403, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_datasets_handler_honours_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_default_catalog_keeps_agent_filters_and_new_datasets, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_extra_slugs_survive_a_session_reload, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_hitl_resume_binds_the_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_hitl_resume_without_key_uses_suspended_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_inprocess_repl_clone_drops_base_frames, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_ordinary_turn_does_not_write_turn_records, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_activates_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_clear_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_context_with_extra_slugs, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_invalid_payload_400, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_mixed_body_accepts_tool_branch_keys, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_mixed_tool_failure_leaves_no_dataset_state, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_pbac_action_by_body, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_switch_context_keeps_each_catalog, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_tools_only_unchanged, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_unknown_context_404, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_patch_unknown_key_400, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_pbac_removes_composites_of_denied_datasets, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_pbac_removes_lazy_protected_datasets, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_explicit_context_wins, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_stale_pointer_falls_back, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_turn_serves_dataset_tools_from_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_post_uses_active_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_refused_patch_leaves_the_session_alone, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_registered_dataset_tools_read_the_bound_context, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_removing_a_component_drops_joined_rows, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_second_question_during_resume_suspends_the_turn_again, sym:packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py#test_session_repl_is_invisible_to_other_callers, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#_agent, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#test_agenttalk_concurrent_sessions_keep_their_dataset_managers, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#test_agenttalk_non_data_turn_after_analytical_has_no_repl, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#test_agenttalk_router_disabled_redirects_registered_tool, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#test_agenttalk_router_session_dataset_manager_attach, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#test_agenttalk_router_session_tools, sym:packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py#test_agenttalk_session_dataset_manager_never_reaches_shared_repl, sym:packages/ai-parrot/tests/bots/test_intent_router_component_routes.py#TestAskWiring._agent, sym:packages/ai-parrot/tests/bots/test_intent_router_component_routes.py#TestAskWiring.test_explicit_a2ui_mode_keeps_component_hint, sym:packages/ai-parrot/tests/bots/test_intent_router_component_routes.py#TestAskWiring.test_explicit_component_injects_prompt_in_single_llm_call, sym:packages/ai-parrot/tests/bots/test_intent_router_component_routes.py#TestAskWiring.test_explicit_output_mode_wins_over_component_hint, sym:packages/ai-parrot/tests/bots/test_intent_router_component_routes.py#TestAskWiring.test_non_string_component_degrades_without_raising, sym:packages/ai-parrot/tests/bots/test_intent_router_component_routes.py#TestAskWiring.test_unregistered_component_degrades_without_raising, sym:packages/ai-parrot/tests/bots/test_intent_router_component_routes.py#TestDefaultBankAndConfigure.test_configure_keeps_explicit_routing_config, sym:packages/ai-parrot/tests/bots/test_intent_router_component_routes.py#TestDefaultBankAndConfigure.test_configure_resolves_and_forwards_global_and_tenant_banks, sym:packages/ai-parrot/tests/bots/test_internal_llm_call_guard.py#test_pandas_ask_inside_guard_skips_output_mode, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#_agent, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#_routed_agent, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_dataset_catalog_summary_is_bounded, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_concurrent_conversational_and_analytical_turns, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_deferred_tool_policy_denial_ask, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_mixed_entrypoint_isolation, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_router_conversational_skips_tools_and_schema, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_router_data_analysis_injects_dm_tools, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_router_disabled_by_default, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_router_fail_open_on_timeout_and_error, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_router_non_data_tools_omits_dm_tools, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_pandas_agent_router_tier0_is_conversational_without_llm, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_router_enabled_defers_data_tools, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_router_preserves_output_overrides, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_router_rejects_unsupported_effective_client, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_router_respects_caller_tool_disable, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_router_short_circuits_for_schema_and_visual_modes, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_router_tier1_arguments_and_history_snippets, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_session_data_tool_scope_overrides_and_restores, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_session_dataset_manager_scope_is_request_local, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_session_dataset_manager_scope_restores_agent_state, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_session_scope_mirrors_and_prophet_are_request_local, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_session_scope_sync_never_writes_shared_state, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_tier0_does_not_capture_analytical_greeting, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_tier0_introduction_with_data_request_is_not_conversational, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router.py#test_tier0_matches_spec_introductions, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#_router_agent, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#test_pandas_agent_deferred_tool_policy_denial_stream, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#test_prepare_routed_request_returns_request_tool_preparation, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#test_router_disabled_pandas_agent_stream_is_unchanged, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#test_router_streaming_public_entrypoint, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#test_router_streaming_rejects_unsupported_client, sym:packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py#test_router_streaming_respects_caller_tool_disable, sym:packages/ai-parrot/tests/integration/observability/test_agent_tenant_attribution.py#_run_agent, sym:packages/ai-parrot/tests/integration/observability/test_agent_tenant_attribution.py#test_llm_call_metrics_and_span_carry_agent_and_tenant, sym:packages/ai-parrot/tests/integration/observability/test_agent_tenant_attribution.py#test_missing_tenant_is_unknown_sentinel, sym:packages/ai-parrot/tests/integration/test_flex_dashboard_e2e.py#wired_agent, sym:packages/ai-parrot/tests/memory/agent_memory/test_lifecycle.py#test_pandas_agent_single_lifecycle, sym:packages/ai-parrot/tests/test_pythonrepl_executor.py#TestDedicatedExecutor.test_pandas_agent_forwards_executor_size, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#_pandas, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_pandas_agent_persisted_text_carries_an_output_verdict, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_pandas_agent_persists_through_the_shared_step, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_pandas_agent_refuses_a_deleted_session, sym:packages/ai-parrot/tests/unit/bots/test_finalize_persist_turn.py#test_pandas_agent_save_failure_returns_the_answer_and_is_logged_at_error, sym:packages/ai-parrot/tests/unit/bots/test_flex_dashboard_agent.py#flex_agent, sym:packages/ai-parrot/tests/unit/bots/test_infographic_authoring_mixin.py#_AuthoringAgent, sym:packages/ai-parrot/tests/unit/bots/test_infographic_authoring_mixin.py#agent, sym:packages/ai-parrot/tests/unit/test_skill_turn_wiring.py#test_data_agent_appends_to_cached_prompt_segments, sym:packages/ai-parrot/tests/unit/test_skill_turn_wiring.py#test_data_agent_cleans_skill_after_early_failure, sym:packages/ai-parrot/tests/unit/test_skill_turn_wiring.py#test_data_agent_resets_request_state_on_invalid_tenant, sym:packages/ai-parrot/tests/unit/test_tool_activity_guard.py#test_tool_activity_guard_injected_when_history_contains_tool_activity; inferred: sym:packages/ai-parrot/tests/integration/test_finance_reporter_narrative_e2e.py#wired_agent",
      "participants": [
        {
          "decision_id": "adr:spec:data-analyst-agent#analyst-extends-pandas-agent-by-subclass",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:d508855932d89c9686fc012b96d1de35bf19e30853b40d12973a12e2758f1764",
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
    "structural_revision": "sha256:e1968c136795f9612cc75d5e0add65bf8ab127eb8664dc75a4cac6eb89d1a55f",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] **U2 — ¿Prophet ampliado o statsforecast?** — *Resolved in proposal*: statsforecast junto a Prophet, como
  segundo motor detrás del mismo contrato. Landed: M4 (`ForecastTool`, `engine`).
- [x] **U3 — ¿Una feature o dos specs?** — *Resolved in proposal*: dos specs; esta es la B.
- [x] **U4 — ¿El verifier bloquea desde la v1?** — *Resolved in proposal*: la v1 solo registra el veredicto. Landed:
  M10, M11 y criterio de aceptación.
- [x] **Campos de `get_metadata` y de `QueryMetricResult`** — *Resolved in spec*: `QueryMetricResult.rows` lleva solo
  el periodo actual, así que `explain_change` consulta el executor para ambos periodos (M7). `DatasetInfo` no tiene
  columna temporal, frecuencia ni claves (M8).
- [x] **Perfil del sanitizer que usa `PandasAgent`** — *Resolved in spec*: `data_analysis_profile()`
  (`parrot/tools/pythonpandas.py:148`), que no permite statsmodels ni prophet. M9 corrige el prompt.
- [ ] **Q1** — ¿`ForecastTool` sustituye a `prophet_forecast` dentro del analista (como dice esta spec) o conviven las
  dos? Dos tools de pronóstico en el mismo bundle confunden al LLM; por eso se sustituye. — *Owner: Jesus*
- [ ] **Q2** — Licencia y peso de `statsforecast` y numba en la imagen de despliegue. — *Owner: task de M4, antes de
  añadir la dependencia*
- [ ] **Q3** — Cómo se incluyen en el wheel las skills de `bots/studio/skills/`, para replicarlo en
  `bots/analyst/skills/`. — *Owner: task de M12*
- [ ] **Q4** — `explain_change` en `MetricsToolkit` frente a un toolkit aparte. Se eligió el toolkit existente porque
  reutiliza tenant, identidad y executor. — *Owner: Jesus, si prefiere otra ubicación*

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
  - `wiki/bots/data-analyst-agent.md` — create: qué es `DataAnalystAgent`, bundle analítico, skills y sus triggers,
    convención de `metadata["figures"]`, verificación numérica y cómo pasar `MetricsToolkit` o `SemanticLayerToolkit`.
- **API modules**:
  - `parrot.bots.analyst`
  - `parrot_tools.analysis`

---

## Worktree Strategy

- **Isolation**: un worktree de feature para la spec; el engine `sdd-coder` da a cada task su sub-worktree.
- **Module dependency graph**:
  - M3 → M1, M2 (usa `resolve_named_frame`, `select_test`, `adjust_pvalues`).
  - M5 → M1. M6 → M1.
  - M11 → M3, M4, M5, M6, M10, M12 (cablea las tools, el verifier y las skills).
  - M12 → nombres de tool de M3–M7 (solo texto; puede escribirse en paralelo con la tabla de §2).
  - M1, M2, M4, M7, M8, M9 y M10 no dependen de ningún módulo de esta spec y son concurrentes.
- **Shared files**: ninguno entre módulos. `parrot_tools/__init__.py` (registro) lo toca solo M4 junto con M6: sus
  dos entradas van en el task de M6, que depende de M4.
- **Exclusive resources**: `uv.lock` cambia al añadir statsforecast (task de M4, `parallel: false`).
- **Cross-feature dependencies**: FEAT-1020 (`chart-analytic-vocabulary`) fusionada en `dev`: aporta `ChartHint`,
  `add_dataframe(chart_hint=)`, `VizToolkit` y el paquete `parrot_tools.analysis`. M1, M2, M3, M5, M7, M8, M9 y M10
  no la necesitan.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-12 | Jesus Lara | Borrador inicial desde la propuesta FEAT-1019 |
