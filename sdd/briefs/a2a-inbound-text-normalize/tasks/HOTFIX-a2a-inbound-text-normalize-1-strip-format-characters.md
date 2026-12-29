# HOTFIX-a2a-inbound-text-normalize-1: Normalize inbound A2A message text

**Feature**: a2a-inbound-text-normalize — normalize inbound A2A message text
**Spec**: `sdd/briefs/a2a-inbound-text-normalize.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

The A2A server passes the text of an inbound message to the agent exactly as received. The brief (Decisions 2-5)
asks for one normalization step at the server boundary that drops a fixed set of format code points.

## Scope

1. Create `packages/ai-parrot/src/parrot/security/text_normalize.py` with one public function,
   `strip_format_characters(text: str) -> str`, which removes exactly these code points and nothing else:
   U+00AD, U+200B, U+2060, U+FEFF and every code point from U+E0000 to U+E007F inclusive.
2. In `packages/ai-parrot-server/src/parrot/a2a/server.py`, wrap both occurrences of
   `question = message.get_text()` (in `A2AServer.process_message` and `A2AServer._emit_message_stream`) so they
   read `question = strip_format_characters(message.get_text())`, and add the import.
3. Write the tests in the Test Specification.

**NOT in scope**: `Message.get_text` and `packages/ai-parrot/src/parrot/a2a/models.py`;
`parrot/security/__init__.py` (do not re-export the helper); structured `data` parts (`message.get_data()`);
`resume_from_oauth_callback`; any other inbound channel; the handling of a message whose text becomes empty;
U+200C, U+200D, U+202A–U+202E and U+2066–U+2069, which must be kept.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/security/text_normalize.py` | CREATE | `strip_format_characters` |
| `packages/ai-parrot/tests/security/test_text_normalize.py` | CREATE | Helper unit tests |
| `packages/ai-parrot-server/src/parrot/a2a/server.py` | MODIFY | Import the helper; apply it at both call sites |
| `packages/ai-parrot-server/tests/unit/test_a2a_inbound_text.py` | CREATE | Route tests for send and stream |

---

## Codebase Contract (Anti-Hallucination)

### Verified anchors (origin/main @ ced054496a, 2026-12-29)

- `packages/ai-parrot-server/src/parrot/a2a/server.py:929` — `            question = message.get_text()` inside
  `A2AServer.process_message` (defined at line 898).
- `packages/ai-parrot-server/src/parrot/a2a/server.py:1442` — the same statement inside
  `A2AServer._emit_message_stream` (defined at line 1395).
- The statement occurs exactly twice in the file
  (`grep -c "question = message.get_text()" packages/ai-parrot-server/src/parrot/a2a/server.py` → `2`).
- `server.py:36` — `from parrot.outputs.formats.text import markdown_to_plain`; `server.py:37` —
  `from parrot.a2a.models import (`. The new import goes between them.
- `packages/ai-parrot/src/parrot/a2a/models.py:270` — `def get_text(self) -> str:` returns
  `" ".join(p.text for p in self.parts if p.text)`. Read-only reference.
- `packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py` — the fixture pattern to copy: a `MagicMock` agent
  with `name`, `description`, `tags = []`, `ask = AsyncMock(return_value=...)`, `tool_manager = None`,
  `tools = []`, and `del agent.ask_stream`; the app is built with
  `A2AServer(mock_agent, capabilities=AgentCapabilities(streaming=True))` and
  `server.setup(app, url="https://test.example.com/a2a")`.
- Routes used by the existing tests: `POST /a2a/message/send` (v0.3, role `"user"`),
  `POST /a2a/message:send` and `POST /a2a/message:stream` (header `A2A-Version: 1.0`, role `"ROLE_USER"`).
- `packages/ai-parrot/tests/security/__init__.py` exists.

### Verified Imports

```python
from parrot.a2a.server import A2AServer            # packages/ai-parrot-server/src/parrot/a2a/server.py:86
from parrot.a2a.models import AgentCapabilities    # used by test_a2a_v1_server.py
```

### Does NOT Exist

- ~~`parrot.security.text_normalize`~~ — created by this task.
- ~~`parrot.security.strip_format_characters`~~ — the helper is NOT exported from the package `__init__`; import
  it from the submodule.
- ~~a `conftest.py` in `packages/ai-parrot-server/tests/unit/`~~ — define the fixtures in the new test file.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/security/text_normalize.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/security/test_text_normalize.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-server/src/parrot/a2a/server.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/unit/test_a2a_inbound_text.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/a2a/server.py#A2AServer.process_message",
    "sym:packages/ai-parrot-server/src/parrot/a2a/server.py#A2AServer._emit_message_stream"
  ]
}
```

---

## Implementation Notes

- Write every code point in source as an escape (`"\u200b"`, `"\U000e0041"`), never as the literal character.
- The helper is pure and synchronous; it needs no logger.
- No new dependency.

---

## Implementation Blueprint

### `packages/ai-parrot/src/parrot/security/text_normalize.py` (CREATE)

```python
"""Normalization of text received from external callers."""

from __future__ import annotations

_DROPPED_CODE_POINTS: tuple[int, ...] = (0x00AD, 0x200B, 0x2060, 0xFEFF)
_TAG_BLOCK: range = range(0xE0000, 0xE0080)
_TRANSLATION: dict[int, None] = dict.fromkeys((*_DROPPED_CODE_POINTS, *_TAG_BLOCK))


def strip_format_characters(text: str) -> str:
    """Remove a fixed set of non-rendering format code points from ``text``.

    Removes U+00AD, U+200B, U+2060, U+FEFF and the tag block U+E0000 to U+E007F.
    U+200C, U+200D and the bidirectional controls are kept, because scripts and
    emoji sequences depend on them.

    Args:
        text: The text to normalize.

    Returns:
        ``text`` without the code points listed above.
    """
    return text.translate(_TRANSLATION)
```

### `packages/ai-parrot-server/src/parrot/a2a/server.py` (MODIFY)

```python
# AFTER `from parrot.outputs.formats.text import markdown_to_plain` (line 36)
from parrot.security.text_normalize import strip_format_characters

# occurrences: 2 — replace BOTH (lines 929 and 1442)
            question = strip_format_characters(message.get_text())
```

---

## Acceptance Criteria

- [ ] **AC-1**: `strip_format_characters` removes U+00AD, U+200B, U+2060, U+FEFF and every code point in
      U+E0000–U+E007F, wherever they appear in the string.
- [ ] **AC-2**: It returns unchanged a string that contains U+200C, U+200D, U+202E, U+2066, an emoji ZWJ sequence
      and ordinary non-ASCII text; `""` returns `""`.
- [ ] **AC-3**: `POST /a2a/message/send` with a text part `"Hel\u200blo\U000e0041 world"` calls `agent.ask` with
      `"Hello world"` as its first positional argument.
- [ ] **AC-4**: The same holds for `POST /a2a/message:stream`.
- [ ] **AC-5**: `packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py` still passes unchanged.
- [ ] **AC-6**: `git diff origin/main -- packages/ai-parrot/src/parrot/a2a/models.py` is empty.

---

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot/tests/security/test_text_normalize.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot-server/tests/unit/test_a2a_inbound_text.py packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py -q`

---

## Test Specification

`packages/ai-parrot/tests/security/test_text_normalize.py`:

- `test_removes_listed_code_points` — parametrized over `"\u00ad"`, `"\u200b"`, `"\u2060"`, `"\ufeff"`,
  `"\U000e0000"`, `"\U000e0041"`, `"\U000e007f"`: `strip_format_characters(f"a{ch}b") == "ab"` (AC-1).
- `test_removes_whole_tag_block` — a string of every code point in `range(0xE0000, 0xE0080)` becomes `""` (AC-1).
- `test_keeps_joiners_and_bidi_controls` — parametrized over `"\u200c"`, `"\u200d"`, `"\u202e"`, `"\u2066"`:
  the string is returned unchanged (AC-2).
- `test_keeps_emoji_sequence_and_plain_text` — `"\U0001f468\u200d\U0001f469\u200d\U0001f467 caf\u00e9"` is
  returned unchanged; `""` returns `""` (AC-2).

`packages/ai-parrot-server/tests/unit/test_a2a_inbound_text.py` (fixtures copied from `test_a2a_v1_server.py`):

- `test_message_send_normalizes_text` — post to `/a2a/message/send` with role `"user"`; assert status 200 and
  `mock_agent.ask.call_args.args[0] == "Hello world"` (AC-3).
- `test_message_stream_normalizes_text` — post to `/a2a/message:stream` with `A2A-Version: 1.0` and role
  `"ROLE_USER"`; read the whole body with `await resp.text()`, then make the same assertion (AC-4).

---

## Agent Instructions

1. Work in this worktree only; verify every anchor above before editing (line numbers may have moved).
2. Run `ruff check` and `black -l 120` on the Python files you changed, then the validation commands.
3. Commit only the four listed files:
   `fix(a2a-inbound-text-normalize): HOTFIX-a2a-inbound-text-normalize-1 — normalize inbound A2A message text`.
4. Keep commit messages, comments and docstrings to what the code does, as in the blueprint.

---

## Completion Note

Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 184s · Tokens: n/a

Implemented in `3a9f94544e` (the four listed files). No review corrections.

Validation: merge-tier run `39e5aa0a:HOTFIX-1:merge` exited 0 (93, 13, 110, 92, 14 and 43 passed across its six
pytest invocations; 5 and 54 deselected by markers). `models.py` is unchanged against `origin/main` (AC-6).

Reuse Assessment: `msteams/wrapper.py` (inline replacement map) and `a2ui/graph/mermaid_source.py`
(`_INVISIBLE_RE`) are private and use different code point sets; the latter also removes U+200C and U+200D.
Decision: keep the new core helper.
