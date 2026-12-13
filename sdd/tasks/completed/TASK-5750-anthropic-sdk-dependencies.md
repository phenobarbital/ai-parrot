# TASK-5750: Upgrade Anthropic SDK dependency floor and lock

**Feature**: FEAT-911 — Anthropic SDK upgrade and Claude Fable 5.2 in AnthropicClient
**Spec**: `sdd/specs/anthropic-upgrade.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement spec §3 M1. The declared SDK floor predates Fable 5.2; refresh only the two approved SDK packages.

## Scope

- Raise the anthropic floor to >=2.7.0,<3.0.0, preserve aiohttp/aws extras, and explain the floor in its comment.
- Refresh anthropic to 2.14.x and claude-agent-sdk to 0.2.189 with the repository-pinned uv.
- Preserve the claude-agent-sdk>=0.2.174 floor and every distribution version.

**NOT in scope**: Other FEAT-911 modules, shared AbstractClient changes, unrelated refactors, live provider tests, or default-model changes.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-anthropic/pyproject.toml` | MODIFY | SDK floor and explanatory comment |
| `uv.lock` | MODIFY | Package-scoped generated dependency resolution |

## Codebase Contract (Anti-Hallucination)

Verified against `2d4165d9cc` on `dev`, 2026-11-30. Refresh locations/anchors after dependency tasks land;
preserve their changes. Existing references below are read-only unless listed in the target table.

### Verified Imports

No new Python imports. Existing smoke tests import `AnthropicClient` from `parrot.clients.anthropic` (verified package __init__.py:1).

### Existing Signatures to Use

`packages/ai-parrot-client-anthropic/pyproject.toml:19-20`: anthropic[aiohttp,aws]>=2.3.0,<3.0.0 and claude-agent-sdk>=0.2.174.
The lock has anthropic 2.6.0; it is generated data, never a handwritten implementation.

### Does NOT Exist

- No package version bump is part of this feature.
- No uv pip index versions subcommand is available.

### Exact Contract Symbols

No existing implementation symbols are required; this task changes generated dependency data only.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-client-anthropic/pyproject.toml",
      "action": "MODIFY"
    },
    {
      "path": "uv.lock",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

**Parallelism**: Exclusive: dependency manifest and uv.lock resolution affect the shared dependency environment. No created symbol or fixture from another task is consumed.

Use the shared main-checkout virtualenv without modifying it. In the feature worktree, set
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-anthropic/src:packages/ai-parrot-client-amazon/src`
before validation so changed namespace packages resolve from the worktree. Keep logs under `artifacts/logs/`.
Format changed Python with black (120 columns), lint with ruff, and keep every completed file free of blueprint placeholders.
Blueprint fragments are scoped edits, not replacements for the rest of an existing file.

## Implementation Blueprint

### Steps (in order)

1. Run `uv lock --check` before editing — a stale baseline would absorb unrelated dependency changes; stop and report if it fails.
2. Edit the manifest floor/comment only — the release flow owns package versions.
3. Run `uv lock --upgrade-package anthropic --upgrade-package claude-agent-sdk` — a scoped solve preserves other locked packages.
4. Inspect the lock diff and run `uv lock --check`, then the declared offline regressions — enforce both reproducibility and SDK compatibility.

### `packages/ai-parrot-client-anthropic/pyproject.toml` (MODIFY)

- `"anthropic[aiohttp,aws]>=2.3.0,<3.0.0",` — `packages/ai-parrot-client-anthropic/pyproject.toml:19`; occurrences: 1 (`grep -F -c`).

```toml
# REPLACE the existing two-line comment and dependency string in [project].dependencies:
# 2.x = API version 2026-10-21 (no temperature/top_p/top_k; Bedrock
# backend needs Claude 4.7+). 2.7.0 is the first release whose model
# types include claude-fable-5-2. See AnthropicClient._sanitize_payload_for_model.
"anthropic[aiohttp,aws]>=2.7.0,<3.0.0",
```

**Why**: The minimum release is fixed by the approved spec; the upper major-version bound stays intact.

### `uv.lock` (MODIFY)

- `name = "anthropic"` — `uv.lock:1171`; occurrences: 3 (`grep -F -c`).
- Unique three-line package context starts at `uv.lock:3211` (occurrences: 1), quoted below; ignore the two dependency-reference matches.

```bash
# REGENERATE; do not paste or hand-edit a package block.
# Unique context (one occurrence):
# [[package]]
# name = "anthropic"
# version = "2.6.0"
uv lock --upgrade-package anthropic --upgrade-package claude-agent-sdk
uv lock --check
# FILL IN: review only the two SDK packages, their metadata constraints,
# and required transitive dependency changes against AC-2.
```

**Why**: The anchor name occurs three times (dependency references plus package stanza). The unique package context is [[package]] followed by name = "anthropic" and version = "2.6.0"; only uv may rewrite it.

### FILL IN checklist

- [ ] Inspect the relock for unrelated packages and stop if it broadens beyond AC-2.

## Acceptance Criteria

- [ ] **AC-1**: Manifest declares anthropic[aiohttp,aws]>=2.7.0,<3.0.0; SDK extras and package versions remain unchanged.
- [ ] **AC-2**: uv.lock selects anthropic 2.14.x and claude-agent-sdk 0.2.189, uv lock --check passes, and only their required dependency changes appear.
- [ ] **AC-3**: Existing multiround usage and vision tests pass offline; never uv sync or repair the shared environment from a worktree.

## Validation Commands

- `pytest packages/ai-parrot-client-anthropic/tests/unit/test_claude_multiround_usage.py packages/ai-parrot-client-anthropic/tests/unit/test_vision_parity.py -q`


## Test Specification

Reuse the existing SDK-mocked multiround usage and vision regressions. No new tests are needed for dependency text; inspect resolved versions and use uv lock --check.

## Agent Instructions

1. Use `$sdd-start TASK-5750` in the feature worktree; verify dependencies are done in the per-spec index.
2. Read the spec and refresh this task's contracts against dependency commits before editing.
3. Implement only declared targets, completing all blueprint checklist items and preserving other writers' changes.
4. Run declared validation and every additional acceptance gate; inspect formatting/lint results for changed files.
5. Commit only scoped implementation files. Use `parrot sdd task finalize` with real TaskCompletionEvidence and
   the exact implementation HEAD; let it own the Completion Note and active-to-completed move.
6. Commit finalized SDD state. Do not manually move this task or use legacy close_task.sh.

## Completion Note

**BLOCKED (2026-11-30), not implemented.** Two coder attempts (codex `gpt-5.6-terra`, then `gpt-5.6-sol`)
delivered no change: `uv lock --upgrade-package anthropic --upgrade-package claude-agent-sdk` could not resolve
`pypi.org` from the sandbox, and the uv cache lacked required packages. Both reported that the baseline
`uv lock --check` passed and that they reverted the temporary manifest edit. The orchestrator did not take
attempt 3 (complexity classification `unknown`). The relock needs a host shell with network access
(spec §3: "needs a lockfile relock run by an operator shell, not a writer").
The engine plans this exclusive task alone and first, so TASK-5751..5757 were not dispatched.

**Resolved (2026-11-30).** The operator applied the floor change and ran the scoped relock on the host. The
orchestrator added the blueprint comment line and committed. Checked: the manifest and lock diff touches only the
floor, `anthropic` 2.6.0 → 2.14.0 and `claude-agent-sdk` 0.2.179 → 0.2.189; `uv lock --check --offline` passes;
the two declared test files pass (12 passed).
**Limit:** those tests ran against the shared `.venv` SDKs (anthropic 2.6.0, claude-agent-sdk 0.2.179), so
compatibility with 2.14.0 is not verified.
**Deviation:** closed with `scripts/sdd/close_task.sh`, not `parrot sdd task finalize`: the commit has no coder
attempt, so there is no `review_ref` for the finalizer. Seat: operator + sdd-worker.
