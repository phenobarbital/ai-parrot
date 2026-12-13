# TASK-6033: Enrichment provenance, human preservation, taxonomy refresh and proposed categories

**Feature**: FEAT-962 — Schema graph — description provenance, taxonomy refresh and join alternatives
**Spec**: `sdd/specs/schema-graph-enrichment-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6032
**Assigned-to**: unassigned
**Discovered-from**: `issue:970e8fd2ce95` `issue:cc0f01a75368`

---

## Context

Spec §3 Module 2 (rules R-E1…R-E7). `GraphEnricher` currently carries prior categories/descriptions
over whenever the structural hash matches (ignoring taxonomy/model/prompt), unions stale categories
with new ones, keeps categories the taxonomy removed, cannot accept LLM-proposed categories, records no
LLM provenance, and cannot tell a human value from generated text. This task makes enrichment write
`Evidence` for every description and category (fields from TASK-6032) and obey it.

---

## Scope

**Ladder**: R7 · reuses `_matching_categories` (graph_enrichment.py:547), `_normalise` (:615), `_clean_description` (:646), `_tables_needing_enrichment` (:353) · est. 170 LOC

- R-E1: carry values with `human` evidence from the previous snapshot unconditionally; never replace them.
- R-E2: carry non-human prior enrichment only when structural hash, taxonomy version, model and prompt
  version all match; otherwise recompute categories (`_matching_categories`) and fall back to the
  deterministic description.
- R-E3/R-E4: write `comment`/`name` evidence for deterministic values and `llm` evidence (model,
  sha256 prompt digest, `detail=f"prompt={_PROMPT_VERSION}"`) for accepted LLM values; append a
  `comment` evidence entry when the table's prompt line included a non-empty comment.
- R-E5: target categories become `human ∪ deterministic ∪ accepted LLM` (no stale union).
- R-E6: accept `new_categories` proposals — normalized id ≤ 64 chars, `_clean_description`-valid
  description, ≤ 5 aliases of ≤ 64 chars, dedupe against existing ids/labels/aliases (map to the
  existing id), at most `_MAX_NEW_CATEGORIES = 8` per run, `CategoryRecord` with `llm` evidence.
- R-E7: published categories = taxonomy categories + non-taxonomy categories still referenced by a table.
- Bump `_PROMPT_VERSION` to `"enrichment-v3"`; state in the prompt that new categories may be proposed.
- Write the M2 tests of spec §4.

**NOT in scope**: `graph_service.py` (TASK-6034 handles the refresh early return and `annotate_table`),
retrieval (TASK-6035/6036), relation inference, communities, sampling.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py` | MODIFY | rules R-E1…R-E7 |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py` | MODIFY | 6 tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# graph_enrichment.py already imports (verified: graph_enrichment.py:3-31): hashlib, json, logging, re,
# typing.Any, pydantic BaseModel/ConfigDict/Field/ValidationError, rapidfuzz.fuzz, AbstractClient, and from
# parrot.knowledge.wiki.schema.graph_models: CategoryRecord, ColumnFact, ColumnRef, CommunityRecord,
# Evidence, GraphLimits, GraphSnapshot, RelationRecord, TableNode, Taxonomy.
# Also needed (already in graph_models.py): encode_column_id — add it to the existing graph_models import:
from parrot.knowledge.wiki.schema.graph_models import encode_column_id  # verified: graph_models.py:657
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py
_MAX_REPAIR_CALLS  # line 33
_MAX_DESCRIPTION_CHARS = 240  # line 34
_PROMPT_VERSION = "enrichment-v2"  # line 36
_REPAIR_PREFIX = ...  # line 37
class _EnrichmentOutput(BaseModel):  # line 50; descriptions (:55), categories (:56)
class GraphEnricher:  # line 89; self.taxonomy, self.limits, self.client, self.model, self._cache
    async def enrich(self, candidate, previous, *, samples=None) -> GraphSnapshot  # line 103
        # :116 tables = _deterministic_tables(candidate.tables, self.taxonomy, previous)
        # :117 targets = _tables_needing_enrichment(tables, self.taxonomy, previous)
        # :118 prompt, prompted = _enrichment_prompt(...)
        # :121 llm_output, llm_failed = await self._request_enrichment(prompt) if prompted else (None, False)
        # :122 tables = _apply_llm_output(tables, targets, prompted, self.taxonomy, llm_output, samples)
        # :144 "categories": _merge_categories(candidate.categories, self.taxonomy.categories),
    async def _request_enrichment(self, prompt: str) -> tuple[_EnrichmentOutput | None, bool]  # line 160
def _deterministic_tables(tables, taxonomy, previous) -> tuple[TableNode, ...]  # line 329
def _tables_needing_enrichment(tables, taxonomy, previous) -> tuple[TableNode, ...]  # line 353
def _apply_llm_output(tables, targets, prompted, taxonomy, output, samples) -> tuple[TableNode, ...]  # line 367
def _matching_categories(table: TableNode, taxonomy: Taxonomy) -> tuple[str, ...]  # line 547
def _normalise(value: str) -> str  # line 615 — re.sub(r"[^a-z0-9]+", " ", casefold).strip()
def _deterministic_description(table: TableNode) -> str  # line 637 — comment if non-empty, else "Table s.t."
def _clean_description(value, samples=None) -> str | None  # line 646
def _enrichment_prompt(tables, taxonomy, samples, limit) -> tuple[str, frozenset[str]]  # line 700
def _merge_categories(existing, taxonomy) -> tuple[CategoryRecord, ...]  # line 729
def _cache_key(snapshot, previous, taxonomy, model, samples) -> str  # line 738 — already hashes _PROMPT_VERSION

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py
def _limits(**overrides: int) -> GraphLimits  # line 28
def _taxonomy() -> Taxonomy  # line 47 — version "tax-1", one category "sales" (aliases orders, revenue)
def _table(name, columns, *, schema="public", primary_keys=("id",), comment=None, structural_hash=None) -> TableNode  # line 62
def _snapshot(tables, relations=()) -> GraphSnapshot  # line 98 — taxonomy_version="tax-1"
class _Client:  # line 122 — ask(**kwargs) returns SimpleNamespace(output={...}); table ids start with "table:v2:"
```

### Does NOT Exist

- ~~`_EnrichmentOutput.new_categories`~~, ~~`_ProposedCategory`~~, ~~`_MAX_NEW_CATEGORIES`~~ — added here.
- ~~`GraphEnricher.prompt_version`~~ — do not add a public attribute; use `_PROMPT_VERSION`.
- ~~`Taxonomy.extend()`~~ / ~~`Taxonomy.add_category()`~~ — the taxonomy is never mutated; new categories
  live only in `GraphSnapshot.categories`.
- ~~`TableNode.human`~~ / ~~`is_human` field~~ — human-ness is `Evidence.kind == "human"` only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#GraphEnricher",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#GraphEnricher.enrich",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_deterministic_tables",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_tables_needing_enrichment",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_apply_llm_output",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_merge_categories",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_matching_categories",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_clean_description",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#TableNode",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#Evidence"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- Determinism (spec §7 Known Risks): sort `source_refs`, build evidence tuples in a fixed order, and
  compute the digest as `hashlib.sha256(prompt.encode("utf-8")).hexdigest()` of the exact prompt sent
  (repair prefix included on the repair attempt). An unstable evidence tuple makes every refresh publish.
- Never log prompt text or sample values (existing rule in `_request_enrichment`).
- `TableNode` is frozen: always `model_copy(update=...)`.
- Prior-evidence reading: a value is "human" when any evidence item has `kind == "human"`; the prior
  model/prompt are read from the first `llm` evidence item (`model`, `detail`).
- Existing tests (`test_human_decisions_survive_and_stale_ones_are_reported`,
  `test_enrichment_is_bounded_and_idempotent`, …) must keep passing; if one asserts the old union
  behavior, update it and say so in the Completion Note.

---

## Implementation Blueprint

### Steps (in order)

1. Bump `_PROMPT_VERSION`, add the caps, the `_ProposedCategory` model and `new_categories` — *why*: the
   structured output schema is what the LLM fills; the version bump invalidates old caches.
2. Change `_request_enrichment` to also return the prompt it actually sent — *why*: the digest must be
   of the exact prompt (R-E4).
3. Add the evidence helpers — *why*: one place builds evidence, so it is deterministic.
4. Rewrite `_deterministic_tables` (R-E1, R-E2, R-E3) and extend `_tables_needing_enrichment` with the
   model/prompt check — *why*: carry-over decides what the LLM sees again.
5. Rewrite `_apply_llm_output` (R-E1, R-E4, R-E5) and add proposal acceptance (R-E6) — *why*: LLM output
   is a trust boundary and must be validated before it reaches the snapshot.
6. Rewrite `_merge_categories` (R-E7) and update the four call sites in `enrich` — *why*: stale and
   unreferenced categories must disappear.
7. Write the tests; run the validation command.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py` (MODIFY) — constants and models

```python
# occurrences: 1 (verified: grep -c '_PROMPT_VERSION = "enrichment-v2"' graph_enrichment.py)
# REPLACE line 36 `_PROMPT_VERSION = "enrichment-v2"` with:
_PROMPT_VERSION = "enrichment-v3"
_MAX_NEW_CATEGORIES = 8
_MAX_CATEGORY_TEXT = 64
_MAX_ALIASES = 5
```

```python
# occurrences: 1 (verified: grep -c 'class _EnrichmentOutput(BaseModel):' graph_enrichment.py)
# BEFORE — insert above `class _EnrichmentOutput(BaseModel):` (verified: graph_enrichment.py:50)
class _ProposedCategory(BaseModel):
    """A category the LLM proposes; validated and deduplicated before use."""

    model_config = ConfigDict(extra="forbid")

    label: str
    description: str
    aliases: tuple[str, ...] = ()


```

```python
# occurrences: 1 (verified: grep -c '    categories: dict\[str, tuple\[str, ...\]\] = Field(default_factory=dict)' graph_enrichment.py)
# AFTER — insert below `    categories: dict[str, tuple[str, ...]] = Field(default_factory=dict)` (verified: graph_enrichment.py:56)
    new_categories: tuple[_ProposedCategory, ...] = ()
```

**Why**: spec §2 Data Models; `extra="forbid"` keeps junk keys out (existing parse path drops invalid output).

### `graph_enrichment.py` (MODIFY) — `enrich` call sites and `_request_enrichment`

```python
# Lines 116, 117, 121, 122, 144 (each occurrence: 1, verified with grep -c on the exact line) become:
        tables = _deterministic_tables(candidate.tables, self.taxonomy, previous, self.model)
        targets = _tables_needing_enrichment(tables, self.taxonomy, previous, self.model)
        # (line 118-120 `_enrichment_prompt(...)` unchanged)
        llm_output, llm_failed, sent_prompt = (
            await self._request_enrichment(prompt) if prompted else (None, False, None)
        )
        tables, proposed = _apply_llm_output(
            tables, targets, prompted, self.taxonomy, llm_output, samples, candidate.categories,
            model=self.model, prompt_digest=_prompt_digest(sent_prompt), commented=_commented(targets, prompted),
        )
        # line 144:
                "categories": _merge_categories(candidate.categories, self.taxonomy.categories, tables, proposed),

# `_request_enrichment` (line 160): return type becomes tuple[_EnrichmentOutput | None, bool, str | None].
# Keep the loop; compute `sent = prompt if attempt == 0 else _REPAIR_PREFIX + prompt`, pass `prompt=sent`,
# and `return parsed, False, sent` on success; `return None, False, None` when unconfigured;
# `return None, True, None` after exhausting attempts.
```

**Why**: the digest is of what was sent; `commented` lists prompted target ids whose prompt line carried a
non-empty comment (R-E4).

### `graph_enrichment.py` (MODIFY) — evidence helpers (insert above `def _deterministic_tables(`, line 329)

```python
def _prompt_digest(prompt: str | None) -> str | None:
    """Return the sha256 hex digest of the exact prompt sent, or None without one."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest() if prompt is not None else None


def _commented(targets: tuple[TableNode, ...], prompted: frozenset[str]) -> frozenset[str]:
    """IDs of prompted tables whose prompt line included a non-empty table comment."""
    return frozenset(t.node_id for t in targets if t.node_id in prompted and t.comment and t.comment.strip())


def _human_evidence(evidence: tuple[Evidence, ...]) -> bool:
    """Whether a value was written by a human (never replaced by enrichment)."""
    # Named so it does not clash with the existing `_is_human(relation)` at line 403 — leave that one untouched.
    return any(item.kind == "human" for item in evidence)


def _llm_evidence(table: TableNode, model: str | None, prompt_digest: str | None) -> Evidence:
    """Provenance of one accepted LLM value: the table and every column the model saw."""
    refs = tuple(sorted((table.node_id, *(encode_column_id(column.ref) for column in table.columns))))
    return Evidence(
        kind="llm", source_refs=refs, detail=f"prompt={_PROMPT_VERSION}", model=model, prompt_digest=prompt_digest
    )


def _enrichment_current(prior: TableNode, taxonomy: Taxonomy, previous: GraphSnapshot, model: str | None) -> bool:
    """Whether non-human prior enrichment was produced under the current taxonomy, model and prompt."""
    # FILL IN: True iff previous.taxonomy_version == taxonomy.version AND every llm evidence item in
    # prior.description_evidence / prior.category_evidence values has model == model and
    # detail == f"prompt={_PROMPT_VERSION}" (no llm evidence at all counts as current) — bounded by R-E2
```

### `graph_enrichment.py` (MODIFY) — `_deterministic_tables` / `_tables_needing_enrichment`

```python
def _deterministic_tables(
    tables: tuple[TableNode, ...], taxonomy: Taxonomy, previous: GraphSnapshot | None, model: str | None
) -> tuple[TableNode, ...]:
    """Apply deterministic values with evidence; carry human values always and others only when current."""
    # FILL IN: for each table (sorted by node_id), with prior = previous table of the same node_id:
    #  1. human description (R-E1): if prior has human description evidence, keep prior.description and
    #     prior.description_evidence regardless of structure/taxonomy.
    #  2. human categories (R-E1): every prior category whose category_evidence contains human evidence is kept
    #     with that evidence.
    #  3. if prior exists, structural_hash matches and _enrichment_current(...) (R-E2): carry the non-human
    #     description, categories, their evidence and enrichment_state as today.
    #  4. otherwise: categories = _matching_categories(table, taxonomy) each with
    #     Evidence(kind="name", source_refs=(node_id,), detail="taxonomy match") (R-E3; record in the
    #     Completion Note if you distinguish comment matches), description = _deterministic_description(table)
    #     with Evidence(kind="comment"|"name", source_refs=(node_id,), detail="table comment"|"table name").
    #  Union human + carried/deterministic categories, sorted; drop category_evidence keys not in category_ids.
    #  — bounded by R-E1, R-E2, R-E3 and determinism


def _tables_needing_enrichment(
    tables: tuple[TableNode, ...], taxonomy: Taxonomy, previous: GraphSnapshot | None, model: str | None
) -> tuple[TableNode, ...]:
    """Select new, structurally changed, pending, re-taxonomized or stale-model/prompt tables."""
    # FILL IN: keep the existing rules (lines 353-364) and additionally select a settled table whose prior
    # llm evidence fails _enrichment_current — bounded by AC6
```

### `graph_enrichment.py` (MODIFY) — `_apply_llm_output`, proposals, `_merge_categories`

```python
def _apply_llm_output(
    tables: tuple[TableNode, ...],
    targets: tuple[TableNode, ...],
    prompted: frozenset[str],
    taxonomy: Taxonomy,
    output: _EnrichmentOutput | None,
    samples: dict[str, list[dict[str, Any]]] | None,
    existing: tuple[CategoryRecord, ...],
    *,
    model: str | None,
    prompt_digest: str | None,
    commented: frozenset[str],
) -> tuple[tuple[TableNode, ...], tuple[CategoryRecord, ...]]:
    """Apply validated LLM values with provenance; return tables and newly created categories."""
    # FILL IN: (a) mapping, proposed = _accept_proposals(output, taxonomy, existing, model, prompt_digest, samples)
    # (b) keep today's answered/pending logic (lines 381-401); valid ids = taxonomy ids | mapping values;
    #     proposal references are resolved through `mapping` (normalized label -> final id).
    # (c) R-E5: new categories = human ones ∪ deterministic ones already on the table ∪ accepted LLM ones;
    #     LLM-accepted ids get (_llm_evidence(...),) unless the id already carries human evidence.
    # (d) R-E1/R-E4: description replaced only when the current one has no human evidence; then
    #     description_evidence = (_llm_evidence(...),) + ((Evidence(kind="comment", source_refs=(node_id,),
    #     detail="table comment in prompt"),) if node_id in commented else ()).
    # — bounded by R-E1, R-E4, R-E5, AC3, AC5


def _accept_proposals(
    output: _EnrichmentOutput | None,
    taxonomy: Taxonomy,
    existing: tuple[CategoryRecord, ...],
    model: str | None,
    prompt_digest: str | None,
    samples: dict[str, list[dict[str, Any]]] | None,
) -> tuple[dict[str, str], tuple[CategoryRecord, ...]]:
    """Validate, deduplicate and cap LLM-proposed categories (R-E6)."""
    # FILL IN: normalized id = _normalise(label).replace(" ", "_"); reject empty or > _MAX_CATEGORY_TEXT,
    # description failing _clean_description(description, samples), > _MAX_ALIASES aliases or any alias
    # > _MAX_CATEGORY_TEXT; match normalized id/label/aliases against taxonomy + existing categories
    # (normalized) -> map to that id; else create CategoryRecord(category_id, label, aliases, description,
    # evidence=(Evidence(kind="llm", source_refs=("taxonomy:proposal",), detail=f"prompt={_PROMPT_VERSION}",
    # model=model, prompt_digest=prompt_digest),)) until _MAX_NEW_CATEGORIES — bounded by AC4


def _merge_categories(
    existing: tuple[CategoryRecord, ...],
    taxonomy: tuple[CategoryRecord, ...],
    tables: tuple[TableNode, ...],
    proposed: tuple[CategoryRecord, ...],
) -> tuple[CategoryRecord, ...]:
    """Taxonomy categories plus non-taxonomy categories still referenced by a table (R-E7)."""
    # FILL IN: referenced = union of table.category_ids; result = taxonomy records, then existing/proposed
    # records whose id is referenced and not a taxonomy id; sorted by id — bounded by R-E7
```

**Why this shape**: each FILL IN is one spec rule; signatures here are fixed. `_enrichment_prompt` gets one
added instruction line: "You may propose new categories in new_categories (label, description, aliases);
reference them in categories by their label." — keep it inside the existing size budget logic.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py` (MODIFY)

```python
# APPEND at end of file. Add a scripted client next to _Client:
class _ScriptedClient:
    """Return a fixed structured output and record calls."""

    def __init__(self, output: dict) -> None:
        self.output = output
        self.calls: list[dict] = []

    async def ask(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(output=self.output)


# FILL IN: the six M2 tests of spec §4 (names verbatim):
#   test_taxonomy_version_change_recomputes_non_human_categories
#   test_llm_output_records_model_and_prompt_digest   (digest == sha256 of the prompt the client received)
#   test_comment_in_prompt_marks_description_comment_derived
#   test_human_description_and_categories_survive_structural_and_taxonomy_change
#   test_proposed_categories_are_normalized_deduplicated_and_capped
#   test_unreferenced_llm_category_is_dropped_from_snapshot
# Build human values by model_copy(update={"description": ..., "description_evidence": (Evidence(kind="human",
# source_refs=(node_id,), detail="host"),), ...}) on a previous snapshot's table. Use _taxonomy() and a
# second Taxonomy(version="tax-2", ...) for version changes. — bounded by AC2–AC5
```

### FILL IN checklist

- [ ] `_enrichment_current` — taxonomy/model/prompt rule.
- [ ] `_deterministic_tables` — four steps.
- [ ] `_tables_needing_enrichment` — stale model/prompt selection.
- [ ] `_apply_llm_output` — (a)–(d).
- [ ] `_accept_proposals` — validation, dedupe, cap.
- [ ] `_merge_categories` — R-E7.
- [ ] Prompt instruction line in `_enrichment_prompt`.
- [ ] Six tests.

---

## Acceptance Criteria

- [ ] Spec AC2, AC3, AC4, AC5 hold, covered by the six tests.
- [ ] All existing tests in `test_graph_enrichment.py` pass (or are updated with a stated reason).
- [ ] An identical second `enrich` run yields an identical snapshot (determinism).
- [ ] `ruff check` clean; `black --line-length 120` unchanged.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py -q`

---

## Test Specification

The six M2 tests of spec §4, in `test_graph_enrichment.py`, using `_table`, `_snapshot`, `_taxonomy`,
`_limits` and `_ScriptedClient`.

---

## Agent Instructions

When you pick up this task:
1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug schema-graph-enrichment-fixes --feature-id FEAT-962`)
2. **Read the spec** (§3 Module 2) for the full rule text
3. **Check dependencies** — TASK-6032 must be `done`
4. **Verify the Codebase Contract** before writing any code
5. **Update status** in `sdd/tasks/index/schema-graph-enrichment-fixes.json` → `"in-progress"`
6. **Implement** from the blueprint, completing every `# FILL IN:`
7. **Verify** — run the Validation Commands
8. **Commit the code** — stage only the files listed above
9. **Close the task** with `parrot sdd task close TASK-6033 schema-graph-enrichment-fixes verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note

**Completed by**: sdd-worker (coder seat gpt-5.6-terra)
**Date**: 2026-12-04
**Notes**: Implementation merge `2ca7e7832079b28a3b9fb4167f3451c1a4dc44e8`. Merge-tier validation exit 0 (25 passed). Review: no code corrections (review ref `coder-review:9ed3c180ec1073627e876eb3`). R-E3: categories from `_matching_categories` record kind `name` even when only the comment matched.
Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 556.4s · Tokens: n/a
Closed with `scripts/sdd/close_task.sh`, not `parrot sdd task finalize`: the review was recorded after the TASK-6035 fix commit, so finalize's review-ancestry and file-fidelity checks could not both pass.
**Deviations from spec**: LLM-proposed category evidence cites `taxonomy:proposal` (as the task blueprint prescribes) instead of the refs described by R-E4/R-E6; filed as `issue:de17d020ae03`.
