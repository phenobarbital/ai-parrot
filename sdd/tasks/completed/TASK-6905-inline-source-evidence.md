# TASK-6905: Replace private citations in source, tests and examples

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6904
**Assigned-to**: unassigned

## Context

Unpublished notes are cited in shipped metadata, examples, source comments and tests. Preserve facts and qualifications using tracked evidence.

## Scope

**Ladder**: R6 · reuses existing `--cases` option and inline evidence · est. ~5 LOC

- Follow the individual replacements below to remove citations while retaining the behavior each one explained.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dynamics/fsrs.py` | MODIFY | Preserve the FSRS pin and MIT attribution |
| `packages/ai-parrot/src/parrot/auth/token_exchange.py` | MODIFY | Restate the token exchange evidence |
| `packages/ai-parrot/src/parrot/bots/flows/plan/delegate/needle.py` | MODIFY | Explain the extraction refusal |
| `packages/ai-parrot/src/parrot/observability/examples/grafana-dashboards/parrot-usage-cost.json` | MODIFY | Correct dashboard provenance |
| `packages/ai-parrot-client-google/src/parrot/clients/google/budget.py` | MODIFY | Keep budget limits inline |
| `packages/ai-parrot-client-google/src/parrot/clients/google/reel/profiles.py` | MODIFY | Keep the SDK qualification limits |
| `packages/ai-parrot-embeddings/src/parrot/stores/lancedb_concurrency.py` | MODIFY | Explain writer coordination inline |
| `packages/ai-parrot-embeddings/src/parrot/stores/lancedb_models.py` | MODIFY | Retain the hybrid score constraint |
| `packages/ai-parrot-embeddings/tests/test_lancedb_sdk_contract.py` | MODIFY | Make SDK evidence reproducible |
| `packages/ai-parrot-integrations/tests/integrations/msteams/test_msteams_auth_lane.py` | MODIFY | Remove transcript dependency |
| `packages/ai-parrot/tests/memory/dynamics/spikes/s2_storage/__init__.py` | MODIFY | Reference adjacent storage results |
| `packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/REPORT.md` | MODIFY | Explain synthetic trace limits |
| `packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/amendment.md` | MODIFY | Retain the evaluation limitation |
| `packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/test_s3_harness.py` | MODIFY | Align generated evaluation wording |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py` | MODIFY | Describe source-resolution parity locally |
| `packages/ai-parrot/tests/repl_worker/test_cold_start.py` | MODIFY | Keep the probe failure explanation |
| `packages/ai-parrot/tests/unit/bots/conftest.py` | MODIFY | Keep synthetic frame conventions |
| `packages/ai-parrot/tests/unit/observability/test_dashboard_contract.py` | MODIFY | Restate metric provenance |
| `packages/parrot-formdesigner/scripts/calibrate_voice_postprocessors.py` | MODIFY | Update the calibration invocation |
| `examples/agents/a2ui/flex_synthetic_data.py` | MODIFY | Preserve synthetic input conventions |
| `examples/agents/a2ui/linked_e2e/README.md` | MODIFY | Make staging verification reproducible |
| `packages/ai-parrot/tests/sdd/test_state_tracking.py` | MODIFY | Check tracked source references |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use the existing `from pathlib import Path` and `ROOT` in the state tracking suite. Keep document and source dependencies unchanged.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/memory/dynamics/fsrs.py:1` — module `__doc__` only
- `packages/ai-parrot/src/parrot/auth/token_exchange.py:39` — `class TokenExchangeClient`
- `packages/ai-parrot/src/parrot/bots/flows/plan/delegate/needle.py:234` — `async def NeedleDelegate.extract(self, text: str, schema: Union[Type[BaseModel], Dict[str, Any]]) -> Optional[Dict[str, Any]]`
- `packages/ai-parrot-client-google/src/parrot/clients/google/budget.py:1` — module `__doc__` only
- `packages/ai-parrot-client-google/src/parrot/clients/google/reel/profiles.py:27` — `_OMNI_SDK_SOURCE`
- `packages/ai-parrot-embeddings/src/parrot/stores/lancedb_concurrency.py:1` — module `__doc__` only
- `packages/ai-parrot-embeddings/src/parrot/stores/lancedb_models.py:171` — `class LanceDBHybridHit`
- `packages/ai-parrot-embeddings/tests/test_lancedb_sdk_contract.py:1` — module `__doc__` only
- `packages/ai-parrot-integrations/tests/integrations/msteams/test_msteams_auth_lane.py:67` — `def exchange_response_200() -> Dict[str, Any]`
- `packages/ai-parrot/tests/memory/dynamics/spikes/s2_storage/__init__.py:1` — module `__doc__` only
- `packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/test_s3_harness.py:169` — `def test_corpus_evaluation_writes_report() -> None`
- `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py:220` — `def test_source_resolution_parity(filterbar_v2, case)`
- `packages/ai-parrot/tests/repl_worker/test_cold_start.py:1` — module `__doc__` only
- `packages/ai-parrot/tests/unit/bots/conftest.py:1` — module `__doc__` only
- `packages/ai-parrot/tests/unit/observability/test_dashboard_contract.py:56` — `CONFIRMED_PROM_BASES`
- `packages/parrot-formdesigner/scripts/calibrate_voice_postprocessors.py:1` — module `__doc__` only
- `examples/agents/a2ui/flex_synthetic_data.py:1` — module `__doc__` only
- `packages/ai-parrot/tests/sdd/test_state_tracking.py:12` — `ROOT`

### Does NOT Exist

- No private transcript or historic dump is a valid fixture. No new example files are authorized.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/memory/dynamics/fsrs.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/auth/token_exchange.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/bots/flows/plan/delegate/needle.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/observability/examples/grafana-dashboards/parrot-usage-cost.json",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-google/src/parrot/clients/google/budget.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-google/src/parrot/clients/google/reel/profiles.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-embeddings/src/parrot/stores/lancedb_concurrency.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-embeddings/src/parrot/stores/lancedb_models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-embeddings/tests/test_lancedb_sdk_contract.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-integrations/tests/integrations/msteams/test_msteams_auth_lane.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/memory/dynamics/spikes/s2_storage/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/REPORT.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/amendment.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/test_s3_harness.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/repl_worker/test_cold_start.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/bots/conftest.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/observability/test_dashboard_contract.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/scripts/calibrate_voice_postprocessors.py",
      "action": "MODIFY"
    },
    {
      "path": "examples/agents/a2ui/flex_synthetic_data.py",
      "action": "MODIFY"
    },
    {
      "path": "examples/agents/a2ui/linked_e2e/README.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_state_tracking.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/dynamics/fsrs.py#__doc__",
    "sym:packages/ai-parrot/src/parrot/auth/token_exchange.py#TokenExchangeClient",
    "sym:packages/ai-parrot/src/parrot/bots/flows/plan/delegate/needle.py#NeedleDelegate.extract",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/budget.py#__doc__",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/reel/profiles.py#_OMNI_SDK_SOURCE",
    "sym:packages/ai-parrot-embeddings/src/parrot/stores/lancedb_concurrency.py#__doc__",
    "sym:packages/ai-parrot-embeddings/src/parrot/stores/lancedb_models.py#LanceDBHybridHit",
    "sym:packages/ai-parrot-embeddings/tests/test_lancedb_sdk_contract.py#__doc__",
    "sym:packages/ai-parrot-integrations/tests/integrations/msteams/test_msteams_auth_lane.py#exchange_response_200",
    "sym:packages/ai-parrot/tests/memory/dynamics/spikes/s2_storage/__init__.py#__doc__",
    "sym:packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/test_s3_harness.py#test_corpus_evaluation_writes_report",
    "sym:packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py#test_source_resolution_parity",
    "sym:packages/ai-parrot/tests/repl_worker/test_cold_start.py#__doc__",
    "sym:packages/ai-parrot/tests/unit/bots/conftest.py#__doc__",
    "sym:packages/ai-parrot/tests/unit/observability/test_dashboard_contract.py#CONFIRMED_PROM_BASES",
    "sym:packages/parrot-formdesigner/scripts/calibrate_voice_postprocessors.py#__doc__",
    "sym:examples/agents/a2ui/flex_synthetic_data.py#__doc__",
    "sym:packages/ai-parrot/tests/sdd/test_state_tracking.py#ROOT"
  ]
}
```

## Implementation Notes

TASK-6904 writes test_state_tracking.py first. Only the bots conftest docstring changes and no peer loads it.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Follow the individual replacements below to remove citations while retaining the behavior each one explained.
2. Preserve test-only path literals used as data, run-state paths and Jira intents. Keep the FSRS code and licence unchanged.
3. Review all changed lines against the tracked references and rerun the dashboard and FilterBar checks. Check regenerated report wording by inspection.

### `packages/ai-parrot/src/parrot/memory/dynamics/fsrs.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/memory/dynamics/fsrs.py:6 · occurrences: 1 (grep -Fc)
# Anchor: 571/spikes/s1-fsrs-parity/reference``.
# packages/ai-parrot/src/parrot/memory/dynamics/fsrs.py:5 · occurrences: 1 (grep -Fc)
# Anchor: Open Spaced Repetition, licensed under the MIT License.
# FILL IN: Point at packages/ai-parrot/tests/memory/dynamics/spikes/s1_fsrs/reference/ with LICENSE and PIN.md. Keep version and commit.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Preserve the FSRS pin and MIT attribution to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot/src/parrot/auth/token_exchange.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/auth/token_exchange.py:42 · occurrences: 1 (grep -Fc)
# Anchor: 729/poc/exchange_run.transcript.md.
# FILL IN: Describe the tested exchange outcome without a transcript link, identity or token.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Restate the token exchange evidence to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot/src/parrot/bots/flows/plan/delegate/needle.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/bots/flows/plan/delegate/needle.py:238 · occurrences: 1 (grep -Fc)
# Anchor: 590/spike/decision.md`` (TASK-3624) verified only
# FILL IN: Only Needle.complete was verified. Preserve the documented None result for extract.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Explain the extraction refusal to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot/src/parrot/observability/examples/grafana-dashboards/parrot-usage-cost.json` (MODIFY)

```text
# packages/ai-parrot/src/parrot/observability/examples/grafana-dashboards/parrot-usage-cost.json:15 · occurrences: 1 (grep -Fc)
# Anchor: "description": "AI-Parrot LLM usage and cost, sourced from the OTel gen_ai.client.* instrument catalog pushed to parrot-
# FILL IN: Keep OTel instrument names and dashboard queries intact. Update description only.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Correct dashboard provenance to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot-client-google/src/parrot/clients/google/budget.py` (MODIFY)

```python
# packages/ai-parrot-client-google/src/parrot/clients/google/budget.py:3 · occurrences: 1 (grep -Fc)
# Anchor: Frozen by the TASK-3519 research spike (``
# FILL IN: Preserve the listed measured limits and remove the inaccessible research citation.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Keep budget limits inline to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot-client-google/src/parrot/clients/google/reel/profiles.py` (MODIFY)

```python
# packages/ai-parrot-client-google/src/parrot/clients/google/reel/profiles.py:28 · occurrences: 1 (grep -Fc)
# Anchor: "google-genai 2.23.0 offline introspection (
# FILL IN: Retain the offline SDK version and the unverified duration and MIME caveat.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Keep the SDK qualification limits to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot-embeddings/src/parrot/stores/lancedb_concurrency.py` (MODIFY)

```python
# packages/ai-parrot-embeddings/src/parrot/stores/lancedb_concurrency.py:5 · occurrences: 1 (grep -Fc)
# Anchor: 542/lancedb-sdk-contract.md``): a
# FILL IN: Preserve the duplicate-row observation and coordination rationale.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Explain writer coordination inline to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot-embeddings/src/parrot/stores/lancedb_models.py` (MODIFY)

```python
# packages/ai-parrot-embeddings/src/parrot/stores/lancedb_models.py:181 · occurrences: 1 (grep -Fc)
# Anchor: # TASK-3057's gate evidence (
# FILL IN: The pinned SDK exposes the fused score only. Keep the existing model unchanged.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Retain the hybrid score constraint to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot-embeddings/tests/test_lancedb_sdk_contract.py` (MODIFY)

```python
# packages/ai-parrot-embeddings/tests/test_lancedb_sdk_contract.py:8 · occurrences: 1 (grep -Fc)
# Anchor: 542/lancedb-sdk-contract.md`` (TASK-3057). Run with:
# FILL IN: Point to the checks in this suite and retain its invocation.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Make SDK evidence reproducible to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot-integrations/tests/integrations/msteams/test_msteams_auth_lane.py` (MODIFY)

```python
# packages/ai-parrot-integrations/tests/integrations/msteams/test_msteams_auth_lane.py:30 · occurrences: 1 (grep -Fc)
# Anchor: 729/poc/ (the recorded 200 exchange run).
# FILL IN: Keep the successful exchange observation without copying private input.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Remove transcript dependency to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot/tests/memory/dynamics/spikes/s2_storage/__init__.py` (MODIFY)

```python
# packages/ai-parrot/tests/memory/dynamics/spikes/s2_storage/__init__.py:6 · occurrences: 1 (grep -Fc)
# Anchor: 571/spikes/s2-concurrent-storage/`` for owner review).
# FILL IN: Keep the adjacent report, metrics and amendment references only.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Reference adjacent storage results to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/REPORT.md` (MODIFY)

```text
# packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/REPORT.md:68 · occurrences: 1 (grep -Fc)
# Anchor: - No coder-review/coder-feedback ledger data or episodic-store dumps were available in this worktree to mine real traces
# FILL IN: State the absence of real traces and preserve sample counts without a private location.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Explain synthetic trace limits to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/amendment.md` (MODIFY)

```text
# packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/amendment.md:72 · occurrences: 1 (grep -Fc)
# Anchor: `sdd/state/**/*.jsonl` review log, no episodic-store backend snapshot) to mine real outcomes
# FILL IN: Explain the unavailable review log without a private glob.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Retain the evaluation limitation to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/test_s3_harness.py` (MODIFY)

```python
# packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/test_s3_harness.py:196 · occurrences: 1 (grep -Fc)
# Anchor: "this worktree to mine real traces (no sdd/state ledger sqlite plane, no episodic backend "
# FILL IN: Keep generated report text consistent with the tracked synthetic-data limitation.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Align generated evaluation wording to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py` (MODIFY)

```python
# packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py:221 · occurrences: 1 (grep -Fc)
# Anchor: 967/source-parity.md). Provisional until TASK-6098 records them
# FILL IN: Keep the existing parity case semantics and provisional status.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Describe source-resolution parity locally to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot/tests/repl_worker/test_cold_start.py` (MODIFY)

```python
# packages/ai-parrot/tests/repl_worker/test_cold_start.py:5 · occurrences: 1 (grep -Fc)
# Anchor: 518/findings/F016-probe-death-spiral-under-load.md`):
# FILL IN: Remove the findings link and retain the load-related failure mechanism.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Keep the probe failure explanation to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot/tests/unit/bots/conftest.py` (MODIFY)

```python
# packages/ai-parrot/tests/unit/bots/conftest.py:5 · occurrences: 1 (grep -Fc)
# Anchor: 517/source.md``: currency strings, the three date-grain
# FILL IN: Change only the module docstring. Preserve all fixtures and the existing spelling conventions.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Keep synthetic frame conventions to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot/tests/unit/observability/test_dashboard_contract.py` (MODIFY)

```python
# packages/ai-parrot/tests/unit/observability/test_dashboard_contract.py:51 · occurrences: 1 (grep -Fc)
# Anchor: # Verified verbatim renderings from
# FILL IN: Keep the verified metric spellings and OTel rendering rules unchanged.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Restate metric provenance to keep the supporting facts available in a clean checkout.

### `packages/parrot-formdesigner/scripts/calibrate_voice_postprocessors.py` (MODIFY)

```python
# packages/parrot-formdesigner/scripts/calibrate_voice_postprocessors.py:6 · occurrences: 1 (grep -Fc)
# Anchor: 653/calibration --llm google:gemini-2.5-flash \
# FILL IN: Use a caller-supplied output directory or private shared research for durable results.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Update the calibration invocation to keep the supporting facts available in a clean checkout.

### `examples/agents/a2ui/flex_synthetic_data.py` (MODIFY)

```python
# examples/agents/a2ui/flex_synthetic_data.py:5 · occurrences: 1 (grep -Fc)
# Anchor: conventions, the `catagory` typo — sourced from `
# FILL IN: Document currency, grain and legacy spelling locally without a private source.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Preserve synthetic input conventions to keep the supporting facts available in a clean checkout.

### `examples/agents/a2ui/linked_e2e/README.md` (MODIFY)

```text
# examples/agents/a2ui/linked_e2e/README.md:78 · occurrences: 1 (grep -Fc)
# Anchor: 611/findings/F020-staging-slug-definitions.md`. That includes the
# FILL IN: Replace both findings references with the procedure, observed behavior and sanitized evidence requirements. Preserve E2E run output.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Make staging verification reproducible to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot/tests/sdd/test_state_tracking.py` (MODIFY)

```python
# packages/ai-parrot/tests/sdd/test_state_tracking.py:43 · occurrences: 1 (grep -Fc)
# Anchor: def test_e2e_plan_path_keeps_dots_in_the_slug()
def test_source_references_are_self_contained() -> None:
    """Check the affected source paths without reading ignored files."""
    # FILL IN: AC14 bound the check to the source files in the table above.
    # Flag stale feature citations, old private permalinks and unresolved research
    # references. Allow E2E run paths, synthetic strings used as input and Jira intents.
    # Report filenames only. Do not scan arbitrary user data.
```

**Why** — Check the affected paths directly so older, unrelated records do not become false positives.

### FILL IN checklist

- [ ] `fsrs.py` — Preserve the FSRS pin and MIT attribution. Check AC14, AC17 as applicable.
- [ ] `token_exchange.py` — Restate the token exchange evidence. Check AC14, AC17 as applicable.
- [ ] `needle.py` — Explain the extraction refusal. Check AC14, AC17 as applicable.
- [ ] `parrot-usage-cost.json` — Correct dashboard provenance. Check AC14, AC17 as applicable.
- [ ] `budget.py` — Keep budget limits inline. Check AC14, AC17 as applicable.
- [ ] `profiles.py` — Keep the SDK qualification limits. Check AC14, AC17 as applicable.
- [ ] `lancedb_concurrency.py` — Explain writer coordination inline. Check AC14, AC17 as applicable.
- [ ] `lancedb_models.py` — Retain the hybrid score constraint. Check AC14, AC17 as applicable.
- [ ] `test_lancedb_sdk_contract.py` — Make SDK evidence reproducible. Check AC14, AC17 as applicable.
- [ ] `test_msteams_auth_lane.py` — Remove transcript dependency. Check AC14, AC17 as applicable.
- [ ] `__init__.py` — Reference adjacent storage results. Check AC14, AC17 as applicable.
- [ ] `REPORT.md` — Explain synthetic trace limits. Check AC14, AC17 as applicable.
- [ ] `amendment.md` — Retain the evaluation limitation. Check AC14, AC17 as applicable.
- [ ] `test_s3_harness.py` — Align generated evaluation wording. Check AC14, AC17 as applicable.
- [ ] `test_conformance_filterbar.py` — Describe source-resolution parity locally. Check AC14, AC17 as applicable.
- [ ] `test_cold_start.py` — Keep the probe failure explanation. Check AC14, AC17 as applicable.
- [ ] `conftest.py` — Keep synthetic frame conventions. Check AC14, AC17 as applicable.
- [ ] `test_dashboard_contract.py` — Restate metric provenance. Check AC14, AC17 as applicable.
- [ ] `calibrate_voice_postprocessors.py` — Update the calibration invocation. Check AC14, AC17 as applicable.
- [ ] `flex_synthetic_data.py` — Preserve synthetic input conventions. Check AC14, AC17 as applicable.
- [ ] `README.md` — Make staging verification reproducible. Check AC14, AC17 as applicable.
- [ ] `test_state_tracking.py` — Check tracked source references. Check AC14, AC17 as applicable.

## Acceptance Criteria

Covers: AC14, AC17

- [ ] No affected source, metadata or example needs unpublished files. No old-state permalinks replace them.
- [ ] The FSRS reference resolves to the tracked licence and pin. Runtime logic, fixture values and existing qualification limits remain unchanged.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_state_tracking.py::test_source_references_are_self_contained -q`

## Test Specification

Review all changed lines against the tracked references and rerun the dashboard and FilterBar checks. Check regenerated report wording by inspection. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6905
- Feature: private-sdd-research
- Implementation SHA: f754674249e336083a921efce9b4e365faec8cea
- Closed at (UTC): 2026-12-30T03:05:17+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py :: command=pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py -q :: prerequisite=unsandboxed host shell |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 465s · Tokens: n/a |
