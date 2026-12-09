# TASK-6302: Documentation — ontology-agent and ontologic-RAG pages, test script

**Feature**: FEAT-1003 — Ontology agent and IntentRouterMixin fixes
**Spec**: `sdd/specs/ontology-intent-router-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6296, TASK-6297, TASK-6298, TASK-6299, TASK-6300, TASK-6301
**Assigned-to**: unassigned

---

## Context

The spec's docs policy is `required` (§10). KI-7: the wiki describes the broken path — its labor
example "Muéstrame mis contratos de 2026." selects no operation, and its `ask()` example could not reach
the ontology. This task implements spec §3 Module 8 (goal G5, AC18): update the two wiki pages to the
fixed behaviour, mark KI-1–KI-7 resolved in `TEST_SCRIPT.md`, drop the runner's known-issue tags, and
record the manual live check.

---

## Scope

**Ladder**: R6 · reuses `wiki/bots/agents/ontology-agent.md:134`, `:297-298`; `wiki/architecture/09-ontologic-rag.md:293`; `examples/ontology_agent/TEST_SCRIPT.md:144-173` · prose, no code LOC

- `wiki/bots/agents/ontology-agent.md`: `ask()` binds the identity before routing; AgentTalk supplies the
  server-resolved identity (`permission_context_for`), never the request body; the prompt comes from the
  `rag` preset with the governed-outcome rules; the labor example becomes "Muéstrame los contratos del
  empleado E001 vigentes en 2026."; the HR example uses `Ana Demo` (TASK-6299 renamed E001); the
  selection carries `decision` and today's date.
- `wiki/architecture/09-ontologic-rag.md` §9.5: the router intercepts `ask()`/`ask_stream()` through
  `_resolve_routed_context` (after the input guardrail, identity bound; HITL → direct reply without an LLM
  call), while `conversation()` keeps its override and `invoke()` never routes. Fix the stale
  `intent_router.py:118` reference (the class is at line 130).
- Both pages: a Public API entry linking `RoutedContext` → `ref:parrot.registry.capabilities.models` and
  `IntentRouterMixin` → `ref:parrot.bots.mixins.intent_router` (spec `docs.api_modules`).
- `examples/ontology_agent/TEST_SCRIPT.md`: §4 entry-point table shows the fixed state; §5 marks KI-1–KI-7
  resolved with the task that fixed each; the "no information" paragraph describes the old behaviour as history.
- `examples/ontology_agent/run_test_script.py`: remove the six `known_issue=` tags (lines 119, 183, 191,
  199, 208, 217) and drop the "(KI-3)"/"(KI-4)" labels from the `--ask` summary (lines 461-462). Keep
  the `known_issue` field and the KNOWN/FIXED? verdicts (the mechanism stays for future issues).
- Run the live check and record it in the Completion Note.

**NOT in scope**:
- Any source or test change — every behaviour is already in place (TASK-6296–6301).
- New wiki pages, or editing pages not listed in spec §10.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/bots/agents/ontology-agent.md` | MODIFY | identity, prompt preset, AgentTalk identity, examples |
| `wiki/architecture/09-ontologic-rag.md` | MODIFY | §9.5: router on `ask()`/`ask_stream()` via the hook |
| `examples/ontology_agent/TEST_SCRIPT.md` | MODIFY | §4 table, §5 known issues resolved |
| `examples/ontology_agent/run_test_script.py` | MODIFY | known-issue tags removed (tracked on `dev` since `21c7341b19`) |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `dev` @ `21c7341b19` on 2026-12-09.

### Verified Imports
```python
# none — documentation task. Symbols the pages must name correctly:
# parrot.registry.capabilities.models.RoutedContext        (created by TASK-6296)
# parrot.bots.abstract.AbstractBot._resolve_routed_context (TASK-6296; protected — name it in prose, link the class)
# parrot.bots.mixins.intent_router.IntentRouterMixin       (intent_router.py:130; override from TASK-6300)
# parrot.handlers.caller_context.permission_context_for    (ai-parrot-server, caller_context.py:29; used by AgentTalk, TASK-6297)
```

### Existing Signatures to Use
```text
wiki/bots/agents/ontology-agent.md
  134: "tenant mismatch as `state="denied"`. The public `ask()` receives the same object via"
  297: | HR | “¿Qué departamento tiene Alex Demo, E001?” | ...
  298: | Labor | “Muéstrame mis contratos de 2026.” for `E001` | ...
  62:  - [API](ref:parrot_tools.demo_workforce) — existing ref: link style to copy
wiki/architecture/09-ontologic-rag.md
  291: "## 9.5 Intent Router — pre-RAG strategy selection"
  293: "`IntentRouterMixin` (`intent_router.py:118`) intercepts"
examples/ontology_agent/TEST_SCRIPT.md
  144: "## 4. The public entry points"   (table 149-153, paragraph 155-158)
  160: "## 5. Known issues"              (KI-1..KI-7 rows 164-170)
examples/ontology_agent/run_test_script.py
  known_issue= at 119 (KI-1), 183, 191, 199, 208, 217 (KI-2); summary log 461-462 mentions KI-3 / KI-4
```

### Does NOT Exist
- ~~`IntentRouterMixin.ask()` / `.ask_stream()`~~ — never document them; routing reaches `ask()` through the hook.
- ~~`requires_caller_identity`~~ — no opt-in flag; AgentTalk passes identity to every bot.
- ~~routing inside `invoke()` or the legacy chat handler~~ — deferred by the spec; say so if mentioned.
- ~~a `governed` prompt preset~~ — the agent uses `rag`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/bots/agents/ontology-agent.md", "action": "MODIFY"},
    {"path": "wiki/architecture/09-ontologic-rag.md", "action": "MODIFY"},
    {"path": "examples/ontology_agent/TEST_SCRIPT.md", "action": "MODIFY"},
    {"path": "examples/ontology_agent/run_test_script.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Follow `sdd/templates/techwiki-page.md`: keep each page's frontmatter (`title`, `summary`); `ref:` targets
  are defining modules, class names only in link labels.
- Describe what the code does now; read the merged code before writing, never the task files.
- Repository files outside `wiki/` are linked by commit-pinned GitHub URL, not a relative path.
- Live check (spec §4, last AC): `python examples/ontology_agent/run_test_script.py` → 27/27, and
  `--ask --case F2 H1 L3 X6` → `router_called=True`, `context_injected=True` for the `ok` cases. It needs a
  Google key and network. If the environment cannot run it, write "not run — <reason>" in the Completion
  Note so the host runs it before `/sdd-done`; never report a result you did not observe.

---

## Implementation Blueprint

### Steps (in order)
1. Read the merged diff of TASK-6296–6301 — *why*: the pages must match the implemented behaviour.
2. Edit `ontology-agent.md` — *why*: KI-7 and the identity path (G3, G5).
3. Edit `09-ontologic-rag.md` §9.5 — *why*: the router no longer intercepts only `conversation()`.
4. Edit `TEST_SCRIPT.md` §4/§5 and the runner tags — *why*: AC18 "KI-1–KI-7 resolved".
5. Run `parrot sdd techwiki check`, then the live check — *why*: AC18 and the manual AC.

### `wiki/bots/agents/ontology-agent.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c 'The public `ask()` receives the same object via' wiki/bots/agents/ontology-agent.md) -->
<!-- REPLACE the sentence starting at line 134 ("The public `ask()` receives the same object via
     `permission_context=` and binds it per task.") with: -->
The public `ask()` / `ask_stream()` receive the same object via `permission_context=` and bind it before
intent routing runs, so the router — and `ontology_process()` — see the caller. Over HTTP, AgentTalk builds
it from the authenticated session with `permission_context_for()`; a `permission_context` sent in the
request body is dropped.
<!-- FILL IN: a short "Prompt" paragraph (rag preset, name/role/goal/capabilities, governed-outcome rules in
     <rag_policy>, routed result in <knowledge_context>) and the selection's `decision` field + today's date
     — bounded by AC18, spec §2 -->
<!-- occurrences: 1 each — line 297 "Alex Demo, E001" → "Ana Demo, E001";
     line 298 "Muéstrame mis contratos de 2026." → "Muéstrame los contratos del empleado E001 vigentes en 2026." -->
```

### `wiki/architecture/09-ontologic-rag.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c '`IntentRouterMixin` (`intent_router.py:118`) intercepts' wiki/architecture/09-ontologic-rag.md) -->
<!-- FILL IN: rewrite the §9.5 opening sentence: IntentRouterMixin (intent_router.py:130) routes ask()/ask_stream()
     through AbstractBot._resolve_routed_context — after the input guardrail, with identity bound, once per turn;
     a HITL decision returns the clarifying question without an LLM call; routed context replaces vector retrieval;
     conversation() keeps its own override; invoke() never routes — bounded by AC18 -->
```

### `examples/ontology_agent/TEST_SCRIPT.md` and `run_test_script.py` (MODIFY)
```text
TEST_SCRIPT.md §4: table rows → `conversation()` yes/yes, `ask()`/`ask_stream()` yes/yes (fixed by TASK-6296/6300/6301);
  keep the 0/4, 0/2 measurement as "before FEAT-1003".
TEST_SCRIPT.md §5: add a "Resolved by" column (KI-1/KI-2 → TASK-6298, KI-3 → TASK-6296+6300, KI-4/KI-5 → TASK-6301,
  KI-6 → TASK-6299, KI-7 → TASK-6302) and the identity-over-HTTP fix (TASK-6297).
run_test_script.py: delete the six `known_issue="KI-…",` keyword lines; change the summary format string at 461-462
  to drop "(KI-3)" and "(KI-4)".
```

### FILL IN checklist
- [ ] `ontology-agent.md` prompt / selection paragraph; bounded by AC18
- [ ] `09-ontologic-rag.md` §9.5 opening; bounded by AC18
- [ ] Public API `ref:` entries for `parrot.registry.capabilities.models` and `parrot.bots.mixins.intent_router`
- [ ] Live check result (or "not run — reason") in the Completion Note

---

## Acceptance Criteria

- [ ] AC18 — the pages in spec §10 are updated and `parrot sdd techwiki check` passes; `TEST_SCRIPT.md`
      shows KI-1–KI-7 resolved.
- [ ] The runner carries no `known_issue=` tag and still parses (`python -m py_compile examples/ontology_agent/run_test_script.py`).
- [ ] Manual live check recorded in the Completion Note: 27/27 on the governed path and `router_called=True`,
      `context_injected=True` for F2, H1, L3 and X6 — or "not run — <reason>".

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/ontology-intent-router-fixes.spec.md --root .`

---

## Test Specification

None — documentation. The live script is manual and outside the Validation Contract (spec §4).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug ontology-intent-router-fixes --feature-id FEAT-1003`);
   every other FEAT-1003 task must be `done` first.
2. Commit only the four listed files; close with `parrot sdd task close TASK-6302 ontology-intent-router-fixes verified`.

---

## Completion Note


- Task: TASK-6302
- Feature: ontology-intent-router-fixes
- Implementation SHA: 8448e1c019ce0de86e69b782516ac5f9874b765e
- Closed at (UTC): 2026-12-09T19:48:24+00:00
- Fix commits: 8448e1c019ce0de86e69b782516ac5f9874b765e

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback | coder-feedback:64bdd3b8b66d9e4e952f0dc1 (incomplete-checklist-delivery) |
| live_check | run on the host (2026-12-09): `AGENTS_DIR=$PWD/agents python examples/ontology_agent/run_test_script.py` → 27/27 (two runs; the second on a4e432d147, after the follow-up review fixes) after follow-up fixes 31d704d879..a4e432d147 (null sentinels, argument pruning, per-operation catalog descriptions, NAV project allowed). `--ask --case F2 H1 L3 X6` → router ran in 4/4 cases (router_called=True); governed context reached the LLM in 2/2 `ok` cases (F2, H1: context_injected=True; L3, X6: n/a). |
| seat_summary | Seat: qwen · Backend: nova · Model: qwen.qwen3-coder-next · Attempts: 2 · Duration: 328s · Tokens: n/a |
