---
# SDD flow type and base branch (FEAT-145).
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-tools]
tags: [wikitoolkit, glossary, term-matching, context-injection, multi-tenant]
docs:
  policy: required
  pages:
    - wiki/knowledge/glossary.md
    - wiki/skills/per-tenant-skills.md
  api_modules:
    - parrot.knowledge.wiki.glossary
    - parrot.bots.mixins.glossary
    - parrot.utils.tenancy
---

# Feature Specification: Glossary of Terms Integrated into WikiToolkit

**Feature ID**: FEAT-917
**Date**: 2026-12-01
**Author**: Jesus Lara (with Claude)
**Status**: approved
**Target version**: next minor release

---

## 1. Motivation & Business Requirements

### Problem Statement

Questions sent to an agent routinely contain **internal terms** — company jargon, acronyms,
project nicknames — that cannot be found on the Internet and that the model has no way to know.
Two kinds of agent are affected:

- **Business agents at runtime** (ai-parrot bots answering end users): a tenant's jargon
  ("la sábana" = the weekly consolidated sales report) is read with its everyday meaning.
- **Coding agents on the repository wiki** (Claude Code, codex, agy, `sdd-worker`): project terms
  (seat, lane, plane, fast lane, sync-down…) are only explained by scattered prose.

Asking the LLM to "list the terms in the question, then look them up" fails in the case that
matters most: **a model does not know what it does not know**. Jargon that collides with an
ordinary word is not flagged as unknown; it is silently misread. The glossary is a *closed
vocabulary*, so finding which of its terms appear in a question is a **matching** problem, not a
generation problem.

Today nothing fills this gap: the wiki has free-form `concept` memories (`wiki_remember`) with no
aliases and no matching index, and the bot request pipeline has no step that resolves vocabulary
before the LLM call.

### Goals

- G1. A **dedicated glossary plane** (SQLite only) that both the repository wiki and bots mount.
- G2. Deterministic detection of glossary terms in free text: exact longest-match plus a
  typo-tolerant fuzzy lane that is **on by default**; no LLM and no embeddings on that path.
- G3. Bots inject the short definitions of every detected term on `ask`, `ask_stream` and
  `invoke`, within a default budget of **12 terms / about 600 tokens**, with one-hop expansion
  capped at 3 extra terms; a `define_term` tool returns the long body.
- G4. Deployment layout: a **shared glossary plus a per-agent override**, each with a per-tenant
  overlay. Shadow order: agent-tenant > agent > shared-tenant > shared.
- G5. One neutral request-tenant resolver shared by skills and glossary; skill-named functions
  remain as aliases with unchanged behaviour.
- G6. Coding agents get the same definitions two ways: a preamble in `wiki_query` /
  `wikitoolkit query`, and **prompt-time injection by hook in Claude Code, codex and agy** (all
  three mandatory, all three verified by live probe).
- G7. Curation through a `wikitoolkit glossary` noun group and MCP tools, including a **gap
  queue** of unmatched jargon-looking tokens and **Markdown import / export**.
- G8. A glossary failure never fails a request, a query or a hook.

### Non-Goals (explicitly out of scope)

- LLM-based term extraction at ingest, embedding-based matching and LLM disambiguation.
- Postgres / ArangoDB backends for the glossary plane.
- Asking the user to disambiguate: all candidate senses are injected and the model chooses.
- Injection on the legacy `conversation()` path.
- Remote (`wikitoolkit serve` proxy) execution of the `wikitoolkit glossary` CLI; the MCP
  operations are the remote surface.
- A standalone relational glossary service and a file-first glossary were rejected in the
  brainstorm — see `sdd/proposals/wiki-glossary-terms.brainstorm.md` Options B and C.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:72e0c19eb07ff91eb6fdad57d40b0b30a323e1674f3f3797ae92abad05f005dc evaluation_digest=sha256:17f8ec3a810a92c5542c0d8d277bc81e8afee244da5f99d0578d20548331c802 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

A new subpackage `parrot.knowledge.wiki.glossary` adds a **glossary plane**: a specialisation of
`SQLiteWikiStore` living in its own directory, opened by a service `from_root` / `from_dir`, in
the same shape as the ledger and schema planes. Each term sense is a page (`category="term"`,
id `term:<slug>` or `term:<slug>.<sense>`): title = canonical name, summary = short definition,
body = long explanation, page attributes = aliases, language, status, case-sensitivity and
replacement. A small table in the same database holds the gap queue.

Every term mutation also rewrites a **compiled alias bank** (`bank.json`) next to the database.
The bank is the only thing the detection path reads: a pure, stdlib-importable `GlossaryMatcher`
resolves a text against it. Two adapters consume the matcher:

- **Bots** — `GlossaryMixin` composes the effective bank for the request (up to four layers),
  matches the question, binds the rendered block to a ContextVar for the duration of the call,
  and appends it in a cooperative `create_system_prompt` override. A `GlossaryToolkit` exposes
  `define_term`.
- **Wiki** — the repository plane (`<shared root>/.parrot/glossary/`) is attached to the
  federated wiki as a read-only `glossary` namespace with overlay prefix `term`, glossary
  operations are added to the transport-neutral registry, `wiki_query` and `wikitoolkit query`
  prepend a definitions preamble, and a light `glossary-hook` entry point injects definitions at
  prompt time for the three coding hosts.

Tenant scoping reuses the codebase's single tenant ContextVar
(`parrot.observability.context.current_tenant`, FEAT-710). What is generalised is the
**resolution chain**, extracted into `parrot.utils.tenancy.resolve_request_tenant` so the
glossary can resolve the tenant before `BaseBot` binds it.

### Component Diagram

```
                       ┌──────────────── glossary plane (one per layer) ───────────────┐
 curation              │  glossary.db  (GlossaryStore ⊂ SQLiteWikiStore)                │
 wikitoolkit glossary ─┼─▶ pages category=term · page_attrs · edges · glossary_gaps     │
 MCP glossary_* tools  │  bank.json    (compiled alias bank, rewritten on every write)  │
 Markdown import/export└───────────────┬───────────────────────────────┬───────────────┘
                                       │ bank.json                     │ store (read-only)
                                       ▼                               ▼
                             GlossaryMatcher                 FederatedWikiStore
                         (exact lane + fuzzy lane)          namespace "glossary" (term:)
                            │              │                           │
            ┌───────────────┘              └──────────────┐            ▼
            ▼                                             ▼     wiki_query preamble
   GlossaryMixin (bots)                         glossary-hook (coding hosts)
   ask / ask_stream / invoke                    claude: UserPromptSubmit
   → ContextVar → create_system_prompt          codex:  UserPromptSubmit
   GlossaryToolkit.define_term                  agy:    PreInvocation
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `SQLiteWikiStore` | extends | `GlossaryStore` adds the `glossary_gaps` table, like `LedgerStore` adds `ledger_state` |
| `WikiProjectConfig` | extends | new `glossary_path(root)` next to `ledger_path` / `schema_path` |
| `WikiOperationContext` / `_SPECS` / `mounted_operation_names` / `_operation_invoke` | extends | new `glossary_service` field and `mount="glossary"` operations |
| `abuild_wiki_tools` (`mcp_server.py`) | extends | opens the service, attaches a read-only `NamespaceHandle(name="glossary")` |
| `op_query`, `wikitoolkit query` | modifies | definitions preamble for terms found in the query text |
| `wiki` click group | extends | lazy `glossary` noun group; hidden `glossary-hook` command |
| `wikitoolkit` console entry (`entry.py`) | modifies | light dispatch of `glossary-hook` |
| `AbstractBot.create_system_prompt` / `BaseBot.ask` / `ask_stream` / `invoke` | wraps | cooperative overrides in `GlossaryMixin`; neither file is edited |
| `parrot.skills.tenancy` / `SkillRegistryMixin._resolve_tenant` | modifies | delegate to the neutral resolver; names and behaviour preserved |
| Claude Code / codex / agy wiki installers | extends | prompt-hook entry per host |
| `parrot_tools.wiki` | extends | framework wrappers for the glossary operations |

### Data Models

```python
TermStatus = Literal["active", "deprecated"]
MatchLane = Literal["exact", "fuzzy"]
GlossaryLayer = Literal["agent_tenant", "agent", "shared_tenant", "shared", "repo"]

class GlossaryTerm(BaseModel):
    """One sense of one term."""
    model_config = ConfigDict(extra="forbid")
    name: str                      # canonical name, human spelling
    sense: str | None = None       # kebab-case key; required when the name has several senses
    definition: str                # short definition, 1–2 sentences (<= 400 chars)
    body: str = ""                 # long explanation (markdown)
    aliases: list[str] = []        # acronyms, variants, plurals, other languages
    language: str | None = None    # BCP-47 tag of the definition
    status: TermStatus = "active"
    case_sensitive: bool = False   # exact-only, compared without casefolding (acronyms)
    replaced_by: str | None = None # term id; only meaningful when status == "deprecated"
    related: list[str] = []        # term ids  → `related_term` edges
    defines: list[str] = []        # wiki page / symbol ids → `defines` edges

class BankEntry(BaseModel):
    """One sense as stored in bank.json and seen by the matcher."""
    term_id: str
    name: str
    definition: str
    aliases: list[str]             # normalized forms, name included
    case_sensitive: bool = False
    status: TermStatus = "active"
    replaced_by: str | None = None
    related: list[str] = []
    layer: GlossaryLayer = "repo"

class AliasBank(BaseModel):
    schema_version: int = 1
    version: str                   # plane version stamp at compile time
    entries: list[BankEntry]

class TermMatch(BaseModel):
    surface: str                   # text as written in the question
    alias: str                     # normalized alias that matched
    lane: MatchLane
    confidence: float              # 1.0 exact; 1 - distance/len(alias) fuzzy
    senses: list[BankEntry]        # every candidate sense, highest-precedence layer first

class GlossaryBudget(BaseModel):
    max_terms: int = 12
    max_tokens: int = 600
    max_expansion: int = 3

class GapCandidate(BaseModel):
    token: str
    count: int
    first_seen: str                # ISO-8601 UTC
    last_seen: str
    status: Literal["open", "dismissed"] = "open"
```

Term id rule: `term:<slug>` where `<slug>` is the normalized name with spaces replaced by `-`;
`term:<slug>.<sense>` when `sense` is set. Page attributes are strings: `aliases` is a JSON
array, `case_sensitive` is `"0"` / `"1"`.

### New Public Interfaces

```python
from parrot.knowledge.wiki.glossary import (
    GlossaryService, GlossaryStore, GlossaryMatcher, GlossaryView, GlossaryTerm, GlossaryBudget,
)
from parrot.bots.mixins.glossary import GlossaryMixin
from parrot.utils.tenancy import resolve_request_tenant

class SupportAgent(GlossaryMixin, Agent):
    glossary_tenant_based = True
```

CLI: `wikitoolkit glossary add|show|list|edit|deprecate|remove|import|export|gaps|resolve|rebuild-bank`.
MCP: `glossary_define`, `glossary_resolve`, `glossary_list`, `glossary_add`, `glossary_gaps`.

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Request-tenant resolver | yes | signatures and resolution order fixed below; aliases keep current names | — |
| M2: Models and ids | yes | every field and the id rule fixed in §2 Data Models | — |
| M3: Plane (store, service, locations, bank) | yes | mirrors `SchemaStore` / `SchemaPlaneService`; table DDL and file names fixed below | — |
| M4: Matcher | yes | both lanes, thresholds and tie-breaks fixed below | — |
| M5: View and rendering | yes | layer order, budget order and block format fixed below | — |
| M6: Gap queue | yes | token shapes, table and retention fixed below | — |
| M7: Markdown import / export | yes | file format fixed below | — |
| M8: Operations and wiki mount | yes | operation names, mount key and edit sites fixed | — |
| M9: CLI | yes | verbs and options fixed below | — |
| M10: Bot mixin and toolkit | yes | override set, ContextVar and attributes fixed below | — |
| M11: Prompt hook runtime | yes | events, payload keys and envelopes verified live for the three hosts (§6 Host hook facts); per-host contract fixed below | — |
| M12: Host installers | yes | hook entry shape per host fixed below; merge-by-command (Claude Code, codex) and own named group (agy) | — |
| M13: Documentation | yes | page paths fixed in §10 | — |

### Module 1: Request-tenant resolver
- **Path**: `packages/ai-parrot/src/parrot/utils/tenancy.py` (new); modifies
  `parrot/skills/tenancy.py` and `parrot/skills/mixin.py`
- **Responsibility**: one resolution chain and one binding API over the existing
  `current_tenant` ContextVar. `parrot.skills.tenancy` keeps `validate_tenant_id`,
  `RESERVED_TENANT_NAMES`, `current_skill_tenant`, `bind_skill_tenant` and `reset_skill_tenant`
  as re-exported aliases; `SkillRegistryMixin._resolve_tenant` delegates and keeps its
  `tenant_based` gate. `"glossary"` and `"_glossary"` are added to the reserved names.
- **Depends on**: nothing in this spec.
- **Interface Skeleton**:
  ```python
  # parrot/utils/tenancy.py  (new)
  from parrot.observability.context import current_tenant  # verified: parrot/observability/context.py:85

  RESERVED_TENANT_NAMES: frozenset[str]   # moved from parrot/skills/tenancy.py:24, plus "glossary", "_glossary"

  def validate_tenant_id(value: str) -> str:
      """Return ``value`` when it is a safe, non-reserved tenant id; raise ValueError otherwise.
      Body moved unchanged from parrot/skills/tenancy.py:46."""

  def current_request_tenant() -> Optional[str]:
      """Return the tenant bound to the current asyncio task, if any."""

  def bind_request_tenant(tenant: Optional[str]) -> Token:
      """Bind ``tenant`` for the current task and return its reset token."""

  def reset_request_tenant(token: Token) -> None:
      """Undo a prior bind_request_tenant call."""

  def resolve_request_tenant(
      explicit: Optional[str] = None,
      ctx: Optional[Any] = None,
      default: Optional[str] = None,
  ) -> Optional[str]:
      """First non-None of: explicit, ctx.kwargs["tenant"], current_request_tenant(), default —
      validated with validate_tenant_id. Returns None when all are None.
      Raises ValueError when the chosen candidate is not a valid tenant id."""

  # parrot/skills/mixin.py  (modifies parrot/skills/mixin.py:146)
  def _resolve_tenant(self, explicit=None, ctx=None) -> Optional[str]:
      """Unchanged contract. Body delegates candidate selection and validation to
      resolve_request_tenant(explicit, ctx, default=<instance tenant_id>); the tenant_based
      gate and its one-time debug log stay here."""
  ```

### Module 2: Models and ids
- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/{__init__,models}.py` (new)
- **Responsibility**: the §2 data models, the id rule and the page ↔ term mapping. `__init__`
  resolves exports lazily (PEP 562), like `parrot/knowledge/wiki/__init__.py`.
- **Depends on**: nothing in this spec.
- **Interface Skeleton**:
  ```python
  # glossary/models.py  (new)
  TERM_CATEGORY = "term"
  TERM_ID_PREFIX = "term:"
  REL_RELATED = "related_term"
  REL_DEFINES = "defines"

  def term_id_for(name: str, sense: str | None = None) -> str:
      """``term:<slug>`` or ``term:<slug>.<sense>``; slug = normalize_text(name) with '-' for spaces.
      Raises ValueError when the slug is empty or ``sense`` is not kebab-case."""

  def term_to_page(term: GlossaryTerm, *, asserted_by: str | None = None) -> WikiPageRecord:
      """Map a term to its page: category 'term', origin 'authored', attrs as strings."""

  def page_to_term(page: Mapping[str, Any], attrs: Mapping[str, str]) -> GlossaryTerm:
      """Inverse of term_to_page. Raises ValueError on a page that is not a term."""
  ```

### Module 3: Plane — store, service, locations, bank
- **Path**: `glossary/{store,service,locations,bank}.py` (new); modifies
  `parrot/knowledge/wiki/project.py`
- **Responsibility**: persistence and lifecycle of one plane. Every term mutation bumps the
  `glossary_version` meta key and rewrites `bank.json` atomically (temp file + rename).
  `locations` owns every path rule. Planes are created only by an explicit write.
- **Depends on**: M2.
- **Interface Skeleton**:
  ```python
  # glossary/locations.py  (new)
  DB_NAME = "glossary.db"
  BANK_NAME = "bank.json"
  SHARED_DIRNAME = "_glossary"      # AGENTS_DIR/_glossary
  AGENT_DIRNAME = "glossary"        # AGENTS_DIR/{agent_id}/glossary

  def layer_dirs(agents_dir: Path, agent_id: str, tenant: str | None) -> list[tuple[GlossaryLayer, Path]]:
      """Plane directories in precedence order, highest first:
      agent_tenant  AGENTS_DIR/{agent_id}/tenants/{tenant}/glossary   (only when tenant)
      agent         AGENTS_DIR/{agent_id}/glossary
      shared_tenant AGENTS_DIR/_glossary/tenants/{tenant}             (only when tenant)
      shared        AGENTS_DIR/_glossary
      Paths are built with secure_path; a missing directory is returned anyway."""

  # parrot/knowledge/wiki/project.py  (modifies project.py:770 — add before schema_path)
  def glossary_path(self, root: Path) -> Path:
      """``<root>/.parrot/glossary`` — directory of the repository glossary plane."""

  # glossary/store.py  (new)
  class GlossaryStore(SQLiteWikiStore):  # verified: parrot/knowledge/wiki/store.py:1265
      """SQLiteWikiStore specialisation for glossary.db: adds the glossary_gaps table."""
      @asynccontextmanager
      async def glossary_transaction(self, operation: str) -> AsyncIterator[aiosqlite.Connection]:
          """Yield a connection inside ``_write(operation)``; creates glossary_gaps on first use.
          Propagates WikiStoreBusy unchanged."""

  # glossary/service.py  (new)
  class GlossaryService:
      def __init__(self, store: GlossaryStore, plane_dir: Path, *, layer: GlossaryLayer = "repo") -> None: ...
      @classmethod
      def from_root(cls, root: Path | None = None) -> "GlossaryService":
          """Open (creating) the repository plane at config.glossary_path(find_shared_root(root))."""
      @classmethod
      def from_dir(cls, plane_dir: Path, *, layer: GlossaryLayer = "repo", read_only: bool = True) -> "GlossaryService":
          """Open a plane at an explicit directory; creates it only when read_only is False."""
      @property
      def store(self) -> GlossaryStore: ...
      async def version(self) -> str:
          """Current glossary_version meta value ('' for an empty plane)."""
      async def add_term(self, term: GlossaryTerm, *, asserted_by: str | None = None) -> str:
          """Upsert the term page, attrs and edges; bump version; rewrite the bank. Returns the term id.
          Raises ValueError when an alias already belongs to another term id with the same name and
          no ``sense`` distinguishes them."""
      async def get_term(self, ref: str) -> GlossaryTerm | None:
          """Resolve ``ref`` as a term id, then canonical name, then alias."""
      async def list_terms(self, *, status: TermStatus | None = None) -> list[GlossaryTerm]: ...
      async def remove_term(self, term_id: str) -> bool: ...
      async def deprecate_term(self, term_id: str, *, replaced_by: str | None = None) -> bool: ...
      async def compile_bank(self) -> AliasBank:
          """Build the bank from the plane (active and deprecated terms)."""
      async def rebuild_bank(self) -> Path:
          """Recompile and atomically rewrite bank.json; returns its path."""

  # glossary/bank.py  (new — stdlib imports ONLY at module level)
  def load_bank(plane_dir: Path) -> dict[str, Any] | None:
      """Read bank.json as a plain dict; None when missing, unreadable or schema_version != 1."""
  def merge_banks(banks: Sequence[dict[str, Any]]) -> dict[str, Any]:
      """Merge banks given highest precedence first: an entry is dropped when an earlier bank has an
      entry with the same normalized name; an alias already claimed by an earlier bank is removed
      from a later entry. Same-layer senses of one name are all kept."""
  ```
  `glossary_gaps` DDL: `token TEXT PRIMARY KEY, count INTEGER NOT NULL, first_seen TEXT NOT NULL,
  last_seen TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open'`.

### Module 4: Matcher
- **Path**: `glossary/matcher.py` (new — stdlib imports only at module level; `rapidfuzz` is
  imported lazily inside the fuzzy lane and its absence disables that lane)
- **Responsibility**: resolve a text to an ordered list of matches against a bank dict.
- **Depends on**: M3 (`bank.py` shapes only).
- **Rules**:
  - *Normalization*: casefold, NFKD accent strip, non-alphanumerics to spaces, collapse
    whitespace — the algorithm of `parrot.metrics.matching.normalize`, reimplemented here so the
    hook path does not import `parrot.metrics`. Token offsets into the original text are kept.
  - *Exact lane*: n-grams from the longest alias token length (capped at 6) down to 1; greedy,
    left to right, longest first; a consumed span cannot match again. A `case_sensitive` alias
    is compared against the original token with accents stripped but case kept.
  - *Fuzzy lane* (when enabled): for each unconsumed n-gram, candidate aliases with the same
    token count, not `case_sensitive`, and normalized length ≥ 6. Allowed Levenshtein distance:
    1 for length 6–9, 2 for length ≥ 10. The closest alias wins; a tie keeps every tied sense.
  - *Order of results*: position in the text. *Input cap*: 4 000 characters; the tail is ignored.
  - *Spans*: every match dict also carries `span: (start, end)` (offsets of `surface` in the input). One
    matcher is shared by concurrent requests, so callers that need spans (the gap queue) read them from the
    matches, never from the matcher's per-call state.
- **Interface Skeleton**:
  ```python
  FUZZY_MIN_ALIAS_LEN = 6
  MAX_NGRAM = 6
  MAX_INPUT_CHARS = 4000

  def normalize_text(text: str) -> str:
      """Casefold, strip accents and punctuation, collapse whitespace."""

  class GlossaryMatcher:
      def __init__(self, bank: Mapping[str, Any], *, fuzzy: bool = True) -> None:
          """Index the bank by normalized alias and by alias token count."""
      def match(self, text: str) -> list[dict[str, Any]]:
          """Return match dicts (keys of TermMatch) in text order. Never raises: on an internal
          error it logs at warning level and returns []."""
      def consumed_spans(self) -> list[tuple[int, int]]:
          """Character spans consumed by the last match() call (used by the gap heuristics)."""
  ```

### Module 5: View and rendering
- **Path**: `glossary/{view,render}.py` (new)
- **Responsibility**: `GlossaryView` composes layers into one bank and caches the merged bank and
  its matcher per `(agent_id, tenant)`; it re-reads a layer's bank when its file modification
  time changes, checked at most once every 30 seconds. `render` turns matches into the block.
- **Depends on**: M3, M4.
- **Rules**:
  - *Budget order*: higher-precedence layer first, then exact before fuzzy, then longer alias
    first. Terms beyond `max_terms` or `max_tokens` are dropped and listed by name in the tail.
  - *One-hop expansion*: terms named in `related` of an included sense are appended while
    `max_expansion` and the token budget allow.
  - *Block format* (plain text, rendered literally):
    ```
    <glossary>
    Internal terms used in this request. Apply these meanings.
    - <name> (also: <alias>, <alias>): <definition>
    - <name> — <N> senses, pick the one that fits:
      1. <definition>
      2. <definition>
    - <name> (possible match for "<surface>"): <definition>
    - <name> (deprecated, use <replacement name>): <definition>
    Also known, not shown — call define_term: <name>, <name>
    </glossary>
    ```
- **Interface Skeleton**:
  ```python
  # glossary/render.py  (new — stdlib only)
  def render_glossary_block(matches: Sequence[Mapping[str, Any]], bank: Mapping[str, Any], *,
                            max_terms: int = 12, max_tokens: int = 600, max_expansion: int = 3,
                            tool_hint: str | None = "define_term") -> str:
      """Return the block, or '' when there is nothing to render. ``tool_hint=None`` omits the tail."""

  # glossary/view.py  (new)
  class GlossaryView:
      def __init__(self, layers: Sequence[tuple[GlossaryLayer, Path]], *, fuzzy: bool = True,
                   refresh_seconds: float = 30.0) -> None: ...
      def resolve(self, text: str) -> list[dict[str, Any]]:
          """Matches for ``text`` against the merged bank; [] when no layer has a bank."""
      def render(self, matches: Sequence[Mapping[str, Any]], budget: GlossaryBudget) -> str: ...
      def lookup(self, ref: str) -> list[dict[str, Any]]:
          """Bank entries whose id, name or alias equals ``ref`` (normalized), highest layer first."""
      @property
      def bank(self) -> Mapping[str, Any]: ...
      @property
      def layers(self) -> list[tuple[GlossaryLayer, Path]]:
          """The composed (layer, plane_dir) pairs; define_term uses them to read a term's long body."""
  ```

### Module 6: Gap queue
- **Path**: `glossary/gaps.py` (new); extends `GlossaryService`
- **Responsibility**: find jargon-looking tokens that matched nothing, count them, list, promote,
  dismiss and purge. Only the token, counters and timestamps are stored — never the question.
- **Depends on**: M3, M4.
- **Rules**: a candidate is a token outside every consumed span that is an upper-case acronym
  (2–10 characters, letters and digits, at least two letters), a CamelCase or mixedCase
  identifier, a token containing a digit, hyphen or underscore together with a letter, or a
  quoted phrase of at most 5 words. Dismissed tokens are never recorded again. `purge` deletes
  `open` rows whose `last_seen` is older than 90 days. At most 20 candidates are recorded per
  text.
- **Interface Skeleton**:
  ```python
  # glossary/gaps.py  (new — stdlib only)
  GAP_RETENTION_DAYS = 90
  MAX_GAPS_PER_TEXT = 20
  def jargon_candidates(text: str, consumed: Sequence[tuple[int, int]]) -> list[str]:
      """Candidate tokens in text order, de-duplicated, capped at MAX_GAPS_PER_TEXT."""

  # glossary/service.py  (extends GlossaryService)
  async def record_gaps(self, tokens: Sequence[str]) -> int:
      """Upsert counters for ``tokens``; returns rows written. A busy writer lock is swallowed
      (returns 0)."""
  async def list_gaps(self, *, status: str = "open", limit: int = 50) -> list[GapCandidate]:
      """Rows ordered by count descending, then last_seen descending."""
  async def dismiss_gap(self, token: str) -> bool: ...
  async def promote_gap(self, token: str, term: GlossaryTerm) -> str:
      """add_term(term) with ``token`` added to its aliases, then delete the gap row."""
  async def purge_gaps(self, *, now: datetime | None = None) -> int: ...
  ```

### Module 7: Markdown import / export
- **Path**: `glossary/markdown.py` (new)
- **Responsibility**: one term sense per `.md` file. Frontmatter keys: `name` (required),
  `sense`, `aliases`, `language`, `status`, `case_sensitive`, `replaced_by`, `related`,
  `defines`. The first paragraph after the frontmatter is the short definition; the rest is the
  body. File name on export: `<slug>[.<sense>].md`. Import is an idempotent upsert by term id;
  the plane stays the source of truth.
- **Depends on**: M2, M3.
- **Interface Skeleton**:
  ```python
  def parse_term_file(path: Path) -> GlossaryTerm:
      """Raises ValueError naming the file and the offending key."""
  def render_term_file(term: GlossaryTerm) -> str: ...
  async def import_terms(service: GlossaryService, source: Path, *, asserted_by: str | None = None
                         ) -> tuple[int, list[str]]:
      """Import one file or every ``*.md`` under a directory. Returns (imported, errors); a bad
      file is reported and skipped, never fatal."""
  async def export_terms(service: GlossaryService, target_dir: Path) -> int: ...
  async def sync_from_source(service: GlossaryService, source_dir: Path) -> tuple[int, int, list[str]]:
      """Make the plane mirror ``source_dir``: upsert every term file (recording its relative path
      in the page attr ``source_file``) and remove terms whose ``source_file`` no longer exists.
      Terms without ``source_file`` are left alone. Returns (upserted, removed, errors).
      A missing directory is an empty source (git drops an emptied directory), so its file-backed
      terms are removed; two files defining one term id are reported and the file named after
      the id wins."""
  def write_through(term: GlossaryTerm, source_dir: Path) -> Path:
      """Write (or overwrite) the term's file under ``source_dir``; returns its path."""
  def remove_source_file(term_id: str, source_dir: Path) -> bool: ...
  ```
- **Repository sharing**: `WikiProjectConfig.glossary_source` (default `"wiki/glossary"`,
  relative to the project root) names the tracked directory. `wikitoolkit build` calls
  `sync_from_source` on the repository plane after its normal build; a failure there is a
  warning, never a build failure. `wikitoolkit glossary add | edit | deprecate | remove` on the
  repository plane (no `--dir`) also write through to that directory. Deployment planes
  (`--dir`, bots) have no source directory and are unaffected.

### Module 8: Operations and wiki mount
- **Path**: `glossary/operations.py` (new); modifies `parrot/knowledge/wiki/transport.py`,
  `mcp_server.py`, `operations.py`; new `packages/ai-parrot-tools/src/parrot_tools/wiki/glossary.py`;
  modifies `parrot_tools/wiki/tools.py`
- **Responsibility**: transport-neutral glossary operations, their registration under
  `mount="glossary"` (mounted whenever a glossary service is present), the read-only namespace
  attachment, the `wiki_query` preamble and the framework tool wrappers.
- **Mount rule**: the MCP server opens the repository plane only when
  `config.glossary_path(root) / "glossary.db"` already exists — it never creates a plane — so
  every existing configuration (and its golden MCP manifest) is unchanged. A new
  `glossary_present` manifest configuration covers the mounted surface.
- **Single source for descriptions**: `glossary/operations.py` exports
  `GLOSSARY_OPERATIONS: dict[str, tuple[type[BaseModel], str]]` (name → input model,
  description); the `_SPECS` entries and the framework wrappers both read it, because the
  manifest test asserts that each wrapper's description and schema equal its descriptor's.
- **Depends on**: M3, M4, M5, M6.
- **Interface Skeleton**:
  ```python
  # glossary/operations.py  (new)
  class GlossaryDefineInput(BaseModel):
      term: str = Field(..., description="Term id, canonical name or alias")
  class GlossaryResolveInput(BaseModel):
      text: str = Field(..., description="Free text to scan for glossary terms")
      budget_tokens: int = Field(default=600)
  class GlossaryListInput(BaseModel):
      status: str | None = Field(default=None, description="active|deprecated")
  class GlossaryAddInput(BaseModel):
      name: str; definition: str; aliases: list[str] = []; body: str = ""
      sense: str | None = None; language: str | None = None; case_sensitive: bool = False
  class GlossaryGapsInput(BaseModel):
      limit: int = Field(default=50)

  async def op_glossary_define(service: GlossaryService, params: GlossaryDefineInput) -> OperationResult: ...
  async def op_glossary_resolve(service: GlossaryService, params: GlossaryResolveInput) -> OperationResult: ...
  async def op_glossary_list(service: GlossaryService, params: GlossaryListInput) -> OperationResult: ...
  async def op_glossary_add(service: GlossaryService, params: GlossaryAddInput) -> OperationResult: ...
  async def op_glossary_gaps(service: GlossaryService, params: GlossaryGapsInput) -> OperationResult: ...

  def glossary_preamble(plane_dir: Path | None, text: str, *, budget_tokens: int) -> str:
      """Definitions block for ``text`` from the repository bank, or '' — never raises.
      Uses at most min(600, budget_tokens // 4) tokens and ``tool_hint='glossary_define'``."""

  # parrot/knowledge/wiki/operations.py  (modifies operations.py:305)
  async def op_query(store, params, **context) -> OperationResult:
      """Unchanged signature. When ``context.get('glossary_dir')`` is set, the packed text is
      prefixed with glossary_preamble(...) and the packing budget is reduced by its size."""

  # parrot/knowledge/wiki/transport.py  (modifies transport.py:273, :317, :322, :511)
  #   WikiOperationContext.glossary_service: Any | None = None
  #   _SPECS: five entries with mount "glossary" — glossary_define, glossary_resolve,
  #           glossary_list, glossary_add, glossary_gaps
  #   mounted_operation_names: mount "glossary" when ctx.glossary_service is not None
  #   _operation_invoke: bind the five operations; wiki_query passes glossary_dir

  # parrot_tools/wiki/glossary.py  (new)
  def create_glossary_tools(service: GlossaryService) -> list[AbstractTool]:
      """One AbstractTool per glossary operation, in the style of parrot_tools/wiki/tools.py:461."""
  ```

### Module 9: CLI
- **Path**: `glossary/cli.py` (new); modifies `parrot/knowledge/wiki/cli.py`
- **Responsibility**: the `wikitoolkit glossary` noun group, registered lazily, and the
  `wikitoolkit query` preamble. Every verb accepts `--dir <plane dir>` (default: the repository
  plane) so the same CLI curates deployment planes.
- **Depends on**: M3, M5, M6, M7.
- **Interface Skeleton**:
  ```python
  # glossary/cli.py  (new)
  @click.group(name="glossary")
  def glossary() -> None:
      """Manage the glossary of internal terms."""
  # add NAME --definition TEXT [--alias A]... [--sense S] [--body-file F] [--language L] [--case-sensitive]
  # show REF            · list [--status active|deprecated] [--json]
  # edit REF [--definition TEXT] [--add-alias A]... [--remove-alias A]... [--body-file F]
  # deprecate REF [--replaced-by REF]   · remove REF
  # import PATH         · export DIR
  # gaps list [--limit N] [--json] · gaps promote TOKEN --name NAME --definition TEXT · gaps dismiss TOKEN · gaps purge
  # resolve TEXT        (prints the block the matcher would inject)
  # rebuild-bank

  # parrot/knowledge/wiki/cli.py  (modifies cli.py:2739 — append after the `decisions` LazyGroup)
  # wiki.add_command(LazyGroup(name="glossary", import_path="parrot.knowledge.wiki.glossary.cli",
  #                            attr="glossary", help="Manage the glossary of internal terms."))
  # parrot/knowledge/wiki/cli.py  (modifies cli.py:2233 — prefix the packed text with glossary_preamble)
  ```

### Module 10: Bot mixin and toolkit
- **Path**: `packages/ai-parrot/src/parrot/bots/mixins/glossary.py` (new),
  `glossary/toolkit.py` (new); modifies `parrot/bots/mixins/__init__.py`
- **Responsibility**: `GlossaryMixin` resolves the question on `ask`, `ask_stream` and `invoke`,
  binds the rendered block to a ContextVar for the call, appends it in `create_system_prompt`,
  and records gaps in the background in the first *existing* shared plane (`shared_tenant` when a tenant is
  resolved, then `shared`); when neither has a `glossary.db`, no gap is recorded and no plane is created.
  `define_term` is registered once, on the first request whose view has at least one entry. It never edits `bots/base.py` or `bots/abstract.py`.
- **Depends on**: M1, M3, M5, M6.
- **Interface Skeleton**:
  ```python
  # parrot/bots/mixins/glossary.py  (new)
  _glossary_block: ContextVar[Optional[str]] = ContextVar("parrot_glossary_block", default=None)

  class GlossaryMixin:
      """Inject glossary definitions for terms found in the user's question."""
      glossary_enabled: bool = True
      glossary_fuzzy: bool = True
      glossary_tenant_based: bool = False
      glossary_budget: GlossaryBudget = GlossaryBudget()
      glossary_record_gaps: bool = False   # changed from True on 2026-12-01, user decision (issue:49bf39f15331)

      def _glossary_view(self, tenant: Optional[str]) -> Optional[GlossaryView]:
          """Cached view for (agent name, tenant); None when AGENTS_DIR is unresolved."""
      async def _enter_glossary(self, question: str, ctx: Optional[RequestContext],
                                tenant: Optional[str]) -> Optional[Token]:
          """Resolve tenant (only when glossary_tenant_based), match, render, bind the block and
          schedule gap recording. Returns the reset token, or None when nothing was bound.
          Never raises: any failure logs one warning and returns None."""
      def _exit_glossary(self, token: Optional[Token]) -> None: ...

      async def ask(self, question: str, *args: Any, **kwargs: Any) -> Any:
          """Bind, ``await super().ask(...)``, reset in ``finally``.
          super target verified: parrot/bots/base.py:1261."""
      async def ask_stream(self, question: str, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
          """Bind, re-yield ``super().ask_stream(...)``, reset in ``finally``.
          super target verified: parrot/bots/base.py:2103."""
      async def invoke(self, question: str, *args: Any, **kwargs: Any) -> Any:
          """Bind, ``await super().invoke(...)``, reset in ``finally``.
          super target verified: parrot/bots/base.py:802."""
      async def create_system_prompt(self, *args: Any, **kwargs: Any) -> Union[str, List]:
          """``result = await super().create_system_prompt(...)``; when a block is bound, append
          it: ``f"{result}\n\n{block}"`` for a str, a ``CacheableSegment(text=..., cacheable=False)``
          for a list. super target verified: parrot/bots/abstract.py:4470."""
      async def _add_glossary_tools(self) -> None:
          """Register GlossaryToolkit tools once, on first use."""

  # glossary/toolkit.py  (new)
  class GlossaryToolkit(AbstractToolkit):  # verified: parrot/tools/toolkit.py:225
      def __init__(self, view_provider: Callable[[], Optional[GlossaryView]], **kwargs: Any) -> None: ...
      async def define_term(self, term: str) -> str:
          """Return the full definition of an internal term: meaning, aliases, long explanation and
          related terms. Use it when a term in the conversation is unfamiliar or ambiguous."""
  ```
  The tenant passed to `_enter_glossary` is `kwargs.get("tenant")`; the view provider of the
  toolkit reads `current_request_tenant()` so `define_term` resolves against the request's view.

### Module 11: Prompt hook runtime
- **Path**: `glossary/hook.py` (new); modifies `parrot/knowledge/wiki/entry.py` and
  `parrot/knowledge/wiki/cli.py`
- **Responsibility**: `wikitoolkit glossary-hook --host claude|codex|agy`: read the host payload
  from stdin, extract the prompt, match it against the repository bank and print the host's
  context envelope. Imports stdlib plus `glossary.bank`, `glossary.matcher`, `glossary.render`
  only. Always exits 0; prints nothing when there is no bank, no prompt or no match. Internal
  time budget 1.5 s.
- **Depends on**: M3 (`bank.py`), M4, M5 (`render.py`).
- **Per-host contract** (§6 "Host hook facts"):
  - `claude` — event `UserPromptSubmit`; prompt = `payload["prompt"]`; envelope
    `{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": block}}`.
  - `agy` — event `PreInvocation`; prompt = `payload["lastUserInput"]`; envelope
    `{"injectSteps": [{"systemMessage": {"systemMessage": block}}]}`. The hook injects only when
    `payload["invocationNum"] == "0"`, so a turn with several model invocations gets the block
    once. Verified: `invocationNum` restarts at `"0"` on every user turn (§6 Host hook facts),
    so no extra state is needed.
  - `codex` — event `UserPromptSubmit`; prompt = `payload["prompt"]`; same envelope as Claude
    Code.
  - Plane lookup: the hook resolves the repository root from `payload["cwd"]` by walking up to
    the shared root, and stays silent when no bank is found. codex reported the *parent* of the
    `--cd` directory as `cwd` in the probe, so the hook must not assume `cwd` is the root.
- **Interface Skeleton**:
  ```python
  # glossary/hook.py  (new)
  HOSTS = ("claude", "codex", "agy")
  HOOK_SUBCOMMAND = "glossary-hook"

  def extract_prompt(host: str, payload: Mapping[str, Any]) -> str | None:
      """The submitted prompt for ``host``, or None when the payload does not carry one."""
  def build_envelope(host: str, block: str) -> dict[str, Any]:
      """The JSON object ``host`` expects on stdout to add ``block`` to the model context."""
  def run_prompt_hook(host: str, stdin: Optional[TextIO] = None, stdout: Optional[TextIO] = None) -> int:
      """Entry point. Always returns 0."""

  # parrot/knowledge/wiki/entry.py  (modifies entry.py:18–26)
  #   main(): when sys.argv[1] == "glossary-hook", parse ``--host`` by hand and call
  #   run_prompt_hook without importing the click CLI.
  # parrot/knowledge/wiki/cli.py  (modifies cli.py:6757 — add a hidden `glossary-hook` command
  #   next to `claude-hook`, so the click path behaves identically)
  ```

### Module 12: Host installers
- **Path**: modifies `parrot/knowledge/wiki/claude_code/{assets,installer}.py`,
  `parrot/knowledge/wiki/codex/installer.py`, `parrot/knowledge/wiki/google/installer.py`
- **Responsibility**: register the glossary prompt hook for each host, idempotently, and remove
  exactly that on uninstall.
  - Claude Code — a `UserPromptSubmit` entry merged into `.claude/settings.json`, identified
    and de-duplicated by its command like the existing PreToolUse entry.
  - codex — a `UserPromptSubmit` entry merged into `.codex/hooks.json`, identified by its
    command; every foreign event and entry in the file is preserved.
  - agy — its own named group `parrot-wiki-glossary` in `.agents/hooks.json` holding a flat
    `PreInvocation` command list; other groups are left untouched.
  - Entry shape for all three: `{"type": "command", "command": "<wikitoolkit> glossary-hook --host <host>", "timeout": 5}`.
- **Depends on**: M11.
- **Interface Skeleton**:
  ```python
  # claude_code/assets.py
  GLOSSARY_HOOK_SUBCOMMAND = "glossary-hook"
  def glossary_hook_command(root: Path, host: str, *, portable: bool = False) -> str:
      """Command line of the glossary hook for ``host``; absolute binary path unless portable,
      resolved like hook_command (assets.py:131)."""

  # claude_code/installer.py  (new functions, called from the integration install / uninstall)
  def _install_prompt_hook(root: Path, *, portable: bool = False) -> str:
      """Merge the UserPromptSubmit glossary entry into .claude/settings.json; idempotent."""
  def _uninstall_prompt_hook(root: Path) -> str | None: ...

  # codex/installer.py
  def _install_glossary_hook(root: Path, *, portable: bool = False) -> str:
      """Merge the UserPromptSubmit glossary entry into .codex/hooks.json; idempotent."""
  def _uninstall_glossary_hook(root: Path) -> str | None: ...

  # google/installer.py
  AGY_GLOSSARY_GROUP = "parrot-wiki-glossary"
  def _install_glossary_hook(root: Path, *, portable: bool = False) -> str:
      """Upsert the named PreInvocation group in .agents/hooks.json; idempotent."""
  def _uninstall_glossary_hook(root: Path) -> str | None: ...
  ```

### Module 13: Documentation
- **Path**: `wiki/knowledge/glossary.md` (new), `wiki/skills/per-tenant-skills.md` (update),
  `sdd/config.json` (`techwiki.exclude` += `"glossary/*.md"`). `wiki/_index.yaml` lists sections only and
  the `knowledge` / `skills` sections already exist, so it is not edited.
- **Responsibility**: user guide (model, layers, matching rules, budget, curation, gaps, hooks,
  import / export) and the note on the neutral tenant resolver.
- **Depends on**: all modules.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_resolve_request_tenant_order` | M1 | explicit > ctx > bound > default; invalid id raises |
| `test_skill_aliases_unchanged` | M1 | `parrot.skills.tenancy` names resolve to the same objects; `_resolve_tenant` results unchanged, including `tenant_based=False` |
| `test_term_id_rule` / `test_term_page_roundtrip` | M2 | id rule; term → page → term is lossless |
| `test_add_term_writes_bank` | M3 | mutation bumps version and rewrites `bank.json` atomically |
| `test_layer_dirs_order` | M3 | four layers with tenant, two without, precedence order |
| `test_merge_banks_shadowing` | M3 | name shadowing, alias shadowing, same-layer senses kept |
| `test_exact_longest_match` | M4 | "fast lane" wins over "lane"; "lane" still matches elsewhere |
| `test_accents_and_case` | M4 | "sabana" matches "sábana"; case-sensitive acronym does not match lower case |
| `test_fuzzy_thresholds` | M4 | length 5 never fuzzy; 6–9 one edit; ≥ 10 two edits; acronyms exact-only |
| `test_fuzzy_disabled` / `test_matcher_without_rapidfuzz` | M4 | switch off; import failure degrades to exact |
| `test_render_budget_order` | M5 | truncation order and the "also known" tail |
| `test_render_multiple_senses` / `test_render_fuzzy_marked` / `test_render_deprecated` | M5 | block format |
| `test_one_hop_expansion_cap` | M5 | at most 3 related terms, budget respected |
| `test_view_refresh` | M5 | a changed bank is picked up after the refresh window |
| `test_jargon_candidates_shapes` | M6 | acronym, CamelCase, digit/hyphen tokens, quoted phrase; ordinary words ignored |
| `test_gap_record_dismiss_purge` | M6 | counters, dismissed never re-recorded, 90-day purge |
| `test_markdown_roundtrip` / `test_import_bad_file_skipped` | M7 | export → import is lossless; bad file reported, not fatal |
| `test_glossary_ops_mounted` | M8 | five operations mounted only when a service is present |
| `test_wiki_query_preamble` | M8 | preamble present for a known term, absent otherwise, budget respected |
| `test_cli_glossary_verbs` | M9 | add / show / list / edit / deprecate / remove / gaps / resolve |
| `test_mixin_injects_on_ask_stream_invoke` | M10 | block reaches the system prompt on the three calls; ContextVar reset afterwards |
| `test_mixin_cacheable_segments` | M10 | list prompt gets a non-cacheable segment |
| `test_mixin_failure_is_silent` | M10 | unreadable plane → answer without block, one warning |
| `test_mixin_tenant_layers` | M10 | tenant overlay shadows; another tenant's plane is never opened |
| `test_hook_envelopes` / `test_hook_silent_paths` | M11 | per-host envelope; no bank / no match / bad payload → no output, exit 0 |
| `test_hook_entry_fast_path` | M11 | `entry.main` dispatches `glossary-hook` without importing the click CLI |
| `test_claude_prompt_hook_install_idempotent` | M12 | one entry after repeated installs; uninstall removes it |
| `test_codex_agy_hook_install_preserves_foreign` | M12 | codex entry and agy named group are added idempotently; existing events and groups are untouched; uninstall removes only ours |

### Integration Tests
| Test | Description |
|---|---|
| `test_glossary_namespace_federated` | a term page is returned by `wiki_query` and `wiki_page` through the `glossary` namespace with a bare `term:` id |
| `test_bot_end_to_end_shared_and_agent_layers` | a bot with a shared and an agent plane answers with both layers' terms in the prompt; agent term shadows the shared one |
| `test_gap_recorded_from_request` | a request with an unmatched acronym produces one gap row in the shared plane |

### Validation Contract

tests:
- packages/ai-parrot/tests/skills/test_request_tenant_binding.py
- packages/ai-parrot/tests/unit/test_skill_tenancy.py
- packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py
- packages/ai-parrot/tests/unit/test_skill_tenant_hardening.py
- packages/ai-parrot/tests/unit/test_ask_tenant_binding.py
- packages/ai-parrot/tests/skills/test_routing.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_models.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_matcher.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_bank.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_plane.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_view_render.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_gaps.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_markdown.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_operations.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_wiki_mount.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_framework_tools.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_hook.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_cli.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_query_build.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_install_claude.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_install_codex_agy.py
- packages/ai-parrot/tests/unit/bots/test_glossary_mixin.py
- packages/ai-parrot/tests/unit/bots/test_glossary_toolkit.py
- packages/ai-parrot/tests/knowledge/wiki/test_glossary_docs.py
- packages/ai-parrot/tests/knowledge/wiki/test_transport_descriptors.py
- packages/ai-parrot/tests/knowledge/wiki/test_mcp_server_namespaces.py
- packages/ai-parrot/tests/knowledge/wiki/test_mcp_manifest_golden.py
- packages/ai-parrot/tests/knowledge/wiki/test_wiki_operations.py
- packages/ai-parrot/tests/knowledge/wiki/test_cli_surface.py
- packages/ai-parrot/tests/knowledge/wiki/test_hook_startup.py
- packages/ai-parrot/tests/knowledge/wiki/test_claude_installer_portable.py
- packages/ai-parrot/tests/knowledge/wiki/test_codex_installer_conventions.py
- packages/ai-parrot/tests/knowledge/wiki/test_google_installer_conventions.py
- packages/ai-parrot/tests/knowledge/wiki/test_project_roots.py
- packages/ai-parrot/tests/knowledge/wiki/test_cli_build_storage_dir.py
markers: none

> Glossary tests live flat in `packages/ai-parrot/tests/knowledge/wiki/` with a `test_glossary_`
> prefix (no new test package, so no shared `__init__.py` / `conftest.py` to own); each file
> defines its own fixtures.

### Test Data / Fixtures
```python
@pytest.fixture
def sample_terms() -> list[GlossaryTerm]:
    """sábana (alias: 'weekly sheet'), fast lane, lane (two senses), T-ROC (case-sensitive acronym),
    sync-down (related: fast lane), an 11-character alias for the two-edit rule."""

@pytest.fixture
def agents_dir(tmp_path: Path) -> Path:
    """AGENTS_DIR with _glossary/, _glossary/tenants/acme/, bot1/glossary/, bot1/tenants/acme/glossary/."""
```

---

## 5. Acceptance Criteria

- [ ] Every test file in the Validation Contract passes.
- [ ] Documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
- [ ] No breaking change: `parrot.skills.tenancy` still exports `validate_tenant_id`,
  `RESERVED_TENANT_NAMES`, `current_skill_tenant`, `bind_skill_tenant`, `reset_skill_tenant`, and
  existing skills tests pass unmodified.
- [ ] The glossary plane is SQLite only: no Postgres or Arango code path is added.
- [ ] Detection performs no LLM call, no embedding call and no network I/O.
- [ ] The fuzzy lane is on by default and `glossary_fuzzy = False` turns it off per agent.
- [ ] Fuzzy matching applies only to aliases of 6 or more characters: one edit for 6–9, two edits
  from 10; acronyms and shorter aliases match exactly only.
- [ ] An alias with several senses injects all of them; no extra LLM call and no clarification
  turn is added.
- [ ] The injected block defaults to at most 12 terms and about 600 tokens, with at most 3 terms
  added by one-hop expansion; all three limits are configurable per agent.
- [ ] The block is injected on `ask`, `ask_stream` and `invoke`, and the ContextVar is reset after
  each call, including on error.
- [ ] `define_term` returns the long body of a term resolved by id, name or alias.
- [ ] Layer precedence is agent-tenant > agent > shared-tenant > shared; a tenant never opens
  another tenant's plane; an invalid tenant id falls back to the non-tenant layers.
- [ ] Definitions are appended as literal text: a `$name` inside a definition is not expanded.
- [ ] A missing, unreadable or corrupt plane or bank never fails `ask` / `ask_stream` / `invoke`,
  `wiki_query` or the hook; at most one warning is logged.
- [ ] The gap queue stores only tokens, counters and timestamps; it records only atypical token
  shapes; open candidates not seen for 90 days are purged; dismissed tokens are not re-recorded.
- [ ] Terms can be exported to and re-imported from Markdown with frontmatter without loss.
- [ ] `wiki_query` (MCP and framework tool) and `wikitoolkit query` prepend the definitions of
  glossary terms found in the query text; with no glossary plane their output is byte-identical
  to today's.
- [ ] Term pages are reachable through the federated wiki as `term:<slug>` in a read-only
  `glossary` namespace.
- [ ] Claude Code (`UserPromptSubmit`), codex (`UserPromptSubmit`) and agy (`PreInvocation`)
  receive glossary definitions at prompt time through a hook. agy receives the block once per
  user prompt, not once per model invocation.
- [ ] Installing the hooks preserves every foreign entry in `.claude/settings.json`,
  `.codex/hooks.json` and `.agents/hooks.json`, is idempotent, and uninstall removes only the
  glossary entries.
- [ ] `wikitoolkit build` syncs the tracked term files under `glossary_source` (default
  `wiki/glossary/`) into the repository plane: new and changed files are upserted, terms whose
  file was deleted are removed, and a sync failure does not fail the build.
- [ ] Curation commands on the repository plane write through to the tracked term files.
- [ ] `wikitoolkit glossary-hook` never imports the click CLI module, always exits 0 and prints
  nothing when there is no match.
- [ ] `ruff check` passes on every touched file; no banned import is introduced.

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor.** Paths are relative to `packages/ai-parrot/src/`
> unless they start with `packages/`. Verified against `dev` at `a8be7b81b2`.

### Verified Imports
```python
from parrot.knowledge.wiki.store import BaseWikiStore, SQLiteWikiStore, WikiPageRecord, WikiStoreBusy, estimate_tokens
# verified: parrot/knowledge/wiki/operations.py:26
from parrot.knowledge.wiki.federation import NamespaceHandle          # verified: parrot/knowledge/wiki/mcp_server.py (ledger mount)
from parrot.knowledge.wiki.project import WikiNamespaceConfig, find_shared_root
from parrot.knowledge.wiki.lazy_commands import LazyGroup             # verified: parrot/knowledge/wiki/cli.py:2700
from parrot.knowledge.wiki.transport import OperationDescriptor, WikiOperationContext, build_operation_descriptors
from parrot.knowledge.wiki.schema.service import SchemaPlaneService   # template only
from parrot.knowledge.wiki.ledger.store import LedgerStore             # template only
from parrot.observability.context import current_tenant               # verified: parrot/observability/context.py:85
from parrot.skills.tenancy import validate_tenant_id, current_skill_tenant, bind_skill_tenant, reset_skill_tenant
from parrot.utils.paths import secure_path, validate_path_segment     # verified: parrot/skills/tenancy.py:16
from parrot.utils.helpers import RequestContext                       # verified: parrot/utils/helpers.py:7
from parrot.bots.prompts.segments import CacheableSegment             # verified: parrot/bots/abstract.py (create_system_prompt)
from parrot.tools import AbstractToolkit                              # verified: parrot/tools/__init__.py:151
from rapidfuzz.distance import Levenshtein                            # Levenshtein.distance(a, b, score_cutoff=k) → k+1 when exceeded
```

### Existing Class Signatures
```python
# parrot/knowledge/wiki/store.py
class WikiPageRecord(BaseModel):                 # line 606
    concept_id: str; node_id: Optional[str] = None; title: str = ""; category: str = "concept"
    summary: str = ""; body: str = ""; source_id: Optional[str] = None; token_count: int = 0
    origin: str = "ingest"; asserted_by: Optional[str] = None; updated_at: Optional[str] = None
    content_hash: Optional[str] = None; attrs: dict[str, str] = {}
class BaseWikiStore(ABC):                        # line 870
    async def get_attrs(self, concept_id: str) -> dict[str, str]                      # 891
    async def upsert_attrs(self, concept_id, attrs: Mapping[str, str], *, replace: bool = True) -> int   # 907
    async def upsert_pages(self, pages: list[WikiPageRecord]) -> int                  # 917
    async def add_edges(self, edges: list[tuple]) -> int                              # 920
    async def delete_page(self, concept_id: str) -> bool                              # 931
    async def get_page(self, concept_id: str, include_body: bool = True) -> Optional[dict[str, Any]]  # 938
    async def list_pages(...)                                                         # 941
    async def get_meta(self, key: str) -> Optional[str]                               # 1031
    async def set_meta(self, key: str, value: str) -> None                            # 1045
class SQLiteWikiStore(BaseWikiStore):            # line 1265
    async def _read(self) -> AsyncIterator[aiosqlite.Connection]                      # 1843
    async def _write(self, operation: str) -> AsyncIterator[aiosqlite.Connection]     # 1893

# parrot/knowledge/wiki/ledger/store.py
class LedgerStore(SQLiteWikiStore):              # line 28
    def __init__(self, db_path: str, wiki_name: str = "", *, read_only: bool = False,
                 sqlite_policy: Optional[SQLitePragmaPolicy] = None, persistent_writer: bool = False) -> None  # 31
    async def ledger_transaction(self, operation: str) -> AsyncIterator[aiosqlite.Connection]  # 58 — CREATE TABLE IF NOT EXISTS inside _write

# parrot/knowledge/wiki/schema/service.py
class SchemaPlaneService:                        # line 46
    def __init__(self, store: SchemaStore, config: SchemaPlaneConfig, plane_dir: Path, shared_root: Optional[Path]) -> None  # 49
    @classmethod
    def from_root(cls, root: Optional[Path] = None) -> "SchemaPlaneService"           # 60
    @classmethod
    def from_dir(cls, plane_dir: Path, *, config=None, read_only: bool = True) -> "SchemaPlaneService"   # 72

# parrot/knowledge/wiki/project.py
class WikiProjectConfig(BaseModel):              # line 590
    def ledger_path(self, root: Path) -> Path    # 758 → root / PARROT_DIR / "ledger"
    def schema_path(self, root: Path) -> Path    # 770

# parrot/knowledge/wiki/transport.py
class OperationDescriptor(BaseModel):            # line 95 — name, description, input_model, schema_fingerprint, mount, invoke
_SPECS: dict[str, _Spec]                         # line 121 — _Spec(mount, input_model, description)
class WikiOperationContext:                      # line 251 — store, read_store, root, config, ledger_service, schema_service, …
def _operation_invoke(name: str, ctx: WikiOperationContext) -> Callable[[BaseModel], Awaitable[OperationResult]]  # 299
def mounted_operation_names(ctx: WikiOperationContext) -> list[str]                   # 489
def build_operation_descriptors(context) -> list[OperationDescriptor]                 # 518

# parrot/knowledge/wiki/operations.py
class WikiQueryInput(BaseModel):                 # line 183 — question, budget_tokens, namespace, include_symbols
async def op_query(store: BaseWikiStore, params: WikiQueryInput, **context: Any) -> OperationResult   # 282

# parrot/knowledge/wiki/mcp_server.py
async def abuild_wiki_tools(...)                 # line 147 — opens ledger (≈230) and schema (263–295) services, builds the context (≈305–320)
def build_framework_tools(context: WikiOperationContext) -> tuple[list[Any], list[Any]]  # 347

# parrot/knowledge/wiki/entry.py
HOOK_ARGV = ["claude-hook"]                      # line 18
def main() -> None                               # line 21 — light dispatch before importing the click CLI

# parrot/knowledge/wiki/claude_code/hook.py
def run_pre_tool_use_hook(stdin=None, stdout=None) -> int   # line 250 — always returns 0
# parrot/knowledge/wiki/claude_code/assets.py
HOOK_SUBCOMMAND = "claude-hook"                  # line 36
def hook_command(root: Path, *, portable: bool = False) -> str   # 131
# parrot/knowledge/wiki/claude_code/installer.py
def _hook_entry(root: Path, *, portable: bool = False) -> dict[str, Any]     # 199
def _install_settings_hook(root: Path, *, portable: bool = False) -> str     # 281
# parrot/knowledge/wiki/codex/installer.py
def _upsert_marker_block(text: str, block: str, begin: str, end: str) -> str  # 25
def install_codex_integration(...)               # 427
# parrot/knowledge/wiki/google/installer.py
def _upsert_marker_block(text: str, block: str, begin: str, end: str) -> str  # 21
def install_google_integration(...)              # 448

# parrot/skills/tenancy.py
RESERVED_TENANT_NAMES: frozenset[str]            # line 24
def validate_tenant_id(value: str) -> str        # line 46
_skill_tenant = current_tenant                   # line 94
def current_skill_tenant() -> Optional[str]; def bind_skill_tenant(tenant) -> Token; def reset_skill_tenant(token) -> None
# parrot/skills/mixin.py
class SkillRegistryMixin:
    tenant_based: bool = False
    def _resolve_tenant(self, explicit: Optional[str] = None, ctx: Optional["RequestContext"] = None) -> Optional[str]  # 146
    def _resolve_agents_dir(self) -> Optional[Path]   # self._agents_dir, else parrot.conf.AGENTS_DIR

# parrot/bots/abstract.py
class AbstractBot(MCPEnabledMixin, DBInterface, LocalKBMixin, EventEmitterMixin, ToolInterface, VectorInterface, ABC)  # 279
    async def create_system_prompt(self, user_context="", vector_context="", kb_context="", pageindex_context="",
                                   metadata=None, memory_context=None, **kwargs) -> "Union[str, List]"   # 4470
# parrot/bots/base.py
    async def invoke(self, question: str, session_id=None, user_id=None, use_conversation_history=True,
                     memory=None, ctx=None, response_model=None, **kwargs) -> AIMessage      # 802
    async def ask(self, question: str, …, ctx: Optional[RequestContext] = None, …, **kwargs) -> AIMessage   # 1261
    async def ask_stream(self, question: str, …, **kwargs)                                    # 2103
# All three call ``await self.create_system_prompt(...)``; ``invoke`` passes no question to it.

# parrot/metrics/matching.py — reference algorithm only, NOT imported by the glossary
def normalize(text: str) -> str                  # line 15
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `GlossaryStore` | `SQLiteWikiStore._write` | subclass + own transaction helper | `parrot/knowledge/wiki/ledger/store.py:58` (template) |
| `GlossaryService.from_root` | `find_shared_root`, `load_effective_config`, `config.glossary_path` | same sequence as the schema service | `parrot/knowledge/wiki/schema/service.py:60` |
| glossary namespace | `NamespaceHandle(name=…, store=…, config=WikiNamespaceConfig(…, overlay_prefixes=[…]), read_only=True)` | appended to `handles` | `parrot/knowledge/wiki/mcp_server.py:246-258` |
| glossary operations | `_SPECS`, `mounted_operation_names`, `_operation_invoke` | `mount="glossary"` | `parrot/knowledge/wiki/transport.py:121,489,299` |
| framework wrappers | `build_framework_tools` | `tools + create_glossary_tools(service)` | `parrot/knowledge/wiki/mcp_server.py:364-387` |
| `glossary` CLI group | `wiki.add_command(LazyGroup(...))` | lazy import path | `parrot/knowledge/wiki/cli.py:2710-2741` |
| `glossary-hook` | `entry.main` light dispatch | argv check before the click import | `parrot/knowledge/wiki/entry.py:21` |
| `GlossaryMixin` | `BaseBot.ask` / `ask_stream` / `invoke`, `AbstractBot.create_system_prompt` | cooperative `super()` | `parrot/bots/base.py:1261,2103,802`; `parrot/bots/abstract.py:4470` |
| `resolve_request_tenant` | `current_tenant` ContextVar | `.get()` / `.set()` / `.reset()` | `parrot/observability/context.py:85` |

### Host hook facts

Recorded by FEAT-887 (`sdd/specs/sdd-experience-memory.spec.md` §6) unless marked *probe*.
*Probe* facts were verified live on 2026-12-01 in throwaway workspaces: a hook that dumps its
stdin and returns a magic word, and a prompt asking the model to repeat it.

- **Claude Code 2.1.333** — *probe*: a `UserPromptSubmit` entry
  (`{"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": …, "timeout": 5}]}]}}`,
  no matcher) fires under `claude -p`. Payload keys: `session_id`, `transcript_path`, `cwd`,
  `prompt_id`, `permission_mode`, `hook_event_name`, **`prompt`** (the submitted text). Printing
  `{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}}`
  reaches the model (it repeated the magic word). The wiki integration registers only a
  `PreToolUse` entry today.
- **agy 1.5.20** — *probe*: a named group with a flat `PreInvocation` command list
  (`{"<group>": {"PreInvocation": [{"type": "command", "command": …, "timeout": 5}]}}`) fires
  under `agy --print`. Payload keys: `conversationId`, `cwd`, `hookEventName`, `invocationNum`,
  `initialNumSteps`, **`lastUserInput`** (the submitted text), `modelName`, `transcriptPath`,
  `workspacePaths`, `artifactDirectoryPath`; numeric values arrive as strings (`"0"`). Printing
  `{"injectSteps": [{"systemMessage": {"systemMessage": text}}]}` reaches the model. The same
  group shape with a `UserPromptSubmit` key does **not** fire (the model answered NONE, no
  payload was captured). `PreInvocation` runs before every model invocation of a turn.
  *Probe (multi-turn, `agy --print … --conversation <id>`)*: turn 1 with one tool call produced
  `invocationNum` `"0"` then `"1"` (same `lastUserInput`); turn 2 in the same conversation produced
  `"0"` again with the new `lastUserInput`. `invocationNum == "0"` therefore marks exactly the
  first invocation of each user prompt.
- **codex** (FEAT-887): project hooks live in `.codex/hooks.json`
  (`{"hooks": {"<Event>": [{"matcher", "hooks": [...]}]}}`); they do **not** fire under
  `--ignore-user-config`; `additionalContext` from `PostToolUse` reaches the model as a
  `developer` message.
- **codex-cli 0.172.0** — *probe* (operator-run, `codex exec --dangerously-bypass-hook-trust`):
  a `UserPromptSubmit` entry (`{"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command",
  "command": …, "timeout": 5}]}]}}`, no matcher) fires. Payload keys: `session_id`, `turn_id`,
  `transcript_path`, `cwd`, `hook_event_name`, `model`, `permission_mode`, **`prompt`**.
  Printing `{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}}`
  reaches the model (verified with only that hook registered and no tool call).
  Project hooks load **only in a trusted project**: in an untrusted throwaway workspace neither
  `UserPromptSubmit` nor a control `PreToolUse` hook fired; passing
  `-c projects."<path>".trust_level="trusted"` did not help, `codex exec --trust` did. The
  payload `cwd` was the parent of the `--cd` directory.
- **agy** (FEAT-887): hooks live in `.agents/hooks.json` as named groups; one invalid named hook
  makes agy ignore the whole file.
- `.codex/hooks.json` and `.agents/hooks.json` are written today by `parrot/sdd/installer.py`
  (`_install_experience_hooks` line 482, `_install_agy_hook` line 846), not by the wiki
  installers.

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.knowledge.wiki.glossary`~~, ~~`parrot.bots.mixins.glossary`~~, ~~`parrot.utils.tenancy`~~,
  ~~`parrot_tools.wiki.glossary`~~ — created by this feature.
- ~~`GlossaryStore`, `GlossaryService`, `GlossaryMatcher`, `GlossaryView`, `GlossaryMixin`,
  `GlossaryToolkit`, `define_term`~~ — created by this feature.
- ~~`WikiProjectConfig.glossary_path`~~, ~~`WikiOperationContext.glossary_service`~~ — added here.
- ~~A `term` page category, or `related_term` / `defines` relations~~ — not used anywhere today.
- ~~`WikiPageRecord.aliases`~~ — no alias field; `attrs` is `dict[str, str]`.
- ~~A `UserPromptSubmit` hook in the wiki's Claude Code integration~~ — only `run_pre_tool_use_hook`.
- ~~Any prompt-submission hook for codex or agy in this repository~~ — none registered.
- ~~An agy `UserPromptSubmit` hook event~~ — the string is in the binary but the event does not
  fire (probe, 2026-12-01); agy's prompt-time event is `PreInvocation`.
- ~~`WikiProjectConfig.glossary_source`~~, ~~a `wiki/glossary/` directory~~ — added by this feature.
- ~~`_enter_skill_tenant` on the `invoke` path~~ — `BaseBot` binds the skill tenant only in `ask`
  and `ask_stream` (`getattr(self, "_enter_skill_tenant", None)`).
- ~~The question as an argument of `create_system_prompt`~~ — it is not passed; the mixin carries
  the block through a ContextVar.
- ~~`MetricMatcher` returning several matches~~ — `match()` returns one winner or `None`.
- ~~`op_query` in `wikitoolkit query`~~ — the CLI command packs results itself (`cli.py:2233`);
  `op_query` is called only from `transport.py:322` and `parrot_tools/wiki/tools.py:124`.
- ~~`packages/ai-parrot/tests/bots/mixins/`~~ — does not exist; bot unit tests live in
  `packages/ai-parrot/tests/unit/bots/`.
- **`BaseBot` already binds the tenant on every call**: `_resolve_call_tenant(tenant, ctx)`
  (`parrot/bots/base.py:87` — explicit, then `ctx.kwargs["tenant"]`, no validation) and
  `BaseBot._bind_call_tenant` (`base.py:163`) set `current_tenant` inside `ask` (`:1345`),
  `ask_stream` (`:2154`) and `invoke` (`:840`). M1 does not change them; the glossary mixin
  resolves the tenant itself, with the same precedence, because it runs before that binding.
  `ctx` defaults to `parrot.utils.helpers._current_ctx.get()` there, and the mixin does the same.
- **Correction to the brainstorm**: it listed "a generic tenant ContextVar" as missing. One
  exists — `parrot.observability.context.current_tenant` (FEAT-710), already aliased by
  `parrot.skills.tenancy`. What is missing is a neutral *resolver*, which M1 adds.

### Edit Sites (Blueprint Anchors)

Verified against: `a8be7b81b2`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/utils/tenancy.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/skills/tenancy.py` | MODIFY | `RESERVED_TENANT_NAMES: frozenset[str] = frozenset(` | `tenancy.py:24` | 1 |
| `packages/ai-parrot/src/parrot/skills/tenancy.py` | MODIFY | `def validate_tenant_id(value: str) -> str:` | `tenancy.py:46` | 1 |
| `packages/ai-parrot/src/parrot/skills/tenancy.py` | MODIFY | `_skill_tenant = current_tenant` | `tenancy.py:94` | 1 |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `    def _resolve_tenant(self, explicit: Optional[str] = None, ctx: Optional["RequestContext"] = None) -> Optional[str]:` | `mixin.py:146` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/__init__.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/models.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/store.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/service.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/locations.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/bank.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/matcher.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/view.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/render.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/gaps.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/markdown.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/operations.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/cli.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/toolkit.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/hook.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/bots/mixins/glossary.py` | CREATE | — | — | — |
| `packages/ai-parrot-tools/src/parrot_tools/wiki/glossary.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/project.py` | MODIFY | `    def schema_path(self, root: Path) -> Path:` | `project.py:770` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/transport.py` | MODIFY | `    schema_service: Any \| None = None` | `transport.py:273` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/transport.py` | MODIFY | `    schema = ctx.schema_service` | `transport.py:317` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/transport.py` | MODIFY | `            return await op_query(store, params)` | `transport.py:322` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/transport.py` | MODIFY | `    if procedure_plane_available(ctx.root):` | `transport.py:511` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py` | MODIFY | `    schema_service = None` | `mcp_server.py:263` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py` | MODIFY | `            schema_service=schema_service,` | `mcp_server.py:316` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/mcp_server.py` | MODIFY | `    tools = create_wiki_tools(read_store, root=root, config=config, ledger_service=context.ledger_service)` | `mcp_server.py:364` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/operations.py` | MODIFY | `    packed = pack_results(results, budget_tokens=params.budget_tokens)` | `operations.py:305` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | `        help="Publish approved decision batches into the decision plane.",` | `cli.py:2739` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | `    packed = pack_results(rows, budget_tokens=budget)` | `cli.py:2233` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | `@wiki.command(name="claude-hook", hidden=True)` | `cli.py:6757` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | `def build(` | `cli.py:1654` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/project.py` | MODIFY | `    storage_dir: str = Field(default=f"{PARROT_DIR}/wiki")` | `project.py:633` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/entry.py` | MODIFY | `HOOK_ARGV = ["claude-hook"]` | `entry.py:18` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/wiki/tools.py` | MODIFY | `class WikiQueryTool(AbstractTool):` | `tools.py:94` | 1 |
| `packages/ai-parrot/src/parrot/bots/mixins/__init__.py` | MODIFY | `- MetricRoutingMixin: metric default-shape routing after phrasing-router abstention.` | `__init__.py:5` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/assets.py` | MODIFY | `HOOK_SUBCOMMAND = "claude-hook"` | `assets.py:36` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/installer.py` | MODIFY | `def _install_permissions(root: Path, *, portable: bool = False) -> list[str]:` | `installer.py:343` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/codex/installer.py` | MODIFY | `def install_codex_integration(` | `installer.py:427` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/google/installer.py` | MODIFY | `def install_google_integration(` | `installer.py:448` | 1 |
| `wiki/knowledge/glossary.md` | CREATE | — | — | — |
| `wiki/skills/per-tenant-skills.md` | MODIFY | (unverified — check before use) | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Plane-in-its-own-directory: copy the shape of `SchemaStore` / `SchemaPlaneService` (and
  `LedgerStore.ledger_transaction` for the extra table). No ledger- or glossary-specific SQLite
  settings: use `sqlite_policy_from_config`.
- Hook discipline: copy `run_pre_tool_use_hook` — parse, decide, print or stay silent, always
  return 0 — and the light dispatch in `entry.py`. Modules on the hook path
  (`bank`, `matcher`, `render`, `gaps`, `hook`) import only the standard library at module level.
- Cooperative mixin: follow `MetricRoutingMixin` / `ModelSwitchingMixin` — `super()` calls only,
  MRO `class MyAgent(GlossaryMixin, Agent)`.
- Installer entries are identified by their command and merged idempotently, like
  `_install_settings_hook`; never rewrite a host file wholesale.
- Blocking file and CPU work reached from async code goes through `asyncio.to_thread`
  (bank reads, matching of long inputs, atomic bank writes).
- Pydantic v2 models, Google-style docstrings, `logging.getLogger(__name__)`, no `print`
  outside the hook's stdout envelope.

### Known Risks / Gotchas
- **codex hooks need a trusted project and are skipped under `--ignore-user-config`.** In an
  untrusted repository, and in review-profile invocations, the glossary hook does not run; those
  sessions still get definitions through the `wiki_query` preamble. The codex installer reports
  this in its status line; no static fallback ships in v1.
- **codex reported the parent directory as `cwd`** in the probe; the hook walks up to the shared
  root instead of trusting `cwd`.
- **agy `PreInvocation` fires on every model invocation**, not once per user prompt; the hook
  injects only on `invocationNum == "0"`, which the multi-turn probe confirmed is the first
  invocation of each user prompt.
- **Two writers for host hook files.** `.codex/hooks.json` and `.agents/hooks.json` are owned
  today by `parrot/sdd/installer.py`. The wiki installers must merge by command (codex) or by
  their own named group (agy) and must not drop foreign entries; an invalid agy group disables
  every agy hook.
- **Repository plane is local.** `.parrot/` is git-ignored (`.gitignore:487`), so the tracked
  term files under `wiki/glossary/` are the shared source and `wikitoolkit build` syncs them
  into the plane. CLI writes on the repository plane therefore write through to those files; a
  term added only to the plane would be lost on the next clone.
- **`wiki/glossary/` sits inside the techwiki source directory** (`techwiki.source_dir = "wiki"`).
  The techwiki bundle publishes every `*.md` under it unless excluded (`techwiki/bundle.py:125-128`), and
  term files are not wiki pages, so the documentation task adds `"glossary/*.md"` to `techwiki.exclude`.
- **Alias colliding with a common word** is matched like any alias; the answering model decides
  relevance. A curator can mark it case-sensitive or remove it.
- **Fuzzy false positives** are rendered as "possible match" so the model can discard them.
- **Multi-worker servers**: gap writes compete for the SQLite writer lock; a busy lock drops the
  gap silently. Bank changes reach other workers within the 30-second refresh window.
- **Stale bank**: a plane edited outside the service leaves `bank.json` stale;
  `wikitoolkit glossary rebuild-bank` repairs it and `load_bank` rejects an unknown schema version.
- **Line numbers in `parrot/bots/` and `parrot/skills/` moved during spec authoring** (a merge
  landed on `dev`); `/sdd-task` must re-run the anchor checks.
- **Installer asset copies**: tasks that touch `claude_code/assets.py` or the installers must
  regenerate and declare their synced asset copies in the same task.
- **`test_cli_surface.py`** pins the CLI surface and must be updated with the new group and the
  hidden command.
- **Prompt size**: the block is appended after the cacheable prefix as a non-cacheable segment,
  so it does not invalidate provider-side prompt caching.
- **Quoted phrases in the gap queue** are user text (at most 5 words); documented as such.

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| `rapidfuzz` | `>=3.0` | fuzzy lane; already a core dependency (`packages/ai-parrot/pyproject.toml:70`) |
| `pyyaml` | existing | frontmatter of term files; already used by `parrot/knowledge/wiki/entities.py` |
| `click`, `aiosqlite`, `pydantic` | existing | CLI, plane, models |

No new dependency is added.

---

## Consequences

<!-- decision-audit: input_digest=sha256:72e0c19eb07ff91eb6fdad57d40b0b30a323e1674f3f3797ae92abad05f005dc evaluation_digest=sha256:17f8ec3a810a92c5542c0d8d277bc81e8afee244da5f99d0578d20548331c802 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/wiki-glossary-terms.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: context-injection, glossary, multi-tenant, term-matching, wikitoolkit
- Targets resolved: 0/0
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
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "context-injection",
      "glossary",
      "multi-tenant",
      "term-matching",
      "wikitoolkit"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/wiki-glossary-terms.spec.md"
    }
  ],
  "evaluation_digest": "sha256:17f8ec3a810a92c5542c0d8d277bc81e8afee244da5f99d0578d20548331c802",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:72e0c19eb07ff91eb6fdad57d40b0b30a323e1674f3f3797ae92abad05f005dc",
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
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Q1a. Prompt-time delivery for Claude Code and agy? — *Resolved by live probe (2026-12-01)*: both use a hook. Claude Code `UserPromptSubmit` (prompt under `prompt`, `hookSpecificOutput.additionalContext`); agy `PreInvocation` (prompt under `lastUserInput`, `injectSteps` system message). See §6 "Host hook facts".
- [x] Q1b. Prompt-time delivery for codex? — *Resolved by operator-run live probe (2026-12-01)*: a hook. codex `UserPromptSubmit` fires from `.codex/hooks.json` in a trusted project, the prompt is under `prompt`, and `hookSpecificOutput.additionalContext` reaches the model. All three hosts use a hook, so the managed static block is dropped from v1. See §6 "Host hook facts".
- [x] Q2. Sharing the repository glossary between clones: proposed default is a tracked
  directory of term files imported by hand with `wikitoolkit glossary import`; should
  `wikitoolkit build` import it automatically from a configured directory? — *Owner: Jesus Lara*: yes, wikitoolkit build import it automatically.
- [x] Who consumes the glossary in v1? — *Resolved in brainstorm*: both runtime business agents and coding agents on the repo wiki, from the start.
- [x] Where do terms come from in v1? — *Resolved in brainstorm*: manual curation plus a gap queue of unmatched candidates; no LLM extraction.
- [x] How does a definition reach the agent? — *Resolved in brainstorm*: automatic injection of short definitions plus a `define_term` tool for the long body.
- [x] How is a term scoped? — *Resolved in brainstorm*: global glossary plus a per-tenant overlay that shadows it, as with per-tenant skills.
- [x] What happens when an alias has several senses? — *Resolved in brainstorm*: inject all candidate senses; the answering model chooses.
- [x] Which detection lanes ship in v1? — *Resolved in brainstorm*: lexical plus typo-tolerant fuzzy; no embeddings, no LLM.
- [x] Where does the runtime glossary live? — *Resolved in brainstorm*: in a dedicated glossary plane mounted by both the wiki and bots.
- [x] Tenant layout of the plane? — *Resolved in brainstorm*: one plane per tenant, mirroring the skills layout; a tenant never opens another tenant's file.
- [x] How is the request tenant resolved? — *Resolved in brainstorm*: generalise the skill-named binding into a neutral request-tenant binding shared by skills and glossary; the current skill names stay as aliases.
- [x] Is the fuzzy lane on or off by default? — *Resolved in brainstorm*: on by default; a per-agent switch turns it off.
- [x] Fuzzy thresholds? — *Resolved in brainstorm*: fuzzy only for aliases of 6+ characters; 1 edit up to 9 characters, 2 edits from 10; acronyms and short aliases are exact-only; configurable per agent.
- [x] Budget defaults for the injected block? — *Resolved in brainstorm*: 12 terms / about 600 tokens, one-hop expansion capped at 3 extra terms; configurable per agent.
- [x] Gap-queue heuristics and retention? — *Resolved in brainstorm*: atypical shapes only, no common-word list; candidates not seen again within 90 days are purged.
- [x] Is prompt-time injection for coding agents in v1 scope? — *Resolved in brainstorm*: yes — a prompt-submission hook in addition to the `wiki_query` preamble.
- [x] Which coding hosts get prompt-time injection in v1? — *Resolved in brainstorm*: Claude Code, codex and agy are all mandatory; where no prompt-submission event exists, an alternative mechanism delivers the injection.
- [x] Which storage backends must the glossary plane support in v1? — *Resolved in brainstorm*: SQLite only.
- [x] Is Markdown import / export in v1 scope? — *Resolved in brainstorm*: yes, both; the plane stays the source of truth.
- [x] On which bot calls is the glossary injected in v1? — *Resolved in brainstorm*: `ask`, `ask_stream` and `invoke`.
- [x] Where do the planes live, and is the bot glossary per agent or shared? — *Resolved at spec time (2026-12-01)*: shared plus a per-agent override. `AGENTS_DIR/_glossary/` (and `tenants/{tenant}/`) is mounted by every agent; `AGENTS_DIR/{agent_id}/glossary/` (and `tenants/{tenant}/glossary/`) overrides it. Shadow order: agent-tenant > agent > shared-tenant > shared. The repository plane is `.parrot/glossary/`.

---

## Worktree Strategy

- **Isolation**: one feature worktree for the spec; the coder engine gives each task its own
  sub-worktree inside it.
- **Module dependency graph**:
  - M2 → none. M1 → none.
  - M3 → M2 (`term_to_page`, `GlossaryTerm`).
  - M4 → M3 (bank dict shape from `bank.py`).
  - M5 → M3, M4. M6 → M3, M4. M7 → M2, M3.
  - M8 → M3, M4, M5, M6. M9 → M3, M5, M6, M7.
  - M10 → M1, M3, M5, M6.
  - M11 → M3, M4, M5. M12 → M11.
  - M13 → all.
  - M1 and M2 run concurrently; M4, M7 can start as soon as M3 lands; M8, M9, M10 and M11 have no
    edge between them and run concurrently once their inputs exist.
- **Shared files** (their tasks are serialized):
  - `parrot/knowledge/wiki/cli.py` — M9 (group registration, query preamble) and M11 (hidden hook command).
  - `parrot/knowledge/wiki/glossary/service.py` — M3 and M6.
- **Exclusive resources**: installer asset-copy regeneration in M12; the agy multi-turn check
  in M11 uses the real host CLI.
- **Cross-feature dependencies**: none must merge first. `parrot/knowledge/wiki/cli.py`,
  `mcp_server.py`, `transport.py` and `parrot/skills/` are high-traffic; rebase before M8 / M9 / M1.

---

## 9. Design Research Cross-Check

> Status: skipped (exploration document status is `exploration`, not `accepted`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/knowledge/glossary.md` — create: term model, planes and layers, matching rules, budget,
    curation CLI and MCP tools, gap queue, Markdown import / export, bot mixin, coding-host delivery.
  - `wiki/skills/per-tenant-skills.md` — update: tenant resolution now goes through
    `parrot.utils.tenancy.resolve_request_tenant`; skill-named functions are aliases.
- **API modules** (informational):
  - `parrot.knowledge.wiki.glossary`
  - `parrot.bots.mixins.glossary`
  - `parrot.utils.tenancy`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-01 | Jesus Lara (with Claude) | Initial draft from the brainstorm |
| 0.2 | 2026-12-01 | Jesus Lara (with Claude) | Q2 resolved (tracked term files + auto-import on build); Claude Code and agy prompt hooks verified by live probe; codex probe pending |
| 0.3 | 2026-12-01 | Jesus Lara (with Claude) | codex prompt hook verified by operator-run probe; all hosts use a hook; managed static block dropped; M11 and M12 delegation-eligible |
| 0.4 | 2026-12-01 | Jesus Lara (with Claude) | agy multi-turn `invocationNum` verified; Validation Contract aligned with the task test files; BaseBot tenant binding recorded; MCP mount rule and single description source fixed |
| 0.5 | 2026-12-01 | Jesus Lara (with Claude) | Decomposition fixes: match spans, view `layers`, gap recording only into an existing shared plane, techwiki exclude for term files, docs test in the Validation Contract |
