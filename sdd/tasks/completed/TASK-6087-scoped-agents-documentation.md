# TASK-6087: Documentation — agenttalk-scoped-agents page, handlers-and-manager update

**Feature**: FEAT-969 — AgentTalk scoped agent instances (no cross-user lock)
**Spec**: `sdd/specs/agenttalk-scoped-agent-instances.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6085, TASK-6086
**Assigned-to**: unassigned

---

## Context

Spec §10 (`docs.policy: required`) and Module 6. Documents what TASK-6083..6086 built.

---

## Scope

**Ladder**: M6 R7 · `wiki/server/handlers-and-manager.md` exists · prose only

- Create `wiki/server/agenttalk-scoped-agents.md` from `sdd/templates/techwiki-page.md`: what a scope is
  (`tenant, agent, user, session`), when a request uses the shared path, the three settings and defaults,
  the first-request cost (one `configure()` per scope), the 429/503 responses, how an agent opts out
  (`scoped_instances = False`) or supplies its own `clone_for_user`.
- Update `wiki/server/handlers-and-manager.md`: `BotManager` scoped lifecycle (lease, sweep, reload, shutdown).
- Create a documentation contract test (repo precedent: TASK-5961/5996 — the techwiki check is not a registered runner).

**NOT in scope**: code changes.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/server/agenttalk-scoped-agents.md` | CREATE | New page |
| `wiki/server/handlers-and-manager.md` | MODIFY | Scoped lifecycle section |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_scoped_docs.py` | CREATE | Documentation contract test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.manager.scoped import ScopedBotCache   # TASK-6084 (api module of spec §10)
```

### Existing Signatures to Use
```markdown
wiki/server/handlers-and-manager.md — sections (verified at 2281a5cb2f):
  :32 `## Public API` · :57 `## Configuration & Parameters` · :143 `### How a handler resolves and calls a bot`
  :166 `### Tenant and session handling` · :173 `## Gotchas` · :185 `## Related`
```

### Does NOT Exist
- ~~`wiki/server/agenttalk-scoped-agents.md`~~ — this task creates it
- ~~`BotManager.get_scoped_bot`~~ — never document it

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/server/agenttalk-scoped-agents.md", "action": "CREATE"},
    {"path": "wiki/server/handlers-and-manager.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_scoped_docs.py", "action": "CREATE"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Read the merged code of TASK-6083..6086 and their Completion Notes — *why*: document what shipped.
2. Write the page; add a `### Scoped AgentTalk instances (FEAT-969)` subsection after `### Tenant and session handling`
   and a `## Related` link in `handlers-and-manager.md`.
3. Write the contract test; run it and the techwiki check.

### `wiki/server/agenttalk-scoped-agents.md` (CREATE)
```markdown
---
title: "AgentTalk scoped agent instances"
summary: "One agent instance per (tenant, agent, user, session) on AgentTalk, so long turns never block other users."
---

# AgentTalk scoped agent instances

## Purpose
<!-- FILL IN -->

## Public API
- [`ScopedBotCache`](ref:parrot.manager.scoped.ScopedBotCache) — lease bookkeeping
- [`BotScope`](ref:parrot.manager.scoped.BotScope) — scope identity

## Configuration & Parameters
<!-- FILL IN: AGENT_TALK_SCOPED_AGENTS (True), AGENT_TALK_SCOPED_IDLE_TTL (1800 s), AGENT_TALK_SCOPED_MAX_PER_USER (8);
     AbstractBot.scoped_instances; UserContext.tenant -->

## Usage Examples
<!-- FILL IN: opting out a heavy class; a clone_for_user override -->

## Gotchas
<!-- FILL IN: first-request configure() cost; registry builds serialized per agent; same-scope requests still
     serialized; 429 Retry-After / 503 never falls back to the shared bot; tenant is server-resolved only -->

## Related
- [Server layer: BotManager and handlers](handlers-and-manager.md)
```

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_scoped_docs.py` (CREATE)
```python
"""FEAT-969 documentation contract: the §10 pages exist and name the shipped symbols."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]  # FILL IN: confirm depth reaches the repo root (wiki/ lives there)


def test_scoped_agents_page():
    text = (ROOT / "wiki/server/agenttalk-scoped-agents.md").read_text()
    for token in ("AGENT_TALK_SCOPED_AGENTS", "AGENT_TALK_SCOPED_IDLE_TTL", "AGENT_TALK_SCOPED_MAX_PER_USER",
                  "scoped_instances", "clone_for_user", "429", "503"):
        assert token in text


def test_handlers_and_manager_mentions_scoped_lifecycle():
    text = (ROOT / "wiki/server/handlers-and-manager.md").read_text()
    for token in ("lease_scoped_bot", "release_scoped_bot", "reload_agent"):
        assert token in text
```

### FILL IN checklist
- [ ] every `<!-- FILL IN -->` section consistent with shipped code
- [ ] repo-root depth in the test

---

## Acceptance Criteria

- [ ] Both pages exist; the contract test passes; `parrot sdd techwiki check` passes

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_agenttalk_scoped_docs.py -q`

The techwiki check is not a registered test runner; run it by hand as well:
`parrot sdd techwiki check --spec sdd/specs/agenttalk-scoped-agent-instances.spec.md --root .`

---

## Test Specification

`test_agenttalk_scoped_docs.py` (above) plus the manual techwiki check.

---

## Agent Instructions

1. Worktree: `parrot sdd worktree ensure --slug agenttalk-scoped-agent-instances --feature-id FEAT-969`.
2. Dependencies must be `done`.
3. Write, validate, commit only listed files.
4. `parrot sdd task close TASK-6087 agenttalk-scoped-agent-instances verified`; fill the Completion Note.

---

## Completion Note

Created `wiki/server/agenttalk-scoped-agents.md`, added the scoped lifecycle subsection and Related link to `handlers-and-manager.md`, and the contract test (2 pass). `parrot sdd techwiki check` → `Docs: required — ok`. No deviations.
