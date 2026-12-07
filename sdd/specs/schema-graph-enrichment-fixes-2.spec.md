---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [knowledge-wiki, schema-graph, provenance, ledger-fix]
docs:
  policy: none
---

# Feature Specification: Schema graph — FEAT-962 follow-ups: annotation path, category support, table-cap alternatives

**Feature ID**: FEAT-976
**Date**: 2026-12-05
**Author**: Claude (`/sdd-fix fixgroup:8fab5a91763d`, `agent:sdd-fix:8acff425`)
**Status**: approved
**Target version**: next dev release

---

## 1. Motivation & Business Requirements

> Ledger group `fixgroup:8fab5a91763d` (10 issues, all discovered from FEAT-962
> `schema-graph-enrichment-fixes`, merged in PR #2273). Four of them had already shipped in FEAT-962
> without a ledger close and were closed by `/sdd-fix` on their fixing commits after a mutation check
> (`issue:46e6e2bcb10c`, `issue:bd68b93cc871` → `238bf56394`; `issue:d5132934bd79` → `0de8096721`;
> `issue:de17d020ae03` → `f3099a7bb2`). This spec covers the six that remain open plus one regression
> found while verifying them:
> `issue:fce3580dcceb` (major bug, new), `issue:3803d4472b92` (minor bug), `issue:2e8034c26b5a` (minor bug),
> `issue:8831397e4ccf` (minor bug), `issue:c3652c8e1cec` (low tech_debt), `issue:3ece27bd37bc` (low tech_debt),
> `issue:567ab3db914c` (low tech_debt).

### Problem Statement

1. **`annotate_table` crashes on `dev` (`fce3580dcceb`, `c3652c8e1cec`).** `DatabaseGraphService.annotate_table`
   (`graph_service.py:99`) calls `encode_column_id` (`graph_service.py:157`, `:161`) but the module does not
   import it: FEAT-961 TASK-6027 (`b4fca0b76b`) dropped the then-unused import, FEAT-962 added the calls, and the
   two PRs merged 32 seconds apart (merge `96c20d54a4`). Every call that passes the table/category/description
   checks raises `NameError`, so `test_annotate_table_publishes_human_evidence` and
   `test_annotate_table_rejects_invalid_input` are red on `dev`. The `support_refs=()` guard that resolves
   `c3652c8e1cec` (`if not refs`, `graph_service.py:163`) sits after the crashing line and is never reached.
2. **Annotation input is under-validated (`3803d4472b92` item 1).** A multi-paragraph description is collapsed
   into one paragraph (`" ".join(description.split())`, `graph_service.py:146`) instead of rejected, although the
   contract says "a non-empty single paragraph"; `author` is written into the evidence detail unchecked.
3. **A proposal can revive a removed category (`3803d4472b92` item 2).** `_accept_proposals`
   (`graph_enrichment.py:672`) matches proposals against every snapshot category, including taxonomy categories
   the current taxonomy removed (still in `candidate.categories`, e.g. because a human assigned them). A matching
   proposal maps to the removed id, `_apply_llm_output` accepts the mapped id (`valid_category_ids`,
   `graph_enrichment.py:628`), and the removed category is republished on a new table, against FEAT-962 AC2.
4. **Truncated-view prose keeps its old provenance (`3803d4472b92` item 3).** `_with_columns`
   (`graph_retrieval.py:554`) replaces the description with generated visible text but keeps
   `description_evidence`, so the generated text is reported as `human` or `llm` prose.
5. **A re-asserted model category stays invisible (`2e8034c26b5a`).** When a column is removed, a model-created
   category whose record evidence cites that column keeps the stale reference; `_depends_on_hidden`
   (`graph_retrieval.py:431`) treats the unknown physical ref as hidden, so even a caller with full access never
   sees the category. Re-proposing it maps to the existing record (`graph_enrichment.py:713`) and keeps the stale
   evidence.
6. **An ambiguous pair empties the context at the table cap (`8831397e4ccf`).** `_build_context`
   (`graph_retrieval.py:145`) counts the bridge tables of every alternative path against `max_context_tables`
   before any narrowing (`:180`–`:191`). Two 2-hop paths between two tables with `max_context_tables=3` return
   `status="empty"` although FEAT-962 AC9 says an ambiguous pair never yields an empty context; for the second
   accepted candidate the early return also loses the unambiguous paths of later candidates (AC10).
   `test_ambiguous_pair_over_the_table_cap_is_never_reported_ready` (`test_graph_retrieval.py:426`) asserts the
   current `empty` result.
7. **A proposals-only reply is treated as junk (`3ece27bd37bc`).** `_parse_enrichment_response`
   (`graph_enrichment.py:1009`) returns `None` unless the reply has descriptions or categories, so a reply that only
   proposes categories spends the run's single repair call and marks the run `llm_failed`.
8. **Tidy-ups (`567ab3db914c`).** `DatabaseGraphService._enrichment_current` (`graph_service.py:393`) repeats
   `graph_enrichment._enrichment_current` (`:484`); `graph_service.py` imports three private names from the
   enricher (`_MAX_DESCRIPTION_CHARS`, `_PROMPT_VERSION`, `_snapshot_digest`); the prompt asks for new categories
   "by their label" while FEAT-962 R-E6 says by the label's normalized id. (The over-long prompt source line the
   issue also names was already split in FEAT-962.)
9. **Review follow-ups (rev 0.2).** The FEAT-976 worker's final review filed five issues against this feature's
   own branch (`discovered_from: spec:FEAT-976`), folded in by `/sdd-fix --top 3` (`agent:sdd-fix:c2e484d1`):
   - `issue:eec3b04db7d9` (major): `_build_context` fits alternatives one candidate at a time, so bridge tables of
     a pair accepted early crowd out a later candidate. Explicit `alpha, omega, gamma` with `alpha`–`omega` over
     `zz_left`/`zz_right` returns `needs_clarification` at `max_context_tables=3`, `empty` at 4 and
     `needs_clarification` at 5: AC8/G5 are only partly met.
   - `issue:e64ab8f3b335` (major): once a pair's alternatives are dropped, a candidate on one of its paths still
     brings its unambiguous joins. Lexical `alpha omega` (cap 3, `max_candidates_per_table=1`) returns tables
     `alpha`, `omega`, `zz_left` with join paths `('alpha-left',)`, `('left-omega',)`: one complete route reads
     as resolved, with no second option.
   - `issue:28a22c7530a8` (major): R-E1's `blocked` set holds only while the removed record is in the snapshot.
     `_merge_categories` drops an unreferenced non-taxonomy record, so after the run that drops the proposal a
     later run re-creates the id as a model category.
   - `issue:304ef14b0cd8` (minor): when R-E2's pruning leaves nothing and the asserting table has no comment, the
     record keeps text written from a commented prompt but loses its `comment` evidence, so partial callers pass
     the comment-based filter (`_comment_prompted`, `graph_retrieval.py`).
   - `issue:4c46330f1068` (low): `_apply_llm_output`'s docstring no longer states how replies and refreshes apply.

### Goals

- **G1** `annotate_table` works again and rejects invalid input — an empty `support_refs`, a multi-paragraph
  description, an invalid author — with `GraphError("invalid_request")` and nothing published.
- **G2** Category enrichment never revives a category the taxonomy removed while that category's record is in the
  snapshot, and a model-created category that a table asserts again carries support that exists in the snapshot
  and keeps its comment provenance.
- **G3** A proposals-only reply leaves its table unanswered (pending) without spending a repair call or failing
  the run.
- **G4** A column-truncated table view never reports generated prose as stored prose.
- **G5** An ambiguous join pair whose alternative paths exceed the table cap is narrowed (two paths, then none)
  after the request's tables and unambiguous joins are placed, and stays `needs_clarification`; unambiguous paths
  of the request survive unless G7 or a budget forces them out, and a non-empty context always holds the
  best-ranked candidate (rev 0.3).
- **G7** A context never shows, as resolved joins, a complete shortest route of an ambiguous pair of ranked
  candidates unless it offers that route (rev 0.3).
- **G6** The service uses one enrichment-currency check and only public names from `graph_enrichment`.

### Non-Goals (explicitly out of scope)

- Refreshing the support of a model-created category that no enriched table asserts in the run. Its stale
  record stays withheld (fail closed); a later assertion refreshes it.
- A `_PROMPT_VERSION` bump for the clarified proposal instruction (see §7 *Decisions taken in this spec*).
- Offering a single path of an ambiguous pair as a "choice". The narrowing ladder stays FEAT-962 R-J3's
  (all → two per pair → none); a route through accepted tables is not offered for free (rev 0.2).
- Remembering a removed category after its record leaves the snapshot (rev 0.2, `28a22c7530a8`): no tombstone and
  no retired-ids field on `Taxonomy`. See the AC4 limit in §7.
- Changes to `describe_table`, the agent-facing toolkit, or `annotate_table`'s signature.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:9f06a1ec6d767d5e6f5b0cc518936bbde0261666690fdd123c2137420f08d146 evaluation_digest=sha256:7cc8888ad1acb4c0151551be5ca4990e3907d012346846859df5fff652a89589 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Three files change; no model, store or public signature changes except two renamed module-level names in
`graph_enrichment.py` that become public (and one new public helper).

- `graph_service.py`: restore the `encode_column_id` import; validate `author` and paragraph structure in
  `annotate_table`; replace `_enrichment_current` with the enricher module's public helper; import only public
  names.
- `graph_enrichment.py`: proposals match only current taxonomy and model-created categories; a re-asserted
  model category drops stale support; a proposals-only reply parses but does not answer; public
  `MAX_DESCRIPTION_CHARS`, `snapshot_digest`, `snapshot_enrichment_current`; prompt wording.
- `graph_retrieval.py`: `_with_columns` clears `description_evidence`; retrieval narrows alternatives
  before the table-cap decision and derives `needs_clarification` from accepted ambiguous pairs.

### Component Diagram

```
annotate_table ──► (validation) ──► SchemaStore.publish_graph
_refresh ──► snapshot_enrichment_current ──► GraphEnricher.enrich ──► _apply_llm_output ──► _accept_proposals
GraphRetriever.retrieve ──► _build_context ──► _pack_alternatives (cap narrowing) ──► _pack_context ──► _fit_context ──► _with_columns
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `DatabaseGraphService` (`graph_service.py:31`) | modify | import fix, `annotate_table` validation, currency helper |
| `graph_enrichment` module (`graph_enrichment.py`) | modify | proposal matching, stale support, parsing, public names, prompt line |
| `GraphRetriever` (`graph_retrieval.py:75`) | modify | `_build_context`/`_pack_alternatives` cap narrowing; `_with_columns` |

### Data Models

No model changes. `CategoryRecord` (`graph_models.py:222`) is frozen; a refreshed record is built with
`model_copy(update={"evidence": ...})`.

### New Public Interfaces

```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py
MAX_DESCRIPTION_CHARS = 240  # renamed from _MAX_DESCRIPTION_CHARS; every reference updated, no alias kept


def snapshot_digest(snapshot: GraphSnapshot, communities: tuple[CommunityRecord, ...]) -> str:
    """Renamed from _snapshot_digest; body unchanged; every reference updated, no alias kept."""


def snapshot_enrichment_current(snapshot: GraphSnapshot, taxonomy: Taxonomy, model: str | None) -> bool:
    """Whether a published snapshot's enrichment was produced under this taxonomy version, model and prompt version.

    Exactly: snapshot.taxonomy_version == taxonomy.version and every table passes
    _enrichment_current(table, taxonomy, snapshot, model). Reads only taxonomy.version.
    """
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: service annotation path and public imports | R2 | `encode_column_id` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py:668`; `_enrichment_current` — verified: `graph_enrichment.py:484` | G1, G6, AC1–AC3, AC9 | one import, two validation clauses, one call-site swap | ~30 |
| M2: enrichment category rules, parsing, public names | R2 | `_is_llm_category` — verified: `graph_enrichment.py:448`; `_llm_evidence` — verified: `graph_enrichment.py:473`; `_comment_evidence` — verified: `graph_enrichment.py:436`; `_answers` — verified: `graph_enrichment.py:431` | G2, G3, G6, AC4–AC6, AC9, AC10 | matching-set split, stale-ref refresh, parse condition, renames, one helper | ~70 |
| M3: retrieval truncation and table-cap narrowing | R2 | `_alternative_budgets` ladder — verified: `graph_retrieval.py:317`; `_OMITTED_CLARIFICATION` — verified: `graph_retrieval.py:41` | G4, G5, AC7, AC8 | one field in `_with_columns`, narrowing loop in `_pack_alternatives` | ~35 |

Totals: 3 modules — reuse 3 · stdlib/platform 0 · dependency 0 · single change 0 · new 0 · deferred 1 · est. new LOC ~135

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not
  here goes back to the spec; it is not added during implementation.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | rules R-S1…R-S3 below; `_MAX_AUTHOR_CHARS = 64` | — |
| M2 | yes | rules R-E1…R-E4 below and §2 New Public Interfaces | — |
| M3 | yes | rules R-R1, R-R2, R-R3 below | — |

### Module 1: Service (`graph_service.py`)

- **R-S1 Import.** `encode_column_id` joins the `parrot.knowledge.wiki.schema.graph_models` import block
  (`graph_service.py:14`). With it, the existing `if not refs or ...` guard (`:163`) rejects
  `support_refs=()` with `GraphError("invalid_request", ...)` (resolves `c3652c8e1cec`; already covered by the
  last case of `test_annotate_table_rejects_invalid_input`).
- **R-S2 Annotation input.** Before any other validation of the request body:
  - `author` is valid only when `author.strip()` is non-empty, at most `_MAX_AUTHOR_CHARS = 64` characters
    (new private module constant) and `str.isprintable()` (rejects line breaks and control characters).
    Otherwise `GraphError("invalid_request", "The author is invalid.")`. The human evidence detail records the
    stripped author: `f"host annotation by {author.strip()}"`.
  - a `description` is rejected (`GraphError("invalid_request", "The description is invalid.")`) when it is
    empty after `strip()`, when any line of `description.strip().splitlines()` is empty or whitespace-only (a
    paragraph break), or when its whitespace-normalized form (`" ".join(description.split())`, unchanged) is
    longer than `MAX_DESCRIPTION_CHARS`. Single line breaks inside one paragraph are still collapsed.
  - Error messages never echo the description or the author (FEAT-962 R-S3).
  - The docstring names `MAX_DESCRIPTION_CHARS` and the author rule.
- **R-S3 One currency check, public names only.** `DatabaseGraphService._enrichment_current` is removed; both
  early-return sites of `_refresh` (`graph_service.py:244`, `:254`) call
  `snapshot_enrichment_current(previous, self.enricher.taxonomy, self.enricher.model)`. The
  `graph_enrichment` import block becomes exactly
  `GraphEnricher, MAX_DESCRIPTION_CHARS, snapshot_digest, snapshot_enrichment_current`; `_PROMPT_VERSION` is no
  longer imported. Behavior is unchanged, including `False` for an empty snapshot whose taxonomy version differs.

### Module 2: Enrichment (`graph_enrichment.py`)

- **R-E1 Proposals never revive removed categories.** In `_accept_proposals`, the `known` lookup is built from
  the taxonomy categories and the `existing` records for which `_is_llm_category(category, taxonomy)` is true
  (model-created snapshot categories and records accepted earlier in the run). The values (normalized id, label,
  aliases) of every other `existing` record — a category the current taxonomy removed, possibly still
  human-assigned — form a `blocked` set. For each proposal: a `known` match maps to that id (unchanged); else a
  `blocked` match drops the proposal (no mapping, no record); else a new record is created as today. Direct
  assignments of a removed id are already filtered by `valid_category_ids` and stay so.
  *Limit (rev 0.2, `28a22c7530a8`)*: the block holds only while the removed record is in `existing`.
  `_merge_categories` publishes a non-taxonomy record only while a table references it, so a removed category that
  no table keeps (no human assignment) leaves the snapshot in the run that drops it; a later proposal with the same
  label then creates a model category (`llm` evidence, no taxonomy or human evidence). This is accepted: the curated
  record never returns, and the new one is model provenance like any other proposal. `_accept_proposals`'
  docstring states the limit.
- **R-E2 A re-asserted model category drops stale support.** In `_apply_llm_output`, let `current_refs` be the
  node ids and encoded column ids (`encode_column_id`) of every table in `tables`. A reference is *stale* when it
  starts with `"table:"` or `"column:"` and is not in `current_refs`. For each target, in `targets` order, and
  each id in its accepted `llm_categories` that names an `existing` record with
  `_is_llm_category(record, taxonomy)` true, not created in this run, and whose evidence contains a stale
  reference, the first asserting target publishes a refreshed record: every evidence item keeps only its
  non-stale `source_refs` (order preserved), an item left with none is dropped, and if no item remains the
  evidence becomes that target's model evidence `(_llm_evidence(table, model, prompt_digest), *_comment_evidence(table))`.
  `category_id`, `label`, `aliases` and `description` are unchanged. Refreshed records are returned after the
  new ones in `_apply_llm_output`'s second element, do not count against `_MAX_NEW_CATEGORIES`, and replace the
  existing record in `_merge_categories` (`records.update(proposed)` already runs after `existing`).
  *Comment marker (rev 0.2, `304ef14b0cd8`)*: when the record's evidence has a `comment` item and the refreshed
  evidence has none, append `Evidence(kind="comment", source_refs=(<asserting table node_id>,),
  detail="record text from a commented prompt")` after the refreshed items. The label and description were written
  from a commented prompt, so the record stays comment-prompted (hidden from partial callers) while its only
  reference is the asserting table, which exists in the snapshot.
- **R-E3 A proposals-only reply is unanswered, not junk.** `_parse_enrichment_response` returns the validated
  output when it has descriptions, categories or `new_categories`, and `None` only when validation fails or all
  three are empty. In `_apply_llm_output`, `_accept_proposals` runs only for a reply that answers its table
  (`_answers(output, table.node_id)`), so the proposals of a non-answering reply are ignored. Such a table stays
  `enrichment_pending` through the existing unanswered path: no repair call, `run.failed` stays false, and the
  run reports `failed_objects["enrichment"] == "incomplete_response"` when nothing else applies.
- **R-E4 Public names and prompt wording.** Rename `_MAX_DESCRIPTION_CHARS` → `MAX_DESCRIPTION_CHARS` and
  `_snapshot_digest` → `snapshot_digest` (every reference in the module and in `graph_service.py`; no aliases).
  Add `snapshot_enrichment_current` (§2) next to `_enrichment_current`. The proposal line of `_enrichment_prompt`
  reads: `"You may propose new categories in new_categories (label, description, aliases); a proposal is kept "
  "only when categories references it by its label's normalized id (lowercase letters and digits, other "
  "characters replaced by underscores)."` — split over source lines of at most 120 columns.
  `_PROMPT_VERSION` stays `"enrichment-v3"`.
- **R-E5 Docstrings (rev 0.2, `4c46330f1068`).** `_apply_llm_output`'s docstring states that each target's own
  validated reply is applied with model/comment provenance (an unanswered target stays `enrichment_pending`), and
  when a model category record is refreshed (R-E2, including the comment marker). `_accept_proposals`' docstring
  states the R-E1 limit.

### Module 3: Retrieval (`graph_retrieval.py`)

- **R-R1 Truncated views carry no stored provenance.** `_with_columns` also sets `description_evidence=()`,
  matching `_filter_table` when prose is not preserved. `category_evidence` is untouched.
- **R-R2 Place tables first, then fit alternatives (rev 0.2, `eec3b04db7d9`).** `_build_context` works in two
  passes. *Pass 1* walks the candidates in order: a candidate's nodes are `{candidate}` ∪ the nodes of its
  unambiguous linking paths to accepted candidates (alternative paths do not count). When they fit with `selected`
  within `max_context_tables`, the candidate is accepted with its linking paths; otherwise the existing rule applies
  (empty context for an explicit request, or when the candidate links to or is ambiguous with an accepted one and
  fewer than two candidates are accepted; else stop accepting and mark the context truncated). *Pass 2* collects the
  alternative groups of every ambiguous pair whose two ends were accepted, ordered by the acceptance index of the
  later end, then of the earlier end. The rungs of `_alternative_budgets(groups)` (all → two per pair → fewer whole
  pairs → none) are tried in order. Each rung withholds its own routes (R-R3) starting from the pass-1 result; it is
  skipped when `selected` plus the tables of its paths exceeds the cap, and the remaining rungs go through
  `_pack_context` (the first that fits the budgets wins). The none rung always fits the table cap. When no rung fits
  the column or character budget, a lexical request with more than two accepted candidates drops the worst-ranked one
  with the joins that end on it and tries the ladder again; otherwise the context is empty (rev 0.3). Trimming for
  the character budget never deletes the best-ranked table. A context whose offered rung is not the full `groups`, or
  from which anything was withheld or dropped, is truncated. A request stays `needs_clarification` when pass 1
  accepted an ambiguous pair, even if one of its ends is later removed, or when R-R3 withheld anything (rev 0.3);
  with no offered path the clarification is `_OMITTED_CLARIFICATION`. A non-empty context therefore always holds the
  best-ranked candidate. A larger cap can still give `empty` where a smaller one did not, when pass 1 meets a linked
  second candidate that no longer fits alone, and it can trade lower-ranked candidates or joins for a withheld route.
- **R-R3 A withheld route is never shown as resolved (rev 0.2, `e64ab8f3b335`; revised rev 0.3).** The pairs
  judged are the ambiguous pairs within the cap, plus every pair of ranked candidates whose two tables the pass-1
  join paths touch (including candidates beyond the cap), so a pair with an end that is only a bridge table counts too. A *shown route* is a shortest path
  of a judged pair that the rung does not offer and that lies entirely within the relations of the kept join paths;
  it is searched in those relations, so routes beyond the four offerable ones count. The rule is applied on every
  pass-2 rung, always to the pass-1 result, so a wider rung never decides what a narrower one drops. While a shown route exists: for a lexical
  request, remove the worst-ranked accepted candidate on any shown route (pair ends included), one per round,
  together with every join path that has it as a node; the best-ranked accepted candidate is never removed. When no
  candidate can be removed, or the request is explicit (its requested tables are never removed), withhold every join
  path that uses a relation id of a shown route. Each round removes a candidate or a join path, so the loop ends.
  Join paths that only share a relation with a route without completing it are kept (for example `alpha-gamma`
  when `gamma`–`omega` is also ambiguous through `alpha`).

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_annotate_table_publishes_human_evidence` | M1 | existing; passes again once `encode_column_id` is imported |
| `test_annotate_table_rejects_invalid_input` | M1 | existing cases incl. `support_refs=()`, plus: two-paragraph description, empty/whitespace author, 65-character author, author with a line break → `invalid_request`, nothing published, no echo |
| `test_annotate_table_collapses_one_paragraph_and_strips_author` | M1 | description with single line breaks publishes collapsed; `author="  operator  "` → detail `host annotation by operator` |
| `test_refresh_reenriches_on_taxonomy_or_model_change` | M1 | existing; still passes with the shared currency helper |
| `test_snapshot_enrichment_current_checks_taxonomy_model_and_prompt_version` | M2 | true when all match; false for another taxonomy version (also with zero tables), another model, another prompt version |
| `test_proposal_matching_a_removed_taxonomy_category_is_dropped` | M2 | new taxonomy without `legacy`; snapshot still holds `legacy`; a proposal labelled `Legacy` is neither mapped nor created; `legacy` is not assigned to the target table |
| `test_reasserted_model_category_drops_stale_support` | M2 | a column is removed, the table re-proposes its model category: the published record cites only refs of the enriched snapshot; the record keeps id/label/description |
| `test_reply_with_only_new_categories_is_unanswered_without_repair` | M2 | one LLM call, no repair prefix sent, table `enrichment_pending`, `failed_objects["enrichment"] == "incomplete_response"`, proposal not published |
| `test_prompt_asks_for_proposals_by_normalized_id` | M2 | the prompt contains the R-E4 instruction |
| `test_column_truncated_table_drops_description_evidence` | M3 | `max_columns_per_table` truncation → generated description with empty `description_evidence` |
| `test_ambiguous_pair_over_the_table_cap_stays_needs_clarification` | M3 | renamed existing test with the R-R2 expectations |
| `test_alternatives_narrow_to_two_paths_to_fit_the_table_cap` | M3 | three 2-hop paths, `max_context_tables=4` → two alternatives offered, `needs_clarification`, `truncated` |
| `test_unambiguous_path_survives_when_an_ambiguous_pair_exceeds_the_table_cap` | M3 | explicit `alpha, omega, gamma`; `alpha`–`omega` paths exceed the cap; `alpha`–`gamma` stays in `join_paths` |
| `test_removed_category_returns_only_as_a_model_category_after_leaving_the_snapshot` | M2 (rev 0.2) | run 1 drops the `Legacy` proposal and `legacy` leaves the snapshot; run 2 on a new table publishes `legacy` with evidence kinds `["llm"]` only (pins the AC4 limit) |
| `test_reasserted_comment_derived_category_keeps_a_comment_marker` | M2 (rev 0.2) | a category proposed from a commented table is asserted by an uncommented table after the first is removed: evidence kinds include `llm` and `comment`, every ref is the asserting table's, label/description unchanged |
| `test_alternatives_fit_after_accepted_tables_at_every_cap` | M3 (rev 0.2) | parametrized `max_context_tables` 3, 4, 5 over the explicit `alpha, omega, gamma` fixture: always `needs_clarification` with `("alpha-gamma",)` in `join_paths`; 3 and 4 offer no alternatives (truncated); 5 offers the paths with all five tables |
| `test_lexical_bridge_of_a_dropped_pair_is_not_accepted` | M3 (rev 0.2) | lexical `alpha omega`, cap 3, `max_candidates_per_table=1`: tables `alpha`, `omega`; no join paths; no alternatives; `needs_clarification`, truncated, `_OMITTED_CLARIFICATION` |
| `test_explicit_bridge_of_a_dropped_pair_shows_no_route` | M3 (rev 0.2) | explicit `alpha, omega, zz_left`, cap 3: those three tables; no join paths; no `alpha-left`/`left-omega` in `relations`; `needs_clarification`, truncated |
| `test_interlocked_dropped_pairs_keep_a_table_and_stay_ambiguous` | M3 (rev 0.3) | two ambiguous pairs whose routes cross each other's ends, caps 3–5: `needs_clarification`, the best-ranked table stays |
| `test_no_route_is_shown_when_the_character_budget_narrows_alternatives` | M3 (rev 0.3) | explicit and lexical, a sweep of `max_context_chars`: no non-offered route among the join paths |
| `test_larger_cap_never_trades_the_top_candidate_for_a_withheld_route` | M3 (rev 0.3) | caps 2 and 3 keep the best-ranked table and its join; cap 3 is `needs_clarification`, truncated |
| `test_route_ending_on_a_bridge_table_is_not_shown` | M3 (rev 0.3) | a pair with an unaccepted end that is only bridged through: its routes are not shown unless offered |
| `test_character_budget_drops_worst_candidates_instead_of_emptying` | M3 (rev 0.3) | no rung fits the character budget: worst-ranked candidates give way, the best-ranked table stays, `needs_clarification`, truncated |
| `test_column_budget_drops_the_worst_candidate_instead_of_emptying` | M3 (rev 0.3) | a third candidate whose join needs too many key columns is dropped; the better join stays |
| `test_character_budget_never_deletes_the_best_ranked_table` | M3 (rev 0.3) | sweep of `max_context_chars`: every non-empty context holds the best-ranked table |

### Integration Tests

| Test | Description |
|---|---|
| `packages/ai-parrot/tests/bots/database/test_graph_agent.py` (existing) | the database agent still reads graph context through the runtime |

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py
- packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py
- packages/ai-parrot/tests/bots/database/test_graph_agent.py
markers: none

### Validation Notes

> Inside a worktree run the contract with `PYTHONPATH=packages/ai-parrot/src` (the shared venv is
> editable-installed against the main checkout). On `origin/dev` at `5a93dff967` the two `annotate_table`
> tests of `test_graph_runtime.py` fail with `NameError`; every other contract test passes.

### Test Data / Fixtures

```python
# Reuse the builders in each test file (_table, _relation, _snapshot, _publish, _limits, _access, the fake
# client returning _EnrichmentOutput-shaped JSON, and test_graph_runtime.py's _Enricher fake, which exposes
# only `taxonomy` and `model` — the reason R-S3 uses a module-level helper rather than a GraphEnricher method).
```

---

## 5. Acceptance Criteria

- [ ] AC1: `DatabaseGraphService.annotate_table` publishes a human annotation on `dev` again (no `NameError`), and `support_refs=()` is rejected with `invalid_request` without publishing.
- [ ] AC2: A multi-paragraph description and an empty, over-long (more than 64 characters) or non-printable author are rejected with `invalid_request`, nothing is published, and the message echoes neither value; single line breaks within one paragraph are still collapsed and the stored author is stripped.
- [ ] AC3: `_refresh` decides enrichment currency through `snapshot_enrichment_current`, with unchanged results; `graph_service.py` imports no underscore name from `graph_enrichment`.
- [ ] AC4: A proposal that matches a category the current taxonomy removed is dropped while that category's record is in the snapshot; enrichment never assigns the removed record. Once no table references it and it leaves the snapshot, a later proposal with the same label creates a model category with `llm` evidence only (accepted limit, rev 0.2).
- [ ] AC5: When a table asserts again a model-created category whose support names a removed table or column, the published record cites only references present in the snapshot, and a record with comment provenance keeps a `comment` item (rev 0.2).
- [ ] AC6: A reply carrying only `new_categories` leaves its table `enrichment_pending` with no repair call and no `llm_failed`.
- [ ] AC7: A column-truncated table view returns its generated description with empty `description_evidence`.
- [ ] AC8: An ambiguous pair whose alternative paths exceed `max_context_tables` returns `needs_clarification` (narrowed to two paths, or to none with the omitted-options clarification), never `empty`, and unambiguous paths of the same request are kept unless AC12 withholds them, at every cap that fits the request's tables and unambiguous joins (rev 0.2: alternatives are fitted after the tables and unambiguous joins; rev 0.3: exceptions stated).
- [ ] AC9: The enrichment prompt asks for proposals by their label's normalized id; `_PROMPT_VERSION` stays `enrichment-v3`.
- [ ] AC10: `MAX_DESCRIPTION_CHARS`, `snapshot_digest` and `snapshot_enrichment_current` are public in `graph_enrichment`, and no reference to the old private names remains in the repository.
- [ ] AC11: All Validation Contract tests pass; `ruff check` is clean on changed files.
- [ ] AC12 (rev 0.3): No context lists, among its join paths, every relation of a shortest path of an ambiguous pair of ranked candidates that it does not offer, including a pair with an end that is only a bridge table. A lexical request removes the worst-ranked accepted candidate on such a path, never the best-ranked one, and otherwise withholds the join paths that would complete it, as an explicit request always does.
- [ ] AC13 (rev 0.2): `_apply_llm_output` and `_accept_proposals` docstrings state the reply, refresh and removed-category rules.

---

## 6. Codebase Contract

### Verified Imports

```python
from parrot.knowledge.wiki.schema.graph_models import (  # graph_models.py
    CategoryRecord, CommunityRecord, Evidence, GraphError, GraphSnapshot, TableNode, Taxonomy, encode_column_id,
)
from parrot.knowledge.wiki.schema.graph_enrichment import GraphEnricher  # graph_enrichment.py:130
from parrot.knowledge.wiki.schema.graph_retrieval import GraphRetriever  # graph_retrieval.py:75
from parrot.knowledge.wiki.schema.graph_service import DatabaseGraphService  # graph_service.py:31
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py
class CategoryRecord(BaseModel):  # :222 — frozen; category_id, label, aliases, description, evidence
def encode_table_id(ref: TableRef) -> str  # :634 — returns "table:v2:<urlsafe b64>"
def encode_column_id(ref: ColumnRef) -> str  # :668 — returns "column:v2:<urlsafe b64>"

# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py
_MAX_DESCRIPTION_CHARS = 240  # :37
_PROMPT_VERSION = "enrichment-v3"  # :39
_MAX_NEW_CATEGORIES = 8  # :40
class _EnrichmentOutput(BaseModel):  # :66 — extra="forbid"; descriptions, categories, new_categories
class GraphEnricher:  # :130
    async def enrich(self, candidate: GraphSnapshot, previous: GraphSnapshot | None, *, samples=None) -> GraphSnapshot  # :146
    async def _request_tables(self, targets, existing, samples) -> _EnrichmentRun  # :210
    async def _request_enrichment(self, prompt: str, attempts: int) -> tuple[_EnrichmentOutput | None, str, int, bool]  # :252
def _answers(output: _EnrichmentOutput, table_id: str) -> bool  # :431
def _comment_evidence(table: TableNode) -> tuple[Evidence, ...]  # :436
def _table_refs(table: TableNode) -> tuple[str, ...]  # :443
def _is_llm_category(category: CategoryRecord, taxonomy: Taxonomy) -> bool  # :448
def _llm_evidence(table: TableNode, model: str | None, prompt_digest: str | None) -> Evidence  # :473
def _enrichment_current(prior: TableNode, taxonomy: Taxonomy, previous: GraphSnapshot, model: str | None) -> bool  # :484
def _apply_llm_output(tables, targets, replies, taxonomy, samples, existing, *, model) -> tuple[tuple[TableNode, ...], tuple[CategoryRecord, ...]]  # :584
def _accept_proposals(output, taxonomy, existing, model, prompt_digest, samples, *, source_refs, extra_evidence, capacity) -> tuple[dict[str, str], tuple[CategoryRecord, ...]]  # :672
def _normalise(value: str) -> str  # :955 — casefold, runs of non [a-z0-9] → one space, strip
def _parse_enrichment_response(response: Any) -> _EnrichmentOutput | None  # :1009
def _enrichment_prompt(table, taxonomy, own, samples, limit) -> str | None  # :1041
def _merge_categories(existing, taxonomy, tables, proposed) -> tuple[CategoryRecord, ...]  # :1066
def _snapshot_digest(snapshot: GraphSnapshot, communities: tuple[CommunityRecord, ...]) -> str  # :1104

# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py
class DatabaseGraphService:  # :31 — imports :7-28 (graph_enrichment block :8-13, graph_models block :14-27)
    async def annotate_table(self, connection_id, table_id, *, author, description=None, category_ids=None, support_refs=None) -> RefreshReport  # :99
    async def _refresh(...) -> RefreshReport  # :225 — early returns :244, :254
    def _enrichment_current(self, snapshot: GraphSnapshot) -> bool  # :393 — removed by R-S3

# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py
_OMITTED_CLARIFICATION = "The ambiguous join options do not fit the context budget; request fewer tables."  # :41
class GraphRetriever:  # :75
    def _build_context(self, view, candidates, access, *, explicit: bool) -> GraphContext  # :145
    def _pack_context(self, view, accepted, join_paths, offered, pair_ends, *, ambiguous, explicit, truncated) -> GraphContext | None  # :216
    def _fit_context(...) -> GraphContext | None  # :273
def _alternative_budgets(groups) -> Iterator[list[tuple[tuple[str, ...], ...]]]  # :317
def _depends_on_hidden(evidence, support, hidden) -> bool  # :431
def _filter_table(table, grants, category_ids, *, preserve_prose, preserve_comment) -> TableNode  # :496
def _with_columns(table: TableNode, columns: tuple[ColumnFact, ...]) -> TableNode  # :554
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `snapshot_enrichment_current` | `_enrichment_current` | function call | `graph_enrichment.py:484` |
| `_refresh` currency check | `snapshot_enrichment_current` | function call | `graph_service.py:244`, `:254` |
| stale-support refresh | `_merge_categories` | `proposed` override | `graph_enrichment.py:1075` |

### Does NOT Exist (Anti-Hallucination)

- `MAX_DESCRIPTION_CHARS`, `snapshot_digest`, `snapshot_enrichment_current` as public names — query:
  `git grep -n -E '^(MAX_DESCRIPTION_CHARS|def snapshot_digest|def snapshot_enrichment_current)' origin/dev -- packages/ai-parrot/src/parrot/knowledge/wiki/schema/` → no hits.
- `GraphEnricher.enrichment_current` (or any currency method on the enricher) — the runtime test fake
  `_Enricher` (`test_graph_runtime.py:222`, subclass `_PendingEnricher` `:905`) has only `taxonomy` and `model`
  besides `enrich`; do not add one.
- An `encode_column_id` import in `graph_service.py` — query:
  `git grep -n 'encode_column_id' origin/dev -- packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` → only the two calls (`:157`, `:161`).
- `_MAX_AUTHOR_CHARS` — new in this spec.

### Edit Sites (Blueprint Anchors)

| File | Action | Anchor |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` | MODIFY | imports :7-28, `annotate_table` :99, `_refresh` :244/:254, `_enrichment_current` :393 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py` | MODIFY | constants :37, `_enrichment_current` :484, `_apply_llm_output` :584, `_accept_proposals` :672, `_parse_enrichment_response` :1009, `_enrichment_prompt` :1041, `_snapshot_digest` :1104 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py` | MODIFY | `_build_context` :145, `_pack_context` :216, `_with_columns` :554 |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` | MODIFY | `test_annotate_table_rejects_invalid_input` :1011 and new M1 tests |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py` | MODIFY | new M2 tests |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py` | MODIFY | rename :426, new M3 tests |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Frozen Pydantic v2 models with `model_copy(update=...)`; tuples and sorted, deterministic output.
- Evidence must stay deterministic: `_enriched_facts` (`graph_service.py`) compares by value, so a refreshed
  record's evidence order follows the original order.
- Never log prompt text, descriptions, authors or sample values.

### Decisions taken in this spec

- **Ambiguous pair at the table cap (`8831397e4ccf`).** The issue asked for a spec decision because a test
  asserts `empty`. Decided: follow FEAT-962 AC9/AC10 and narrow before the cap, staying `needs_clarification`;
  the test is renamed and its expectation changed. The test's own invariant ("never reported ready") still holds.
- **No prompt-version bump.** The R-E4 wording clarifies the existing output contract (proposals referenced by
  normalized id, which `_apply_llm_output` already expects) without changing the schema. Bumping to
  `enrichment-v4` would re-enrich every published table on its next refresh for no change in accepted values.
- **Stale support is pruned, not replaced.** Replacing a re-asserted record's support with only the asserting
  table could expose a label and description written from another table to a caller who cannot see that table;
  pruning only references to objects that no longer exist cannot hide anything from anyone. The asserting
  table's evidence is used only when nothing remains.
- **Two passes at the table cap (rev 0.2, `eec3b04db7d9`; user decision 2026-12-05).** Tables and unambiguous joins
  are placed first and alternatives take what is left, with one ladder across all pairs. Rejected: re-narrowing
  earlier groups when a later candidate does not fit (closer to rev 0.1's loop, more branches, still order-dependent).
- **A dropped pair's route is withheld (rev 0.2, `e64ab8f3b335`; user decision 2026-12-05).** A lexical candidate
  whose joins would complete a route of a pair whose alternatives were dropped is not accepted; an explicit request
  keeps its requested table and withholds those joins. Rejected: offering that route as a free alternative (a single
  listed option invites the model to pick it).
- **The worst-ranked candidate gives way (rev 0.3; `0b767bedf175`, `63bd58030ad7`, `f913f73cd7d5`).** Revises the
  rev 0.2 decision above, which dropped the candidates inside a route: that could empty the context, report a
  dropped ambiguity as `ready`, or trade the best-ranked table for a worse one. Made while implementing the user's
  "fix all issues" instruction. Rejected: never removing candidates and only withholding joins (loses more joins).
- **AC4 is narrowed, not extended (rev 0.2, `28a22c7530a8`; user decision 2026-12-05).** No schema change: a removed
  category is blocked while its record is in the snapshot. Rejected: a retired-ids field on `Taxonomy` (public model
  change, and the taxonomy is part of `_cache_key`, so every cached enrichment would be invalidated once).
- **Comment marker on refresh (rev 0.2, `304ef14b0cd8`).** Fail closed: the marker cites the asserting table, so it
  never names a removed object, and keeps the record out of partial callers' views like any comment-prompted value.

### Known Risks / Gotchas

- `graph_service.py` is also edited by R-S1 and R-S3: keep both changes in one task, or order the tasks, to
  avoid an import-block conflict.
- `_build_context`'s narrowing must not change results for requests whose alternatives already fit the cap
  (`test_two_valid_join_paths_return_alternatives`, `test_alternatives_over_budget_are_dropped_without_losing_other_joins`).
- Merge hazard that caused `fce3580dcceb`: the same file was changed by two features merged seconds apart.
  Rebase on `origin/dev` and re-run the contract before `/sdd-done`.

### External Dependencies

None.

### Known Shortcuts

| Shortcut | Limit | When to upgrade |
|---|---|---|
| Stale model-category support refreshes only on re-assertion | a model category no enriched table asserts stays withheld | if withheld categories become a reported problem |
| Removed categories are remembered only while their record is in the snapshot (rev 0.2) | a later proposal can re-create the id as a model category | if hosts need permanently retired names (add a retired-ids field to `Taxonomy`) |

---

## Decisions

```yaml
schema_version: 1
document_id: schema-graph-enrichment-fixes-2
entries:
  - id: proposals-never-revive-removed-categories
    statement: An LLM category proposal maps only to a current taxonomy category or a model-created category; a proposal matching a category the taxonomy removed is dropped while that category's record is in the snapshot, and after the record leaves the snapshot a proposal may create a model category of the same name.
    relation: constrains
    about: [knowledge-wiki]
    targets:
      - sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_accept_proposals
    contradicts: []
    supersedes: []
    rationale: FEAT-962 AC2 requires removed categories to disappear except where a human assigned them; mapping a proposal onto a removed id republished it on new tables.
    rejected_alternatives:
      - Re-create the removed id as a new model category while its record is still in the snapshot (the removed category would reappear under model provenance).
      - A retired-ids field on Taxonomy (public model change; invalidates every cached enrichment once).
  - id: reasserted-category-support-is-pruned
    statement: When a table asserts again a model-created category whose support names objects no longer in the snapshot, only those stale references are removed from the record's evidence; the asserting table's evidence is used only when nothing remains, and a record with comment provenance keeps a comment marker on the asserting table.
    relation: constrains
    about: [knowledge-wiki]
    targets:
      - sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_apply_llm_output
    contradicts: []
    supersedes: []
    rationale: Stale physical references are treated as hidden, so the category vanished for every caller; pruning restores it without widening who may see prose written from another table.
    rejected_alternatives:
      - Replace the record's support with the asserting table's references (could expose another table's prose to partial callers).
  - id: ambiguous-pair-narrows-before-table-cap
    statement: Retrieval places the requested tables and their unambiguous joins first, then fits the alternatives of every accepted ambiguous pair into the remaining table budget with one ladder across all pairs (all, two per pair, fewer pairs, none); the context stays needs_clarification.
    relation: constrains
    about: [knowledge-wiki]
    targets:
      - sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever
    contradicts: []
    supersedes: []
    rationale: FEAT-962 AC9 and AC10 forbid an empty context for an ambiguous pair and the loss of unambiguous paths; the table cap was the one budget applied before narrowing.
    rejected_alternatives:
      - Keep returning an empty context at the table cap (deadlocks the agent and drops unrelated joins).
      - Offer a single path of the pair (presents one option as a choice).
      - Fit each candidate's alternatives as it is accepted (an earlier pair's bridges crowd out later joins; a larger cap could return an empty context).
  - id: dropped-pair-route-is-withheld
    statement: A context never lists, as join paths, every relation of a shortest path of an ambiguous pair of ranked candidates that it does not offer; a lexical request removes the worst-ranked accepted candidate on such a path, never the best-ranked one, and otherwise withholds the join paths that would complete it, as an explicit request always does.
    relation: constrains
    about: [knowledge-wiki]
    targets:
      - sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever
    contradicts: []
    supersedes: []
    rationale: Two unambiguous joins through a bridge table formed one complete route of a narrowed pair and read as the resolved join, with no second option shown.
    rejected_alternatives:
      - Offer the route as a free alternative (a single listed option invites the model to pick it).
      - Remove every candidate inside a route (could empty the context or drop the best-ranked table).
```

## Consequences

<!-- decision-audit: input_digest=sha256:9f06a1ec6d767d5e6f5b0cc518936bbde0261666690fdd123c2137420f08d146 evaluation_digest=sha256:7cc8888ad1acb4c0151551be5ca4990e3907d012346846859df5fff652a89589 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:schema-graph-enrichment-fixes-2#ambiguous-pair-narrows-before-table-cap@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever; message: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever impacts 34 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime.__init__, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_alternatives_fit_after_accepted_tables_at_every_cap, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_alternatives_narrow_to_two_paths_to_fit_the_table_cap, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_alternatives_over_budget_are_dropped_without_losing_other_joins, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_ambiguous_connection_and_paths, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_ambiguous_pair_over_the_table_cap_stays_needs_clarification, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_budget_and_order, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_caps_never_hide_a_join_or_an_ambiguity, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_category_assigned_only_from_hidden_columns_is_withheld, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_character_budget_drops_worst_candidates_instead_of_emptying, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_character_budget_never_deletes_the_best_ranked_table, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_column_budget_drops_the_worst_candidate_instead_of_emptying, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_column_truncated_table_drops_description_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_eligible_alternative_survives_the_path_limit_and_narrowing, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_explicit_bridge_of_a_dropped_pair_shows_no_route, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_names_cannot_be_confirmed, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_support_never_leaks, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_tables_consume_no_budget_or_ranking, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_interlocked_dropped_pairs_keep_a_table_and_stay_ambiguous, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_join_support_requires_use_and_visible_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_larger_cap_never_trades_the_top_candidate_for_a_withheld_route, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_lexical_bridge_of_a_dropped_pair_is_not_accepted, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_lone_unverified_candidate_is_not_offered_as_a_choice, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_no_route_is_shown_when_the_character_budget_narrows_alternatives, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_nonlexical_bridge_is_retrieved, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_falls_back_when_support_hidden_or_comment_derived, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_keeps_supported_prose, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_never_sees_comment_derived_model_categories, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_never_sees_hidden_refs_in_category_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_never_sees_prose_without_support_refs, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_route_ending_on_a_bridge_table_is_not_shown, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_two_valid_join_paths_return_alternatives, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_unambiguous_path_survives_when_an_ambiguous_pair_exceeds_the_table_cap, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_unambiguous_paths_survive_an_ambiguous_pair
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:schema-graph-enrichment-fixes-2#proposals-never-revive-removed-categories@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_accept_proposals; message: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_accept_proposals impacts 2 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#GraphEnricher.enrich, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_apply_llm_output
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:schema-graph-enrichment-fixes-2#reasserted-category-support-is-pruned@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_apply_llm_output; message: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_apply_llm_output impacts 29 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#GraphEnricher.enrich, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService._refresh, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#_snapshot, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_call_budget_leaves_tables_pending_and_later_runs_finish_them, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_comment_in_prompt_marks_description_comment_derived, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_commented_prompt_marks_model_categories_comment_derived, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_each_prompt_and_its_values_cover_one_table_only, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_enrichment_is_bounded_and_idempotent, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_failed_enrichment_is_retried_and_applied, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_failing_tables_do_not_starve_the_others, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_human_decisions_survive_and_stale_ones_are_reported, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_human_description_and_categories_survive_structural_and_taxonomy_change, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_junk_and_truncated_responses_stay_pending, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_llm_output_records_model_and_prompt_digest, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_malformed_proposal_does_not_discard_the_response, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_new_rival_revokes_an_earlier_eligible_inference, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_own_model_categories_survive_reenrichment_and_stay_out_of_other_prompts, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_prompt_asks_for_proposals_by_normalized_id, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_proposal_matching_a_removed_taxonomy_category_is_dropped, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_proposed_categories_are_normalized_deduplicated_and_capped, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_reasserted_comment_derived_category_keeps_a_comment_marker, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_reasserted_model_category_drops_stale_support, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_removed_category_returns_only_as_a_model_category_after_leaving_the_snapshot, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_reply_with_only_new_categories_is_unanswered_without_repair, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_sales_category_and_llm_failure, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_snapshot_enrichment_current_checks_taxonomy_model_and_prompt_version, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_taxonomy_version_change_recomputes_non_human_categories, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_unreachable_provider_stops_the_run_early, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_unreferenced_llm_category_is_dropped_from_snapshot
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:schema-graph-enrichment-fixes-2#dropped-pair-route-is-withheld@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever; message: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever impacts 34 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime.__init__, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_alternatives_fit_after_accepted_tables_at_every_cap, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_alternatives_narrow_to_two_paths_to_fit_the_table_cap, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_alternatives_over_budget_are_dropped_without_losing_other_joins, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_ambiguous_connection_and_paths, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_ambiguous_pair_over_the_table_cap_stays_needs_clarification, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_budget_and_order, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_caps_never_hide_a_join_or_an_ambiguity, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_category_assigned_only_from_hidden_columns_is_withheld, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_character_budget_drops_worst_candidates_instead_of_emptying, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_character_budget_never_deletes_the_best_ranked_table, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_column_budget_drops_the_worst_candidate_instead_of_emptying, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_column_truncated_table_drops_description_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_eligible_alternative_survives_the_path_limit_and_narrowing, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_explicit_bridge_of_a_dropped_pair_shows_no_route, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_names_cannot_be_confirmed, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_support_never_leaks, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_tables_consume_no_budget_or_ranking, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_interlocked_dropped_pairs_keep_a_table_and_stay_ambiguous, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_join_support_requires_use_and_visible_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_larger_cap_never_trades_the_top_candidate_for_a_withheld_route, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_lexical_bridge_of_a_dropped_pair_is_not_accepted, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_lone_unverified_candidate_is_not_offered_as_a_choice, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_no_route_is_shown_when_the_character_budget_narrows_alternatives, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_nonlexical_bridge_is_retrieved, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_falls_back_when_support_hidden_or_comment_derived, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_keeps_supported_prose, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_never_sees_comment_derived_model_categories, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_never_sees_hidden_refs_in_category_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_never_sees_prose_without_support_refs, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_route_ending_on_a_bridge_table_is_not_shown, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_two_valid_join_paths_return_alternatives, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_unambiguous_path_survives_when_an_ambiguous_pair_exceeds_the_table_cap, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_unambiguous_paths_survive_an_ambiguous_pair
- `possible-supersession` [advisory]; waived_by: not recorded; participants: adr:spec:schema-graph-enrichment-fixes-2#ambiguous-pair-narrows-before-table-cap@1, adr:spec:schema-graph-enrichment-fixes-2#dropped-pair-route-is-withheld@1; scope: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever; message: adr:spec:schema-graph-enrichment-fixes-2#ambiguous-pair-narrows-before-table-cap and adr:spec:schema-graph-enrichment-fixes-2#dropped-pair-route-is-withheld share targets and about without an explicit link

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: knowledge-wiki, ledger-fix, provenance, schema-graph
- Targets resolved: 3/3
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
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 3,
    "targets_total": 3,
    "unmapped_tags": [
      "knowledge-wiki",
      "ledger-fix",
      "provenance",
      "schema-graph"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:7cc8888ad1acb4c0151551be5ca4990e3907d012346846859df5fff652a89589",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:2f3ef386fb29027442f4229829e2c729577ee3ca259c1828f8358385b88230d1",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever impacts 34 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime.__init__, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_alternatives_fit_after_accepted_tables_at_every_cap, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_alternatives_narrow_to_two_paths_to_fit_the_table_cap, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_alternatives_over_budget_are_dropped_without_losing_other_joins, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_ambiguous_connection_and_paths, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_ambiguous_pair_over_the_table_cap_stays_needs_clarification, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_budget_and_order, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_caps_never_hide_a_join_or_an_ambiguity, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_category_assigned_only_from_hidden_columns_is_withheld, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_character_budget_drops_worst_candidates_instead_of_emptying, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_character_budget_never_deletes_the_best_ranked_table, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_column_budget_drops_the_worst_candidate_instead_of_emptying, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_column_truncated_table_drops_description_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_eligible_alternative_survives_the_path_limit_and_narrowing, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_explicit_bridge_of_a_dropped_pair_shows_no_route, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_names_cannot_be_confirmed, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_support_never_leaks, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_tables_consume_no_budget_or_ranking, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_interlocked_dropped_pairs_keep_a_table_and_stay_ambiguous, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_join_support_requires_use_and_visible_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_larger_cap_never_trades_the_top_candidate_for_a_withheld_route, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_lexical_bridge_of_a_dropped_pair_is_not_accepted, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_lone_unverified_candidate_is_not_offered_as_a_choice, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_no_route_is_shown_when_the_character_budget_narrows_alternatives, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_nonlexical_bridge_is_retrieved, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_falls_back_when_support_hidden_or_comment_derived, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_keeps_supported_prose, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_never_sees_comment_derived_model_categories, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_never_sees_hidden_refs_in_category_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_never_sees_prose_without_support_refs, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_route_ending_on_a_bridge_table_is_not_shown, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_two_valid_join_paths_return_alternatives, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_unambiguous_path_survives_when_an_ambiguous_pair_exceeds_the_table_cap, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_unambiguous_paths_survive_an_ambiguous_pair",
      "participants": [
        {
          "decision_id": "adr:spec:schema-graph-enrichment-fixes-2#ambiguous-pair-narrows-before-table-cap",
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
      "fingerprint": "sha256:680b72bc18453e480aa4f553ea9345dd3582d96d373290323ea455d12eace8d1",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_accept_proposals impacts 2 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#GraphEnricher.enrich, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_apply_llm_output",
      "participants": [
        {
          "decision_id": "adr:spec:schema-graph-enrichment-fixes-2#proposals-never-revive-removed-categories",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_accept_proposals"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:7bdabc21bd43fdea55acd11019d18de9c2945e1d122f8ec9826a906fbbca9164",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_apply_llm_output impacts 29 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#GraphEnricher.enrich, sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService._refresh, sym:packages/ai-parrot/tests/integration/knowledge/wiki/test_graph_navigator.py#_snapshot, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_call_budget_leaves_tables_pending_and_later_runs_finish_them, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_comment_in_prompt_marks_description_comment_derived, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_commented_prompt_marks_model_categories_comment_derived, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_each_prompt_and_its_values_cover_one_table_only, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_enrichment_is_bounded_and_idempotent, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_failed_enrichment_is_retried_and_applied, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_failing_tables_do_not_starve_the_others, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_human_decisions_survive_and_stale_ones_are_reported, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_human_description_and_categories_survive_structural_and_taxonomy_change, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_junk_and_truncated_responses_stay_pending, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_llm_output_records_model_and_prompt_digest, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_malformed_proposal_does_not_discard_the_response, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_new_rival_revokes_an_earlier_eligible_inference, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_own_model_categories_survive_reenrichment_and_stay_out_of_other_prompts, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_prompt_asks_for_proposals_by_normalized_id, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_proposal_matching_a_removed_taxonomy_category_is_dropped, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_proposed_categories_are_normalized_deduplicated_and_capped, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_reasserted_comment_derived_category_keeps_a_comment_marker, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_reasserted_model_category_drops_stale_support, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_removed_category_returns_only_as_a_model_category_after_leaving_the_snapshot, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_reply_with_only_new_categories_is_unanswered_without_repair, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_sales_category_and_llm_failure, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_snapshot_enrichment_current_checks_taxonomy_model_and_prompt_version, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_taxonomy_version_change_recomputes_non_human_categories, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_unreachable_provider_stops_the_run_early, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py#test_unreferenced_llm_category_is_dropped_from_snapshot",
      "participants": [
        {
          "decision_id": "adr:spec:schema-graph-enrichment-fixes-2#reasserted-category-support-is-pruned",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_apply_llm_output"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:9eca2e0dd221ab1b50e7ca82444f4d9a8bda027f26e72036ae8085c1016168bb",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever impacts 34 dependent(s): sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_runtime.py#GraphQueryRuntime.__init__, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_alternatives_fit_after_accepted_tables_at_every_cap, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_alternatives_narrow_to_two_paths_to_fit_the_table_cap, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_alternatives_over_budget_are_dropped_without_losing_other_joins, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_ambiguous_connection_and_paths, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_ambiguous_pair_over_the_table_cap_stays_needs_clarification, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_budget_and_order, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_caps_never_hide_a_join_or_an_ambiguity, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_category_assigned_only_from_hidden_columns_is_withheld, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_character_budget_drops_worst_candidates_instead_of_emptying, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_character_budget_never_deletes_the_best_ranked_table, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_column_budget_drops_the_worst_candidate_instead_of_emptying, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_column_truncated_table_drops_description_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_eligible_alternative_survives_the_path_limit_and_narrowing, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_explicit_bridge_of_a_dropped_pair_shows_no_route, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_names_cannot_be_confirmed, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_support_never_leaks, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_hidden_tables_consume_no_budget_or_ranking, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_interlocked_dropped_pairs_keep_a_table_and_stay_ambiguous, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_join_support_requires_use_and_visible_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_larger_cap_never_trades_the_top_candidate_for_a_withheld_route, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_lexical_bridge_of_a_dropped_pair_is_not_accepted, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_lone_unverified_candidate_is_not_offered_as_a_choice, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_no_route_is_shown_when_the_character_budget_narrows_alternatives, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_nonlexical_bridge_is_retrieved, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_falls_back_when_support_hidden_or_comment_derived, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_keeps_supported_prose, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_never_sees_comment_derived_model_categories, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_never_sees_hidden_refs_in_category_evidence, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_partial_caller_never_sees_prose_without_support_refs, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_route_ending_on_a_bridge_table_is_not_shown, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_two_valid_join_paths_return_alternatives, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_unambiguous_path_survives_when_an_ambiguous_pair_exceeds_the_table_cap, sym:packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py#test_unambiguous_paths_survive_an_ambiguous_pair",
      "participants": [
        {
          "decision_id": "adr:spec:schema-graph-enrichment-fixes-2#dropped-pair-route-is-withheld",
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
      "fingerprint": "sha256:2e9460b765f033701b0228c21579003173025eae0e0fff99105d373c7bdb18bc",
      "kind": "possible-supersession",
      "message": "adr:spec:schema-graph-enrichment-fixes-2#ambiguous-pair-narrows-before-table-cap and adr:spec:schema-graph-enrichment-fixes-2#dropped-pair-route-is-withheld share targets and about without an explicit link",
      "participants": [
        {
          "decision_id": "adr:spec:schema-graph-enrichment-fixes-2#ambiguous-pair-narrows-before-table-cap",
          "revision": 1
        },
        {
          "decision_id": "adr:spec:schema-graph-enrichment-fixes-2#dropped-pair-route-is-withheld",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:9f06a1ec6d767d5e6f5b0cc518936bbde0261666690fdd123c2137420f08d146",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:703decce8a7b2666afd81d8829301f679bd0f3cc": "88a3ebb8b34e0be04f108139fbf623a915fd3b3b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:a93e8716b213355dc7949b14292fd8046baf38272d82e36e14507cbb5c415595",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Scope after triage? — *Resolved* (`/sdd-fix`, 2026-12-05): four issues had shipped in FEAT-962 and were
  closed on their commits after a mutation check; the NameError regression found while verifying
  `c3652c8e1cec` was filed as `issue:fce3580dcceb`, claimed with the same actor and added here.
- [x] Table-cap behavior for an ambiguous pair (`8831397e4ccf`)? — *Resolved*: narrow and stay
  `needs_clarification` (see §7 *Decisions taken in this spec*).
- [x] Rev 0.2 review gaps (`eec3b04db7d9`, `e64ab8f3b335`, `28a22c7530a8`)? — *Resolved* by the user
  (2026-12-05, `/sdd-fix --top 3`): fold into FEAT-976; two passes at the table cap; withhold a dropped pair's
  route; narrow AC4 and document the limit.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document; spec authored from ledger group
> `fixgroup:8fab5a91763d` by `/sdd-fix`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `none`. Internal fixes to the FEAT-938/962 graph pipeline; `annotate_table`'s docstring states the
  author and paragraph rules, and the new public helper documents its contract in its docstring.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-05 | Claude (`/sdd-fix fixgroup:8fab5a91763d`) | Initial spec from the seven open issues of the group |
| 0.2 | 2026-12-05 | Claude (`/sdd-fix --top 3`, `agent:sdd-fix:c2e484d1`) | Fold the five review follow-ups: R-R2 two passes, R-R3, R-E1 limit, R-E2 comment marker, R-E5; AC4/AC5/AC8 revised, AC12/AC13 added; TASK-6141, TASK-6142 |
| 0.3 | 2026-12-05 | Claude (`sdd-worker`, final review and its follow-ups) | R-R2/R-R3, G5, G7 and AC12 revised: worst-ranked candidate gives way, bridged pairs and routes beyond the offerable four are judged, every rung withholds from the pass-1 result, budgets drop worst-ranked candidates and keep the best-ranked table, AC8 exceptions stated; seven tests listed |
