---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-client-google, ai-parrot-client-anthropic]
tags: [skills, prompt-caching, skill-routing, token-budget, test-agent]
---

# Brainstorm: Skill token limit, /trigger caching and question-routed skill loading

**Date**: 2026-11-30
**Author**: Jesus Lara
**Status**: exploration
**Recommended Option**: B

---

## Problem Statement

File-based skills (`parrot/skills/`) are meant to be loaded on demand, so their
bodies cost tokens only when a turn needs them. A verification run on
2026-11-30 (a real `SkillRegistryMixin + BasicAgent` on Gemini, 14 checks, 13
passed) confirmed the core mechanism works, and exposed five gaps:

1. **The body cap is hard-coded and too tight.** `SkillDefinition.MAX_TOKENS`
   is a `ClassVar` fixed at 1000. Of the 12 agent skills that load today, 4 sit
   between 915 and 985 tokens. A skill over the cap is dropped at load with a
   log line and no other signal; the agent starts without it.
2. **A `/trigger` skill body is never cache-eligible.** The `skill_active`
   layer is `phase=REQUEST`, `cacheable=False`, priority 90. Its body is paid in
   full on every request that uses it. Measurement (see Code Context) showed
   that flipping the flag alone changes nothing: the Anthropic client marks only
   the first 4 cache-eligible segments and a skill agent already has 6, and
   Gemini ignores the flag whenever the request carries tools.
3. **The `/trigger` text middleware is not registered on an ordinary agent.**
   The mixin adds it only when the bot already has a prompt pipeline, and
   `AbstractBot._prompt_pipeline` starts as `None`; only `bots/search.py`
   creates one. Telegram and MS Teams set the active skill themselves, so the
   gap hits every other entry point (HTTP / chat handlers, direct `ask()`).
4. **Question-based routing exists but is dead code.** `get_skill_context()`
   and `SkillRegistryHooks.pre_ask_hook()` have no caller, so
   `skill_registry_inject_context`, `skill_registry_max_context_skills` and
   `skill_registry_max_context_tokens` do nothing. It also covers only the
   DB-backed registry, never the file skills. Today the only question-driven
   path is the model choosing to call `load_skill` after reading the
   `<available_skills>` index.
5. **Nothing exercises the real path.** The 28 existing skill tests use a
   `MagicMock` bot and build the prompt layer by hand; none goes through
   `create_system_prompt()` or a live model.

Affected: agent authors (skills silently missing, bodies trimmed to fit), and
operators (token cost of triggered skills, no way to tune the cap).

## Constraints & Requirements

Decisions taken with the user during discovery:

- Body cap becomes configurable, **default 1500**, at two levels: deployment
  (environment / `parrot.conf`) and per agent (mixin attribute). No per-skill
  frontmatter override.
- A skill over the cap is still **rejected**, but visibly: a warning naming the
  skill, its token count and the cap, and an entry in a load report that can be
  inspected after `configure()`.
- A `/trigger` skill stays **one-message**: active for the request that carries
  the trigger, gone on the next. No sticky/session activation.
- Question-based routing is **wired into `ask()`** over **both** populations:
  the DB-backed registry and the file skills.
- Question-based routing is **opt-in, default off**. `skill_registry_inject_context`
  changes its default from `True` to `False`, so no existing agent changes cost
  or latency on upgrade.
- A **test agent** (`SkillRegistryMixin + BasicAgent`, `gemini-3.8-flash`) is
  one of the tasks, delivered as an example agent under `examples/` plus a
  pytest suite that imports it. It is not registered in the server.
- **Caching scope**: the triggered body stays the last prompt layer and becomes
  cache-eligible opt-in; the Anthropic client is changed so that body can
  receive a cache marker. Reordering the per-request layers behind the stable
  ones is out of scope and tracked separately.
- **Routing injects the full body** of a matched file skill, not a hint.
- **Routing ranks by plain cosine similarity** across both populations; the DB
  registry's usefulness score only breaks ties.
- **No per-tenant cap**: tenant trees use their agent's effective limit.
- **Live suite**: Gemini for on-demand loading and routing, plus one Anthropic
  test for the cache assertion; each skips when its key is missing.

Technical constraints:

- Provider caching is opt-in per bot (`prompt_caching=False` by default) and is
  prefix-based on every provider. A cache-eligible flag on a late segment saves
  nothing unless everything before it is byte-stable.
- Gemini explicit `CachedContent` needs at least 4096 cacheable tokens and is
  skipped whenever the request carries tools; a skill-enabled agent always
  carries `load_skill`, so on Gemini only implicit prefix caching applies.
- Anthropic allows at most 4 `cache_control` blocks per request. The client
  spends them on the first 4 cache-eligible segments in priority order.
- `parrot/clients/base.py` must not be modified without prior discussion. The
  Anthropic change stays inside `parrot/clients/anthropic/client.py`.
- Tenant isolation (FEAT-707) must hold: routing and trigger lookup go through
  the per-request `SkillView`, never the raw global registry.
- No new runtime dependency; the embedding model the DB registry already loads
  is reused.

---

## Options Explored

### Option A: Five independent point fixes

Treat each gap in isolation with the smallest change that closes it.

- Cap: read a `parrot.conf` value and a mixin attribute, pass the effective
  limit into the parser; log a warning on reject.
- Caching: flip the `skill_active` layer to `cacheable=True`, keep priority 90.
- Trigger: create a `PromptPipeline` in the mixin when the bot has none.
- Routing: override `_on_pre_ask()` in the mixin to call the existing
  `get_skill_context()`, plus a second ad-hoc embedding list for file skills.
- Test agent as specified.

✅ **Pros:**
- Smallest diff; each fix is reviewable alone and can ship separately.
- No new concepts for agent authors.

❌ **Cons:**
- The caching change is close to a no-op. At priority 90 the body follows the
  knowledge, user-session and other per-request layers, so the prefix before it
  changes on almost every request and the cached body is rarely reused.
- Two unrelated skill-selection code paths per turn (trigger middleware,
  routing hook) with no shared token budget: a turn can receive a triggered
  body plus routed bodies and exceed any sensible cost.
- `_on_pre_ask()` runs in `ask()` only, so routing would silently not apply to
  `ask_stream()`.
- File skills get a parallel embedding index that duplicates what the registry
  already does.

📊 **Effort:** Low

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `tiktoken` | body token count | already used by `parsers.py` (`cl100k_base`) |
| `sentence-transformers` | query/skill embeddings | already loaded by `SkillRegistry.configure()` |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/skills/models.py` — `SkillDefinition.validate_token_count`
- `packages/ai-parrot/src/parrot/skills/prompt.py` — `build_active_skill_layer`
- `packages/ai-parrot/src/parrot/skills/mixin.py` — `get_skill_context`, `_configure_skill_file_registry`
- `packages/ai-parrot/src/parrot/bots/base.py` — `_on_pre_ask` hook

---

### Option B: One per-turn skill resolution step with a cache-aware prompt slot

Introduce a single step, run once per request for both `ask()` and
`ask_stream()`, that decides which skill bodies this turn gets and where they
go in the prompt.

- **Selection.** Inputs: the user message and the current `SkillView`. An
  explicit `/trigger` always wins. When routing is enabled, the message is
  embedded once and matched against a unified index (file-skill descriptions
  and the DB registry); matches below a similarity threshold are discarded.
  One token budget covers everything selected for the turn; a routed skill
  that duplicates the triggered one is dropped.
- **Trigger detection always runs.** It moves out of the optional prompt
  pipeline into this step, so it no longer depends on the bot having a
  pipeline. The existing middleware stays for bots that do have one and both
  write the same request-local state.
- **Placement.** The triggered body stays the last layer of the system prompt
  (priority 90), where it cannot invalidate anything before it, and is marked
  cache-eligible when the agent enables it. The Anthropic client merges
  adjacent cache-eligible segments into one block before spending its 4
  markers, so the trailing skill body gets one. Repeating the same `/trigger`
  within the cache window then reuses the body; a different or absent trigger
  still reuses everything before it. Routed bodies vary per question, so they
  go after it in the non-cached tail. (An earlier draft moved the body in
  front of the per-request layers; measurement showed that would strip caching
  from the four stable layers that follow, so it was dropped.)
- **Cap.** The effective limit is resolved once (agent attribute, else
  deployment setting, else 1500) and applied by the loader; rejects are
  collected in a load report next to the tenant reports that already exist.
- **Test agent** verifies all of the above, including cached-token counters
  reported by the provider.

✅ **Pros:**
- Caching that can actually hit on Anthropic, and no regression on Gemini,
  whose implicit prefix caching already benefits from the body being last.
- The triggered body keeps its current position, so skill behaviour does not
  change.
- One selection path, one budget, one place to enforce tenant isolation.
- Fixes the missing-pipeline gap as a consequence of the design.
- Routing applies to streaming as well.
- The dead flags become real and keep their names.

❌ **Cons:**
- Touches the request path of `AbstractBot` / `BaseBot`, which every agent
  uses; needs careful regression coverage.
- Merging adjacent cache-eligible segments changes the Anthropic system
  blocks for every agent with `prompt_caching=True`, not only skill agents.
- The cache gain stays capped by the per-request layers that sit in the middle
  of the prompt; that ordering is not fixed here.
- Routing quality depends on skill descriptions and one threshold; a poor
  description means a skill is never routed, or is routed too often.
- More to design and review than Option A.

📊 **Effort:** Medium

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `tiktoken` | body token count | already a dependency |
| `sentence-transformers` | embeddings for the unified index | already loaded by the registry; no second model |
| `faiss-cpu` | DB-registry vector search | already used by `SkillRegistry` |
| `google-genai` | test agent on `gemini-3.8-flash` | via `GoogleGenAIClient`, never called directly |
| `anthropic` | live cache assertion | via `AnthropicClient`; reports cache-read input tokens |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/skills/tenancy.py` — `SkillView`, `set_active_skill`, `current_active_skill`, `enter_active_skill_scope`
- `packages/ai-parrot/src/parrot/skills/store.py` — `SkillRegistry._embed`, `search_skills`, `get_relevant_skills`
- `packages/ai-parrot/src/parrot/skills/prompt.py` — `build_active_skill_layer`, `render_skills_prompt_layer`
- `packages/ai-parrot/src/parrot/bots/prompts/builder.py` — `PromptBuilder.build_segments`
- `packages/ai-parrot/src/parrot/skills/parsers.py` — `discover_skills_in_dir`, `parse_skill_file`
- `packages/ai-parrot/src/parrot/skills/mixin.py` — `TenantTreeReport` plumbing, `_install_skill_prompt_layers`
- `packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py` — `_segments_to_anthropic_blocks`

---

### Option C: Skill bodies delivered as pre-loaded tool results

Stop putting skill bodies in the system prompt at all. When a turn needs a
skill (explicit `/trigger` or a routing match), the framework prepends a
synthetic `load_skill` call and its result to the turn, exactly as if the model
had asked for it. The system prompt is then identical for every request.

✅ **Pros:**
- Maximum cache stability: the whole system prompt is reusable on every
  request, with or without a skill.
- One delivery mechanism for all three activation paths (trigger, routing,
  model-initiated `load_skill`).
- No prompt-layer ordering questions.

❌ **Cons:**
- The body itself is never cached; it is paid as ordinary input each time.
  This does not deliver what was asked for (cached trigger bodies).
- Instructions arriving as a tool result carry less authority than system
  instructions; skills that set output format may be followed less reliably.
- Synthetic tool-call/result pairs must be shaped per provider, which means
  work in the history formatting of the clients and likely in
  `clients/base.py`.
- Breaks with `use_tools=False` requests, where no tool messages are allowed.
- A synthetic turn would be persisted in conversation memory unless excluded.

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| — | no new packages | provider message shaping in existing clients |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/skills/tools.py` — `SkillFileToolkit.load_skill`
- `packages/ai-parrot/src/parrot/memory/render.py` — `HistoryMessage`, `render_history`

---

## Recommendation

**Option B** is recommended because:

- It is the only option where caching the triggered body pays off. Option A
  sets a flag that no client currently honours for the last segment, and
  Option C gives up caching the body altogether.
- Wiring routing over two populations (the user's decision) needs a shared
  budget and deduplication against the triggered skill. Option A would add
  that later as a second pass; Option B has it from the start.
- The missing-pipeline bug and the `ask_stream()` gap disappear as part of the
  design instead of needing their own patches.

What is traded off: a larger change on the request path, and a change to how
the Anthropic client lays out cache markers for every caching agent. Both are
bounded by keeping caching and routing opt-in, so an agent that enables
neither sees only the configurable cap, the visible reject warning and the
always-on trigger detection.

Realistic expectation for the caching gain, to be stated in the spec: with
one-message triggers the body is reused only when the same trigger repeats
within the cache window (5 minutes by default), and on Anthropic a first use
is written to the cache at a surcharge. The gain is real for agents whose
users repeat a trigger in quick succession and small otherwise. The larger
saving, moving the per-request layers behind the stable ones, is deliberately
left to its own feature because it changes the prompt of every agent.

---

## Feature Description

### User-Facing Behavior

**Agent authors**

- A skill body may be up to 1500 tokens by default. The limit can be set for
  the whole deployment and overridden per agent.
- A skill over the limit, or otherwise unparseable, produces a warning with
  the skill name, the reason, the measured tokens and the limit. After
  `configure()` the agent exposes a load report listing every loaded and every
  rejected skill with its reason.
- `/trigger` at the start of a message works on any agent with the mixin,
  through any entry point, without the agent having to set up a pipeline.
- Two new opt-in switches on the agent: cache the triggered body, and route
  skills by question. With routing on, the author can set how many skills may
  be injected, the token budget and the similarity threshold.

**End users**

- No visible change when neither switch is on.
- With routing on, a question that matches a skill gets that skill's behaviour
  without typing the trigger.

**Operators**

- A debug line per request states which skills were selected, why (trigger or
  routing with score), and their token cost.

### Internal Behavior

1. **Load.** The effective cap is resolved (agent, then deployment, then
   1500) and handed to discovery. Each file yields either a skill or a reject
   record. Records for the global tree and each tenant tree are kept on the
   agent.
2. **Index.** When routing is enabled, each file skill's name, description and
   triggers are embedded with the registry's existing model, at configure time
   and again on hot-add (learned skills) and tenant reload. One index per
   view, so a tenant never matches another tenant's skills.
3. **Resolve (per request, `ask()` and `ask_stream()`).**
   - Detect a leading `/trigger`; on a hit, set the request-local active skill
     and strip the trigger from the question. Reserved `/skills` and `/help`
     keep their current behaviour.
   - If routing is on and the request allows tools-independent context, embed
     the question once, query the file index and the DB registry, drop matches
     under the threshold and the one equal to the triggered skill, then fill
     the budget in order of cosine similarity (both populations use the same
     embedding model, so the scale is shared; the DB registry's usefulness
     score only breaks ties).
4. **Place.** The triggered body renders where it does today, as the last
   layer; cache-eligible when the agent's switch is on and `prompt_caching` is
   enabled. Routed content renders after it as a `<relevant_skills>` block in
   the non-cached tail: the full body for a file skill, the registry's content
   for a DB skill.
5. **Anthropic cache markers.** Adjacent cache-eligible segments are merged
   into one block before markers are assigned, so the markers cover the whole
   stable prompt and the trailing skill body instead of being used up by the
   first four layers.
6. **Clean up.** Request-local state is cleared after the prompt is built, as
   today, so the next request starts with no active skill.

**Test agent**

- An example agent under `examples/` (`SkillRegistryMixin + BasicAgent`,
  model `gemini-3.8-flash`) with a small skill tree whose bodies carry unique
  marker strings. It is not registered in the server. `examples/**/*.py` is
  git-ignored (`.gitignore:21`) although 292 example files are tracked, so the
  new `.py` file is added with `git add -f`.
- A pytest suite that uses it in two tiers:
  - **Offline (always runs):** index present and no body for a plain question;
    `/trigger` injects only that body and strips the trigger; next request
    clean; mid-sentence trigger does not activate; an agent with no pipeline
    still honours the trigger; over-limit skill appears in the load report;
    limit override per agent and per deployment; routing off by default;
    routing on selects by a stubbed embedder and respects the budget; tenant
    isolation of routing; Anthropic system blocks for a skill agent carry a
    cache marker on the trailing skill body and never more than 4 markers.
  - **Live (`-m live`, skipped without a Google key):** a related question
    makes the model call `load_skill` and follow the skill; an unrelated
    question calls nothing. One further test runs the same agent on an
    Anthropic model (skipped without an Anthropic key) with caching on and
    asserts that repeating the same trigger reports cache-read input tokens on
    the second request.

### Edge Cases & Error Handling

- **Embedding model unavailable** (registry not configured, model failed to
  load): routing degrades to off for that request with one warning per agent;
  the request proceeds.
- **Routing error or timeout**: fail open, no injected content, debug log.
  Routing must never fail an `ask()`.
- **Trigger and routing pick the same skill**: injected once, in the trigger
  slot.
- **Budget smaller than the best match**: that match is skipped, the next one
  that fits is considered; nothing is truncated mid-body.
- **`use_tools=False` requests**: the `<available_skills>` index is already
  removed for these; the triggered body and routed content still apply since
  they need no tool.
- **Skill hot-added or tenant reloaded mid-session**: index and load report
  refresh in the same step that already rebuilds the views and prompt layers.
- **Unknown tenant**: falls back to the global view for routing, as it does
  for trigger lookup.
- **Cap lowered below an existing skill's size**: that skill is rejected at the
  next load and reported; no partial load.
- **Legacy bots that set `bot._active_skill` directly** (MS Teams): keep
  working; the resolver reads the same request-local state.
- **Caching on, prefix under the provider's minimum**: no cache is created;
  behaviour is identical to caching off.

---

## Capabilities

### New Capabilities
- `skill-body-token-limit-config`: deployment-level and per-agent body cap, default 1500.
- `skill-load-report`: visible rejects and an inspectable per-agent load report.
- `skill-turn-resolution`: single per-request step selecting trigger and routed skills under one budget.
- `skill-trigger-prompt-caching`: opt-in cache eligibility for the triggered body, kept as the last layer.
- `anthropic-cache-block-merging`: adjacent cache-eligible segments share one cache marker.
- `skill-question-routing`: opt-in semantic routing over file skills and the DB registry.
- `skill-probe-agent`: example agent under `examples/` plus offline and live verification suite.

### Modified Capabilities
- `agent-skill-system` (`sdd/proposals/agent-skill-system.brainstorm.md`): trigger detection no longer depends on a prompt pipeline; body cap no longer fixed.
- `skill-registry` (`sdd/proposals/skill-registry.brainstorm.md`): `skill_registry_inject_context` default becomes `False` and the flag takes effect.
- `per-tenant-skills` (`sdd/proposals/per-tenant-skills.brainstorm.md`): routing index and load report are per view.

---

## Impact & Integration

| Affected Component | Impact Type | Notes |
|---|---|---|
| `parrot/skills/models.py` | modifies | cap no longer a fixed `ClassVar`; validation takes the effective limit |
| `parrot/skills/parsers.py` | modifies | discovery returns reject records; accepts the effective limit |
| `parrot/skills/file_registry.py`, `loader.py` | modifies | carry the limit and collect rejects |
| `parrot/skills/mixin.py` | modifies | new attributes, load report, resolver wiring, default flip of `skill_registry_inject_context` |
| `parrot/skills/prompt.py` | modifies | cache eligibility of the trigger layer (position unchanged); routed-skills layer |
| `packages/ai-parrot-client-anthropic/.../anthropic/client.py` | modifies | `_segments_to_anthropic_blocks` merges adjacent cache-eligible segments; affects every agent with `prompt_caching=True` on Anthropic |
| `parrot/skills/middleware.py` | modifies | shares detection logic with the resolver |
| `parrot/skills/tenancy.py` | extends | per-view routing index |
| `parrot/bots/abstract.py`, `parrot/bots/base.py` | modifies | call the resolver in `ask()` and `ask_stream()`; `create_system_prompt` context |
| `parrot/bots/data.py` | modifies | has its own `_on_pre_ask` call site; must use the same resolver |
| `parrot/conf.py` | extends | deployment settings for the cap and routing defaults |
| `parrot/handlers/studio/files.py` | depends on | surfaces the body-cap validation error to the Studio UI; message must stay meaningful |
| `parrot/integrations/telegram`, `msteams` | depends on | set the active skill themselves; behaviour must be unchanged |
| `examples/` probe agent + skill tree | new | `.py` files there are git-ignored, needs `git add -f` |
| `packages/ai-parrot/tests/integration/` | new | offline + live suite |
| `wiki/skills/skills.md`, `wiki/outputs/infographic-recipes.md` | modifies | both state the 1000-token cap |

Breaking changes: `skill_registry_inject_context` default `True` → `False`
(no behavioural effect today, since the flag is inert). On Anthropic, agents
with `prompt_caching=True` send fewer, larger system blocks; the text is
unchanged.

Out of scope, to be opened as a ledger issue by `/sdd-spec` once the FEAT-ID
exists (the ledger needs a `spec:<FEAT-ID>` source): the per-request layers
`knowledge` (30), `user_session` (40) and `output` (60) sit in front of four
stable layers, which caps prefix reuse for every agent.

---

## Code Context

### User-Provided Code

None. The verification script used during discovery was a session scratch
file and is not part of the repository; the test-agent task re-creates its
checks.

### Verified Codebase References

All paths are relative to `packages/ai-parrot/src/` unless they start with
`packages/` or `agents/`. Verified against `origin/dev` at `0843ac5313`.

#### Classes & Signatures
```python
# parrot/skills/models.py:68
class SkillDefinition(BaseModel):
    template_body: str                      # line 82
    token_count: int                        # line 83
    MAX_TOKENS: ClassVar[int] = 1000        # line 102
    @field_validator("token_count")
    @classmethod
    def validate_token_count(cls, v: int) -> int: ...   # line 106

# parrot/skills/models.py:266
class SkillSearchResult:
    relevance_score: float                  # line 272

# parrot/skills/parsers.py
def _count_tokens(text: str) -> int: ...                     # line 55, cl100k_base
def parse_skill_file(file_path: Path) -> SkillDefinition: ...  # line 69; raises ValueError when 'triggers' key is absent (line 94)
def parse_skill_directory(skill_dir: Path) -> SkillDefinition: ...  # line 155
def discover_skills_in_dir(...): ...                         # line 185; logs warning and skips on parse failure (line 229)

# parrot/skills/file_registry.py:17
class SkillFileRegistry:
    def __init__(self, skills_dir: Path, learned_dir: Optional[Path] = None) -> None: ...  # line 29
    async def load(self) -> None: ...                                  # line 41
    def get(self, trigger: str) -> Optional[SkillDefinition]: ...      # line 108
    def get_by_name(self, name: str) -> Optional[SkillDefinition]: ... # line 119
    def add(self, skill: SkillDefinition) -> None: ...                 # line 130
    def list_skills(self) -> List[SkillDefinition]: ...                # line 138

# parrot/skills/prompt.py
def render_skills_prompt_layer(registry, max_skills=None, priority=45, *, name="available_skills",
                               phase=RenderPhase.CONFIGURE, condition=None, cacheable=None) -> PromptLayer: ...  # line 30
def build_active_skill_layer(priority: int = 90) -> PromptLayer: ...   # line 153
#   name="skill_active", template="$active_skill_body", phase=RenderPhase.REQUEST, cacheable=False (line 161)

# parrot/skills/middleware.py:21
def create_skill_trigger_middleware(registry: SkillFileRegistry, bot: "AbstractBot", priority: int = -10,
                                    *, view_provider: Optional[Callable[[], Any]] = None) -> PromptMiddleware: ...
#   activates only when the query starts with "/"; reserved "/skills" and "/help"

# parrot/skills/mixin.py:47
class SkillRegistryMixin:
    enable_skill_registry: bool = True
    skill_registry_expose_tools: bool = True
    skill_registry_inject_context: bool = True          # line 79 — inert today
    skill_registry_auto_extract: bool = False
    skill_registry_max_context_skills: int = 3          # line 81 — inert today
    skill_registry_max_context_tokens: int = 1500       # line 82 — inert today
    skill_paths: List[Path] = []
    inject_skills_into_prompt: bool = True
    skill_prompt_max_entries: Optional[int] = None
    tenant_based: bool = False
    def current_skill_view(self, tenant: Optional[str] = None) -> Optional[SkillView]: ...
    async def _configure_skill_registry(self) -> None: ...
    async def _configure_skill_file_registry(self) -> None: ...
    #   line 430: `if prompt_pipeline is not None:` — the only place the trigger middleware is added
    def _install_skill_prompt_layers(self) -> None: ...
    async def get_skill_context(self, query: str, max_skills: Optional[int] = None,
                                max_tokens: Optional[int] = None, tenant: Optional[str] = None) -> str: ...  # line 693

class SkillRegistryHooks:        # same file; pre_ask_hook / post_ask_hook — no caller anywhere
    ...

# parrot/skills/store.py:126
class SkillRegistry:
    async def configure(self, ...) -> None: ...          # line 202; loads a SentenceTransformer into self._embedding_model
    async def _embed(self, text: str) -> np.ndarray: ... # line 259
    async def search_skills(self, query: str, category=None, tags=None,
                            include_deprecated: bool = False, max_results: int = 5) -> list[SkillSearchResult]: ...  # line 554
    async def get_relevant_skills(self, query: str, max_skills: int = 3, max_tokens: int = 2000) -> str: ...  # line 778
    #   returns a "<relevant_skills>" Markdown block; token estimate is len(text) // 4

# parrot/skills/tenancy.py
def current_active_skill() -> Optional[SkillDefinition]: ...   # line 115
def set_active_skill(skill: Optional[SkillDefinition]) -> None: ...  # line 125
def enter_active_skill_scope() -> ActiveSkillScope: ...        # line 139
class TenantTreeReport: ...                                    # line 156
class SkillView: ...                                           # line 167; get / get_by_name / list_skills / has_trigger

# parrot/skills/tools.py:381
class SkillFileToolkit(AbstractToolkit):
    async def list_skill_commands(self) -> ToolResult: ...
    async def load_skill(self, name: str) -> ToolResult: ...   # returns template_body as the tool result
    async def read_skill_asset(self, skill_name: str, asset: str) -> ToolResult: ...  # 64 KiB default ceiling

# parrot/bots/abstract.py
#   line 448: self._prompt_pipeline: PromptPipeline = None
#   line 630: self._prompt_caching: bool = kwargs.get("prompt_caching", False)
#   line 1702: when _prompt_caching, returns builder.build_segments(request_context)
#   line 1707: _TOOL_DEPENDENT_PROMPT_LAYERS = ("tools", "available_skills")
#   create_system_prompt: adds build_active_skill_layer() when absent, passes active_skill_body,
#   then clears the active skill in a finally block (lines 4491-4517)

# parrot/bots/base.py
async def _on_pre_ask(self, question: str, user_id: str | None = None,
                      session_id: str | None = None, **kwargs) -> str: ...   # line 1057
#   called at line 1543 inside ask(); its return value is appended to memory_context.
#   Second call site: parrot/bots/data.py:1645. No call site in ask_stream().

# parrot/bots/agent.py
class BasicAgent(AgentMemoryMixin, Chatbot, NotificationMixin): ...   # line 41

# parrot/bots/prompts/layers.py
class LayerPriority(IntEnum):   # line 23
    IDENTITY = 10; RULES = 12; PRE_INSTRUCTIONS = 15; SECURITY = 20; KNOWLEDGE = 30
    USER_SESSION = 40; TOOLS = 50; OUTPUT = 60; BEHAVIOR = 70; CUSTOM = 80
#   PromptLayer.cacheable defaults to (phase == RenderPhase.CONFIGURE) when None (line 87)

# parrot/bots/prompts/builder.py
def build_segments(self, context: Dict[str, Any]) -> List[CacheableSegment]: ...   # line 317; priority order

# packages/ai-parrot-client-google/src/parrot/clients/google/client.py
#   _min_cache_tokens: int = 4096 (line 173); _cache_ttl: str = "300s" (line 175)
#   _apply_cache_hints (line 497): skips when cacheable tokens < threshold
#   _attach_gemini_cache (line 607): explicit CachedContent is skipped when the request has tools/tool_config

# packages/ai-parrot-client-anthropic/src/parrot/clients/anthropic/client.py
def _segments_to_anthropic_blocks(self, segments: list) -> list: ...   # line 397
#   one block per segment; the first 4 cacheable segments get cache_control {"type": "ephemeral"}
#   (MAX_CACHE_BLOCKS = 4, lines 414-420); later cacheable segments are logged and left unmarked

# packages/ai-parrot-client-google/src/parrot/clients/google/models.py
#   GEMINI_3_8_FLASH = "gemini-3.8-flash" (lines 21 and 76 on origin/dev)
```

#### Verified Imports
```python
from parrot.skills import SkillRegistryMixin            # used by agents/pokemon_finance.py:23
from parrot.skills.mixin import SkillRegistryMixin
from parrot.skills.file_registry import SkillFileRegistry
from parrot.skills.middleware import create_skill_trigger_middleware
from parrot.skills.parsers import parse_skill_file
from parrot.skills.prompt import build_active_skill_layer, render_skills_prompt_layer
from parrot.skills.tenancy import current_active_skill, set_active_skill
from parrot.bots.agent import BasicAgent
from parrot.bots.middleware import PromptMiddleware, PromptPipeline
from parrot.bots.prompts import PromptLayer, RenderPhase
from parrot.bots.prompts.builder import PromptBuilder
```

#### Key Attributes & Constants
- `SkillDefinition.MAX_TOKENS` → `ClassVar[int] = 1000` (parrot/skills/models.py:102)
- `SkillRegistryMixin.skill_registry_max_context_tokens` → `int = 1500` (parrot/skills/mixin.py:82)
- `AbstractBot._prompt_pipeline` → `None` by default (parrot/bots/abstract.py:448); only `parrot/bots/search.py:130` creates one
- pytest markers `live` and `integration` are declared (packages/ai-parrot/pyproject.toml:1118-1119, pytest.ini:11)
- `.gitignore:297` → `/agents/*` (tracked exceptions exist, e.g. `agents/echo_agent.py`)
- Existing agents using the mixin: `agents/pokemon_finance.py:63`, `parrot/bots/fireflies_insights.py:103`, `parrot/bots/studio/agent.py:132`, `parrot/bots/mixins/narrative.py:29`

#### Measured during discovery (2026-11-30)
- Existing skill tests: 28 passed (`tests/integration/test_skill_system.py`, `test_skill_tenant_isolation.py`, `tests/skills/`); they use a `MagicMock` bot.
- Agent skills near the cap: `troc_finance/ebitda_breakdown` 985, `revenue_by_division` 952, `financial_projection_report` 935, `flex_dashboard/dashboard` 915 tokens.
- `agents/odoo_agent/skills/install-odoo-module` and `structured-operation-response` fail to parse: the `triggers` key is missing. They also measure about 1053 and 1130 body tokens.
- Index cost for 2 skills: 439 characters of a 2145-character system prompt.
- `agents/odoo_agent/skills/*` used `trigger:` (singular). Fixed locally on
  2026-11-30 to `triggers:` (those files are git-ignored); they are still
  rejected for size until the cap rises to 1500.
- Prompt layers of a real `SkillRegistryMixin + BasicAgent` with
  `prompt_caching=True`, in render order:

  | Priority | Layer | Cache-eligible |
  |---|---|---|
  | 10 | `identity` | yes |
  | 15 | `pre_instructions` | yes (empty) |
  | 20 | `security` | yes |
  | 30 | `knowledge` | no |
  | 40 | `user_session` | no |
  | 45 | `available_skills` | yes |
  | 50 | `tools` | yes |
  | 60 | `output` | no |
  | 65 | `agent_behavior` | yes |
  | 70 | `behavior` | yes |
  | 90 | `skill_active` | no |

  Six non-empty cache-eligible layers, so the Anthropic client's 4 markers are
  used up at `tools`; `agent_behavior`, `behavior` and any later segment get
  none. The prefix that is byte-stable across users and questions ends at
  `security`.
- DB registry ranking: `relevance = 0.7 * similarity + 0.3 * (usefulness / 10)`
  (`parrot/skills/store.py`, inside `search_skills`); `SkillSearchResult` also
  carries the raw `similarity_score`.

### Does NOT Exist (Anti-Hallucination)
- ~~a configurable skill token limit~~ — no setting in `parrot/conf.py`, no mixin attribute; only the `ClassVar`
- ~~a caller of `SkillRegistryMixin.get_skill_context`~~ — only `SkillRegistryHooks.pre_ask_hook`, which itself is never called
- ~~`_on_pre_ask` override in `AgentMemoryMixin` or `SkillRegistryMixin`~~ — the only definition is the no-op in `parrot/bots/base.py:1057`
- ~~`_on_pre_ask` call in `ask_stream()`~~ — not called there
- ~~embeddings or semantic search over file skills~~ — `SkillFileRegistry` indexes by trigger and name only
- ~~a skill load report for the global tree~~ — `TenantTreeReport` exists for tenant trees only; global rejects are log lines
- ~~sticky / session-scoped active skill~~ — the active skill is request-local and cleared after each prompt build
- ~~`parrot.memory.skills` as the canonical package~~ — the existing integration test imports through that legacy path; the real package is `parrot.skills`
- ~~a per-skill frontmatter field for the token limit~~ — not present and explicitly out of scope
- ~~a per-tenant token limit~~ — explicitly out of scope
- ~~merging of adjacent cacheable segments in any client~~ — each segment is its own block today
- ~~a usefulness score on file skills~~ — only DB-registry skills have `usefulness_score`
- ~~a singular `trigger:` frontmatter key~~ — the parser reads `triggers` only

---

## Parallelism Assessment

- **Internal parallelism**: Limited. The cap/load-report work
  (`models.py`, `parsers.py`, `file_registry.py`, `loader.py`, `conf.py`) is
  independent of the resolver and prompt-slot work and could run in parallel
  with it. Resolver, caching slot and routing all meet in `mixin.py`,
  `prompt.py` and the bot request path, so they are sequential. The test agent
  depends on all of them, though its offline scaffolding (agent, skill tree,
  marker fixtures) can start early.
- **Cross-feature independence**: The request path in `parrot/bots/abstract.py`
  and `parrot/bots/base.py` is shared with most in-flight work on bots and
  memory; keep the diff there small. The Anthropic client change is isolated
  to one method and can run in parallel with the skills work. `feat/google-genai-3-gemini-4` touches
  `packages/ai-parrot-client-google/.../client.py` and `models.py`; this
  feature only reads them, and `gemini-3.8-flash` is already on `dev`.
- **Recommended isolation**: per-spec
- **Rationale**: Most tasks edit the same three files in `parrot/skills/` plus
  the bot request path. One worktree with sequential tasks avoids merge
  conflicts; the cap task can go first because nothing else depends on its
  internals.

---

## Open Questions

- [x] Flow type and base branch — *Owner: Jesus Lara*: feature on `dev`.
- [x] Default body cap — *Owner: Jesus Lara*: 1500 tokens.
- [x] Where the cap is configurable — *Owner: Jesus Lara*: deployment setting and per-agent attribute; no per-skill override.
- [x] Behaviour over the cap — *Owner: Jesus Lara*: reject, with a visible warning and a load report.
- [x] Lifetime of a `/trigger` skill — *Owner: Jesus Lara*: one message, as today.
- [x] Dead semantic routing — *Owner: Jesus Lara*: wire it into `ask()`.
- [x] Routing population — *Owner: Jesus Lara*: DB registry and file skills.
- [x] Routing activation — *Owner: Jesus Lara*: opt-in; `skill_registry_inject_context` default becomes `False`.
- [x] Test agent form — *Owner: Jesus Lara*: example agent under `agents/` plus a pytest suite that uses it.
- [x] Where does the stable prefix end today? — *Owner: spec author*: measured on a real agent; it ends at `security` (priority 20) because `knowledge` and `user_session` render before four stable layers. See the layer table in Code Context.
- [x] Does moving the triggered body earlier change how models follow it? — *Owner: spec author*: no longer applies; the body keeps its current last position.
- [x] Caching scope — *Owner: Jesus Lara*: body stays last and becomes cache-eligible opt-in; the Anthropic client merges adjacent cache-eligible segments; layer reordering is a separate ledger issue.
- [x] Similarity threshold and scoring for routing — *Owner: Jesus Lara*: plain cosine similarity for threshold and order in both populations; DB usefulness only breaks ties.
- [x] Routed file skill: full body or hint? — *Owner: Jesus Lara*: full body, within the turn budget.
- [x] Per-tenant override of the cap? — *Owner: Jesus Lara*: no; per agent and per deployment only.
- [x] `agents/odoo_agent/skills/*` — *Owner: Jesus Lara*: fixed locally outside SDD (`trigger:` → `triggers:`); they load once the cap is 1500.
- [x] Where the probe agent lives — *Owner: Jesus Lara*: `examples/` plus the pytest suite; not registered in the server.
- [x] Live caching check on Gemini — *Owner: Jesus Lara*: the cache assertion runs on Anthropic; Gemini covers on-demand loading and routing.
- [ ] Default value of the routing similarity threshold; needs a small labelled set of question/skill pairs run through the registry's embedding model — *Owner: spec author*
