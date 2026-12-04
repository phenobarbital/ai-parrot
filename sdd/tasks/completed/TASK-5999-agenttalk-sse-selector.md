# TASK-5999: SSE selector in AgentTalk.post — `stream_format` and `Accept` (M2)

**Feature**: FEAT-952 — Server-Sent Events framing for AgentTalk HTTP streaming
**Spec**: `sdd/specs/agent-talk-streaming-sse.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5998
**Assigned-to**: unassigned

---

## Context

TASK-5998 added the `sse` keyword to `AgentTalk._handle_stream_response`. This task lets a client
choose it per request: a new body field `stream_format` (`"chunked"` default | `"sse"`,
case-insensitive) or, when that field is absent, `Accept: text/event-stream`. The body field wins.
Any other `stream_format` value is answered with HTTP 400 before the agent runs. Streaming itself is
still switched on only by `"stream": true`. Implements spec §2 Overview ("Selection") and §3 Module 2.
`AgentVoiceTalk.post` wraps `super().post()`, so the voice endpoint gains the selector with no code
of its own — this task also adds the inheritance test the spec lists.

---

## Scope

**Ladder**: R7 · reuses the `data.pop` flag pattern (`handlers/agent.py:1810`, `:1847`), the `Accept` read (`:541`), `self.error(..., status=...)` in `post` (`:1664`) · est. 25 LOC

- Add `AgentTalk._resolve_stream_format(self, stream_format: Any) -> str`.
- In `post`, pop `stream_format` unconditionally right after `use_stream = data.pop("stream", False)`,
  resolve it, answer HTTP 400 on `ValueError`, and pass `sse=(stream_framing == "sse")` at the
  `_handle_stream_response(` call.
- Drop a client-supplied `sse` key from `data` at the same place (see Implementation Notes).
- Update the `post()` docstring stream note and the `# Chunked HTTP streaming (no SSE/WS/NDJSON):` comment.
- Append three tests to `test_agenttalk_sse_stream.py`.

**NOT in scope**: anything inside `_handle_stream_response` (TASK-5998 / TASK-6000); the HITL resume
branch and INFOGRAPHIC / INTERACTIVE forcing (unchanged — they already bypass the stream path);
`AgentVoiceTalk` / `AgentTranscribeOnly` code (no edit); a GET / `EventSource` endpoint (deferred).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `_resolve_stream_format`; selector + 400 in `post`; `sse=` at the stream call; docstring |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | append the M2 tests and the voice inheritance test |

---

## Codebase Contract (Anti-Hallucination)

Verified against `origin/dev` at `b7f35c6779`. Line numbers are positions at that commit; TASK-5998
inserts lines above some of them, so locate by anchor text, not by number.

### Verified Imports
```python
# handlers/agent.py — nothing to add for this task.
from typing import Dict, Any, List, Optional, Tuple, Union, TYPE_CHECKING   # verified: handlers/agent.py:11

# Tests
from parrot.handlers.agent import AgentTalk                       # verified: handlers/agent.py:139
from parrot.handlers.agent_voice import AgentVoiceTalk            # verified: handlers/agent_voice.py:222 (import via pytest.importorskip)
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/agent.py
class AgentTalk(SafeUploadMixin, BaseView):                                    # line 139
    def _get_output_format(self, ...):                                         # line 520
        #   accept_header = self.request.headers.get("Accept", "application/json")   # line 541
    async def post(self):                                                      # line 1586 — NO return annotation (spec §3 shows `-> web.Response`)
        #   return self.error(f"Agent '{agent_name}' not found.", status=404) # line 1664 — the error pattern inside post
        #   - When ``stream=true``: HTTP chunked ``text/plain`` response.  Text   # line 1625 (docstring, lines 1625-1627)
        #   # Chunked HTTP streaming (no SSE/WS/NDJSON):                       # line 1809
        #   use_stream = data.pop("stream", False)                             # line 1810
        #   client_message_id = data.pop("message_id", None)                   # line 1838
        #   suggestions_trailer: bool = bool(data.pop("suggestions_trailer", False))   # line 1847
        #   if output_mode in (OutputMode.INFOGRAPHIC, OutputMode.INTERACTIVE): # line 1866 (forces use_stream = False)
        #   if use_stream:
        #       return await self._handle_stream_response(                    # line 2016
        #           ..., suggestions_trailer=suggestions_trailer,              # line 2031
        #           tenant=tenant,                                             # line 2032
        #           **data,                                                    # line 2033 — the rest of the body reaches the bot
        #       )
    async def _handle_stream_response(..., tenant: Optional[str] = None, sse: bool = False, **kwargs)   # `sse` added by TASK-5998

# aiohttp: web.View.request is a read-only property returning self._request (verified in the installed aiohttp 3.14.5).
#   A handler built with object.__new__(AgentTalk) gets its request via `handler._request = SimpleNamespace(headers=...)`.

# packages/ai-parrot-server/src/parrot/handlers/agent_voice.py
class AgentVoiceTalk(AgentTalk):                                               # line 222
    async def post(self) -> web.Response:                                      # line 536
        #   response = await super().post()                                    # line 575
class AgentTranscribeOnly(AgentVoiceTalk):                                     # line 664
    async def post(self) -> web.Response:                                      # line 703 — transcribes only; does NOT call AgentTalk.post
                                                                               #   (spec §2 "Subclasses" is wrong about it gaining SSE; no impact here)

# Test helpers created by TASK-5998 in tests/handlers/test_agenttalk_sse_stream.py:
#   agent_module, AgentTalk, _sse_frame, _Recorder, _frames(recorder), _stream(monkeypatch, bot, **kwargs)
```

### Does NOT Exist
- ~~`stream_format`, `_resolve_stream_format`~~ — no hit in `packages/*/src` at `b7f35c6779`
- ~~`AgentTalk.post(...) -> web.Response` annotation~~ — `post` is `async def post(self):`
- ~~an Accept-based stream negotiation today~~ — `_get_output_format` reads `Accept` only to pick json/html/markdown, and falls back to `json` for `text/event-stream` (`handlers/agent.py:551`)
- ~~`AgentVoiceTalk._handle_stream_response`~~ — not overridden; it is inherited from `AgentTalk`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.post",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._get_output_format",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_stream_response",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent_voice.py#AgentVoiceTalk.post"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Pop unconditionally.** `stream_format` must never reach the bot (AC13): `**data` is forwarded to
  `_handle_stream_response` (line 2033) and to the non-stream `ask` path.
- **Validate unconditionally.** The spec Overview says any other value "is rejected with HTTP 400 before
  the agent runs", without a `stream` qualifier: run the resolution even when `stream` is false. A valid
  value with `stream` false is simply ignored (AC6).
- **Body wins.** `None` (field absent) is the only case that consults `Accept`.
- **`sse` body key.** Passing `sse=...` explicitly next to `**data` raises
  `TypeError: got multiple values for keyword argument 'sse'` when a client body happens to carry an
  `sse` key — a 500 this feature would introduce. Drop it with `data.pop("sse", None)` beside the
  `stream_format` pop — because the request body is untrusted input forwarded as keyword arguments.
- The 400 body: `self.error("Invalid stream_format '<value>': expected 'chunked' or 'sse'", status=400)`
  — mirror `return self.error(..., status=404)` at line 1664.

---

## Implementation Blueprint

### Steps (in order)
1. Add `_resolve_stream_format` right after `_get_output_format` ends — *why*: spec §3 M2 places it there; it reads the same `Accept` header.
2. In `post`, replace the `# Chunked HTTP streaming` comment and add the pops + resolution below `use_stream = ...` — *why*: earliest point after the body is parsed and before any bot call (AC5).
3. Add `sse=(stream_framing == "sse"),` after `suggestions_trailer=suggestions_trailer,` at the stream call — *why*: the only call site of the stream path.
4. Extend the `post()` docstring stream note — *why*: it is the in-code contract readers find first.
5. Append the tests — *why*: spec §4 M2 rows + the voice integration row.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

Block A — the resolver.
```python
# FILL IN: locate the end of `def _get_output_format(` (occurrences: 1, verified: grep -c 'def _get_output_format(' handlers/agent.py;
#   starts at line 520) and insert below its last line, at method indentation:
    def _resolve_stream_format(self, stream_format: Any) -> str:
        """Return the stream framing for this request: ``"chunked"`` or ``"sse"``.

        ``stream_format`` is the value popped from the request body. A string is compared
        case-insensitively: ``"sse"`` → ``"sse"``, ``"chunked"`` → ``"chunked"``. ``None`` falls back to
        the ``Accept`` header: ``text/event-stream`` → ``"sse"``, otherwise ``"chunked"``. The body
        value wins over the header.

        Raises:
            ValueError: ``stream_format`` is neither ``None`` nor one of the two names (request input —
                the caller answers HTTP 400).
        """
        if stream_format is None:
            accept = self.request.headers.get("Accept", "") or ""
            # FILL IN: return "sse" when "text/event-stream" appears in `accept` (case-insensitive), else "chunked"
            #   — bounded by AC3 and the "Accept and output format" gotcha (no other header changes behaviour).
        # FILL IN: accept only str values whose .strip().lower() is "chunked" or "sse"; anything else (non-str, "",
        #   "ndjson") raises ValueError(f"Invalid stream_format {stream_format!r}: expected 'chunked' or 'sse'")
        #   — bounded by AC2, AC4, AC5 and test_resolve_stream_format_rejects_unknown.
```
**Why**: spec §3 M2 skeleton — name, signature and docstring are fixed.

Block B — selector in `post`.
```python
# occurrences: 1 (verified: grep -c 'use_stream = data.pop("stream", False)' handlers/agent.py) — line 1810
# REPLACE the comment line above it (`# Chunked HTTP streaming (no SSE/WS/NDJSON):`, 1 occurrence, line 1809) with:
        # HTTP streaming: chunked text/plain (default) or Server-Sent Events (FEAT-952):
# AFTER — insert below `use_stream = data.pop("stream", False)`:
        # FEAT-952: framing selector, popped unconditionally so it never reaches the bot; a client "sse" key would
        # collide with the explicit sse= keyword passed to _handle_stream_response next to **data.
        stream_format = data.pop("stream_format", None)
        data.pop("sse", None)
        try:
            stream_framing = self._resolve_stream_format(stream_format)
        except ValueError as exc:
            return self.error(str(exc), status=400)

# occurrences: 1 (verified: grep -c 'suggestions_trailer=suggestions_trailer,' handlers/agent.py) — line 2031
# AFTER — insert below it, inside the `return await self._handle_stream_response(` call:
                        sse=(stream_framing == "sse"),
```
**Why**: AC2–AC5, AC13. `stream_framing` is a new local; the existing local named `turn_scope` (line 1897)
is unrelated and untouched.

Block C — docstring.
```python
# occurrences: 1 (verified: grep -c '- When ``stream=true``: HTTP chunked ``text/plain`` response.' handlers/agent.py) — lines 1625-1627
# FILL IN: keep the existing three lines (they describe the default), then add a bullet:
#   ``stream_format`` ("chunked" default | "sse", case-insensitive) or ``Accept: text/event-stream`` selects
#   Server-Sent Events (``X-Parrot-Stream: sse``) with the events chunk, tool_event, message, auth_required,
#   suggestions, done / error; the body field wins; any other value → HTTP 400.
#   Bounded by spec §2 Overview; no other docstring change.
```

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` (MODIFY)
```python
# occurrences: n/a — file created by TASK-5998; APPEND at end of file (reuse agent_module / AgentTalk /
#   SimpleNamespace already defined or imported at its top; add `import inspect` to the top imports).


def _selector(accept: str | None) -> Any:
    handler = object.__new__(AgentTalk)
    headers = {} if accept is None else {"Accept": accept}
    handler._request = SimpleNamespace(headers=headers)  # web.View.request reads self._request
    return handler


@pytest.mark.parametrize(
    ("value", "accept", "expected"),
    [
        ("sse", None, "sse"),
        ("SSE", None, "sse"),
        ("chunked", None, "chunked"),
        (None, "text/event-stream", "sse"),
        (None, "application/json", "chunked"),
        ("chunked", "text/event-stream", "chunked"),
    ],
)
def test_resolve_stream_format(value: Any, accept: str | None, expected: str) -> None:
    assert _selector(accept)._resolve_stream_format(value) == expected


@pytest.mark.parametrize("value", ["ndjson", 1, ""])
def test_resolve_stream_format_rejects_unknown(value: Any) -> None:
    with pytest.raises(ValueError):
        _selector("text/event-stream")._resolve_stream_format(value)


def test_voice_endpoint_inherits_stream_path() -> None:
    agent_voice = pytest.importorskip("parrot.handlers.agent_voice")
    # FILL IN: assert AgentVoiceTalk._handle_stream_response is AgentTalk._handle_stream_response, and that
    #   "_handle_stream_response" not in AgentVoiceTalk.__dict__; assert inspect.getsource(AgentVoiceTalk.post)
    #   contains "super().post()" — bounded by spec §4 Integration Tests row.
```
**Why**: the parametrize rows are exactly spec §4's; `_selector` avoids building an aiohttp app (spec §4 Test Data).

### FILL IN checklist
- [ ] `agent.py::AgentTalk._resolve_stream_format` — Accept fallback; bounded by AC3
- [ ] `agent.py::AgentTalk._resolve_stream_format` — value validation; bounded by AC2/AC4/AC5
- [ ] `agent.py::AgentTalk.post` docstring — SSE bullet; bounded by spec §2
- [ ] `test_agenttalk_sse_stream.py::test_voice_endpoint_inherits_stream_path` — assertions; bounded by spec §4

---

## Acceptance Criteria

- [ ] AC2 — `stream: true` + `stream_format: "sse"` (any case) selects SSE (`sse=True` reaches the stream path)
- [ ] AC3 — `stream: true` + `Accept: text/event-stream`, no `stream_format` → SSE
- [ ] AC4 — `stream_format: "chunked"` + `Accept: text/event-stream` → chunked
- [ ] AC5 — any other `stream_format` → HTTP 400, returned before the bot is invoked
- [ ] AC6 — `stream` false/absent, INFOGRAPHIC / INTERACTIVE and the HITL resume branch answer as today (the selector only adds `sse=` at the stream call)
- [ ] AC13 — `stream_format` (and a stray `sse` key) never reach the bot
- [ ] `test_voice_endpoint_inherits_stream_path` passes
- [ ] TASK-5998's tests and the three pinned chunked test files still pass
- [ ] `ruff check packages/ai-parrot-server/src/parrot/handlers/agent.py packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` passes

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_suggestions_trailer.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agent_a2ui_stream.py -q`

---

## Test Specification

| Test | Asserts |
|---|---|
| `test_resolve_stream_format` | the six parametrized rows of spec §4 (body value, Accept, expected framing) |
| `test_resolve_stream_format_rejects_unknown` | `"ndjson"`, `1`, `""` raise `ValueError` |
| `test_voice_endpoint_inherits_stream_path` | `AgentVoiceTalk` inherits `_handle_stream_response` unchanged and its `post` wraps `super().post()` |

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug agent-talk-streaming-sse --feature-id FEAT-952`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-5998 must be `"done"` in `sdd/tasks/index/agent-talk-streaming-sse.json`
4. **Verify the Codebase Contract** — re-run each `grep -c`; confirm `_handle_stream_response` now has `sse: bool = False`
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot-server/src`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-5999 agent-talk-streaming-sse verified` (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-5999
- Feature: agent-talk-streaming-sse
- Implementation SHA: 7376b5e6ad2d56572beac24f20d20fe9f1c60f7d
- Closed at (UTC): 2026-12-04T00:49:25+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| review | No corrections; merge-tier validation 27 passed. feedback_id coder-review:117755146ba6e2bf4b320813 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 210.8s · Tokens: n/a |
