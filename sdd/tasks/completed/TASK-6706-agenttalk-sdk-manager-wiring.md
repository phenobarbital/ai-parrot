# TASK-6706: Mount AgentTalk SDK in BotManager setup

**Feature**: FEAT-1068 — Standalone AgentTalk JavaScript SDK
**Spec**: `sdd/specs/agenttalk-standalone-sdk.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6705
**Assigned-to**: unassigned

## Context

M3 integration portion. BotManager.setup has many callers and receives its own minimal edit.

## Scope

**Ladder**: R7 · reuses server UI startup integration at packages/ai-parrot-server/src/parrot/manager/manager.py:3193 and serving helper from TASK-6705 · est. M3 ~65 LOC shared

- Import new mount directly from serving module and call it in setup beside existing setup_admin_ui before startup. Preserve companion auth SDK mount when present.
- Verify the ordinary BotManager path calls both setup functions even when admin UI is disabled. Run existing admin and AgentTalk SSE regression tests.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | Register the standalone SDK beside SPA setup |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

from ..server.ui import setup_admin_ui (existing packages/ai-parrot-server/src/parrot/manager/manager.py:164); from ..server.ui.serving import setup_agenttalk_sdk (introduced TASK-6705).

### Existing Signatures to Use

packages/ai-parrot-server/src/parrot/manager/manager.py:2803 BotManager.setup; :3193 setup_admin_ui(self.app); packages/ai-parrot-server/src/parrot/server/ui/serving.py:232 existing setup_admin_ui. TASK-6705 introduces setup_agenttalk_sdk(app: web.Application) -> bool.

### Does NOT Exist

Standalone SDK mount call is absent from BotManager.setup.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/manager/manager.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager.setup",
    "sym:packages/ai-parrot-server/src/parrot/server/ui/serving.py#setup_admin_ui"
  ]
}
```

## Implementation Notes

- Follow spec §2–4 exact interfaces, §6 anchors, and §7 patterns.
- Consumes packages/ai-parrot-server/src/parrot/server/ui/serving.py from TASK-6705
- Verify all imports before implementation and finish every blueprint gap.

## Implementation Blueprint

### Steps (in order)

1. Import new mount directly from serving module and call it in setup beside existing setup_admin_ui before startup. Preserve companion auth SDK mount when present. — implement the corresponding spec contract and preserve existing consumers.
2. Verify the ordinary BotManager path calls both setup functions even when admin UI is disabled. Run existing admin and AgentTalk SSE regression tests. — implement the corresponding spec contract and preserve existing consumers.

### `packages/ai-parrot-server/src/parrot/manager/manager.py` (MODIFY)

```py
# occurrences: 1 (verified grep -c 'from ..server.ui import setup_admin_ui' packages/ai-parrot-server/src/parrot/manager/manager.py)
# AFTER import anchor packages/ai-parrot-server/src/parrot/manager/manager.py:164
from ..server.ui.serving import setup_agenttalk_sdk

# occurrences: 1 (verified grep -c 'setup_admin_ui(self.app)' packages/ai-parrot-server/src/parrot/manager/manager.py)
# AFTER — insert below setup_admin_ui(self.app) (verified: packages/ai-parrot-server/src/parrot/manager/manager.py:3193)
        setup_agenttalk_sdk(self.app)
```

**Why** — Register the standalone SDK beside SPA setup; implement the bounded scope and acceptance criteria above.

### FILL IN checklist

- [ ] `packages/ai-parrot-server/src/parrot/manager/manager.py` — complete register the standalone sdk beside spa setup and relevant acceptance criteria.

## Acceptance Criteria

- [ ] AC6: normal BotManager setup mounts SDK independently of SPA/admin toggle.
- [ ] Existing admin UI and AgentTalk SSE regressions pass. Protected API routes retain authorization.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/test_admin_ui_serving.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`

## Test Specification

Regression-only task. Verify call through BotManager setup, with synthetic asset and admin disabled using serving task's fixture; existing regressions cover surrounding API routes.

## Agent Instructions

1. Work in the feature worktree and read the complete spec.
2. Check dependency status, refresh verified contracts and anchors, update task status per SDD workflow.
3. Implement declared files only, complete every blueprint gap, run validation and record evidence in artifacts/logs.
4. Commit scoped changes and close with `parrot sdd task close TASK-6706 agenttalk-standalone-sdk verified`.

## Completion Note


- Task: TASK-6706
- Feature: agenttalk-standalone-sdk
- Implementation SHA: d57713d300caf8deebca65b3e72a04f2cc681f34
- Closed at (UTC): 2026-12-21T18:49:21+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 227.1s · Tokens: n/a |
