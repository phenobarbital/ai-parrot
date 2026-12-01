---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-client-google, ai-parrot-client-anthropic]
tags: [skills, prompt-caching, skill-routing, token-budget, test-agent]
docs:
  policy: required
  pages:
    - wiki/skills/skills.md
    - wiki/skills/skill-routing-and-caching.md
    - wiki/outputs/infographic-recipes.md
  api_modules:
    - parrot.skills.resolver
    - parrot.skills.routing
---

# Feature Specification: Skill token limit, /trigger caching and question-routed skill loading

**Feature ID**: FEAT-910
**Date**: 2026-11-30
**Author**: Jesus Lara
**Status**: approved
**Target version**: 2.2.0

---

## 1. Motivation & Business Requirements

> Skills are meant to cost tokens only when a turn needs them. Five gaps keep that from being true or tunable.

### Problem Statement

File-based skills (`parrot/skills/`) are loaded on demand. A verification run
on 2026-11-30 against a real `SkillRegistryMixin + BasicAgent` (14 checks, 13
passed) confirmed the core mechanism and exposed five gaps:

1. **The body cap is hard-coded and too tight.** `SkillDefinition.MAX_TOKENS`
   is a `ClassVar` fixed at 1000. Of the 12 agent skills that load today, 4 sit
   between 915 and 985 tokens. A skill over the cap is dropped at discovery
   with one generic "Failed to parse skill" warning carrying a raw validation
   error; there is no structured record and the agent starts without it.
2. **A `/trigger` skill body is never cache-eligible.** The `skill_active`
   layer is `phase=REQUEST`, `cacheable=False`, priority 90. Flipping the flag
   alone changes nothing: the Anthropic client marks only the first 4
   cache-eligible segments and a skill agent already has 6; Gemini ignores the
   flag whenever the request carries tools.
3. **The `/trigger` text middleware is not registered on an ordinary agent.**
   The mixin adds it only when the bot already has a prompt pipeline, and
   `AbstractBot._prompt_pipeline` starts as `None`; only `bots/search.py`
   creates one. Telegram and MS Teams set the active skill themselves, so the
   gap hits every other entry point.
4. **Question-based routing exists but is dead code.** `get_skill_context()`
   and `SkillRegistryHooks.pre_ask_hook()` have no caller, so
   `skill_registry_inject_context`, `skill_registry_max_context_skills` and
   `skill_registry_max_context_tokens` do nothing. It also covers only the
   DB-backed registry, never file skills.
5. **Nothing exercises the real path.** Existing skill tests use a `MagicMock`
   bot and build the prompt layer by hand.

### Goals

- G1. Skill body cap configurable per deployment and per agent, default 1500.
- G2. Every rejected skill is visible: a warning naming skill, reason, measured
  tokens and limit, plus an inspectable load report per agent.
- G3. `/trigger` works on any agent with the mixin, in `ask()` and
  `ask_stream()`, with or without a prompt pipeline.
- G4. The triggered body can be cached: it stays the last prompt layer, is
  cache-eligible opt-in, and the Anthropic client gives it a cache marker.
- G5. Opt-in question routing over file skills and the DB registry, under one
  per-turn token budget, ranked by cosine similarity.
- G6. A probe agent under `examples/` plus an offline suite and a live suite
  that verify G1–G5 end to end.

### Non-Goals (explicitly out of scope)

- Reordering the per-request prompt layers (`knowledge`, `user_session`,
  `output`) behind the stable ones. It is the larger cache saving but changes
  every agent's prompt; tracked as a ledger issue (§7).
- Sticky / session-scoped skill activation. A `/trigger` stays one-message.
- Per-skill frontmatter override of the cap, and per-tenant caps.
- Reusing Gemini `CachedContent` resources across requests.
- Delivering skill bodies as synthetic tool results (brainstorm Option C,
  rejected) or as five unrelated point fixes (Option A, rejected) — see
  `sdd/proposals/skill-token-limit-and-trigger-caching.brainstorm.md`.
- Fixing `agents/odoo_agent/skills/*`: already fixed locally outside SDD.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:a574a88bcb8469b53016b5a0e5a680168a912baa3d4aa415017b98fcd81592ef evaluation_digest=sha256:adbc482a77e80102c1758e6fe2045612370dbcff0badee665a2e6515a05546c7 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One per-turn **skill resolution step** decides which skill bodies a request
gets. It runs once per request in `ask()`, `ask_stream()` and the data agent's
`ask()`, before the input guardrail pipeline:

1. **Trigger.** A leading `/trigger` is looked up in the current `SkillView`.
   On a hit the request-local active skill is set and the trigger is stripped
   from the text sent to the model. The canonical `question` (events, memory,
   retrieval) is left untouched. Reserved `/skills` and `/help` keep their
   current behaviour.
2. **Routing (opt-in).** The question is embedded once and matched against the
   file-skill index of the current view and against the DB registry. Matches
   under the similarity threshold, and the skill already triggered, are
   dropped; the rest fill one token budget in order of cosine similarity. The
   DB registry's usefulness score only breaks ties.
3. **Placement.** The triggered body renders where it does today, as the last
   system-prompt layer (priority 90). Routed bodies are appended after it in
   the non-cached tail as a `<relevant_skills>` block: the full body for a
   file skill, the registry content for a DB skill.

The triggered body becomes cache-eligible when the agent sets
`skill_trigger_cacheable = True` and `prompt_caching` is on. To make that
effective on Anthropic, `_segments_to_anthropic_blocks` merges adjacent
cache-eligible segments into one block, keeps the final cache-eligible segment
as its own block, and spends its 4 markers on the last 4 cache-eligible blocks.
Gemini needs no change: with tools it uses implicit prefix caching, and the
body is already last.

The body cap is resolved once per agent (agent attribute, else
`parrot.conf.SKILL_MAX_TOKENS`, else 1500) and enforced by the parser, not by
the model class. Discovery returns a reject record for every skill it drops;
the agent exposes them through `skill_load_report()`.

Defaults keep existing agents unchanged: routing off
(`skill_registry_inject_context` default flips `True` → `False`; the flag was
inert), trigger caching off. An agent that enables neither sees only the new
cap, the visible rejects and always-on trigger detection.

### Component Diagram

```
ask() / ask_stream() / PandasAgent.ask()
        │
        ▼
BaseBot._skill_turn_for(question) ──getattr──► SkillRegistryMixin._resolve_skill_turn()
        │                                              │
        │                                              ▼
        │                                     SkillTurnResolver.resolve()
        │                                       ├─ detect_trigger(question, SkillView) ─► set_active_skill()
        │                                       └─ SkillRouter.route()            (opt-in)
        │                                            ├─ SkillRoutingIndex.search()   file skills
        │                                            └─ SkillRegistry.search_skills() DB registry
        ▼
(llm_question, routed_context)
        │                      │
        ▼                      ▼
_run_input_pipeline()    memory_context tail ──► create_system_prompt()
                                                   └─ skill_active layer (priority 90, cacheable opt-in)
                                                          │
                                                          ▼
                                    AnthropicClient._segments_to_anthropic_blocks()  (merge + last-4 markers)

discover_skills_in_dir(max_tokens, rejects) ─► SkillFileRegistry / SkillsDirectoryLoader ─► skill_load_report()
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `SkillDefinition` | modifies | default cap 1500; limit check moves to the parser |
| `parse_skill_file` / `discover_skills_in_dir` | extends | accept the effective limit, collect rejects |
| `SkillFileRegistry`, `SkillsDirectoryLoader` | extends | carry the limit, expose rejects |
| `SkillRegistryMixin` | modifies | new attributes, load report, resolver and routing wiring |
| `create_skill_trigger_middleware` | modifies | shares `detect_trigger`; no-op when a skill is already active |
| `SkillRegistry` | extends | public `embed_text`, optional `query_embedding` in `search_skills` |
| `build_active_skill_layer` | extends | `cacheable` keyword |
| `AbstractBot.create_system_prompt` | modifies | passes the agent's cache switch to the layer |
| `BaseBot.ask` / `ask_stream`, data-agent `ask` | modifies | call the resolver, pass routed context |
| `AnthropicClient._segments_to_anthropic_blocks` | modifies | merge adjacent cache-eligible segments; markers on the last 4 blocks |
| `parrot.conf` | extends | `SKILL_MAX_TOKENS` |
| `parrot.handlers.studio.files` | depends on | surfaces the parser error text as a 422; message must stay meaningful |
| Telegram / MS Teams integrations | depends on | set the active skill themselves; behaviour unchanged |

### Data Models

```python
# parrot/skills/models.py
class SkillTokenLimitError(ValueError):
    """Raised by the parser when a skill body exceeds the effective limit."""
    name: str
    token_count: int
    max_tokens: int

class SkillLoadReject(BaseModel):
    path: Path
    name: str | None = None
    reason: Literal["token_limit", "invalid"]
    detail: str
    token_count: int | None = None
    max_tokens: int | None = None

class SkillLoadReport(BaseModel):
    max_tokens: int
    loaded: list[str]
    rejected: list[SkillLoadReject]

# parrot/skills/routing.py
class RoutedSkill(BaseModel):
    name: str
    source: Literal["file", "registry"]
    similarity: float
    token_count: int
    content: str

# parrot/skills/resolver.py
class SkillTurn(BaseModel):
    question: str            # text to send to the model (trigger stripped)
    triggered: str | None    # name of the /trigger skill, if any
    routed: list[RoutedSkill]
    routed_context: str      # rendered <relevant_skills> block, "" when none
```

### New Public Interfaces

```python
# SkillRegistryMixin — new class attributes
skill_max_tokens: Optional[int] = None        # None → parrot.conf.SKILL_MAX_TOKENS → 1500
skill_trigger_cacheable: bool = False
skill_registry_inject_context: bool = False   # was True (inert)
skill_routing_threshold: float = 0.45         # provisional, see §8
skill_embedding_model: Optional[Any] = None   # forwarded to SkillRegistry.configure(embedding_model=...)

def skill_load_report(self, tenant: Optional[str] = None) -> SkillLoadReport: ...

# parrot.conf
SKILL_MAX_TOKENS: int   # config.getint("SKILL_MAX_TOKENS", fallback=1500)
```

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Body token limit | yes | signatures, error class, config key and resolution order fixed below | — |
| M2: Load report | yes | reject collection through an out-parameter list; report model fixed | — |
| M3: Routing index and router | yes | signatures, ranking rule, budget rule and fail-open rule fixed | — |
| M4: Turn resolver | yes | `detect_trigger` contract mirrors the existing middleware exactly | — |
| M5: Mixin wiring | no | — | several edits inside one 850-line class with tenant state; ordering of rebuild hooks needs judgement |
| M6: Trigger layer cache eligibility | yes | one keyword argument and one call-site change | — |
| M7: Bot request-path wiring | no | — | edits inside `ask()` / `ask_stream()`, shared by every agent; anchors are ambiguous and need context |
| M8: Anthropic cache block merging | yes | block-building algorithm fixed in §7 | — |
| M9: Probe agent and suites | no | — | live assertions depend on provider usage fields to be confirmed while writing the test |
| M10: Documentation | yes | pages and content listed in §10 | — |

### Module 1: Body token limit
- **Path**: `packages/ai-parrot/src/parrot/skills/models.py`, `packages/ai-parrot/src/parrot/skills/parsers.py`, `packages/ai-parrot/src/parrot/conf.py`
- **Responsibility**: Make the cap configurable; move enforcement from the model validator to the parser; define the error and report models.
- **Depends on**: nothing
- **Interface Skeleton**:
  ```python
  # parrot/conf.py  (modifies; new line after AGENTS_DIR block — verified: parrot/conf.py:190)
  SKILL_MAX_TOKENS: int = config.getint("SKILL_MAX_TOKENS", fallback=1500)

  # parrot/skills/models.py  (modifies parrot/skills/models.py:102-110)
  class SkillDefinition(BaseModel):  # verified: parrot/skills/models.py:68
      MAX_TOKENS: ClassVar[int] = 1500   # default only; was 1000 (line 102)
      # validate_token_count (line 106) is REMOVED — the parser enforces the limit

  class SkillTokenLimitError(ValueError):
      """Skill body exceeds the effective token limit.

      str(error) == "Skill body exceeds {max_tokens} token limit ({token_count} tokens)".
      """
      def __init__(self, name: str, token_count: int, max_tokens: int) -> None: ...

  class SkillLoadReject(BaseModel): ...   # fields in §2 Data Models
  class SkillLoadReport(BaseModel): ...   # fields in §2 Data Models

  # parrot/skills/parsers.py  (modifies parrot/skills/parsers.py:69, :155)
  def resolve_skill_max_tokens(explicit: Optional[int] = None) -> int:
      """Return explicit when given, else parrot.conf.SKILL_MAX_TOKENS, else SkillDefinition.MAX_TOKENS.

      Raises ValueError when the resolved value is not a positive integer.
      parrot.conf is imported lazily; an ImportError falls back to the class default.
      """

  def parse_skill_file(file_path: Path, *, max_tokens: Optional[int] = None) -> SkillDefinition:
      """Unchanged contract, plus: raises SkillTokenLimitError when the body exceeds
      resolve_skill_max_tokens(max_tokens)."""   # _count_tokens verified: parsers.py:55

  def parse_skill_directory(skill_dir: Path, *, max_tokens: Optional[int] = None) -> SkillDefinition:
      """Unchanged contract; forwards max_tokens to parse_skill_file."""
  ```

### Module 2: Load report
- **Path**: `packages/ai-parrot/src/parrot/skills/parsers.py`, `packages/ai-parrot/src/parrot/skills/file_registry.py`, `packages/ai-parrot/src/parrot/skills/loader.py`
- **Responsibility**: Discovery records every dropped skill; registries and the loader keep those records.
- **Depends on**: Module 1 (`SkillLoadReject`, `SkillTokenLimitError`, `max_tokens` parameters)
- **Interface Skeleton**:
  ```python
  # parrot/skills/parsers.py  (modifies parrot/skills/parsers.py:185)
  def discover_skills_in_dir(
      directory: Path,
      logger: logging.Logger = _LOGGER,
      exclude_names: Iterable[str] = (),
      *,
      max_tokens: Optional[int] = None,
      rejects: Optional[List[SkillLoadReject]] = None,
  ) -> List[SkillDefinition]:
      """Unchanged return value. For every entry that fails to parse, logs one
      warning — "Skill rejected: {name or path}: {reason} ({detail})" — and, when
      `rejects` is given, appends a SkillLoadReject. A SkillTokenLimitError yields
      reason="token_limit" with token_count/max_tokens; anything else "invalid"."""

  # parrot/skills/file_registry.py  (modifies parrot/skills/file_registry.py:29, :65)
  class SkillFileRegistry:  # verified: parrot/skills/file_registry.py:17
      def __init__(self, skills_dir: Path, learned_dir: Optional[Path] = None,
                   *, max_tokens: Optional[int] = None) -> None: ...
      @property
      def max_tokens(self) -> int:
          """Effective limit (resolve_skill_max_tokens of the constructor value)."""
      @property
      def rejects(self) -> List[SkillLoadReject]:
          """Rejects collected by load(); a copy. Name and trigger collisions are
          also recorded, as reason="invalid"."""
      def record_rejects(self, rejects: Iterable[SkillLoadReject]) -> None:
          """Append externally collected rejects (used by SkillsDirectoryLoader.load_into)."""

  # parrot/skills/loader.py  (modifies parrot/skills/loader.py:54, :77)
  class SkillsDirectoryLoader:
      def __init__(self, paths: List[Path], logger: Optional[Logger] = None,
                   *, max_tokens: Optional[int] = None) -> None: ...
      # discover() passes max_tokens and a rejects list; load_into() calls
      # registry.record_rejects(...) with what discover() collected.
  ```

### Module 3: Routing index and router
- **Path**: `packages/ai-parrot/src/parrot/skills/routing.py` (new), `packages/ai-parrot/src/parrot/skills/store.py`
- **Responsibility**: Embedding index over file-skill descriptions; router that merges file and DB matches under one budget.
- **Depends on**: nothing
- **Interface Skeleton**:
  ```python
  # parrot/skills/store.py  (modifies parrot/skills/store.py:259, :554)
  class SkillRegistry:  # verified: parrot/skills/store.py:126
      async def embed_text(self, text: str) -> np.ndarray:
          """Public, normalized embedding of `text`. Runs the model call in a worker
          thread (asyncio.to_thread) so the event loop is not blocked.
          Raises RuntimeError when no embedding model is configured."""  # _embed verified: store.py:259

      async def search_skills(self, query: str, category: SkillCategory | None = None,
                              tags: list[str] | None = None, include_deprecated: bool = False,
                              max_results: int = 5, *,
                              query_embedding: np.ndarray | None = None) -> list[SkillSearchResult]:
          """Unchanged, plus: when query_embedding is given it is used instead of
          embedding `query` again (line 582)."""

  # parrot/skills/routing.py  (new)
  EmbedFn = Callable[[str], Awaitable[np.ndarray]]

  class RoutedSkill(BaseModel): ...   # fields in §2 Data Models

  class SkillRoutingIndex:
      """Cosine index over file skills: one vector per skill built from
      "{name}\n{description}\n{triggers joined by space}"."""
      def __init__(self, embed: EmbedFn) -> None: ...
      async def rebuild(self, skills: Sequence[SkillDefinition]) -> None:
          """Replace the index content. An empty sequence empties the index."""
      def search(self, query_embedding: np.ndarray, *, threshold: float,
                 max_results: int) -> List[Tuple[SkillDefinition, float]]:
          """Skills with cosine similarity >= threshold, best first."""
      def __len__(self) -> int: ...

  class SkillRouter:
      def __init__(self, *, embed: EmbedFn,
                   index_provider: Callable[[], Optional[SkillRoutingIndex]],
                   registry_provider: Callable[[], Optional[SkillRegistry]],
                   max_skills: int, max_tokens: int, threshold: float,
                   logger: Optional[logging.Logger] = None) -> None: ...
      async def route(self, question: str, *, exclude: Collection[str] = ()) -> List[RoutedSkill]:
          """Embed `question` once; collect file matches (index) and registry matches
          (search_skills with query_embedding, filtered on similarity_score >= threshold);
          drop names in `exclude`; on a name present in both sources keep the file skill;
          sort by similarity desc, ties broken by registry usefulness then name;
          take at most max_skills, skipping any whose token_count would exceed the
          remaining max_tokens (no truncation). Never raises: any error returns []
          and is logged at debug."""

  def render_routed_skills(routed: Sequence[RoutedSkill]) -> str:
      """"" for an empty sequence, else a "<relevant_skills>…</relevant_skills>" block
      with one "### {name}" section per skill."""
  ```

### Module 4: Turn resolver
- **Path**: `packages/ai-parrot/src/parrot/skills/resolver.py` (new), `packages/ai-parrot/src/parrot/skills/middleware.py`
- **Responsibility**: Single per-request decision: trigger detection plus optional routing. The middleware reuses the detection.
- **Depends on**: Module 3 (`SkillRouter`, `RoutedSkill`, `render_routed_skills`)
- **Interface Skeleton**:
  ```python
  # parrot/skills/resolver.py  (new)
  @dataclass(frozen=True)
  class TriggerMatch:
      skill: Optional[SkillDefinition]
      question: str   # remaining text on a hit; the listing for /skills and /help; else the input

  def detect_trigger(query: str, view: Any) -> TriggerMatch:
      """Pure function with the exact semantics of the current middleware transform
      (verified: parrot/skills/middleware.py:55-84): only a query starting with "/";
      split on first whitespace; "/skills" and "/help" return the listing text
      ("No skills available." when empty); view.get(trigger) hit returns the skill and
      the remaining text; unknown trigger returns the query unchanged."""

  class SkillTurn(BaseModel): ...   # fields in §2 Data Models

  class SkillTurnResolver:
      def __init__(self, *, view_provider: Callable[[], Any],
                   router: Optional[SkillRouter] = None,
                   logger: Optional[logging.Logger] = None) -> None: ...
      async def resolve(self, question: str) -> SkillTurn:
          """1. If a skill is already active for the request (current_active_skill(),
             verified: parrot/skills/tenancy.py:115) keep it and do not re-detect.
          2. Else detect_trigger(); on a hit call set_active_skill(skill)
             (verified: parrot/skills/tenancy.py:125).
          3. If router is set and the question is not a reserved listing, route with
             exclude={triggered name}.
          Returns SkillTurn. view_provider returning None yields an untouched question."""

  # parrot/skills/middleware.py  (modifies parrot/skills/middleware.py:55)
  #   transform() delegates to detect_trigger(query, _reg()); returns the query unchanged
  #   when current_active_skill() is already set (the resolver ran first).
  #   `bot._active_skill = skill` on a hit is kept.
  ```

### Module 5: Mixin wiring
- **Path**: `packages/ai-parrot/src/parrot/skills/mixin.py`, `packages/ai-parrot/src/parrot/skills/__init__.py`
- **Responsibility**: Attributes, effective limit, load report, routing indexes per view, resolver construction.
- **Depends on**: Modules 1, 2, 3, 4
- **Interface Skeleton**:
  ```python
  # parrot/skills/mixin.py  (modifies)
  class SkillRegistryMixin:  # verified: parrot/skills/mixin.py:47
      skill_max_tokens: Optional[int] = None
      skill_trigger_cacheable: bool = False
      skill_registry_inject_context: bool = False     # was True — verified: mixin.py:79
      skill_routing_threshold: float = 0.45
      skill_embedding_model: Optional[Any] = None

      def _effective_skill_max_tokens(self) -> int:
          """resolve_skill_max_tokens(self.skill_max_tokens)."""

      def skill_load_report(self, tenant: Optional[str] = None) -> SkillLoadReport:
          """Loaded names and rejects of the view for `tenant` (resolved like
          current_skill_view, verified: mixin.py:165). Global rejects are always
          included; a tenant adds its own tree's rejects."""

      async def _rebuild_skill_routing_indexes(self) -> None:
          """No-op unless skill_registry_inject_context. Rebuild one SkillRoutingIndex
          for the global view and one per tenant view. Called at the end of
          _configure_skill_file_registry (mixin.py:384), from _after_tenant_reload
          (mixin.py:277) and after save_learned_skill hot-adds (mixin.py:590).
          Embedding failure: log one warning, leave routing disabled, never raise."""

      async def _resolve_skill_turn(self, question: str) -> SkillTurn:
          """Lazily build one SkillTurnResolver (view_provider=self.current_skill_view;
          router only when skill_registry_inject_context and an embedding model exists,
          with max_skills=skill_registry_max_context_skills,
          max_tokens=skill_registry_max_context_tokens,
          threshold=skill_routing_threshold,
          registry_provider=self._current_store_registry — verified: mixin.py:377)
          and return resolver.resolve(question)."""

      # Call-site changes:
      #  - every SkillFileRegistry(...) and SkillsDirectoryLoader(...) construction
      #    passes max_tokens=self._effective_skill_max_tokens()
      #    (verified: mixin.py:225, :261, :415, :456, :464)
      #  - save_learned_skill passes max_tokens to parse_skill_file (mixin.py:652)
      #  - self._skill_registry.configure(embedding_model=self.skill_embedding_model)
      #    (verified: mixin.py:337; configure signature verified: store.py:202-206)
      #  - the prompt-pipeline middleware block (mixin.py:430) is KEPT unchanged

  # parrot/skills/__init__.py  (modifies) — export SkillTurn, SkillTurnResolver, detect_trigger,
  #   SkillRouter, SkillRoutingIndex, RoutedSkill, SkillLoadReport, SkillLoadReject,
  #   SkillTokenLimitError
  ```

### Module 6: Trigger layer cache eligibility
- **Path**: `packages/ai-parrot/src/parrot/skills/prompt.py`, `packages/ai-parrot/src/parrot/bots/abstract.py`
- **Responsibility**: Let an agent mark the active-skill layer cache-eligible. Position unchanged.
- **Depends on**: nothing
- **Interface Skeleton**:
  ```python
  # parrot/skills/prompt.py  (modifies parrot/skills/prompt.py:153)
  def build_active_skill_layer(priority: int = 90, *, cacheable: bool = False) -> PromptLayer:
      """Unchanged layer (name "skill_active", REQUEST phase, same condition), with
      cacheable taken from the argument."""

  # parrot/bots/abstract.py  (modifies parrot/bots/abstract.py:4501)
  #   self._prompt_builder.add(
  #       build_active_skill_layer(cacheable=bool(getattr(self, "skill_trigger_cacheable", False))))
  ```

### Module 7: Bot request-path wiring
- **Path**: `packages/ai-parrot/src/parrot/bots/base.py`, `packages/ai-parrot/src/parrot/bots/data.py`
- **Responsibility**: Run the resolver once per request; feed the stripped question to the input pipeline and the routed context to the prompt tail.
- **Depends on**: Module 5 (behavioural; reached through `getattr`, no import)
- **Interface Skeleton**:
  ```python
  # parrot/bots/base.py  (modifies; helper added next to _on_pre_ask — verified: base.py:1057)
  async def _skill_turn_for(self, question: str) -> Tuple[str, str]:
      """Return (llm_question, routed_context). Calls
      getattr(self, "_resolve_skill_turn", None) when present (same duck-typed
      pattern as _enter_skill_tenant — verified: base.py:1332). Without the mixin,
      or on any exception (logged at debug), returns (question, "")."""

  # ask()  — verified: base.py:1247
  #   after the tenant binding (base.py:1332-1334):
  #       _skill_question, _routed_skill_context = await self._skill_turn_for(question)
  #   the input pipeline call (base.py:1382-1388) receives question=_skill_question
  #   after the episodic merge (base.py:1551-1552) the routed context is appended to
  #   memory_context the same way
  # ask_stream()  — verified: base.py:2082
  #   same call after base.py:2134-2136; pipeline call base.py:2192-2198 receives
  #   question=_skill_question; routed context merged into memory_context before
  #   base.py:2263
  # The canonical `question` variable is never reassigned.

  # parrot/bots/data.py  (modifies; ask verified: data.py:1480)
  #   _skill_question, _routed_skill_context = await self._skill_turn_for(question) at the
  #   start of the try block; routed context merged into user_context next to the
  #   episodic merge (data.py:1653-1654); the LLM payload uses _skill_question
  #   (data.py:1715 `"prompt": question,`)
  ```

### Module 8: Anthropic cache block merging
- **Path**: `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py`
- **Responsibility**: Give the trailing skill body a cache marker and stop spending markers on the first four layers.
- **Depends on**: nothing
- **Interface Skeleton**:
  ```python
  # parrot/clients/anthropic/client.py  (modifies client.py:397-427)
  def _segments_to_anthropic_blocks(self, segments: list) -> list:
      """Convert CacheableSegments to Anthropic system content blocks.

      1. Group consecutive cacheable segments into runs; non-cacheable segments are
         one block each, in order.
      2. A run becomes one block (texts joined with "\n\n"), except that when the
         LAST cacheable segment of the whole list sits in a run of two or more, it
         is split off as its own block.
      3. If there are more than 4 cacheable blocks, only the last 4 carry
         cache_control {"type": "ephemeral"}; the others are sent unmarked and one
         debug line is logged.
      The concatenation of all block texts (joined with "\n\n") equals the
      concatenation of all segment texts — no text is added, dropped or reordered.
      """
  ```

### Module 9: Probe agent and suites
- **Path**: `examples/skills/probe_agent.py` (new), `examples/skills/probe_skills/resumen.md` (new), `examples/skills/probe_skills/factura.md` (new), tests listed in §4
- **Responsibility**: A reusable example agent and the offline and live verification suites.
- **Depends on**: Modules 5, 6, 7, 8
- **Interface Skeleton**:
  ```python
  # examples/skills/probe_agent.py  (new — git-ignored path, add with `git add -f`)
  PROBE_SKILLS_DIR: Path          # examples/skills/probe_skills
  MARK_RESUMEN: str = "MARCADOR-RESUMEN-7731"
  MARK_FACTURA: str = "MARCADOR-FACTURA-9942"

  class SkillProbeAgent(SkillRegistryMixin, BasicAgent):
      # SkillRegistryMixin verified: parrot/skills/mixin.py:47; BasicAgent verified: parrot/bots/agent.py:41
      """Probe agent for on-demand skill loading. Not registered in the server."""
      skill_paths: List[Path] = [PROBE_SKILLS_DIR]

  def build_probe_agent(agents_dir: Path, *, llm: str = "google:gemini-3.8-flash",
                        **overrides: Any) -> SkillProbeAgent:
      """Instantiate the agent with `_agents_dir = agents_dir` (so the mixin never
      creates directories under the real AGENTS_DIR) and any attribute overrides
      (skill_max_tokens, skill_registry_inject_context, skill_trigger_cacheable,
      skill_embedding_model, prompt_caching, tenant_based ...). Not configured;
      the caller awaits configure() and _configure_skill_registry()."""
  ```

### Module 10: Documentation
- **Path**: `wiki/skills/skills.md`, `wiki/skills/skill-routing-and-caching.md` (new), `wiki/outputs/infographic-recipes.md`
- **Responsibility**: Document the cap, the load report, trigger caching, routing and the probe agent.
- **Depends on**: Module 9
- **Interface Skeleton**: none (prose). Content in §10.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_default_limit_is_1500` | M1 | a 1400-token body parses; a 1600-token body raises `SkillTokenLimitError` with both numbers in the message |
| `test_limit_from_conf_and_explicit` | M1 | `SKILL_MAX_TOKENS` is used when no explicit value; explicit value wins; non-positive raises `ValueError` |
| `test_model_no_longer_validates_tokens` | M1 | `SkillDefinition(token_count=5000, ...)` constructs |
| `test_discover_collects_rejects` | M2 | over-limit skill → `token_limit` reject with counts; missing `triggers` → `invalid`; one warning each; valid skills still returned |
| `test_registry_and_loader_expose_rejects` | M2 | `SkillFileRegistry.rejects` and `load_into` → `record_rejects`; collisions recorded |
| `test_index_search_threshold_and_order` | M3 | stub embedder; below-threshold dropped; best first; rebuild replaces content |
| `test_router_budget_exclude_and_dedup` | M3 | budget skips a too-large best match and takes the next; `exclude` honoured; file wins over registry on same name; registry ties by usefulness |
| `test_router_fails_open` | M3 | embedder raising → `[]`, no exception |
| `test_search_skills_accepts_query_embedding` | M3 | embedding function not called when `query_embedding` is passed |
| `test_detect_trigger_matches_middleware` | M4 | hit, unknown trigger, mid-sentence, `/skills`, `/help`, empty registry |
| `test_resolver_sets_active_skill_and_strips` | M4 | active skill set; `question` stripped; routing excludes the triggered skill |
| `test_resolver_respects_preset_active_skill` | M4 | skill set by an integration is kept; no re-detection |
| `test_middleware_noop_when_skill_active` | M4 | `"/resumen /factura x"` activates only `resumen` |
| `test_layer_cacheable_flag` | M6 | `build_active_skill_layer(cacheable=True).cacheable is True`; default `False` |
| `test_blocks_merge_adjacent_cacheable` | M8 | runs merged; last cacheable segment separate; text preserved |
| `test_markers_on_last_four_blocks` | M8 | more than 4 cacheable blocks → exactly 4 markers, on the last 4 |
| `test_skill_agent_layout_gets_marker_on_skill_body` | M8 | the measured 6-layer layout plus a skill body → marker on the body, ≤ 4 markers |
| `test_skill_turn_for_without_mixin` | M7 | plain bot returns `(question, "")` |
| `test_skill_turn_for_fails_open` | M7 | `_resolve_skill_turn` raising → `(question, "")` |

### Integration Tests
| Test | Description |
|---|---|
| `test_plain_question_has_index_only` | probe agent: `<available_skills>` in the prompt, no skill marker |
| `test_trigger_without_pipeline` | agent with `_prompt_pipeline is None`: `/resumen x` puts only that body in the prompt and sends `x` to the input pipeline |
| `test_next_request_clean` | second request carries no skill body |
| `test_mid_sentence_trigger_ignored` | `"hazme un /resumen"` activates nothing |
| `test_ask_stream_honours_trigger` | same as above through `ask_stream()` with a stub client |
| `test_load_report_lists_over_limit_skill` | probe tree plus a 1600-token skill → reported with reason and counts |
| `test_agent_limit_override` | `skill_max_tokens=2000` loads that skill |
| `test_routing_off_by_default` | no `<relevant_skills>` block, embedder never called |
| `test_routing_injects_full_body` | stub embedder: related question injects the file skill body in the tail; unrelated injects nothing |
| `test_routing_respects_tenant_view` | tenant A never receives tenant B's skill |
| `test_trigger_cacheable_segment` | `prompt_caching=True`, `skill_trigger_cacheable=True` → last system segment is the body and is cacheable; switch off → not cacheable |
| `test_canonical_question_untouched` | conversation memory stores the original `/resumen x` |
| live: `test_related_question_loads_skill` | Gemini 3.8 Flash calls `load_skill` and the answer carries the skill marker |
| live: `test_unrelated_question_loads_nothing` | no `load_skill` call, no marker |
| live: `test_anthropic_repeat_trigger_reads_cache` | same trigger twice within the cache window → cache-read input tokens > 0 on the second response |

### Validation Contract

tests:
- packages/ai-parrot/tests/skills/test_token_limit.py
- packages/ai-parrot/tests/skills/test_load_report.py
- packages/ai-parrot/tests/skills/test_routing.py
- packages/ai-parrot/tests/skills/test_turn_resolver.py
- packages/ai-parrot/tests/unit/test_skill_turn_wiring.py
- packages/ai-parrot/tests/integration/test_skill_on_demand.py
- packages/ai-parrot/tests/test_prompt_caching_claude.py
- packages/ai-parrot/tests/unit/test_skill_definition.py
- packages/ai-parrot/tests/unit/test_skill_trigger_middleware.py
- packages/ai-parrot/tests/unit/test_skill_active_request_local.py
- packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py
- packages/ai-parrot/tests/unit/test_skill_tenant_prompt_layers.py
- packages/ai-parrot/tests/unit/test_skill_tenant_hardening.py
- packages/ai-parrot/tests/integration/test_skill_system.py
- packages/ai-parrot/tests/integration/test_skill_tenant_isolation.py
- packages/ai-parrot/tests/skills/test_parser_lazy_encoding.py
- packages/ai-parrot/tests/skills/test_skill_owner_field.py
markers: none

> The live suite, `packages/ai-parrot/tests/integration/test_skill_on_demand_live.py`
> (marker `live`), calls real providers and is deliberately not part of this contract.

### Test Data / Fixtures
```python
@pytest.fixture
def stub_embedder():
    """Deterministic embedder: maps known phrases to fixed unit vectors so cosine
    scores are exact; counts calls."""

@pytest.fixture
async def probe_agent(tmp_path, stub_embedder):
    """build_probe_agent(tmp_path, skill_embedding_model=stub_embedder), configured,
    with a stub LLM client that records system prompt and user prompt."""

@pytest.fixture
def oversized_skill(tmp_path):
    """A skill file whose body measures about 1600 tokens with cl100k_base."""
```

The probe module is loaded by path (`importlib.util.spec_from_file_location`)
from `<repo root>/examples/skills/probe_agent.py`; `examples/` is not a package.

---

## 5. Acceptance Criteria

> This feature is complete when ALL of the following are true:

- [ ] Every test file in the §4 Validation Contract passes.
- [ ] A skill body of up to 1500 tokens loads with default settings; 1501 is rejected.
- [ ] `SKILL_MAX_TOKENS` in the environment changes the limit for every agent; `skill_max_tokens` on an agent overrides it for that agent and its tenant trees.
- [ ] No per-skill frontmatter key and no per-tenant setting changes the limit.
- [ ] Each rejected skill produces exactly one warning containing its name or path, the reason, and for size rejects the measured tokens and the limit.
- [ ] `skill_load_report()` returns loaded names and rejects after `configure()`, and reflects hot-added learned skills and tenant reloads.
- [ ] The Studio skill-file validation still returns a readable message for an over-limit body (`"Skill body exceeds 1500 token limit (N tokens)"`).
- [ ] On an agent whose `_prompt_pipeline` is `None`, a message starting with `/trigger` injects that skill's body and no other, in `ask()` and in `ask_stream()`.
- [ ] The trigger is stripped only from the text sent to the model; events and conversation memory keep the original message.
- [ ] The request after a triggered one carries no skill body.
- [ ] A skill preset by an integration (Telegram, MS Teams) is preserved and not re-detected.
- [ ] The `skill_active` layer stays at priority 90 and is the last system-prompt layer.
- [ ] With `skill_trigger_cacheable=False` (default) the layer is not cache-eligible; with `True` and `prompt_caching=True` it is.
- [ ] `_segments_to_anthropic_blocks` never emits more than 4 `cache_control` blocks, preserves the full system text and its order, and for a skill agent with an active trigger places a marker on the skill body.
- [ ] `skill_registry_inject_context` defaults to `False`; with it off no embedding is computed during a request and no `<relevant_skills>` block appears.
- [ ] With routing on, a related question injects the full body of the matching file skill in the non-cached tail; DB-registry matches are injected with their content.
- [ ] Routing orders by cosine similarity, applies `skill_routing_threshold`, honours `skill_registry_max_context_skills` and `skill_registry_max_context_tokens`, never truncates a body, and never injects the skill that was triggered.
- [ ] A tenant-bound request is never routed to another tenant's skill.
- [ ] Any routing failure (no embedding model, embedder error) leaves the request working with no injected content.
- [ ] `examples/skills/probe_agent.py` and its two skills exist and are tracked; the agent is not registered in the server.
- [ ] The live suite passes when run with `-m live` and both provider keys present, and each test skips cleanly when its key is missing.
- [ ] Documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
- [ ] `ruff check` passes on every touched file; `parrot/clients/base.py` is not modified.
- [ ] A ledger issue for the prompt-layer ordering exists with `--discovered-from spec:FEAT-910`.

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> This section is the single source of truth for what exists in the codebase.
> Implementation agents MUST NOT reference imports, attributes, or methods
> not listed here without first verifying they exist via `grep` or `read`.

Paths are relative to `packages/ai-parrot/src/` unless they start with
`packages/`, `examples/` or `wiki/`. Verified against `af4a380c61` (dev).

### Verified Imports
```python
from parrot.skills import SkillRegistryMixin, SkillRegistryHooks   # verified: parrot/skills/__init__.py:76-77
from parrot.skills import SkillView, TenantTreeReport, current_active_skill, set_active_skill  # verified: parrot/skills/__init__.py:68-72
from parrot.skills.models import SkillDefinition, SkillSearchResult, SkillCategory, Skill      # verified: parrot/skills/models.py:68, :266
from parrot.skills.parsers import parse_skill_file, parse_skill_directory, discover_skills_in_dir, _count_tokens  # verified: parsers.py:69, :155, :185, :55
from parrot.skills.file_registry import SkillFileRegistry          # verified: file_registry.py:17
from parrot.skills.loader import SkillsDirectoryLoader             # verified: loader.py:54 (__init__)
from parrot.skills.store import SkillRegistry, create_skill_registry  # verified: mixin.py:22 imports both
from parrot.skills.middleware import create_skill_trigger_middleware  # verified: middleware.py:21
from parrot.skills.prompt import build_active_skill_layer, render_skills_prompt_layer  # verified: prompt.py:153, :30
from parrot.skills.tenancy import current_active_skill, set_active_skill, enter_active_skill_scope, exit_active_skill_scope  # verified: tenancy.py:115, :125, :139, :149
from parrot.bots.agent import BasicAgent                           # verified: parrot/bots/agent.py:41
from parrot.bots.middleware import PromptMiddleware, PromptPipeline  # verified: used by tests/integration/test_skill_system.py:18
from parrot.bots.prompts import PromptLayer, RenderPhase           # verified: parrot/skills/prompt.py:25
from parrot.bots.prompts.segments import CacheableSegment          # verified: parrot/bots/prompts/segments.py:19
```

### Existing Class Signatures
```python
# parrot/skills/models.py
class SkillDefinition(BaseModel):                       # line 68
    name: str; description: str; triggers: list[str]
    template_body: str                                  # line 82
    token_count: int                                    # line 83
    file_path: Path                                     # line 84
    assets_dir: Path | None                             # line 85
    MAX_TOKENS: ClassVar[int] = 1000                    # line 102
    def validate_token_count(cls, v: int) -> int        # line 106 (field_validator, classmethod)
@dataclass
class SkillSearchResult:                                # line 266
    skill: Skill; content: str
    similarity_score: float; relevance_score: float     # relevance = 0.7*similarity + 0.3*(usefulness/10)

# parrot/skills/parsers.py
def _count_tokens(text: str) -> int                     # line 55 (cl100k_base, lazy encoder)
def parse_skill_file(file_path: Path) -> SkillDefinition          # line 69; ValueError when 'triggers' key absent
def parse_skill_directory(skill_dir: Path) -> SkillDefinition     # line 155
def discover_skills_in_dir(directory: Path, logger: logging.Logger = _LOGGER,
                           exclude_names: Iterable[str] = ()) -> List[SkillDefinition]   # line 185
#   line 229: logger.warning("Failed to parse skill at %s: %s", entry, exc)

# parrot/skills/file_registry.py
class SkillFileRegistry:                                # line 17
    def __init__(self, skills_dir: Path, learned_dir: Optional[Path] = None) -> None   # line 29
    async def load(self) -> None                        # line 41
    def _scan_dir(self, directory: Path, exclude_subdir: Optional[str] = None) -> List[SkillDefinition]  # line 65
    def _register(self, skill: SkillDefinition) -> None # line 86 (logs errors on name / trigger collision)
    def get(self, trigger: str) -> Optional[SkillDefinition]         # line 108
    def get_by_name(self, name: str) -> Optional[SkillDefinition]    # line 119
    def add(self, skill: SkillDefinition) -> None       # line 130
    def list_skills(self) -> List[SkillDefinition]      # line 138

# parrot/skills/loader.py
class SkillsDirectoryLoader:
    def __init__(self, paths: List[Path], logger: Optional[Logger] = None) -> None   # line 54
    async def discover(self) -> List[SkillDefinition]   # calls discover_skills_in_dir at line 77
    async def load_into(self, registry: SkillFileRegistry) -> int

# parrot/skills/store.py
class SkillRegistry:                                    # line 126
    async def configure(self, extraction_llm: Any | None = None, embedding_model: Any | None = None) -> None  # line 202
    async def _embed(self, text: str) -> np.ndarray     # line 259 (sync model.encode inside; or awaits a callable)
    async def search_skills(self, query: str, category: SkillCategory | None = None,
                            tags: list[str] | None = None, include_deprecated: bool = False,
                            max_results: int = 5) -> list[SkillSearchResult]   # line 554; embeds at line 582
    async def get_relevant_skills(self, query: str, max_skills: int = 3, max_tokens: int = 2000) -> str  # line 778

# parrot/skills/tenancy.py
class TenantTreeReport                                   # line 156
class SkillView:                                         # line 167
    def __init__(self, global_registry: SkillFileRegistry, tenant_registry: Optional[SkillFileRegistry] = None,
                 *, tenant: Optional[str] = None, logger: Optional[logging.Logger] = None) -> None
    def compose(self) -> "SkillView"                     # line 193
    def get(self, trigger: str) -> Optional[SkillDefinition]         # line 279
    def get_by_name(self, name: str) -> Optional[SkillDefinition]    # line 283
    def list_skills(self) -> List[SkillDefinition]       # line 287

# parrot/skills/mixin.py
class SkillRegistryMixin:                                # line 47
    skill_registry_inject_context: bool = True           # line 79
    skill_registry_max_context_skills: int = 3           # line 81
    skill_registry_max_context_tokens: int = 1500        # line 82
    skill_prompt_max_entries: Optional[int] = None       # line 93
    tenant_based: bool = False                           # line 110
    def current_skill_view(self, tenant: Optional[str] = None) -> Optional[SkillView]        # line 165
    async def _load_tenant_skill_trees(self, agent_root: Path) -> Dict[str, TenantTreeReport] # line 207
    async def _after_tenant_reload(self, reports: Dict[str, TenantTreeReport]) -> None        # line 277
    async def _configure_skill_registry(self) -> None    # line 313; `await self._skill_registry.configure()` at line 337
    def _current_store_registry(self, tenant: Optional[str] = None) -> Optional[SkillRegistry]  # line 377
    async def _configure_skill_file_registry(self) -> None   # line 384
    def _install_skill_prompt_layers(self) -> None       # line 518
    def _recompose_skill_views(self) -> None             # line 582
    async def save_learned_skill(self, name, content, description, triggers, category="general")  # line 590
    async def get_skill_context(self, query: str, max_skills=None, max_tokens=None, tenant=None) -> str  # line 693
class SkillRegistryHooks                                 # line 834 — no caller

# parrot/skills/prompt.py
def build_active_skill_layer(priority: int = 90) -> PromptLayer    # line 153; cacheable=False at line 161

# parrot/bots/prompts/segments.py
@dataclass(frozen=True)
class CacheableSegment:                                  # line 19
    text: str; cacheable: bool; ttl_hint: Optional[Literal["short", "long"]] = None

# parrot/bots/abstract.py
#   line 448:  self._prompt_pipeline: PromptPipeline = None
#   line 630:  self._prompt_caching: bool = kwargs.get("prompt_caching", False)
#   line 1702: build_segments() is used when _prompt_caching
#   line 3321: async def _run_input_pipeline(self, question, user_id, session_id, method, _trusted_source=False) -> PipelineOutcome
#   line 4499-4517: create_system_prompt reads the active skill, adds the layer once (line 4501), clears it in `finally`

# parrot/bots/base.py
async def _on_pre_ask(self, question, user_id=None, session_id=None, **kwargs) -> str   # line 1057
async def ask(...)          # line 1247; skill scope 1319; tenant bind 1332-1334; input pipeline 1382-1388;
                            # prompt_for_llm 1406; episodic merge 1551-1552; create_system_prompt 1577
async def ask_stream(...)   # line 2082; skill scope 2128; tenant bind 2134-2136; input pipeline 2192-2198;
                            # prompt_for_llm 2204; memory_context → user_context 2263-2264; create_system_prompt 2285

# parrot/bots/data.py
async def ask(self, question: str, ...)   # line 1480; no input pipeline, no skill scope;
                                          # episodic merge 1653-1654; create_system_prompt 1658; "prompt": question at 1715

# packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py
def _segments_to_anthropic_blocks(self, segments: list) -> list   # line 397; MAX_CACHE_BLOCKS = 4 at line 413;
                                                                  # marks the FIRST 4 cacheable segments
```

Measured prompt layout of a `SkillRegistryMixin + BasicAgent` with
`prompt_caching=True` (priority, layer, cache-eligible): 10 `identity` yes ·
15 `pre_instructions` yes (empty) · 20 `security` yes · 30 `knowledge` no ·
40 `user_session` no · 45 `available_skills` yes · 50 `tools` yes · 60 `output`
no · 65 `agent_behavior` yes · 70 `behavior` yes · 90 `skill_active` no.

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `resolve_skill_max_tokens` | `parrot.conf.SKILL_MAX_TOKENS` | lazy import | `parrot/conf.py:190` (neighbour line) |
| `discover_skills_in_dir(..., rejects=)` | `SkillFileRegistry._scan_dir` | call | `parrot/skills/file_registry.py:80` |
| `discover_skills_in_dir(..., rejects=)` | `SkillsDirectoryLoader.discover` | call | `parrot/skills/loader.py:77` |
| `SkillRoutingIndex` | `SkillRegistry.embed_text` | `EmbedFn` | `parrot/skills/store.py:259` (`_embed`) |
| `SkillRouter` | `SkillRegistry.search_skills` | call with `query_embedding` | `parrot/skills/store.py:554` |
| `SkillTurnResolver` | `set_active_skill` / `current_active_skill` | call | `parrot/skills/tenancy.py:125`, `:115` |
| `SkillRegistryMixin._resolve_skill_turn` | `current_skill_view`, `_current_store_registry` | providers | `parrot/skills/mixin.py:165`, `:377` |
| `BaseBot._skill_turn_for` | `SkillRegistryMixin._resolve_skill_turn` | `getattr` | pattern at `parrot/bots/base.py:1332` |
| `_skill_question` | `_run_input_pipeline(question=...)` | argument | `parrot/bots/base.py:1382`, `:2192` |
| routed context | `memory_context` | string append | `parrot/bots/base.py:1551`, `:2263`; `parrot/bots/data.py:1653` |
| `build_active_skill_layer(cacheable=)` | `create_system_prompt` | call | `parrot/bots/abstract.py:4501` |

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.conf.SKILL_MAX_TOKENS`~~ — added by Module 1
- ~~`parrot.skills.resolver`, `parrot.skills.routing`~~ — added by Modules 4 and 3
- ~~`SkillRegistry.embed_text`~~ — only the private `_embed` exists
- ~~`query_embedding` parameter of `search_skills`~~ — added by Module 3
- ~~`SkillFileRegistry.rejects` / `max_tokens`~~, ~~`SkillsDirectoryLoader` reject tracking~~ — added by Module 2
- ~~a caller of `get_skill_context` or `SkillRegistryHooks.pre_ask_hook`~~ — none; this feature does not add one (routing goes through the resolver)
- ~~`_on_pre_ask` override in `AgentMemoryMixin` or `SkillRegistryMixin`~~ — only the no-op at `parrot/bots/base.py:1057`
- ~~`_on_pre_ask` call in `ask_stream()`~~ — not called there
- ~~input guardrail pipeline or skill scope in `parrot/bots/data.py::ask`~~ — neither is present
- ~~a usefulness score on `SkillDefinition`~~ — only DB-registry `Skill` has `usefulness_score`
- ~~a singular `trigger:` frontmatter key~~ — the parser reads `triggers` only
- ~~a boundary / merge flag on `CacheableSegment`~~ — fields are `text`, `cacheable`, `ttl_hint`; do not add one
- ~~`examples/skills/`~~ — directory does not exist yet; `examples/**/*.py` is git-ignored (`.gitignore:21`)
- ~~`parrot.memory.skills` as the canonical package~~ — a legacy import path used by `tests/integration/test_skill_system.py`; new code imports `parrot.skills`
- ~~sticky / session-scoped active skill~~ — request-local only

### Edit Sites (Blueprint Anchors)

Verified against: `af4a380c61`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/conf.py` | MODIFY | `AGENTS_DIR = config.get("AGENTS_DIR", fallback=BASE_DIR.joinpath("agents"))` | `conf.py:190` | 1 |
| `packages/ai-parrot/src/parrot/skills/models.py` | MODIFY | `    MAX_TOKENS: ClassVar[int] = 1000` | `models.py:102` | 1 |
| `packages/ai-parrot/src/parrot/skills/models.py` | MODIFY | `    def validate_token_count(cls, v: int) -> int:` | `models.py:106` | 1 |
| `packages/ai-parrot/src/parrot/skills/parsers.py` | MODIFY | `def parse_skill_file(file_path: Path) -> SkillDefinition:` | `parsers.py:69` | 1 |
| `packages/ai-parrot/src/parrot/skills/parsers.py` | MODIFY | `def parse_skill_directory(skill_dir: Path) -> SkillDefinition:` | `parsers.py:155` | 1 |
| `packages/ai-parrot/src/parrot/skills/parsers.py` | MODIFY | `def discover_skills_in_dir(` | `parsers.py:185` | 1 |
| `packages/ai-parrot/src/parrot/skills/parsers.py` | MODIFY | `            logger.warning("Failed to parse skill at %s: %s", entry, exc)` | `parsers.py:229` | 1 |
| `packages/ai-parrot/src/parrot/skills/file_registry.py` | MODIFY | `        learned_dir: Optional[Path] = None,` | `file_registry.py:32` | 1 |
| `packages/ai-parrot/src/parrot/skills/file_registry.py` | MODIFY | `        return discover_skills_in_dir(` | `file_registry.py:80` | 1 |
| `packages/ai-parrot/src/parrot/skills/loader.py` | MODIFY | `    def __init__(` | `loader.py:54` | 1 |
| `packages/ai-parrot/src/parrot/skills/loader.py` | MODIFY | `            skills.extend(discover_skills_in_dir(base, logger=self._logger))` | `loader.py:77` | 1 |
| `packages/ai-parrot/src/parrot/skills/store.py` | MODIFY | `    async def _embed(self, text: str) -> np.ndarray:` | `store.py:259` | 1 |
| `packages/ai-parrot/src/parrot/skills/store.py` | MODIFY | `        query_embedding = await self._embed(query)` | `store.py:582` | 1 |
| `packages/ai-parrot/src/parrot/skills/routing.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/skills/resolver.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/skills/middleware.py` | MODIFY | `    async def transform(query: str, context: Dict[str, Any]) -> str:` | `middleware.py:55` | 1 |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `    skill_registry_inject_context: bool = True` | `mixin.py:79` | 1 |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `            reg = SkillFileRegistry(skills_dir=skills_dir, learned_dir=skills_dir / ".learned-disabled")` | `mixin.py:225` (in `_load_tenant_skill_trees`) and `mixin.py:261` (in `reload_tenant_skills`, 4 spaces deeper) | 2 |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `        await self._skill_registry.configure()` | `mixin.py:337` | 1 |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `            self._skill_file_registry = SkillFileRegistry(` followed by `                skills_dir=skills_dir,` (first) / `                    skills_dir=_tmp,` (second, deeper) | `mixin.py:415`, `mixin.py:456` | 2 |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `            loader = SkillsDirectoryLoader(` | `mixin.py:464` | 1 |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `    def _recompose_skill_views(self) -> None:` | `mixin.py:582` | 1 |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `            skill = parse_skill_file(file_path)` | `mixin.py:652` | 1 |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `    async def get_skill_context(` | `mixin.py:693` | 1 |
| `packages/ai-parrot/src/parrot/skills/__init__.py` | MODIFY | `    SkillRegistryHooks,` | `__init__.py:77` | 1 |
| `packages/ai-parrot/src/parrot/skills/prompt.py` | MODIFY | `def build_active_skill_layer(priority: int = 90) -> PromptLayer:` | `prompt.py:153` | 1 |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | `                self._prompt_builder.add(build_active_skill_layer())` | `abstract.py:4501` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `    async def _on_pre_ask(` | `base.py:1057` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                _tenant_token = _enter(tenant, ctx)` | `base.py:1334` (ask), `base.py:2136` (ask_stream) | 2 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `                question=question,` followed two lines below by `                method="ask",` (`base.py:1383`/`:1386`) or `                method="ask_stream",` (`base.py:2193`/`:2196`) | `base.py:1383`, `base.py:2193` | 10 (use the `method=` context) |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `            if episodic_context:` | `base.py:1551` | 1 |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | `            if memory_context:` followed by `                user_context = f"{user_context}\n\n{memory_context}" if user_context else memory_context` | `base.py:2263` | 2 (the other is at `base.py:941`, in `invoke`) |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `            if episodic_context:` | `data.py:1653` | 1 |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | `                    "prompt": question,` | `data.py:1715` | 1 |
| `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` | MODIFY | `    def _segments_to_anthropic_blocks(self, segments: list) -> list:` | `client.py:397` | 1 |
| `packages/ai-parrot/tests/test_prompt_caching_claude.py` | MODIFY | `    def test_max_4_cache_control_blocks(self):` | `test_prompt_caching_claude.py:45` | 1 |
| `packages/ai-parrot/tests/unit/test_skill_definition.py` | MODIFY | (unverified — check before use) | — | — |
| `packages/ai-parrot/tests/unit/test_skill_trigger_middleware.py` | MODIFY | (unverified — check before use) | — | — |
| `packages/ai-parrot/tests/skills/test_token_limit.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/skills/test_load_report.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/skills/test_routing.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/skills/test_turn_resolver.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/unit/test_skill_turn_wiring.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/integration/test_skill_on_demand.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/integration/test_skill_on_demand_live.py` | CREATE | — | — | — |
| `examples/skills/probe_agent.py` | CREATE | — | — | — |
| `examples/skills/probe_skills/resumen.md` | CREATE | — | — | — |
| `examples/skills/probe_skills/factura.md` | CREATE | — | — | — |
| `wiki/skills/skills.md` | MODIFY | ``` `global_only`, `suggestions`. The body must fit `SkillDefinition.MAX_TOKENS` ``` | `skills.md:70` | 1 |
| `wiki/outputs/infographic-recipes.md` | MODIFY | ``` `parrot.skills.loader.SkillsDirectoryLoader`. `SkillDefinition.MAX_TOKENS` ``` | `infographic-recipes.md:605` | 1 |
| `wiki/skills/skill-routing-and-caching.md` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

> Architecture decisions stay with the thinking model. A delegated
> implementation may only express a decision already recorded here and in
> the TASK's implementation blocks — it must never invent an API, choose a
> file, or resolve an open design question.

### Patterns to Follow
- Mixin-to-bot coupling is duck-typed: `BaseBot` reaches the mixin with
  `getattr(self, "_resolve_skill_turn", None)`, exactly as it reaches
  `_enter_skill_tenant` today. `parrot/bots/base.py` must not import
  `parrot.skills.mixin`.
- Every lookup goes through the per-request `SkillView`
  (`current_skill_view()`), never the raw global registry (FEAT-707).
- Mixin state is read with `self.__dict__.get(...)` where the host may have
  skipped the mixin `__init__` (same guard as `current_skill_view`).
- Pydantic v2 models for new structured data; `self.logger` / module logger,
  never `print`; Google-style docstrings and full type hints.
- The embedding call runs in a worker thread (`asyncio.to_thread`); routing is
  on the request path and must not block the event loop.
- Anthropic block merging lives entirely in
  `parrot/clients/anthropic/client.py`. `parrot/clients/base.py` and
  `CacheableSegment` are not changed.
- New `.py` files under `examples/` are added with `git add -f`
  (`.gitignore:21` ignores `examples/**/*.py`, 292 such files are tracked).
- Offline tests inject `skill_embedding_model` so no model weights are loaded.

### Known Risks / Gotchas
- **Anthropic layout change is global.** Every agent with `prompt_caching=True`
  on Anthropic sends fewer, larger system blocks. The text and its order are
  unchanged; the existing `test_max_4_cache_control_blocks` and neighbours in
  `tests/test_prompt_caching_claude.py` encode the old first-4 rule and must be
  rewritten, not deleted.
- **Cache gain is bounded.** With one-message triggers the body is reused only
  when the same trigger repeats within the cache window (5 minutes), and a
  first use is written to the cache at a surcharge on Anthropic. The switch is
  therefore opt-in and the docs must say when it pays off.
- **Per-request layers cap prefix reuse.** `knowledge` (30), `user_session`
  (40) and `output` (60) render in front of four stable layers. This feature
  does not fix it. Action: open a ledger issue
  (`wikitoolkit ledger open --kind tech_debt --severity minor
  --discovered-from spec:FEAT-910
  --about sym:packages/ai-parrot/src/parrot/bots/prompts/layers.py#LayerPriority`).
- **Removed model validator.** `SkillDefinition` no longer rejects by size.
  Any code constructing a `SkillDefinition` outside the parser gets no limit
  check; `tests/unit/test_skill_definition.py` asserts the old behaviour and
  must be updated.
- **Middleware and resolver both present.** A bot with a prompt pipeline still
  has the middleware. The resolver runs first; the middleware returns the
  query unchanged when a skill is already active, so `"/resumen /factura x"`
  activates only the first.
- **Reserved `/skills` and `/help`.** Legacy behaviour is that the listing text
  replaces the prompt sent to the model. Preserved as is; routing is skipped
  for those turns.
- **Data agent.** `parrot/bots/data.py::ask` has no input pipeline and no skill
  scope, so text triggers never worked there. After this feature they do, via
  the helper; `create_system_prompt` already clears the active skill in its
  `finally` block, so no scope leak is introduced.
- **Embedding model unavailable** (registry not configured, load failure):
  routing is disabled for the agent with one warning; requests proceed.
- **Routing error or timeout**: fail open, no injected content, debug log.
- **Trigger and routing pick the same skill**: injected once, by the trigger.
- **Budget smaller than the best match**: skipped, next candidate considered;
  never truncated.
- **`use_tools=False` requests**: the index layer is already removed; the
  triggered body and routed content still apply.
- **Hot-add and tenant reload**: routing indexes and the load report refresh in
  the same step that rebuilds views and prompt layers.
- **Unknown tenant**: falls back to the global view, as trigger lookup does.
- **Cap lowered below an existing skill**: rejected and reported at next load.
- **Caching on with a prefix under the provider minimum**: no cache is created;
  behaviour equals caching off.
- **Probe agent directories.** The mixin creates `AGENTS_DIR/{name}/skills`.
  `build_probe_agent` sets `_agents_dir` to a caller-supplied directory so
  tests and demos never write under the real `agents/`.
- **Live Gemini cache assertion is not possible**: with tools the Gemini client
  uses implicit caching only and creates no reusable `CachedContent`. The cache
  assertion runs on Anthropic.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| `tiktoken` | already pinned | body token count (`cl100k_base`) |
| `sentence-transformers` | already pinned | embeddings for routing; the registry's model is reused |
| `faiss-cpu` | already pinned | DB-registry vector search (unchanged) |
| `numpy` | already pinned | cosine index for file skills |
| `google-genai` | already pinned | probe agent on `gemini-3.8-flash`, through `GoogleGenAIClient` |
| `anthropic` | already pinned | live cache assertion, through `AnthropicClient` |

No new dependency is added.

---

## Decisions

```yaml
schema_version: 1
document_id: skill-token-limit-and-trigger-caching
entries:
  - id: skill-limit-enforced-by-parser
    statement: The skill body token limit is enforced by parse_skill_file with the effective limit resolved per agent, never by a SkillDefinition validator.
    relation: constrains
    about: [skills]
    targets: [file:packages/ai-parrot/src/parrot/skills/parsers.py, file:packages/ai-parrot/src/parrot/skills/models.py]
    contradicts: []
    supersedes: []
    rationale: "A class-level validator cannot see a per-agent or per-deployment setting; the limit was a fixed ClassVar of 1000."
    rejected_alternatives: ["per-skill frontmatter override", "per-tenant limit", "load over-limit skills with a warning"]
  - id: single-skill-turn-resolution
    statement: Trigger detection and question routing for a request run in one SkillTurnResolver step invoked from ask, ask_stream and the data agent, independent of any prompt pipeline.
    relation: requires
    about: [skills, bots]
    targets: [file:packages/ai-parrot/src/parrot/bots/base.py, file:packages/ai-parrot/src/parrot/bots/data.py, file:packages/ai-parrot/src/parrot/skills/middleware.py]
    contradicts: []
    supersedes: []
    rationale: "The trigger middleware was registered only when a bot already had a prompt pipeline, which ordinary agents never have; routing needs one shared token budget with the trigger."
    rejected_alternatives: ["create a prompt pipeline in the mixin when missing", "route through _on_pre_ask (not called by ask_stream)", "deliver skill bodies as synthetic tool results"]
  - id: active-skill-layer-stays-last
    statement: The skill_active prompt layer keeps priority 90 as the last system-prompt layer; cache eligibility is an opt-in flag and never a change of position.
    relation: constrains
    about: [skills]
    targets: [file:packages/ai-parrot/src/parrot/skills/prompt.py, file:packages/ai-parrot/src/parrot/bots/abstract.py]
    contradicts: []
    supersedes: []
    rationale: "Measured layout: moving the body in front of the per-request layers would strip caching from the stable layers that follow it."
    rejected_alternatives: ["place the body right after the configure-time layers", "sticky session-scoped skill activation"]
  - id: anthropic-markers-on-merged-trailing-blocks
    statement: AnthropicClient merges adjacent cache-eligible system segments into one block, keeps the final cache-eligible segment separate, and assigns its cache_control markers to the last four cache-eligible blocks.
    relation: constrains
    about: [clients]
    targets: [file:packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py]
    contradicts: []
    supersedes: []
    rationale: "Markers went to the first four cache-eligible segments; a skill agent has six, so later stable layers and the trailing skill body were never marked."
    rejected_alternatives: ["add a boundary flag to CacheableSegment", "reorder prompt layers in this feature", "mark only the last segment"]
  - id: skill-routing-opt-in-cosine
    statement: Question-based skill routing is off by default and ranks file skills and DB-registry skills together by plain cosine similarity under one token budget.
    relation: constrains
    about: [skills]
    targets: [file:packages/ai-parrot/src/parrot/skills/mixin.py, file:packages/ai-parrot/src/parrot/skills/store.py]
    contradicts: []
    supersedes: []
    rationale: "skill_registry_inject_context defaulted to True while inert; enabling it silently would add an embedding call and up to 1500 tokens to every request. File skills have no usefulness score, so the registry's combined relevance is not comparable."
    rejected_alternatives: ["on by default", "file skills always first", "combined relevance with a neutral usefulness for file skills", "inject only a load_skill hint"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:a574a88bcb8469b53016b5a0e5a680168a912baa3d4aa415017b98fcd81592ef evaluation_digest=sha256:adbc482a77e80102c1758e6fe2045612370dbcff0badee665a2e6515a05546c7 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: prompt-caching, skill-routing, test-agent, token-budget
- Targets resolved: 10/10
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "skills",
      "tools"
    ],
    "targets_resolved": 10,
    "targets_total": 10,
    "unmapped_tags": [
      "prompt-caching",
      "skill-routing",
      "test-agent",
      "token-budget"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:adbc482a77e80102c1758e6fe2045612370dbcff0badee665a2e6515a05546c7",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:a574a88bcb8469b53016b5a0e5a680168a912baa3d4aa415017b98fcd81592ef",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:931f6e9612c95b8ef03bc968ad8592fd03a45da3613ec0f362237c3e55146de1",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

> Questions that must be resolved before or during implementation.

- [x] Flow type and base branch — *Resolved in brainstorm*: feature on `dev`.
- [x] Default body cap — *Resolved in brainstorm*: 1500 tokens.
- [x] Where the cap is configurable — *Resolved in brainstorm*: deployment setting and per-agent attribute; no per-skill override.
- [x] Behaviour over the cap — *Resolved in brainstorm*: reject, with a visible warning and a load report.
- [x] Lifetime of a `/trigger` skill — *Resolved in brainstorm*: one message, as today.
- [x] Dead semantic routing — *Resolved in brainstorm*: wire it into `ask()`.
- [x] Routing population — *Resolved in brainstorm*: DB registry and file skills.
- [x] Routing activation — *Resolved in brainstorm*: opt-in; `skill_registry_inject_context` default becomes `False`.
- [x] Test agent form — *Resolved in brainstorm*: example agent under `examples/` plus a pytest suite that uses it; not registered in the server.
- [x] Where does the stable prefix end today? — *Resolved in brainstorm*: measured on a real agent; it ends at `security` (priority 20) because `knowledge` and `user_session` render before four stable layers.
- [x] Does moving the triggered body earlier change how models follow it? — *Resolved in brainstorm*: no longer applies; the body keeps its current last position.
- [x] Caching scope — *Resolved in brainstorm*: body stays last and becomes cache-eligible opt-in; the Anthropic client merges adjacent cache-eligible segments; layer reordering is a separate ledger issue.
- [x] Similarity threshold and scoring for routing — *Resolved in brainstorm*: plain cosine similarity for threshold and order in both populations; DB usefulness only breaks ties.
- [x] Routed file skill: full body or hint? — *Resolved in brainstorm*: full body, within the turn budget.
- [x] Per-tenant override of the cap? — *Resolved in brainstorm*: no; per agent and per deployment only.
- [x] `agents/odoo_agent/skills/*` — *Resolved in brainstorm*: fixed locally outside SDD (`trigger:` → `triggers:`); they load once the cap is 1500.
- [x] Live caching check on Gemini — *Resolved in brainstorm*: the cache assertion runs on Anthropic; Gemini covers on-demand loading and routing.
- [ ] Default value of `skill_routing_threshold`. 0.45 is provisional. The Module 9 task builds a small labelled set of question/skill pairs for the probe skills, runs it through the registry's embedding model, and sets the default to a value that separates related from unrelated questions; the chosen value and the measured scores go into `wiki/skills/skill-routing-and-caching.md` — *Owner: implementer of Module 9*

---

## 9. Design Research Cross-Check

> Independent design opinion from the `codex` seat over the **accepted exploration
> doc** (never over this spec). Status: skipped (exploration document status is `exploration`, not `accepted`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/skills/skills.md` — update: body cap is 1500 by default and configurable (`SKILL_MAX_TOKENS`, `skill_max_tokens`); rejects and `skill_load_report()`; trigger detection no longer needs a prompt pipeline.
  - `wiki/skills/skill-routing-and-caching.md` — create: the per-turn resolver; opt-in routing (switch, threshold, budget, ranking, full-body injection, tenant isolation, failure behaviour); trigger caching (switch, when it pays off, Anthropic block layout, why Gemini needs nothing); measured prompt layout and the known limit from per-request layers; the probe agent and how to run the offline and live suites; measured threshold scores.
  - `wiki/outputs/infographic-recipes.md` — update: the sentence that states the 1000-token cap.
- **API modules**:
  - `parrot.skills.resolver`
  - `parrot.skills.routing`

---

## Worktree Strategy

- **Isolation**: one feature worktree for FEAT-910; the `sdd-coder` engine
  gives each task its own sub-worktree inside it.
- **Module dependency graph**:
  - M2 → M1: M2 uses `SkillLoadReject`, `SkillTokenLimitError` and the
    `max_tokens` parameter of `parse_skill_file`.
  - M4 → M3: `resolver.py` imports `SkillRouter`, `RoutedSkill`,
    `render_routed_skills` from `routing.py`.
  - M5 → M1, M2, M3, M4: the mixin constructs registries with the limit,
    builds routing indexes and the resolver.
  - M7 → M5: the request path calls `_resolve_skill_turn`; its tests need it.
  - M9 → M5, M6, M7, M8: the suites exercise all of them.
  - M10 → M9: documents the measured threshold.
  - M1, M3, M6 and M8 have no incoming edge from each other and run
    concurrently.
- **Shared files**: `parrot/skills/parsers.py` is modified by M1 and M2
  (serialized by the M2 → M1 edge). No other file is touched by more than one
  module.
- **Exclusive resources**: none. No lockfile, migration or native rebuild.
- **Cross-feature dependencies**: none. `gemini-3.8-flash` is already on
  `dev`; `feat/google-genai-3-gemini-4` touches the Google client only and
  this feature does not modify it.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-11-30 | Jesus Lara | Initial draft from the accepted-option brainstorm (Option B) |
