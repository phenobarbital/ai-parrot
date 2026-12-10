---
id: F006
query_id: Q010
type: grep
intent: "Existing convention for a graph node pointing at an external document: authority documents, doc_type, source, post_query, FILTERED_VECTOR_DOC_TYPES."
executed_at: 2026-12-10T00:00:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F006 — A graph node already points at an external body: Document.pageindex_tree_id

## Summary

The shipped knowledge ontology (FEAT-159) already has the "graph node whose body lives elsewhere"
convention: the `Document` entity carries `pageindex_tree_id`, the name of the PageIndex tree that
holds the body, consumed by `PageIndexToolkit.search_documents_scoped`. Two more pointer mechanisms
exist at pattern level: `post_action: vector_search` + `post_query` (a field of the graph row becomes
the vector query) and `post_action: tool_call`. The spec's `page: '<plane>::<page id>'` field would be
a FOURTH way to reach a body from a node. The `::` qualifier it uses is the wiki's existing id
convention, with public helpers. The ontology package does not import the wiki store anywhere today.
Covers Q010 and the conventions part of Q018.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/defaults/knowledge.ontology.yaml`
  lines: 53-100
  symbol: `Document`
  excerpt: |
    Document:
      collection: documents
      source: confluence
      key_field: document_id
      properties:
        - document_id: {type: string, required: true, unique: true}
        - title: ...
        - doc_type: {enum: [policy, manual, memo, guide, faq]}
        - pageindex_tree_id:
            type: string
            description: >-
              Name of the PageIndex tree (NodeContentStore + JSONTreeStore)
              that holds the document's body. Used by
              PageIndexToolkit.search_documents_scoped to scope the LLM
              tree-walk to documents the graph identified as authoritative.

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/defaults/knowledge.ontology.yaml`
  lines: 192-238
  symbol: `authoritative_doc_for_topic`
  excerpt: |
    authoritative_doc_for_topic:
      ...
          document_id:       doc.document_id,
          doc_type:          doc.doc_type,
      post_action: tool_call

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py`
  lines: 261-298
  symbol: `TraversalPattern`
  excerpt: |
    post_action: Literal["vector_search", "tool_call", "none"] = "none"
    post_query: str | None = None
    tool_call: ToolCallSpec | None = None
    model_config = ConfigDict(extra="forbid")

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py`
  lines: 44-59
  symbol: `OntologyRAGMixin`
  excerpt: |
    4-Level Degradation Chain (FEAT-159)
    - "graph:primary" / "graph:secondary" / "vector:filtered" / "vector:plain" / "ontology" / "vector_only"

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py`
  lines: 702-722
  symbol: `OntologyRAGMixin._extract_post_query`
  excerpt: |
    def _extract_post_query(

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/context.py`
  lines: 55-60
  symbol: `split_namespaced_id`
  excerpt: |
    def split_namespaced_id(page_id: str) -> tuple[str | None, str]:
        """Split a possibly qualified page id into ``(namespace, local_id)``.
        Ids are qualified with the **first** ``::`` only

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/context.py`
  lines: 83-86
  symbol: `qualify_id`
  excerpt: |
    def qualify_id(namespace: str | None, page_id: str) -> str:

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/vocabulary/settings.py`
  lines: 46-46
  symbol: `resolve_setting`
  excerpt: |
    from parrot.knowledge.wiki.project import resolve_setting

## Notes

- Merged from lanes: FC-008.
- Reuse verdict, M4 parsing: do not hand-roll the `'<plane>::<page id>'` split —
  `split_namespaced_id` / `qualify_id` are the existing, tested helpers (first `::` only, inner
  colons preserved). The spec text describes the same format without naming them.
- Reuse verdict, M4 concept: partial overlap, not a duplicate. `pageindex_tree_id` scopes an
  LLM tree-walk over a PageIndex tree; the spec's `page` copies one wiki page's title/body into the
  row. Different stores, different granularity. But the spec must name `pageindex_tree_id` and say
  how the two relate (a `Document` may carry both; which wins?), otherwise FEAT-1008 repeats the
  FEAT-998 pattern of adding a parallel convention next to an undocumented existing one. This also
  bears on spec Q3 ("`page` on any document or only on the knowledge entity"): the existing pointer
  lives on ONE entity (`Document`), declared as a typed property in YAML, not as a free field on any
  document.
- Alternative the spec did not weigh: declare the pointer as an entity property (like
  `pageindex_tree_id`) so the ontology schema validates it, instead of a magic `page` key detected at
  read time.
- The only `parrot.knowledge.wiki` import inside `knowledge/ontology/` is `resolve_setting` in
  `vocabulary/settings.py` — so a function-level import of wiki helpers from `ontology/pages.py` has
  one precedent, and the spec rule "`schema.py` stays free of wiki imports" is consistent with dev.
- `Document.source: confluence` is an entity-level attribute naming the origin system, not a
  per-document pointer; no reuse.
  [cross-lane: type=wiki_page, intent=FEAT-159 topic-authority-ontology spec — PageIndexToolkit.search_documents_scoped contract and whether a wiki-page pointer was considered]
- [citation-check: stale] packages/ai-parrot/src/parrot/knowledge/ontology/mixin.py:44 — `OntologyRAGMixin` not in cited range; found at lines [1, 10, 83]
