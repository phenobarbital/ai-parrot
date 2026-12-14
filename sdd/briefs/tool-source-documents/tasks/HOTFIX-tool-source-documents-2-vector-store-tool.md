# HOTFIX-tool-source-documents-2: VectorStoreSearchTool returns source_documents

**Feature**: tool-source-documents — source_documents from retrieval tools
**Spec**: `sdd/briefs/tool-source-documents.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: HOTFIX-tool-source-documents-1
**Assigned-to**: unassigned
**Discovered-from**: owner request 2026-12-14

---

## Context

`VectorStoreSearchTool` searches the same stores as the bot's own vector context, but it returns no sources. The bot
already knows how to turn a `SearchResult` into a `SourceDocument`; that code is in `AbstractBot` and does not use
`self`. This task moves it where both can call it.

## Scope

1. Move the body of `AbstractBot._extract_sources_documents` to
   `source_documents_from_results(search_results) -> list[SourceDocument]` in
   `packages/ai-parrot/src/parrot/tools/sources.py`, without changing what it does. Keep the method, as a call to the
   function.
2. In `VectorStoreSearchTool._execute`, add `"source_documents": [doc.to_dict() for doc in ...]` to the metadata of the
   successful result.
3. Add the test file below.

**NOT in scope**: the result the model gets from the tool; `MultiStoreSearchToolkit`; the error result.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/sources.py` | MODIFY | Shared `SearchResult` to `SourceDocument` conversion |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | The method calls the shared function |
| `packages/ai-parrot/src/parrot/tools/vectorstoresearch.py` | MODIFY | Sources in the metadata |
| `packages/ai-parrot/tests/unit/tools/test_vectorstoresearch_sources.py` | CREATE | Offline tests |

## Codebase Contract (Anti-Hallucination)

Verified on `origin/dev` at `b1f7a1ea38`, except `parrot/tools/sources.py`, which task 1 creates.

### Existing Signatures to Use

- `AbstractBot._extract_sources_documents(self, search_results: List[Any]) -> List[SourceDocument]`
  (`bots/abstract.py:4415-4473`). Its only caller is `:4788`. It skips results without metadata and drops repeats by
  `filename#chunk_index`.
- `VectorStoreSearchTool._execute` builds the successful `ToolResult` at `tools/vectorstoresearch.py:247`, from
  `search_results` (a list of `SearchResult`).
- `SearchResult` is in `parrot.models.stores`; `SourceDocument` in `parrot.models.responses`.

### Does NOT Exist

- There is no test for `VectorStoreSearchTool` today.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/sources.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/abstract.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/vectorstoresearch.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/tools/test_vectorstoresearch_sources.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._extract_sources_documents",
    "sym:packages/ai-parrot/src/parrot/tools/vectorstoresearch.py#VectorStoreSearchTool._execute",
    "sym:packages/ai-parrot/src/parrot/models/responses.py#SourceDocument"
  ]
}
```

## Implementation Notes

- Keep the method on `AbstractBot`: a subclass may override it.
- `SourceDocument.metadata` is the whole metadata of the chunk, as it is today for the vector context.

## Acceptance Criteria

- [ ] **AC-1**: A successful search returns one source per distinct chunk, with file name, page (when the chunk
      metadata has `page_number`) and score.
- [ ] **AC-2**: For the same results, the tool and `AbstractBot._extract_sources_documents` give equal sources, so
      `merge_source_documents` keeps one copy.
- [ ] **AC-3**: `result` and the existing metadata keys do not change.
- [ ] **AC-4**: No results gives an empty list; an error result has no `source_documents` key.
- [ ] **AC-5**: `ruff check` passes on the changed files.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/unit/tools/test_vectorstoresearch_sources.py -q`

## Test Specification

Offline, with a fake store that returns fixed `SearchResult`s: one test per acceptance criterion, plus one that runs
the tool inside a bound turn and reads the sources from the collector.

## Agent Instructions

1. Work in this worktree only; verify every anchor above before editing.
2. `ruff check --fix` on the changed files; run the validation commands.
3. Commit only the listed files:
   `feat(tool-source-documents): HOTFIX-tool-source-documents-2 — sources from VectorStoreSearchTool`.

## Completion Note

Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 286s · Tokens: 2723925 in / 10845 out

Delivered the four listed files. `source_documents_from_results` moved verbatim into `parrot/tools/sources.py`; `AbstractBot._extract_sources_documents` delegates to it; `VectorStoreSearchTool` returns `source_documents` dicts in the metadata of the successful result. 6 new tests pass; tasks 1 suites still pass.

Notes: `sources.py` now imports `parrot.models.responses` (no import cycle; verified). The two F401 findings in `vectorstoresearch.py` exist on origin/dev. Review: zero correction commits.
