# TASK-7049: Regression inventory of handlers that run agents or tools

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:0628768e8967`

---

## Context

Ledger `issue:0628768e8967` (major vulnerability, FEAT-1089 review): routes that run agents or
tools, or replace them, without a Navigator policy (PBAC) decision.

**The routes the issue names are fixed on dev** by commit `f57fef3483`
("fix(navigator-auth-1): protect analyst creation, knowledge, web resumes and surfaces"):

| Route named by the issue | Gate on dev (`24c1eed180`) | Test added by `f57fef3483` |
|---|---|---|
| `GET agents/knowledge/{id}/ask` | `AgentKnowledgeHandler._get_agent` → `authorize_protected_action(action="agent:chat")`, `ToolGate`, `protected_dispatch` (`handlers/knowledge.py:79-87`, `:127`) | `test_knowledge_handler.py::test_denial_precedes_agent_resolution`, `::test_knowledge_stops_after_swallowed_tool_denial` |
| `POST agents/analyst` | `authorize_protected_action(action="agent:configure")` before construction, `register_instance(replace=False)` (`handlers/agents/data.py:40-61`) | `test_navigator_side_routes.py::test_analyst_registration` |
| deep-link web resume | `authorize_protected_action(action="agent:chat")`, caller compared with the token's user and tenant, `ToolGate` + `protected_dispatch` (`handlers/deeplink.py:196-214`) | `test_navigator_side_routes.py::test_web_resume_binding` |
| `ui_surfaces` create / refresh | `_surface_gate` → `authorize_protected_action`, `protected_dispatch` (`handlers/ui_surfaces.py:549-556`, `:587`, `:725`) | `test_ui_surfaces_handler.py::test_surface_policy_before_execution` |
| A2UI surfaces / capabilities GET | `_check_pbac_agent_access(action="agent:chat")` at the top of `A2UIHandler.get` (`handlers/a2ui.py:245-249`) | `test_a2ui_surfaces_route.py::test_protected_get_denied_before_lookup` |
| A2UI event stream | re-authorized while open (`handlers/a2ui.py:354`) | `test_a2ui_handler.py::test_stream_revocation_keeps_envelope_pending` |

**What remains** is the issue's "not audited individually" list. Audited now by reading each
handler: ten handler modules call `.ask(`, `ask_stream(`, `run_flow(` and similar and reference
none of the Navigator gates (`authorize_protected_action`, `filter_protected_resources`,
`ToolGate`, `protected_dispatch`, `_check_pbac_agent_access`):
`agent_voice.py`, `agents/abstract.py`, `crew/execution_handler.py`, `flows/checkpoints.py`,
`llm.py`, `openai_compat.py`, `prompt.py`, `studio/meta_agent.py`, `studio/testing/_ask.py`,
`testing_handler.py`. Several are protected another way (`agent.session(request=...)` evaluates
`agent:chat`; `AgentVoiceTalk` inherits `AgentTalk`), and gating the rest needs decisions this
feature cannot take (which action and resource a crew run, a flow resume, a raw LLM call or a
studio test maps to). They are reported for a follow-up issue, not fixed here.

This task adds the regression test that keeps the fixed state from eroding: the gated set cannot
lose its gate, and the ungated set cannot grow without someone editing the test.

Implements spec §3 Module 20.

---

## Scope

**Ladder**: R7 · reuses nothing in `tests/` (Does NOT Exist: a route/handler authorization inventory test — query: `grep -rln "route_inventory\|protected_route\|GATED_HANDLERS" packages/ai-parrot-server/tests`) · est. 0 non-test LOC

- Create `packages/ai-parrot-server/tests/handlers/test_protected_route_inventory.py`.

**NOT in scope**:
- Any change under `packages/ai-parrot-server/src/`. This task adds a test only.
- Gating the ten modules of the known-ungated list (needs a follow-up issue and owner decisions).
- Route-level (URL) enumeration: the inventory is by handler module, which is what can be checked
  without starting an application.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/tests/handlers/test_protected_route_inventory.py` | CREATE | Inventory regression test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.handlers import navigator_access  # verified: packages/ai-parrot-server/src/parrot/handlers/navigator_access.py exists; `from parrot.handlers import session_mcp` is used the same way at packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py:35
from parrot.handlers.knowledge import AgentKnowledgeHandler  # verified: packages/ai-parrot-server/src/parrot/handlers/knowledge.py:54
from parrot.handlers.agents.data import DataAnalystHandler  # verified: packages/ai-parrot-server/src/parrot/handlers/agents/data.py:15
from parrot.handlers.deeplink import DeepLinkResumeHandler  # verified: packages/ai-parrot-server/src/parrot/handlers/deeplink.py:86
from parrot.handlers.ui_surfaces import UISurfacesHandler  # verified: packages/ai-parrot-server/src/parrot/handlers/ui_surfaces.py:341
from parrot.handlers.a2ui import A2UIHandler  # verified: packages/ai-parrot-server/src/parrot/handlers/a2ui.py:80
```

### Existing Signatures to Use
```python
# packages/ai-parrot-server/src/parrot/handlers/  — NO __init__.py (PEP 420 namespace directory)
# packages/ai-parrot-server/src/parrot/handlers/navigator_access.py
async def authorize_protected_action(request: web.Request, *, action: str, resource_name: str) -> PermissionContext:  # line 444
async def filter_protected_resources(...)  # line 475
class ToolGate:  # line 509

# Entry points that must keep a gate (method → gate it references today):
# knowledge.py:73    AgentKnowledgeHandler._get_agent      → authorize_protected_action
# agents/data.py:18  DataAnalystHandler.post               → authorize_protected_action
# deeplink.py:189    DeepLinkResumeHandler.resume          → authorize_protected_action
# ui_surfaces.py:549 UISurfacesHandler._surface_gate       → authorize_protected_action
# a2ui.py:237        A2UIHandler.get                       → _check_pbac_agent_access
```

Inventory computed on dev `24c1eed180` with the two regular expressions of the blueprint, over
every `*.py` under `packages/ai-parrot-server/src/parrot/handlers/`:

- runs agents/tools **and** references a gate (6): `a2ui.py`, `agent.py`, `agents/data.py`,
  `chat.py`, `knowledge.py`, `stream.py`
- runs agents/tools and references **no** gate (10): `agent_voice.py`, `agents/abstract.py`,
  `crew/execution_handler.py`, `flows/checkpoints.py`, `llm.py`, `openai_compat.py`, `prompt.py`,
  `studio/meta_agent.py`, `studio/testing/_ask.py`, `testing_handler.py`
- gate without a direct run call (checked by name): `ui_surfaces.py`, `deeplink.py`,
  `mcp_helper.py`, `infographic.py`

### Does NOT Exist
- ~~`parrot.handlers.__file__`~~ — `parrot.handlers` is a namespace directory without `__init__.py`; locate it through `navigator_access.__file__`
- ~~a registry of protected routes~~ (`PROTECTED_ROUTES`, `route_inventory`) — nothing of the kind exists in `src/`; the test owns the lists
- ~~`@requires_pbac` decorator~~ — gates are calls, not decorators

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/tests/handlers/test_protected_route_inventory.py", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- The test reads source text; it starts no application and needs no fixture.
- Keep the two regular expressions exactly as written: the pinned lists were computed with them.
- If a list differs when you first run the test, the tree moved since this task was written:
  re-read the module in question, and only then correct the list — a module goes to `GATED` only
  if its route really takes a Navigator decision, and to `KNOWN_UNGATED` with a one-line reason
  otherwise. Report every such change in the Completion Note.

### References in Codebase
- `packages/ai-parrot-server/tests/handlers/test_navigator_side_routes.py` — behavioural tests of the gated routes (this file complements them; it does not replace them)

---

## Implementation Blueprint

### Steps (in order)
1. Create the test file from the block below — *why*: it is the whole deliverable.
2. Run the Validation Command and `ruff check` on the file.

### `packages/ai-parrot-server/tests/handlers/test_protected_route_inventory.py` (CREATE)
```python
"""FEAT-1106: inventory of HTTP handler modules that run agents or tools (issue:0628768e8967).

A module in ``GATED`` must keep referencing a Navigator gate. ``KNOWN_UNGATED`` is the audited
remainder: it may shrink (move the module to ``GATED`` when its route is gated) but a module that
is in neither list fails the test, so a new handler cannot run an agent without a decision here.
"""
from __future__ import annotations

import inspect
import re
from pathlib import Path

import pytest

from parrot.handlers import navigator_access
from parrot.handlers.a2ui import A2UIHandler
from parrot.handlers.agents.data import DataAnalystHandler
from parrot.handlers.deeplink import DeepLinkResumeHandler
from parrot.handlers.knowledge import AgentKnowledgeHandler
from parrot.handlers.ui_surfaces import UISurfacesHandler

HANDLERS = Path(navigator_access.__file__).parent

RUNS = re.compile(
    r"\.ask\(|ask_stream\(|execute_tool\(|run_flow\(|run_sequential\(|run_parallel\(|run_loop\("
    r"|\.invoke\(|\.resume\(|register_instance\(|\.conversation\("
)
GATE = re.compile(
    r"authorize_protected_action|filter_protected_resources|ToolGate|protected_dispatch|_check_pbac_agent_access"
)

GATED = {"a2ui.py", "agent.py", "agents/data.py", "chat.py", "knowledge.py", "stream.py"}

# module -> why it has no Navigator gate of its own today (audited 2027-01-01, follow-up pending)
KNOWN_UNGATED = {
    "agent_voice.py": "subclass of AgentTalk; inherits its gates",
    "agents/abstract.py": "legacy AgentHandler; authentication only",
    "crew/execution_handler.py": "crew runs; no crew action defined",
    "flows/checkpoints.py": "flow resume; no flow action defined",
    "llm.py": "raw LLM client; no agent resource",
    "openai_compat.py": "own API-key authentication",
    "prompt.py": "uses bot.session(request=...) only",
    "studio/meta_agent.py": "uses agent.session(request=...) only",
    "studio/testing/_ask.py": "uses bot.session(request=...) only",
    "testing_handler.py": "uses agent.session(authorized_identity=...) only",
}

# Modules that gate without calling an agent directly.
GATE_ONLY = {"ui_surfaces.py", "deeplink.py", "mcp_helper.py", "infographic.py"}


def _running_modules() -> dict[str, bool]:
    """Map each handler module that runs agents or tools to whether it references a gate."""
    found = {}
    for path in sorted(HANDLERS.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if RUNS.search(text):
            found[path.relative_to(HANDLERS).as_posix()] = bool(GATE.search(text))
    return found


def test_gated_modules_keep_their_gate() -> None:
    """No module that takes a Navigator decision today may lose it."""
    found = _running_modules()
    assert {name for name, gated in found.items() if gated} >= GATED
    for name in GATE_ONLY:
        assert GATE.search((HANDLERS / name).read_text(encoding="utf-8")), name


def test_ungated_modules_are_exactly_the_audited_ones() -> None:
    """A new module that runs an agent without a gate must be audited and listed."""
    found = _running_modules()
    assert {name for name, gated in found.items() if not gated} == set(KNOWN_UNGATED)
    assert not set(KNOWN_UNGATED) & GATED


@pytest.mark.parametrize(
    "entry_point",
    [
        AgentKnowledgeHandler._get_agent,
        DataAnalystHandler.post,
        DeepLinkResumeHandler.resume,
        UISurfacesHandler._surface_gate,
        A2UIHandler.get,
    ],
    ids=lambda fn: fn.__qualname__,
)
def test_named_entry_points_take_a_decision(entry_point) -> None:
    """The routes issue:0628768e8967 names decide before they run anything."""
    assert GATE.search(inspect.getsource(inspect.unwrap(entry_point)))
```
**Why this shape**: module-level text scanning needs no running app and cannot be fooled by a
handler that is never mounted in tests; the per-method check pins the five entry points the issue
names. The reasons in `KNOWN_UNGATED` are documentation for the follow-up, not assertions.

### FILL IN checklist
- [ ] none — the file is complete; only correct a list if the first run shows the tree moved (see Key Constraints)

---

## Acceptance Criteria

Covers: AC31

- [ ] The new test file passes on the feature branch
- [ ] Removing `authorize_protected_action` from any `GATED` module, or adding a handler module that calls `.ask(` without a gate, makes it fail (reason about it; do not commit such a change)
- [ ] `ruff check` is clean on the file
- [ ] The Completion Note lists the ten `KNOWN_UNGATED` modules as the remainder of `issue:0628768e8967` that needs a follow-up issue

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_protected_route_inventory.py -q`

---

## Test Specification

The file above is the specification. Seven collected tests are expected (two inventory tests and
five parametrized entry points).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug handlers-agent-fixes-5 --feature-id FEAT-1106`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** — confirm every import above before writing code;
   if anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/handlers-agent-fixes-5.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — write the Implementation Blueprint block to its path
7. **Verify** all acceptance criteria are met — run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`
8. **Commit the code** — stage only the file this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7049 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered. Name the ten
ungated modules left for a follow-up issue, and any list you had to correct.

**Deviations from spec**: none | describe if any
