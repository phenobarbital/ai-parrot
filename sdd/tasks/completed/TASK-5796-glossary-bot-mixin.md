# TASK-5796: GlossaryMixin — inject glossary definitions on ask, ask_stream and invoke

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5779, TASK-5780, TASK-5782, TASK-5784
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 10 (injection half) and goals G3–G5, G8. Business agents opt in with
`class MyAgent(GlossaryMixin, Agent)`. Before the base call runs, the mixin resolves the tenant, matches the
question against the merged deployment glossary (agent-tenant > agent > shared-tenant > shared), binds the
rendered block to a ContextVar, and appends it in a cooperative `create_system_prompt` override. It never edits
`bots/base.py` or `bots/abstract.py`, and a glossary failure never fails the call.

---

## Scope

- Create `parrot/bots/mixins/glossary.py` with `GlossaryMixin` and the module ContextVar.
- Export `GlossaryMixin` lazily from `parrot/bots/mixins/__init__.py`.
- Write `packages/ai-parrot/tests/unit/bots/test_glossary_mixin.py`.

**NOT in scope**: the `define_term` tool and gap recording (TASK-5797, which extends this file).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/mixins/glossary.py` | CREATE | `GlossaryMixin` |
| `packages/ai-parrot/src/parrot/bots/mixins/__init__.py` | MODIFY | Lazy export |
| `packages/ai-parrot/tests/unit/bots/test_glossary_mixin.py` | CREATE | Unit + integration tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.utils.helpers import RequestContext, _current_ctx                 # verified: parrot/bots/base.py:25
from parrot.bots.prompts.segments import CacheableSegment                    # verified: segments.py:19 (text, cacheable)
from parrot.utils.tenancy import resolve_request_tenant                      # TASK-5779
from parrot.knowledge.wiki.glossary.locations import layer_dirs              # TASK-5782
from parrot.knowledge.wiki.glossary.view import GlossaryView                 # TASK-5784
from parrot.knowledge.wiki.glossary.models import GlossaryBudget             # TASK-5780
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/base.py
    async def invoke(self, question: str, session_id=None, user_id=None, use_conversation_history=True,
                     memory=None, ctx=None, response_model=None, **kwargs) -> AIMessage        # line 802
    async def ask(self, question: str, ..., ctx: Optional[RequestContext] = None, ..., **kwargs) -> AIMessage   # line 1261
    async def ask_stream(self, question: str, ...)   # line 2103 — an ASYNC GENERATOR (yields chunks)
    # All three call `await self.create_system_prompt(...)` inside the call; ask/ask_stream accept `tenant=`;
    # BaseBot binds current_tenant itself via _resolve_call_tenant (base.py:87): explicit, then ctx.kwargs["tenant"].
    # When ctx is None BaseBot uses _current_ctx.get() (base.py:1343).
# packages/ai-parrot/src/parrot/bots/abstract.py
    async def create_system_prompt(self, user_context="", vector_context="", kb_context="", pageindex_context="",
                                   metadata=None, memory_context=None, **kwargs) -> "Union[str, List]"   # line 4470
    # returns a str, or List[CacheableSegment] when prompt caching is on
# packages/ai-parrot/src/parrot/skills/mixin.py:290 — AGENTS_DIR resolution to copy:
    agents_dir = getattr(self, "_agents_dir", None) → Path(agents_dir); else `from parrot.conf import AGENTS_DIR`
    agent_id = getattr(self, "name", None) or getattr(self, "agent_id", "default")            # mixin.py:352
# packages/ai-parrot/src/parrot/bots/mixins/__init__.py
    "NarrativeMixin",                                         # line 29 (occurrences: 1) — inside __all__
    "NarrativeMixin": (".narrative", "NarrativeMixin"),       # line 40 (occurrences: 1) — inside _LAZY_IMPORTS
```

### Does NOT Exist
- ~~`parrot.bots.mixins.glossary`~~ — created here.
- ~~The question as an argument of `create_system_prompt`~~ — hence the ContextVar.
- ~~A tenant bound by BaseBot before the mixin's `ask` runs~~ — the mixin resolves it itself, same precedence.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/mixins/glossary.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/bots/mixins/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_glossary_mixin.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.invoke",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.create_system_prompt",
    "sym:packages/ai-parrot/src/parrot/bots/prompts/segments.py#CacheableSegment"
  ]
}
```

---

## Implementation Notes

### Key constraints
- The block is appended **after** `create_system_prompt` has rendered its template, so it is literal text
  (a `$name` in a definition is never substituted); on a list result it is a `CacheableSegment(cacheable=False)`
  so it never invalidates provider-side caching.
- `ask_stream` must stay an async generator: bind, `async for … yield`, reset in `finally`.
- ContextVar reset can raise `ValueError` when an async generator is finalized in another context; swallow it.
- An invalid tenant id (`ValueError` from `resolve_request_tenant`) falls back to the non-tenant layers.
- View I/O runs in `asyncio.to_thread`; views are cached per `(agent_id, tenant)` on the instance.

---

## Implementation Blueprint

### Steps (in order)
1. Create `glossary.py` from the block — *why*: `_enter_glossary` is complete so TASK-5797 can attach to it.
2. Add the lazy export — *why*: agents that do not use the glossary never import it.
3. Write the tests with a fake base class (no real LLM, no real Agent).

### `packages/ai-parrot/src/parrot/bots/mixins/glossary.py` (CREATE)
```python
"""GlossaryMixin — inject definitions of internal terms found in the question (FEAT-917)."""
from __future__ import annotations

import asyncio
from contextvars import ContextVar, Token
from pathlib import Path
from typing import Any, AsyncIterator, List, Optional, Union

from parrot.bots.prompts.segments import CacheableSegment
from parrot.knowledge.wiki.glossary.locations import layer_dirs
from parrot.knowledge.wiki.glossary.models import GlossaryBudget
from parrot.knowledge.wiki.glossary.view import GlossaryView
from parrot.utils.helpers import _current_ctx
from parrot.utils.tenancy import resolve_request_tenant

_glossary_block: ContextVar[Optional[str]] = ContextVar("parrot_glossary_block", default=None)


class GlossaryMixin:
    """Inject glossary definitions for terms found in the user's question."""

    glossary_enabled: bool = True
    glossary_fuzzy: bool = True
    glossary_tenant_based: bool = False
    glossary_budget: GlossaryBudget = GlossaryBudget()
    glossary_record_gaps: bool = True

    def _glossary_agents_dir(self) -> Optional[Path]:
        """``self._agents_dir`` or ``parrot.conf.AGENTS_DIR`` (same order as skills)."""
        raise NotImplementedError  # FILL IN: copy SkillRegistryMixin._resolve_agents_dir semantics

    def _glossary_tenant(self, tenant: Optional[str], ctx: Any) -> Optional[str]:
        """Resolved tenant when glossary_tenant_based, else None; an invalid id yields None."""
        if not self.glossary_tenant_based:
            return None
        default = getattr(self, "_tenant_id", None) or getattr(self, "tenant_id", None)
        try:
            return resolve_request_tenant(tenant, ctx if ctx is not None else _current_ctx.get(), default)
        except ValueError:
            self.logger.warning("glossary: invalid tenant %r ignored", tenant)
            return None

    def _glossary_view(self, tenant: Optional[str]) -> Optional[GlossaryView]:
        """Cached view for (agent name, tenant); None when AGENTS_DIR is unresolved."""
        raise NotImplementedError  # FILL IN: cache in self.__dict__["_glossary_views"]; layer_dirs(...);
        #   GlossaryView(layers, fuzzy=self.glossary_fuzzy); a ValueError from layer_dirs -> warning + None

    async def _enter_glossary(self, question: str, ctx: Any, tenant: Optional[str]) -> Optional[Token]:
        """Match, render and bind the block. Never raises; returns the reset token or None."""
        if not self.glossary_enabled or not question:
            return None
        try:
            resolved = self._glossary_tenant(tenant, ctx)
            view = self._glossary_view(resolved)
            if view is None:
                return None
            matches = await asyncio.to_thread(view.resolve, question)
            if not matches:
                return None
            block = view.render(matches, self.glossary_budget)
            return _glossary_block.set(block) if block else None
        except Exception:  # noqa: BLE001 — the glossary must never fail a request
            self.logger.warning("glossary injection skipped", exc_info=True)
            return None

    def _exit_glossary(self, token: Optional[Token]) -> None:
        if token is None:
            return
        try:
            _glossary_block.reset(token)
        except ValueError:  # finalized in another context (async generator closed elsewhere)
            _glossary_block.set(None)

    async def ask(self, question: str, *args: Any, **kwargs: Any) -> Any:
        token = await self._enter_glossary(question, kwargs.get("ctx"), kwargs.get("tenant"))
        try:
            return await super().ask(question, *args, **kwargs)  # type: ignore[misc]
        finally:
            self._exit_glossary(token)

    async def ask_stream(self, question: str, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        token = await self._enter_glossary(question, kwargs.get("ctx"), kwargs.get("tenant"))
        try:
            async for chunk in super().ask_stream(question, *args, **kwargs):  # type: ignore[misc]
                yield chunk
        finally:
            self._exit_glossary(token)

    async def invoke(self, question: str, *args: Any, **kwargs: Any) -> Any:
        token = await self._enter_glossary(question, kwargs.get("ctx"), kwargs.get("tenant"))
        try:
            return await super().invoke(question, *args, **kwargs)  # type: ignore[misc]
        finally:
            self._exit_glossary(token)

    async def create_system_prompt(self, *args: Any, **kwargs: Any) -> Union[str, List]:
        result = await super().create_system_prompt(*args, **kwargs)  # type: ignore[misc]
        block = _glossary_block.get()
        if not block:
            return result
        if isinstance(result, list):
            return [*result, CacheableSegment(text=f"\n\n{block}", cacheable=False)]
        return f"{result}\n\n{block}"
```
**Why this shape**: overrides and attribute names are fixed by spec §3 Module 10. The `matches = await
asyncio.to_thread(view.resolve, question)` line is the attachment point TASK-5797 uses — keep it verbatim.
Add Google-style docstrings to every method when you implement.

### `packages/ai-parrot/src/parrot/bots/mixins/__init__.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    "NarrativeMixin",' __init__.py)
# AFTER `    "NarrativeMixin",` (verified: __init__.py:29) — inside __all__
    "GlossaryMixin",

# occurrences: 1 (verified: grep -c '    "NarrativeMixin": (".narrative", "NarrativeMixin"),' __init__.py)
# AFTER that line (verified: __init__.py:40) — inside _LAZY_IMPORTS
    "GlossaryMixin": (".glossary", "GlossaryMixin"),
```
Also add one line for `GlossaryMixin` to the module docstring's list of mixins.

### FILL IN checklist
- [ ] `_glossary_agents_dir`, `_glossary_view`
- [ ] docstrings on every method
- [ ] tests below implemented

---

## Acceptance Criteria

- [ ] A question containing a glossary term reaches `create_system_prompt` with the block appended, on `ask`,
      `ask_stream` and `invoke`; the ContextVar is `None` after each call, including when the base raises.
- [ ] A list prompt gets a trailing `CacheableSegment(cacheable=False)`.
- [ ] No term, no planes, `glossary_enabled = False` or an unreadable bank → the prompt is unchanged; at most
      one warning is logged; the call succeeds.
- [ ] With `glossary_tenant_based = True`, the tenant layers shadow the agent and shared layers; another tenant's
      plane is never opened; an invalid tenant falls back to the non-tenant layers.
- [ ] Agent-layer terms shadow shared-layer terms of the same name.
- [ ] A `$name` inside a definition reaches the prompt unchanged.
- [ ] `from parrot.bots.mixins import GlossaryMixin` works; `import parrot.bots.mixins` does not import the glossary.
- [ ] `ruff check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_glossary_mixin.py -q`
- `pytest packages/ai-parrot/tests/unit/test_ask_tenant_binding.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/unit/bots/test_glossary_mixin.py
import logging

import pytest

from parrot.bots.mixins.glossary import GlossaryMixin, _glossary_block
from parrot.knowledge.wiki.glossary.bank import write_bank


def _bank(*entries):
    return {"schema_version": 1, "version": "1", "entries": list(entries)}


def _e(tid, name, aliases, layer, definition=None):
    return {"term_id": tid, "name": name, "definition": definition or f"{name} ({layer}).", "aliases": aliases,
            "case_sensitive": False, "status": "active", "replaced_by": None, "related": [], "layer": layer}


class FakeBase:
    name = "bot1"

    def __init__(self, agents_dir):
        self._agents_dir = agents_dir
        self.logger = logging.getLogger("fake")
        self.prompts = []

    async def create_system_prompt(self, *args, **kwargs):
        return "BASE"

    async def ask(self, question, **kwargs):
        self.prompts.append(await self.create_system_prompt())
        return self.prompts[-1]

    async def ask_stream(self, question, **kwargs):
        self.prompts.append(await self.create_system_prompt())
        yield self.prompts[-1]

    async def invoke(self, question, **kwargs):
        self.prompts.append(await self.create_system_prompt())
        return self.prompts[-1]


class Bot(GlossaryMixin, FakeBase):
    pass


@pytest.fixture
def agents(tmp_path):
    write_bank(tmp_path / "_glossary", _bank(_e("term:sabana", "Sábana", ["sabana"], "shared"),
                                             _e("term:kpi", "Price $name", ["kpi"], "shared", "Uses $name literally.")))
    write_bank(tmp_path / "bot1" / "glossary", _bank(_e("term:sabana", "Sábana", ["sabana"], "agent")))
    return tmp_path


async def test_mixin_injects_on_ask_stream_invoke(agents):
    bot = Bot(agents)
    assert "Sábana (agent)." in await bot.ask("send la sabana")
    assert [c async for c in bot.ask_stream("send la sabana")][0].endswith("</glossary>")
    assert "<glossary>" in await bot.invoke("la sabana")
    assert _glossary_block.get() is None
    assert await bot.ask("nothing here") == "BASE"


async def test_literal_definitions(agents):
    assert "Uses $name literally." in await Bot(agents).ask("the kpi")


async def test_mixin_failure_is_silent(agents, caplog):
    (agents / "_glossary" / "bank.json").write_text("garbage")
    (agents / "bot1" / "glossary" / "bank.json").write_text("garbage")
    assert await Bot(agents).ask("la sabana") == "BASE"


async def test_mixin_tenant_layers(agents):
    write_bank(agents / "bot1" / "tenants" / "acme" / "glossary",
               _bank(_e("term:sabana", "Sábana", ["sabana"], "agent_tenant")))
    bot = Bot(agents)
    bot.glossary_tenant_based = True
    assert "Sábana (agent_tenant)." in await bot.ask("la sabana", tenant="acme")
    assert "Sábana (agent)." in await bot.ask("la sabana", tenant="other")
    assert "Sábana (agent)." in await bot.ask("la sabana", tenant="../bad")
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm TASK-5779, TASK-5780, TASK-5782 and TASK-5784 are `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract; set this task `in-progress`; commit only the index.
4. Implement from the blueprint; complete every `# FILL IN:`.
5. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`) and `ruff check`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5796 wiki-glossary-terms verified`.
7. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder sonnet (native)
**Date**: 2026-12-01
**Notes**: Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: 134985 total. Merge-tier run: 28 passed. No corrections to this delivery; its finding about GlossaryView._refresh was fixed under TASK-5784 (6946392b2b). Tests use a fake base class, not a real BaseBot MRO.

**Deviations from spec**: adds a _bind_glossary helper that masks an enclosing call's block
