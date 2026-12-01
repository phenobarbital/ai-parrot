# TASK-5797: GlossaryToolkit (`define_term`), tool registration and gap recording in GlossaryMixin

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5796, TASK-5785
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 10 (second half). Two additions to the bot side:
1. `define_term` — an agent tool returning a term's full definition (the injected block carries only short
   definitions; the long body lives in the plane database).
2. Gap recording — jargon-looking tokens of the question that matched nothing are counted, in the background,
   in the first **existing** shared plane, so curators see what the glossary is missing.

---

## Scope

- Create `glossary/toolkit.py`: `GlossaryToolkit(AbstractToolkit)` with `define_term`.
- In `parrot/bots/mixins/glossary.py` (TASK-5796): `_glossary_request_view`, `_add_glossary_tools`,
  `_schedule_gap_recording`, `_record_glossary_gaps`; call registration and gap scheduling from `_enter_glossary`.
- Write `packages/ai-parrot/tests/unit/bots/test_glossary_toolkit.py`.

**NOT in scope**: the curation side of gaps (TASK-5785 / TASK-5792).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/toolkit.py` | CREATE | `GlossaryToolkit` |
| `packages/ai-parrot/src/parrot/bots/mixins/glossary.py` | MODIFY | Tool registration, gap recording |
| `packages/ai-parrot/tests/unit/bots/test_glossary_toolkit.py` | CREATE | Tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.tools import AbstractToolkit                                   # verified: parrot/tools/__init__.py:151
from parrot.utils.tenancy import current_request_tenant, resolve_request_tenant   # TASK-5779
from parrot.knowledge.wiki.glossary.gaps import jargon_candidates          # TASK-5785
from parrot.knowledge.wiki.glossary.service import GlossaryService         # TASK-5783 (+ record_gaps, TASK-5785)
from parrot.knowledge.wiki.glossary.view import GlossaryView               # TASK-5784
from parrot.knowledge.wiki.glossary.locations import DB_NAME, layer_dirs   # TASK-5782
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/toolkit.py
class AbstractToolkit(ServerManagedToolkit, ABC):        # line 225
    def __init__(self, **kwargs)                         # line 357
    def get_tools(self, permission_context=None, resolver=None) -> list[AbstractTool]   # line 522 — public methods
    # _generate_tools (line 575) skips names starting with "_" and the toolkit management methods
# packages/ai-parrot/src/parrot/tools/manager.py
    def register_tool(self, tool=None, name=None, description=None, input_schema=None, function=None) -> None  # line 857
# packages/ai-parrot/src/parrot/skills/mixin.py:795-822 — registration pattern to copy:
#   tool_manager = getattr(self, "tool_manager", None)
#   if tool_manager and hasattr(tool_manager, "register_tool"): result = tool_manager.register_tool(tool)

# glossary/view.py (TASK-5784): GlossaryView.lookup(ref) -> list[dict]; .layers -> [(layer, plane_dir)]; .bank
# glossary/matcher.py (TASK-5781): every match dict carries "span": (start, end)
# glossary/gaps.py (TASK-5785): jargon_candidates(text, consumed: Sequence[tuple[int, int]]) -> list[str]
# GlossaryService (TASK-5783/5785): from_dir(plane_dir, *, layer, read_only); get_term(ref); record_gaps(tokens) -> int

# parrot/bots/mixins/glossary.py (TASK-5796) — attachment point inside _enter_glossary:
#             matches = await asyncio.to_thread(view.resolve, question)
```

### Does NOT Exist
- ~~`GlossaryToolkit`, `define_term`~~ — created here.
- ~~Long term bodies in `bank.json`~~ — bodies are read from the owning plane with `GlossaryService.get_term`.
- ~~`GlossaryMatcher.consumed_spans()` as a safe source of spans here~~ — the view's matcher is shared across
  concurrent requests; read spans from the match dicts (`m["span"]`).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/toolkit.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/bots/mixins/glossary.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/bots/test_glossary_toolkit.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit",
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit.get_tools",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.register_tool"
  ]
}
```

---

## Implementation Notes

### Decided behaviour
- `define_term(term)`: `entries = view.lookup(term)` (in a thread); for each entry, open its plane read-only
  (`dict(view.layers)[entry["layer"]]`, only when `glossary.db` exists there) and read the body with `get_term`.
  Output per sense: `<name> (<term_id>)`, `Aliases: …`, `Meaning: <definition>`, the body when present,
  `Related: <names>`; senses separated by a blank line. No match → `Unknown term: <term>`. Never raises.
- The view provider resolves the tenant **at tool-call time** from `current_request_tenant()` (BaseBot has bound
  it by then) via `resolve_request_tenant(None, None, default)` when `glossary_tenant_based`; invalid → None.
- `_add_glossary_tools()` registers the toolkit's tools once per instance (flag in `self.__dict__`), and only when
  the request view's bank has at least one entry.
- Gap recording, when `glossary_record_gaps`: `candidates = jargon_candidates(question, [tuple(m["span"]) for m in
  matches])` — also when there are **no** matches (then `consumed = []`). Target plane = first of
  `shared_tenant` (only with a resolved tenant) and `shared` whose directory holds `glossary.db`; none → skip
  (no plane is ever created). Recording runs as a background task (`asyncio.create_task`) kept in
  `self.__dict__["_glossary_gap_tasks"]` (a set, discarded on completion) so it is not garbage-collected; any
  failure is logged at debug level.

### Restructuring `_enter_glossary`
TASK-5796 returns early with `if not matches: return None`. Move that early return **below** the new gap block so
unmatched questions still feed the gap queue; keep the `matches = await asyncio.to_thread(view.resolve, question)`
line itself unchanged.

---

## Implementation Blueprint

### Steps (in order)
1. Create `glossary/toolkit.py` — *why*: the long body is only reachable through the plane.
2. Add the four mixin helpers and wire them after the `view.resolve` line — *why*: registration and gap
   recording must never delay or fail the request.
3. Write the tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/toolkit.py` (CREATE)
```python
"""GlossaryToolkit — the define_term agent tool (FEAT-917)."""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Optional

from parrot.knowledge.wiki.glossary.locations import DB_NAME
from parrot.knowledge.wiki.glossary.service import GlossaryService
from parrot.knowledge.wiki.glossary.view import GlossaryView
from parrot.tools import AbstractToolkit

logger = logging.getLogger(__name__)


class GlossaryToolkit(AbstractToolkit):
    """Expose the deployment glossary to the agent."""

    def __init__(self, view_provider: Callable[[], Optional[GlossaryView]], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._view_provider = view_provider

    async def define_term(self, term: str) -> str:
        """Return the full definition of an internal term: meaning, aliases, long explanation and
        related terms. Use it when a term in the conversation is unfamiliar or ambiguous."""
        # FILL IN: Decided behaviour; never raise (log and return "Unknown term: …" on failure)
        raise NotImplementedError
```

### `packages/ai-parrot/src/parrot/bots/mixins/glossary.py` (MODIFY)
```python
# New imports:
#   from parrot.knowledge.wiki.glossary.gaps import jargon_candidates
#   from parrot.knowledge.wiki.glossary.locations import DB_NAME
#   from parrot.knowledge.wiki.glossary.service import GlossaryService
#   from parrot.knowledge.wiki.glossary.toolkit import GlossaryToolkit
#   from parrot.utils.tenancy import current_request_tenant

# Anchor (occurrences: 1 after TASK-5796 — verify with grep -c):
#             matches = await asyncio.to_thread(view.resolve, question)
# AFTER it insert (and move TASK-5796's `if not matches: return None` below this block):
            if view.bank.get("entries"):
                self._add_glossary_tools()
            if self.glossary_record_gaps:
                consumed = [tuple(m["span"]) for m in matches]
                candidates = jargon_candidates(question, consumed)
                if candidates:
                    self._schedule_gap_recording(resolved, candidates)

# New methods on GlossaryMixin:
    def _glossary_request_view(self) -> Optional[GlossaryView]:
        """View for the tenant bound by BaseBot at tool-call time."""
        raise NotImplementedError  # FILL IN: Decided behaviour (tool-call tenant)

    def _add_glossary_tools(self) -> None:
        """Register GlossaryToolkit tools once per instance."""
        raise NotImplementedError  # FILL IN: copy the skills registration pattern

    def _schedule_gap_recording(self, tenant: Optional[str], tokens: list[str]) -> None:
        """Start a background gap-recording task into the first existing shared plane."""
        raise NotImplementedError  # FILL IN: target selection + create_task + task set

    async def _record_glossary_gaps(self, plane_dir: Path, tokens: list[str]) -> None:
        raise NotImplementedError  # FILL IN: GlossaryService.from_dir(plane_dir, layer=..., read_only=False).record_gaps
```

### FILL IN checklist
- [ ] `GlossaryToolkit.define_term`
- [ ] four mixin helpers + `_enter_glossary` restructuring
- [ ] tests below implemented

---

## Acceptance Criteria

- [ ] `define_term` returns the long body of a term resolved by id, name or alias, from the plane that owns the
      winning entry; unknown → `Unknown term: …`.
- [ ] `define_term` is registered once per bot instance, only after a request whose view has entries.
- [ ] A request with an unmatched acronym produces one gap row in the shared plane when that plane exists; with
      no shared `glossary.db`, nothing is recorded and no directory is created.
- [ ] Gap recording never delays the response and never raises into the call.
- [ ] `ruff check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_glossary_toolkit.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/unit/bots/test_glossary_toolkit.py
import asyncio
import logging

import pytest

from parrot.bots.mixins.glossary import GlossaryMixin
from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.service import GlossaryService
from parrot.knowledge.wiki.glossary.toolkit import GlossaryToolkit
from parrot.knowledge.wiki.glossary.view import GlossaryView


class _ToolManager:
    def __init__(self):
        self.tools = []

    def register_tool(self, tool):
        self.tools.append(tool)


class FakeBase:
    name = "bot1"

    def __init__(self, agents_dir):
        self._agents_dir = agents_dir
        self.logger = logging.getLogger("fake")
        self.tool_manager = _ToolManager()

    async def create_system_prompt(self, *args, **kwargs):
        return "BASE"

    async def ask(self, question, **kwargs):
        return await self.create_system_prompt()


class Bot(GlossaryMixin, FakeBase):
    pass


@pytest.fixture
async def shared(tmp_path):
    svc = GlossaryService.from_dir(tmp_path / "_glossary", layer="shared", read_only=False)
    await svc.add_term(GlossaryTerm(name="Sábana", definition="Weekly report.", body="Consolidated by store."))
    return tmp_path, svc


async def test_define_term_reads_body(shared):
    agents, svc = shared
    view = GlossaryView([("shared", svc.plane_dir)], refresh_seconds=0)
    out = await GlossaryToolkit(lambda: view).define_term("sabana")
    assert "Consolidated by store." in out
    assert (await GlossaryToolkit(lambda: view).define_term("nope")).startswith("Unknown term")


async def test_tool_registered_once_and_gap_recorded(shared):
    agents, svc = shared
    bot = Bot(agents)
    await bot.ask("send la sabana to TROC")
    await bot.ask("la sabana again")
    assert [t.name for t in bot.tool_manager.tools].count("define_term") == 1
    await asyncio.gather(*bot.__dict__.get("_glossary_gap_tasks", set()))
    assert [g.token for g in await svc.list_gaps()] == ["TROC"]


async def test_no_shared_plane_no_gap(tmp_path):
    bot = Bot(tmp_path)
    await bot.ask("ask TROC")
    assert not (tmp_path / "_glossary").exists()
```
`GlossaryToolkit` sets no `tool_prefix` (default `None`, `parrot/tools/toolkit.py:276`), so the tool is named
exactly `define_term`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm TASK-5796 and TASK-5785 are `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract (the attachment-point anchor must have exactly one occurrence); set this task
   `in-progress`; commit only the index.
4. Implement from the blueprint; complete every `# FILL IN:`.
5. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`) and `ruff check`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5797 wiki-glossary-terms verified`.
7. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder gpt-5.6-luna
**Date**: 2026-12-01
**Notes**: Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 430s · Tokens: n/a. Review fix 3e90d3b833: define_term works on CLI-curated planes; tool registers in an empty ToolManager. 33 tests pass. Feedback: truthiness-check-on-sized-object, test-fixture-diverges-from-real-shape.

**Deviations from spec**: GlossaryView stamps each entry with its own layer; _add_glossary_tools is synchronous (spec sketches it async)
