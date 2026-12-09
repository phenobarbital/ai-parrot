# TASK-6301: Ontology agent renders its prompt with the PromptBuilder `rag` preset

**Feature**: FEAT-1003 — Ontology agent and IntentRouterMixin fixes
**Spec**: `sdd/specs/ontology-intent-router-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6298, TASK-6300
**Assigned-to**: unassigned

---

## Context

KI-4 and KI-5: the ontology agent passes a custom 111-character `system_prompt`
(`agents/ontology_agent.py:81-85`), which disables `BasicAgent`'s default `PromptBuilder`. On the legacy
`Template` path routed context can only land in `$context`, which that prompt does not have — so even a
successful `ok` envelope was answered "No dispongo de la información". The agent also has no identity
(`name` is the generic `Agent`). This task implements spec §3 Module 5 (goal G2, AC11, AC12): the agent
uses `prompt_preset="rag"` (identity, `KNOWLEDGE_SCOPE_LAYER` fed by `$capabilities`,
`RAG_GROUNDING_LAYER` with its `$extra_rag_rules` slot) plus a name, role, goal, capabilities and a class
attribute `extra_rag_rules` that tells the model how to relay each governed outcome.

---

## Scope

**Ladder**: R2 · reuses `PromptBuilder.rag` (`bots/prompts/builder.py:151`), `prompt_preset` (`abstract.py:399`, `:648-651`), identity kwargs (`abstract.py:544-548`), `extra_rag_rules` (`abstract.py:1964`), `RAG_GROUNDING_LAYER` (`prompts/domain_layers.py:194`), `_CHAPTER_DESCRIPTIONS` (`ontology_agent.py:55`) · est. ~30 LOC

- Add the module constant `_GOVERNED_OUTCOME_RULES` (text fixed by the spec) after `_CHAPTER_DESCRIPTIONS`.
- Add the class attribute `extra_rag_rules: str = _GOVERNED_OUTCOME_RULES`.
- Replace the `system_prompt` setdefault in `__init__` with setdefaults for `name`, `prompt_preset="rag"`
  (only when the caller passed no `system_prompt`), `role`, `goal` and `capabilities`.
- Add `test_agent_uses_rag_prompt_builder` and `test_agent_ask_reaches_governed_context`.

**NOT in scope**:
- The selection prompt and models (TASK-6298, already landed in this file).
- The router, `ask()` wiring (TASK-6296 / TASK-6300), AgentTalk (TASK-6297).
- A deterministic renderer for `denied` / `ambiguous` envelopes (deferred by the spec).
- A new prompt preset — presets are `default`, `minimal`, `voice`, `agent`, `rag`, `identity`; use `rag`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `agents/ontology_agent.py` | MODIFY | rules constant; `extra_rag_rules`; constructor identity + `prompt_preset="rag"` |
| `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` | MODIFY | two new tests (AC11, AC12) |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `dev` @ `21c7341b19` on 2026-12-09. TASK-6298 edits this file first (date import, prompt
> lines, `decision=` in the tests) — re-run the anchor greps below before editing; the anchors here are
> outside TASK-6298's hunks.

### Verified Imports
```python
from parrot.bots.agent import BasicAgent  # verified: agents/ontology_agent.py:13
from parrot.bots.mixins.intent_router import IntentRouterMixin  # verified: agents/ontology_agent.py:14
from parrot.models import AIMessage  # verified: packages/ai-parrot/tests/unit/bots/conftest.py:275 (tests)
from parrot.models.responses import CompletionUsage  # verified: packages/ai-parrot/tests/unit/bots/conftest.py:276 (tests)
```

### Existing Signatures to Use
```python
# agents/ontology_agent.py
_CHAPTER_DESCRIPTIONS = {          # line 55; closing `}` line 60; last entry line 59:
    #   "operations": "Bounded read-only Jira searches and aggregations.",
@register_agent(name="ontology-agent")   # line 63
class CompanyOntologyAgent(IntentRouterMixin, OntologyRAGMixin, BasicAgent):   # line 64
    """SQLite company example whose business calls are governed by graph policy."""   # line 65
    def __init__(self, company_config: CompanyAgentConfig | None = None, **kwargs: Any) -> None:   # line 67
        # kwargs.setdefault("llm", config.llm)                                   line 80
        # kwargs.setdefault("system_prompt", "Answer company ... tools.",)       lines 81-85 — replaced
        # super().__init__(**kwargs)                                             line 86
    async def configure(self, app=None) -> None:   # calls self.configure_router(...) at 148
    async def _build_fallback_prompt(self, prompt, trace) -> str:   # returns "Company information is unavailable; ..." (376-379)

# packages/ai-parrot/src/parrot/bots/abstract.py
#   self.role / goal / capabilities = kwargs.get(...) or getattr(self, ...) or DEFAULT_*   lines 544-546
#   elif prompt_preset: self._prompt_builder = get_preset(prompt_preset)                  lines 648-651
#   "capabilities": _resolve(getattr(self, "capabilities", "")),  "extra_rag_rules": _resolve(getattr(self, "extra_rag_rules", ""))  ~1955-1964
#   def prompt_builder(self) -> Optional[PromptBuilder]   (property)                       line 1903
#   create_system_prompt(...): `if self._prompt_builder:` → builder path wins over system_prompt_template   line 4921
# packages/ai-parrot/src/parrot/bots/agent.py:129-133 — BasicAgent installs PromptBuilder.agent() only when
#   system_prompt is None and no builder was set by super()
# packages/ai-parrot/src/parrot/bots/prompts/domain_layers.py
#   KNOWLEDGE_SCOPE_LAYER (line 154) renders <knowledge_scope> with $capabilities
#   RAG_GROUNDING_LAYER (line 194) renders <rag_policy> ending with $extra_rag_rules
# packages/ai-parrot/src/parrot/bots/prompts/layers.py:199 — <knowledge_context> holds the vector/routed context
# packages/ai-parrot/src/parrot/bots/mixins/intent_router.py:1016 — denied envelope → "Access denied: <reason>"

# packages/ai-parrot/tests/bots/test_ontology_company_agent.py
#   _SelectionClient (line 41): ask() returns the str "ok" — patch client.ask to record kwargs["system_prompt"]
#   and return an AIMessage for the ask() test; _principal(...) (line 90) builds a dict accepted by
#   _get_permission_context (dict branch, ontology_agent.py:171-175); _configured_agent(...) line 100
```

### Does NOT Exist
- ~~a `governed` / `ontology` prompt preset~~ — use `rag` (`bots/prompts/presets.py:28-35`, `_PRESETS`).
- ~~`CompanyOntologyAgent.system_prompt` default~~ — removed by this task; the agent sets none.
- ~~`IntentRouterMixin.ask()`~~ — routing reaches `ask()` only through `_resolve_routed_context` (TASK-6296/6300).
- ~~a deterministic denial renderer~~ — deferred; the rules text relays outcomes through the LLM.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "agents/ontology_agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_ontology_company_agent.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:agents/ontology_agent.py#CompanyOntologyAgent",
    "sym:agents/ontology_agent.py#CompanyOntologyAgent.__init__",
    "sym:packages/ai-parrot/src/parrot/bots/prompts/builder.py#PromptBuilder.rag",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.create_system_prompt",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.prompt_builder"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The rules text is fixed by the spec (§3 Module 5) — copy it verbatim.
- `capabilities` is one `- <chapter>: <description>` line per `_CHAPTER_DESCRIPTIONS` entry, in dict order.
- Only set `prompt_preset` when the caller passed no `system_prompt` — the spec keeps "a caller-supplied
  `system_prompt` still wins (legacy path)", and a builder would otherwise override it (`abstract.py:4921`).
- With the `rag` preset the empty-context sentence ("I don't have that information…") never fires while
  the router is active: routing always yields text (`_build_fallback_prompt`). Expected.

---

## Implementation Blueprint

### Steps (in order)
1. Add the rules constant and the class attribute — *why*: `_configure_prompt_builder` reads `extra_rag_rules` into `RAG_GROUNDING_LAYER`.
2. Replace the constructor's `system_prompt` setdefault — *why*: the custom prompt is what turns the builder off (KI-4) and leaves the agent nameless (KI-5).
3. Add the two tests — *why*: AC11 (configured prompt content), AC12 (governed result inside `<knowledge_context>` via `ask()`).

### `agents/ontology_agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    "operations": "Bounded read-only Jira searches and aggregations.",' agents/ontology_agent.py)
# AFTER the closing `}` of _CHAPTER_DESCRIPTIONS (the line after that entry, verified: ontology_agent.py:60), one blank line, then:
_GOVERNED_OUTCOME_RULES = """Governed company operations:
- <knowledge_context> holds the result of exactly one authorized company operation, or the reason none ran. It is the only source of company facts.
- "Access denied: ..." means the user is not authorized for that request: say so, give no data, do not guess it.
- "Ambiguous reference ..." means no operation ran: ask the user for one chapter, an explicit period with its year, or an employee id (E###), and list the chapters you cover.
- "Authorization required for ..." means the user must authenticate first: relay the link exactly.
- An unavailability or error message means the company source is unavailable now: say so, never answer from memory.
- Quote amounts, currencies, dates and ids exactly as given; never merge currencies.
- Never state or infer identity, roles or authorization rules beyond what the context says."""
```
```python
# occurrences: 1 (verified: grep -c '    """SQLite company example whose business calls are governed by graph policy."""' agents/ontology_agent.py)
# AFTER the class docstring (verified: ontology_agent.py:65), one blank line, then:
    extra_rag_rules: str = _GOVERNED_OUTCOME_RULES
```
```python
# occurrences: 1 (verified: grep -c '"system_prompt",' agents/ontology_agent.py)
# REPLACE ontology_agent.py:81-85 — the whole `kwargs.setdefault(\n "system_prompt", ... ,\n )` statement — with:
        kwargs.setdefault("name", "Company Ontology Agent")
        if kwargs.get("system_prompt") is None:
            # FEAT-1003: the rag preset renders identity, <knowledge_scope> and <rag_policy>, so the routed
            # governed result lands in <knowledge_context>. A caller-supplied system_prompt keeps the legacy path.
            kwargs.setdefault("prompt_preset", "rag")
        kwargs.setdefault(
            "role",
            "the governed assistant for the demo company's finance, HR directory, labor records and Jira operations",
        )
        kwargs.setdefault(
            "goal",
            "Answer company questions only from the governed operation result provided for each request.",
        )
        kwargs.setdefault(
            "capabilities",
            "\n".join(f"- {chapter}: {description}" for chapter, description in _CHAPTER_DESCRIPTIONS.items()),
        )
```
**Why this shape**: the kwargs and strings are fixed by the spec skeleton; `setdefault` keeps every
caller override working. Update the `__init__` docstring to "the prompt comes from the PromptBuilder
`rag` preset" (spec skeleton docstring).

### `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` (MODIFY — append)
```python
@pytest.mark.asyncio
async def test_agent_uses_rag_prompt_builder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The configured agent has a rag PromptBuilder, its name, the four chapters and the outcome rules (AC11)."""
    module, agent, _client = await _configured_agent(tmp_path, monkeypatch)
    assert agent.prompt_builder is not None
    # FILL IN: render the system prompt (e.g. await agent.create_system_prompt(vector_context="probe")) and assert
    #   "Company Ontology Agent", every _CHAPTER_DESCRIPTIONS value inside <knowledge_scope>, and
    #   module._GOVERNED_OUTCOME_RULES inside <rag_policy> — bounded by AC11


@pytest.mark.asyncio
async def test_agent_ask_reaches_governed_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Offline ask() with a bound identity puts the governed result inside <knowledge_context> (AC12)."""
    module, agent, client = await _configured_agent(tmp_path, monkeypatch)
    # FILL IN: set client.selection to a finance_overview CompanySelection(decision="operation", ...); replace client.ask
    #   with an AsyncMock that records kwargs["system_prompt"] and returns an AIMessage; call
    #   agent.ask(question, permission_context=_principal("finance-user", "finance_reader"), use_conversation_history=False);
    #   assert the governed result text sits between <knowledge_context> and </knowledge_context>.
    #   Denied case: permission_context=None (anonymous) → "Access denied" inside <knowledge_context> and no finance
    #   figures — bounded by AC12
```
**Why**: `_SelectionClient.ask` returns a bare string, which `BaseBot.ask()` cannot finalize — the test
must swap in an `AIMessage`-returning recorder, like the runner's `_run_ask` does with `client.ask`.

### FILL IN checklist
- [ ] `test_agent_uses_rag_prompt_builder` prompt assertions; bounded by AC11
- [ ] `test_agent_ask_reaches_governed_context` ok + denied cases; bounded by AC12

---

## Acceptance Criteria

- [ ] AC11 — `CompanyOntologyAgent()` has a `PromptBuilder` from the `rag` preset and no custom
      `system_prompt`; its configured prompt contains `Company Ontology Agent`, the four chapter
      descriptions and the governed-outcome rules.
- [ ] AC12 — offline `ask()` with a bound identity puts the governed result inside `<knowledge_context>`
      of the prompt the client receives; a denied request puts `Access denied` there and no business data.
- [ ] Every existing test in `test_ontology_company_agent.py` / `test_ontology_company_policy.py` still passes.
- [ ] `ruff check` clean on both files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_ontology_company_agent.py -q`
- `pytest packages/ai-parrot/tests/bots/test_ontology_company_policy.py -q`
- `pytest packages/ai-parrot/tests/bots/prompts/test_abstractbot_integration.py -q`

---

## Test Specification

Spec §4 rows for M5: `test_agent_uses_rag_prompt_builder`, `test_agent_ask_reaches_governed_context`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug ontology-intent-router-fixes --feature-id FEAT-1003`);
   TASK-6298 and TASK-6300 must be `done` first.
2. Run tests with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src:packages/ai-parrot-tools/src`.
3. Commit only the two listed files; close with `parrot sdd task close TASK-6301 ontology-intent-router-fixes verified`.

---

## Completion Note


- Task: TASK-6301
- Feature: ontology-intent-router-fixes
- Implementation SHA: e0d7f87f59c48eed743058465b8911b32fc43b07
- Closed at (UTC): 2026-12-09T19:41:02+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 368s · Tokens: n/a |
