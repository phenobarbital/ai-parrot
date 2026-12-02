# TASK-5877: Documentation — wiki/clients/gemini4-client.md

**Feature**: FEAT-937 — Gemini 4 Native Client (GeminiClient)
**Spec**: `sdd/specs/gemini4-carbon-compat.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5876
**Assigned-to**: unassigned

## Context

Implement §10 required documentation of FEAT-937: Documentation — wiki/clients/gemini4-client.md.
This is one bounded slice of the approved feature. The complete feature remains gated by spec AC 1–AC 9.

## Scope

Required documentation deliverable declared in spec §10 (not an additional implementation module).

- Use sdd/templates/techwiki-page.md sections and valid ref: links to implemented public symbols — techwiki resolves those references.
- Document exact active-model/default/thinking and credential behavior found after all dependencies land — do not repeat stale assumptions from the spec prose.
- Provide complete async examples for public construction, multimodal/structured tools, continuation recovery, background lifecycle and managed sandbox operations — users need runnable workflows.
- Explain foreground continuation costs, partial-error metadata, nonterminal continuation events and unsupported Argon/legacy models — make operational boundaries explicit.
- Run the required techwiki checker and remove every blueprint comment — no additional index/config/page edits are in scope.

**NOT in scope**: Changes to legacy GoogleGenAIClient or AbstractClient, legacy model migrations,
new dependencies, new public APIs beyond the spec skeletons, or files outside this task table.
Module LOC estimates above are for the whole module, not an allowance per slice.

**Parallelism**: TASK-5876 supplies the public exports and entry point documented here; its transitive dependencies include every symbol-creating task (TASK-5865 through TASK-5874) and crew credential wiring TASK-5875.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/clients/gemini4-client.md` | CREATE | Scoped documentation for this deliverable |

## Codebase Contract (Anti-Hallucination)

Verified against `4ce9b02b2ce4fc7b6d2501c7bb61971ff03ea9f3` after syncing dev on 2026-12-02. Existing-file anchors were re-counted
with `grep -Fxc`. Future MODIFY targets are explicitly dependency-produced, not claimed as present
on this base; re-read/re-count them after dependencies land and update stale task anchors first.

### Verified Imports

```python
from parrot.clients.factory import LLMFactory
# Public GeminiClient/enums/IO imports are supplied by TASK-5876.
```

Standard-library imports are runtime-provided. pytest is declared in root pyproject.toml,
Pydantic v2 in packages/ai-parrot/pyproject.toml, and google-genai>=3.6.1 in the Google package
manifest. SDK 3.6.1 was inspected locally. Imports of symbols created by this feature are
prospective contracts from the named prerequisite tasks; they are not existing base symbols.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/clients/factory.py:257` — `def LLMFactory.create(llm: str, model_args: Optional[Dict[str, Any]]=None, tool_manager: Optional[Any]=None, **kwargs) -> AbstractClient`.
- `packages/ai-parrot/src/parrot/clients/factory.py:224` — `def LLMFactory.list_models(provider: str) -> Dict[str, list]`.

### Does NOT Exist

- wiki/clients/gemini4-client.md does not exist on base; no additional wiki page or API symbol is authorized.
- No changes to `parrot/` at repository root: source belongs under `packages/<dist>/src/`.

### Implemented behaviour to document (added after the TASK-5865..5876 reviews)

Read `gemini4.py` / `gemini4_io.py` and describe what the code does; where the spec prose differs, the code wins.

- Redaction is opt-in per client (`enable_redaction`). While it is on, `ask_stream` releases only complete lines.
- `create_environment` rejects `config.env` with `ValueError`; `environment_id` forks an environment through
  `from_environment` and cannot be combined with `sources`.
- `run_managed_agent` / `stream_managed_agent` declare function tools but do **not** execute function calls. Do not
  write an example or sentence claiming a managed-agent tool loop.
- With `automatic_continuation` off, a `requires_continuation` interaction is returned with a `continuation_token`
  in `metadata`; a stream that ends without a final status raises `InvokeError`.
- Background managed runs always use automatic continuation.
- The `gemini` provider key is resolved from installed distribution metadata: an editable environment must be
  reinstalled by its operator before `LLMFactory.create("gemini:...")` finds it.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/clients/gemini4-client.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/clients/factory.py#LLMFactory.create",
    "sym:packages/ai-parrot/src/parrot/clients/factory.py#LLMFactory.list_models"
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

1. Use sdd/templates/techwiki-page.md sections and valid ref: links to implemented public symbols — techwiki resolves those references.
2. Document exact active-model/default/thinking and credential behavior found after all dependencies land — do not repeat stale assumptions from the spec prose.
3. Provide complete async examples for public construction, multimodal/structured tools, continuation recovery, background lifecycle and managed sandbox operations — users need runnable workflows.
4. Explain foreground continuation costs, partial-error metadata, nonterminal continuation events and unsupported Argon/legacy models — make operational boundaries explicit.
5. Run the required techwiki checker and remove every blueprint comment — no additional index/config/page edits are in scope.

### `wiki/clients/gemini4-client.md` (CREATE)

```markdown
---
title: Gemini 4 native client
summary: Async Gemini 4 Interactions, continuation, managed agents and remote environments.
---

# Gemini 4 native client

## Purpose

<!-- FILL IN: explain when to choose GeminiClient and the legacy client; AC 1, AC 8. -->

## Public API

- [GeminiClient](ref:parrot.clients.google.gemini4.GeminiClient)
- [Gemini4Model](ref:parrot.clients.google.models.Gemini4Model)
- [ManagedAgent](ref:parrot.clients.google.models.ManagedAgent)
- [MediaInput](ref:parrot.clients.google.gemini4_io.MediaInput)
- [EnvironmentConfig](ref:parrot.clients.google.gemini4_io.EnvironmentConfig)
- [EnvironmentSource](ref:parrot.clients.google.gemini4_io.EnvironmentSource)
- [ManagedAgentConfig](ref:parrot.clients.google.gemini4_io.ManagedAgentConfig)
- [InteractionHandle](ref:parrot.clients.google.gemini4_io.InteractionHandle)

## Configuration & Parameters

<!-- FILL IN: active model/thinking matrix, credentials, defaults and factory provider; AC 1–AC 6. -->

## Usage Examples

<!-- FILL IN: executable async examples for factory, media, structured tools, continuation, background polling, HITL, managed agents and environment files; AC 2–AC 5. -->

## Gotchas

<!-- FILL IN: foreground continuation billing, per-hop usage, partial interruption metadata, async lifecycle, unsupported models and lazy experimental environments; spec §7. -->

## Related

<!-- FILL IN: valid existing wiki/reference links verified at implementation time; no new pages. -->
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### FILL IN checklist

- [ ] `wiki/clients/gemini4-client.md` — complete the scoped behavior and assertions, bounded by the acceptance criteria below.
- [ ] Reverify dependency-produced symbols/anchors before edits; keep all §3 signature defaults unchanged.
- [ ] Remove all blueprint gaps from final code and run the task validation commands.

## Acceptance Criteria

- [ ] The single required page exists with title/summary, all template sections and valid public API references.
- [ ] Examples and defaults match final implementations and cover all §10 topics.
- [ ] parrot sdd techwiki check --spec sdd/specs/gemini4-carbon-compat.spec.md --root . succeeds.
- [ ] Task-specific validation passes; Python changes pass black (120 columns) and ruff check.
- [ ] Only declared files change; no unfinished placeholders or regressions to existing APIs (AC 8, AC 9).

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/gemini4-carbon-compat.spec.md --root .`

## Test Specification

Run the mandatory techwiki check against the feature worktree after dependencies land; validate ref links and copy-paste async snippets against the actual implemented signatures. No live paid provider call is required.

Run inside the feature worktree with the shared environment activated and
`PYTHONPATH=packages/ai-parrot-client-google/src:packages/ai-parrot/src` so imports select this branch.
Save logs in `artifacts/logs/FEAT-937/` as repository rules require. Never run uv sync in a worktree.
The feature-wide cached contract is separate from this task's own validation commands.

## Agent Instructions

1. Use `$sdd-start TASK-5877` to provision/use the implementation worktree; never implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/gemini4-carbon-compat.json`.
3. Verify imports/signatures/anchors, update the task contract if dependencies changed them, then implement only the declared files.
4. Run this task's validation commands and formatting/lint checks. Stage only scoped files and commit.
5. Finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the exact implementation HEAD;
   inspect and commit the resulting SDD state. Do not manually move the task or write its Completion Note.

## Completion Note


- Task: TASK-5877
- Feature: gemini4-carbon-compat
- Implementation SHA: e2e802e220d6535f8446a6a990805e7c0cd983b5
- Closed at (UTC): 2026-12-02T22:29:44+00:00
- Fix commits: e2e802e220d6535f8446a6a990805e7c0cd983b5

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 359.5s · Tokens: n/a · Feedback: coder-feedback:330a22b959fba8f79d416101 (fixed in e2e802e220d6, techwiki check ok) |
