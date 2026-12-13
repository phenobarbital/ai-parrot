# Code Review: FEAT-910 — Skill token limit and trigger caching

**Spec**: sdd/specs/skill-token-limit-and-trigger-caching.spec.md
**Reviewed revision**: `85270c4832` (diff from `20b05396f0`, `packages`, `examples`, `wiki`)
**Overall verdict at `85270c4832`**: ❌ Needs changes
**Status after review**: the three major findings are fixed in `5b7d1120a0`. That commit has tests but has **not** had an independent review.

## Summary

No critical finding in this pass. One new major defect and two already-filed gaps rated major. The review had a single reviewer (a fresh Claude subagent): `codex` could not start in the sandbox (read-only file system), so there is no external cross-check.

An earlier review of `15d5d9cce5` found two critical defects (list system prompts raising in `ask()`/`ask_stream()`; `/trigger` dropped on agents without a prompt builder), fixed in `85270c4832`.

## Findings

### 🔴 Critical
- None.

### 🟡 Major (all fixed in `5b7d1120a0`)
- **[bots/base.py, bots/mixins/intent_router.py]** The router's internal `invoke()` consumed the triggered skill, so the main request lost the command and the instructions. Fix: `isolated_skill_scope()` around both internal calls, and skills resolved after output-mode routing. Correction to the first report of this finding: `PandasAgent.invoke` goes through `ask()`, which restores the skill, so a data agent leaked the skill into the internal call but did not lose it; the loss affected agents using the router with the base `invoke()`.
- **[skills/resolver.py]** A bare `/trigger` sent an empty user message. Fix: `Apply the '<name>' skill.` is sent and routing is skipped. `detect_trigger` and the middleware keep returning the remaining text.
- **[skills/tools.py]** Skills saved through the agent tool were not recorded, recomposed or re-indexed. Fix: rejects are recorded with one warning, and the mixin refreshes views, prompt layers and routing indexes after a save.

### 🟢 Minor / Suggestions (open)
- A request during an index rebuild can cache a resolver without a router.
- Tenant-bound routing never considers global DB-registry skills.
- `DatabaseAgent`, `VoiceBot` and `conversation()` do not detect triggers.
- `ruff` warnings on touched files: cleared in `ba75132f58` (see Follow-up). `black` would still reformat some `skills/` files.

## Deferred Findings

| Severity | Title | Issue ID | Filed By |
|----------|-------|----------|----------|
| major | Nested `invoke()` consumes the triggered skill (fixed here, close after merge) | `issue:710be8fd7cda` | review |
| major | Bare `/trigger` sends an empty prompt (fixed here, close after merge) | `issue:af7592da1bef` | feature review |
| minor | Tool-saved skills not re-indexed or reported (fixed here, close after merge) | `issue:5de7215cccab` | feature review |
| low | Routing embeds an empty question after a bare trigger (fixed here, close after merge) | `issue:fc9f5f908842` | task review |
| major | Cached prompt treated as a string in `PandasAgent.ask` and `invoke` (pre-existing; fixed in `ba75132f58`, close after merge) | `issue:3123716b379b` | feature review |
| minor | Rebuild race leaves routing off | `issue:594f1d2f5d24` | review |
| minor | Tenant routing skips the global registry | `issue:d68337099cbf` | review |
| minor | Some ask paths never resolve triggers | `issue:6aa36bbe7be7` | review |
| minor | Routing reads every registry skill and inflates `access_count` | `issue:c67f65ea6534` | task review |
| minor | Embedding gate keeps models alive | `issue:6348d0d497f3` | feature review |
| minor | Custom embedding dimension breaks registry search | `issue:38d1ac2221be` | task review |
| minor | Default model misranks a Spanish question | `issue:3dfdde90e107` | task review |
| low | Load report, Studio limit and missing-warning gaps | `issue:5238d81a7496` | feature review |
| low | Registry skill content reaches the system prompt unfenced (vulnerability) | `issue:65bc105dcf32` | feature review |

Prompt-layer ordering, requested by the spec: `issue:1720d3999a06`.

## Acceptance Criteria Check

Status after `5b7d1120a0`.

| Criterion | Status | Notes |
|-----------|--------|-------|
| Contract tests pass | ✅ | 202 skill tests passed, 3 live tests deselected |
| Token limit, env and agent override | ✅ | Tool save path now uses the agent cap |
| Load report reflects hot-adds | ✅ | Includes the tool path |
| One warning per rejected skill | ✅ | A skill colliding on several triggers still logs one per trigger (`issue:5238d81a7496`) |
| `/trigger` injects the body in `ask()`/`ask_stream()` | ✅ | Offline stub client |
| Trigger caching eligibility and Anthropic block layout | ✅ | Offline only |
| Routing, budget, tenant isolation, fail-open | ✅ | Stub embedder |
| Docs (`techwiki check`) | ✅ | ok |
| Live suite | ❌ not verified | No provider keys or network; the Haiku cache minimum may exceed the test prefix (unverified) |
| `ruff check` on touched files | ✅ | Clean since `ba75132f58` |
| `clients/base.py` unchanged; layer-ordering issue exists | ✅ | |

Also not verified: real embedding-model routing end to end, Studio's error response, Telegram and MS Teams preset skills, and the data agent's trigger path end to end.

## Other test results

Router and ontology tests run with this change: 7 failures in `test_intent_router_e2e.py` (`DatasetManager` has no `_dataplane_guard`) and `knowledge/test_ontology_intent_demotion.py` (no current event loop). The feature does not touch those modules; they were **not** compared against the base branch.

## Adversarial Cross-Check

| Finding | Disposition | Reason |
|---------|-------------|--------|
| Nested `invoke()` consumes the skill | CONFIRM | Call order verified; scope corrected for `PandasAgent` |
| Bare trigger, tool save path | CONFIRM | Verified in code |
| Rebuild race, tenant registry, other ask paths | CONFIRM | Verified by reading; filed, not fixed |
| `codex` second opinion | not run | CLI failed to start |

## Positive Highlights
- Routing is opt-in and fails open.
- Cache eligibility is opt-in and the skill layer stays last.
- The offline suite drives a real probe agent with only the client and embedder stubbed.

## Follow-up (`ba75132f58`, not independently reviewed)

- **Cached system prompts:** output-mode text, the structured-output addendum and `invoke()` memory are appended as segments, and the compaction token estimate accepts a segment list.
- **Ruff:** all 17 warnings on touched files cleared, 15 of which predated the feature. Registry persistence now writes atomically in a worker thread, one save at a time.
- **Test left broken by this feature:** `test_get_skill_context_tenant_then_global` relied on routing being on by default; it now opts in.
- **Tests:** 243 skill tests passed before the persistence round-trip test was added; `test_routing.py` then passed with 15.
- **Comparison with base sources:** the same 13 files give the same 18 failures and 5 errors with base sources and at `ba75132f58`. Nine further failures (configure override guards, infographic render and e2e, authoring mixin) appeared only in a 43-file run; they pass in the 13-file run and were not compared against base in the larger set.

