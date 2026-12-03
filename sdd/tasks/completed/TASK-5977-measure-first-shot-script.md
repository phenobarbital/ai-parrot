# TASK-5977: scripts/a2ui/measure_first_shot.py: opt-in first-shot rate measurement

**Feature**: FEAT-950 — A2UI catalog — System A variants and the interaction vocabulary, authorable by an agent
**Spec**: `sdd/specs/a2ui-catalog-system-a-interactions.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S
**Depends-on**: TASK-5970, TASK-5971, TASK-5972
**Assigned-to**: unassigned

---

## Context

Spec first-shot rate paragraph (Q10): opt-in, manual. The numbers go in the Completion Note of TASK-5979 (gate opening); below 70 % attempt-1 validity on interaction surfaces the guide is revised before the gate opens.

**Spec v0.6 (re-verified against `68161073fa`)**: the measurement is **required enablement evidence** (AC18), still manual and outside deterministic CI.

---

## Scope

**Ladder**: R6 · reuses `generate_envelope` · est. ~80 LOC (script, never in the Validation Contract)

- Create the script: fixed canonical intents (phase 1: E1, E3, E5) × 5 phrasings, filtered to the candidate phase (never penalise phase 1 for overlay/drill requests); `--features` rebinds `ENABLED_FEATURES` for the candidate inside this process only; run `generate_envelope` against a real client chosen by env var; report model/provider, candidate commit, enabled flags, prompt-set hash, counts and rates for attempt 1 and ≤ 3, degradation, stripped props, and the explicit interaction-intent denominator; zero interaction prompts is invalid evidence (non-zero exit). A valid run exits 0; no network at import.
- A `--dry-run` that uses a stub client so the script itself is testable without a model.

**NOT in scope**:
- Any test in the Validation Contract
- Gate opening (TASK-5979 consumes the numbers)

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `scripts/a2ui/measure_first_shot.py` | CREATE | opt-in measurement CLI |
| `packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py` | MODIFY | dry-run smoke test `test_measure_first_shot_dry_run` |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `4cf199b385` on 2026-12-03. Re-verify before use; an anchor whose `grep -c` no longer matches means drift — stop and report.

### Verified Imports
```python
from parrot.outputs.a2ui.producer import generate_envelope, ProducerResult  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/producer.py:56 (ProducerResult); generate_envelope
from parrot.outputs.a2ui.catalog.parrot.guide import build_guide  # TASK-5971
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/outputs/a2ui/producer.py
async def generate_envelope(client, prompt, *, catalog=None, max_attempts=3, model="", system_prompt=None) -> ProducerResult
# ProducerResult: envelope, text, degraded, failure_reason, attempts, warnings (warnings added by TASK-5970)
```

### Does NOT Exist
- ~~a bundled model client in the repo for this script~~ — pick the client by env var; keep the secret out of code
- ~~the script in the Validation Contract~~ — opt-in only

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "scripts/a2ui/measure_first_shot.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/producer.py#generate_envelope",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/producer.py#ProducerResult"
  ]
}
```

---

## Implementation Blueprint

**Steps (in order)**
1. Prompt table.
2. Runner loop and statistics.
3. `--dry-run` stub and a smoke test.

### File scripts/a2ui/measure_first_shot.py (CREATE)
```python
INTENTS = {"cross_filter": [...5 phrasings...], "nested_grouped_table": [...], "kpi_aggregate": [...]}   # FILL IN phrasings
async def run(client, attempts_budget: int = 3) -> dict[str, dict[str, float]]: ...   # FILL IN: per intent {attempt1, within3, degraded, stripped}
def main(argv=None) -> int: ...                                                       # FILL IN: --dry-run uses a stub client; real client from env
```

**FILL IN checklist**
- [ ] phrasings
- [ ] statistics
- [ ] dry-run stub

---

## Acceptance Criteria

- [ ] `--dry-run` prints the full report (all fields above) and exits 0 without network; a candidate set with no interaction prompt exits non-zero.
- [ ] The script itself is not in the Validation Contract (the contract only lists `test_guide.py`, which holds the dry-run test).

## Validation Commands

- `pytest packages/ai-parrot/tests/outputs/a2ui/catalog/test_guide.py::test_measure_first_shot_dry_run -q`

---

## Test Specification

```python
def test_dry_run_exits_zero(capsys):
    assert main(["--dry-run"]) == 0
```

---

## Agent Instructions

1. Work in the feature worktree, never on `base_branch` (`parrot sdd worktree ensure --slug a2ui-catalog-system-a-interactions --feature-id FEAT-950 --spec sdd/specs/a2ui-catalog-system-a-interactions.spec.md --index sdd/tasks/index/a2ui-catalog-system-a-interactions.json`).
2. Read the spec; check every `Depends-on` task is `done` in `sdd/tasks/index/a2ui-catalog-system-a-interactions.json`.
3. Verify the Codebase Contract (imports, signatures, `grep -c` anchors) before writing code; fix the contract first if stale. Use `PYTHONPATH=packages/<dist>/src` for tests; never a full-suite pytest.
4. Mark `in-progress` in the index (set `started_at`), commit only that file.
5. Implement from the blueprint, completing every `# FILL IN:`; never change a signature or path the blueprint fixes.
6. Run the Validation Commands; commit only the files this task lists.
7. Close with `parrot sdd task close TASK-5977 a2ui-catalog-system-a-interactions verified`, fill in the Completion Note, commit the SDD state.

---

## Completion Note

**Completed by**: sdd-worker (sequential fallback; parrot-sdd-coder MCP unavailable)
**Date**: 2026-12-03
**Notes**: scripts/a2ui/measure_first_shot.py: five intents x 5 phrasings filtered to the candidate phase, --features rebinds ENABLED_FEATURES in-process, real client from PARROT_MEASURE_LLM via LLMFactory (lazy import), report with provider/commit/flags/prompt-set hash/attempt1+within3/degraded/stripped and the interaction denominator; exits 2 with no interaction prompts (closed gate included); --dry-run uses an offline stub. test_guide.py holds three dry-run/filter tests (24/24 pass). No live measurement was run. Tests run with a pytest stand-in (PyPI blocked); ruff not run.

**Deviations from spec**: none
