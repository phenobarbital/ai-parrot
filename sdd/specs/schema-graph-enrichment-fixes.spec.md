---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [knowledge-wiki, schema-graph, provenance, ledger-fix]
docs:
  policy: none
---

# Feature Specification: Schema graph — description provenance, taxonomy refresh and join alternatives

**Feature ID**: FEAT-962
**Date**: 2026-12-04
**Author**: Claude (`/sdd-fix --top 5`, `agent:sdd-fix:6fa0d20f`)
**Status**: approved
**Target version**: next dev release

---

## 1. Motivation & Business Requirements

> Ledger issues (all discovered from FEAT-938 `graph-databasetoolkit`, merged in PR #2259):
> `issue:970e8fd2ce95` (major feature_gap), `issue:cc0f01a75368` (minor tech_debt),
> `issue:87b90bafb803` (major bug), `issue:eb4768ce4848` (minor feature_gap).
> The planner split them into two file groups (`fixgroup:3423d955926c`, `fixgroup:3b064c5fd1f6`);
> the user chose one combined feature because three of the four need the same `TableNode` provenance.

### Problem Statement

FEAT-938 stores derived table prose (`TableNode.description`, `TableNode.category_ids`) without any
record of where it came from. Four defects follow:

1. **Taxonomy changes are ignored (`970e8fd2ce95`).** `_deterministic_tables`
   (`graph_enrichment.py:329`) carries prior categories and descriptions over whenever the structural
   hash matches, whatever the taxonomy version; `_apply_llm_output` (`graph_enrichment.py:367`) unions
   new categories with the stale ones; `_merge_categories` (`graph_enrichment.py:729`) keeps categories
   the taxonomy removed. `DatabaseGraphService._refresh` (`graph_service.py:110`) returns early on an
   unchanged physical signature without comparing the taxonomy version or the model/prompt version.
   The LLM cannot propose a category (`_EnrichmentOutput`, `graph_enrichment.py:50`) although the spec
   (FEAT-938 AC7, §6) says the taxonomy is extendable and deduplicated, and LLM-written prose records no
   `Evidence(kind="llm")`, model or prompt digest.
2. **Human edits cannot survive (`cc0f01a75368`).** Nothing marks a description or category as
   human-written, so a structural change replaces it (FEAT-938 §4 and §6: "preservar anotaciones
   humanas", "no sustituir cambios humanos"). There is also no host path that writes a human table
   annotation at all — human evidence exists only on relations (`graph_service.py:223`, `:265`).
3. **Prose is all-or-nothing (`eb4768ce4848`).** `_build_view` (`graph_retrieval.py:246`) keeps stored
   description and comment only when the caller can project every column of every table in the
   partition (`full_view`), because the prose has no support references. Any partially authorized
   caller loses all stored prose, human-written text included.
4. **Two valid join paths deadlock (`87b90bafb803`).** With `documents.created_by_id` and
   `documents.updated_by_id` both referencing `users`, `_build_context` (`graph_retrieval.py:140`)
   returns `_clarification_context` (`graph_retrieval.py:576`) with no tables and no relations, so no
   tool can show the options the clarification asks the user to choose between, and one ambiguous pair
   blanks out every other path of the request.

### Goals

- **G1** Every stored table description and every category assignment records `Evidence`: its kind,
  its support references and, for LLM output, the model and a prompt digest.
- **G2** A host can annotate a table's description and categories; human values survive structural
  and taxonomy changes and are never replaced by deterministic or LLM output.
- **G3** A taxonomy-version, model or prompt-version change re-enriches: non-human categories are
  recomputed (removed categories disappear, new ones apply), and the LLM may propose new categories
  that are normalized, deduplicated, bounded and recorded with LLM provenance.
- **G4** A partially authorized caller keeps a table's stored description whenever every support
  reference of that description is visible to them; otherwise the deterministic visible prose is used.
  The decision is per table, not per partition.
- **G5** An ambiguous join pair returns `needs_clarification` together with the authorized tables, the
  candidate relations and the alternative relation-id paths; the ambiguity is limited to that pair and
  every unambiguous path of the request is still returned.

### Non-Goals (explicitly out of scope)

- FTS over the wiki projection for graph retrieval. Retrieval keeps ranking in memory over the
  access-filtered view (see `## Decisions`, `retrieval-ranks-filtered-view`).
- A new agent-facing tool. The graph toolkit keeps exactly five tools; `annotate_table` is host-only on
  `DatabaseGraphService`, which is never exposed as an `AbstractToolkit`.
- Deferred: `annotation-removal` — clearing a human annotation; no goal or criterion needs it yet.
- Deferred: `legacy-annotation-import` — importing legacy wiki `about` notes into `TableNode`
  annotations during `graph_migration`; justify with a migration case first.
- Deferred: `describe-table-relations` — `describe_table` listing incident relations; the alternatives
  reach the agent through the context/plan result (G5).
- Deferred: `column-comment-provenance` — physical column comments are catalog facts, already hidden
  per column without a project grant; their text cannot be given support references.
- Deferred: `dream-cycle-normalisation` — unrelated quadratic loop noted by another review.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:2a62c6b351587d7e505baa9f48bde0b35e724cdd9feb133364a5d6a3a025dfb8 evaluation_digest=sha256:ce972d79e80a99de8a6126977ae14a06f608f35de5dc6959d0cc90c4d36a9362 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One additive model change carries provenance through the whole pipeline:

- `TableNode` gains `description_evidence: tuple[Evidence, ...] = ()` and
  `category_evidence: dict[str, tuple[Evidence, ...]] = {}` (keyed by category id). Defaults keep every
  stored snapshot loadable.
- Enrichment writes that evidence: `comment`/`name` kinds for deterministic prose, `llm` (with `model`,
  `prompt_digest` and the prompt version in `detail`) for model prose and categories, and it preserves
  `human` values unconditionally.
- The service re-enriches when the taxonomy, model or prompt version differs from what the stored
  evidence records, and gains a host-only `annotate_table` that publishes one revision with `human`
  evidence.
- Retrieval decides prose visibility per table from `description_evidence`, and returns ambiguous join
  pairs as alternatives instead of an empty clarification.

### Component Diagram

```
annotate_table ──► GraphSnapshot (TableNode + evidence) ──► SchemaStore.publish_graph
refresh ──► _refresh ──► GraphEnricher.enrich ──► TableNode evidence / categories
GraphRetriever.retrieve ──► _build_view (per-table prose) ──► _build_context (alternatives) ──► GraphContext
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `TableNode`, `GraphContext` (`graph_models.py:142`, `:470`) | extend | new defaulted fields + validator clauses |
| `GraphEnricher` (`graph_enrichment.py:89`) | modify | evidence, human preservation, taxonomy/model/prompt-aware carry-over, proposed categories |
| `DatabaseGraphService` (`graph_service.py:27`) | modify + extend | unchanged test; host-only `annotate_table` |
| `GraphRetriever` (`graph_retrieval.py:70`) | modify | per-table prose; ambiguous-pair alternatives |
| `SchemaStore.publish_graph` (`store.py:193`) | reuse | unchanged; validates payloads with the models |

### Data Models

```python
class TableNode(BaseModel):
    # ... existing fields unchanged ...
    description_evidence: tuple[Evidence, ...] = ()
    category_evidence: dict[str, tuple[Evidence, ...]] = Field(default_factory=dict)
    # validator: every category_evidence key is in category_ids

class GraphContext(BaseModel):
    # ... existing fields unchanged ...
    alternatives: tuple[tuple[str, ...], ...] = ()
    # validator: non-empty only when status == "needs_clarification"; every id is a context relation

class _ProposedCategory(BaseModel):  # private, graph_enrichment.py
    model_config = ConfigDict(extra="forbid")
    label: str
    description: str
    aliases: tuple[str, ...] = ()

class _EnrichmentOutput(BaseModel):  # existing, private
    descriptions: dict[str, str] = Field(default_factory=dict)
    categories: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    new_categories: tuple[_ProposedCategory, ...] = ()
```

### New Public Interfaces

```python
class DatabaseGraphService:
    async def annotate_table(
        self,
        connection_id: str,
        table_id: str,
        *,
        author: str,
        description: str | None = None,
        category_ids: tuple[str, ...] | None = None,
        support_refs: tuple[str, ...] | None = None,
    ) -> RefreshReport:
        """Publish one revision carrying a human description and/or category annotation.

        Host-only. Validates that the table exists in the published snapshot, that every category id
        exists in the snapshot categories or the taxonomy, that the description is a non-empty single
        paragraph of at most _MAX_DESCRIPTION_CHARS, and that every support ref names a table or column
        of the same partition (default: the table id plus all of its column ids). At least one of
        description/category_ids is required. Raises GraphError("invalid_request", ...) on any failure;
        a concurrent publication surfaces as the store's existing revision conflict.
        """
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: provenance fields | R2 | `Evidence` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py:105`; `TableNode` — verified: `graph_models.py:142`; `GraphContext` — verified: `graph_models.py:470` | G1, G4, G5, AC1, AC9 | 3 defaulted fields, 2 validator clauses | ~30 |
| M2: enrichment provenance, human preservation, taxonomy refresh, proposed categories | R7 | `_matching_categories` — verified: `graph_enrichment.py:547`; `_normalise` — verified: `graph_enrichment.py:615`; `_clean_description` — verified: `graph_enrichment.py:646`; `_tables_needing_enrichment` — verified: `graph_enrichment.py:353` | G1, G2, G3, AC2–AC5 | carry-over rules, evidence construction, proposal dedupe | ~170 |
| M3: service unchanged test + `annotate_table` | R7 | `SchemaStore.publish_graph` — verified: `store.py:193`; `_unchanged_report` — verified: `graph_service.py:296`; `_can_retry_enrichment` — verified: `graph_service.py:277` | G2, G3, AC6, AC7 | one helper, one host method | ~90 |
| M4: per-table prose visibility | R2 | `_support_refs` — verified: `graph_retrieval.py:304`; `_depends_on_hidden` — verified: `graph_retrieval.py:325`; `_filter_table` — verified: `graph_retrieval.py:334` | G4, AC8 | replace the partition-wide rule in `_build_view` | ~25 |
| M5: ambiguous-pair alternatives | R7 | `_adjacency` — verified: `graph_retrieval.py:487`; `_shortest_path` — verified: `graph_retrieval.py:498`; `_PATH_CLARIFICATION` — verified: `graph_retrieval.py:37` | G5, AC9, AC10 | bounded shortest-path enumeration, context assembly | ~90 |

Totals: 5 modules — reuse 2 · stdlib/platform 0 · dependency 0 · single change 0 · new 3 · deferred 6 · est. new LOC ~405

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not
  here goes back to the spec; it is not added during implementation.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | field names/types/defaults and validator rules in §2 Data Models | — |
| M2 | yes | rules R-E1…R-E7 below; `_PROMPT_VERSION` becomes `"enrichment-v3"` | — |
| M3 | yes | signature in §2; rules R-S1…R-S3 below | — |
| M4 | yes | rule R-R1 below | — |
| M5 | yes | rules R-J1…R-J4 below; `_MAX_ALTERNATIVE_PATHS = 4` | — |

### Module 1: Provenance fields (`graph_models.py`)

- `TableNode.description_evidence: tuple[Evidence, ...] = ()` — provenance and support references of
  `description`.
- `TableNode.category_evidence: dict[str, tuple[Evidence, ...]] = Field(default_factory=dict)` — per
  assigned category id. The `_validate_column_partitions` validator (or a sibling validator) rejects a
  key that is not in `category_ids`.
- `GraphContext.alternatives: tuple[tuple[str, ...], ...] = ()` — relation-id paths offered for the
  ambiguous pair. The existing validator additionally rejects non-empty `alternatives` unless
  `status == "needs_clarification"`, and any alternative relation id that is not in `relations`.
- Stored snapshots without the new fields must load unchanged (defaults).

### Module 2: Enrichment (`graph_enrichment.py`)

- **R-E1 Human first.** A value whose evidence contains `kind == "human"` (description via
  `description_evidence`; a category via `category_evidence[id]`) is carried from the previous snapshot
  for the same `node_id` regardless of structural hash, taxonomy version or LLM output, and is never
  replaced.
- **R-E2 Carry-over.** Non-human prior enrichment is carried only when the structural hash, the
  snapshot `taxonomy_version`, the model and the prompt version all match (model/prompt read from the
  prior `llm` evidence `model` / `detail`). Otherwise non-human categories are recomputed with
  `_matching_categories` and the description falls back to the deterministic description.
- **R-E3 Deterministic evidence.** A description taken from the table comment gets
  `Evidence(kind="comment", source_refs=(node_id,), detail="table comment")`; the generated
  `"Table schema.table."` text gets `Evidence(kind="name", source_refs=(node_id,), ...)`; a category
  from `_matching_categories` gets `Evidence(kind="name", ...)` (or `"comment"` when only the comment
  matched — implementation may record `"name"` for both if the matcher cannot tell them apart; record
  the choice in the Completion Note).
- **R-E4 LLM evidence, one table per prompt.** (Amended 2026-12-04 after code review.) Every enrichment
  prompt describes exactly one target table, and only that table's entry of the reply is applied. Each
  accepted LLM description/category gets
  `Evidence(kind="llm", source_refs=(node_id, *column ids of the table), detail=f"prompt={_PROMPT_VERSION}", model=self.model, prompt_digest=<sha256 hex of that table's prompt sent>)`.
  When the prompt line included a non-empty comment, an additional
  `Evidence(kind="comment", source_refs=(node_id,), detail="table comment in prompt")` is appended to
  the description evidence, to each LLM category assignment and to each category record proposed from
  that prompt (retrieval treats comment-derived values as partition-sensitive, R-R1). A deterministic
  match the LLM confirms keeps its own evidence entry.
  Besides the taxonomy ids, a prompt lists only the model-created snapshot categories whose support
  references all belong to that table: any other category would carry another table's metadata into
  the prompt. A reply may still assign any existing model-created category by id; the category record
  keeps its own support, so retrieval hides it from callers who cannot see that support.
- **R-E4b Call budget.** `GraphLimits.max_llm_calls` bounds one enrichment run: one call per table plus
  at most one structural repair per run. Targets beyond the budget stay `enrichment_pending`
  (`failed_objects["enrichment"] = "llm_budget_exhausted"`) and are picked up by later refreshes. A run
  stops calling after 3 consecutive tables whose every call raised. Tables asked before without an
  answer are asked after the others (remembered for the enricher's lifetime).
- **R-E5 Categories are replaced, not unioned.** A target table's categories become
  `human ∪ deterministic ∪ accepted LLM`, never the union with stale prior categories.
- **R-E6 Proposed categories.** `new_categories` entries are accepted only when the label normalizes
  (`_normalise`) to a non-empty id of at most 64 characters, the description passes
  `_clean_description` (length and sample-value checks), and aliases are at most 5 strings of at most 64
  characters. A proposal whose normalized id, label or alias matches an existing taxonomy/snapshot
  category id, label or alias (normalized) maps to that existing id instead of creating one. At most
  `_MAX_NEW_CATEGORIES = 8` new categories per enrichment run; extra ones are dropped. A created
  category is a `CategoryRecord` with `Evidence(kind="llm", ...)` as in R-E4 (support: the one table
  whose prompt proposed it). The prompt states that
  new categories may be proposed in `new_categories` and referenced by their label's normalized id.
- **R-E7 Snapshot categories.** The published `categories` are the taxonomy categories plus every
  non-taxonomy category still referenced by at least one table's `category_ids`; an unreferenced LLM
  category and a removed taxonomy category no table references are dropped.
- `_PROMPT_VERSION` changes to `"enrichment-v3"`; `_cache_key` already includes it.

### Module 3: Service (`graph_service.py`)

- **R-S1** The early return in `_refresh` (both sites, `graph_service.py:131` and `:140`) also requires
  that the enrichment inputs are current: `previous.taxonomy_version == self.enricher.taxonomy.version`
  and no table carries `llm` evidence whose `model` differs from `self.enricher.model` or whose
  `detail` names another prompt version. One private helper computes this.
- **R-S2** `annotate_table` (signature §2) reads the published snapshot, applies the annotation
  (`description` + `description_evidence = (Evidence(kind="human", source_refs=support_refs, detail="host annotation by <author>"),)`;
  `category_ids` become the human categories, each with a `human` evidence entry, and the table's other
  categories are kept), recomputes `enrichment_digest` with the existing digest helper, and publishes
  `revision + 1` with `expected_revision=previous.revision`. No LLM call.
- **R-S3** Validation failures raise `GraphError("invalid_request", ...)` without publishing; the
  message never echoes the description text.

### Module 4: Per-table prose (`graph_retrieval.py`)

- **R-R1** In `_build_view`, `preserve_prose` is decided per table: true when the caller has the full
  view (existing rule), or when the table has non-empty `description_evidence`, none of it is `sample`
  or `comment` kind, and `_depends_on_hidden(description_evidence, support, hidden)` is false. The table
  `comment` field keeps the existing full-view rule. Evidence returned to the caller is sanitized like
  relation evidence (`detail` replaced, `model`/`prompt_digest` cleared) for both `description_evidence`
  and `category_evidence`, and their `source_refs` are cleared once visibility is decided so that ids do
  not consume the context budget. Without the full view, `llm` support of a comment-derived category
  assignment or record is not usable; an assignment whose evidence is entirely withheld is dropped.

### Module 5: Ambiguous-pair alternatives (`graph_retrieval.py`)

- **R-J1** A bounded enumeration returns up to `_MAX_ALTERNATIVE_PATHS` shortest relation-id paths
  between two tables within `max_hops`, in deterministic order (path length, then relation ids).
- **R-J2** In `_build_context`, an ambiguous pair no longer aborts the request. Unambiguous paths are
  assembled exactly as today; for each ambiguous pair the result carries the pair's tables, the
  relations of its alternative paths, and the alternatives in `GraphContext.alternatives`; the
  ambiguous relations are not added to `join_paths`.
- **R-J3** When any pair is ambiguous the status is `needs_clarification`; table/column caps and
  `_fit_context` budgeting apply as for a ready context, and an alternative path is kept whole or dropped
  whole (never cut). When the column or character budget cannot hold every alternative, alternatives are
  narrowed to two per pair and then whole pairs are dropped, keeping both end tables and every
  unambiguous path. The clarification is `_PATH_CLARIFICATION` when at least one offered path is fully
  eligible, otherwise it says the candidates are unverified, or that the options did not fit.
  Paths made only of eligible relations are preferred, both under the path limit and when narrowing.
- **R-J4** Hidden tables and relations never appear in alternatives (they are already removed by
  `_build_view`).

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_table_node_loads_without_provenance_fields` | M1 | payload without the new fields validates; defaults are empty |
| `test_table_node_rejects_category_evidence_for_unassigned_category` | M1 | key not in `category_ids` → ValueError |
| `test_graph_context_alternatives_require_clarification_and_known_relations` | M1 | alternatives with `ready` status or unknown relation id → ValueError |
| `test_taxonomy_version_change_recomputes_non_human_categories` | M2 | removed category dropped, new category applied, same structural hash |
| `test_llm_output_records_model_and_prompt_digest` | M2 | description/category evidence kind `llm`, model, sha256 digest, prompt version |
| `test_comment_in_prompt_marks_description_comment_derived` | M2 | extra `comment` evidence when the prompt line had a comment |
| `test_human_description_and_categories_survive_structural_and_taxonomy_change` | M2 | human values kept; LLM output for that table does not replace them |
| `test_proposed_categories_are_normalized_deduplicated_and_capped` | M2 | alias match reuses id; >8 proposals capped; invalid label/description rejected |
| `test_unreferenced_llm_category_is_dropped_from_snapshot` | M2 | R-E7 |
| `test_refresh_reenriches_on_taxonomy_or_model_change` | M3 | unchanged physical facts + new taxonomy version (and separately a new model) → enrich called, new revision |
| `test_annotate_table_publishes_human_evidence` | M3 | new revision; description/categories carry `human` evidence; no LLM call |
| `test_annotate_table_rejects_invalid_input` | M3 | unknown table, unknown category, empty/oversized description, foreign support ref → GraphError, nothing published |
| `test_partial_caller_keeps_supported_prose` | M4 | caller sees all columns of the table but not the partition → stored LLM/human prose kept |
| `test_partial_caller_falls_back_when_support_hidden_or_comment_derived` | M4 | hidden support ref, or comment evidence → deterministic visible prose |
| `test_two_valid_join_paths_return_alternatives` | M5 | created_by_id/updated_by_id → users: `needs_clarification`, both tables, both relations, two alternatives |
| `test_unambiguous_paths_survive_an_ambiguous_pair` | M5 | a third table joined unambiguously stays in `join_paths` alongside the alternatives |

### Integration Tests

| Test | Description |
|---|---|
| `test_two_valid_join_paths_return_alternatives` (runtime-level variant) | `GraphQueryRuntime.context()` returns the alternatives through the same access filtering |

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py
- packages/ai-parrot/tests/bots/database/test_graph_agent.py
markers: none

### Test Data / Fixtures

```python
# Reuse the fixtures already in test_graph_retrieval.py / test_graph_enrichment.py (synthetic
# GraphSnapshot builders and a fake AbstractClient returning _EnrichmentOutput-shaped JSON).
# New fixture for M5: tables documents(id, created_by_id, updated_by_id) and users(id) with two
# eligible inferred-key relations documents.created_by_id→users.id and documents.updated_by_id→users.id.
```

---

## 5. Acceptance Criteria

- [ ] AC1: Stored snapshots written before this feature load and publish unchanged (new fields default empty).
- [ ] AC2: After a taxonomy-version change with an unchanged structure, refresh drops categories the taxonomy removed and applies new matching ones, except human-assigned categories.
- [ ] AC3: Every LLM-written description and category records `Evidence(kind="llm")` with the model, a prompt digest and the prompt version.
- [ ] AC4: The LLM can propose new categories; they are normalized, deduplicated against existing ids/labels/aliases, capped at 8 per run, and recorded with LLM provenance; unreferenced ones are dropped.
- [ ] AC5: A human description or category survives structural and taxonomy changes and is never replaced by deterministic or LLM output.
- [ ] AC6: A refresh with unchanged physical facts re-enriches when the taxonomy version, model or prompt version changed.
- [ ] AC7: `DatabaseGraphService.annotate_table` publishes one revision with human evidence and rejects invalid input without publishing; no agent-facing tool is added.
- [ ] AC8: A caller who can see every support reference of a table's description keeps that stored description even without the full partition view; comment-derived or hidden-supported prose falls back to deterministic visible prose.
- [ ] AC9: Two valid join paths between the same pair return `needs_clarification` with the authorized tables, candidate relations and alternatives, never an empty context.
- [ ] AC10: An ambiguous pair does not remove unambiguous join paths of the same request.
- [ ] AC11: All Validation Contract tests pass; `ruff check` is clean on changed files.

---

## 6. Codebase Contract

### Verified Imports

```python
from parrot.knowledge.wiki.schema.graph_models import (  # graph_models.py
    CategoryRecord, Evidence, GraphContext, GraphError, GraphSnapshot, RefreshReport, TableNode, Taxonomy,
)
from parrot.knowledge.wiki.schema.graph_enrichment import GraphEnricher  # graph_enrichment.py:89
from parrot.knowledge.wiki.schema.graph_retrieval import GraphRetriever  # graph_retrieval.py:70
from parrot.knowledge.wiki.schema.graph_service import DatabaseGraphService  # graph_service.py:27
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py
class Evidence(BaseModel):  # :105 — kind Literal[... "llm", "human", "sample"], source_refs, detail, model, prompt_digest
class TableNode(BaseModel):  # :142 — frozen; ref, node_id, ..., description: str, category_ids, enrichment_state
class CategoryRecord(BaseModel):  # :218 — category_id, label, aliases, description, evidence
class Taxonomy(BaseModel):  # :230 — version, categories, fuzzy_threshold, relation_threshold, ambiguity_margin
class GraphSnapshot(BaseModel):  # :297 — tables, relations, categories, communities, taxonomy_version, enrichment_digest, failed_objects
class GraphContext(BaseModel):  # :470 — status Literal["ready","needs_clarification","empty"], validator :487

# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py
_MAX_DESCRIPTION_CHARS = 240  # :34
_PROMPT_VERSION = "enrichment-v2"  # :36
class _EnrichmentOutput(BaseModel):  # :50
class GraphEnricher:  # :89
    def __init__(self, taxonomy: Taxonomy, limits: GraphLimits, client: AbstractClient | None, model: str | None) -> None  # :92
    async def enrich(self, candidate: GraphSnapshot, previous: GraphSnapshot | None, *, samples=None) -> GraphSnapshot  # :103
def _deterministic_tables(tables, taxonomy, previous) -> tuple[TableNode, ...]  # :329
def _tables_needing_enrichment(tables, taxonomy, previous) -> tuple[TableNode, ...]  # :353
def _apply_llm_output(tables, targets, prompted, taxonomy, output, samples) -> tuple[TableNode, ...]  # :367
def _matching_categories(table: TableNode, taxonomy: Taxonomy) -> tuple[str, ...]  # :547
def _normalise(value: str) -> str  # :615
def _clean_description(value, samples=None) -> str | None  # :646
def _enrichment_prompt(tables, taxonomy, samples, limit) -> tuple[str, frozenset[str]]  # :700
def _merge_categories(existing, taxonomy) -> tuple[CategoryRecord, ...]  # :729
def _snapshot_digest(snapshot, communities) -> str  # :757

# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py
class DatabaseGraphService:  # :27
    async def _refresh(self, connection, previous, targets, sample_policy, access, *, full: bool) -> RefreshReport  # :110
    def _can_retry_enrichment(self, snapshot: GraphSnapshot) -> bool  # :277
    @staticmethod
    def _unchanged_report(snapshot: GraphSnapshot, failures: dict[str, str]) -> RefreshReport  # :296

# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py
_PATH_CLARIFICATION = "Specify which authorized join path to use."  # :37
class GraphRetriever:  # :70
    def _build_context(self, view, candidates, access, *, explicit: bool) -> GraphContext  # :140
def _build_view(snapshot: GraphSnapshot, access: GraphAccess) -> _View  # :246
def _support_refs(snapshot, grants) -> tuple[set[str], set[str]]  # :304
def _depends_on_hidden(evidence, support, hidden) -> bool  # :325
def _filter_table(table, grants, category_ids, *, preserve_prose: bool) -> TableNode  # :334
def _adjacency(view: _View) -> dict[str, list[tuple[str, str]]]  # :487
def _shortest_path(adjacency, relations, source, target, max_hops) -> _Path | None  # :498
def _clarification_context(snapshot, clarification, truncated) -> GraphContext  # :576

# packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py
class SchemaStore:
    async def read_graph(self, connection_id: str) -> GraphSnapshot  # :150
    async def publish_graph(self, snapshot: GraphSnapshot, *, expected_revision: int) -> RefreshReport  # :193
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `annotate_table` | `SchemaStore.read_graph` / `publish_graph` | method call | `store.py:150`, `store.py:193` |
| per-table prose | `_depends_on_hidden` | function call | `graph_retrieval.py:325` |
| alternatives | `_adjacency` | function call | `graph_retrieval.py:487` |

### Does NOT Exist (Anti-Hallucination)

- `TableNode.description_evidence`, `TableNode.category_evidence` — query:
  `git grep -n -E 'description_evidence|category_evidence' origin/dev -- packages/ai-parrot/src/parrot/knowledge/wiki/schema/` → no hits.
- `GraphContext.alternatives` — query: `git grep -n 'alternatives:' origin/dev -- packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py` → no hits (the word appears only as local variables in `graph_enrichment.py:229` and a docstring in `graph_runtime.py:802`).
- Any host method that writes a human table annotation (`annotate_table` or similar) — query:
  `git grep -n -E 'def annotate' origin/dev -- packages/ai-parrot/src/parrot/knowledge/wiki/schema/` → no hits. The legacy `SchemaPlaneService.lookup(annotation_store=...)` (`service.py:247`) only merges wiki `about` notes into `LookupResult.annotations`; it never touches `TableNode`.
- `_EnrichmentOutput.new_categories` — query: `git grep -n new_categories origin/dev -- packages/ai-parrot/src/parrot/knowledge/wiki/` → no hits.
- A `search_fts` filter by concept ids — every `search_fts` signature (`store.py:949`, `postgres_store.py:645`, `arango_store.py:1119`) takes only `query`, `category`, `limit`.

### Edit Sites (Blueprint Anchors)

| File | Action | Anchor |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py` | MODIFY | `class TableNode` :142, `class GraphContext` :470 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py` | MODIFY | `_EnrichmentOutput` :50, `enrich` :103, `_deterministic_tables` :329, `_apply_llm_output` :367, `_enrichment_prompt` :700, `_merge_categories` :729 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` | MODIFY | `_refresh` :110 (early returns :131, :140); new method after `close` :95 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py` | MODIFY | `_build_view` :246, `_build_context` :140, `_shortest_path` :498 |
| the four Validation Contract test files | MODIFY | add the §4 tests |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Frozen Pydantic v2 models with `model_copy(update=...)`; tuples, sorted deterministic output.
- Evidence sanitization exactly like relation evidence in `_build_view` (`graph_retrieval.py:292–298`).
- Failures of the optional LLM degrade to deterministic metadata; never log prompt text or sample values.

### Known Risks / Gotchas

- `TableNode` is compared by value in `_enriched_facts` (`graph_service.py:286`); evidence must be built
  deterministically (sorted refs, stable digest) or every refresh publishes a new revision.
- The prompt digest must be computed from the exact prompt sent (including the repair prefix on a
  repair attempt), so it is reproducible from cache inputs.
- `_cache_key` already covers taxonomy, model and prompt version; R-S1 must not be bypassed by the
  enricher cache (the early return happens before `enrich`).

### External Dependencies

None.

### Known Shortcuts

| Shortcut | Limit | When to upgrade |
|---|---|---|
| Comment-derived prose is partition-sensitive | a table whose comment fed the LLM keeps prose only for full-view callers | when comments get support references |
| Human support refs default to the whole table | a human text naming another table must pass `support_refs` explicitly | if annotators need automatic reference extraction |

---

## Decisions

```yaml
schema_version: 1
document_id: schema-graph-enrichment-fixes
entries:
  - id: table-prose-provenance
    statement: Table descriptions and category assignments carry Evidence, and retrieval shows stored table prose to a partially authorized caller only when every support reference is visible.
    relation: constrains
    about: [knowledge-wiki]
    targets:
      - sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#TableNode
      - sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_build_view
    contradicts: []
    supersedes: []
    rationale: The partition-wide rule hid all stored prose from any partial caller; provenance lets the decision be made per table without leaking hidden objects.
    rejected_alternatives:
      - Keep the full-view rule and only add human markers (human text would still vanish for partial callers).
  - id: human-annotations-win
    statement: Values with human Evidence are never replaced by deterministic or LLM enrichment, and human table annotations are written only through the host-only DatabaseGraphService.annotate_table.
    relation: constrains
    about: [knowledge-wiki]
    targets:
      - sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#GraphEnricher
      - sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService
    contradicts: []
    supersedes: []
    rationale: FEAT-938 requires preserving human changes; without a write path and a marker the requirement could not hold.
    rejected_alternatives:
      - An agent-facing annotation tool (the toolkit is fixed at five tools and agents must not author trusted metadata).
  - id: retrieval-ranks-filtered-view
    statement: Graph retrieval ranks tables in memory over the access-filtered view and does not query the wiki FTS projection.
    relation: constrains
    about: [knowledge-wiki]
    targets:
      - sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever
    contradicts: []
    supersedes: []
    rationale: search_fts ranks and limits before access filtering and has no id filter, so hidden matches would consume the limit; views are already bounded by max_tables.
    rejected_alternatives:
      - Add a concept-id filter to every wiki store backend's search_fts (cross-cutting change for a bounded catalog).
  - id: ambiguity-returns-alternatives
    statement: An ambiguous join pair returns needs_clarification with its authorized alternatives instead of an empty context, and does not remove unambiguous paths.
    relation: constrains
    about: [knowledge-wiki]
    targets:
      - sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever
      - sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#GraphContext
    contradicts: []
    supersedes: []
    rationale: A clarification the caller cannot answer deadlocks the agent; the options are already authorized and safe to show.
    rejected_alternatives:
      - Pick the first path deterministically (silently wrong joins).
```

## Consequences

<!-- decision-audit: input_digest=sha256:2a62c6b351587d7e505baa9f48bde0b35e724cdd9feb133364a5d6a3a025dfb8 evaluation_digest=sha256:ce972d79e80a99de8a6126977ae14a06f608f35de5dc6959d0cc90c4d36a9362 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:schema-graph-enrichment-fixes#retrieval-ranks-filtered-view@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever; message: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever impacts 9 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime.__init__, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_ambiguous_connection_and_paths, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_budget_and_order, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_caps_never_hide_a_join_or_an_ambiguity, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_names_cannot_be_confirmed, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_support_never_leaks, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_tables_consume_no_budget_or_ranking, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_join_support_requires_use_and_visible_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_nonlexical_bridge_is_retrieved
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:schema-graph-enrichment-fixes#ambiguity-returns-alternatives@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever; message: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever impacts 9 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime.__init__, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_ambiguous_connection_and_paths, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_budget_and_order, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_caps_never_hide_a_join_or_an_ambiguity, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_names_cannot_be_confirmed, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_support_never_leaks, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_tables_consume_no_budget_or_ranking, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_join_support_requires_use_and_visible_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_nonlexical_bridge_is_retrieved
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:schema-graph-enrichment-fixes#human-annotations-win@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService; message: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService impacts 6 dependent(s): sym:packages/ai-parrot/examples/database/navigator_graph_agent.py#main, sym:packages/ai-parrot/examples/database/postgres_agent.py#main, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_identical_refresh_keeps_revision_with_pending_enrichment, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_no_sampling_without_explicit_grants, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_partial_and_targeted_refresh_keep_facts, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_refresh_partial_failure_and_idempotence
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:schema-graph-enrichment-fixes#table-prose-provenance@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_build_view; message: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_build_view impacts 3 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever._read_view, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever.describe, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever.retrieve
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:schema-graph-enrichment-fixes#ambiguity-returns-alternatives@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#GraphContext; message: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#GraphContext impacts 6 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever._build_context, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever._fit_context, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever.retrieve, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_clarification_context, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_connection_clarification, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_empty_context
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:schema-graph-enrichment-fixes#table-prose-provenance@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#TableNode; message: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#TableNode impacts 45 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#BigQueryGraphAdapter._bq_table, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#BigQueryGraphAdapter._signature, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#BigQueryGraphAdapter.scan, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter._live_signature, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter._read_pg_table, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter._scan, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#_runtime, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#_table, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#_snapshot, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#_table, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#_table, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_community_order_restart_and_empty, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_enrichment_is_bounded_and_idempotent, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_failed_enrichment_is_retried_and_applied, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_human_decisions_survive_and_stale_ones_are_reported, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_inferred_composite_keys_and_ambiguity, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_junk_and_truncated_responses_stay_pending, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_new_rival_revokes_an_earlier_eligible_inference, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_sales_category_and_llm_failure, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_token_subsets_and_bare_ids_do_not_fabricate_joins, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py#test_context_state_and_result_shapes, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py#test_snapshot_copy_is_independent, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py#test_snapshot_reference_integrity, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py#test_taxonomy_and_reports_roundtrip, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#_table, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_ambiguous_connection_and_paths, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_budget_and_order, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_caps_never_hide_a_join_or_an_ambiguity, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_names_cannot_be_confirmed, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_support_never_leaks, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_tables_consume_no_budget_or_ranking, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_join_support_requires_use_and_visible_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_nonlexical_bridge_is_retrieved, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#_bigquery_runtime, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#_governed, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#_table, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_ast_and_lineage_attacks_deny, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_capacity_and_unknown_job, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_each_join_needs_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_identical_refresh_keeps_revision_with_pending_enrichment, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_no_sampling_without_explicit_grants, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_partial_and_targeted_refresh_keep_facts, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_reauthorization_and_schema_drift, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_refresh_partial_failure_and_idempotence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_revoked_star_column_and_user_type_deny; inferred: sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py#_table_node, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py#test_facet_failure_is_not_empty, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py#test_int64_range_and_canonical_node_id_are_enforced
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:schema-graph-enrichment-fixes#human-annotations-win@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#GraphEnricher; message: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#GraphEnricher impacts 10 dependent(s): sym:packages/ai-parrot/examples/database/navigator_graph_agent.py#main, sym:packages/ai-parrot/examples/database/postgres_agent.py#main, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#_runtime, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#_snapshot, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_enrichment_is_bounded_and_idempotent, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_failed_enrichment_is_retried_and_applied, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_human_decisions_survive_and_stale_ones_are_reported, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_junk_and_truncated_responses_stay_pending, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_new_rival_revokes_an_earlier_eligible_inference, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_sales_category_and_llm_failure

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: knowledge-wiki, ledger-fix, provenance, schema-graph
- Targets resolved: 6/6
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
    "targets_resolved": 6,
    "targets_total": 6,
    "unmapped_tags": [
      "knowledge-wiki",
      "ledger-fix",
      "provenance",
      "schema-graph"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:ce972d79e80a99de8a6126977ae14a06f608f35de5dc6959d0cc90c4d36a9362",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:035955be9e5f7773a29740a15528f9d2c0cd32eadc0a1c131f80025d444247ff",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever impacts 9 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime.__init__, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_ambiguous_connection_and_paths, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_budget_and_order, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_caps_never_hide_a_join_or_an_ambiguity, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_names_cannot_be_confirmed, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_support_never_leaks, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_tables_consume_no_budget_or_ranking, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_join_support_requires_use_and_visible_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_nonlexical_bridge_is_retrieved",
      "participants": [
        {
          "decision_id": "adr:spec:schema-graph-enrichment-fixes#retrieval-ranks-filtered-view",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:35e8861fb43277af0ccfb1d44c98cf3a3060968e220b8c2f5cd80d2759678721",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever impacts 9 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime.__init__, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_ambiguous_connection_and_paths, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_budget_and_order, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_caps_never_hide_a_join_or_an_ambiguity, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_names_cannot_be_confirmed, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_support_never_leaks, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_tables_consume_no_budget_or_ranking, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_join_support_requires_use_and_visible_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_nonlexical_bridge_is_retrieved",
      "participants": [
        {
          "decision_id": "adr:spec:schema-graph-enrichment-fixes#ambiguity-returns-alternatives",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:895bff2260b77f16c982dc12a41ef26900d8a304241097a6b105f6c9b0c28d21",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService impacts 6 dependent(s): sym:packages/ai-parrot/examples/database/navigator_graph_agent.py#main, sym:packages/ai-parrot/examples/database/postgres_agent.py#main, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_identical_refresh_keeps_revision_with_pending_enrichment, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_no_sampling_without_explicit_grants, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_partial_and_targeted_refresh_keep_facts, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_refresh_partial_failure_and_idempotence",
      "participants": [
        {
          "decision_id": "adr:spec:schema-graph-enrichment-fixes#human-annotations-win",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:a2e010a49060b85da7ebdd7414a5a14bb090e21beb07c83aed408c16c73ca825",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_build_view impacts 3 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever._read_view, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever.describe, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever.retrieve",
      "participants": [
        {
          "decision_id": "adr:spec:schema-graph-enrichment-fixes#table-prose-provenance",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_build_view"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:a966f5160f63b5acdceee0d402119e1ada3df89d03020fe4fe724aec741e9edf",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#GraphContext impacts 6 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever._build_context, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever._fit_context, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever.retrieve, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_clarification_context, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_connection_clarification, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_empty_context",
      "participants": [
        {
          "decision_id": "adr:spec:schema-graph-enrichment-fixes#ambiguity-returns-alternatives",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#GraphContext"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:b05fd53a0094cd9c6e9da02c89206a514412887b923bb464a216a5c88857ec07",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#TableNode impacts 45 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#BigQueryGraphAdapter._bq_table, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#BigQueryGraphAdapter._signature, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#BigQueryGraphAdapter.scan, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter._live_signature, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter._read_pg_table, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py#PgGraphAdapter._scan, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#_runtime, sym:packages/ai-parrot/tests/bots/database/test_graph_agent.py#_table, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#_snapshot, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#_table, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#_table, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_community_order_restart_and_empty, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_enrichment_is_bounded_and_idempotent, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_failed_enrichment_is_retried_and_applied, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_human_decisions_survive_and_stale_ones_are_reported, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_inferred_composite_keys_and_ambiguity, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_junk_and_truncated_responses_stay_pending, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_new_rival_revokes_an_earlier_eligible_inference, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_sales_category_and_llm_failure, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_token_subsets_and_bare_ids_do_not_fabricate_joins, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py#test_context_state_and_result_shapes, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py#test_snapshot_copy_is_independent, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py#test_snapshot_reference_integrity, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py#test_taxonomy_and_reports_roundtrip, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#_table, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_ambiguous_connection_and_paths, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_budget_and_order, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_caps_never_hide_a_join_or_an_ambiguity, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_names_cannot_be_confirmed, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_support_never_leaks, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_tables_consume_no_budget_or_ranking, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_join_support_requires_use_and_visible_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_nonlexical_bridge_is_retrieved, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#_bigquery_runtime, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#_governed, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#_table, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_ast_and_lineage_attacks_deny, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_capacity_and_unknown_job, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_each_join_needs_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_identical_refresh_keeps_revision_with_pending_enrichment, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_no_sampling_without_explicit_grants, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_partial_and_targeted_refresh_keep_facts, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_reauthorization_and_schema_drift, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_refresh_partial_failure_and_idempotence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py#test_revoked_star_column_and_user_type_deny; inferred: sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py#_table_node, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py#test_facet_failure_is_not_empty, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py#test_int64_range_and_canonical_node_id_are_enforced",
      "participants": [
        {
          "decision_id": "adr:spec:schema-graph-enrichment-fixes#table-prose-provenance",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#TableNode"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:f13c18103179d8f1da07bca42d6cf695ec0e2db2dcb12d9d43f3acc4508d91ce",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#GraphEnricher impacts 10 dependent(s): sym:packages/ai-parrot/examples/database/navigator_graph_agent.py#main, sym:packages/ai-parrot/examples/database/postgres_agent.py#main, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#_runtime, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#_snapshot, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_enrichment_is_bounded_and_idempotent, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_failed_enrichment_is_retried_and_applied, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_human_decisions_survive_and_stale_ones_are_reported, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_junk_and_truncated_responses_stay_pending, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_new_rival_revokes_an_earlier_eligible_inference, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_sales_category_and_llm_failure",
      "participants": [
        {
          "decision_id": "adr:spec:schema-graph-enrichment-fixes#human-annotations-win",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#GraphEnricher"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:2a62c6b351587d7e505baa9f48bde0b35e724cdd9feb133364a5d6a3a025dfb8",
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
    "structural_revision": "sha256:7cfb4db0617cda7cc540afd56f760614f5a8b36e7da0fd208d0d7d58f31a9c9e",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] One feature or two for the two FEAT-938 file groups? — *Resolved* (user, 2026-12-04): one combined feature.
- [x] Implement the taxonomy extension or amend the spec? — *Resolved*: implement; FEAT-938 AC7 and §6 require an extendable, deduplicated taxonomy with provenance.
- [x] FTS for retrieval? — *Resolved*: no; see `retrieval-ranks-filtered-view`.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document; spec authored from ledger issues
> `issue:970e8fd2ce95`, `issue:cc0f01a75368`, `issue:87b90bafb803`, `issue:eb4768ce4848` by `/sdd-fix`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `none`. Internal fixes to the FEAT-938 graph pipeline; method docstrings carry the new
  behavior and `annotate_table` documents its contract in its docstring.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Claude (`/sdd-fix`) | Initial spec from the four FEAT-938 ledger issues |
| 0.2 | 2026-12-04 | Claude (`sdd-worker`), decided by Jesus Lara | Code review: R-E4 one table per prompt, R-E4b call budget, R-E6 support, R-R1 `source_refs` cleared, R-J3 alternatives over budget and clarification wording |
