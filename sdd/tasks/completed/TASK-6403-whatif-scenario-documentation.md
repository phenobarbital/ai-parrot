# TASK-6403: Documentation — wiki/tools/whatif_scenarios.md

**Feature**: FEAT-1021 — What-If Scenario Evolution — P0/P1/P2/P3
**Spec**: `sdd/specs/whatif-scenario-evolution.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2–3h)
**Depends-on**: TASK-6392, TASK-6393, TASK-6394, TASK-6395, TASK-6396, TASK-6397, TASK-6398, TASK-6399, TASK-6400
**Assigned-to**: unassigned

## Context

Implement spec revision 0.2, module M11: Documentación. Contract verified at `5620fd6bb24646aa1f5b361b51d585c18a98f334`.
These are implementation instructions, not completed feature validation. All normative spec constraints remain binding.

## Scope

**Ladder**: R6 · reuses `wiki/tools/whatif_scenarios.md:5` · est. 0 LOC
Module row: serves AC17; new work: Actualizar la página existente.

Exactly one documentation task for §10's required page, consuming all documented product deliverables. No runtime or test-file modifications.

**NOT in scope**: files outside the table, undeclared public APIs/dependencies, external service writes, or changes to A2UI itself.

**Parallelism**: `parallel: true`. Documents models from TASK-6392, metrics from TASK-6393, actions/curated registration from TASK-6394, solve from TASK-6395, state/discovery from TASK-6396, runtime from TASK-6397, projection from TASK-6398, analyses from TASK-6399, and integration from TASK-6400. Test-only acceptance is not a documented-symbol dependency.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/tools/whatif_scenarios.md` | MODIFY | Update the existing page to the technical wiki template and final public APIs |

## Codebase Contract (Anti-Hallucination)

Verified current signatures/anchors at `5620fd6bb24646aa1f5b361b51d585c18a98f334`. Planned imports are explicitly labeled; do not claim them present before their owning task lands.

### Verified Imports

```python
# Documentation only; no executable imports.
```

### Existing Signatures to Use

- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:413`
  `class WhatIfDSL:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#MetricsCalculator` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:242`
  `class MetricsCalculator:`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioResult` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:113`
  `class ScenarioResult:`
  Existing fields: `scenario_name: str`; `base_df: pd.DataFrame`; `result_df: pd.DataFrame`; `actions: List[Action]`; `optimizer: 'ScenarioOptimizer'`; `calculator: 'MetricsCalculator'`.
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfTool` — `packages/ai-parrot-tools/src/parrot_tools/whatif.py:973`
  `class WhatIfTool(AbstractTool):`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit` — `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:169`
  `class WhatIfToolkit(AbstractToolkit):`
- `sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#integrate_whatif_toolkit` — `packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py:1173`
  `def integrate_whatif_toolkit(agent, dataset_manager: Optional[Any]=None, pandas_tool: Optional[Any]=None) -> WhatIfToolkit:`
- `sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#TransformerRegistry.register` — `packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py:104`
  `def TransformerRegistry.register(self, name: str, func: TransformerFunc, *, requires_columns: dict[str, list[str]] | None=None, description: str='', params_schema: dict[str, Any] | None=None) -> RegisteredTransformer:`

### Does NOT Exist

- The current page describes six tools and formula code execution; those are legacy descriptions to replace.
- No new wiki page, registry or plugin module is required.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/tools/whatif_scenarios.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfDSL",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#MetricsCalculator",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#ScenarioResult",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif.py#WhatIfTool",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#WhatIfToolkit",
    "sym:packages/ai-parrot-tools/src/parrot_tools/whatif_toolkit.py#integrate_whatif_toolkit",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/recipes/transformers.py#TransformerRegistry.register"
  ]
}
```

## Implementation Notes

Use Pydantic v2, strict annotations/docstrings, black (120 columns), and repository Ruff rules. Keep helpers private or excluded from LLM tools. Complete every blueprint gap before delivery; no unfinished placeholders in product or test files.
All new code stays within existing dependencies (§7); no manifest/lock changes. Log technical failures without data rows, code or host paths in user-facing errors.

## Implementation Blueprint

Blueprint blocks are starting points only. MODIFY blocks show edits to existing classes/functions, never replacement of unrelated members or duplicate class declarations. Fill remaining behavior from the bounded criteria below.

### Steps (in order)

1. Update the existing page using sdd/templates/techwiki-page.md, retaining its title and adding summary/API/configuration/examples/gotchas/related sections — documentation belongs in the declared page.
2. Document modes, canonical models/operations, metrics, scopes, revisions, limits and ten tools against implemented signatures — explain deliberate legacy validation/ID changes.
3. Add aggregate and employee payroll examples, calendar/stock/flow assumptions, seeded analysis and bounded search — use the spec's independent numeric examples.
4. Provide a complete curated recipe with Pydantic params, real A2UI registration, module factory, contextual allowlist, discovery, version changes and bindings — do not imply a built-in payroll transform or hostile-code sandbox.
5. Link generated API references using ref:module and repository files via commit-pinned URLs — no raw source paths masquerading as wiki links.
6. Run the spec-scoped techwiki check and retain evidence — no new product symbols or separate documentation task.

### `wiki/tools/whatif_scenarios.md` (MODIFY)

Verified anchor: `# What-If Scenario Analysis` at `wiki/tools/whatif_scenarios.md:5`; occurrences: 1 (`grep -Fxc` on the exact line).
Edit the specified members/imports around this class or function; retain all unrelated code. Re-check after dependencies, because line numbers will move.

```markdown
---
title: "What If Scenario Analysis"
summary: Simulate and optimize scoped dataframe scenarios with explicit metrics and trusted curated transforms.
---

# What-If Scenario Analysis

## Purpose
<!-- FILL IN: counterfactual data changes, separate feasibility/optimality and preservation of the baseline. -->

## Public API
- [WhatIfDSL and curated host registration](ref:parrot_tools.whatif)
- [WhatIfToolkit and integration](ref:parrot_tools.whatif_toolkit)
- [Validated contracts](ref:parrot_tools.whatif_models)
- [Process runtime](ref:parrot_tools.whatif_runtime)
- [Temporal projection](ref:parrot_tools.whatif_temporal)

## Configuration & Parameters
<!-- FILL IN: ten tools, trusted providers, scope, limits, models and migration per §2/§3/§7. -->

## Usage Examples
<!-- FILL IN: working aggregate/employee payroll, curated factory/allowlist/params/version/bindings, temporal and seed recipes. -->

## Gotchas
<!-- FILL IN: numeric undefined values, composition, revisions, resource limits, in-memory retention, no security sandbox. -->

## Related
<!-- FILL IN: valid wiki links and commit-pinned source links; follow sdd/templates/techwiki-page.md. -->
```

**Why**: Update the existing page to the technical wiki template and final public APIs. This preserves the module's declared ownership and interfaces; complete behavior under this task's acceptance/test contracts.

### FILL IN checklist

- [ ] Update the existing page using sdd/templates/techwiki-page.md, retaining its title and adding summary/API/configuration/examples/gotchas/related sections — documentation belongs in the declared page.
- [ ] Document modes, canonical models/operations, metrics, scopes, revisions, limits and ten tools against implemented signatures — explain deliberate legacy validation/ID changes.
- [ ] Add aggregate and employee payroll examples, calendar/stock/flow assumptions, seeded analysis and bounded search — use the spec's independent numeric examples.
- [ ] Provide a complete curated recipe with Pydantic params, real A2UI registration, module factory, contextual allowlist, discovery, version changes and bindings — do not imply a built-in payroll transform or hostile-code sandbox.
- [ ] Link generated API references using ref:module and repository files via commit-pinned URLs — no raw source paths masquerading as wiki links.
- [ ] Run the spec-scoped techwiki check and retain evidence — no new product symbols or separate documentation task.
- [ ] Re-verify edited anchors after dependencies, preserve prior implementations and remove every blueprint placeholder.
- [ ] Run the declared task validations and Black/Ruff for changed Python files; retain evidence in artifacts/logs/FEAT-1021/.

## Acceptance Criteria

- [ ] **AC17 (task-owned portion):** página §10 actualizada; `parrot sdd techwiki check --spec sdd/specs/whatif-scenario-evolution.spec.md --root .` valida los entregables documentales.
- [ ] **AC18 (task-owned portion):** no se añaden archivos públicos, símbolos ni dependencias fuera del contrato de §3/§6/§7; los cuatro bloques P0–P3 están entregados.
- [ ] **AC19 (task-owned portion):** `python_transform` referencia una función host registrada en A2UI por nombre/versión y params tipados; `list_transformers` y todas las vías de invocación aplican allowlist del scope, default deny y revocación. Ningún payload puede registrar/importar/ejecutar código fuente ni elegir el digest.
- [ ] **AC21 (task-owned portion):** hijo spawn reconstruye registros autorizados, verifica versión/digest/contrato y ejecuta bajo timeout/cancelación; tras fallo libera capacidad y no publica resultados tardíos. El contrato no presenta procesos como sandbox de código no confiable.
- [ ] **AC22 (task-owned portion):** params/referencias versionan la definición; código/contrato/entorno forman parte de procedencia y caché. Cambio de digest bajo la misma versión falla, versión retirada no hace fallback, y históricos permanecen legibles sin reejecutar código.
- [ ] **AC23 (task-owned portion):** optimización/sensibilidad/Monte Carlo validan bindings y dominios declarados, ejecutan una sola secuencia por candidato/muestra sin acumulación y conservan semillas/procedencia. Proyección curada reproduce 17.400 y analizar un resultado no duplica contrataciones.
- [ ] All assigned test cases pass with independent assertions; no mandatory acceptance is skipped, xfailed or satisfied by a mocked solver.
- [ ] Black/Ruff pass for changed Python files; no undeclared public files, symbols or dependencies.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/whatif-scenario-evolution.spec.md --root .`

## Test Specification

The spec-scoped techwiki runner checks the actual declared documentation page and API references. Keep examples consistent with the final implementation and the 12/36,000, integer n=2 and temporal 17,400 oracles. Do not run unrelated generic documentation tests as a substitute.

## Agent Instructions

1. Implement in the FEAT-1021 feature worktree, provisioned by sdd-start; never on dev. Read `sdd/specs/whatif-scenario-evolution.spec.md` and this task.
2. Confirm dependencies are done in `sdd/tasks/index/whatif-scenario-evolution.json`. Verify source contracts and dependency-created anchors before editing.
3. Modify only declared files; preserve changes from other tasks. This codebase is shared. Report genuine spec gaps rather than inventing public APIs.
4. Complete all blueprint behavior and run Validation Commands with the activated shared environment and appropriate package PYTHONPATH in the worktree. Store logs under artifacts/logs/FEAT-1021/.
5. Commit implementation files only, then use `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; do not manually move the task or claim unrun checks.
6. Commit only the resulting per-spec SDD state. Product implementation and validation remain future work at task-generation time.

## Completion Note

- Task: TASK-6403
- Feature: whatif-scenario-evolution
- Implementation SHA: c2ed8beedbb26be5058d9534c5a03ac2049010c3
- Closed at (UTC): 2026-12-13T03:35:16+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 462.4s · Tokens: 333627 in / 33082 out |
