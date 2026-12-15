# HOTFIX-tool-source-documents-3: PageIndex returns source_documents with page and section

**Feature**: tool-source-documents — source_documents from retrieval tools
**Spec**: `sdd/briefs/tool-source-documents.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: HOTFIX-tool-source-documents-1
**Assigned-to**: unassigned
**Discovered-from**: owner request 2026-12-14

---

## Context

PageIndex knows the document, revision, page, paragraph and section of every segment it returns. The answer loses all
of it. This task attaches it as `source_documents`, without changing what the model or library callers get.

## Scope

1. Override `PageIndexToolkit._post_execute`. For the tools below, return
   `ToolResult(result=result, metadata={"source_documents": [...]})`; for any other tool, or when there are no
   sources, return `result` as it came.

   | Tool | Read from |
   |---|---|
   | `read_pages`, `read_segments` | `segments` in the returned `ReadResult` dict |
   | `agentic_retrieve` | `reads` in the returned `EvidenceBundle` dict (`LedgerEntry`: document, revision, sequence) |
   | `retrieve` | the nodes whose text is in the answer (see Implementation Notes) |

2. Build one source per document and page, or per document and section when the document has no pages:

   | `SourceDocument` | Value |
   |---|---|
   | `filename`, `source` | `DocumentRevision.source.name` |
   | `source_path`, `file_path` | `DocumentRevision.source.path` |
   | `source_type` | `"pageindex"` |
   | `page_number` | page of the segments; for a node, its `start_index` |
   | `parent_document_id` | `doc_id` |
   | `chunk_id` | `SegmentAddress.key` of the first segment (`doc@rev#seq`); for a node, `<tree>/<node_id>` |
   | `chunk_index` | sequence number of the first segment |
   | `metadata` | `tree_name`, `revision`, `section`, `label` (`SegmentAddress.label` of the first segment), `segments` (sequence numbers); for a node, `node_id`, `title`, `end_page` |

3. Document the sources of each tool in `wiki/knowledge/pageindex.md`, in one short section.
4. Add the test file below.

**NOT in scope**: `search`, `search_documents_scoped`, `outline`, `list_documents` and `get_tree` (they return no
document text); the result shape of any tool; `BookstoreToolkit`; citation checks.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` | MODIFY | `_post_execute` and the node record of `retrieve` |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/source_documents.py` | CREATE | Segments and nodes to `SourceDocument` dicts |
| `packages/ai-parrot/tests/knowledge/pageindex/test_source_documents.py` | CREATE | Offline tests |
| `wiki/knowledge/pageindex.md` | MODIFY | Which tools return sources |

## Codebase Contract (Anti-Hallucination)

Verified on `origin/dev` at `b1f7a1ea38`. Task 1 creates `packages/ai-parrot/src/parrot/tools/sources.py`, with the
contract (`SOURCE_DOCUMENTS_KEY`) and the per-turn collector that the tests read (`bind_tool_sources`,
`reset_tool_sources`).

### Verified Imports

```python
from parrot.knowledge.pageindex.segments import DocumentRevision, SegmentAddress, SourceInfo
from parrot.knowledge.pageindex.toolkit import PageIndexToolkit
from parrot.models.responses import SourceDocument
from parrot.tools.abstract import ToolResult
```

### Existing Signatures to Use

- `AbstractToolkit._post_execute(self, tool_name: str, result: Any, /, **kwargs) -> Any` (`tools/toolkit.py:528`).
  It runs only for calls made as a tool. `tool_name` carries the prefix `pageindex_` (`PageIndexToolkit.tool_prefix`,
  `toolkit.py:277`); `kwargs` are the tool arguments, such as `tree_name`.
- `SegmentAddress`: `doc_id`, `revision`, `seq`, `page`, `ordinal`, `section`, properties `label` and `key`
  (`segments.py:71`). A dumped `ReadResult` has `tree_name`, `doc_id`, `revision` and
  `segments[].address` / `segments[].seq`; `label` and `key` are properties, so they are **not** in the dump.
- `SegmentStore.load_revision(tree_name, doc_id, revision) -> Optional[DocumentRevision]`, with a cache
  (`segment_store.py:87`). It reads a file: call it with `asyncio.to_thread`, as the rest of the toolkit does.
- `SourceInfo`: `name`, `kind`, `path`, `sha256`, `pages` (`segments.py:49`).
- `LedgerEntry`: `doc_id`, `revision`, `seq`, `ranges`, `chars` (`read_ledger.py:25`).
- `PageIndexToolkit.retrieve(tree_name, query, top_k=5) -> str` (`toolkit.py:1891`); `_bound_text(parts)` (`:576`) drops
  whole sections from the end. Node keys: `node_id`, `title`, `start_index`, `end_index`, `doc_id`, `revision`.

### Does NOT Exist

- `ReadResult` has no `source` field. Do not add one: the model would see it, with a server path in it.
- Trees made before the segment store have nodes without `doc_id` and `revision`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/pageindex/source_documents.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/pageindex/test_source_documents.py", "action": "CREATE"},
    {"path": "wiki/knowledge/pageindex.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/toolkit.py#AbstractToolkit._post_execute",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.retrieve",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit._bound_text",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py#SegmentStore.load_revision",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py#SegmentAddress",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py#SourceInfo",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/read_ledger.py#LedgerEntry",
    "sym:packages/ai-parrot/src/parrot/models/responses.py#SourceDocument"
  ]
}
```

## Implementation Notes

- `retrieve` returns a plain string, so `_post_execute` cannot tell which nodes it used. `retrieve` leaves them in a
  module `ContextVar`, and `_post_execute` reads and clears it in the same task. Do not run the search again, and do not
  keep the nodes on `self`: one toolkit serves many requests at once.
- A section that `max_result_chars` dropped was not read, so it gives no source.
- A revision that no longer exists, or a node without `doc_id`, still gives a source: use the node title or the
  `doc_id` as the file name.
- Attaching sources must never break a read: on an unexpected error, log a warning and return the plain result.
- The inner read tools of `agentic_retrieve` are closures (`toolkit.py:1369`), so `_post_execute` does not run for
  them and nothing is counted twice.

## Acceptance Criteria

- [ ] **AC-1**: `read_pages` of two pages with several segments gives two sources, each with file name, page, `doc_id`
      and the label of its first segment.
- [ ] **AC-2**: `read_segments` on a document without pages gives one source per section, with `page_number` `None`.
- [ ] **AC-3**: `agentic_retrieve` gives the sources of what its loop read, not of its candidates.
- [ ] **AC-4**: `retrieve` gives one source per section in the returned text, and none for the dropped ones. Two
      concurrent calls do not mix.
- [ ] **AC-5**: Called as a library, the four methods return what they return today. Called as a tool, the model gets
      the same value as today.
- [ ] **AC-6**: A legacy tree and a missing revision give sources without page or path, and no error.
- [ ] **AC-7**: `search`, `outline` and `list_documents` give no sources.
- [ ] **AC-8**: `ruff check` passes on the changed files, and `test_read_tools.py` passes unchanged.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/knowledge/pageindex/test_source_documents.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/knowledge/pageindex/test_read_tools.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/knowledge/pageindex/test_agentic_retrieval.py -q`

## Test Specification

Offline. Reuse the fixtures of `test_read_tools.py` (two pages, stub adapter) and call the tools through a
`ToolManager` with the toolkit registered, inside a bound turn: one test per acceptance criterion.

## Agent Instructions

1. Work in this worktree only; verify every anchor above before editing.
2. `ruff check --fix` on the changed files; run the validation commands.
3. Commit only the listed files:
   `feat(tool-source-documents): HOTFIX-tool-source-documents-3 — sources with page and section from PageIndex`.

## Completion Note

Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 2 (attempt 1 salvaged, attempt 2 delivered) · Duration: 673s · Tokens: 6391537 in / 26988 out

Route: the first dispatch went to the native sonnet seat, which could not run any command (auto mode refused the hook-rewritten Bash calls) and changed nothing. `coder_suspend_model` could not record it: its record only accepts `TASK-<n>` ids (filed in the ledger). After `coder_merge` released the reservation (`empty_delivery`), the re-plan assigned kimi-k3.

Delivered: `pageindex/source_documents.py`, `PageIndexToolkit._post_execute` + `retrieve` bookkeeping, and `test_source_documents.py`. Attempt 2 left an undeclared debug script (`probe_task3.py`, untracked); the engine flagged `fidelity_violation`, and on the owner's instruction it was deleted and `coder_merge` re-run. The declared `wiki/knowledge/pageindex.md` section was not delivered by the coder; the orchestrating worker wrote it (owner's instruction).

Validation on the merged tree: new tests 7, `test_read_tools` 10, plus the suites of tasks 1 and 2, all pass; ruff clean.

Review (independent code-reviewer, neutral brief) found two IMPORTANT defects in the delivery, both fixed in the `fix(...) HOTFIX-tool-source-documents-3 review fixes` commit with regression tests: (1) bounded `retrieve` re-parsed the text to count kept sections, so a `## ` heading inside a kept body attached a source for a dropped section; it now uses the shared `_whole_parts_kept` rule; (2) the per-call node ContextVar was not cleared at the start of `retrieve`, so a library call could leak nodes into a later empty tool call. Coder feedback for these (kimi-k3, attempt 293a47cf…) was NOT recorded: the execution was already closed. Ledger issue:29ff4d4186de (1) is fixed by that commit and can be closed after the merge.
