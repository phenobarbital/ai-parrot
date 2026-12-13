---
id: F013
query_id: Q026
type: wiki_page
intent: "Orient: topic authority ontology (FEAT-159) — node-to-document convention."
executed_at: 2026-12-10T12:49:57Z
duration_ms: 0
parent_id: null
depth: 1
---

# F013 — A graph-node → external-document convention already ships: the Document entity plus a tool_call post-action into PageIndex

## Summary

The default `knowledge.ontology.yaml` layer (FEAT-159 trilogy, TASK-1084) declares `Document` (`key_field: document_id`, `title`, `doc_type`, ...) and `Concept` entities, the `covers_topic` edge (`doc_covers_concept`) and the `authoritative_doc_for_topic` traversal pattern. That pattern returns graph rows carrying `pageindex_tree_id` and then fetches the actual content with `post_action: tool_call` → `PageIndexToolkit.search_documents_scoped`. So "a graph row that points at content living in another knowledge plane, resolved after the traversal" is an existing, declarative mechanism. FEAT-1008 M5 (`page` field hydrated from a wiki plane) is a second convention for the same idea with a different target plane.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/defaults/knowledge.ontology.yaml`
  lines: 53-70
  symbol: `entities.Document`
  wiki_page_id: file:sdd/tasks/completed/TASK-1084-yaml-knowledge-layer.md (score 0.80, query "Document Concept covers_topic authoritative document entity")
  excerpt: |
    Document:
      collection: documents
      source: confluence
      key_field: document_id
      properties:
        - document_id: {type: string, required: true, unique: true}
        - title: ...
        - doc_type: {type: string, enum: [policy, ...]}

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/defaults/knowledge.ontology.yaml`
  lines: 145-148
  symbol: `relations.covers_topic`
  excerpt: |
    covers_topic:
      edge_collection: doc_covers_concept

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/defaults/knowledge.ontology.yaml`
  lines: 192-248
  symbol: `traversal_patterns.authoritative_doc_for_topic`
  excerpt: |
    description: Route topical queries through curated authority edges into PageIndex.
    post_action: tool_call
    tool_call:
      toolkit: PageIndexToolkit
      method: search_documents_scoped
      credential_mode: service_account
      parameters:
        tree_names: "{{ graph.rows | map_attr('pageindex_tree_id') | json }}"
      result_binding: pageindex_hits

- path: `packages/ai-parrot/tests/knowledge/test_knowledge_yaml.py`
  lines: -
  wiki_page_id: file:packages/ai-parrot/tests/knowledge/test_knowledge_yaml.py (score 1.00)
  excerpt: |
    Tests for the knowledge.ontology.yaml YAML layer (TASK-1084).

- path: `sdd/proposals/FEAT-concept-document-authority-brainstorm.md`
  lines: -
  wiki_page_id: file:sdd/proposals/FEAT-concept-document-authority-brainstorm.md (score 0.64)
  excerpt: |
    FEAT-concept-document-authority — Brainstorm

## Notes

- Merged from lanes: FW-004.
- Reuse candidate for M5: instead of a store-level `PlanePageResolver` that rewrites documents on read, a wiki-kind plane can be reached with the existing `post_action: tool_call` block (a wiki toolkit method, page ids mapped from `graph.rows`), which already has credential mode, result binding and an empty-result rule. Whether that fits depends on the requirement that *documents* read outside a traversal pattern (policies, seed nodes) also get hydrated — the tool_call path only runs after a pattern.
- If the store-level resolver stays, the field name should follow the existing row convention (`pageindex_tree_id` names its target plane); a bare `page` does not say which plane kind it addresses.
- [cross-lane: type=read, intent=read the mixin code that executes post_action tool_call (mixin.py) and the TraversalPattern.tool_call model to confirm a wiki toolkit can be the target without code changes]
