# TASK-6122: C2 probe records a thinking_level rejection and still runs the sandbox roundtrip

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1h)
**Depends-on**: TASK-6121
**Assigned-to**: agent:sdd-fix:3a96f6fb
**Discovered-from**: `issue:8c3a1fde20ff`

---

## Context

TASK-6121 made `run_managed_agent` forward the client's `thinking_level` into the Antigravity `agent_config`. The
operator's Phase 0 probe re-run (2026-12-05) got
`400 CreateInteractionClientError: Unknown parameter 'thinking_level' at 'agent_config'.` from the Interactions API.
`test_probe_c2_remote_sandbox_roundtrip` always builds `GeminiClient(model=..., thinking_level=THINKING_LEVEL)`, so C2
now errors before the agent runs and never checks the sandbox roundtrip (`c2_remote_sync: "error"`).

**Owner decision (2026-12-05, `/sdd-fix`, issue:8c3a1fde20ff): keep the mapping.** An `effort` on a
`google_antigravity` seat still maps to `thinking_level` and fails its dispatch with the API's 400, the loud fallback
the spec plans (§ Risks, "Whether the managed agent honours `thinking_level` is unverified"). Only the C2 probe is
fixed.

---

## Scope

- `test_antigravity_live.py`:
  - New helper `_is_thinking_level_rejection(exc) -> bool`: true only for a 400 (`_error_summary(exc)["code"]`)
    whose message names `thinking_level` (case-insensitive, also `thinkinglevel`).
  - `test_probe_c2_remote_sandbox_roundtrip`: run the agent once with the level. On a thinking-level rejection,
    record `thinking_level_honoured = False` and `c2_detail["thinking_level_rejected"] = _error_summary(exc)`, clear
    the client's level, and run the same prompt again on the same environment. The roundtrip checks then proceed as
    before. Any other error propagates as today. Without a rejection the existing carried/echoed logic is
    unchanged. The verdict comment documents the three meanings of `false` / `null` / `true`.
- `test_antigravity_review_guards.py`: offline test of the helper.
- Operator: re-run the C2 probe on the host and record the verdict in `sdd/state/FEAT-966/probe-verdict.json`.

**NOT in scope**: `effort.py`, the roster, the dispatcher, `gemini4_agents.py` (owner decision: keep the mapping);
C1 and the agy probe; AC-18's wording.

---

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py` | MODIFY |
| `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py` | MODIFY |
| `sdd/state/FEAT-966/probe-verdict.json` | MODIFY (operator C2 re-run) |

---

## Codebase Contract (Anti-Hallucination)

### Existing Signatures
- `_error_summary(exc) -> dict[str, Any]` returns `{"class", "code"}`; `_is_local_tool_rejection(exc)`, `_is_environment_required(exc)` (`test_antigravity_live.py:115-146`)
- `_merge_verdict(path, **keys)` merges keys into the verdict file atomically (`test_antigravity_live.py:73`)
- `_has_thinking_level(payload)`, `_echoes_thinking_level(raw_response, expected)` (`test_antigravity_live.py:333,338`)
- `test_probe_c2_remote_sandbox_roundtrip(tmp_path)` (`test_antigravity_live.py:365`); `THINKING_LEVEL = "low"` (`:38`)
- `_load_live_module(name)` imports the live module offline (`test_antigravity_review_guards.py:199`)
- `GoogleGenAIClient` keeps the level as the plain attribute `self.thinking_level`, which `_apply_antigravity_client_settings` reads per call (TASK-6121)

### Does NOT Exist
- A `thinking_level` field on the Interactions API's Antigravity `agent_config` (the API answers 400).

---

## Acceptance Criteria

- [x] `_is_thinking_level_rejection` accepts a 400 naming `thinking_level`, and rejects a 400 about another field, a non-400 naming it, and an error without a code
- [x] On a rejection, C2 records `thinking_level_honoured: false` with `c2_detail.thinking_level_rejected` and still runs the roundtrip without a level
- [x] The operator C2 re-run records `c2_remote_sync: "supported"` and `thinking_level_honoured: false` in the committed verdict, and the sandbox is deleted
- [x] `ruff check` clean on the changed files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py -q`
- Operator (host, credentials): `PARROT_TEST_LIVE_ANTIGRAVITY=1 PARROT_LIVE_ANTIGRAVITY_REPORT=<verdict> pytest packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py -k probe_c2 -v`

Run them with every `packages/*/src` of the worktree on `PYTHONPATH`.

---

## Test Specification

In `test_antigravity_review_guards.py`: `test_probe_c2_recognises_thinking_level_rejection`.

---

## Agent Instructions

Implemented by `/sdd-fix issue:8c3a1fde20ff` in a baseline tree at the feature HEAD, then fast-forwarded into the
feature worktree.

---

## Completion Note

**Completed by**: agent:sdd-fix:3a96f6fb (`/sdd-fix issue:8c3a1fde20ff`)
**Date**: 2026-12-05
**Notes**:

Implemented in a baseline tree at the feature HEAD (`ad6454823b`), then fast-forwarded into the feature worktree.
Probe commit `43bfa629f1`; verdict commit `6b96d16310`.

- `_is_thinking_level_rejection(exc)`: a 400 whose message names `thinking_level` / `thinkinglevel`.
- C2 runs the agent once with the level. On that rejection it records `c2_detail.thinking_level_rejected`, clears
  `client.thinking_level` and runs the same prompt again on the same environment. The roundtrip checks then run.
- Offline: `test_antigravity_review_guards.py` + `test_antigravity_live.py` 19 passed, 6 skipped (live gate);
  `ruff check` and `black --check -l 120` clean.
- Live C2 re-run on the host (2026-12-05T03:53Z, gemini-4-neon, 94 s): PASSED. The first call got
  `BadRequestError: Error code: 400 - Unknown parameter 'thinking_level' at 'agent_config'.`; the retry completed the
  roundtrip. The run's verdict was merged into a copy of the committed one and committed: `c2_remote_sync` stays
  `supported`, `thinking_level_honoured` stays `false`, new `c2_detail.thinking_level_rejected`
  (`{class: BadRequestError, code: 400}`) and `thinking_level_sent: true`; the sandbox was deleted. C1 and agy keys are
  unchanged (not re-run in this pass; the earlier full re-run passed both).

Consequence the owner accepted: an `effort` on a `google_antigravity` seat fails each dispatch with this 400 (the
spec's loud fallback). The example roster sets none.

**Deviations from spec**: none
