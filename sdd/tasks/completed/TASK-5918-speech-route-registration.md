# TASK-5918: Mount the speech routes in `BotManager` (`_register_speech_routes`)

**Feature**: FEAT-941 — Voice Speak & Transcribe Endpoints (HTTP + WebSocket)
**Spec**: `sdd/specs/voice-speak-transcribe-endpoints.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5915, TASK-5916, TASK-5917
**Assigned-to**: unassigned

---

## Context

Implements spec §3 **Module 6** (AC10). Mounts the three new routes next to the existing voice routes, under the
same optional-integration guard, and closes the shared synthesizers on app cleanup (`AgentSpeak` and `/ws/speak`
use `get_shared_synthesizer` for agent-default voices; nothing closes that cache today).

---

## Scope

**Ladder**: R6 · reuses the `_register_transcribe_route` pattern (manager.py:1956), call site manager.py:2669, `close_shared_synthesizers` (tts/synthesizer.py:213) · est. 40 LOC

- Add `BotManager._register_speech_routes(self, router, app) -> bool` before `_build_broadcast_service`.
- Call it right after `self._register_voice_chat_routes(self.app)` in route setup.
- Create `test_speech_routes_mount.py`.

**NOT in scope**: auth-middleware exclusions for `/ws/transcribe/*` and `/ws/speak/*` (the host does it — documented
in TASK-5919); changing any other `_register_*` method; per-route feature flags.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | New `_register_speech_routes` + one call |
| `packages/ai-parrot-server/tests/handlers/test_speech_routes_mount.py` | CREATE | Routes mounted; ImportError → warning, False; cleanup hook |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from aiohttp import web                                       # manager.py:18
# lazy — inside _register_speech_routes only:
from ..handlers.agent_speak import AgentSpeak                 # created by TASK-5915
from ..handlers.transcribe_ws import TranscribeWSHandler      # created by TASK-5916
from ..handlers.speak_ws import SpeakWSHandler                # created by TASK-5917
from parrot.voice.tts.synthesizer import close_shared_synthesizers   # tts/synthesizer.py:213
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/manager/manager.py
class BotManager:
    def _register_transcribe_route(self, router) -> bool          # line 1956 — the pattern to mirror (lazy import,
                                                                  # warning naming 'ai-parrot-integrations[voice]', False)
    def _register_voice_chat_routes(self, app: web.Application) -> bool   # line 1988
    def _build_broadcast_service(self, app: web.Application):    # line 2028 — insert the new method ABOVE it
    # route setup (same method as `router.add_view("/api/v1/agents/chat/{agent_id}", AgentTalk)`, line 2498):
        self._register_transcribe_route(router)                  # line 2666
        self._register_voice_chat_routes(self.app)               # line 2669 — insert the call BELOW it

# packages/ai-parrot-integrations/src/parrot/voice/tts/synthesizer.py
async def close_shared_synthesizers() -> None                    # line 213 — takes NO arguments; aiohttp on_cleanup
                                                                 # callbacks receive `app` → wrap it

# Existing test pattern — tests/handlers/test_transcribe_stt.py:449 test_manager_registers_transcribe_route:
#   app = web.Application(); manager = BotManager.__new__(BotManager); manager.logger = MagicMock()
#   paths = [r.resource.canonical for r in app.router.routes()]
```

### Does NOT Exist
- ~~`BotManager._register_speech_routes`~~ — this task adds it.
- ~~An existing `on_cleanup` hook for `close_shared_synthesizers`~~ (`grep -rn close_shared_synthesizers packages/*/src` → only its definition and `tts/__init__.py` re-export).
- ~~`TranscribeWSHandler.setup_routes` / `SpeakWSHandler.setup_routes`~~ — mount `Handler().handle` with `app.router.add_get`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/manager/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_speech_routes_mount.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._register_transcribe_route",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._register_voice_chat_routes",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._build_broadcast_service",
    "sym:packages/ai-parrot-integrations/src/parrot/voice/tts/synthesizer.py#close_shared_synthesizers"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Boot must never fail because of these routes: an `ImportError` from the three handler modules → warning naming
  `'ai-parrot-integrations[voice]'`, return `False`, mount nothing.
- The handler modules import the voice stack lazily, so they usually import fine without it — the routes then answer
  503 / close 4503 at request time (spec §2 close codes). That is intended.
- Register the cleanup hook only when `close_shared_synthesizers` imports; its absence does not unmount the routes.
- One `TranscribeWSHandler()` and one `SpeakWSHandler()` instance each (default `TokenValidator`, 30 s session re-check).

---

## Implementation Blueprint

### Steps (in order)
1. Insert `_register_speech_routes` above `_build_broadcast_service` — *why*: keeps the voice route helpers together.
2. Insert the call below `self._register_voice_chat_routes(self.app)` — *why*: same optional-integration block.
3. Write `test_speech_routes_mount.py`; run the Validation Commands.

### `packages/ai-parrot-server/src/parrot/manager/manager.py` (MODIFY) — new method
```python
# occurrences: 1 (verified: grep -cF '    def _build_broadcast_service(self, app: web.Application):' manager.py → line 2028)
# BEFORE — insert above `    def _build_broadcast_service(self, app: web.Application):`
    def _register_speech_routes(self, router, app: web.Application) -> bool:
        """Mount the FEAT-941 narration and transcription routes.

        ``POST /api/v1/agents/speak/{agent_id}`` (``AgentSpeak``), ``GET /ws/transcribe/{agent_id}``
        (``TranscribeWSHandler``) and ``GET /ws/speak/{agent_id}`` (``SpeakWSHandler``), under the same lazy-import
        guard as ``_register_transcribe_route``. Hosts must exclude ``/ws/transcribe/*`` and ``/ws/speak/*`` from the
        auth middleware (the sockets authenticate themselves).

        Args:
            router: The aiohttp ``UrlDispatcher`` for the HTTP view.
            app: The aiohttp Application (WebSocket routes and the cleanup hook).

        Returns:
            ``True`` if the routes were registered, ``False`` if skipped.
        """
        try:
            from ..handlers.agent_speak import AgentSpeak
            from ..handlers.speak_ws import SpeakWSHandler
            from ..handlers.transcribe_ws import TranscribeWSHandler
        except ImportError as exc:
            self.logger.warning(
                "Speech routes disabled (%s); install 'ai-parrot-integrations[voice]' to enable "
                "/api/v1/agents/speak/{agent_id}, /ws/transcribe/{agent_id} and /ws/speak/{agent_id}.",
                exc,
            )
            return False
        router.add_view("/api/v1/agents/speak/{agent_id}", AgentSpeak)
        app.router.add_get("/ws/transcribe/{agent_id}", TranscribeWSHandler().handle)
        app.router.add_get("/ws/speak/{agent_id}", SpeakWSHandler().handle)
        # FILL IN: try `from parrot.voice.tts.synthesizer import close_shared_synthesizers`; on success append
        #   `async def _close_speech_synthesizers(_app: web.Application) -> None: await close_shared_synthesizers()`
        #   to app.on_cleanup; ImportError → skip silently (debug log) — bounded by AC10.
        self.logger.info("Speech routes registered: /api/v1/agents/speak, /ws/transcribe, /ws/speak (FEAT-941).")
        return True

```
**Why**: mirrors `_register_transcribe_route` exactly (guard, warning text style, boolean result); the wrapper is
needed because `close_shared_synthesizers` takes no arguments while aiohttp passes `app` to cleanup callbacks.

### `manager.py` (MODIFY) — call site
```python
# occurrences: 1 (verified: grep -cF '        self._register_voice_chat_routes(self.app)' manager.py → line 2669)
# AFTER — insert below `        self._register_voice_chat_routes(self.app)`
        # FEAT-941: text-to-speech narration (HTTP + WS) and WS transcription. Same optional guard;
        # a missing [voice] extra logs a warning and skips the routes.
        self._register_speech_routes(router, self.app)
```

### `packages/ai-parrot-server/tests/handlers/test_speech_routes_mount.py` (CREATE)
```python
"""BotManager._register_speech_routes (FEAT-941, AC10)."""
from __future__ import annotations

import sys
from unittest.mock import MagicMock

from aiohttp import web


def _manager():
    from parrot.manager.manager import BotManager

    manager = BotManager.__new__(BotManager)
    manager.logger = MagicMock()
    return manager


def test_speech_routes_registered():
    app = web.Application()

    assert _manager()._register_speech_routes(app.router, app) is True

    paths = {r.resource.canonical for r in app.router.routes()}
    assert {"/api/v1/agents/speak/{agent_id}", "/ws/transcribe/{agent_id}", "/ws/speak/{agent_id}"} <= paths
    # FILL IN: assert one cleanup callback was appended when parrot.voice.tts.synthesizer imports — AC10.


def test_speech_routes_import_error_skips(monkeypatch):
    # FILL IN: monkeypatch.setitem(sys.modules, "parrot.handlers.speak_ws", None) → ImportError on import;
    #   result is False, logger.warning called once with 'ai-parrot-integrations[voice]', no route mounted — AC10.
    assert sys is not None
```

### FILL IN checklist
- [ ] Cleanup hook registration; AC10
- [ ] Cleanup assertion + ImportError test body; AC10

---

## Acceptance Criteria

- [ ] AC10: the three routes are mounted under the import guard; a missing module logs a warning and boot continues; `close_shared_synthesizers` runs on app cleanup.
- [ ] `ruff check packages/ai-parrot-server/src/parrot/manager/manager.py packages/ai-parrot-server/tests/handlers/test_speech_routes_mount.py` reports nothing new in the lines this task adds.
- [ ] `test_transcribe_stt.py::test_manager_registers_transcribe_route` still passes.

---

## Validation Commands
- `pytest packages/ai-parrot-server/tests/handlers/test_speech_routes_mount.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_transcribe_stt.py::test_manager_registers_transcribe_route -q`

---

## Test Specification

`test_speech_routes_registered`, `test_speech_routes_import_error_skips` — a real `web.Application`, a
`BotManager.__new__` instance with a mock logger (same pattern as `test_manager_registers_transcribe_route`).

---

## Agent Instructions

When you pick up this task:
1. **Work in the feature worktree** (`parrot sdd worktree ensure --slug voice-speak-transcribe-endpoints --feature-id FEAT-941`)
2. **Read the spec** (§3 Module 6)
3. **Check dependencies** — TASK-5915, TASK-5916 and TASK-5917 must be `done`
4. **Verify the Codebase Contract** (re-count both anchors; `manager.py` moves often); fix a stale entry here first
5. **Update status** → `"in-progress"`; commit only the index file
6. **Implement** from the blueprint; complete every `# FILL IN:`; never change a fixed signature or name
7. **Verify** — Validation Commands with `PYTHONPATH=packages/ai-parrot-server/src`
8. **Commit the code** — the two files above only
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5918 voice-speak-transcribe-endpoints verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note


- Task: TASK-5918
- Feature: voice-speak-transcribe-endpoints
- Implementation SHA: 24097feedb11bcb2709d71b490772b40cd5c4150
- Closed at (UTC): 2026-12-02T23:45:25+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| notes | Speech routes mounted as specified; no corrections. Merge-tier: 35 passed. |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 337.0s · Tokens: n/a |
