---
kind: brief
slug: tool-source-documents
key: tool-source-documents
base_branch: dev
source:
  type: text
  ref: "Owner request 2026-12-14: retrieval tools must return source_documents"
  url: null
jira_issue_key: null
ledger_issue: null
ledger_issues: []
claim_actor: null
created: '2026-12-14'
---

# Brief: source_documents from retrieval tools

## Problem

Owner request, 2026-12-14 (translated): to bring `source_documents`, it should be a retrieval, a vector search that
already brings `source_documents`, or we should define that a GraphIndex or a PageIndex also returns
`source_documents` with place, page, etc. as metadata of the retrieval.

Today `AIMessage.source_documents` is filled only when the bot searches its vector store **before** the model runs.
An agent whose model calls a retrieval tool (PageIndex, GraphIndex, `VectorStoreSearchTool`) answers with an empty
list, so the UI cannot show where the answer came from. The only way to get sources is to search on every message,
whether or not the question needs it. A downstream agent did exactly that and has just removed it: it filled the
prompt of every turn with passages nobody had asked for.

Streamed answers are worse: `ask_stream` never fills `source_documents`, not even from the vector store.

## Root cause

1. **One producer.** Only `AbstractBot` builds `SourceDocument`s, from its own pre-model vector search
   (`packages/ai-parrot/src/parrot/bots/abstract.py:4415`, called at `:4788`). No tool does.
2. **Tool metadata is dropped.** A tool can already attach `ToolResult.metadata`, but `ToolManager.execute_tool`
   keeps only `result.result` (`packages/ai-parrot/src/parrot/tools/manager.py:2449`), and so does the client
   (`packages/ai-parrot/src/parrot/clients/base.py:1910-1920`). `ToolCall` has no field for it.
3. **Streaming never assembles sources.** `ask` copies them into the response
   (`packages/ai-parrot/src/parrot/bots/base.py:1979-1996`) and so does `conversation` (`:839-846`).
   `ask_stream` (`:2384`) calls `_build_vector_context` with `return_sources` and then ignores the sources it gets.

## Research findings

Run on `dev`, offline, with a throwaway toolkit:

| # | Check | Result |
|---|---|---|
| 1 | Toolkit returns `ToolResult(result, metadata={"source_documents": [...]})` from `_post_execute`; a result hook on the `ToolManager` reads it | The hook gets the metadata; the model still gets the plain `dict` |
| 2 | The same toolkit method called directly, as a library | Plain `dict`, unchanged |
| 3 | Two turns at once (1 and 3 parallel calls), each with its own list in a `ContextVar` | 1 and 3 sources: no mixing |
| 4 | `execute_tool(..., return_tool_result=True)` | Hook runs there too |
| 5 | `ToolManager.clone()` | The clone has **0** hooks (documented at `manager.py:3060`) |
| 6 | Secrets guardrail on the metadata, with a DSN or an AWS key inside a source | Redacted when the source is a `dict`; **not** redacted when it is a `SourceDocument` object |

What they mean:

- **1-3**: `AbstractToolkit._post_execute` (`packages/ai-parrot/src/parrot/tools/toolkit.py:528`, called at `:206`)
  is the place to attach sources. PageIndex is also used as a library (the bookstore calls `read_pages` and
  `read_segments` directly), and those callers see no change.
- **5**: the collector cannot be a registered hook, because per-session clones lose it. It must be a direct call next
  to `_run_result_hooks` (`manager.py:2464` and `:2877`).
- **6**: the contract must be dicts (`SourceDocument.to_dict()`).

**PageIndex already knows the place.** `read_pages` and `read_segments` return a `ReadResult` whose segments carry a
`SegmentAddress`: document, revision, sequence, page, paragraph and section, with a label such as `p. 12 ¶3`
(`packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:71`). The file name and path are in
`DocumentRevision.source` (`segments.py:49`), which `SegmentStore.load_revision` caches (`segment_store.py:87`).

**Consumers are ready, except one.** The HTTP handler already sends `source_documents` as `sources`, as dicts or
objects (`packages/ai-parrot-server/src/parrot/handlers/agent.py:3789` streamed, `:4035` not streamed), and
`memory/persistence.py:74` stores them. The orchestrator replaces its own sources with those of its agents
(`bots/flows/agents/orchestrator.py:280`). That lost nothing while tools had no sources; now it must merge them.

**Prior art.** No spec or proposal covers sources from tools. `validate_citations`
(`knowledge/pageindex/citations.py`) answers another question: which passages the answer *cites*.

## Assumptions

No question was needed; the owner approved the design in conversation and research settled the rest.

- **Base is `dev`**: this adds behavior. It is not a hotfix for a release.
- **Contract**: a retrieval tool returns `ToolResult.metadata["source_documents"]`, a list of
  `SourceDocument.to_dict()` dicts.
- **Meaning**: `source_documents` is what the model **read**, not what it cited. A tool that returns only titles or
  summaries (`search`, `outline`, `list_documents`) adds none.
- **Granularity**: one source per document and page, or per document and section when the document has no pages. A
  30-segment read of two pages is two sources.
- **Merge order**: vector store first, then tools in the order their results arrive, without duplicates.
- **`return_sources=False`** removes the tool sources too.
- **Failed calls add nothing**, because the collection point is only reached on success.
- **The model sees no difference**: results, prompts and tool schemas stay the same.

### Out of scope

- **GraphIndex**: see the handoff below.
- `BookstoreToolkit` and `MultiStoreSearchToolkit`: the same contract fits them, in a later change.
- Bots with their own `ask` (`bots/data.py:2032`, `bots/database/agent.py:591`, `bots/voice.py:824`), and `invoke()`.
- `AgentTool` outside the orchestrator: the sources of a sub-agent stay in its own message.
- Plain `@tool` functions and remote executors. The first do not reach the collection point. The second skip
  `_post_execute` (`tools/executors/runner.py:120`).

Two defects found on the way, not fixed here:

- `_create_sources_list` (`packages/ai-parrot/src/parrot/outputs/formats/base.py:205`) overwrites its own argument
  with `sources = []`, so it always returns an empty list.
- `_build_prompt` writes every key of the retrieval metadata into the prompt (`bots/abstract.py:2209-2214`). The vector
  `source_documents` therefore reach the model a second time, as a Python `repr` inside `<metadata>`.

## Fix plan

- HOTFIX-tool-source-documents-1 — the contract, the per-turn collector, and `ask` / `ask_stream` / `conversation`
  returning vector-store and tool sources together. The orchestrator merges instead of replacing.
- HOTFIX-tool-source-documents-2 — `VectorStoreSearchTool` returns sources.
- HOTFIX-tool-source-documents-3 — PageIndex `read_pages`, `read_segments`, `retrieve` and `agentic_retrieve` return
  sources with file, page, section and segment.

Task 1 goes first. Tasks 2 and 3 are independent of each other.

## Handoff for FEAT-1022 (GraphIndex)

`GraphIndexToolkit` should follow this contract, but it cannot do it well yet: `HybridCandidate`
(`packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py:145`) has neither the source URI nor the
source date. FEAT-1022 adds the source date and the body, and changes the same toolkit methods. Text to add to its
spec:

> **Sources.** `GraphIndexToolkit` overrides `_post_execute` and returns `ToolResult.metadata["source_documents"]`
> (contract in `parrot/tools/sources.py`) for `graph_hybrid_retrieve`, `search_hybrid`, `search_with_expansion` and
> the new entity-crossing method. One source per returned node:
>
> | `SourceDocument` | From |
> |---|---|
> | `source`, `url` | `UniversalNode.source_uri` (`url` only when it is `http(s)`) |
> | `filename` | file name in the URI, or the node title |
> | `source_type` | `"graphindex"` |
> | `chunk_id` | `<concept_id>@<version_id>` |
> | `score` | fused score |
> | `metadata` | `source_date`, `concept_id`, `version_id`, `kind`, `title` |
>
> `HybridCandidate` gains `source_uri` and `source_date`. When a node links to a PageIndex tree (`LoaderExtractor`),
> `parent_document_id` carries its `doc_id` and `page_number` its first page, so the UI can open the PDF at that page.
> The entity crossing lists every match: it must return one source per message, not one per relation.

FEAT-1022 does not block this brief, and this brief does not block FEAT-1022. Only `parrot/tools/sources.py` is
shared; whichever lands first creates it.

## Validation commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/tools/test_tool_sources.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/bots/test_tool_source_documents.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/tools/test_vectorstoresearch_sources.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/knowledge/pageindex/test_source_documents.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/knowledge/pageindex/test_read_tools.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/bots/test_ask_stream_data_fill.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/test_orchestrator_agent.py -q`
