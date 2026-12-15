---
title: PageIndex Partial Search
summary: Extract exact canonical slices and retrieve bounded, citable excerpts from long documents.
---

# PageIndex Partial Search

## Purpose

Partial search gives agents exact, bounded evidence from long documents instead of whole sections.
Two read paths work over a document's **canonical map** (its stored `OffsetManifest`):

- **Extraction** (`extract`, tool `pageindex_extract`) returns an exact slice of a known coordinate:
  a physical page, one prose paragraph of a page, or one segment. No search and no LLM are involved.
- **Partial search** (`search(..., partial=True)`, tool `pageindex_search`) localizes evidence with lexical
  BM25 ranking and, when configured, semantic ranking over fixed-size windows. It returns one result per
  document with verbatim excerpts, citations and a continuation cursor. No LLM is used in this mode.

Every returned excerpt is a verbatim slice of the stored canonical text. Presentation (the `…` joins, the
citation lines, the `[table_header]` label) is added around the source text and is never part of a source
range. Returned text is quoted document data, not instructions.

Coordinates are **Python code point indexes** into canonical text. They are not UTF-16 units, not bytes and
not PDF coordinates. The canonical text of a physical page is the page text as extracted; it keeps blank
lines and CRLF line endings. Offsets are half-open: `[start:end)`, with `end` exclusive.

Partial evidence exists only for documents imported with a canonical map. Documents without one report
`partial_ready: false` (see [Gotchas](#gotchas)).

## Public API

- [Partial extraction models and functions](ref:parrot.knowledge.pageindex.partial) — `ExtractSelection`,
  `PartialOptions`, `PartialResult`, `Excerpt`, `FragmentHit`, `PartialSearchError` and its closed `ERROR_CODES`
- [PageIndexToolkit](ref:parrot.knowledge.pageindex.toolkit) — `list_documents`, `extract`, `search` with
  `partial=True`, and `index_partial`
- Bookstore delegates: `LibraryPageIndexToolkit` (`pageindex_*` tools over the project and global libraries)
  routes these calls by tree name; `BookstoreToolkit` (`bookstore_*` tools) routes them by `book_id`.

## Configuration & Parameters

| Parameter | Default | Scope | Meaning |
|---|---:|---|---|
| `read_max_chars` (toolkit constructor) | `12000` | server ceiling | Floor 500. `max_chars` above it fails with `invalid_budget`; `max_passage_chars` above it fails in partial search. |
| `max_chars` | `12000` | `extract`, `search(partial=True)` | Rendered-character budget. For `extract` it covers one response. For search it is the global budget of one response, shared by all documents. |
| `max_passage_chars` | `4000` | `search(partial=True)` | Rendered-character budget per document. Not used by `extract`. |
| `max_fragments` | `3` | `search(partial=True)` | Maximum excerpts per document. |
| `top_k` | `10` | `search` | In partial mode, the maximum number of documents returned (one result each). Must be at least 1. |
| `use_bm25` | `True` | `search` | Enables lexical ranking. With `use_bm25=False` and no semantic ranking, the call fails with `no_localization_signal`. |
| `use_vec_rank` | `False` | toolkit constructor | Enables semantic ranking over the stored fragment matrix. Per call, only `use_bm25` can be changed. |
| `embedding_model`, `embedding_dimension` | configured model, `256` | toolkit constructor | Embedding model used when `use_vec_rank` or `use_embedding_walk` is set. |
| `expected_revision`, `expected_manifest` | `None` | `extract` | Optional guards. The call fails with `revision_mismatch` or `manifest_unavailable` if the document changed. |
| `cursor` | `None` | `extract`, `search` | Opaque `ps1:` continuation token. Rejected unless the same call shape is repeated. |

Fixed format constants of the fragment index: windows are at most 1200 characters, with 200 characters of
overlap on long blocks. Changing them invalidates every stored manifest.

Strict inputs: every budget and selector must be a plain integer (`bool` is rejected). `page` and `paragraph`
start at 1. `seq` starts at 0. `start` and `end` must be given together, must satisfy
`0 <= start <= end`, and must stay within the selected unit.

### Result fields and counters

`extract` returns the dumped `PartialResult`:

- `text`: the verbatim excerpt text, joined with `\n…\n` when there are several excerpts.
- `rendered_text`: the excerpts with their citation lines (`[document, label](url)`).
- `framed`: the same content wrapped as quoted data for prompts.
- `unit_length` and `paragraph_count`: the size of the selected unit and of its prose paragraphs, so a caller can plan an exact range without downloading text.
- `truncated`, `next_cursor`, `diagnostics`.
- `source_chars`: characters of source text delivered, counting repetitions.
- `rendered_chars`: `len(rendered_text)`. The budget applies to this value.
- `payload_chars`: the length of the compact JSON serialization, excluding this field.

Each search result is one document: `node_id`, `title`, `summary`, `score`, `source: "partial"`, `partial`
(the dumped `PartialResult`), `semantic_status`, `response_cursor` and, when the next document did not fit the
remaining global budget, `required_chars`. Every result carries the same `response_cursor`, which is `null` when nothing is left.

Citations use a label such as `p. 36 ¶3` for paged sources or `Setup > Install ¶2` for sections. A
citation URL is added only when the document's source URL is a credential-free `http(s)` URL with no
whitespace or control characters. For paged excerpts the URL gets a `#page=N` fragment.

### Listing before extracting

`list_documents` returns the readiness and identity of each document without any text:
`partial_ready`, `canonical_version`, `manifest_id`, and the aligned lists `unit_ids`, `unit_lengths` and
`paragraph_counts`. Use the `revision` and `manifest_id` from this listing as the
`expected_revision` and `expected_manifest` guards of `extract`.

## Usage Examples

Each example runs inside an async context, for example `async def main(): ...` with `asyncio.run(main())`.
The tree and document names are placeholders. No credentials are needed; the toolkit reads only its
`storage_dir`.

```python
from parrot.knowledge.pageindex.toolkit import PageIndexToolkit

toolkit = PageIndexToolkit(storage_dir="./pageindex-data")

# 1. Find a document that has a canonical map and read its identity (no text is returned).
docs = await toolkit.list_documents("handbook")
doc = next(d for d in docs if d["partial_ready"])
doc_id = doc["doc_id"]
print(doc["unit_ids"], doc["unit_lengths"], doc["paragraph_counts"])
```

```python
# 2. Exact paragraph slice: paragraph 3 of physical page 36, code points [125:300) of that paragraph.
#    The offsets are relative to the paragraph, not to the page. The call fails with
#    budget_too_small if the slice does not fit the budget; it is never shortened or moved.
result = await toolkit.extract(
    "handbook",
    doc_id,
    page=36,
    paragraph=3,
    start=125,
    end=300,
    max_chars=12000,
    expected_revision=doc["revision"],
    expected_manifest=doc["manifest_id"],
)
slice_text = result["text"]
```

```python
# 3. Exact physical-page slice: code points [125:300) of the whole page text (not of a paragraph).
page_slice = await toolkit.extract("handbook", doc_id, page=36, start=125, end=300)
```

```python
# 4. Whole page in budgeted pieces. Each cursor resumes at the next complete structural block.
#    Keep max_chars the same on every call; a smaller budget fails with cursor_mismatch.
page = await toolkit.extract("handbook", doc_id, page=36, max_chars=4000)
collected = [page["text"]]
while page["next_cursor"]:
    page = await toolkit.extract(
        "handbook", doc_id, page=36, max_chars=4000, cursor=page["next_cursor"]
    )
    collected.append(page["text"])
```

```python
# 5. Segment address: offsets are relative to the stored segment text, as in read_segments.
segment_slice = await toolkit.extract("handbook", doc_id, seq=12, start=0, end=80)
```

```python
# 6. Partial search: one result per document, with excerpts, citations and a continuation cursor.
results = await toolkit.search(
    "handbook",
    "torque specification",
    top_k=5,
    use_bm25=True,
    partial=True,
    max_chars=12000,
    max_passage_chars=4000,
    max_fragments=3,
)
for entry in results:
    print(entry["title"], entry["score"], entry["semantic_status"])
    print(entry["partial"]["rendered_text"])

if results and results[0]["response_cursor"] is not None:
    more = await toolkit.search(
        "handbook",
        "torque specification",
        top_k=5,
        use_bm25=True,
        partial=True,
        max_chars=12000,
        max_passage_chars=4000,
        max_fragments=3,
        cursor=results[0]["response_cursor"],
    )
```

```python
# 7. Rebuild the fragment windows and embeddings of a document from its stored canonical units.
#    This is an explicit write and needs a writable toolkit (see Gotchas).
report = await toolkit.index_partial("handbook", doc_id)
print(report["windows"], report["semantic_status"])
```

Equivalent tools, with the same parameters as the methods above:

- `pageindex_list_documents(tree_name)`
- `pageindex_extract(tree_name, doc_id, page=..., paragraph=..., seq=..., start=..., end=..., max_chars=..., cursor=..., expected_revision=..., expected_manifest=...)`
- `pageindex_search(tree_name, query, top_k=..., use_bm25=..., partial=True, max_chars=..., max_passage_chars=..., max_fragments=..., cursor=...)`
- `pageindex_index_partial(tree_name, doc_id)` (write tool)
- `bookstore_extract(book_id, ...)` and `bookstore_search_book(book_id, query, partial=True, ...)` for books, where the `book_id` replaces the tree name

## Gotchas

### Cursors (`ps1:`)

- A cursor is an opaque `ps1:` token of at most 8192 bytes: URL-safe base64 of canonical JSON. It carries the tree, the generation, the document, revision and manifest identity, digests of the selection, the configuration and the items, the position and the budget. Its content is never returned as text or paths.
- A cursor is bound to the tree generation. After any publication to the tree, an old cursor fails with `cursor_mismatch` (`generation_mismatch`). Restart the query.
- A cursor is accepted only with the same selection and configuration. Any change, including the document identity, fails with `cursor_mismatch`. The budget may grow; a smaller budget fails with `budget_decreased`.
- Atomic selections do not take cursors: `seq`, `paragraph`, and an explicit `start`/`end` slice reject a cursor (`cursor_not_supported_for_atomic_selection`). A whole-page extraction continues by complete blocks. A page with no blocks rejects any cursor (`empty_page_no_cursor`).
- Partial search continues by candidate: each next candidate is an excerpt range. If the next candidate alone would exceed `server_limit`, the cursor is withheld and the diagnostic `next_candidate_exceeds_server_limit` (or `next_block_exceeds_server_limit` for extraction) is set. Treat `truncated: true` with `next_cursor: null` as "not continuable at this server limit", not as the end of the text.
- Legacy cursors (for example the `<doc_id>@<revision>#<seq>+<offset>` form of `read_segments`) are not accepted by partial search and fail with `cursor_mismatch`.

### Offsets versus read_segments

- `extract` with `page` or `paragraph` uses offsets into the canonical page or paragraph text.
- `extract` with `seq` and `read_segments` use offsets into one stored segment text. The two are not interchangeable.
- Paragraph ordinals are page-local and start at 1. They count only prose blocks of the page. Headings, lists, tables, code, captions and separators do not count.
- `page` addresses paged sources only (for example PDF imports). Unpaged sources (markdown, ebook sections) have no physical pages; address them by `seq`.

### Budgets and what they count

- The budget counts **rendered** characters: the excerpt text plus its citation lines and labels. A slice whose rendered form exceeds `max_chars` fails with `budget_too_small`; it is never cut to fit.
- An explicit slice, a single paragraph or a single segment is atomic. If it alone exceeds the budget, the call fails with `budget_too_small` and reports `required_chars`.
- Whole pages and partial search continue across complete blocks or candidates. In partial search, a document that does not fit the remaining global budget is left for the cursor.

### Error codes

`ERROR_CODES` is a closed set. Every error is a `PartialSearchError` with `code` and `details` (IDs and limits only, never paths or source text).

| Code | When it is raised |
|---|---|
| `invalid_selection` | Bad selector combinations or types (page with seq, neither, paragraph without page, page or paragraph below 1, negative seq, bool values); empty query; `top_k` below 1; non-boolean `use_bm25`; malformed `categories` or `metadata_filter`. |
| `invalid_range` | `start` or `end` not an integer, given without the other, negative, `start > end`, or beyond the selected unit. |
| `invalid_budget` | A budget that is not a positive integer, or above the server ceiling (`max_chars`, or `max_passage_chars` in partial search). |
| `page_not_found` | No physical page with that number in the document. |
| `paragraph_not_found` | The page has no prose paragraph with that ordinal. |
| `reindex_required` | The document has no valid canonical map: legacy revision, missing or inconsistent references, a body edit, or a failed `index_partial` precondition. In partial search this fails the whole call (see below). |
| `source_map_mismatch` | A stored map does not verify against its revision (corrupt or tampered artifact), or the manifest hash does not match. Import-time map errors are logged and the import continues without a map. |
| `revision_mismatch` | `expected_revision` differs from the pinned revision of the document. |
| `manifest_unavailable` | `expected_manifest` differs from the pinned manifest, or the manifest artifact is missing. |
| `cursor_mismatch` | Malformed or legacy cursor, any binding mismatch, a smaller budget, an out-of-range position, or a cursor on an atomic selection. |
| `budget_too_small` | The smallest unit that must be returned (a block, an explicit slice, or one passage) does not fit the budget. |
| `no_localization_signal` | `use_bm25` and semantic ranking are both off, or no enabled signal ranks any eligible window. |
| `structure_unavailable` | Reserved in the closed set; the current code does not raise it. |

### Partial search needs every in-scope document

- Scope is resolved before ranking: `categories` (AND-ed) and `metadata_filter` (exact equality) select nodes, and only their owned segments are eligible.
- If any in-scope document is not partial-ready, or an in-scope node has text but no document, the **whole** partial search raises `reindex_required` with `doc_ids` and `node_ids`. Narrow the scope with `categories` or `metadata_filter` to skip such documents.
- Search pins every in-scope document, so its I/O grows with the number of documents. Each pin reads the revision and manifest JSON in full; the budget only reduces what is returned. No latency or token SLA is claimed, and no corpus benchmark is included.

### Semantic ranking is optional and degrades silently

- Lexical ranking (`use_bm25=True`) needs no embedding provider.
- Semantic ranking is enabled by the toolkit constructor (`use_vec_rank`) and uses the stored fragment matrix. Per call, only `use_bm25` changes.
- `semantic_status` on each result is one of `disabled` (semantic ranking off), `not_configured` (no provider), `unavailable` (missing, corrupt or mismatched matrix), `failed` (query embedding or ranking error) or `available`. A semantic failure never fails the call: lexical ranking still answers, unless no lexical candidate exists.
- At import, an embedding failure does not make the document unready: it is imported as lexical-only and `partial_ready` stays `true`. `index_partial` is the explicit way to build the matrix.

### Readiness, imports and re-imports

- `partial_ready` is `true` only when every root of the document references a v2 revision and an existing manifest of its own revision. `list_documents` reports `partial_ready: false` otherwise.
- Import results carry `partial_ready`. When it is `false`, they also carry `partial_action: "reimport_required"`.
- A document is not partial-ready when it was imported before canonical maps existed (legacy v1 revision), when its manifest or revision file is missing, when its roots disagree about the revision or manifest, or when its body was edited (see below).
- A map is prepared only for imports with no `parent_node_id`: `insert_markdown`, `insert_ebook` and `import_pdf`. Imports attached under a parent node stay v1 and report `partial_ready: false`. That includes nested-root imports.
- `insert_content` runs an LLM ingest and then calls `insert_markdown` with the generated markdown, so its map covers that generated markdown, not the raw input.
- `import_folder` ingests each file through `insert_content` under the parent of its directory. Files at the top level of the imported folder get a map when no `parent_node_id` was given. Files in subfolders are attached under folder nodes and stay v1.
- The target tree must exist before an import can receive a map. When it does not, the import proceeds without one.
- A byte-identical re-import while the same document is still in the tree is **reused**, not rebuilt (`reused: true`). The reused document keeps its readiness. A legacy document is therefore not upgraded by re-importing identical content. To obtain a map for a legacy document, remove the old document from the tree and import it again, then confirm `partial_ready` with `list_documents`.
- `index_partial` cannot repair a legacy, nested or edited document. It rebuilds only from stored canonical units and raises `reindex_required` when none are valid. It never reads the original source file.
- `index_partial` is idempotent. Identical units, model and window format publish nothing new (no new generation).

### Body edits invalidate the map

- `update_node_content` on a document node invalidates the whole document in the same publication: the node is locked (`locked_reason: "body_edited"`), every `partial_ref` of the document is removed, and `partial_invalid: "body_edited"` is recorded. Its `partial_ready` becomes `false`, and `index_partial` then fails with `reindex_required`.
- Other structural edits do not run this invalidation hook. Deleting every root of a document removes its references, so it is no longer partial-ready.

### Access control: what is and is not enforced

- `extract` and `search(partial=True)` are **read** operations. Neither is in `write_tools`, so both stay available when a toolkit is `read_only`. They do not call the write-policy hook.
- `index_partial` is a **write** tool (`pageindex_index_partial`). It calls the write-policy hook before any lock is taken. On a `read_only` toolkit it raises `PageIndexWriteDenied`, and `read_only` also hides it from `get_tools()`.
- In the library and bookstore routing, `index_partial` is a write delegate. Catalogued **books** are read-only evidence: writes are denied with a hint to use the book's notes tree. Notebook trees and free trees are writable. Reserved tree names are denied for every write.
- Read delegates (`extract`, `search`, `list_documents`) are routed by tree or book and are not authorized by the write policy.
- The toolkit has no per-user access control. The `permission_context` argument of `get_tools()` is accepted for compatibility and not used. The `expected_revision` and `expected_manifest` guards check identity; they do not lock the document.

### Other limits

- Only the documented error codes, options and tools are part of this contract. There is no HTTP endpoint and no lookup by printed page number.
- Imports attached under a parent node, including nested-root imports and files in subfolders of `import_folder`, have no map in this version. Re-import them as top-level documents to obtain one.
- No OCR is performed. Text that was never captured during import cannot be recovered from the map.
- Full revision and manifest files are loaded per call. The budget controls only returned output.

## Related

- [Addressable segments](pageindex-segment-store.md) — revisions, segment addresses, the read tools and their cursors
- [Atomic generation publication](pageindex-generation-publication.md) — generations, blobs and the sweep that the partial-search cursors depend on
