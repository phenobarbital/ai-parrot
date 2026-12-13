---
# SDD flow type and base branch (FEAT-145).
# - type: feature  (default)  → base_branch: the base_branch in sdd/config.json (or any non-hotfix branch)
# - type: hotfix              → base_branch MUST be the hotfix_base in sdd/config.json
type: feature
base_branch: dev
# projects: parts of the codebase this doc concerns. Use the project areas of your
#   repository (`sdd/CONVENTIONS.md` § Project areas, or the `projects` list in
#   `sdd/config.json`). Unknown values warn, not fail.
projects: [ai-parrot, ai-parrot-tools]
# tags: free-form kebab-case keywords for organizing specs (e.g. memory, mcp).
tags: [wikitoolkit, glossary, term-matching, context-injection, multi-tenant]
---

# Brainstorm: Glossary of Terms Integrated into WikiToolkit

**Date**: 2026-12-01
**Author**: Jesus Lara (with Claude)
**Status**: exploration
**Recommended Option**: A

---

## Problem Statement

Questions sent to an agent routinely contain **internal terms** — company jargon, acronyms,
project nicknames — that cannot be found on the Internet and that the model has no way to know.
Two kinds of agent are affected:

- **Business agents at runtime** (ai-parrot bots answering end users): a tenant's jargon
  ("la sábana" = the weekly consolidated sales report) is read with its everyday meaning.
- **Coding agents on the repository wiki** (Claude Code, codex, `sdd-worker`): project terms
  (seat, lane, plane, fast lane, sync-down…) are only explained by scattered prose.

The naive design — "ask the LLM to list the terms in the question, then look them up" — fails
in the case that matters most: **a model does not know what it does not know**. Jargon that
collides with an ordinary word is not flagged as unknown; it is silently misread. The glossary
is a *closed vocabulary*, so finding which of its terms appear in a question is a **matching**
problem, not a generation problem.

Today nothing fills this gap. The wiki has free-form `concept` memories (`wiki_remember`) with
no aliases and no matching index, and the bot's request pipeline has no step that resolves
vocabulary before the LLM call.

## Constraints & Requirements

Decisions taken during discovery (2026-12-01):

- **Both consumers from v1**: one term model and one matcher, with two mount points — the bot
  request cycle and the wiki operations used by coding agents.
- **Dedicated glossary plane**: a store of its own that both the repo wiki and bots mount; an
  agent can have a glossary without having a wiki.
- **Term source**: manual curation (CLI / tool) **plus a gap queue** — unmatched jargon-looking
  tokens seen in real questions are recorded as candidates. No LLM extraction in v1.
- **Delivery**: automatic injection of short definitions for every detected term (token-budgeted)
  **plus** a `define_term` tool for the long body.
- **Scope**: a global glossary plus a per-tenant overlay that shadows it by name/alias, in the
  style of per-tenant skills (FEAT-707). The tenant is server-resolved, never client-supplied.
- **Ambiguity**: when an alias has several senses, inject **all** candidate senses and let the
  answering model choose by context. No extra LLM call, no clarification turn.
- **Detection lanes**: lexical (normalized n-gram / longest match) **plus typo-tolerant fuzzy**.
  No embeddings and no LLM on the detection path. The fuzzy lane is **on by default**, with a
  per-agent switch to turn it off.
- **Storage**: the glossary plane is **SQLite only** in v1; the Postgres / Arango wiki backends
  are out of scope.
- **Coding agents get prompt-time injection in v1**: a prompt-submission hook injects the
  definitions of terms found in the user's prompt, in addition to the `wiki_query` preamble.
  **Claude Code, codex and agy are all mandatory**; where a host has no prompt-submission
  event, an alternative delivery mechanism must be found.
- **Tenant layout**: one plane per tenant (global `glossary/` plus `tenants/{tenant}/glossary/`),
  mirroring skills.
- **Tenant resolution**: a neutral request-tenant binding shared by skills and glossary, with the
  current skill-named functions kept as aliases.
- **Fuzzy thresholds**: fuzzy applies only to aliases of 6+ characters — 1 edit up to 9
  characters, 2 edits from 10. Acronyms and short aliases are exact-only. Configurable per agent.
- **Injection budget**: 12 terms / about 600 tokens by default, one-hop expansion capped at 3
  extra terms. Configurable per agent.
- **Gap queue**: records atypical token shapes only (upper-case acronyms, CamelCase, tokens with
  digits or hyphens, quoted phrases); no common-word list. Candidates not seen again within 90
  days are purged.
- **Bot call coverage**: the glossary is injected on `ask`, `ask_stream` and `invoke`.
- **Import / export**: terms can be imported from and exported to Markdown files with
  frontmatter; the plane remains the source of truth.

Hard constraints:

- Detection adds no LLM call and no network I/O to the request path; it must stay negligible
  next to the LLM call itself and must never block the event loop.
- A glossary failure (missing plane, corrupt row, matcher error) must never fail the request:
  the bot answers without the block and logs a warning.
- Definitions are human-authored text injected into a prompt: they must be rendered literally
  (no template expansion) and bounded in size.
- No new runtime dependency: `rapidfuzz>=3.0` is already a core dependency.
- Async-first, Pydantic v2 models, `self.logger`; nothing under `parrot/clients/base.py` changes.

---

## Options Explored

### Option A: Glossary plane on the ledger template, mounted as a wiki namespace

A new `glossary` plane lives in its own directory and is a specialisation of the wiki's SQLite
store, exactly as the work ledger is (`LedgerStore(SQLiteWikiStore)` + a service opened from a
root or from an explicit directory). Each term is a page with a stable `term:<slug>` id, the
short definition as its summary, the long explanation as its body, and aliases / language /
status carried as page attributes. Typed edges link a term to related terms and to the wiki
pages or symbols it is about.

A single `GlossaryMatcher` loads the alias bank of the effective view (global + tenant overlay)
and resolves a question to a list of matches (exact first, then fuzzy). Two mount points consume
it:

- **Bots**: a `GlossaryMixin` resolves the question before the LLM call and renders a request-phase
  prompt layer with the matched definitions; a small toolkit exposes `define_term`.
- **Wiki**: the plane is attached to the federated wiki as a read-only `glossary` namespace (the
  ledger is attached the same way), so `wiki_query` / `wiki_page` already find term pages; in
  addition `wiki_query` prepends the definitions of glossary terms found in the query text. A
  `wikitoolkit glossary` noun group and matching MCP tools handle curation.

The gap queue is a small table in the same plane (token, tenant, count, first/last seen).

✅ **Pros:**
- Satisfies "dedicated plane" and "integrated into the wiki" at once: own directory and own
  lifecycle, but FTS, typed edges, attrs, federation and the read-first migration come for free.
- Follows a template the codebase has already used twice (ledger; the `usage` plane proposal).
- One matcher, one model, two thin adapters — coding agents and bots cannot drift apart.
- Term pages are first-class wiki citizens: linkable, queryable, exportable.

❌ **Cons:**
- Aliases stored as string attributes need an encoding convention and an in-memory alias bank
  rebuilt on change; the store is not a natural alias index.
- A per-tenant overlay means one plane per tenant directory (or a tenant attribute) — more files
  to open and cache.
- Couples glossary schema evolution to `SQLiteWikiStore` internals.

📊 **Effort:** Medium

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `rapidfuzz` | Typo-tolerant alias matching | `>=3.0`, already a core dependency (3.14.6 installed) |
| `pydantic` | `GlossaryTerm`, match and gap models | v2, already core |
| `click` | `wikitoolkit glossary` noun group | already used by the wiki CLI (`LazyGroup`) |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/store.py` — `LedgerStore(SQLiteWikiStore)`, the plane-in-its-own-dir template
- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` — `LedgerService.from_root` / `from_dir` opening pattern
- `packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py` — how the ledger plane is attached as a read-only `NamespaceHandle`
- `packages/ai-parrot/src/parrot/metrics/matching.py` — `normalize()` and the word-boundary longest-match logic in `MetricMatcher.match`
- `packages/ai-parrot/src/parrot/bots/prompts/layers.py` — `PromptLayer` with `phase=REQUEST` and `literal=True`
- `packages/ai-parrot/src/parrot/skills/tenancy.py` — `SkillView` (tenant overlay shadowing global) and tenant-id validation
- `packages/ai-parrot/src/parrot/bots/mixins/metric_routing.py` — shape of a cooperative mixin that resolves the question before the LLM call

---

### Option B: Standalone glossary service with its own relational schema

A `parrot.knowledge.glossary` package independent from the wiki store: its own SQLite (or
Postgres) schema with `terms`, `aliases`, `senses` and `gaps` tables, a proper unique index on
normalized aliases, and its own repository class. The wiki does not mount it; instead an exporter
projects terms into the wiki as generated pages on `wikitoolkit build`, and bots talk to the
glossary service directly.

✅ **Pros:**
- A real alias index and a clean relational model for senses, languages and tenants.
- No coupling to `SQLiteWikiStore`; trivially portable to Postgres for multi-node servers.
- The gap queue and curation workflow are natural tables and queries.

❌ **Cons:**
- Two sources of truth: the glossary tables and their projected wiki pages can drift, and the
  projection is only as fresh as the last build.
- Re-implements what the wiki plane already provides (FTS, edges, migrations, audit trail,
  federation, remote transport).
- "Integrated into the wiki" becomes a one-way export rather than a native part of the graph.

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `rapidfuzz` | Typo-tolerant alias matching | `>=3.0`, already core |
| `aiosqlite` / `asyncpg` | Storage drivers | already in the workspace; a new schema and migrations to own |
| `pydantic` | Models | v2, already core |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/metrics/matching.py` — normalization and longest-match logic
- `packages/ai-parrot/src/parrot/knowledge/wiki/operations.py` — `op_remember` as the model for the page projection
- `packages/ai-parrot/src/parrot/bots/prompts/layers.py` — request-phase literal layer

---

### Option C: File-first glossary, compiled in memory (unconventional)

Terms are plain Markdown files with frontmatter (`name`, `aliases`, `language`, `status`), one
per term, living in git next to skills: a global `glossary/` directory and
`tenants/{tenant}/glossary/` overlays. A loader discovers them at configure time and compiles an
in-memory alias bank; there is no database on the detection path. The wiki treats those files as
ordinary sources, so they become pages on build. The gap queue is an append-only JSONL file.

✅ **Pros:**
- Curation is a pull request: reviewable, diffable, blameable, no admin UI needed.
- Mirrors the per-tenant skills layout exactly, so the overlay rules are already understood.
- Zero storage code and zero migration; detection is pure in-memory work.

❌ **Cons:**
- Contradicts the "dedicated plane both consumers mount" decision: there is no store to mount,
  only files and a compiled cache per process.
- Non-developers (the people who actually own business jargon) cannot curate without git.
- Runtime writes — `define`/`add` from a tool, gap-queue promotion — mean writing files from a
  server process, with multi-worker races under gunicorn.
- A hot reload story is needed for every worker when a file changes.

📊 **Effort:** Low

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `rapidfuzz` | Typo-tolerant alias matching | `>=3.0`, already core |
| `pyyaml` | Frontmatter parsing | already used by `parrot/knowledge/wiki/entities.py` |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/skills/tenancy.py` — `discover_tenant_dirs`, `SkillView` overlay rules
- `packages/ai-parrot/src/parrot/knowledge/wiki/entities.py` — frontmatter normalization
- `packages/ai-parrot/src/parrot/metrics/matching.py` — normalization and longest-match logic

---

## Recommendation

**Option A** is recommended because it is the only option that satisfies both discovery
decisions that pull in opposite directions — *a dedicated plane* and *integrated into the wiki* —
without inventing a second source of truth. The ledger already proves the pattern: its own
directory, its own service, yet mounted into the federated wiki as a namespace with an overlay
prefix, so every existing wiki surface (query, page, related, export, remote) sees it for free.

What is traded off: Option B's clean relational alias index. That is acceptable because the
detection path never queries the store per request — it runs against an in-memory alias bank
built from the plane and rebuilt when the plane changes — so the store only needs to *persist*
aliases, not index them. If glossaries grow to a size where that stops being true, the alias bank
can gain a dedicated table inside the same plane without changing either adapter.

Option C is rejected as the primary design because the people who own business jargon do not
work in git and because runtime writes from a multi-worker server are a poor fit for files. Its
best idea — terms as reviewable Markdown — survives as an import/export format for the plane
(see Open Questions).

---

## Feature Description

### User-Facing Behavior

**End user of a business agent.** Nothing new to learn. A question that contains a tenant's
jargon is simply answered correctly: the agent already "knows" what the term means. When a term
has several senses, the agent picks the one that fits the question.

**Agent developer.** Enabling the glossary is one mixin plus a flag. With a tenant-based agent,
the tenant's glossary shadows the global one automatically. The agent also gains a `define_term`
tool it can call for the full explanation of a term, including terms that did not appear
literally in the question.

**Glossary curator.** Terms are managed through a `wikitoolkit glossary` noun group (add, show,
list, edit, deprecate, remove, import, export) and the equivalent MCP tools. A `gaps` view lists
jargon-looking tokens that appeared in real questions and matched nothing, ordered by frequency,
so the glossary grows from observed holes. A gap is promoted to a term or dismissed.

**Coding agent on the repo wiki.** Term pages show up in `wiki_query` like any other page. In
addition, when the text of a query contains known glossary terms, their short definitions are
prepended to the result, so the agent reads the vocabulary before the ranked pages. A
prompt-submission hook does the same at the start of a turn: glossary terms found in the user's
prompt reach the coding agent as additional context before it plans anything.

### Internal Behavior

**The term.** One page per sense in the glossary plane: stable id `term:<slug>` (with a
disambiguating suffix when a canonical name has several senses), canonical name as title, short
definition (one or two sentences) as summary, long explanation as body. Attributes carry the
alias list, language, status (`active` / `deprecated`) and an optional "matches case-sensitively"
flag for acronyms. Typed edges express `related_term` between terms and `defines` towards the
wiki pages or symbols a term is about.

**The effective view.** A view composes the global plane with at most one tenant plane. A tenant
term shadows a global term with the same canonical name, and a tenant alias shadows the same
global alias. The view compiles a normalized alias bank (alias → list of senses) and is cached
per tenant, invalidated when either plane changes.

**Detection.** The question is normalized (casefold, accents and punctuation stripped) and
scanned in two lanes:

1. *Exact*: every alias found on word boundaries, longest match first, so "fast lane" wins over
   "lane" on the same span.
2. *Fuzzy*: tokens and short n-grams not consumed by lane 1 are compared against aliases with an
   edit-distance tolerance that scales with length. Short aliases and acronyms are exact-only.

The result is an ordered list of matches, each with the surface form, the lane, a confidence and
every candidate sense.

**Injection (bots).** A request-phase, literal, non-cacheable prompt layer renders a glossary
block: canonical name, aliases and short definition per sense; fuzzy matches are marked as
uncertain; several senses of one alias are listed together. Ordering under budget pressure is
tenant before global, exact before fuzzy, longer alias before shorter. Terms referenced inside an
injected definition are expanded one hop, budget permitting. The layer is absent when nothing
matched.

**Injection (wiki).** `wiki_query` runs the same matcher over the query text and prepends a
compact definitions section to the packed result, within the caller's token budget.

**Injection (coding-agent prompt hook).** A new hook entry point, installed next to the existing
PreToolUse nudge, receives the submitted prompt, runs the same matcher against the repository's
glossary plane and returns the matched definitions as additional context. It follows the nudge
hook's discipline: a payload-only prefilter before any plane is opened, a hard time budget, and
silence (no output, success exit) on any failure or when nothing matched.

**`define_term`.** A tool returning the full page of a term — body, aliases, related terms —
resolved against the same effective view, by canonical name, alias or id.

**Gap queue.** After detection, tokens that look like jargon (acronyms, mixed-case identifiers,
tokens with digits or hyphens, quoted phrases) and matched nothing are counted per tenant in the
plane. Only the token, counters and timestamps are stored — never the question.

### Edge Cases & Error Handling

- **No glossary plane / empty glossary**: the mixin is a no-op; no layer, no warning spam.
- **Plane unreadable or matcher raises**: the request proceeds without the block; one warning
  with the cause is logged. Same policy as `MetricRegistry.resolve`, which never lets a matcher
  failure escape.
- **Alias colliding with a common word** ("lane", "sábana"): matched like any alias; the
  definition is injected and the answering model decides relevance. A curator can mark a noisy
  alias as case-sensitive or remove it.
- **Fuzzy false positive**: rendered as an uncertain match so the model can discard it; a
  per-agent switch turns the fuzzy lane off.
- **Overlapping aliases**: longest match wins on a span; a shorter alias still matches elsewhere
  in the question.
- **Budget exhausted**: lower-priority terms are dropped and their names listed in a one-line
  "also known, call `define_term`" tail.
- **Deprecated term**: still matched, rendered with its replacement.
- **Invalid or missing tenant**: validated with the skills rules; an invalid tenant falls back to
  the global glossary and never reads another tenant's plane.
- **Concurrent curation**: writes go through the plane's write transaction; the view cache is
  invalidated by a version stamp, so other workers pick the change up on their next request.
- **Very long questions**: scanning is bounded by a maximum input length; the tail is ignored and
  the truncation logged at debug level.

---

## Capabilities

### New Capabilities
- `glossary-plane`: dedicated store for glossary terms (pages, alias attributes, edges, gap table) opened from a root or an explicit directory
- `glossary-term-model`: term / sense / match / gap data models and the id and alias conventions
- `glossary-tenant-view`: global + tenant overlay with name and alias shadowing, cached per tenant
- `glossary-matcher`: exact longest-match and typo-tolerant detection of glossary terms in free text
- `glossary-context-injection`: request-phase prompt layer for bots with budgeting and one-hop expansion
- `glossary-define-term-tool`: agent tool returning the full definition of a term
- `glossary-gap-queue`: recording, listing, promoting and dismissing unmatched jargon candidates
- `glossary-curation-cli`: `wikitoolkit glossary` noun group and MCP tools for term management
- `glossary-prompt-hook`: prompt-time injection of matched term definitions for coding agents (Claude Code, codex, agy)
- `glossary-import-export`: Markdown-with-frontmatter import and export of terms
- `request-tenant-binding`: neutral per-request tenant binding shared by skills and glossary
- `glossary-wiki-mount`: glossary plane attached to the federated wiki as a namespace, plus term definitions in `wiki_query`

### Modified Capabilities
- `wiki_query` gains a definitions preamble for glossary terms found in the query text.

---

## Impact & Integration

| Affected Component | Impact Type | Notes |
|---|---|---|
| `parrot/knowledge/wiki/` (new `glossary/` subpackage) | extends | store, service, models, matcher, view, operations |
| `parrot/knowledge/wiki/mcp_server.py` | modifies | attach the glossary plane as a read-only namespace; register glossary tools |
| `parrot/knowledge/wiki/cli.py` | modifies | new `glossary` noun group (lazy) |
| `parrot/knowledge/wiki/operations.py` | modifies | `op_query` definitions preamble |
| `parrot/bots/mixins/` (new mixin) | extends | resolves the question and installs the prompt layer |
| `parrot/bots/prompts/` | depends on | `PromptLayer` / `PromptBuilder`; no change expected |
| `parrot/skills/tenancy.py`, `parrot/skills/mixin.py` | modifies | the tenant binding is generalised into a neutral request-tenant binding; skill-named functions remain as aliases, behaviour unchanged |
| `parrot/knowledge/wiki/codex/`, `parrot/knowledge/wiki/google/` | extends | prompt-time injection for codex and agy; mechanism depends on a hook-surface probe |
| `parrot_tools/wiki/` | extends | `define_term` toolkit entry for agents |
| `packages/ai-parrot/pyproject.toml` | none | `rapidfuzz` already core |
| Coding-agent hooks (`wiki/claude_code/hook.py`, `installer.py`) | extends | new prompt-submission hook entry point and its installer entry |

No breaking changes: every surface is additive and opt-in.

---

## Code Context

### User-Provided Code

None — the user provided requirements and decisions, no code.

### Verified Codebase References

Verified against `dev` at `0b53d7cc96`. Paths are relative to `packages/ai-parrot/src/`.

#### Classes & Signatures
```python
# From parrot/knowledge/wiki/ledger/store.py:28
class LedgerStore(SQLiteWikiStore):
    """SQLiteWikiStore specialisation for ledger.db: ledger_state table + composable write transactions."""
    def __init__(
        self,
        db_path: str,
        wiki_name: str = "",
        *,
        read_only: bool = False,
        sqlite_policy: Optional[SQLitePragmaPolicy] = None,
        persistent_writer: bool = False,
    ) -> None: ...  # line 31

# From parrot/knowledge/wiki/ledger/service.py:150
class LedgerService:
    @classmethod
    def from_root(...)  # line 168 — service pointing at find_shared_root(root)
    @classmethod
    def from_dir(cls, ledger_dir: Path, *, sqlite_policy: SQLitePragmaPolicy | None = None) -> "LedgerService": ...  # line 198

# From parrot/knowledge/wiki/store.py:606
class WikiPageRecord(BaseModel):
    concept_id: str = Field(..., min_length=1)
    node_id: Optional[str] = None
    title: str = ""
    category: str = "concept"          # open-string category
    summary: str = ""
    body: str = ""
    source_id: Optional[str] = None
    token_count: int = Field(default=0, ge=0)
    origin: str = "ingest"
    asserted_by: Optional[str] = None
    updated_at: Optional[str] = None
    content_hash: Optional[str] = None
    attrs: dict[str, str] = Field(default_factory=dict)   # string values only

# From parrot/knowledge/wiki/store.py:870
class BaseWikiStore(ABC):
    async def get_attrs(self, concept_id: str) -> dict[str, str]: ...                 # line 891
    async def list_by_attrs(...)                                                      # line 895
    async def upsert_attrs(self, concept_id: str, attrs: Mapping[str, str], *, replace: bool = True) -> int: ...  # line 907
    async def upsert_pages(self, pages: list[WikiPageRecord]) -> int: ...             # line 917
    async def add_edges(self, edges: list[tuple]) -> int: ...                         # line 920
    async def delete_page(self, concept_id: str) -> bool: ...                         # line 931
    async def get_page(self, concept_id: str, include_body: bool = True) -> Optional[dict[str, Any]]: ...  # line 938
    async def search_fts(self, query: str, category: Optional[str] = None, limit: int = 10) -> list[dict[str, Any]]: ...  # line 949
    async def get_meta(self, key: str) -> Optional[str]: ...                          # line 1031
    async def set_meta(self, key: str, value: str) -> None: ...                       # line 1045

# From parrot/knowledge/wiki/operations.py
class WikiQueryInput(BaseModel): ...                                                   # line 183
class WikiRememberInput(BaseModel):                                                    # line 214
    category: str = Field(default="note", description="note|decision|lesson|concept")
async def op_query(store: BaseWikiStore, params: WikiQueryInput, **context: Any) -> OperationResult: ...     # line 282
async def op_remember(store: BaseWikiStore, params: WikiRememberInput, **context: Any) -> OperationResult: ...  # line 351

# From parrot/metrics/matching.py
def normalize(text: str) -> str: ...        # line 15 — casefold, strip accents and punctuation, collapse whitespace
class MetricMatcher:                         # line 23
    def configure(self, bank: Mapping[str, Sequence[str]]) -> None: ...            # line 53
    def match(self, question: str) -> tuple[str, float, str, bool] | None: ...     # line 78
    # match() returns ONE winner and returns None for questions under two tokens;
    # its word-boundary test is re.search(rf"(?<!\w){re.escape(term)}(?!\w)", ...)

# From parrot/bots/prompts/layers.py
class LayerPriority(IntEnum):                # line 23 — IDENTITY=10 … KNOWLEDGE=30, USER_SESSION=40, TOOLS=50 … CUSTOM=80
class RenderPhase(str, Enum):                # line 38 — CONFIGURE, REQUEST
class PromptLayer:                           # line 55
    name: str
    priority: LayerPriority | int
    template: str
    phase: RenderPhase = RenderPhase.REQUEST
    condition: Optional[Callable[[Dict[str, Any]], bool]] = None
    required_vars: frozenset[str] = field(default_factory=frozenset)
    cacheable: Optional[bool] = field(default=None)
    literal: bool = False

# From parrot/bots/prompts/builder.py:35
class PromptBuilder:
    def add(self, layer: PromptLayer) -> PromptBuilder: ...                 # line 200 — add or replace by name
    def remove(self, name: str) -> PromptBuilder: ...                       # line 212
    def replace(self, name: str, layer: PromptLayer) -> PromptBuilder: ...  # line 224
    def get(self, name: str) -> Optional[PromptLayer]: ...                  # line 242

# From parrot/bots/abstract.py
class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC):  # line 279
    async def create_system_prompt(self, user_context: str = "", vector_context: str = "", kb_context: str = "",
                                   pageindex_context: str = "", metadata: Optional[Dict[str, Any]] = None,
                                   memory_context: Optional[str] = None, **kwargs) -> "Union[str, List]": ...  # line 4468
    async def _build_kb_context(self, question: str, user_id: Optional[str] = None, session_id: Optional[str] = None,
                                ctx: Optional[RequestContext] = None, *, _bypass_resolver: bool = False
                                ) -> Tuple[str, Dict[str, Any]]: ...  # line 4639
    async def ask(self, question: str, ..., ctx: Optional[RequestContext] = None, ..., **kwargs) -> AIMessage: ...  # line 5677

# From parrot/bots/mixins/metric_routing.py:16
class MetricRoutingMixin:
    async def _resolve_output_mode(self, query: str, ctx: Any) -> Optional[OutputMode]: ...  # line 68

# From parrot/skills/mixin.py:47
class SkillRegistryMixin:
    tenant_based: bool = False                                                               # line 110
    def _resolve_tenant(self, explicit: Optional[str] = None,
                        ctx: Optional["RequestContext"] = None) -> Optional[str]: ...        # line 135
    # order: explicit → ctx.kwargs["tenant"] → current_skill_tenant() → instance tenant_id

# From parrot/skills/tenancy.py
def validate_tenant_id(value: str) -> str: ...                 # line 45
def discover_tenant_dirs(agent_root: Path, logger=None) -> Dict[str, Path]: ...  # line 66
def current_skill_tenant() -> Optional[str]: ...               # line 100
def bind_skill_tenant(tenant: Optional[str]) -> Token: ...     # line 105
class SkillView: ...                                           # line 167 — read-only overlay of a tenant registry over the global one

# From parrot/utils/helpers.py:7
class RequestContext:
    def __init__(self, request: web.Request = None, app: Optional[Any] = None, llm: Optional[Any] = None,
                 user_id: Union[str, int] = None, session_id: str = None, **kwargs): ...
```

#### Verified Imports
```python
from parrot.knowledge.wiki import BaseWikiStore, SQLiteWikiStore, WikiPageRecord, FederatedWikiStore, NamespaceHandle
# lazy exports — parrot/knowledge/wiki/__init__.py (_EXPORT_MODULES)
from parrot.knowledge.wiki.ledger.store import LedgerStore
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.lazy_commands import LazyGroup
from parrot.metrics.matching import MetricMatcher, normalize
from parrot.bots.prompts.layers import PromptLayer, LayerPriority, RenderPhase
from parrot.bots.prompts.builder import PromptBuilder
from parrot.skills.tenancy import validate_tenant_id, current_skill_tenant, SkillView
from parrot.utils.helpers import RequestContext
```

#### Key Attributes & Constants
- `WikiPageCategory` (parrot/knowledge/wiki/models.py:27) — enum values: `summary`, `entity`, `concept`, `comparison`, `overview`, `synthesis`, `answer`, `archive`. The store's `category` column is an open string, so a new `term` category needs no enum change.
- Ledger namespace attachment (parrot/knowledge/wiki/mcp_server.py:246-258) — a `NamespaceHandle(name="ledger", store=ledger_service.store, …, read_only=True)` whose config carries `weight=0.5` and `overlay_prefixes=["issue", "task", "spec", "insight"]`.
- CLI noun groups (parrot/knowledge/wiki/cli.py) — `@wiki.group(name="symbols")` line 2744, `@wiki.group(name="ledger")` line 3315, and several `wiki.add_command(LazyGroup(...))` registrations at lines 2710-2735.
- `"rapidfuzz>=3.0"` — core dependency (packages/ai-parrot/pyproject.toml:70).
- `op_remember` builds ids as `"mem-" + sha1(f"{title}::{category}")[:12]` (parrot/knowledge/wiki/operations.py:351-445).
- Wiki query fetch limit `_QUERY_FETCH_LIMIT = 30` (parrot/knowledge/wiki/operations.py:173).

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.knowledge.glossary`~~ / ~~`parrot.knowledge.wiki.glossary`~~ — no glossary module exists; no tracked file name contains "glossar"/"glosario". The single "glossary" mention in source is unrelated (`parrot_tools/multidb.py`).
- ~~`GlossaryStore`, `GlossaryService`, `GlossaryMatcher`, `GlossaryMixin`, `GlossaryTerm`~~ — none exist; all are to be created.
- ~~`define_term` tool~~ — does not exist.
- ~~A `term` page category or `alias_of` / `related_term` / `defines` relation in `parrot/knowledge/`~~ — not used anywhere today.
- ~~`WikiPageRecord.aliases`~~ — there is no alias field; `attrs` is `dict[str, str]` (string values only).
- ~~A `UserPromptSubmit` hook in the wiki's Claude Code integration~~ — `parrot/knowledge/wiki/claude_code/hook.py` only implements `run_pre_tool_use_hook` (PreToolUse nudges); the installer merges only a `PreToolUse` entry.
- ~~A generic "context provider" abstraction on `AbstractBot`~~ — none exists; request-time context is added through named `_build_*_context` methods and prompt layers.
- ~~A generic tenant ContextVar~~ — the only tenant binding is skill-specific (`current_skill_tenant` / `bind_skill_tenant`).
- ~~`MetricMatcher` returning several matches~~ — `match()` returns a single winner tuple or `None`; it cannot be reused as-is for multi-term detection.
- ~~A `wiki_remember` category with aliases or a matching index~~ — `concept` memories are plain pages.

---

## Parallelism Assessment

- **Internal parallelism**: moderate. After the term model and the plane exist, three strands are
  independent: the matcher (pure, no I/O), the bot adapter (mixin + prompt layer + `define_term`),
  and the wiki adapter (namespace mount, CLI group, MCP tools, `op_query` preamble). The gap queue
  depends on the plane and the matcher.
- **Cross-feature independence**: the wiki adapter edits `cli.py`, `mcp_server.py` and
  `operations.py`, which are high-traffic files for SDD-tooling work; check in-flight specs
  touching them before starting. The bot adapter adds a new mixin file and does not need to edit
  `bots/abstract.py`.
- **Recommended isolation**: per-spec
- **Rationale**: the strands share the model and the plane, and the first tasks are strictly
  sequential; the parallel window is short and the shared wiki files make sub-worktree merges
  costlier than the time saved.

---

## Open Questions

- [x] Who consumes the glossary in v1? — *Owner: Jesus Lara*: both runtime business agents and coding agents on the repo wiki, from the start.
- [x] Where do terms come from in v1? — *Owner: Jesus Lara*: manual curation plus a gap queue of unmatched candidates; no LLM extraction.
- [x] How does a definition reach the agent? — *Owner: Jesus Lara*: automatic injection of short definitions plus a `define_term` tool for the long body.
- [x] How is a term scoped? — *Owner: Jesus Lara*: global glossary plus a per-tenant overlay that shadows it, as with per-tenant skills.
- [x] What happens when an alias has several senses? — *Owner: Jesus Lara*: inject all candidate senses; the answering model chooses.
- [x] Which detection lanes ship in v1? — *Owner: Jesus Lara*: lexical plus typo-tolerant fuzzy; no embeddings, no LLM.
- [x] Where does the runtime glossary live? — *Owner: Jesus Lara*: in a dedicated glossary plane mounted by both the wiki and bots.
- [x] Tenant layout of the plane? — *Owner: Jesus Lara*: one plane per tenant — a global `glossary/` directory plus `tenants/{tenant}/glossary/`, mirroring the skills layout; a tenant never opens another tenant's file.
- [x] How is the request tenant resolved? — *Owner: Jesus Lara*: generalise the skill-named binding into a neutral request-tenant binding shared by skills and glossary; the current skill names stay as aliases.
- [x] Is the fuzzy lane on or off by default? — *Owner: Jesus Lara*: on by default; a per-agent switch turns it off.
- [x] Fuzzy thresholds? — *Owner: Jesus Lara*: conservative — fuzzy only for aliases of 6+ characters; 1 edit up to 9 characters, 2 edits from 10; acronyms and short aliases are exact-only; configurable per agent.
- [x] Budget defaults for the injected block? — *Owner: Jesus Lara*: 12 terms / about 600 tokens, one-hop expansion capped at 3 extra terms; configurable per agent.
- [x] Gap-queue heuristics and retention? — *Owner: Jesus Lara*: atypical shapes only (upper-case acronyms, CamelCase, tokens with digits or hyphens, quoted phrases), no common-word list; candidates not seen again within 90 days are purged.
- [x] Is prompt-time injection for coding agents in v1 scope? — *Owner: Jesus Lara*: yes — v1 ships a prompt-submission hook in addition to the `wiki_query` preamble.
- [x] Which coding hosts get prompt-time injection in v1? — *Owner: Jesus Lara*: all three are mandatory — Claude Code, codex and agy. The codex / agy hook surfaces are unverified: the spec must probe them first and, where no prompt-submission event exists, deliver the injection through an alternative mechanism.
- [x] Which storage backends must the glossary plane support in v1? — *Owner: Jesus Lara*: SQLite only; the Postgres / Arango wiki backends are out of scope.
- [ ] Where the planes live by default. Proposed, following the decisions above: `.parrot/glossary/` for the repository wiki (next to `.parrot/ledger/`), and `AGENTS_DIR/{agent_id}/glossary/` plus `AGENTS_DIR/{agent_id}/tenants/{tenant}/glossary/` for bots — is the bot glossary per agent, or shared by all agents of a deployment? — *Owner: Jesus Lara*
- [x] Is a Markdown-with-frontmatter import/export format for terms in v1 scope? — *Owner: Jesus Lara*: yes, both import and export; the plane stays the source of truth.
- [x] On which bot calls is the glossary injected in v1? — *Owner: Jesus Lara*: `ask`, `ask_stream` and `invoke` — every path that sends a user question to the LLM.
