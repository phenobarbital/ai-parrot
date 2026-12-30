# TASK-6906: Restate research findings in existing wiki pages

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6905
**Assigned-to**: unassigned

## Context

Wiki readers cannot access an operator’s research tree. The shell-prefix results are recorded in the completion note of the native-sandbox-shell-prefix brief’s third task.

## Scope

**Ladder**: R6 · reuses existing `--cases` option and inline evidence · est. ~5 LOC

- Replace citations with the supported observation and keep uncertainty intact so readers can evaluate each claim.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/bots/testing/agentic-e2e.md` | MODIFY | Keep the full-profile limitation |
| `wiki/knowledge/graphindex/core-seams.md` | MODIFY | Explain provider boundaries |
| `wiki/memory/agent-memory.md` | MODIFY | Keep plan requirements accessible |
| `wiki/migration/feat-201-ai-parrot-embeddings.md` | MODIFY | Remove the unavailable research pointer |
| `wiki/outputs/a2ui-system-a-and-interactions.md` | MODIFY | Preserve waiver and filter parity rules |
| `wiki/sdd-tooling/dev_loop/antigravity-coder-seats.md` | MODIFY | Correct the report destination |
| `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md` | MODIFY | Restate both qualification results |
| `wiki/sdd-tooling/sdd/PLATFORM.md` | MODIFY | Correct checkpoint and example paths |
| `wiki/sdd-tooling/sdd/expert-consult.md` | MODIFY | Describe exact consultation and promotion paths |
| `wiki/stores/lancedb-offline-profile.md` | MODIFY | Restate the offline SDK evidence |
| `wiki/stores/lancedb-vector-store.md` | MODIFY | Keep the version and concurrency findings |
| `wiki/wiki/cheatsheet.md` | MODIFY | Explain the charter fields locally |
| `wiki/wiki/sqlite-ledger-concurrency.md` | MODIFY | Keep the measurement and follow-up decision inline |
| `packages/ai-parrot/tests/sdd/test_state_tracking.py` | MODIFY | Check tracked wiki references |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use the existing `from pathlib import Path` and `ROOT` in the state tracking suite. Keep document and source dependencies unchanged.

### Existing Signatures to Use

- `packages/ai-parrot/tests/sdd/test_state_tracking.py:12` — `ROOT`

### Does NOT Exist

- No new wiki page or section is needed for these existing citations. Never fetch ignored material to supply missing facts.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/bots/testing/agentic-e2e.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/knowledge/graphindex/core-seams.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/memory/agent-memory.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/migration/feat-201-ai-parrot-embeddings.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/outputs/a2ui-system-a-and-interactions.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/sdd-tooling/dev_loop/antigravity-coder-seats.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/sdd-tooling/dev_loop/claude-native-sandbox.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/sdd-tooling/sdd/PLATFORM.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/sdd-tooling/sdd/expert-consult.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/stores/lancedb-offline-profile.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/stores/lancedb-vector-store.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/wiki/cheatsheet.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/wiki/sqlite-ledger-concurrency.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_state_tracking.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/sdd/test_state_tracking.py#ROOT"
  ]
}
```

## Implementation Notes

TASK-6905 edits the same test_state_tracking.py suite with the source citation check.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Replace citations with the supported observation and keep uncertainty intact so readers can evaluate each claim.
2. Update consultation paths and qualification results in place. Keep E2E run references and avoid new historical research links.
3. Inspect every listed page for unresolved dependencies and verify bundle navigation and link resolution.

### `wiki/bots/testing/agentic-e2e.md` (MODIFY)

```text
# wiki/bots/testing/agentic-e2e.md:410 · occurrences: 1 (grep -Fc)
# Anchor: 581/research/full-profile.md` for the AC16 measurement
# FILL IN: Describe the unsupported botmanager profile and blocked measurement inline. Leave actual E2E run paths intact.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Keep the full-profile limitation to keep the supporting facts available in a clean checkout.

### `wiki/knowledge/graphindex/core-seams.md` (MODIFY)

```text
# wiki/knowledge/graphindex/core-seams.md:26 · occurrences: 1 (grep -Fc)
# Anchor: the provider seam; the residual cases are listed in `
# FILL IN: Keep the function-local import rule and summarize residual cases only when tracked evidence supports them.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Explain provider boundaries to keep the supporting facts available in a clean checkout.

### `wiki/memory/agent-memory.md` (MODIFY)

```text
# wiki/memory/agent-memory.md:247 · occurrences: 1 (grep -Fc)
# Anchor: [optional plan](https://github.com/phenobarbital/ai-parrot/blob/de3bcddd402222a2be49b1f2cd4c33cd1d44dc5e/
# FILL IN: Restate the optional plan’s required setup and pass conditions without the historical link.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Keep plan requirements accessible to keep the supporting facts available in a clean checkout.

### `wiki/migration/feat-201-ai-parrot-embeddings.md` (MODIFY)

```text
# wiki/migration/feat-201-ai-parrot-embeddings.md:91 · occurrences: 1 (grep -Fc)
# Anchor: - Research audit: [`
# FILL IN: Keep the tracked migration guidance and drop the optional audit link.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Remove the unavailable research pointer to keep the supporting facts available in a clean checkout.

### `wiki/outputs/a2ui-system-a-and-interactions.md` (MODIFY)

```text
# wiki/outputs/a2ui-system-a-and-interactions.md:20 · occurrences: 1 (grep -Fc)
# Anchor: 950/ac18-waiver.md`). Tests that pin the closed state set `ENABLED_FEATURES = frozenset()` explicitly.
# wiki/outputs/a2ui-system-a-and-interactions.md:186 · occurrences: 1 (grep -Fc)
# Anchor: codes, at most one issue per filter, `from` before `to`). See `
# wiki/outputs/a2ui-system-a-and-interactions.md:576 · occurrences: 1 (grep -Fc)
# Anchor: 967/source-parity.md` — the FilterBar v2 contract and source-resolution parity cases.
# FILL IN: Retain the waiver, resolution rules and tracked spec. Remove all three citations.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Preserve waiver and filter parity rules to keep the supporting facts available in a clean checkout.

### `wiki/sdd-tooling/dev_loop/antigravity-coder-seats.md` (MODIFY)

```text
# wiki/sdd-tooling/dev_loop/antigravity-coder-seats.md:90 · occurrences: 1 (grep -Fc)
# Anchor: PARROT_LIVE_ANTIGRAVITY_REPORT="$WT/
# FILL IN: Use an explicit private output path chosen by lifetime and preserve the probe invocation.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Correct the report destination to keep the supporting facts available in a clean checkout.

### `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md` (MODIFY)

```text
# wiki/sdd-tooling/dev_loop/claude-native-sandbox.md:315 · occurrences: 1 (grep -Fc)
# Anchor: `sdd/state/BRIEF-native-sandbox-shell-prefix/prefix-qualification.md`.
# wiki/sdd-tooling/dev_loop/claude-native-sandbox.md:391 · occurrences: 1 (grep -Fc)
# Anchor: 768/native-sandbox-qualification.md`; a CLI or SDK
# FILL IN: On Claude Code 2.1.347, both baseline calls were refused. With the prefix zero of five ordinary calls were refused and imports used the sub-worktree. All three explicit timeout calls were refused once. Both attempted resends ran. Keep the configuration and requalification caveat.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Restate both qualification results to keep the supporting facts available in a clean checkout.

### `wiki/sdd-tooling/sdd/PLATFORM.md` (MODIFY)

```text
# wiki/sdd-tooling/sdd/PLATFORM.md:117 · occurrences: 1 (grep -Fc)
# Anchor: each checkpointed in `sdd/state/<FEAT-ID>/state.json` for resumability:
# wiki/sdd-tooling/sdd/PLATFORM.md:375 · occurrences: 1 (grep -Fc)
# Anchor: 071/`. (Use `/sdd-fromjira NAV-8036` instead if you want a
# FILL IN: Use primary checkout research for state.json and the worked example. Preserve Jira workflow instructions.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Correct checkpoint and example paths to keep the supporting facts available in a clean checkout.

### `wiki/sdd-tooling/sdd/expert-consult.md` (MODIFY)

```text
# wiki/sdd-tooling/sdd/expert-consult.md:31 · occurrences: 1 (grep -Fc)
# Anchor: 4. Writes one `Contribution` per expert: `sdd/state/<FEAT-ID>/contributions/<expert>.json`, or
# wiki/sdd-tooling/sdd/expert-consult.md:59 · occurrences: 1 (grep -Fc)
# Anchor: `.agents/skills/` and `.agent/workflows/`). `/sdd-spec` also promotes `sdd/state/.contributions/<doc-slug>/` to
# FILL IN: Use feature/contributions/run-id or .contributions/doc-slug/run-id under shared research. Triage returned files only. Move only that run without replacing anything. Preserve both on failure and skip empty or scoped results.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Describe exact consultation and promotion paths to keep the supporting facts available in a clean checkout.

### `wiki/stores/lancedb-offline-profile.md` (MODIFY)

```text
# wiki/stores/lancedb-offline-profile.md:11 · occurrences: 1 (grep -Fc)
# Anchor: directly against the real SDK in `
# FILL IN: Describe the verified SDK behavior and keep version constraints intact.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Restate the offline SDK evidence to keep the supporting facts available in a clean checkout.

### `wiki/stores/lancedb-vector-store.md` (MODIFY)

```text
# wiki/stores/lancedb-vector-store.md:22 · occurrences: 1 (grep -Fc)
# Anchor: 542/lancedb-sdk-contract.md` for the full evidence). The
# wiki/stores/lancedb-vector-store.md:102 · occurrences: 1 (grep -Fc)
# Anchor: 542/lancedb-sdk-contract.md` §"Concurrency contract"
# FILL IN: Preserve compatibility pins and duplicate-row evidence without either research link.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Keep the version and concurrency findings to keep the supporting facts available in a clean checkout.

### `wiki/wiki/cheatsheet.md` (MODIFY)

```text
# wiki/wiki/cheatsheet.md:465 · occurrences: 1 (grep -Fc)
# Anchor: 402-supervised-wiki-ingestion/references/charter.example.yaml`)
# FILL IN: Keep the charter location, scope, audience and thresholds without requiring the unpublished example.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Explain the charter fields locally to keep the supporting facts available in a clean checkout.

### `wiki/wiki/sqlite-ledger-concurrency.md` (MODIFY)

```text
# wiki/wiki/sqlite-ledger-concurrency.md:152 · occurrences: 1 (grep -Fc)
# Anchor: - [Measurement report](https://github.com/phenobarbital/ai-parrot/blob/de3bcddd402222a2be49b1f2cd4c33cd1d44dc5e/
# wiki/wiki/sqlite-ledger-concurrency.md:153 · occurrences: 1 (grep -Fc)
# Anchor: - [Follow-up decision](https://github.com/phenobarbital/ai-parrot/blob/de3bcddd402222a2be49b1f2cd4c33cd1d44dc5e/
# FILL IN: Preserve documented measurements, limitations and the persistent-connection decision. Remove both historical research permalinks.
# Update every matching occurrence in this file. Preserve unrelated behavior.
```

**Why** — Keep the measurement and follow-up decision inline to keep the supporting facts available in a clean checkout.

### `packages/ai-parrot/tests/sdd/test_state_tracking.py` (MODIFY)

```python
# packages/ai-parrot/tests/sdd/test_state_tracking.py:43 · occurrences: 1 (grep -Fc)
# Anchor: def test_e2e_plan_path_keeps_dots_in_the_slug()
def test_wiki_references_are_self_contained() -> None:
    """Check the affected wiki paths without reading ignored files."""
    # FILL IN: AC14 bound the check to the wiki files in the table above.
    # Flag stale feature citations, old private permalinks and unresolved research
    # references. Allow E2E run paths, synthetic strings used as input and Jira intents.
    # Report filenames only. Do not scan arbitrary user data.
```

**Why** — Check the affected paths directly so older, unrelated records do not become false positives.

### FILL IN checklist

- [ ] `agentic-e2e.md` — Keep the full-profile limitation. Check AC14 as applicable.
- [ ] `core-seams.md` — Explain provider boundaries. Check AC14 as applicable.
- [ ] `agent-memory.md` — Keep plan requirements accessible. Check AC14 as applicable.
- [ ] `feat-201-ai-parrot-embeddings.md` — Remove the unavailable research pointer. Check AC14 as applicable.
- [ ] `a2ui-system-a-and-interactions.md` — Preserve waiver and filter parity rules. Check AC14 as applicable.
- [ ] `antigravity-coder-seats.md` — Correct the report destination. Check AC14 as applicable.
- [ ] `claude-native-sandbox.md` — Restate both qualification results. Check AC14 as applicable.
- [ ] `PLATFORM.md` — Correct checkpoint and example paths. Check AC14 as applicable.
- [ ] `expert-consult.md` — Describe exact consultation and promotion paths. Check AC14 as applicable.
- [ ] `lancedb-offline-profile.md` — Restate the offline SDK evidence. Check AC14 as applicable.
- [ ] `lancedb-vector-store.md` — Keep the version and concurrency findings. Check AC14 as applicable.
- [ ] `cheatsheet.md` — Explain the charter fields locally. Check AC14 as applicable.
- [ ] `sqlite-ledger-concurrency.md` — Keep the measurement and follow-up decision inline. Check AC14 as applicable.
- [ ] `test_state_tracking.py` — Check tracked wiki references. Check AC14 as applicable.

## Acceptance Criteria

Covers: AC14

- [ ] All listed pages explain their decisions without private links. The measured shell-prefix outcomes and remaining limitations are explicit.
- [ ] Consultation guidance identifies per-run directories and no-replace promotion. Existing E2E output and Jira workflows remain valid.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_state_tracking.py::test_wiki_references_are_self_contained -q`

## Test Specification

Inspect every listed page for unresolved dependencies and verify bundle navigation and link resolution. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6906
- Feature: private-sdd-research
- Implementation SHA: 6b0ce0e7d2290f2ed0e482ba0ec8bbc8d62fbb8b
- Closed at (UTC): 2026-12-30T03:14:34+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 434s · Tokens: n/a |
