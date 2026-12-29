---
kind: brief
slug: a2a-inbound-text-normalize
key: a2a-inbound-text-normalize
base_branch: main
source:
  type: text
  ref: "user request 2026-12-29 — normalize inbound A2A message text"
  url: null
jira_issue_key: NAV-11081
ledger_issue: null
ledger_issues: []
claim_actor: null
created: '2026-12-29'
---

# Brief: Normalize inbound A2A message text

## Problem

The A2A server hands the text of an inbound message to the agent exactly as received. Format code points that
render as nothing (zero-width space, word joiner, byte-order mark, soft hyphen, the tag block) stay in the text, so
the string the agent receives is not the string a person reads in a log or a client. The request is to normalize
that text once, at the server boundary.

## Root cause

`Message.get_text` is a plain join of the text parts (`packages/ai-parrot/src/parrot/a2a/models.py:270`) and the
server uses its result unchanged in both inbound paths:

- `A2AServer.process_message` — `packages/ai-parrot-server/src/parrot/a2a/server.py:929`
  (`question = message.get_text()`), which reaches `self.agent.ask(question, **kwargs)` in `_ask_agent`
  (`server.py:1117`);
- `A2AServer._emit_message_stream` — `server.py:1442` (same statement), which reaches
  `_stream_with_ask_stream` (`server.py:1446`) or `_stream_fallback` (`server.py:1449`).

No step between the two normalizes the text.

## Research findings

- Anchors verified on `origin/main` @ `ced054496a`; `server.py` and `models.py` have the same lines on `origin/dev`.
- `question = message.get_text()` occurs exactly twice in `server.py`.
- `Message.get_text` has other callers that read status messages from remote agents
  (`parrot/a2a/client.py:343`, `client.py:621`, `router.py:1003`, `orchestrator.py:759`, `orchestrator.py:824`,
  `mixin.py:575`). Changing it would change those too.
- `parrot/security/` has no text-normalization helper; `text_normalize.py` does not exist.
- `ai-parrot-server` depends on `ai-parrot` without a version floor
  (`packages/ai-parrot-server/pyproject.toml:29`).
- Existing server tests: `packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py` (aiohttp test client, a
  `MagicMock` agent with `ask = AsyncMock(...)` and no `ask_stream`, so streaming takes `_stream_fallback`).
- No related open ledger issue for the files involved.

## Decisions

Settled with the user, 2026-12-29:

1. **Base branch: `main`** (hotfix).
2. **Normalize at the two server call sites**, not in `Message.get_text`.
3. **New helper in core**: `packages/ai-parrot/src/parrot/security/text_normalize.py`.
4. **Removed**: U+200B, U+2060, U+FEFF, U+00AD and U+E0000–U+E007F.
5. **Kept**: U+200C and U+200D (needed by Persian, Indic scripts and emoji sequences) and the bidirectional
   controls U+202A–U+202E and U+2066–U+2069.
6. **Out of scope**: other inbound channels (HTTP handlers, Telegram and the rest), structured `data` parts, and
   the behaviour for a message whose text is empty after normalization (unchanged).

Consequences to know:

- Removing the tag block also changes the three subdivision flag emoji (England, Scotland, Wales) into a plain
  black flag.
- The server change imports a module that only a core release with this change has, so `ai-parrot` and
  `ai-parrot-server` must be released together. `/release` bumps every workspace package, which covers it.

## Fix plan

- **HOTFIX-a2a-inbound-text-normalize-1** — Add `strip_format_characters` in `parrot/security/text_normalize.py`
  and apply it at `server.py:929` and `server.py:1442`, with tests for the helper and for both routes.

## Validation commands

- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot/tests/security/test_text_normalize.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot-server/tests/unit/test_a2a_inbound_text.py packages/ai-parrot-server/tests/unit/test_a2a_v1_server.py -q`
