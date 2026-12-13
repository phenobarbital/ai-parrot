# HOTFIX-turn-bus-unconfigured-1: An unconfigured turn bus logs one WARNING instead of an ERROR

**Feature**: turn-bus-unconfigured — an unconfigured turn bus is "disabled", not a startup ERROR
**Spec**: `sdd/briefs/turn-bus-unconfigured.brief.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1-2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

On the standard server startup the FEAT-886 turn bus is always attempted. When neither
`PARROT_TURN_BUS_REDIS_URL` nor `PARROT_TURN_BUS_OUTBOX_DIR` is set, `_build_bus` raises a plain `RuntimeError` and
`BotManager._start_turn_persistence` logs it at ERROR with a full traceback on every start (brief, Problem). The
brief's decisions: an unconfigured bus on the flag-less standard startup is logged as one WARNING without traceback;
an explicit `setup_registry_only(app, turn_persistence=True)` opt-in that is unconfigured stays an ERROR with
traceback; a partial configuration (exactly one variable set) and every other failure keep today's ERROR.

## Scope

1. In `packages/ai-parrot/src/parrot/storage/turn_bus.py`:
   - Add `class TurnPersistenceNotConfigured(RuntimeError)` with a Google-style docstring ("Neither
     `PARROT_TURN_BUS_REDIS_URL` nor `PARROT_TURN_BUS_OUTBOX_DIR` is set: turn persistence is disabled.").
     Place it after the `TurnPersistence` dataclass.
   - Add a public `def turn_persistence_configured() -> bool:` returning `True` when **either**
     `_setting("PARROT_TURN_BUS_REDIS_URL")` or `_setting("PARROT_TURN_BUS_OUTBOX_DIR")` is set. Place it next to
     `_resolve_outbox_dir`.
   - At the very start of `_build_bus`, before the Redis URL check:
     `if not turn_persistence_configured(): raise TurnPersistenceNotConfigured(...)` with the message
     `"turn persistence is not configured (PARROT_TURN_BUS_REDIS_URL and PARROT_TURN_BUS_OUTBOX_DIR are unset)"`.
     The existing `RuntimeError` messages for a partial configuration stay byte-identical.
   - Extend the `Raises:` section of `setup_turn_persistence`'s docstring with `TurnPersistenceNotConfigured`.
2. In `packages/ai-parrot-server/src/parrot/manager/manager.py`:
   - Import `TurnPersistenceNotConfigured` in the existing `from ..storage.turn_bus import ...` line (line 69).
   - Change the signature to
     `async def _start_turn_persistence(self, app: web.Application, chat_storage: ChatStorage, *, required: bool = False) -> None:`
     and document `required` (True when the host explicitly opted in).
   - Before the existing `except Exception` clause, add `except TurnPersistenceNotConfigured as exc:`:
     when `required`, log exactly what the generic branch logs today (ERROR, same message, `exc_info=True`);
     otherwise `self.logger.warning("Turn persistence disabled, agents run without ChatStorage: %s", exc)` with no
     `exc_info`. Both branches `return` without touching `app` or `_durable_memory`.
   - In `_start_registry_only_persistence` (line 3332) call `self._start_turn_persistence(app, chat_storage, required=True)`.
     The standard path (line 3414) keeps calling it without `required`.
   - Update the method docstring: unconfigured → WARNING (ERROR when `required`), any other failure → ERROR (Q16).
3. In `wiki/memory/durable-conversation-memory.md` (Operator settings, lines 162-170): change the two "unset
   (required)" defaults to "unset (required to enable)" and replace the sentence "A bus that fails to start is
   logged at ERROR and the server runs without persistence." with: with neither `PARROT_TURN_BUS_REDIS_URL` nor
   `PARROT_TURN_BUS_OUTBOX_DIR` set, the standard startup treats persistence as disabled and logs one WARNING without
   a traceback; a partial configuration, an unreachable Redis, an unwritable outbox directory, or an unconfigured
   explicit `turn_persistence=True` opt-in is logged at ERROR and the server runs without persistence.
4. Tests (see Test Specification).

**NOT in scope**: `conf.py`, `setup_turn_persistence` logic beyond its docstring, `_resolve_outbox_dir`, the
ChatStorage initialization failure handling (in `_start_registry_only_persistence` and on the standard startup path
around `chat_storage.initialize()`), spec Q16's text, any new setting or enable flag.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/storage/turn_bus.py` | MODIFY | `TurnPersistenceNotConfigured`, `turn_persistence_configured()`, early raise in `_build_bus` |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | `required` flag, WARNING branch, registry-only passes `required=True` |
| `wiki/memory/durable-conversation-memory.md` | MODIFY | Document the disabled state |
| `packages/ai-parrot/tests/unit/storage/test_turn_bus_setup.py` | MODIFY | Unconfigured vs partial-config tests |
| `packages/ai-parrot-server/tests/manager/test_turn_persistence_wiring.py` | MODIFY | WARNING vs ERROR startup tests |

## Codebase Contract (Anti-Hallucination)

### Verified anchors (origin/dev @ c380c0a3d7, 2026-12-01)

- `packages/ai-parrot/src/parrot/storage/turn_bus.py:50` — `def _setting(name: str) -> Optional[str]:` (reads
  `parrot.conf` at call time; `None`/`""` → `None`).
- `packages/ai-parrot/src/parrot/storage/turn_bus.py:56` — `def _resolve_outbox_dir() -> Path:`; line 64 raises
  `RuntimeError("PARROT_TURN_BUS_OUTBOX_DIR is required when turn persistence is enabled")`.
- `packages/ai-parrot/src/parrot/storage/turn_bus.py:157` — `def _build_bus(holder: Dict[str, Any]) -> EventBus:`;
  line 159 `redis_url = _setting("PARROT_TURN_BUS_REDIS_URL")`; line 161 raises
  `RuntimeError("PARROT_TURN_BUS_REDIS_URL is required when turn persistence is enabled")`.
- `packages/ai-parrot/src/parrot/storage/turn_bus.py:297` —
  `async def setup_turn_persistence(chat_storage: ChatStorage, *, bus: Any = None) -> TurnPersistence:`; line 312
  `bus = bus if bus is not None else _build_bus(holder)` runs before any subscription or
  `attach_deletion_publisher` call.
- `packages/ai-parrot/src/parrot/storage/turn_bus.py:34` — `class TurnPersistence:` (dataclass). The module has no
  `__all__`.
- `packages/ai-parrot/src/parrot/storage/chat.py:150` — `attach_deletion_publisher(...)` stores the callable on
  `self._deletion_publisher`.
- `packages/ai-parrot-server/src/parrot/manager/manager.py:69` —
  `from ..storage.turn_bus import TurnPersistence, setup_turn_persistence, shutdown_turn_persistence`.
- `packages/ai-parrot-server/src/parrot/manager/manager.py:3227` —
  `async def _start_turn_persistence(self, app: web.Application, chat_storage: ChatStorage) -> None:`; lines
  3229-3233: `try: handle = await setup_turn_persistence(chat_storage)` / `except Exception as exc:` /
  `self.logger.error("Turn persistence not started, agents run without ChatStorage: %s", exc, exc_info=True)` /
  `return`.
- `packages/ai-parrot-server/src/parrot/manager/manager.py:3332` — `await self._start_turn_persistence(app, chat_storage)`
  inside `_start_registry_only_persistence` (reached only via `setup_registry_only(app, turn_persistence=True)`,
  parameter at line 3170).
- `packages/ai-parrot-server/src/parrot/manager/manager.py:3414` — `await self._start_turn_persistence(app, chat_storage)`
  on the standard startup path.
- Test helpers in `packages/ai-parrot-server/tests/manager/test_turn_persistence_wiring.py`: `_manager()` (line 85),
  `_bot(name="alpha", **kw)` (line 91), fixture `storage` (line 96). `test_bus_start_failure_does_not_block_startup`
  (line 204) patches `parrot.manager.manager.setup_turn_persistence` and asserts on `caplog.records`.
- Test helpers in `packages/ai-parrot/tests/unit/storage/test_turn_bus_setup.py`: fixtures `backend` and
  `chat_storage` (lines 38-49); `from parrot import conf`; settings are patched with
  `monkeypatch.setattr(conf, "<NAME>", value, raising=False)`.

### Does NOT Exist

- No `TurnPersistenceNotConfigured`, no `turn_persistence_configured()`, no `PARROT_TURN_PERSISTENCE` /
  `TURN_PERSISTENCE_ENABLED` setting, no `required` parameter on `_start_turn_persistence` — all are introduced (or,
  for the settings, deliberately not introduced) by this task.

## Acceptance Criteria

- [ ] **AC-1**: With both `PARROT_TURN_BUS_REDIS_URL` and `PARROT_TURN_BUS_OUTBOX_DIR` unset, `_build_bus({})` raises
      `TurnPersistenceNotConfigured`, which `isinstance(..., RuntimeError)`; `turn_persistence_configured()` is
      `False`.
- [ ] **AC-2**: With exactly one of the two set, `turn_persistence_configured()` is `True` and `_build_bus({})` raises
      the existing plain `RuntimeError` (not `TurnPersistenceNotConfigured`) with the existing message.
- [ ] **AC-3**: `setup_turn_persistence(chat_storage)` with both unset raises `TurnPersistenceNotConfigured` and
      leaves `chat_storage._deletion_publisher` unset (`None`).
- [ ] **AC-4**: `BotManager._start_turn_persistence(app, storage)` (default `required=False`) whose setup raises
      `TurnPersistenceNotConfigured` emits exactly one WARNING record containing "Turn persistence disabled", with
      `exc_info` unset, and no ERROR record; `"turn_persistence" not in app` and a bot added afterwards has no
      `turn_publisher` / `hydration_source`.
- [ ] **AC-5**: `setup_registry_only(app, turn_persistence=True)` whose setup raises `TurnPersistenceNotConfigured`
      logs an ERROR record containing "Turn persistence not started" with `exc_info` set; startup completes.
- [ ] **AC-6**: All existing tests in both test files pass unchanged (including
      `test_bus_start_failure_does_not_block_startup`, `test_setup_requires_redis_url`,
      `test_setup_requires_writable_outbox`).

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/storage/test_turn_bus_setup.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src pytest packages/ai-parrot-server/tests/manager/test_turn_persistence_wiring.py -q`

## Test Specification

In `packages/ai-parrot/tests/unit/storage/test_turn_bus_setup.py` (import the two new names in the existing
`from parrot.storage.turn_bus import (...)` block):

- `test_unconfigured_bus_raises_not_configured(monkeypatch)` — both settings `None` → AC-1.
- `test_partial_config_is_not_reported_as_unconfigured(monkeypatch, tmp_path)` — parametrize over (Redis set, outbox
  unset) and (Redis unset, outbox = `tmp_path`) → AC-2; assert with `pytest.raises(RuntimeError, match=...)` and
  `not isinstance(exc_info.value, TurnPersistenceNotConfigured)`.
- `async def test_setup_unconfigured_attaches_nothing(monkeypatch, chat_storage)` — AC-3.

In `packages/ai-parrot-server/tests/manager/test_turn_persistence_wiring.py` (import `TurnPersistenceNotConfigured`
from `parrot.storage.turn_bus`):

- `async def test_unconfigured_bus_on_standard_startup_logs_one_warning(monkeypatch, caplog, storage)` — patch
  `parrot.manager.manager.setup_turn_persistence` with an async function raising `TurnPersistenceNotConfigured`, call
  `await mgr._start_turn_persistence(app, storage)` directly on `web.Application()` / `_manager()`; set
  `caplog.set_level(logging.WARNING)` → AC-4.
- `async def test_unconfigured_bus_with_explicit_opt_in_stays_error(monkeypatch, caplog, storage)` — same patch plus
  `parrot.manager.manager.ChatStorage` → `lambda: storage`; `setup_registry_only(app, turn_persistence=True)`, run
  `web.AppRunner(app).setup()` and clean up as `test_bus_start_failure_does_not_block_startup` does → AC-5.

## Agent Instructions

1. Work in this worktree only; verify every anchor above before editing.
2. `ruff check --fix` and `black -l 120` on the four Python files; run the validation commands.
3. Commit only the five listed files:
   `fix(turn-bus-unconfigured): HOTFIX-turn-bus-unconfigured-1 — unconfigured turn bus logs one WARNING`.

## Completion Note

**Status**: done. Seat: gpt-5.6-terra · Backend: codex · Attempts: 1 · Duration: 270s · Tokens: n/a.
Implemented as specified: `TurnPersistenceNotConfigured`, `turn_persistence_configured()`, early raise in `_build_bus`,
`required` flag on `BotManager._start_turn_persistence` (registry-only passes `required=True`), wiki update, tests.
Validation: test_turn_bus_setup.py 26 passed/1 skipped; test_turn_persistence_wiring.py 14 passed.
Review: diff read against ACs 1-6, no fixes needed (fix_commits=[]; review_ref recorded).
