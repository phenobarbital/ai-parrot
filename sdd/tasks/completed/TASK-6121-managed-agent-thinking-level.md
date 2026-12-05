# TASK-6121: Forward the client's thinking_level and model into the Antigravity managed-agent payload

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1-2h)
**Depends-on**: TASK-6068
**Assigned-to**: agent:sdd-fix:3a96f6fb
**Discovered-from**: `issue:53717a3f4761`

---

## Context

`issue:53717a3f4761` (major, from `task:TASK-6062`): `Gemini4AgentsMixin._build_managed_agent_config`
(`packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py`) never puts a thinking level in
the managed-agent payload. TASK-6068 maps a roster or strong-model `effort` on a `google_antigravity` seat to
`GeminiClient(thinking_level=...)` (`dispatchers/google_antigravity.py:80,90`). An invalid level already fails
in the client constructor. A valid level is then dropped silently by `run_managed_agent`. The Phase 0 verdict
(`sdd/state/FEAT-966/probe-verdict.json`) records `"thinking_level_honoured": false`, which
`test_antigravity_live.py:416-417` defines as "the level never left the client". This breaks AC-18 and the
spec's risk note (§ Risks, "Whether the managed agent honours `thinking_level` is unverified"): *the level is
never dropped silently*.

The same function sends the client's model to `agent_config` only when `model=` is passed to
`run_managed_agent`. Otherwise the server picks its default agent model, while `resolved_client_model` (the
client's `self.model`) is reported as the run's model. The dispatcher always passes `model=`
(`google_antigravity.py:271,398`); direct `GeminiClient` users do not.

**Owner decision (2026-12-05, `/sdd-fix issue:53717a3f4761`): forward and see.** Send the level in
`agent_config` and let the API accept or reject it. google-genai 3.6.1's `AntigravityAgentConfig` declares only
`type`, `model` and `max_total_tokens`, and agent interactions have no `generation_config`. The SDK models use
`extra="allow"`, and `thinking_summaries` already travels off-schema in the same dict
(`test_gemini4_client.py:739-744`). Whether the server honours, ignores or rejects `thinking_level` is unknown.
The operator re-runs the Phase 0 probe after this task to find out (see Agent Instructions).

---

## Scope

- `gemini4_agents.py` — `_build_managed_agent_config`, **only when the resolved `wire_config["type"]` is
  `"antigravity"`**:
  - If `wire_config` has no `model`, set `wire_config["model"] = resolved_client_model`, so the run uses the
    model the message reports. An explicit `model=` argument or an `agent_config` model still wins, as today.
  - If `wire_config` has no `thinking_level` and the client has a thinking level
    (`getattr(self, "thinking_level", None)` is not `None`), set `wire_config["thinking_level"]` to it. Normalize
    to a lowercase string, taking `.value` first for an `Enum`, the same way `gemini4_io.build_generation_config`
    does. Validate it against `gemini4_io.GEMINI4_THINKING_LEVELS[resolved_client_model]`. An unsupported level
    raises `ValueError` naming the level and the model, before any API call.
  - A `thinking_level` already present in a dict `agent_config` wins over the client's level. It is normalized
    and validated the same way.
- Error path: never catch a provider error to retry without the level, and never drop the level after a
  rejection. A rejection propagates out of `run_managed_agent` unchanged, and the `google_antigravity`
  dispatcher reports it as a failed attempt. Add a dispatcher test proving the error text reaches the failed
  attempt; change the dispatcher code only if that test shows the text is lost.
- Tests (see Test Specification). Update existing assertions in `test_gemini4_client.py` only where an exact
  Antigravity `agent_config` now also carries the client model. Never weaken a deep-research or dynamic
  assertion.

**NOT in scope**: `deep-research` and `dynamic` configs (deep-research has no `model` field in the SDK; leave
both unchanged); a `thinking_level` field on `ManagedAgentConfig`; `client.py`; the `effort.py` / roster mapping;
the live suites; re-running the probe (operator step).

---

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py` | MODIFY |
| `packages/ai-parrot-client-google/tests/unit/test_gemini4_managed_thinking_level.py` | CREATE |
| `packages/ai-parrot-client-google/tests/unit/test_gemini4_client.py` | MODIFY (only if an exact Antigravity `agent_config` assertion now fails) |
| `packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py` | MODIFY |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py` | MODIFY (only if the new dispatcher test shows the error text is lost) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
- `from . import gemini4_io` and `from .gemini4_io import EnvironmentConfig, ManagedAgentConfig, MediaInput` (already in `gemini4_agents.py`)
- `from parrot.clients.google.models import Gemini4Model, ManagedAgent`
- `from google.genai._gaos.types.interactions.antigravityagentconfig import AntigravityAgentConfig` (SDK 3.6.1; tests already validate payloads with it)

### Existing Signatures
- `Gemini4AgentsMixin._build_managed_agent_config(self, agent, agent_config, model, max_total_tokens) -> tuple[str, Dict[str, Any], str]`: returns `(resolved_agent, wire_config, resolved_client_model)` (`gemini4_agents.py:27`)
- `Gemini4AgentsMixin._build_managed_agent_payload(self, prompt, *, agent, agent_config, model, environment, environment_id, previous_interaction_id, system_instruction, files, media, tools, background, max_total_tokens, continuation_token)` (`gemini4_agents.py:95`)
- `Gemini4AgentsMixin.run_managed_agent(self, prompt, *, agent=ManagedAgent.ANTIGRAVITY, agent_config=None, model=None, environment="remote", environment_id=None, ..., max_total_tokens=None, timeout=None, max_iterations=15, ...) -> AIMessage` (`gemini4_agents.py:177`)
- `gemini4_io.GEMINI4_THINKING_LEVELS: Dict[str, Tuple[str, ...]]` — `gemini-4-neon` / `gemini-4-hydrogen`: `low|medium|high|xhigh`; `gemini-4-carbon`: `low|medium|high` (`gemini4_io.py:20`)
- `gemini4_io.validate_gemini4_model(model, *, default: str) -> str` (`gemini4_io.py:134`)
- `gemini4_io.managed_agent_type(agent: str) -> str` returns `"antigravity" | "deep-research" | "dynamic"` (`gemini4_io.py:100`)
- `GeminiClient(Gemini4RuntimeMixin, Gemini4AgentsMixin, GoogleGenAIClient).__init__(model=None, *, thinking_level=None, thinking_summaries=None, ...)` validates the level against its model with `gemini4_io.build_generation_config` and passes it to `GoogleGenAIClient.__init__`, which stores the raw value as `self.thinking_level` (`gemini4.py:74,91-122`; `client.py:201,245`)
- `gemini4_io.build_generation_config(*, model, thinking_level=None, ...) -> Optional[Dict[str, Any]]` normalizes a level (`Enum.value`, lowercase) into `config["thinking_level"]` and raises `ValueError("Thinking level ... is not supported by <model>")` (`gemini4_io.py:143`)
- `AttemptTelemetry.error_class: str` (`models/telemetry.py:56`); `test_google_antigravity_dispatcher.py` helpers `FakeGeminiEnvironments`, `_wire_local_dispatch`, `_run_local_dispatch`
- `GoogleAntigravityDispatcher` builds `GeminiClient(model=model or None, thinking_level=kwargs.get("thinking_level"))` and calls `run_managed_agent(..., model=LLMFactory.parse_llm_string(profile.llm)[1] or None, ...)` (`google_antigravity.py:80,267,395`)

### Does NOT Exist
- A `thinking_level` field on google-genai's `AntigravityAgentConfig` (fields: `type`, `model`, `max_total_tokens`).
- A `generation_config` on `CreateAgentInteraction`.
- A `thinking_level` parameter on `run_managed_agent` (the level comes from the client constructor or a dict `agent_config`).
- Any source code that reads `thinking_level_honoured` (only the live test, the spec and the verdict file).

---

## Acceptance Criteria

- [x] `GeminiClient(model="gemini-4-neon", thinking_level="high").run_managed_agent(...)` sends `agent_config["thinking_level"] == "high"` for an Antigravity agent
- [x] An `Enum` or upper-case level is sent lowercase; a dict `agent_config["thinking_level"]` wins over the client's level
- [x] A level the resolved model does not accept (e.g. `"xhigh"` on `gemini-4-carbon`) raises `ValueError` naming level and model, and no interaction is created
- [x] An Antigravity run without `model=` sends the client's model in `agent_config["model"]`; an explicit `model=` still wins
- [x] Deep-research and dynamic `agent_config` payloads are unchanged (no `model`, no `thinking_level` added)
- [x] No `thinking_level` key is sent when the client has none
- [x] A provider error raised by `run_managed_agent` reaches the dispatcher's failed attempt with its message intact (no retry without the level)
- [x] Every Antigravity payload still validates with `AntigravityAgentConfig.model_validate`
- [x] `ruff check` clean on the changed files

---

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_gemini4_managed_thinking_level.py packages/ai-parrot-client-google/tests/unit/test_gemini4_client.py packages/ai-parrot-client-google/tests/unit/test_gemini4_review_fixes.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py -q`

Run them with every `packages/*/src` of the worktree on `PYTHONPATH`.

---

## Test Specification

New `test_gemini4_managed_thinking_level.py` (mock `_create_interaction` / the SDK `create` the way
`test_gemini4_client.py` does):
`test_client_thinking_level_reaches_antigravity_agent_config`, `test_thinking_level_is_normalized_lowercase`,
`test_agent_config_thinking_level_overrides_client_level`,
`test_unsupported_thinking_level_raises_before_any_interaction`,
`test_antigravity_run_without_model_sends_client_model`, `test_explicit_model_still_wins`,
`test_deep_research_and_dynamic_configs_unchanged`, `test_no_thinking_level_when_client_has_none`.

In `test_google_antigravity_dispatcher.py`: `test_managed_agent_rejection_is_a_failed_attempt_with_its_message`.

---

## Agent Instructions

1. Implement inside the FEAT-966 worktree (`.parrot/worktrees/feat-FEAT-966-antigravity-agent-sdd-coder`),
   on top of TASK-6072. Never `uv sync` there.
2. Commit code as `feat(antigravity-agent-sdd-coder): TASK-6121 — forward thinking_level to the managed agent`,
   then close with `close_task.sh` (from a worktree, not `parrot sdd task close`) and fill the Completion Note.
3. **Operator follow-up (host, needs credentials; not part of this task's closure)** — re-run the Phase 0 probe
   so the verdict shows what the API does with the forwarded level:
   ```bash
   PARROT_TEST_LIVE_ANTIGRAVITY=1 \
   PARROT_LIVE_ANTIGRAVITY_REPORT="$WT/sdd/state/FEAT-966/probe-verdict.json" \
     pytest "$WT/packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py" -k probe -v
   ```
   `thinking_level_honoured: true` means the level was echoed; `null` means it was sent and the server gave no
   evidence. A 400 rejecting the field means every `google_antigravity` seat with an `effort` will fail its
   dispatch. Open a ledger issue for the owner to decide between removing the `effort.py` mapping and keeping it.

---

## Completion Note

**Completed by**: agent:sdd-fix:3a96f6fb (`/sdd-fix issue:53717a3f4761`)
**Date**: 2026-12-05
**Notes**:

Implemented in a baseline tree at the feature HEAD (`2d96507a4f`), then fast-forwarded into the feature worktree,
the same way as TASK-6106. Implementation commit `c84314d901`.

- `gemini4_agents.py`: new `_apply_antigravity_client_settings()`, called from `_build_managed_agent_config()` for
  `type == "antigravity"` only. It fills `model` from the resolved client model when absent, and sends the
  client's (or a dict `agent_config`'s) `thinking_level` normalized through `gemini4_io.build_generation_config`, so
  an unsupported level raises `ValueError("Thinking level 'xhigh' is not supported by gemini-4-carbon")` before
  any interaction is created.
- Dispatcher code unchanged: the new test shows a rejection already fails the attempt once with
  `error_class="InvokeError"` and its message intact.
- `test_gemini4_client.py::test_gemini_client_managed_agent_variants`: the Antigravity case now also expects
  `model == client.model`; the deep-research and dynamic cases are unchanged.

Validation (every `packages/*/src` of the tree on `PYTHONPATH`): Validation Commands 53 + 28 passed; `ruff check`
and `black --check -l 120` clean. Mutation check: with the old `gemini4_agents.py`, 8 of the 11 new client tests
fail (the 3 that pass assert unchanged behaviour). Wider run (`tests/unit` of ai-parrot-client-google plus
`tests/flows/dev_loop -k "antigravity or gemini4 or google"`): 698 passed, 6 skipped, 1 failed. The failure,
`test_client_lifecycle_contract.py::test_every_async_method_ensures_its_client_first` (flags
`client.py::_run_invoke_tool_loop`), is pre-existing: it fails identically with the old `gemini4_agents.py`.

Open: the operator re-run of the Phase 0 probe (Agent Instructions step 3). Until then whether the API
honours, ignores or rejects `agent_config.thinking_level` is unknown.

**Deviations from spec**: none
