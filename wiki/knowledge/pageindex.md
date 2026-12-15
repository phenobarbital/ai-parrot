---
title: "PageIndex — Tree Based RAG for Document Retrieval"
summary: Build document trees and retrieve sections with deterministic hybrid search or an explicitly enabled bounded LLM walk.
---

# PageIndex — Tree-Based RAG for Document Retrieval

PageIndex builds a **hierarchical semantic tree** from PDF and Markdown documents, then retrieves relevant sections with
BM25, optional vector signals, and an explicitly enabled bounded LLM walk. A vector database is not required.

> [!TIP]
> PageIndex works with **any LLM provider** supported by ai-parrot: OpenAI, Google Gemini, Claude, Groq, and more.

---

## Table of Contents

- [Quick Start](#quick-start)
- [Core Concepts](#core-concepts)
- [LLM Adapter](#llm-adapter)
- [Building Trees from PDFs](#building-trees-from-pdfs)
- [Building Trees from Markdown](#building-trees-from-markdown)
- [Tree Search Retriever](#tree-search-retriever)
  - [Bounded LLM walk](#bounded-llm-walk)
- [Source Documents from PageIndex Tools](#source-documents-from-pageindex-tools)
- [Integration with Agents](#integration-with-agents)
- [Configuration Options](#configuration-options)
- [Generation Publication](pageindex-generation-publication.md)
- [Layout Structure Builder](pageindex-layout-structure.md)
- [Local MCP Toolkit](pageindex-local-mcp.md)
- [Segment Store](pageindex-segment-store.md)
- [Agentic Retrieval and Citations](pageindex-agentic-retrieval.md)
- [Tree Optimizer](pageindex-tree-optimizer.md)
- [API Reference](#api-reference)

---

## Quick Start

```python
import asyncio
from parrot.clients.google.client import GoogleGenAIClient
from parrot.knowledge.pageindex import (
    PageIndexLLMAdapter,
    PageIndexRetriever,
    build_page_index,
)

async def main():
    # 1. Create an LLM client (any provider works)
    client = GoogleGenAIClient()
    adapter = PageIndexLLMAdapter(client, model="gemini-3-flash-preview")

    # 2. Build a tree from a PDF
    tree = await build_page_index("report.pdf", adapter)

    # 3. Search the tree
    retriever = PageIndexRetriever(tree, adapter)
    context = await retriever.retrieve("What are the key findings?")
    print(context)

asyncio.run(main())
```

---

## Core Concepts

### How It Works

```
┌──────────┐     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│   PDF    │────▶│  Layout      │────▶│  Structure   │────▶│  LLM         │
│ document │     │  analysis    │     │  selection   │     │  fallback    │
└──────────┘     └──────────────┘     └──────────────┘     └──────────────┘
                       │                     │                     │
                       ▼                     ▼                     ▼
                bookmarks &        bookmarks / layout /      (if no
                font stats         hybrid candidates        structure)
```

1. **Document Parsing** — Extract text from each page using PyMuPDF or PyPDF2.
2. **Layout Analysis** — Measure body text, rank heading sizes, find running headers/footers, read bookmarks, collect standalone bold lines.
3. **Structure Selection** — Score bookmarks and layout candidates; choose the best (or fall back to LLM or one node per page).
4. **Tree Construction** — Build the hierarchical tree with `start_index`/`end_index` page ranges.
5. **Summarization** — Each node gets an LLM-generated summary for retrieval guidance (only when an adapter is configured).
6. **Retrieval** — Hybrid toolkit searches use BM25 and any enabled vector signal by default. An explicitly enabled LLM
   walk selects nodes through a compact outline or a bounded guided descent.

### Tree Structure

The output is a JSON tree where each node represents a document section:

```json
{
  "doc_name": "report.pdf",
  "doc_description": "Annual financial report for fiscal year 2024...",
  "structure": [
    {
      "title": "Introduction",
      "node_id": "0000",
      "start_index": 1,
      "end_index": 3,
      "summary": "Overview of the company's performance...",
      "nodes": [
        {
          "title": "Executive Summary",
          "node_id": "0001",
          "start_index": 1,
          "end_index": 2,
          "summary": "Key highlights and metrics..."
        }
      ]
    }
  ]
}
```

---

## LLM Adapter

`PageIndexLLMAdapter` wraps any ai-parrot `AbstractClient`, providing PageIndex-specific methods with retry logic and structured output support.

### Creating an Adapter

```python
from parrot.knowledge.pageindex import PageIndexLLMAdapter

# With Google Gemini
from parrot.clients.google.client import GoogleGenAIClient
client = GoogleGenAIClient()
adapter = PageIndexLLMAdapter(client, model="gemini-3-flash-preview")

# With OpenAI
from parrot.clients.openai import OpenAIClient
client = OpenAIClient()
adapter = PageIndexLLMAdapter(client, model="gpt-4o")

# With Claude
from parrot.clients.claude import ClaudeClient
client = ClaudeClient()
adapter = PageIndexLLMAdapter(client, model="claude-sonnet-4-20250514")

# With Groq
from parrot.clients.groq import GroqClient
client = GroqClient()
adapter = PageIndexLLMAdapter(client, model="llama-3.3-70b-versatile")
```

### Constructor Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `client` | `AbstractClient` | *required* | Any ai-parrot LLM client |
| `model` | `str \| None` | Client default | Override the model used for all calls |
| `max_retries` | `int` | `3` | Number of retries on LLM failure |
| `retry_delay` | `float` | `1.0` | Base delay between retries (multiplied by attempt number) |

### Methods

#### `ask(prompt, structured_output=None, temperature=0.0, system_prompt=None)`
Send a prompt, return raw text. Optionally pass a Pydantic class for structured output.

#### `ask_structured(prompt, output_type, temperature=0.0, system_prompt=None)`
Send a prompt, return a validated Pydantic model instance. Tries native structured output first, falls back to JSON extraction.

#### `ask_json(prompt, temperature=0.0, system_prompt=None)`
Send a prompt, return a parsed `dict` or `list`.

#### `ask_with_finish_info(prompt, temperature=0.0, chat_history=None, system_prompt=None)`
Returns `(text, finish_reason)` where `finish_reason` is `"finished"` or `"max_output_reached"`. Used internally to detect when LLM output was truncated.

---

## Building Trees from PDFs

### Basic Usage

```python
from parrot.knowledge.pageindex import build_page_index, PageIndexLLMAdapter
from parrot.clients.google.client import GoogleGenAIClient

client = GoogleGenAIClient()
adapter = PageIndexLLMAdapter(client, model="gemini-3-flash-preview")

tree = await build_page_index("document.pdf", adapter)
```

### With Options

```python
tree = await build_page_index(
    doc="document.pdf",
    adapter=adapter,
    options={
        "if_add_node_id": "yes",          # Assign unique IDs to nodes
        "if_add_node_summary": "yes",     # Generate summaries per node
        "if_add_doc_description": "yes",  # Generate document-level description
        "if_add_node_text": "no",         # Include raw page text in nodes
        "toc_check_page_num": 20,         # Pages to check for TOC
        "max_page_num_each_node": 10,     # Max pages before splitting
        "max_token_num_each_node": 20000, # Max tokens before splitting
    },
)
```

### Without a Model

When you don't have an LLM adapter, `build_page_index` uses the PDF's bookmarks and printed headings to build the tree deterministically:

```python
# No adapter: structure from bookmarks or layout (no LLM call)
tree = await build_page_index("document.pdf")
print(tree["structure_source"])  # "bookmarks", "layout", or "hybrid"
print(tree["structure_report"]["confidence"])  # chosen candidate's score
```

The `structure_mode` option controls which structure source to use:
- `"auto"` (default): try bookmarks, then layout, then LLM fallback
- `"layout"`: use only layout (no LLM structure call)
- `"llm"`: use only the LLM pipeline (requires an adapter)

### From BytesIO

```python
from io import BytesIO

with open("document.pdf", "rb") as f:
    pdf_bytes = BytesIO(f.read())

tree = await build_page_index(doc=pdf_bytes, adapter=adapter)
```

### Saving and Loading Trees

```python
import json

# Save
with open("tree.json", "w") as f:
    json.dump(tree, f, indent=2)

# Load
with open("tree.json") as f:
    tree = json.load(f)
```

---

## Building Trees from Markdown

For Markdown documents, use `md_to_tree` which parses headers into a hierarchical structure:

```python
from parrot.knowledge.pageindex import md_to_tree, PageIndexLLMAdapter
from parrot.clients.google.client import GoogleGenAIClient

client = GoogleGenAIClient()
adapter = PageIndexLLMAdapter(client, model="gemini-3-flash-preview")

md_text = open("README.md").read()
tree = await md_to_tree(
    md_text=md_text,
    adapter=adapter,
    doc_name="README.md",
    options={
        "if_add_node_id": "yes",
        "if_add_node_summary": "yes",
    },
)
```

The Markdown builder:
- Parses `#` through `######` headers into a nested tree
- Assigns each node its text content and token count
- Thins out nodes below a token threshold (default: 50)
- Generates summaries via the LLM adapter

---

## Tree Search Retriever

`PageIndexRetriever` performs a bounded LLM-guided tree search. Direct calls to its `search` and `retrieve` methods always
request that walk. Hybrid search, `PageIndexToolkit`, and `Bookstore` keep the walk off by default and use deterministic
signals unless a caller opts in.

### Bounded LLM walk

The walk has two modes. If the complete compact outline fits `full_outline_max_chars`, PageIndex sends the outline in one
LLM call. Otherwise it performs a guided descent: the first frontier contains deduplicated BM25 candidates followed by
vector candidates and then document roots, and each response selects answer nodes and chooses branches to expand. With
both search signals disabled, descent starts from the roots only.

Each outline or frontier contains only node ID, title, a clipped summary, and child count. Node body text is never shown
to the walk. PageIndex frames this rendered document content as untrusted document text before sending it to the model,
drops selected or expanded IDs that were not in the shown frontier, and returns only the selected IDs. `retrieve` loads
the corresponding bodies after the walk.

#### Public API

- [`LLMWalkSettings`](ref:parrot.knowledge.pageindex.llm_walk) — validates the character, frontier, selection, and call budgets.
- [`llm_tree_walk`](ref:parrot.knowledge.pageindex.llm_walk) — runs the compact shortcut or bounded guided descent.
- [`PageIndexRetriever`](ref:parrot.knowledge.pageindex.retriever) — exposes the direct retriever that always requests a walk.
- [`HybridPageIndexSearch`](ref:parrot.knowledge.pageindex.hybrid_search) — combines the opt-in walk with BM25 and vector signals.

The model returns a structured `WalkStep` for each call: `select` contains answer-node IDs and `expand` contains branches
whose children should be inspected next.

#### Configuration & parameters

| Setting | Default | Minimum | Effect |
|---|---:|---:|---|
| `max_steps` | `4` | `1` | Maximum LLM calls during guided descent. |
| `max_frontier_nodes` | `40` | `1` | Maximum nodes shown in one frontier. |
| `max_expand_per_step` | `4` | `1` | Maximum shown branches opened after one response. |
| `max_selected` | `12` | `1` | Maximum answer-node IDs returned by the walk. |
| `max_seed_nodes` | `8` | `0` | Maximum deduplicated BM25-then-vector candidates prepended to the first frontier. |
| `summary_chars` | `160` | `0` | Maximum summary characters rendered for each node. |
| `full_outline_max_chars` | `6000` | `0` | Maximum complete outline size for the one-call shortcut; `0` disables the shortcut. |

Guided descent stops when the model requests no expansion, the call budget is exhausted, or the selection budget is
full. An adapter or structured-output failure ends the walk without raising into hybrid search and preserves IDs selected
by earlier successful steps. A failed shortcut has no earlier step, so it returns an empty selection. Other enabled hybrid
signals can still produce results.

#### Usage examples

Configure a toolkit once, or override that setting for one search. `llm_walk_settings` accepts either an
`LLMWalkSettings` model or a dictionary; omitted dictionary keys keep their defaults.

```python
from parrot.clients.google.client import GoogleGenAIClient
from parrot.knowledge.pageindex import LLMWalkSettings, PageIndexLLMAdapter, PageIndexToolkit

adapter = PageIndexLLMAdapter(GoogleGenAIClient(), model="gemini-3-flash-preview")
walk_settings = LLMWalkSettings(max_steps=3, max_selected=6)
toolkit = PageIndexToolkit(
    adapter=adapter,
    storage_dir=".parrot/pageindex",
    lightweight_model="gemini-3-flash-preview",
    use_llm_walk=True,
    llm_walk_settings=walk_settings,
)

# None inherits the constructor setting, so this search includes the walk.
inherited_hits = await toolkit.search("report", "What changed this quarter?")

# An explicit bool wins over the constructor setting in either direction.
deterministic_hits = await toolkit.search("report", "revenue", use_llm_walk=False)
opt_in_hits = await toolkit.search("report", "risks", use_llm_walk=True)

dictionary_settings_toolkit = PageIndexToolkit(
    adapter=adapter,
    storage_dir=".parrot/other-pageindex",
    use_llm_walk=True,
    llm_walk_settings={"max_steps": 2, "full_outline_max_chars": 0},
)
```

Direct retrievers do not have a default-off switch: constructing one means that its searches use the walk.

```python
from parrot.knowledge.pageindex import PageIndexRetriever

retriever = PageIndexRetriever(tree, adapter, walk_settings=walk_settings)
result = await retriever.search("Which section defines retention?")
```

`Bookstore` also supports construction-time opt-in. Its regular per-book search inherits this setting.

```python
from parrot.knowledge.bookstore.config import resolve_locations
from parrot.knowledge.bookstore.library import Bookstore

store = Bookstore(
    resolve_locations(),
    adapter=adapter,
    lightweight_model="gemini-3-flash-preview",
    use_llm_walk=True,
)
book_hits = await store.search_book("operations-handbook", "retention policy")
```

#### Gotchas

- Configuring an LLM does not enable hybrid, toolkit, or Bookstore walks. The small-tree shortcut also applies only after
  a walk has been explicitly requested; it is not automatic opt-in.
- `PageIndexToolkit` and `Bookstore` use the `lightweight_model` adapter for walk calls when configured, and fall back to
  the main adapter otherwise. A direct `PageIndexRetriever` uses the adapter passed to it.
- BM25 and vector seeds are routing hints, not automatic results. A seeded node is returned only if the model selects it.
- Bookstore CLI/MCP configuration plumbing for a walk switch is deferred. In-process `Bookstore(use_llm_walk=True)` and
  per-call `LibraryPageIndexToolkit.search(use_llm_walk=True)` are the supported Bookstore entry points in this release.

#### Related

- [PageIndex Local MCP Toolkit](pageindex-local-mcp.md) — plain toolkit configuration and deterministic defaults.
- [Agentic Retrieval and Citations](pageindex-agentic-retrieval.md) — the reading stage that consumes first-stage candidates.

### Basic Retrieval

```python
from parrot.knowledge.pageindex import PageIndexRetriever

retriever = PageIndexRetriever(tree, adapter)

# Search: returns TreeSearchResult with thinking + node_list
result = await retriever.search("What OCR engine is used?")
print(result.thinking)    # LLM reasoning about which nodes match
print(result.node_list)   # ["0004", "0005"]

# Retrieve: returns concatenated text from matched nodes
context = await retriever.retrieve("What OCR engine is used?")
```

### With Expert Knowledge

Guide the search with domain expertise:

```python
retriever = PageIndexRetriever(
    tree=tree,
    adapter=adapter,
    expert_knowledge="OCR configuration is discussed in Section 3.2 AI Models",
)
context = await retriever.retrieve("What OCR options are available?")
```

### With PDF Pages (Full Text Extraction)

When you need the full page text from matched nodes, pass the original PDF pages:

```python
from parrot.knowledge.pageindex.utils import get_page_tokens

pdf_pages = get_page_tokens("document.pdf")
context = await retriever.retrieve(
    "What are the results?",
    pdf_pages=pdf_pages,
)
```

### Loading from Saved JSON

```python
retriever = PageIndexRetriever.from_json(
    "tree.json",
    adapter=adapter,
    expert_knowledge="Focus on methodology sections",
)
```

### Retrieval Priority

When extracting text from matched nodes, the retriever follows this priority:

1. **Node `text` field** — If the tree was built with `if_add_node_text: "yes"`
2. **PDF pages** — If `pdf_pages` argument is provided, extracts from `start_index` to `end_index`
3. **Node summary** — Falls back to the `summary` or `prefix_summary` field

---

## Source Documents from PageIndex Tools

When an agent's model calls a PageIndex tool, the answer's `AIMessage.source_documents` lists what the model **read**
(not what it cited), so a UI can show the file, page and section behind it. `PageIndexToolkit._post_execute` attaches
them to `ToolResult.metadata["source_documents"]` as `SourceDocument.to_dict()` dicts
(`source_type == "pageindex"`); the result the model sees is unchanged. The contract and the per-turn collector are in
`parrot/tools/sources.py`; the builders are in `parrot/knowledge/pageindex/source_documents.py`.

| Tool | Sources |
|---|---|
| `read_pages`, `read_segments` | One per document and page, or per document and section when the document has no pages. `metadata` has `label` (e.g. `p. 12 ¶3`), `section`, `segments`, `revision`, `tree_name`. |
| `agentic_retrieve` | Same granularity, built from what the loop **read** (its read ledger), never from its candidates. |
| `retrieve` | One per node whose text fit in the returned answer; a section dropped by the result bound gives none. |
| `search`, `search_documents_scoped`, `outline`, `list_documents`, `get_tree` | None: they return titles or summaries, not document text. |

`filename` and `file_path` come from the revision's `SourceInfo`; for a tree built before the segment store (no
`doc_id` / `revision` on its nodes) the title or `doc_id` stands in and there is no path. Calling the same methods as a
library (as the bookstore does) returns the plain result with no sources. Failures never break a read: an error while
building sources logs a warning and returns the plain result.

## Integration with Agents

### System Prompt Injection

The simplest integration: inject the tree structure into the bot's system prompt so the LLM has document awareness.

```python
retriever = PageIndexRetriever(tree, adapter)
tree_context = retriever.get_tree_context()

# Use with any bot's create_system_prompt
system_prompt = await bot.create_system_prompt(
    pageindex_context=tree_context,
    user_context="...",
)
```

### RAG-Augmented Conversations

Combine tree search with the conversational pipeline:

```python
from parrot.bots.base import BaseBot
from parrot.knowledge.pageindex import PageIndexLLMAdapter, PageIndexRetriever

class DocumentQABot(BaseBot):
    """Bot that answers questions using a PageIndex tree."""

    def __init__(self, tree_path: str, **kwargs):
        super().__init__(**kwargs)
        self._tree_path = tree_path
        self._retriever = None

    async def _get_retriever(self) -> PageIndexRetriever:
        if self._retriever is None:
            adapter = PageIndexLLMAdapter(self.llm_client, model=self.model)
            self._retriever = PageIndexRetriever.from_json(
                self._tree_path, adapter
            )
        return self._retriever

    async def conversation(self, question: str, **kwargs):
        retriever = await self._get_retriever()

        # Get relevant context via tree search
        context = await retriever.retrieve(question)

        # Get tree overview for system prompt
        tree_ctx = retriever.get_tree_context()

        # Build system prompt with both contexts
        system_prompt = await self.create_system_prompt(
            pageindex_context=tree_ctx,
            vector_context=context,
        )

        # Ask the LLM with the enriched context
        response = await self.ask(
            question=question,
            system_prompt=system_prompt,
        )
        return response
```

### Pre-Built Tree Workflow

For production, build the tree once and reuse it:

```python
import json

# === Indexing phase (run once per document) ===
async def index_document(pdf_path: str, output_path: str):
    client = GoogleGenAIClient()
    adapter = PageIndexLLMAdapter(client, model="gemini-3-flash-preview")
    tree = await build_page_index(
        doc=pdf_path,
        adapter=adapter,
        options={"if_add_node_summary": "yes", "if_add_doc_description": "yes"},
    )
    with open(output_path, "w") as f:
        json.dump(tree, f, indent=2)

# === Query phase (run per user question) ===
async def query_document(tree_path: str, question: str):
    client = GoogleGenAIClient()
    adapter = PageIndexLLMAdapter(client, model="gemini-3-flash-preview")
    retriever = PageIndexRetriever.from_json(tree_path, adapter)
    return await retriever.retrieve(question)
```

### Multi-Document Search

Search across multiple document trees:

```python
async def multi_doc_search(tree_paths: list[str], query: str, adapter):
    all_contexts = []
    for path in tree_paths:
        retriever = PageIndexRetriever.from_json(path, adapter)
        result = await retriever.search(query)
        if result.node_list:
            context = await retriever.retrieve(query)
            tree_data = retriever.get_tree_json()
            all_contexts.append({
                "doc_name": tree_data.get("doc_name", path),
                "context": context,
                "nodes": result.node_list,
            })
    return all_contexts
```

---

## Configuration Options

For copy-on-write publication, immutable body blobs, locking, generation
retention, and sweeping, see [PageIndex Generation Publication](pageindex-generation-publication.md).
For addressable segments below the node (page and paragraph reads, citations, injection flags,
`<tree>/segments/`), see [PageIndex Segment Store](pageindex-segment-store.md).

Options passed to `build_page_index` or `md_to_tree`:

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `model` | `str` | `"gpt-4o"` | Default LLM model (overridden by adapter's model) |
| `toc_check_page_num` | `int` | `20` | Number of pages to scan for TOC |
| `max_page_num_each_node` | `int` | `10` | Max pages per node before recursive splitting |
| `max_token_num_each_node` | `int` | `20000` | Max tokens per node before recursive splitting |
| `if_add_node_id` | `str` | `"yes"` | Assign `node_id` to each node (`"yes"` / `"no"`) |
| `if_add_node_summary` | `str` | `"yes"` | Generate LLM summaries per node |
| `if_add_doc_description` | `str` | `"no"` | Generate a document-level description |
| `if_add_node_text` | `str` | `"no"` | Include raw page text in each node |
| `structure_mode` | `str` | `"auto"` | PDF structure source: `"auto"` (bookmarks/layout, LLM fallback), `"layout"` (no LLM structure call), `"llm"` |
| `structure_min_confidence` | `float` | `0.6` | Confidence a bookmarks/layout candidate needs before the fallback |

Tree-optimizer options passed to `PageIndexToolkit` (see [PageIndex Tree Optimizer](pageindex-tree-optimizer.md)):

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `optimize_on_import` | `bool` | `True` | Run the optimizer inside `import_pdf`, `insert_markdown` and `insert_ebook`: contiguous leaves under `min_leaf_tokens` merge into a sibling, leaves over `target_leaf_tokens` split at printed headings, summaries are written by the optimizer. `False` keeps the pre-optimizer import output. |
| `optimizer_settings` | `OptimizerSettings \| dict \| None` | `None` (all defaults) | `target_leaf_tokens` (1500, provisional), `min_leaf_tokens` (200), `inline_summary_tokens` (120), `summary_max_words` (60), `max_key_items` (8), `routing_tokens_per_child` (48), `max_depth` (8), `llm_passes` (`True`). A dict is validated into `OptimizerSettings`; missing keys keep their defaults. |

---

## API Reference

### Public Imports

```python
from parrot.knowledge.pageindex import (
    build_page_index,       # PDF → tree pipeline
    md_to_tree,             # Markdown → tree pipeline
    PageIndexLLMAdapter,    # LLM adapter wrapper
    PageIndexRetriever,     # Tree search retriever
    LLMWalkSettings,        # Bounded-walk budgets
    llm_tree_walk,          # Bounded guided descent
    PageIndexNode,          # Pydantic model for tree nodes
    TreeSearchResult,       # Pydantic model for search results
    TocItem,                # Pydantic model for TOC entries
)
```

The tree optimizer (`OptimizerSettings`, `PageIndexToolkit.optimize`, `optimize_on_import`, the
`parrot pageindex optimize` CLI and the `optimizer_eval` harness) is documented in
[PageIndex Tree Optimizer](pageindex-tree-optimizer.md).

### `build_page_index(doc, adapter=None, options=None) → dict`

Build a PageIndex tree from a PDF.

| Param | Type | Description |
|-------|------|-------------|
| `doc` | `str \| BytesIO` | Path to PDF file or BytesIO stream |
| `adapter` | `PageIndexLLMAdapter \| None` | LLM adapter for all LLM calls; optional — without it structure is deterministic and summaries are skipped |
| `options` | `dict \| SimpleNamespace \| None` | Configuration overrides |

**Returns:** `dict` with keys `doc_name`, `structure`, `structure_source`, `structure_report`, `_segments`, and optionally `doc_description`. `structure_source` is `"bookmarks"`, `"layout"`, `"hybrid"`, `"llm"`, or `"pages"`. `structure_report` contains `candidates` (list of `CandidateScore`), `confidence` (chosen candidate's score), and other metadata.

### `md_to_tree(md_text, adapter, options=None, doc_name="document.md") → dict`

Build a PageIndex tree from Markdown text.

| Param | Type | Description |
|-------|------|-------------|
| `md_text` | `str` | Full Markdown document text |
| `adapter` | `PageIndexLLMAdapter` | LLM adapter |
| `options` | `dict \| SimpleNamespace \| None` | Configuration overrides |
| `doc_name` | `str` | Document identifier |

### `PageIndexRetriever(tree, adapter, expert_knowledge=None, model=None, walk_settings=None)`

| Method | Returns | Description |
|--------|---------|-------------|
| `search(query, seeds=None)` | `TreeSearchResult` | Bounded-walk reasoning + matched node IDs; optional seed IDs are shown first during descent |
| `retrieve(query, pdf_pages=None)` | `str` | Concatenated text from matched nodes |
| `get_tree_context(include_summaries=True)` | `str` | Formatted tree for system prompts |
| `get_tree_json()` | `dict` | Raw tree data |
| `from_json(path_or_dict, adapter, expert_knowledge=None)` | `PageIndexRetriever` | Class method constructor |

### `TreeSearchResult`

```python
class TreeSearchResult(BaseModel):
    thinking: str         # LLM's reasoning about relevant sections
    node_list: list[str]  # List of matched node_id values
```

### Utility Functions

```python
from parrot.knowledge.pageindex.utils import (
    get_page_tokens,        # Extract (text, token_count) per PDF page
    get_text_of_pages,      # Get text from a page range
    count_tokens,           # Count tokens in a string
    find_node_by_id,        # Find a node in the tree by node_id
    get_nodes,              # Flatten tree to list of nodes
    get_leaf_nodes,         # Get all leaf nodes
    write_node_id,          # Assign sequential IDs to tree nodes
    print_toc,              # Print tree as indented text
)
```
