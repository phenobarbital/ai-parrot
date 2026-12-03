# TASK-5875: Wire Gemini provider into crew credential resolution

**Feature**: FEAT-937 — Gemini 4 Native Client (GeminiClient)
**Spec**: `sdd/specs/gemini4-carbon-compat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement §3 Module 4 of FEAT-937: Wire Gemini provider into crew credential resolution.
This is one bounded slice of the approved feature. The complete feature remains gated by spec AC 1–AC 9.

## Scope

**Ladder**: R6 · reuses `parrot.clients.google.__all__` — verified: `packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py:8-16`; `parrot.clients` entry points — verified: `packages/ai-parrot-client-google/pyproject.toml:47-50`; `GOOGLE_PROVIDER_KEYS` — verified: `packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py:24` · est. ~20 LOC

- Add gemini to GOOGLE_PROVIDER_KEYS without changing credential precedence — existing crew behavior already handles registered Google provider strings.
- Update the exact-set regression and add gemini provider-string/key-injection coverage using the existing fixture — no client symbol import is needed.
- Retain explicit-key preservation and original-definition immutability tests — adding a provider must not leak or overwrite credentials.

**NOT in scope**: Changes to legacy GoogleGenAIClient or AbstractClient, legacy model migrations,
new dependencies, new public APIs beyond the spec skeletons, or files outside this task table.
Module LOC estimates above are for the whole module, not an allowance per slice.

**Parallelism**: No prerequisite: changes only credentials.py and test_crew_credentials.py; provider-string coverage does not import the future GeminiClient.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py` | MODIFY | Scoped implementation for this deliverable |
| `packages/ai-parrot/tests/bots/flows/crew/test_crew_credentials.py` | MODIFY | Scoped tests for this deliverable |

## Codebase Contract (Anti-Hallucination)

Verified against `4ce9b02b2ce4fc7b6d2501c7bb61971ff03ea9f3` after syncing dev on 2026-12-02. Existing-file anchors were re-counted
with `grep -Fxc`. Future MODIFY targets are explicitly dependency-produced, not claimed as present
on this base; re-read/re-count them after dependencies land and update stale task anchors first.

### Verified Imports

```python
import pytest
from parrot.bots.flows.crew.credentials import GOOGLE_PROVIDER_KEYS, is_google_llm, apply_google_api_key
```

Standard-library imports are runtime-provided. pytest is declared in root pyproject.toml,
Pydantic v2 in packages/ai-parrot/pyproject.toml, and google-genai>=3.6.1 in the Google package
manifest. SDK 3.6.1 was inspected locally. Imports of symbols created by this feature are
prospective contracts from the named prerequisite tasks; they are not existing base symbols.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py:98` — `def is_google_llm(llm: Any, default_provider: Optional[str]='google') -> bool`.
- `packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py:123` — `def apply_google_api_key(agent: Any, api_key: Optional[str]) -> bool`.

### Does NOT Exist

- The gemini provider key is absent before this task. Credential resolution uses existing CREW_AI_KEY plumbing; do not invent CREW_GOOGLE_API_KEY lookup code.
- No changes to `parrot/` at repository root: source belongs under `packages/<dist>/src/`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/bots/flows/crew/test_crew_credentials.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py#is_google_llm",
    "sym:packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py#apply_google_api_key"
  ]
}
```

## Implementation Notes

Follow the exact §3 signatures, field defaults and return types; private implementation helpers
may remain local to the declared module, but no additional public symbol/file/dependency is allowed.
All network operations are async. Use self.logger for client diagnostics without credential/payload
leaks. Complete implementations contain no FILL IN markers or placeholders. Preserve existing tests.


## Implementation Blueprint

### Steps (in order)

1. Add gemini to GOOGLE_PROVIDER_KEYS without changing credential precedence — existing crew behavior already handles registered Google provider strings.
2. Update the exact-set regression and add gemini provider-string/key-injection coverage using the existing fixture — no client symbol import is needed.
3. Retain explicit-key preservation and original-definition immutability tests — adding a provider must not leak or overwrite credentials.

### `packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py` (MODIFY)

```python
# Anchor: GOOGLE_PROVIDER_KEYS: frozenset[str] = frozenset({"google", "gemini-live", "google-compat"})
# occurrences: 1; verified grep -Fxc at packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py:24
# Replace this set definition only.
GOOGLE_PROVIDER_KEYS: frozenset[str] = frozenset({"google", "gemini", "gemini-live", "google-compat"})
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### `packages/ai-parrot/tests/bots/flows/crew/test_crew_credentials.py` (MODIFY)

```python
# Anchor: def test_google_provider_keys_are_the_three_entry_points():
# occurrences: 1; verified grep -Fxc at packages/ai-parrot/tests/bots/flows/crew/test_crew_credentials.py:30
# Rename to four_entry_points and include gemini in the exact expected set.
# Anchor: def test_is_google_llm_strings(value, expected):
# occurrences: 1; verified grep -Fxc at packages/ai-parrot/tests/bots/flows/crew/test_crew_credentials.py:46
# Add gemini and gemini:gemini-4-carbon to this existing parametrization.
def test_apply_injects_for_gemini_without_credential() -> None:
    """Verify the task acceptance criteria with deterministic local fixtures."""
    # FILL IN: assertions and fixtures from Test Specification; no live provider calls.
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py` — complete the scoped behavior and assertions, bounded by the acceptance criteria below.
- [ ] `packages/ai-parrot/tests/bots/flows/crew/test_crew_credentials.py` — complete the scoped behavior and assertions, bounded by the acceptance criteria below.
- [ ] Reverify dependency-produced symbols/anchors before edits; keep all §3 signature defaults unchanged.
- [ ] Remove all blueprint gaps from final code and run the task validation commands.

## Acceptance Criteria

- [ ] GOOGLE_PROVIDER_KEYS contains exactly the four declared Google provider keys.
- [ ] is_google_llm recognizes gemini and gemini:gemini-4-carbon; apply_google_api_key injects the configured crew key and preserves explicit credentials.
- [ ] Task-specific validation passes; Python changes pass black (120 columns) and ruff check.
- [ ] Only declared files change; no unfinished placeholders or regressions to existing APIs (AC 8, AC 9).

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/flows/crew/test_crew_credentials.py -q`

## Test Specification

Reuse crew_key fixture and _FakeAgent. Cover bare/qualified/case-normalized provider strings, no configured crew key, existing api_key, and unchanged llm definition dictionaries. Keep all existing tests.

Run inside the feature worktree with the shared environment activated and
`PYTHONPATH=packages/ai-parrot-client-google/src:packages/ai-parrot/src` so imports select this branch.
Save logs in `artifacts/logs/FEAT-937/` as repository rules require. Never run uv sync in a worktree.
The feature-wide cached contract is separate from this task's own validation commands.

## Agent Instructions

1. Use `$sdd-start TASK-5875` to provision/use the implementation worktree; never implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/gemini4-carbon-compat.json`.
3. Verify imports/signatures/anchors, update the task contract if dependencies changed them, then implement only the declared files.
4. Run this task's validation commands and formatting/lint checks. Stage only scoped files and commit.
5. Finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the exact implementation HEAD;
   inspect and commit the resulting SDD state. Do not manually move the task or write its Completion Note.

## Completion Note


- Task: TASK-5875
- Feature: gemini4-carbon-compat
- Implementation SHA: 743b48d4493b0379844cb4193efc2c2e194a41fc
- Closed at (UTC): 2026-12-02T16:37:55+00:00
- Fix commits: 743b48d4493b0379844cb4193efc2c2e194a41fc

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 241.2s · Tokens: n/a · Feedback: coder-feedback:a3fede6cf320b10469472439 (stale comment, fixed in 743b48d4493b) |
