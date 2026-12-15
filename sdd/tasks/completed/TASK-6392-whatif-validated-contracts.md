# TASK-6392: Validated WhatIf inputs and curated transform references

**Feature**: FEAT-1021 — What-If Scenario Evolution — P0/P1/P2/P3
**Spec**: `sdd/specs/whatif-scenario-evolution.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (3–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement spec revision 0.2, module M1: Contratos validados P0/P1. Contract verified at `5620fd6bb24646aa1f5b361b51d585c18a98f334`.
These are implementation instructions, not completed feature validation. All normative spec constraints remain binding.

## Scope

**Ladder**: R7 · reuses Pydantic; `WhatIfAction` — `whatif.py:218`; N1/N7 · est. 320 LOC
Module row: serves G0/G1/G5, AC01/AC02/AC19; new work: Modelos y normalización discriminada, referencias y procedencia curada.

Implement all §2 JSON models and WhatIfAction.to_scenario_action; this task validates references structurally but does not execute or authorize curated code.

**NOT in scope**: files outside the table, undeclared public APIs/dependencies, external service writes, or changes to A2UI itself.

**Parallelism**: `parallel: true`. Independent schema entry point; modifies legacy models and creates the canonical contracts. No shared external resource.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/whatif_models.py` | CREATE | Canonical Pydantic JSON contracts |
| `packages/ai-parrot-tools/src/parrot_tools/whatif.py` | MODIFY | Legacy input normalization |
| `packages/ai-parrot-tools/tests/test_whatif_contracts.py` | CREATE | Behavioral tests and independent oracles |

## Codebase Contract (Anti-Hallucination)

Verified current signatures/anchors at `5620fd6bb24646aa1f5b361b51d585c18a98f334`. Planned imports are explicitly labeled; do not claim them present before their owning task lands.

### Verified Imports

```python
from __future__ import annotations  # existing dependency or Python stdlib; spec §7
from pydantic import BaseModel, ConfigDict  # existing dependency or Python stdlib; spec §7
from parrot_tools.whatif_models import ScenarioAction  # planned contract: TASK-6392 creates packages/ai-parrot-tools/src/parrot_tools/whatif_models.py; verify after prerequisites
from pydantic import BaseModel  # existing dependency or Python stdlib; spec §7
import pandas as pd  # existing dependency or Python stdlib; spec §7
import pytest  # existing dependency or Python stdlib; spec §7
from parrot_tools.whatif import WhatIfAction  # verified source: packages/ai-parrot-tools/src/parrot_tools/whatif.py
from parrot_tools.whatif_models import ScenarioDefinition, ScenarioAction, PythonTransformRef  # planned contract: TASK-6392 creates packages/ai-parrot-tools/src/parrot_tools/whatif_models.py; verify after prerequisites
```

### Existing Signatures to Use

- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#DerivedMetric` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:183`
  `class DerivedMetric(BaseModel):`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfAction` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:218`
  `class WhatIfAction(BaseModel):`
  Existing fields: `type: str = Field(description='Type: close_region, exclude_values, adjust_metric, set_value, scale_proportional')`; `target: str`; `parameters: Annotated[Dict, BeforeValidator(validate_dict_or_json)] = Field(default_factory=dict)`.
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfObjective` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:190`
  `class WhatIfObjective(BaseModel):`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfConstraint` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:198`
  `class WhatIfConstraint(BaseModel):`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#validate_dict_or_json` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:206`
  `def validate_dict_or_json(v: Any) -> Dict:`

### Does NOT Exist

- whatif_models.py and all §2 domain models are absent; this task creates them.
- CuratedTransformRegistration belongs to M3 in whatif.py, never to the JSON models module.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/whatif_models.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/whatif.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-tools/tests/test_whatif_contracts.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#DerivedMetric",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfAction",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfObjective",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfConstraint",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#validate_dict_or_json"
  ]
}
```

## Implementation Notes

Use Pydantic v2, strict annotations/docstrings, black (120 columns), and repository Ruff rules. Keep helpers private or excluded from LLM tools. Complete every blueprint gap before delivery; no unfinished placeholders in product or test files.
All new code stays within existing dependencies (§7); no manifest/lock changes. Log technical failures without data rows, code or host paths in user-facing errors.

### Normative model fields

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

## Implementation Blueprint

Blueprint blocks are starting points only. MODIFY blocks show edits to existing classes/functions, never replacement of unrelated members or duplicate class declarations. Fill remaining behavior from the bounded criteria below.

### Steps (in order)

1. Define every model in §2 in the independent models module, with extra=forbid and typed discriminators — this prevents a circular import from models into whatif.
2. Validate field combinations, finite JSON, integer domains, positive limits and temporal boundaries — malformed data must fail before any mutation.
3. Normalize legacy dictionaries/JSON into the same canonical actions, including python_transform name/version/params — unknown keys and malformed JSON must never become an empty object.
4. Preserve the four legacy model exports and add only declared optional fields — valid callers retain their import and input shapes.
5. Test model/dict equivalence, every operation, invalid combinations and JSON-safe results — AC01/AC02/AC19 are observable input contracts.

### `packages/ai-parrot-tools/src/parrot_tools/whatif_models.py` (CREATE)

```python
"""Validated JSON-only WhatIf contracts; no import from whatif."""
from __future__ import annotations
from pydantic import BaseModel, ConfigDict

class RowFilter(BaseModel):
    """RowFilter contract; populate exactly the normative §2 field table below."""
    model_config = ConfigDict(extra="forbid")
    # FILL IN: typed fields and cross-field validators — §2 Data Models, AC01/AC02/AC19.

class MetricDefinition(BaseModel):
    """MetricDefinition contract; populate exactly the normative §2 field table below."""
    model_config = ConfigDict(extra="forbid")
    # FILL IN: typed fields and cross-field validators — §2 Data Models, AC01/AC02/AC19.

class ScenarioAction(BaseModel):
    """ScenarioAction contract; populate exactly the normative §2 field table below."""
    model_config = ConfigDict(extra="forbid")
    # FILL IN: typed fields and cross-field validators — §2 Data Models, AC01/AC02/AC19.

class PythonTransformRef(BaseModel):
    """PythonTransformRef contract; populate exactly the normative §2 field table below."""
    model_config = ConfigDict(extra="forbid")
    # FILL IN: typed fields and cross-field validators — §2 Data Models, AC01/AC02/AC19.

class TransformParameterBinding(BaseModel):
    """TransformParameterBinding contract; populate exactly the normative §2 field table below."""
    model_config = ConfigDict(extra="forbid")
    # FILL IN: typed fields and cross-field validators — §2 Data Models, AC01/AC02/AC19.

class TransformParameterDomain(BaseModel):
    """TransformParameterDomain contract; populate exactly the normative §2 field table below."""
    model_config = ConfigDict(extra="forbid")
    # FILL IN: typed fields and cross-field validators — §2 Data Models, AC01/AC02/AC19.

class TransformProvenance(BaseModel):
    """TransformProvenance contract; populate exactly the normative §2 field table below."""
    model_config = ConfigDict(extra="forbid")
    # FILL IN: typed fields and cross-field validators — §2 Data Models, AC01/AC02/AC19.

class DecisionVariable(BaseModel):
    """DecisionVariable contract; populate exactly the normative §2 field table below."""
    model_config = ConfigDict(extra="forbid")
    # FILL IN: typed fields and cross-field validators — §2 Data Models, AC01/AC02/AC19.

class ExecutionLimits(BaseModel):
    """ExecutionLimits contract; populate exactly the normative §2 field table below."""
    model_config = ConfigDict(extra="forbid")
    # FILL IN: typed fields and cross-field validators — §2 Data Models, AC01/AC02/AC19.

class TemporalConfig(BaseModel):
    """TemporalConfig contract; populate exactly the normative §2 field table below."""
    model_config = ConfigDict(extra="forbid")
    # FILL IN: typed fields and cross-field validators — §2 Data Models, AC01/AC02/AC19.

class ScenarioDefinition(BaseModel):
    """ScenarioDefinition contract; populate exactly the normative §2 field table below."""
    model_config = ConfigDict(extra="forbid")
    # FILL IN: typed fields and cross-field validators — §2 Data Models, AC01/AC02/AC19.

class MetricDelta(BaseModel):
    """MetricDelta contract; populate exactly the normative §2 field table below."""
    model_config = ConfigDict(extra="forbid")
    # FILL IN: typed fields and cross-field validators — §2 Data Models, AC01/AC02/AC19.

class ConstraintEvaluation(BaseModel):
    """ConstraintEvaluation contract; populate exactly the normative §2 field table below."""
    model_config = ConfigDict(extra="forbid")
    # FILL IN: typed fields and cross-field validators — §2 Data Models, AC01/AC02/AC19.

class ScenarioSummary(BaseModel):
    """ScenarioSummary contract; populate exactly the normative §2 field table below."""
    model_config = ConfigDict(extra="forbid")
    # FILL IN: typed fields and cross-field validators — §2 Data Models, AC01/AC02/AC19.
```

**Why**: Canonical Pydantic JSON contracts. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/src/parrot_tools/whatif.py` (MODIFY)

Verified anchor: `class WhatIfDSL:` at `packages/ai-parrot-tools/src/parrot_tools/whatif.py:413`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```python
# MODIFY anchor: class WhatIfDSL:
# occurrences: 1; verified at packages/ai-parrot-tools/src/parrot_tools/whatif.py:413
from parrot_tools.whatif_models import ScenarioAction
from pydantic import BaseModel
class WhatIfAction(BaseModel):
    """Preserve type/target/parameters; validate and normalize only supported operation contracts."""
    def to_scenario_action(self) -> ScenarioAction:
        """Return the canonical action or raise a coded validation error without applying any mutation."""
```

**Why**: Legacy input normalization. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### `packages/ai-parrot-tools/tests/test_whatif_contracts.py` (CREATE)

```python
"""Behavioral acceptance for contracts; complete bounded cases before delivery."""
from __future__ import annotations
import pandas as pd
import pytest
from parrot_tools.whatif import WhatIfAction
from parrot_tools.whatif_models import ScenarioDefinition, ScenarioAction, PythonTransformRef

def test_canonical_and_legacy_actions_validate_identically() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

def test_invalid_operation_json_fields_and_domains_rejected() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.

def test_curated_references_and_bindings_are_json_only() -> None:
    """Verify the independently specified outcome and rejection behavior in the test matrix."""
    # FILL IN: fixtures, invocation and independent assertions — task Test Specification and ACs.
```

**Why**: Behavioral tests and independent oracles. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### FILL IN checklist

- [ ] Define every model in §2 in the independent models module, with extra=forbid and typed discriminators — this prevents a circular import from models into whatif.
- [ ] Validate field combinations, finite JSON, integer domains, positive limits and temporal boundaries — malformed data must fail before any mutation.
- [ ] Normalize legacy dictionaries/JSON into the same canonical actions, including python_transform name/version/params — unknown keys and malformed JSON must never become an empty object.
- [ ] Preserve the four legacy model exports and add only declared optional fields — valid callers retain their import and input shapes.
- [ ] Test model/dict equivalence, every operation, invalid combinations and JSON-safe results — AC01/AC02/AC19 are observable input contracts.
- [ ] Re-verify edited anchors after dependencies, preserve prior implementations and remove every blueprint placeholder.
- [ ] Run the declared task validations and Black/Ruff for changed Python files; retain evidence in artifacts/logs/FEAT-1021/.

## Acceptance Criteria

- [ ] **AC01 (task-owned portion):** desconocidos/JSON inválido/NaN/Inf/parámetros ignorados/lotes parcialmente inválidos se rechazan con código y sin mutar el escenario (F08–F11).
- [ ] **AC02 (task-owned portion):** cada entrada pública normaliza modelos y dicts idénticamente; schema/operaciones/domain/scope no pueden ser inventados por el LLM; ayudas describen campos obligatorios.
- [ ] **AC18 (task-owned portion):** no se añaden archivos públicos, símbolos ni dependencias fuera del contrato de §3/§6/§7; los cuatro bloques P0–P3 están entregados.
- [ ] **AC19 (task-owned portion):** `python_transform` referencia una función host registrada en A2UI por nombre/versión y params tipados; `list_transformers` y todas las vías de invocación aplican allowlist del scope, default deny y revocación. Ningún payload puede registrar/importar/ejecutar código fuente ni elegir el digest.
- [ ] All assigned test cases pass with independent assertions; no mandatory acceptance is skipped, xfailed or satisfied by a mocked solver.
- [ ] Black/Ruff pass for changed Python files; no undeclared public files, symbols or dependencies.

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/test_whatif_contracts.py -q --timeout=45`

## Test Specification

| Assigned behavior | Module | Independent oracle / contract |
|---|---|---|
| `test_whatif_contracts.py`: operaciones, parámetros y JSON inválido | M1 | F08/F09; rechazar desconocidos, extras, NaN/Inf, límites negativos, dominios inválidos y lote parcialmente válido |

## Agent Instructions

1. Implement in the FEAT-1021 feature worktree, provisioned by sdd-start; never on dev. Read `sdd/specs/whatif-scenario-evolution.spec.md` and this task.
2. Confirm dependencies are done in `sdd/tasks/index/whatif-scenario-evolution.json`. Verify source contracts and dependency-created anchors before editing.
3. Modify only declared files; preserve changes from other tasks. This codebase is shared. Report genuine spec gaps rather than inventing public APIs.
4. Complete all blueprint behavior and run Validation Commands with the activated shared environment and appropriate package PYTHONPATH in the worktree. Store logs under artifacts/logs/FEAT-1021/.
5. Commit implementation files only, then use `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; do not manually move the task or claim unrun checks.
6. Commit only the resulting per-spec SDD state. Product implementation and validation remain future work at task-generation time.

## Completion Note

- Task: TASK-6392
- Feature: whatif-scenario-evolution
- Implementation SHA: 4e2fc6a478cc52495f84117c5d7294e38b731393
- Closed at (UTC): 2026-12-13T00:21:48+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 222.5s · Tokens: 3774161 in / 14868 out |
