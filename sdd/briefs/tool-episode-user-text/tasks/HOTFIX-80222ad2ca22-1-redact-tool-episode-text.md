# HOTFIX-80222ad2ca22-1: Redact tool-episode free text on the unified path

**Feature**: BRIEF-80222ad2ca22: Tool episodes and legacy failure warnings must not carry one user's text to others
**Spec**: `sdd/briefs/tool-episode-user-text.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

`issue:80222ad2ca22`: on the unified memory path (FEAT-889 R8) every executed tool attempt becomes a
`TOOL_EXECUTION` episode. The episode keeps the tool's result (`outcome_details`, first 200 chars) and its
raw error text (`error_message`, first 500 chars). For a raised attempt, the error is built from the
exception's message. A tool that echoes its input therefore stores what the user typed. That text then
reaches readers that serve other users: an LLM reflection can quote it into `lesson_learned`, which the
brain distills; and lessonless failure warnings render `error_message[:100]` directly.

The owner decided (brief Decision 1) to sanitize. Unified-path tool episodes keep the tool name, the
outcome, the classified `error_type` and the exception class. They drop `outcome_details` and the raw
message. The redaction is opt-in on the store, so other callers keep today's behaviour.

---

## Scope

- Add two keyword-only parameters to `EpisodicMemoryStore.record_tool_episode`:
  `redact_text: bool = False` and `error_class: str | None = None`.
- With `redact_text=True`:
  - classify `error_type` from the raw error text exactly as today, then discard the raw text;
  - `error_message` = `f"{label} ({error_type})"` when a type was classified, else `label`, where
    `label = error_class or "tool error"`; `None` when the result carries no error;
  - `outcome_details` = `None`;
  - add `"text_redacted": True` to the episode metadata (next to `outcome_verified`).
- With `redact_text=False` (default), behaviour is byte-for-byte unchanged.
- `UnifiedMemoryManager._record_tool_episode` passes `redact_text=True`, plus
  `error_class=attempt.exception_class or "Exception"` for a raised attempt. It still builds the raw
  `"<class>: <message>"` error, so `error_type` can be classified from the message.
- Rewrite the last two sentences of the `_record_tool_episode` docstring, which currently say the result
  summary and error message are kept. Document both keywords in the `record_tool_episode` docstring.
- Update the gotcha in `wiki/memory/agent-brain.md:182`: tool episodes keep no result text and no raw
  error message; only the exception class and the classified error type are stored.
- Tests: two store-level tests in `tests/test_episodic_memory.py`, and the R8 assertion in
  `tests/memory/dream/test_service.py:650`.

**NOT in scope**: the legacy `get_context_for_query` warnings scoping (HOTFIX-80222ad2ca22-2); any change
to `record_episode`, `ReflectionEngine`, `get_failure_warnings`, the distill prompt or `heuristic_distill`;
other `record_*_episode` methods (crew/agent episodes); changing the default of `redact_text`; backfilling
or rewriting episodes already stored.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/episodic/store.py` | MODIFY | `record_tool_episode`: `redact_text` / `error_class` keywords |
| `packages/ai-parrot/src/parrot/memory/unified/manager.py` | MODIFY | `_record_tool_episode`: pass `redact_text=True` + `error_class`; docstring |
| `packages/ai-parrot/tests/test_episodic_memory.py` | MODIFY | Two redaction tests next to the existing tool-episode tests |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | MODIFY | R8 test asserts the sanitized message and no result text |
| `wiki/memory/agent-brain.md` | MODIFY | Correct the tool-episode gotcha (line 182) |

---

## Codebase Contract (Anti-Hallucination)

> VERIFIED on `origin/feat-FEAT-889-agent-brain` at `f9a030dced` with
> `test -e <path> && sed -n '<line>p' <path>`. Re-check the line numbers after rebasing onto a newer
> feature tip.

### Verified Imports

```python
# No new import is needed in either source file.
# store.py already has: _KNOWN_ERROR_TYPES (line 60), EpisodeCategory, EpisodeOutcome, _tool_outcome (line 100)
# manager.py already has (line 20): from parrot.memory.agent_memory.attribution import ToolAttempt, ...
# manager.py already has (line 35): from parrot.tools.abstract import ToolResult
# tests/test_episodic_memory.py already has (line 38): from parrot.tools.abstract import ToolResult
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/memory/episodic/store.py
_KNOWN_ERROR_TYPES = {"timeout", "rate_limit", "permission", "connection", "validation"}  # line 60
class EpisodicMemoryStore:
    async def record_tool_episode(                                   # line 881
        self, namespace: MemoryNamespace, tool_name: str, tool_args: dict[str, Any],
        tool_result: Any, user_query: str | None = None, episode_id: str | None = None,
    ) -> EpisodicMemory:
        # line 910 (verbatim): situation = user_query or f"Tool execution: {tool_name}"
        # line 922 (verbatim): error_message = None
        # line 924 (verbatim): error_message = str(error)[:500]
        # line 927 (verbatim): for etype in _KNOWN_ERROR_TYPES:
        # line 932 (verbatim): outcome_details = None
        # line 935 (verbatim): outcome_details = str(result_val)[:200]
        # line 947 (verbatim): metadata={"outcome_verified": outcome_verified},

# packages/ai-parrot/src/parrot/memory/agent_memory/attribution.py
class ToolAttempt:                                                   # line 24
    tool_name: str
    terminal: Literal["returned", "raised", "cancelled"]
    exception_class: str | None = None                               # line 33
    exception_message: str | None = None                             # line 34
    returned: Any = None                                             # line 35

# packages/ai-parrot/src/parrot/memory/unified/manager.py
class UnifiedMemoryManager:
    async def _record_tool_episode(self, event: MemoryEvent) -> tuple[list[str], list[str], list[str]]:  # line 368
        # lines 374-375 (docstring, verbatim): "... The result summary and the error message
        #                                       are kept: a tool that echoes its input can still carry user text into them."
        # line 391 (verbatim): if attempt.terminal == "raised":
        # line 392 (verbatim): error = attempt.exception_class or "Exception"
        # line 394 (verbatim): error = f"{error}: {attempt.exception_message}"
        # line 399 (verbatim): episode = await self.episodic.record_tool_episode(
        # lines 400-404: namespace=..., tool_name=attempt.tool_name, tool_args={}, tool_result=tool_result,
        #                episode_id=self._tool_episode_id(event),

# packages/ai-parrot/tests/memory/dream/test_service.py
async def _run_tool_turn(agent, turn_id, user_id="user-1") -> None:   # line 600
    # returned: ToolResult(success=True, status="success", result="order 42 shipped")  (lookup_order)
    # raised:   TimeoutError("gateway timed out")                                         (charge_card)
async def test_tool_attempts_become_tool_episodes_through_the_mixin(monkeypatch, tmp_path)  # line 616
    # line 650 (verbatim): assert "gateway timed out" in (failed.error_message or "")

# packages/ai-parrot/tests/test_episodic_memory.py
def sample_namespace() -> MemoryNamespace                            # line 250 (fixture)
def episodic_store(...)                                              # line 286 (fixture)
class TestStoreIntegration:                                          # line 901
async def test_store_tool_episode_from_toolresult(...)               # line 994
async def test_store_tool_episode_duck_typed_failure_is_not_evidence(...)  # line 1068
async def test_store_namespace_isolation(...)                        # line 1094 (insert the new tests before it)
```

### Does NOT Exist

- ~~`ToolAttempt.args`~~ / ~~`ToolAttempt.arguments`~~: the attempt carries no tool arguments (`tool_args={}` stays).
- ~~`EpisodicMemoryStore.redact_episode`~~ / ~~a store-wide redaction setting~~: redaction is only the new
  per-call keyword.
- ~~`EpisodicMemory.text_redacted`~~ (model field): the marker lives in `metadata`, not on the model.
- ~~`record_tool_episode(..., redact=...)`~~: the keyword is `redact_text`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/episodic/store.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/memory/unified/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/test_episodic_memory.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/dream/test_service.py", "action": "MODIFY"},
    {"path": "wiki/memory/agent-brain.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/episodic/store.py#EpisodicMemoryStore.record_tool_episode",
    "sym:packages/ai-parrot/src/parrot/memory/unified/manager.py#UnifiedMemoryManager._record_tool_episode"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- Classification must run on the raw text **before** it is discarded. Otherwise `error_type`, and with it
  `_auto_importance` (failures with a known type) and the brain eligibility, would change.
- The raw text must not reach `record_episode` at all: reflection (`store.py:261`) receives whatever
  `error_message` is passed, so pass the sanitized one.
- `redact_text=False` must leave every existing `record_tool_episode` test unchanged
  (`test_episodic_memory.py:994-1093`).
- Keep `outcome` / `outcome_verified` exactly as `_tool_outcome` computes them. Redaction changes text
  only, never the outcome.
- No user text in log lines either. The manager's existing warning logs only `type(exc).__name__`; keep
  it that way.

---

## Implementation Blueprint

### Steps (in order)

1. `store.py`: add the keywords and the redaction branch. *Why*: the classification constants live
   there, so redaction sits next to them and stays testable without a manager.
2. `manager.py`: pass `redact_text=True` and `error_class`, and fix the docstring. *Why*: this is the
   only production caller, and it is the path the issue names.
3. Tests: add the store tests and update the R8 assertion.
4. Wiki gotcha.

### `packages/ai-parrot/src/parrot/memory/episodic/store.py` (MODIFY)

```python
# signature: append after `episode_id: str | None = None,` (line 888)
        *,
        redact_text: bool = False,
        error_class: str | None = None,

# body: replace lines 920-935 (error / outcome_details extraction) with:
        error_type = None
        error_message = None
        if error:
            raw_error = str(error)[:500]
            error_lower = raw_error.lower()
            for etype in _KNOWN_ERROR_TYPES:
                if etype in error_lower:
                    error_type = etype
                    break
            if redact_text:
                label = error_class or "tool error"
                error_message = f"{label} ({error_type})" if error_type else label
            else:
                error_message = raw_error

        outcome_details = None
        result_val = getattr(tool_result, "result", None)
        if result_val is not None and not redact_text:
            outcome_details = str(result_val)[:200]

        metadata: dict[str, Any] = {"outcome_verified": outcome_verified}
        if redact_text:
            metadata["text_redacted"] = True
# and pass `metadata=metadata` instead of the inline dict at line 947.
```

FILL IN: keep the existing comment lines (`# Extract error details`, `# Try to classify error type`).
Document `redact_text` and `error_class` in the Args section. Mention in the docstring summary that
redaction keeps the class and the classified type only.

### `packages/ai-parrot/src/parrot/memory/unified/manager.py` (MODIFY)

```python
# in _record_tool_episode: keep the raw error construction (lines 391-395) for classification, and add:
        error_class: str | None = None
        if attempt.terminal == "raised":
            error_class = attempt.exception_class or "Exception"
            ...  # existing lines unchanged
        ...
            episode = await self.episodic.record_tool_episode(
                namespace=self._namespace_for_scope(event.scope),
                tool_name=attempt.tool_name,
                tool_args={},
                tool_result=tool_result,
                episode_id=self._tool_episode_id(event),
                redact_text=True,
                error_class=error_class,
            )
```

Docstring, replace lines 374-375 with wording equivalent to: "Neither the tool's result nor its error
message is stored: only the exception class and the classified error type are kept, so text a tool echoes
from its input never reaches a reader that serves other users (issue:80222ad2ca22)."

### FILL IN checklist

- [ ] `test_episodic_memory.py`: a returned `ToolResult(success=False, status="error", result="record of
      jane@example.com", error="validation failed for jane@example.com")` with `redact_text=True` →
      `error_message == "tool error (validation)"`, `error_type == "validation"`, `outcome_details is
      None`, `metadata["text_redacted"] is True`, and no `"jane"` in `episode.model_dump_json()`.
- [ ] `test_episodic_memory.py`: `error_class="TimeoutError"` with error `"TimeoutError: gateway timed out
      for 4111-1111"` → `error_message == "TimeoutError (timeout)"`. An unclassifiable error with
      `error_class="KeyError"` → `error_message == "KeyError"`.
- [ ] `test_service.py:650`: `failed.error_message == "TimeoutError (timeout)"`; `"gateway timed out"` is
      not in `failed.model_dump_json()`; `by_tool["lookup_order"].outcome_details is None`; and
      `is_eligible(failed, DreamConfig())` still holds (the importance is unchanged).

---

## Acceptance Criteria

- [ ] A unified-path tool episode stores no result text (`outcome_details is None`) and no raw error text.
      Its `error_message` is only `<class> (<type>)`, `<class>`, `tool error (<type>)` or `tool error`.
- [ ] `error_type`, `outcome`, `metadata["outcome_verified"]` and `importance` are the same as before for
      the same attempt, so brain eligibility is unchanged.
- [ ] Unified-path tool episodes carry `metadata["text_redacted"] is True`.
- [ ] `record_tool_episode` without `redact_text` behaves exactly as before (existing tests pass unchanged).
- [ ] Both docstrings and `wiki/memory/agent-brain.md` describe the new behaviour; none still says the
      result summary or the error message is kept.
- [ ] `ruff check` is clean on both modified source files.

---

## Validation Commands

> File-level pytest only. Run from the worktree root with `PYTHONPATH=packages/ai-parrot/src`.

- `pytest packages/ai-parrot/tests/test_episodic_memory.py -q`
- `pytest packages/ai-parrot/tests/memory/dream/test_service.py -q`
- `pytest packages/ai-parrot/tests/memory/unified/test_manager.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/test_episodic_memory.py (additions to class TestStoreIntegration,
# before test_store_namespace_isolation)

    async def test_store_tool_episode_redacts_text(
        self, episodic_store: EpisodicMemoryStore, sample_namespace: MemoryNamespace
    ) -> None:
        """issue:80222ad2ca22: with redact_text the episode keeps no result or raw error text."""
        ep = await episodic_store.record_tool_episode(
            namespace=sample_namespace,
            tool_name="lookup_user",
            tool_args={},
            tool_result=ToolResult(
                success=False, status="error", result="record of jane@example.com",
                error="validation failed for jane@example.com",
            ),
            redact_text=True,
        )
        assert ep.error_message == "tool error (validation)"
        assert ep.error_type == "validation"
        assert ep.outcome_details is None
        assert ep.metadata["text_redacted"] is True
        assert "jane" not in ep.model_dump_json()

    async def test_store_tool_episode_redaction_keeps_the_exception_class(
        self, episodic_store: EpisodicMemoryStore, sample_namespace: MemoryNamespace
    ) -> None:
        """The exception class survives redaction; the message does not."""
        ep = await episodic_store.record_tool_episode(
            namespace=sample_namespace, tool_name="charge_card", tool_args={},
            tool_result=ToolResult(success=False, status="error", result=None,
                                   error="TimeoutError: gateway timed out for 4111-1111"),
            redact_text=True, error_class="TimeoutError",
        )
        assert ep.error_message == "TimeoutError (timeout)"
        assert "4111" not in ep.model_dump_json()
```

---

## Agent Instructions

1. Re-verify the Codebase Contract line numbers on the current feature tip. A parallel `/sdd-fix` session
   may have moved `manager.py`.
2. Implement exactly the files listed, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`,
   and run `ruff check` on the two source files.
3. Commit code as `fix(agent-brain): HOTFIX-80222ad2ca22-1 — tool episodes keep no result or raw error text`.

---

## Completion Note

Implemented as specified: `record_tool_episode` gained `redact_text` / `error_class`, the unified path passes
them, and the docstrings, wiki gotcha and tests were updated. No review fixes.

Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 290s · Tokens: n/a

Verification: the brief's five test files, 136 passed; `ruff check` clean on both source files.

The engine's merge-tier validation was **not green**: 1 failed (`test_user_knowledge_reaches_new_session`).
That test fails the same way with the pre-task `store.py` / `manager.py`, so it predates this task. It is already
filed as `issue:23138187a8dc`. A baseline tree could not be created (`.git/worktrees` is read-only in the
sandbox).
