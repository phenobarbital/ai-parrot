# TASK-6443: One node for each attachment checksum, and one tree for each PDF

**Feature**: FEAT-1022 — GraphIndex: source-dated versions, queryable attributes, working vectors and entity crossing
**Spec**: `sdd/specs/graphindex-attributes-temporal-crossing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6442
**Assigned-to**: unassigned

---

## Context

Two attachments are the same if and only if their checksum is the same (decision of the owner). Today `LoaderExtractor`
names the nodes and the PageIndex tree after the path of the file, so the same PDF in ten emails would be ten documents.
Implements the attachments of spec §3 Module 9 (AC12 and AC13).

---

## Scope

**Ladder**: R7 · reuses `LoaderExtractor` (`knowledge/graphindex/extractors/loader.py:142`) and `GraphIndexBuilder._loader_for` (`knowledge/graphindex/builder.py:659`) · part of the 210 LOC of Module 9

- `LoaderExtractor.extract(loader, source, *, source_uri=None)`.
- `EmailExtractor.__init__(loader_extractor=None, *, max_attachment_bytes=25 MB)`, attachment nodes, edges with the names of
  the file, and the sections of the PDFs.

**NOT in scope**: opening other formats or attached messages; extracting the text of a PDF that has no headings into `body`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/loader.py` | MODIFY | `source_uri` argument of `extract` |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/email_message.py` | MODIFY | attachments |
| `packages/ai-parrot/tests/knowledge/graphindex/test_email_extractor.py` | MODIFY | attachments, hostile names, limits |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `dev` @ `4bf2afef54`. Use these imports, names and signatures verbatim. Anything not
> listed here must be checked with `grep` or `read` before use. Lines in files that an earlier task of this feature also
> edits may have moved: search the quoted text, not the number.

### Verified Imports
```python
import asyncio
import tempfile
from collections.abc import Iterator
from pathlib import Path
from parrot.knowledge.graphindex.extractors.loader import LoaderExtractor, _make_node_id          # loader.py:142, :118
from parrot.knowledge.graphindex.builder import GraphIndexBuilder    # INSIDE _read_pdf: the builder imports this package
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/loader.py
def _make_node_id(source_uri: str, suffix: str) -> str: ...                                    # :118
async def extract(self, loader: object, source: str) -> tuple[list, list]: ...                 # :177
#   root node of a PDF: _make_node_id(source_uri, "__root__"); without headings: "__flat_doc__"
#   returns ([], []) when the loader fails; the tree takes the name of the root node
# packages/ai-parrot/src/parrot/knowledge/graphindex/builder.py
@staticmethod
def _loader_for(uri: str) -> object | None: ...                                                # :659 — None without a loader
```

### Does NOT Exist
- ~~a nested `GraphIndexBuilder` instance~~ — `_loader_for` is static.
- ~~`EmailMessage.iter_attachments` for this task~~ — it returns nothing for a `multipart/alternative`, where some clients
  put the files.
- ~~the file name as an attribute of the attachment~~ — it belongs to the edge with each email.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/loader.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/email_message.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_email_extractor.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/loader.py#LoaderExtractor.extract",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/loader.py#_make_node_id",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/builder.py#GraphIndexBuilder._loader_for"
  ]
}
```

---

## Implementation Notes

- **The extractor decides the id of the attachment**, not `LoaderExtractor`: that one uses another id when the PDF has no
  headings, and the same bytes would get two ids depending on whether the PDF could be read.
- **The type of a PDF comes from its first bytes.** A sender can call it `octet-stream`; the content of the node must not
  change with each sender. A file that says it is a PDF and is not is never opened.
- **The name of the sender never reaches the disk.** The temporary file is named after the checksum, in a directory that is
  removed at the end.
- `source_uri="sha256:<hex>"` keeps the temporary path out of the graph.
- The lock: two emails with the same PDF extracted at the same time would delete and create the same tree.
- A read that fails is not remembered, so a later email can try again.
- An attached message is written with `compat32`, which keeps its headers as they came.

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block to its declared path nearly verbatim, then complete
> every `# FILL IN:` marker. Never change a signature, class name or file path the blueprint fixes.

### Steps (in order)
1. `loader.py` — *why*: without `source_uri` the ids depend on the temporary directory.
2. Walk the parts, then the constructor and `_attach`, then `_file` and `_read_pdf`.
3. Call `_attach` at the end of `extract`, and write the tests.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/loader.py` (MODIFY)
```python
# occurrences: 1 — REPLACE the signature of `extract` (:177) with:
    async def extract(
        self, loader: object, source: str, *, source_uri: Optional[str] = None
    ) -> tuple[list[UniversalNode], list[UniversalEdge]]:
# in its docstring: source = "What the loader reads (file path, URL, etc.)."; add
#   source_uri: Names the nodes and the tree. Defaults to ``source``.
# occurrences: 1 — BEFORE `        from parrot.loaders.ebook import ebook_sections` (:205) insert:
        uri = source_uri or source
# and pass `uri` instead of `source` to _extract_ebook, _extract_hierarchical and _extract_flat (one call each).
# `loader._load(source)` and the log lines keep `source`.
```
**Why**: the default keeps every caller as it is.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/email_message.py` (MODIFY) — the parts of a message
```python
# occurrences: 1 — BEFORE `class EmailExtractor:` insert:
def _attachment_parts(msg: EmailMessage) -> Iterator[tuple[bytes, str, str]]:
    """``(content, media type, file name)`` of every attached file, at any depth.

    ``iter_attachments`` misses files inside ``multipart/alternative``, where some clients put them. Attached messages
    are files: they are not opened. Images that belong to the HTML are ignored.
    """
    pending = [msg]
    while pending:
        part = pending.pop(0)
        try:
            if part.get_content_type() == "message/rfc822":
                yield part.get_payload(0).as_bytes(policy=policy.compat32), "message/rfc822", _file_name(part)
            elif part.is_multipart():
                pending[:0] = part.get_payload()
            elif part.is_attachment() or (
                part.get_content_maintype() not in ("image", "multipart")
                and (part.get_filename() or part.get_content_maintype() != "text")
            ):
                media_type = _clean(part.get_content_type())[:100]
                yield part.get_payload(decode=True) or b"", media_type, _file_name(part)
        except Exception as exc:  # noqa: BLE001 — the message is untrusted
            logger.warning("Unreadable attachment skipped: %s", exc)


def _file_name(part: EmailMessage) -> str:
    """Name given by the sender. It is data for an edge, never a path."""
    return _clean(part.get_filename() or "").strip()[:255]
```
**Why**: the list is a stack, so a message nested many times cannot exhaust the recursion limit. The `try` covers one part:
the others are still read.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/email_message.py` (MODIFY) — constructor and edges
```python
# REPLACE the docstring of the class and add the constructor:
class EmailExtractor:
    """Map one MIME message to graph nodes and edges. The input is untrusted.

    Args:
        loader_extractor: Reads the PDFs. Without it every attachment becomes a single node and no PDF is opened.
        max_attachment_bytes: A larger PDF keeps its node and is not opened.
    """

    def __init__(
        self, loader_extractor: Optional[LoaderExtractor] = None, *, max_attachment_bytes: int = 25 * 1024 * 1024
    ) -> None:
        self._loader_extractor = loader_extractor
        self._max_attachment_bytes = max_attachment_bytes
        self._lock = asyncio.Lock()
        # shortcut: PDFs already read are remembered per instance; persist the list when repeated reads cost too much
        self._read: dict[str, tuple[list[UniversalNode], list[UniversalEdge]]] = {}

# occurrences: 1 — REPLACE the `        return nodes, edges` of `extract` with:
        file_nodes, file_edges = await self._attach(msg, email)
        return nodes + file_nodes, edges + file_edges

# AFTER `extract` insert:
    async def _attach(self, msg: EmailMessage, email: UniversalNode) -> tuple[list[UniversalNode], list[UniversalEdge]]:
        """Nodes of the attached files and their edges from the email, one per checksum."""
        nodes: list[UniversalNode] = []
        edges: list[UniversalEdge] = []
        names: dict[str, list[str]] = {}
        for data, media_type, name in _attachment_parts(msg):
            uri = f"sha256:{hashlib.sha256(data).hexdigest()}"
            node_id = _make_node_id(uri, "__root__")
            if node_id not in names:
                names[node_id] = []
                async with self._lock:  # two emails with the same PDF: one tree, read once
                    file_nodes, file_edges = await self._file(data, media_type, uri, node_id)
                nodes += file_nodes
                edges += file_edges
            if name and name not in names[node_id]:
                names[node_id].append(name)
        for node_id, file_names in names.items():
            edges.append(
                UniversalEdge(
                    source_id=email.node_id,
                    target_id=node_id,
                    kind=EdgeKind.CONTAINS,
                    source_date=email.source_date,
                    domain_tags={"file_names": file_names} if file_names else {},
                )
            )
        if names:
            email.domain_tags["attachments"] = list(names)
        return nodes, edges
```
**Why**: the same file with two names in one email is one edge with both names.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/extractors/email_message.py` (MODIFY) — the file
```python
    async def _file(
        self, data: bytes, media_type: str, uri: str, node_id: str
    ) -> tuple[list[UniversalNode], list[UniversalEdge]]:
        """The attachment node and, for a PDF, its sections. The type of a PDF comes from its content."""
        is_pdf = data.startswith(b"%PDF-")
        media_type = "application/pdf" if is_pdf else media_type
        node = UniversalNode(
            node_id=node_id,
            kind=NodeKind.DOCUMENT,
            title=f"{media_type} {uri[7:19]}",
            source_uri=uri,
            domain_tags={"entity_type": "attachment", "sha256": uri[7:], "media_type": media_type, "size": len(data)},
        )
        if not is_pdf or self._loader_extractor is None:
            return [node], []
        if len(data) > self._max_attachment_bytes:
            logger.warning("Attachment %s not opened: %d bytes", uri[:19], len(data))
            return [node], []
        if node_id not in self._read:
            nodes, edges = await self._read_pdf(data, uri)
            if not nodes:
                return [node], []
            self._read[node_id] = nodes, edges
        nodes, edges = self._read[node_id]
        node.summary = nodes[0].summary
        node.domain_tags.update(nodes[0].domain_tags)
        return [node, *(n.model_copy(deep=True) for n in nodes[1:])], [e.model_copy(deep=True) for e in edges]

    async def _read_pdf(self, data: bytes, uri: str) -> tuple[list[UniversalNode], list[UniversalEdge]]:
        """Run the PDF through the loader extractor; empty when it cannot be read."""
        from parrot.knowledge.graphindex.builder import GraphIndexBuilder  # the builder imports this package

        try:
            with tempfile.TemporaryDirectory(prefix="graphindex-") as folder:
                path = Path(folder) / f"{uri[7:]}.pdf"
                await asyncio.to_thread(path.write_bytes, data)
                loader = GraphIndexBuilder._loader_for(str(path))
                if loader is None:
                    return [], []
                return await self._loader_extractor.extract(loader, str(path), source_uri=uri)
        except Exception as exc:  # noqa: BLE001 — the file is untrusted; its node stays
            logger.warning("Attachment %s could not be read: %s", uri[:19], exc)
            return [], []
```
**Why**: the copies protect what is remembered: the embedder writes `embedding_ref` on the nodes it receives.

### FILL IN checklist
- [ ] Docstring of `extract`: attachments, and that a PDF that fails keeps its node
- [ ] test bodies below

---

## Acceptance Criteria

- [ ] The same bytes give the same node id in any email, with any name and declared type, read or not; one changed byte gives
      another id
- [ ] A PDF is read once for each extractor, also with two emails at the same time, and its sections point to one tree
- [ ] `../../x.pdf` appears only in `file_names`; the loader receives a path named after the checksum, and the file is gone
      afterwards
- [ ] Over the limit, broken, without a loader or without `loader_extractor`: the node stays and nothing raises
- [ ] Attached messages are nodes that are not opened; images of the HTML are ignored; a file inside
      `multipart/alternative` is found
- [ ] `LoaderExtractor.extract` without `source_uri` gives the same ids as before
- [ ] `ruff check` is clean on the files of this task, and no file outside the table above changes
- [ ] No public symbol, file or dependency beyond the ones this task declares

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_email_extractor.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_loader_precedence.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_builder_loader_sources.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/graphindex/test_email_extractor.py — PDFs with fitz (pytest.importorskip("fitz")); PageIndexToolkit with the simulated adapter of
# sdd/state/FEAT-1022/spec-probes/mime_probe.py, or a LoaderExtractor double that records its calls
async def test_same_file_two_names_is_one_attachment(tmp_path): ...    # asyncio.gather of two emails, one read
async def test_edited_file_is_another_attachment(): ...
async def test_file_name_never_reaches_disk(tmp_path): ...
async def test_size_limit(): ...
async def test_unreadable_pdf_keeps_its_node(): ...                    # b"%PDF-broken"; _loader_for returning None
async def test_declared_type_does_not_change_the_node(): ...
async def test_attached_message_and_inline_image(): ...
async def test_file_inside_alternative(): ...
async def test_media_type_is_clean(): ...                              # NUL inside Content-Type
```
Add one seed with attachments to `test_random_mutations_never_raise`.

---

## Agent Instructions

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug graphindex-attributes-temporal-crossing --feature-id FEAT-1022`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/graphindex-attributes-temporal-crossing.json`
4. **Verify the Codebase Contract** before writing code; if something changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that file
6. **Implement** — start from the blueprint blocks, complete every `# FILL IN:` marker
7. **Verify** the acceptance criteria — run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src` inside the worktree
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6443 graphindex-attributes-temporal-crossing verified`; never move the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6443
- Feature: graphindex-attributes-temporal-crossing
- Implementation SHA: 0bc70fbc1861500c5a516f19586f3706aa4a086b
- Closed at (UTC): 2026-12-14T22:03:54+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 332.64s · Tokens: 138280 in / 27063 out |
