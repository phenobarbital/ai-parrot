# TASK-6072: OPERATOR — run the Tier 1 live suite and the Tier 2 MCP script; record the evidence

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6067, TASK-6070, TASK-6071
**Assigned-to**: operator (host with provider credentials and the official `agy`)

---

## Context

Spec §2 G6, AC-14, AC-15, AC-17 and §8 Q7 (owner decision: the operator runs the live steps on the host).
**A sandboxed worker cannot complete this task**: no provider credentials, no authenticated `agy`. It runs the
final code — after the `local_tools` decision (TASK-6067) — through both tiers and records wall-clock, tokens and
cost provenance per backend.

---

## Scope

**Ladder**: M9/M10 execution (no code) · runs `test_antigravity_live.py` (TASK-6062/6070) and `scripts/sdd/verify_antigravity_coder_live.py` (TASK-6071)

- Tier 1: run the live pytest suite with opt-in; both backends and the two-seat roster must merge.
- Tier 2: run the script with `--backend both`; reports land under `artifacts/logs/` (git-ignored).
- Paste the per-backend measurement rows and the report paths into the Completion Note.

**NOT in scope**: code changes. A failure caused by code goes back to the owning task on the feature branch
(re-open it or record a ledger issue), then this task is re-run.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|

(No repository files. Evidence goes into this task's Completion Note; reports stay under the git-ignored
`artifacts/logs/`.)

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — this task runs existing tests and a script
```

### Existing Signatures to Use
```text
packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py   gate PARROT_TEST_LIVE_ANTIGRAVITY=1;
  PARROT_LIVE_ANTIGRAVITY_REPORT (verdict / live-rows.json location); PARROT_LIVE_ANTIGRAVITY_API_MODEL,
  PARROT_LIVE_AGY_MODEL (defaults gemini-4-neon / gemini-4-neon-medium)
scripts/sdd/verify_antigravity_coder_live.py --backend both [--native-agy] [--out DIR] [--keep]
  exit 0 = all merged; 1 = a backend failed; 2 = missing prerequisite
.gitignore:286 artifacts/   (reports are never committed)
```

### Does NOT Exist
- ~~a committed live report~~ — never commit `artifacts/`; quote the numbers in the Completion Note

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Run from the feature worktree on the host, with the shared venv active and
  `PYTHONPATH=<wt>/packages/ai-parrot/src:<wt>/packages/ai-parrot-client-google/src`.
- AC-17: no run is aborted because of cost; record whatever cost provenance the rows show (`null` stays `null`).
- Remote sandboxes must be gone afterwards (the dispatcher deletes them in `finally`); confirm.

---

## Implementation Blueprint

### Steps (in order)
1. Tier 1:
   ```bash
   WT="$(pwd)"
   PARROT_TEST_LIVE_ANTIGRAVITY=1 \
   PARROT_LIVE_ANTIGRAVITY_REPORT="$WT/artifacts/logs/feat966-live/verdict.json" \
   PYTHONPATH="$WT/packages/ai-parrot/src:$WT/packages/ai-parrot-client-google/src" \
     pytest "$WT/packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py" -k "lifecycle or roster" -v
   ```
2. Tier 2:
   ```bash
   PYTHONPATH="$WT/packages/ai-parrot/src:$WT/packages/ai-parrot-client-google/src" \
     python "$WT/scripts/sdd/verify_antigravity_coder_live.py" --backend both --out "$WT/artifacts/logs"
   ```
3. Run the Validation Commands (offline sanity after the live run).
4. Fill in the Completion Note.

### FILL IN checklist
- [ ] Completion Note: per backend — outcome, wall_clock_s, input/output tokens, cost_usd, cost_source, cost_coverage
- [ ] Completion Note: Tier 2 report paths and exit code

---

## Acceptance Criteria

- [x] AC-14: each backend merges a real code + pytest task; the two-seat roster run merges both; rows carry the
      six measurement fields
- [x] AC-15: the script ran against a real `parrot mcp-local sdd-coder` over stdio and wrote JSON + Markdown reports
- [x] AC-17: no attempt aborted because of cost
- [x] No remote environment left behind

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_verify_antigravity_script.py -q`

---

## Test Specification

No new tests.

---

## Agent Instructions

1. **Sandboxed worker**: do not attempt this task. Report "TASK-6072 waits for the operator (host credentials)".
2. **Operator**: follow the Steps in the feature worktree on the host, then close with
   `parrot sdd task close TASK-6072 antigravity-agent-sdd-coder verified` (from a worktree, `close_task.sh` with
   absolute paths if the CLI targets the main checkout) and fill in the Completion Note.

---

## Completion Note

**Both tiers passed.**

**Completed by**: operator (live runs); evidence transcribed by the sdd-worker from the operator's output,
`sdd/state/FEAT-966/` and the reports
**Date**: 2026-12-05
**Tier 1**: full live file, 6 passed in 333.14s: probes C1, C2 and A · lifecycle `google_antigravity` ·
lifecycle `google_coding` · two-seat roster. The run used the operator's then-uncommitted test changes.

Rows from `sdd/state/FEAT-966/live-rows.json` (rows 1-2 single-seat lifecycles, rows 3-4 two-seat roster):

| backend | outcome | wall_clock_s | input / output tokens | cost_usd | cost_source | cost_coverage |
|---|---|---|---|---|---|---|
| google_antigravity | completed | 73.987 | 146283 / 1457 | 0.141988 | pricing_table_estimate | model_tokens_only |
| google_coding | completed | 58.739 | 38026 / 2731 | null | quota/unavailable | unknown |
| google_antigravity | completed | 65.362 | 153831 / 1206 | 0.135685 | pricing_table_estimate | model_tokens_only |
| google_coding | completed | 50.449 | 37441 / 2386 | null | quota/unavailable | unknown |

**Defect in these rows, fixed**: both `google_coding` rows have a JSON-schema fragment as `resolved_model`. A later
operator run of the `google_coding` lifecycle passed (57.63s) with the `AgyUsageCodec` fix, and the rows in
`artifacts/logs/feat966-live/live-rows.json` read `gemini-4-neon-medium`. Rows 5-8 of
`sdd/state/FEAT-966/live-rows.json`, appended after the run above (its pytest output was not shared), also read model
names: two rows per backend, all `completed`.

**Probe verdict** (`probe-verdict.json`): `local_tools` supported with a remote environment · `remote_sync` supported,
listing complete, environment deleted · `agy` 1.5.24: the out-of-checkout command was blocked by the sandbox, not by a
hook denial · `thinking_level` not sent. The captured listing replayed offline through
`GoogleAntigravityDispatcher._remote_manifest` (fake downloads) selects the expected files and skips 4 cache files.

**Tier 2, first run**: exit 1, both backends `failed`; reports `artifacts/logs/antigravity-coder-20261205T030344Z.{json,md}`.
Seat totals: `google_antigravity` 146.216s, 224263 / 2291 tokens, $0.23797 estimate; `google_coding` 95.251s,
69043 / 5219 tokens, cost unknown. Each had two completed attempts. Causes, all in the script and since fixed:
no `telemetry_dir`, so the task gate had no validation supervisor and refused to merge; the seeded test under `tests/`
could not import its module under the gate's `pytest` command; the API key was read from the shell environment only.

**Tier 2, second run**: **exit 0**, both backends `merged` with tests passing, one completed attempt each; reports
`artifacts/logs/antigravity-coder-20261205T031307Z.{json,md}`.

| backend | resolved_model | wall_clock_s | input / output tokens | cost_usd | cost_source | cost_coverage |
|---|---|---|---|---|---|---|
| google_antigravity | gemini-4-neon | 66.673 | 143544 / 1065 | 0.134683 | pricing_table_estimate | model_tokens_only |
| google_coding | gemini-4-neon-medium | 45.884 | 35703 / 2908 | null | quota/unavailable | unknown |

**Acceptance**: AC-14, AC-15 and AC-17 are met by the runs above (no attempt was aborted for cost). The operator ran
`test_verify_antigravity_script.py` on the host (9 passed, full merge included); the sdd-worker ran
`test_antigravity_review_guards.py` (18 passed). "No remote environment left behind" is met: after all the runs the
operator listed the account's environments (`environments.list`, API `v1beta`, configured API key) and got
`environments: 0`. The task was first closed as `partial` pending that check and is now `verified`.

**Deviations from spec**: Tier 1 ran the whole live file (probes included) and wrote its evidence to
`sdd/state/FEAT-966/` instead of `artifacts/logs/feat966-live/`.
