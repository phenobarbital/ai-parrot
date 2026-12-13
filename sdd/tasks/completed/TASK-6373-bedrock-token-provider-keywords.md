# TASK-6373: Accept botocore token-provider keywords

**Feature**: FEAT-1015 — Amazon Bedrock fixes — bounded tool loops, botocore key auth, live Nova E2E
**Spec**: `sdd/specs/amazon-bedrock-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement spec §3 M1 and AC9: current botocore passes `signing_name` to a provider that currently accepts no keyword.

## Scope

**Ladder**: R6 · reuses `_StaticBedrockTokenProvider.load_token` — verified: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py:214` · est. ~2 LOC

Accept and ignore arbitrary keyword arguments on `load_token`, retaining return-self behavior and the async frozen-token method. Extend the existing credential test file only; R6 creates no file.

**Parallel**: true
**Parallelism notes**: Independent credential fix. TASK-6374 follows this task because both modify packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py.

**NOT in scope**: files outside the declared table; dependency changes; stream behavior changes;
new provider defaults outside this spec; implementing another task's deliverable.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py` | MODIFY | Token-provider signature and docstring |
| `packages/ai-parrot/tests/clients/test_bedrock_credentials.py` | MODIFY | Keyword and legacy-call regression |

## Codebase Contract (Anti-Hallucination)

Verified against dev during task authoring on 2026-12-11; production edit anchors
match the approved spec. Re-read all target anchors after dependencies land.

### Verified Imports
```python
from typing import Any  # already imported by bedrock.py:45
from parrot.clients.amazon.bedrock import _StaticBedrockTokenProvider  # credentials test:150
```
Both imports are already used; no dependency changes.
### Existing Signatures to Use
- `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py:209`: `_StaticBedrockTokenProvider.__init__(self, token: str) -> None`.
- At :214: `load_token(self) -> _StaticBedrockTokenProvider`; at :218: `async get_frozen_token(self) -> Any`.
- `packages/ai-parrot/tests/clients/test_bedrock_credentials.py:148`: existing async `TestBearerTokenResolution.test_static_token_provider_serves_the_configured_key`, with provider construction at :152.
### Does NOT Exist
- Keyword support on the current `load_token` signature.
- A need for a new authentication class or dependency pin. Do not add either.


## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/clients/test_bedrock_credentials.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#_StaticBedrockTokenProvider",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#_StaticBedrockTokenProvider.load_token",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#_StaticBedrockTokenProvider.__init__",
    "sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py#_StaticBedrockTokenProvider.get_frozen_token",
    "sym:packages/ai-parrot/tests/clients/test_bedrock_credentials.py#TestBearerTokenResolution.test_static_token_provider_serves_the_configured_key"
  ]
}
```

## Delegation Contract

Hashes were computed with sha256sum during task authoring. Refresh this packet
first if either dependency or concurrent edits change a target before execution.

```json
{
  "schema_version": 1,
  "task_id": "TASK-6373",
  "spec_path": "sdd/specs/amazon-bedrock-fixes.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": "packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py",
      "action": "modify",
      "expected_sha256": "4fba518f2237466a76eaf97152dd09ad6353b33b2b7bbffa7205e676e8f637f7",
      "planned_changes": "Token-provider signature and docstring",
      "blocks": [
        "impl-token-provider"
      ]
    },
    {
      "path": "packages/ai-parrot/tests/clients/test_bedrock_credentials.py",
      "action": "modify",
      "expected_sha256": "05b8ec971cd105d23203e4db0488df4cf96bc208806f18392d16779ae4262271",
      "planned_changes": "Keyword and legacy-call regression",
      "blocks": [
        "impl-token-test"
      ]
    }
  ],
  "references": [],
  "implementation_blocks": [
    "impl-token-provider",
    "impl-token-test"
  ],
  "acceptance_criteria": [
    "Both zero-argument and `signing_name=\"bedrock\"` calls return the same provider; arbitrary extra keywords are ignored (AC9).",
    "The existing frozen-token test still passes; only the declared two files change.",
    "Black and ruff pass on modified Python; no package pins or credential-resolution changes."
  ],
  "validation_commands": [
    [
      "pytest",
      "packages/ai-parrot/tests/clients/test_bedrock_credentials.py",
      "-q"
    ]
  ]
}
```

## Implementation Notes

Use the approved spec's §2 and §7 as the behavior contract. Keep changes confined
to the declared files and preserve unrelated edits. Use the existing environment;
never modify the shared .venv, manifests or lockfile. New functions require types
and docstrings. Format modified Python with black (120 columns), then run ruff.
Log verification under artifacts/logs/. Blueprint FILL IN markers are planning
instructions only; no unfinished placeholders may remain in implementation files.

## Implementation Blueprint

### Steps (in order)

1. Replace only the token-loading method signature/docstring — botocore must be able to supply additional keywords without changing the token.
2. Add the focused synchronous regression beside the existing frozen-token test — exercise both old and new SDK call shapes.
3. Run the credential test file and lint the two modified files — no live inference is needed.

### `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py` (MODIFY)
Anchor `    def load_token(self) -> _StaticBedrockTokenProvider:` at :214; occurrences: 1 (verified with `grep -F -c`).
Replace that method with this block, preserving its containing class:
```python id=impl-token-provider
    def load_token(self, **kwargs: Any) -> _StaticBedrockTokenProvider:
        """Return self as the already-loaded token.

        Accept and ignore keywords supplied by botocore >= 1.40.61,
        including signing_name; older versions call without arguments.
        """
        return self
```
**Why**: the existing return value already meets both SDK versions' token contract.

### `packages/ai-parrot/tests/clients/test_bedrock_credentials.py` (MODIFY)
Anchor `        provider = _StaticBedrockTokenProvider("ABSK-TOKEN")` at :152;
occurrences: 1 (verified with `grep -F -c`). Append this method after the
containing test ends at :155, in `TestBearerTokenResolution`:
```python id=impl-token-test
    def test_load_token_accepts_signing_name(self) -> None:
        """Token loading accepts legacy calls and future SDK keywords."""
        from parrot.clients.amazon.bedrock import _StaticBedrockTokenProvider

        provider = _StaticBedrockTokenProvider("ABSK-TOKEN")
        assert provider.load_token() is provider
        assert provider.load_token(signing_name="bedrock") is provider
        assert provider.load_token(signing_name="bedrock", sdk_extra=True) is provider
```
**Why**: direct invocation reproduces the failure even with the older SDK in the shared environment.

### FILL IN checklist
- [ ] No design gaps; recheck both anchors and packet hashes before applying.
- [ ] Preserve every existing credential assertion and async token method.


## Acceptance Criteria

- [ ] Both zero-argument and `signing_name="bedrock"` calls return the same provider; arbitrary extra keywords are ignored (AC9).
- [ ] The existing frozen-token test still passes; only the declared two files change.
- [ ] Black and ruff pass on modified Python; no package pins or credential-resolution changes.

## Validation Commands

- `pytest packages/ai-parrot/tests/clients/test_bedrock_credentials.py -q`

## Test Specification

Add `TestBearerTokenResolution.test_load_token_accepts_signing_name` exactly as above. Existing frozen-token assertions remain unmodified.

## Agent Instructions

1. Implement in the feature worktree provisioned by
   `parrot sdd worktree ensure --slug amazon-bedrock-fixes --feature-id FEAT-1015`.
2. Read the spec and confirm dependencies are done in
   `sdd/tasks/index/amazon-bedrock-fixes.json`.
3. Reverify the Codebase Contract and anchors before editing. Refresh any stale
   delegation packet first; do not invent signatures or broaden file ownership.
4. Update this task's index status to in-progress with its start timestamp.
5. Apply the blueprint and complete its checklist; preserve the non-goals.
6. Run the task validation commands and applicable lint/format checks, saving logs.
7. Commit only declared implementation files.
8. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and
   the exact implementation HEAD. Let it write the Completion Note and move the
   task; do not manually move the task or claim unrun checks passed.
9. Inspect and commit only this task's SDD completion state.

## Completion Note


- Task: TASK-6373
- Feature: amazon-bedrock-fixes
- Implementation SHA: d2abe87fb4696620502eb9de0e53584cf2f39004
- Closed at (UTC): 2026-12-12T01:02:17+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: glm · Backend: nova · Model: zai.glm-4.7-flash · Attempts: 1 · Duration: 38s · Tokens: 298255/1453 |
