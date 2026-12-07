# TASK-6070: Live E2E lifecycle suite (Tier 1) for both Antigravity seats

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6058, TASK-6061, TASK-6062, TASK-6068
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 9 (G6, AC-14). Proof that a real seat can execute a real `sdd-coder` task: the full
`SddCoderToolkit` lifecycle in a `tmp_path` repository, per backend and with both seats in one wave. This task
**writes** the tests into the opt-in live module created by TASK-6062; the operator runs them on the host in
TASK-6072. The offline gate guarantees they skip in every coder and CI run.

---

## Scope

**Ladder**: R7 · reuses `SddCoderToolkit` (`sdd_coder/toolkit.py:81`), live-gate pattern (`test_shell_prefix_live.py:16`) · est. 0 LOC (test module only)

- Append to `test_antigravity_live.py`: a `_mini_feature(tmp_path, tasks)` helper,
  `test_sdd_coder_lifecycle_live[google_antigravity|google_coding]`, `test_both_antigravity_seats_in_one_roster_live`.
- Every row the tests report carries the six measurement fields via `measurement_projection` (TASK-6058).

**NOT in scope**: running the suite (TASK-6072); the MCP stdio script (TASK-6071).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py` | MODIFY | Tier 1 lifecycle tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# Inside test bodies only (module level stays os/pytest/stdlib — AC-1):
from parrot.flows.dev_loop.sdd_coder.toolkit import SddCoderToolkit                       # sdd_coder/toolkit.py:81
from parrot.flows.dev_loop.sdd_coder.telemetry import build_attempt_row, measurement_projection  # :163 + TASK-6058
from parrot.flows.dev_loop.sdd_coder.summary import load_jobs, summarize_job_seats        # sdd_coder/summary.py
```

### Existing Signatures to Use
```python
# sdd_coder/toolkit.py
class SddCoderToolkit(AbstractToolkit):                                     # :81 — auto_open: probes on FIRST tool call
    def __init__(self, *, roster, redis_url=None, worktree_base_path=None, telemetry_dir=None, lint=None,
                 feedback=None, complexity=None, suspension_policy=None, **kwargs)   # :120
    async def coder_begin_execution(self, feature: str, worktree: str, execution_id: str) -> CoderResult        # :468
    async def coder_plan(...)                                                                                    # :313
    async def coder_run_chunk(self, feature: str, worktree: str, task_ids: List[str], execution_id: str)        # :333
    async def coder_wait(...)                                                                                    # :511
    async def coder_merge(self, feature: str, worktree: str, task_id: str, execution_id: str) -> CoderResult    # :349
    async def coder_cleanup(...)                                                                                 # :578
    async def coder_end_execution(self, execution_id: str) -> CoderResult                                       # :483
# How existing offline tests drive the toolkit and build a mini feature repo:
#   packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py, test_background_mcp.py — copy their
#   repo/spec/index/task scaffolding and call order; do NOT invent argument names (read the arg models at toolkit.py:86+)
```

### Does NOT Exist
- ~~`test_sdd_coder_lifecycle_live`~~ — added here
- ~~a fixture repo for live runs~~ — build it in `tmp_path` per test

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Module-level code stays `os` / `pytest` / stdlib — the gate (AC-1) and TASK-6062's guard tests must still pass.
- Prerequisites after opt-in: `google_antigravity` needs `GEMINI_API_KEY`/`GOOGLE_API_KEY`; `google_coding` needs
  the official `agy` and the managed hook in the temp repo (provision with
  `parrot sdd install --host google --portable --path <repo>`, explicit `cwd=`). Missing → `pytest.skip`.
  An auth, network or protocol failure during an attempted run **fails** the test (AC-2/AC-14).
- The mini feature: one task that adds a small function + a passing pytest in the temp repo, with a declared
  `## Files to Create / Modify` table (so fidelity can check it) and a Validation Command.
- Models: `PARROT_LIVE_ANTIGRAVITY_API_MODEL` (default `gemini-4-neon`), `PARROT_LIVE_AGY_MODEL` (default
  `gemini-4-neon-medium`) — reuse the constants TASK-6062 defined.
- Assert: merge outcome `merged`; one attempt row per attempt; `measurement_projection(row)` has
  `wall_clock_s`, `input_tokens`, `output_tokens`, `cost_usd`, `cost_source`, `cost_coverage` keys (values may be
  `None` — AC-14 is about presence, AC-17 about never aborting on cost).
- When `PARROT_LIVE_ANTIGRAVITY_REPORT` is set, append the projected rows to a sibling `live-rows.json` for the
  operator's evidence.

---

## Implementation Blueprint

### Steps (in order)
1. Read `test_toolkit.py` / `test_background_mcp.py` for the offline scaffolding and tool call order.
2. Append the helper and the two tests below.

### `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py` (MODIFY — append)
```python
def _mini_feature(root: Path, tasks: list[dict[str, str]]) -> Path:
    """git-init a one-feature repo (spec, task files, per-spec index) under ``root``; return its path."""
    # FILL IN: scaffolding copied from the offline toolkit tests; each task = one module + one passing test


def _seat(backend: str) -> dict[str, Any]:
    """Roster seat for ``backend`` with the live default model; skips when its prerequisite is absent."""
    # FILL IN: google_antigravity -> _require_api_key(); google_coding -> official agy (resolve_agy/require_official_agy)


@pytest.mark.parametrize("backend", ["google_antigravity", "google_coding"])
async def test_sdd_coder_lifecycle_live(backend: str, tmp_path: Path) -> None:
    """coder_begin_execution -> coder_plan -> coder_run_chunk -> coder_wait -> fidelity + lint -> coder_merge ->
    coder_cleanup -> coder_end_execution on a one-task mini feature (real code + a passing pytest).
    Skips, after opt-in, when the backend's prerequisite (API key / official agy) is absent. An auth, network or
    protocol failure during an attempted run FAILS the test."""
    # FILL IN — bounded by AC-14 and the Key Constraints


async def test_both_antigravity_seats_in_one_roster_live(tmp_path: Path) -> None:
    """Two tasks, two seats, one wave; both merge."""
    # FILL IN — both seats in the roster, both tasks in ONE coder_run_chunk; assert both merged and each row's seat
```

### FILL IN checklist
- [ ] `_mini_feature`, `_seat` — copy offline scaffolding; no invented toolkit arguments
- [ ] two tests — AC-14

---

## Acceptance Criteria

- [ ] AC-14 (code part): with opt-in and prerequisites, each backend merges a real code + pytest task and a
      two-seat run merges both; each row carries the six measurement fields
- [ ] AC-1 still holds: `pytest test_antigravity_live.py` without the flag skips everything; guard tests pass
- [ ] `ruff check` clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py -q`

(Both run offline; the first must report every test skipped.)

---

## Test Specification

`test_sdd_coder_lifecycle_live[google_antigravity]`, `test_sdd_coder_lifecycle_live[google_coding]`,
`test_both_antigravity_seats_in_one_roster_live` (spec §3 M9).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug antigravity-agent-sdd-coder --feature-id FEAT-966`).
2. Confirm TASK-6058, TASK-6061, TASK-6062 and TASK-6068 are `done`.
3. Do NOT run the module with the flag set — the operator does that in TASK-6072.
4. Implement from the blueprint, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-google/src`;
   commit only the listed file.
6. Close with `parrot sdd task close TASK-6070 antigravity-agent-sdd-coder verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-6070
- Feature: antigravity-agent-sdd-coder
- Implementation SHA: 345738ea0bc54a1acd3334a90e3ad65e8c7588ce
- Closed at (UTC): 2026-12-05T01:26:13+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 534.0s · Tokens: n/a |
