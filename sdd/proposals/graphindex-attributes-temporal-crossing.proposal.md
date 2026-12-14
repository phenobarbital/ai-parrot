---
id: FEAT-1022
title: GraphIndex — source-dated versions, queryable attributes, working vectors and exhaustive entity crossing
slug: graphindex-attributes-temporal-crossing
type: feature
mode: enrichment
status: review
source:
  kind: inline
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-14
  summary_oneline: GraphIndex attribute tree, temporal versioning and entity-crossing retrieval, with emails as use case
overall_confidence: medium
base_branch: dev
projects: [ai-parrot, ai-parrot-tools]
tags: [graphindex, postgres, temporal, hybrid-retrieval, email]
research_state: sdd/state/FEAT-1022/
created: 2026-12-14
updated: 2026-12-14
---

# FEAT-1022 — GraphIndex: source-dated versions, queryable attributes, working vectors and exhaustive entity crossing

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: `inline`
> **Audit**: [`sdd/state/FEAT-1022/`](../state/FEAT-1022/)

---

## 0. Origin

The owner's request, translated from Spanish (full text in `sdd/state/FEAT-1022/source.md`):

> An sdd-proposal about GraphIndex to have the whole attribute tree (not only who sends or who receives, but
> subject, origin, etc.), plus a timestamp and versioning (for the "newest version wins" rule). […] verify that it
> can also use the vectors with an embedder of ai-parrot itself.

**Reference question**: "all the emails where Steven talked about Pokemon".

**Initial signals**:
- Verbs: "have", "verify", "version" → new capability plus a check of an existing one.
- Named entities: GraphIndex, Postgres, emails, attachments.
- Acceptance criteria provided: no.

---

## 1. Synthesis Summary

The Postgres plane from FEAT-520 already has most of the storage this request needs: validity ranges, a body column,
tags and vectors. What is missing is the wiring, and several parts of it fail today. Vectors never arrive through
`GraphIndexBuilder`, the last ingested version wins whatever its date, the body is not searchable, edge roles are
lost, and tenants in one schema overwrite each other. The proposal fixes those paths, adds an exhaustive
entity-crossing method to `GraphIndexToolkit`, and adds an extractor that turns an email into nodes and edges. PDFs
keep going to PageIndex through `LoaderExtractor`, linked from the graph. Every fault below was reproduced on a
disposable Postgres unless the confidence map says otherwise.

### What was asked, and the answer

| Request | Today | Proposed |
|---|---|---|
| Whole attribute tree | Node tags are stored but cannot be filtered; edge tags are lost | Filter nodes by attribute; keep roles on edges |
| Timestamp and "newest version wins" | Ingestion time decides | The date of the source decides |
| Vectors with an ai-parrot embedder | The query works; the load fails | Fix the load and connect the agent tool |
| Crossing entities | Ranked list cut at 20 | Complete list with a total |

---

## 2. Codebase Findings

> Findings are in `sdd/state/FEAT-1022/findings/`. The experiment is `probe.py`, its result `probe-output.txt`
> (synthetic emails, pgvector on PostgreSQL 16).

### 2.1 Localization

| # | Path | Symbol | Line | Role | Evidence |
|---|------|--------|------|------|----------|
| 1 | `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` | `_upsert_node` | 309 | writes a node version; where source date and body must enter | F002, F004 |
| 2 | `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` | `_node_content_hash` | 174 | decides whether a write creates a version | F003 |
| 3 | `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` | `_upsert_edge` | 388 | writes an edge; drops attributes today | F005 |
| 4 | `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` | `upsert_embeddings` | 1348 | stores vectors; expects pairs instead of the declared dict | F006 |
| 5 | `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` | `hybrid_retrieve hood` | 1584 | graph leg; follows outgoing edges only | F008 |
| 6 | `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` | `hybrid_retrieve knn_leg` | 1605 | vector leg; no model filter | F007 |
| 7 | `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` | `load_graph predicate` | 724 | "current" predicate that differs from the hybrid one | F011 |
| 8 | `packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py` | `_ddl` | 198 | schema; needs an edge attribute column and an attribute index | F001, F005 |
| 9 | `packages/ai-parrot/src/parrot/knowledge/graphindex/builder.py` | `GraphIndexBuilder.build` | 252 | hands vectors to the backend and hides the failure | F006 |
| 10 | `packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py` | `EmbeddingPersistence` | 172 | declared vector contract (dict) | F006 |
| 11 | `packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py` | `HybridRetrievalPersistence` | 179 | declared hybrid contract that Postgres does not match | F015 |
| 12 | `packages/ai-parrot/src/parrot/embeddings/graphindex.py` | `GraphIndexEmbedder.__init__` | 47 | always loads a HuggingFace model | F007 |
| 13 | `packages/ai-parrot/src/parrot/embeddings/graphindex.py` | `_get_embed_text` | 167 | chooses the embedded text; ignores the body | F004 |
| 14 | `packages/ai-parrot/src/parrot/knowledge/graphindex/factory.py` | `make_stub_tenant_context` | 69 | already carries a schema name per tenant | F010 |
| 15 | `packages/ai-parrot-tools/src/parrot_tools/graphindex/toolkit.py` | `graph_hybrid_retrieve` | 1297 | agent tool; vector leg not wired | F009, F016 |
| 16 | `packages/ai-parrot-tools/src/parrot_tools/graphindex/toolkit.py` | `GraphIndexToolkit` | 109 | home of the new crossing method | F016 |
| 17 | `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/loader.py` | `LoaderExtractor` | 142 | PDF to PageIndex tree, already linked to the graph | F012 |
| 18 | `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_sqlite.py` | `SQLitePersistence` | 139 | second backend; one file per tenant | F018 |
| 19 | `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/loader.py` | `_make_node_id` | 118 | document id derives from the source URI; the checksum enters here | F018 |
| 20 | `packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py` | `UniversalNode` | 149 | node model; no source date or body | F002 |

### 2.2 Constraints Discovered

- **Protocols are the contract other backends copy.**
  *Implication*: Fix the vector and hybrid contracts once, before FEAT-1016 implements them, and cover them in the conformance suite.
  *Evidence*: F006, F015

- **Domain meaning is expressed with tags on existing kinds.**
  *Implication*: People are concept nodes with an entity type attribute; roles are edge attributes. No new enum members.
  *Evidence*: F013

- **One current edge per source, target and kind.**
  *Implication*: Roles must be a list on that edge.
  *Evidence*: F005

- **"Current" has two definitions.**
  *Implication*: All read paths must share one before source dates are written.
  *Evidence*: F011

- **A vector belongs to a version.**
  *Implication*: Every new version needs its vector, or the node leaves the vector leg.
  *Evidence*: F003, F007

- **The query encoder falls back to a placeholder hash.**
  *Implication*: The hybrid tool must drop the vector leg in that case and say so.
  *Evidence*: F016

### 2.3 Recent History (Relevant)

| Commit | When | Message |
|--------|------|---------|
| `7a251e7f8a` | 2026-10-27 | style(adr-prefixed-aliases): FEAT-760 — full lint pass |
| `3fcb5271ea` | 2026-10-15 | fix(graphindex-core-seams): actionable PG DSN error, accurate settings docs, … |
| `55833a2f98` | 2026-10-15 | feat(graphindex-core-seams): TASK-4319 — graph backend registry, NullPersistence, file_hashes, conformance suite |

The area has been quiet since October, so this is not a recent regression. *Evidence*: F017

---

## 3. Probable Scope

### What's New

- **Source date and body on a node** — two optional fields on `UniversalNode`, written to the existing `validity` and
  `body` columns. *If not built*: a late email keeps overwriting newer content, and no search reaches what an email
  says.
- **Edge attributes in Postgres, and an index for node attributes** — a column on `edges` and an index on the node
  tags. *If not built*: "sent by" cannot be told from "in cc", and subject or origin cannot be filtered.
- **`GraphIndexToolkit.find_by_entities`** (working name) and its persistence method — every node linked to **all** the
  given entities. It also accepts attribute filters, a text condition and a date range. *If not built*: the reference
  question returns the 20 best ranked emails, not all of them.
- **`EmailExtractor`** — one MIME message becomes an email node, people, thread and attachments, from the headers and
  without an LLM. Each PDF goes to `LoaderExtractor`. *If not built*: every project rebuilds that mapping.

#### Rules for "newest version wins"

1. The date of the source decides. Without one, the ingestion time is used, as today.
2. A late load is inserted in its place in the history and never replaces newer content.
3. On equal dates, the last ingestion wins.
4. The rule applies between versions of the **same node id**. Emails and attachments never change: the Message-ID
   identifies an email, and the checksum identifies an attachment. What gets versioned is what they announce, such as
   a promotion, under an id the project provides.
5. An edited attachment is therefore a different node, not a new version. To find the latest one, the crossing sorts
   by source date.

#### Rules for attachments

1. The checksum is the only identity. The file name never is.
2. The same file in ten emails is one node with ten relations, and one PageIndex tree if it is a PDF.
3. The file name and the date it was sent belong to the relation, because they can differ in each email.  *Evidence*: F018

#### Rules for entity crossing

1. Conditions are combined with AND, and each entity can require a relation and a role ("Steven as sender").
2. The answer carries the total and a cursor. It is never cut silently.
3. Topics come from extraction, so an email without its topic edge is missed. The text condition covers emails that
   name the term; only the vector search can suggest those that do not ("Pikachu").

#### Backends *(SQLite scope pending the owner's confirmation)*

What each backend would offer once this feature is done:

| Capability | Postgres | SQLite |
|---|---|---|
| Filter by attributes, roles on edges | yes | yes |
| Exhaustive entity crossing | yes | yes |
| Search in the body | yes | yes |
| Newest source date wins | yes, with history | yes, without history: an older load is ignored |
| Queries at a past date | yes | no |
| Vectors | yes | no (deferred) |
| Tenant isolation | one schema per tenant | one file per tenant, as today |

Attributes live in the same field of the node in both, so choosing a backend does not change the model.  *Evidence*: F018

### What Changes

- **`persist_postgres.py`::`upsert_embeddings`** — accept the mapping the protocol declares.  *Evidence*: F006
- **`protocols.py`::`HybridRetrievalPersistence`** — declare the signature that Postgres implements.  *Evidence*: F015
- **`builder.py`::`GraphIndexBuilder.build`** — pass the embedding model name with the vectors.  *Evidence*: F006
- **`embeddings/graphindex.py`::`GraphIndexEmbedder`** — choose the embedding provider; embed the body.  *Evidence*: F004, F007
- **`persist_postgres.py`::`_node_content_hash`** — ignore the volatile index position.  *Evidence*: F003
- **`persist_postgres.py`::`_upsert_node`, `_upsert_edge`** — write source date, body and edge attributes.  *Evidence*: F002, F004, F005
- **`persist_postgres.py`::`hybrid_retrieve`** — follow edges in both directions; filter vectors by model; accept a
  numpy query.  *Evidence*: F007, F008
- **`persist_postgres.py`::`load_graph`, `history`** — one definition of "current"; tolerate equal dates.  *Evidence*: F011
- **`toolkit.py`::`graph_hybrid_retrieve`** — add the vector leg with the injected embedder.  *Evidence*: F009, F016
- **`factory.py`** — open the tenant's own schema.  *Evidence*: F010
- **`persist_sqlite.py`** — edge attributes, body, and ignoring older loads.  *Evidence*: F018
- **`persistence_conformance.py`** — cases for vectors, hybrid retrieval and tenant isolation.  *Evidence*: F015

### What's Untouched (Non-Goals)

- `navigator-plugins`: its refactor is a separate process in that repository.
- The `GoogleEmbeddingModel` constructor bug: it has its own brief. Google embeddings here depend on that fix.
- The behaviour of `PostgresWikiStore`, which shares the tables and scopes itself by namespace.
- Deferred: vectors on SQLite — a deployment without Postgres that needs them; the wiki plane shows how.  *Evidence*: F018
- Deferred: version history on SQLite and ArangoDB — a project that needs past states on those backends.
- Deferred: a "supersedes" relation between different nodes — a case where sorting attachments by date is not enough.
- Deferred: reading mailboxes (IMAP, Office 365) — a project that asks ai-parrot to own the polling.
- Deferred: Outlook `.msg` files — real messages that only exist in that format.

### Patterns to Follow

- Express meaning with attributes on existing kinds, as FEAT-392 did: people are concept nodes with an entity type,
  and roles live on the edge.  *Evidence*: F013
- Hide the new tool when the backend cannot serve it, like the temporal tools.  *Evidence*: F016
- Keep weights and limits out of the agent's parameters.  *Evidence*: F009

### Suggested order

1. **Contract fixes** (vectors, hybrid signature, conformance cases). Small, and FEAT-1016 waits only for this part.
2. Tenant schema, before any real email is stored.
3. Source dates, body and attributes.
4. Vector leg in the agent tool, and entity crossing.
5. Email extractor.

### Integration Risks

- **FEAT-1016 specifies the broken signature.** Its spec must be amended when step 1 lands.  *Evidence*: F015
- **Late insertions touch neighbouring versions.** `revert_commit` restores rows with the current time, so it needs to
  know about the neighbours it changed.  *Evidence*: F002, F011
- **Future dates from a wrong sender clock.** Such a version would hide the real one; the writer needs a rule.  *Evidence*: F011
- **A schema per tenant multiplies connection pools.** Share one pool across tenants.  *Evidence*: F010
- **Emails are untrusted text.** Their content must reach the model as retrieved documents, never as instructions.

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | The Postgres schema already has validity ranges, body, tags and vectors. | F001 | high | Read in the DDL. |
| C2 | Today the last ingested version wins, whatever the date of the source. | F002 | high | Read and reproduced (probe E). |
| C3 | Vectors never reach Postgres through GraphIndexBuilder. | F006 | high | The call was reproduced (probe A); the builder catches the error by reading. A full build was not run. |
| C4 | The vector leg works with an embedder shipped by ai-parrot. | F007 | high | Reproduced with the HuggingFace backend (probe B). Other backends not exercised. |
| C5 | The graph leg cannot go from a topic or person to the emails. | F008 | high | Read and reproduced (probe C). |
| C6 | No operation returns the exhaustive intersection of two entities. | F009 | high | Read and reproduced (probe I). |
| C7 | Tenants sharing a schema read and overwrite each other. | F010 | high | Reproduced (probes D and K). |
| C8 | The node body is not searchable by text or by vector. | F004 | high | Text reproduced (probe G); vector side by reading. |
| C9 | Edge roles are lost in Postgres. | F005 | high | Reproduced (probes H and N). |
| C10 | An email extractor can delegate PDFs to LoaderExtractor unchanged. | F012, F014 | medium | The link exists; the combination was not tried. |
| C11 | One schema per tenant needs no change to table definitions. | F001, F010 | medium | The schema name is already a parameter. Pool sharing, name derivation and existing data were not prototyped. |
| C12 | Inserting a late version between two others is possible under the exclusion constraint. | F001, F011 | medium | Follows from the constraint; no prototype of the writer. |
| C13 | SQLite can serve attributes, roles and entity crossing for a single process and small volumes. | F018 | medium | Crossing, date filter and tenant isolation reproduced; volume and concurrency not measured. |
| C14 | A checksum in the source URI gives equal files one node and one tree. | F018, F012 | high | Ids reproduced; the tree name uses the same function. |

Distribution: **10** high, **4** medium, **0** low. The overall level is medium because the medium claims support
the parts still to be designed.

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] **Which date decides "newest version wins"?** — *Resolved by the owner (2026-12-14)*: The date of the source. A late load is inserted in its place in the history. On equal dates the last ingestion wins.
  *Resolves claims*: C2, C12

- [x] **How are tenants isolated in Postgres?** — *Resolved by the owner (2026-12-14)*: One schema per tenant.
  *Resolves claims*: C7, C11

- [x] **Is an email extractor part of this feature?** — *Resolved by the owner (2026-12-14)*: Yes: a MIME message becomes nodes and edges from its headers, without an LLM. Reading mailboxes is out of scope.
  *Resolves claims*: C10

- [x] **Which goes first, this feature or FEAT-1016?** — *Resolved by the owner (2026-12-14)*: This feature first; FEAT-1016 waits at least for the contract fixes.
  *Resolves claims*: C3

- [x] **What makes two attachments the same one?** — *Resolved by the owner (2026-12-14)*: Only the checksum. The file name does not identify an attachment.
  *Resolves claims*: C14

- [x] **Is entity crossing a standalone tool or part of the toolkit?** — *Resolved by the owner (2026-12-14)*: a
  method of `GraphIndexToolkit`.
  *Resolves claims*: C6

### Unresolved (defer to spec / implementation)

- [ ] **What is the schema name of a tenant, and what happens to data already in the shared schema?** — *Owner*: spec
  (the owner asked for a suggestion)
  *Blocks claims*: C11
  *Suggestion*: `graphindex_<readable tenant name>_<short hash of the tenant id>`. The hash keeps apart tenants whose
  names look alike once cleaned. Isolation is opt-in per deployment. The shared schema stays as it is, and a tenant that
  switches is ingested again: copying is not safe, because ids already overwritten cannot be recovered.
- [ ] **Is SQLite a supported backend for this feature?** — *Owner*: Jesus Lara
  *Blocks claims*: C13
  *Plausible answers*: a) yes, with the capabilities in the Backends table (recommended) · b) Postgres only
- [ ] **Do attributes stay in the existing `domain_tags`?** — *Owner*: spec
  *Blocks claims*: C1
  *Plausible answers*: a) yes, with an index; it works the same in both backends (recommended) · b) in a new column, apart from internal tags

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-1022`** — *Rationale*: the change sites are located and reproduced, the owner decided the forks, and
the remaining questions are design details.

### Alternatives

- **`/sdd-brief` for step 1 only** — if FEAT-1016 is urgent, ship the contract fixes first and spec the rest.
- **`/sdd-brainstorm FEAT-1022`** — if you want to compare tenant isolation strategies in depth.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-1022/state.json` |
| Source (raw) | `sdd/state/FEAT-1022/source.md` |
| Research plan | `sdd/state/FEAT-1022/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-1022/findings/F001-*.md` … `F018-*.md` |
| Synthesis (JSON) | `sdd/state/FEAT-1022/synthesis.json` |
| Experiment and result | `probe.py`, `probe-output.txt`, `probe_sqlite.py`, `probe-sqlite-output.txt` in `sdd/state/FEAT-1022/` |

**Budget consumed** (approximate):
- Files read: 19 / 40
- Grep calls: 23 / 25
- Git calls: 8 / 10
- Wall time: about 43 min against a 300 s profile, because of the live experiments and the owner's answers
- Truncated: **no**

**Deviations from the command**: research ran sequentially, because the scope was one package. The research plan was
written down after the queries, and the owner was asked the four questions directly instead of approving the plan first.

**Not verified**: OpenAI and Google embedders, a full `GraphIndexBuilder` run, and behaviour with large volumes.

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Jesus Lara / Claude Code |
