# TASK-6063: OPERATOR — run the Phase 0 live probe and commit the verdict and agy fixture

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6059, TASK-6062
**Assigned-to**: operator (host with provider credentials and the official `agy`)

---

## Context

Spec §2 "Phase 0 — live probe (gate)" and §8 Q1, Q2, Q7 (owner decision: the operator runs the live steps on the
host). **A sandboxed `sdd-worker` / `sdd-coder` cannot complete this task**: it has no `GEMINI_API_KEY`, no
authenticated `agy`, and no route to the provider. A worker that reaches this task must stop and report it as
waiting for the operator. The API dispatcher (TASK-6066), the `local_tools` bridge (TASK-6067) and the example /
catalog refresh (TASK-6069) wait on what this task commits.

---

## Scope

**Ladder**: M0 execution (no code) · runs `test_antigravity_live.py` from TASK-6062

- Run the probe module with opt-in on the host; write the verdict to `sdd/state/FEAT-966/probe-verdict.json`.
- Move the captured redacted stream to `packages/ai-parrot/tests/flows/dev_loop/fixtures/agy_1_5_24_usage.jsonl`
  and check the redaction by eye.
- Run `agy models` and paste its output into this task's Completion Note (TASK-6069 takes the catalog and example
  ids from there — spec §7: ids come from `agy models`, never from the brainstorm).
- Answer Q1 and Q2 in the Completion Note from the verdict.

**NOT in scope**: any code change. If a probe fails on code (not on the provider), stop and fix it in TASK-6062's
module on the feature branch first.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `sdd/state/FEAT-966/probe-verdict.json` | CREATE | Probe verdict (every key of spec §3 M0) |
| `packages/ai-parrot/tests/flows/dev_loop/fixtures/agy_1_5_24_usage.jsonl` | CREATE | Redacted `agy` stream-json capture |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — this task runs existing tests; it writes no code
```

### Existing Signatures to Use
```python
# packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py (TASK-6062)
#   gate: PARROT_TEST_LIVE_ANTIGRAVITY=1; verdict path: PARROT_LIVE_ANTIGRAVITY_REPORT
#   models: PARROT_LIVE_ANTIGRAVITY_API_MODEL (default gemini-4-neon), PARROT_LIVE_AGY_MODEL (default gemini-4-neon-medium)
#   the A probe writes agy_1_5_24_usage.jsonl next to the verdict file
# packages/ai-parrot/tests/flows/dev_loop/test_agy_usage_codec.py::test_agy_codec_fixture_1_5_24 — skips until the fixture exists
```

### Does NOT Exist
- ~~`sdd/state/FEAT-966/probe-verdict.json`~~ — created here
- ~~`fixtures/agy_1_5_24_usage.jsonl`~~ — created here

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "sdd/state/FEAT-966/probe-verdict.json", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/fixtures/agy_1_5_24_usage.jsonl", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Run from the **feature worktree** on the host, after TASK-6062 is merged into the feature branch.
- `import parrot` changes the working directory (navconfig); always use absolute paths below.
- A probe that fails on auth/network/protocol is a real failure (AC-2): fix the environment and re-run; do not
  hand-edit the verdict.
- Remote sandboxes must be gone afterwards — the probe deletes them in `finally`; confirm in the output.

---

## Implementation Blueprint

### Steps (in order)
1. `cd <feature worktree>` and activate the shared venv (`source <main checkout>/.venv/bin/activate`).
2. Run the probe — *why*: produces the verdict and the stream capture in one go:
   ```bash
   WT="$(pwd)"; mkdir -p "$WT/sdd/state/FEAT-966"
   PARROT_TEST_LIVE_ANTIGRAVITY=1 \
   PARROT_LIVE_ANTIGRAVITY_REPORT="$WT/sdd/state/FEAT-966/probe-verdict.json" \
   PYTHONPATH="$WT/packages/ai-parrot/src:$WT/packages/ai-parrot-client-google/src" \
     pytest "$WT/packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py" -k probe -v
   ```
3. Move the capture — *why*: the codec fixture test (TASK-6059) reads it from `fixtures/`:
   ```bash
   mv "$WT/sdd/state/FEAT-966/agy_1_5_24_usage.jsonl" "$WT/packages/ai-parrot/tests/flows/dev_loop/fixtures/"
   ```
   Open it and confirm: no prompt text, no assistant prose, no absolute home paths, no credentials.
4. `agy --version && agy models` — paste the output into the Completion Note.
5. Run the Validation Commands; commit the two files:
   `sdd: FEAT-966 Phase 0 probe verdict and agy 1.5.24 fixture`; push the feature branch.

### FILL IN checklist
- [ ] Completion Note: `c1_local_tools` verdict (answers Q1: is TASK-6067 built?)
- [ ] Completion Note: `agy_usage_keys` / `agy_cost_keys` (answers Q2)
- [ ] Completion Note: `c2_listing_complete`, `c2_listing_scope`, `c2_hash_source`, `thinking_level_honoured`
- [ ] Completion Note: `agy models` output (ids for TASK-6069)

---

## Acceptance Criteria

- [ ] AC-2: the verdict file exists and carries every key listed in spec §3 M0
- [ ] The fixture is committed, redacted, and `test_agy_codec_fixture_1_5_24` now runs and passes
- [ ] No remote environment left behind
- [ ] Completion Note answers Q1 and Q2 and records `agy models`

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_agy_usage_codec.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py -q`

---

## Test Specification

No new tests. `test_agy_codec_fixture_1_5_24` stops skipping once the fixture lands.

---

## Agent Instructions

1. **Sandboxed worker**: do not attempt this task. Report "TASK-6063 waits for the operator (host credentials)"
   and continue with tasks that do not depend on it.
2. **Operator**: follow the Steps above in the feature worktree on the host, then close with
   `parrot sdd task close TASK-6063 antigravity-agent-sdd-coder verified` (from a worktree, `close_task.sh` with
   absolute paths if the CLI targets the main checkout) and fill in the Completion Note.

---

## Completion Note

**Completed by**: operator (Jesus Lara) · SDD bookkeeping by sdd-worker
**Date**: 2026-12-05
**Verdict**: c1_local_tools=supported · c2_remote_sync=supported · c2_listing_complete=true ·
c2_listing_scope=whole_environment · c2_hash_source=download · thinking_level_honoured=false · agy_cost_keys=[]

**First run**: `agy` 1.5.24. C2 and A passed; C1 failed because `environment=None` is refused
(400 "Missing required field 'environment'") and the probe counted that as `error`. With `environment="remote"`
the local function tool was called (`supported`).
**C2**: c2_remote_sync=supported · c2_listing_complete=true · c2_listing_scope=whole_environment ·
c2_hash_source=download · cleanup=deleted · thinking_level_honoured=false (no level was sent, issue:53717a3f4761)
**Q1 answer**: the managed agent calls client-side function tools with `environment="remote"` (tool called and its
token echoed); `environment=None` is refused. TASK-6067 is built.
**C1 re-run**: passed with the probe revisions the operator made from the Gemini documentation. The C2 and A
verdict values come from the first run, before those revisions.
**Q2 answer**: `agy` reports no cost key. Usage is under `result.usage` and `step_update.usage` with input_tokens,
output_tokens, thinking_tokens, cache_read_tokens, total_tokens.
**Hook check (A)**: the outside marker was not created, but the stream does not show a denial (`denied=null`).
**Fixture**: moved to `fixtures/`; every free-text value is `<redacted>`.
**`agy models` output** (pasted by the operator):

```
gemini-4-neon-high             Gemini 4 Neon (High)
gemini-4-neon-xhigh            Gemini 4 Neon (XHigh)
gemini-4-neon-medium           Gemini 4 Neon (Medium)
gemini-4-neon-low              Gemini 4 Neon (Low)
gemini-4-carbon-medium         Gemini 4 Carbon (Medium)
gemini-4-carbon-high           Gemini 4 Carbon (High)
gemini-4-carbon-low            Gemini 4 Carbon (Low)
gemini-4-hydrogen-high         Gemini 4 Hydrogen (High)
gemini-4-hydrogen-xhigh        Gemini 4 Hydrogen (XHigh)
gemini-4-hydrogen-medium       Gemini 4 Hydrogen (Medium)
gemini-4-hydrogen-low          Gemini 4 Hydrogen (Low)
gemini-pro-orchestrator-neon   Orchestrator (Neon)
gemini-pro-orchestrator        Orchestrator (Carbon)
gemini-pro-orchestrator-argon  Orchestrator (Argon)
claude-opus-5-5-low            Claude Opus 5.5 (Low)
claude-opus-5-5-medium         Claude Opus 5.5 (Medium)
claude-opus-5-5-high           Claude Opus 5.5 (High)
claude-sonnet-5-5-low          Claude Sonnet 5.5 (Low)
claude-sonnet-5-5-medium       Claude Sonnet 5.5 (Medium)
claude-sonnet-5-5-high         Claude Sonnet 5.5 (High)
```

**Deviations from spec**: none
