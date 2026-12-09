# TASK-6265: Documentation — HITL card decisions and audit recovery

**Feature**: FEAT-995 — HITL manager and channel fixes
**Spec**: `sdd/specs/human-manager-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6260, TASK-6261, TASK-6262, TASK-6263, TASK-6264
**Assigned-to**: unassigned

**Claim actor**: `agent:sdd-fix:77dee2bc`

## Context
Implements specification module M6. The user accepted omission of decision metadata on
non-decision cards and omission of individual attribution for collective outcomes.


## Scope
**Ladder**: R6 · reuses `wiki/integrations/hitl-teams-channel.md:359` · est. 0 non-test LOC.

Update existing Teams and HITL audit wiki pages to describe the implemented behaviors and accepted user choices. Document timeout defaults, non-decision metadata, collective attribution, retry and withdrawal text keys, best-effort serialized card updates, cancellation/child correlation, Telegram in-memory cleanup, and retained malformed audit entries requiring operator recovery. Keep existing public API references and deployment examples accurate.

**NOT in scope**: other ledger issues, new dependencies, installed package edits, changes to consensus
rules, or changing the manager's configured default result. Other agents may change neighboring
code: preserve their work and adapt to the current source, never revert it.

## Files to Create / Modify
| File | Action | Description |
| --- | --- | --- |
| `wiki/integrations/hitl-teams-channel.md` | MODIFY | Update the existing Card and reply texts table and Cancel / Update section |
| `wiki/integrations/hitl-audit.md` | MODIFY | Update existing lifecycle, delivery, and failure/recovery sections |

## Codebase Contract (Anti-Hallucination)
### Verified Imports
No new Python imports; documentation uses verified public references from the spec.
Imports are verified in the spec §6 and the original source/test imports. Any additional import must
be verified before use. Source roots are packages/ai-parrot/src and packages/ai-parrot-integrations/src.
For the stdlib lock map, asyncio.Lock supports weak references (verified in the authoring environment).

### Existing Signatures to Use
No public interfaces. Modify the two existing wiki pages from the techwiki-page conventions.

- Verified attachment: `wiki/integrations/hitl-teams-channel.md:359`, exact anchor `## Cancel / Update` (one occurrence).
- Verified attachment: `wiki/integrations/hitl-audit.md:43`, exact anchor `## Public API` (one occurrence).



### Does NOT Exist
No new public prompt-context model or shared card lock service exists. _prompt_locks,
_card_update_locks and _HitlAuditRedisBackend were absent at planning HEAD; tasks introduce only the
private pieces explicitly assigned above. Teams has no _delivery_ids map. Do not add a package,
public abstraction or dependency to fill an assumed gap.

## Complexity Contract
```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/integrations/hitl-teams-channel.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/integrations/hitl-audit.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes
Depends on TASK-6260 (terminal snapshot), TASK-6261 (Teams rendering), TASK-6262 (cancellation/correlation), TASK-6263 (retry and cleanup), TASK-6264 (transport retention), all behavior documented by these pages.
Preserve async behavior, authentication and durability-before-success. Do not block the event loop.
Use self.logger in production code and Google-style docstrings/type hints. Canonical display metadata
is additive and must not overwrite unrelated action_metadata. Follow the spec's compatibility behavior
for legacy results. No Delegation Contract is supplied; this task takes the normal worker path.

## Implementation Blueprint
### Steps (in order)
1. Reverify each signature and anchor in the current worktree — dependencies may have moved lines.
2. Apply only the declared per-file changes below — preserve existing public behavior outside the issue scope.
3. Add deterministic regressions that exercise the failure or race — tests must fail on the original behavior.
4. Run this task's validation commands, then changed-file black/ruff checks — record results under artifacts/logs/.
5. Finalize using real TaskCompletionEvidence and the implementation HEAD — no manual task-file move.

### `wiki/integrations/hitl-teams-channel.md` (MODIFY)
```markdown
# Anchor: ## Cancel / Update
# verified: wiki/integrations/hitl-teams-channel.md:359; occurrences: 1
# Modify the existing owner around this attachment; preserve current imports/signatures.
# Update the existing Card and reply texts table and Cancel / Update section.
# FILL IN precise examples for reason_withdrawn and reply_retry, metadata eligibility and FIRST_RESPONSE versus collective attribution; describe scope of in-process ordering without promising cross-process exactly-once UI effects.
```
**Why**: Keep the change within the existing component and preserve its established error and resource ownership contracts.

### `wiki/integrations/hitl-audit.md` (MODIFY)
```markdown
# Anchor: ## Public API
# verified: wiki/integrations/hitl-audit.md:43; occurrences: 1
# Modify the existing owner around this attachment; preserve current imports/signatures.
# Update existing lifecycle, delivery, and failure/recovery sections.
# FILL IN cancellation evidence, inherited legacy child correlation, retryability and undecodable-entry recovery; do not claim automatic poison-message deletion or a new DLQ.
```
**Why**: Keep the change within the existing component and preserve its established error and resource ownership contracts.

### FILL IN checklist
- [ ] AC1: Both pages accurately document the final implemented behavior and new text keys.
- [ ] AC2: The pages explain that default result delivery is unchanged, collective decisions have no individual decider, and malformed audit entries remain pending.
- [ ] AC3: The documentation validator passes without introducing unimplemented public APIs.

## Acceptance Criteria
- [ ] AC1: Both pages accurately document the final implemented behavior and new text keys.
- [ ] AC2: The pages explain that default result delivery is unchanged, collective decisions have no individual decider, and malformed audit entries remain pending.
- [ ] AC3: The documentation validator passes without introducing unimplemented public APIs.
- [ ] No changes outside the files listed above; required tests and configured lint checks pass.

## Validation Commands
- `parrot sdd techwiki check --spec sdd/specs/human-manager-fixes.spec.md --root .`

## Test Specification
- Regression 1: Both pages accurately document the final implemented behavior and new text keys.
- Regression 2: The pages explain that default result delivery is unchanged, collective decisions have no individual decider, and malformed audit entries remain pending.
- Regression 3: The documentation validator passes without introducing unimplemented public APIs.
Use the techwiki checker against the finished spec/pages.

## Agent Instructions
Work in FEAT-995's isolated worktree. Activate the shared main-checkout .venv, set
PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-integrations/src, and never uv sync/install.
You are not alone in the codebase: preserve other agents' changes, verify drift and stay in scope.
Stage explicit task-owned paths. Use parrot sdd task finalize with actual completion evidence.
Run the mandatory independent adversarial code review before handoff; do not close ledger issues here.

## Completion Note

- Task: TASK-6265
- Feature: human-manager-fixes
- Implementation SHA: 1a7328fa826ded2f9e3befc3ad23ac6ae8604758
- Closed at (UTC): 2026-12-09T02:52:50+00:00
- Fix commits: 1a7328fa826ded2f9e3befc3ad23ac6ae8604758

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 64s · Tokens: 259294/2646. Review feedback: coder-feedback:b008550741fe4066dc36ab3d |
