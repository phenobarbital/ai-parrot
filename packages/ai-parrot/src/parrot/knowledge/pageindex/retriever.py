"""PageIndex tree-search retriever for RAG."""
from __future__ import annotations
from typing import Optional, Sequence
import json
import logging
from .llm_adapter import PageIndexLLMAdapter
from .llm_walk import LLMWalkSettings, llm_tree_walk
from .schemas import TreeSearchResult
from .utils import find_node_by_id, get_nodes


class PageIndexRetriever:
    """Tree-search retriever using an LLM to navigate a PageIndex tree.

    Given a query, the retriever asks an LLM to reason over the tree
    structure and identify which nodes are most likely to contain
    relevant information.
    """

    def __init__(
        self,
        tree: dict | list,
        adapter: PageIndexLLMAdapter,
        expert_knowledge: Optional[str] = None,
        model: Optional[str] = None,
        walk_settings: Optional[LLMWalkSettings] = None,
    ) -> None:
        if isinstance(tree, dict):
            self.tree_data = tree
            self.structure = tree.get("structure", [])
        else:
            self.tree_data = {"structure": tree}
            self.structure = tree
        self.adapter = adapter
        if model and getattr(self.adapter, "model", None) != model:
            self.adapter.model = model
        self.expert_knowledge = expert_knowledge
        self.walk_settings = walk_settings
        self.logger = logging.getLogger("parrot.knowledge.pageindex.retriever")

    async def search(self, query: str, seeds: Optional[Sequence[str]] = None) -> TreeSearchResult:
        """Run the bounded walk with this retriever's adapter, knowledge and settings."""
        return await llm_tree_walk(
            self.structure,
            query,
            self.adapter,
            seeds=seeds if seeds is not None else (),
            settings=self.walk_settings,
            expert_knowledge=self.expert_knowledge,
        )

    async def retrieve(
        self,
        query: str,
        pdf_pages: Optional[list[tuple[str, int]]] = None,
    ) -> str:
        """Search tree and return concatenated text of matching nodes.

        If nodes have 'text' fields, those are used directly.
        If pdf_pages is provided, text is extracted from page ranges.
        Otherwise returns node titles and summaries.
        """
        search_result = await self.search(query)

        if not search_result.node_list:
            self.logger.info("No relevant nodes found for query: %s", query[:100])
            return ""

        context_parts: list[str] = []
        for node_id in search_result.node_list:
            node = find_node_by_id(self.structure, node_id)
            if not node:
                continue

            if node.get("text"):
                context_parts.append(
                    f"## {node.get('title', 'Section')}\n{node['text']}"
                )
            elif pdf_pages and node.get("start_index") and node.get("end_index"):
                text = ""
                for page_idx in range(node["start_index"] - 1, node["end_index"]):
                    if 0 <= page_idx < len(pdf_pages):
                        text += pdf_pages[page_idx][0]
                if text:
                    context_parts.append(
                        f"## {node.get('title', 'Section')}\n{text}"
                    )
            else:
                summary = node.get("summary") or node.get("prefix_summary") or ""
                context_parts.append(
                    f"## {node.get('title', 'Section')}\n{summary}"
                )

        return "\n\n".join(context_parts)

    def get_tree_context(self, include_summaries: bool = True) -> str:
        """Return the tree structure as formatted context for system prompts.

        Args:
            include_summaries: If True, include node summaries in the context.

        Returns:
            Formatted string representation of the tree.
        """
        if include_summaries:
            nodes = get_nodes(self.structure)
            lines: list[str] = []
            for node in nodes:
                title = node.get("title", "")
                node_id = node.get("node_id", "")
                summary = node.get("summary", "")
                pages = ""
                if node.get("start_index") and node.get("end_index"):
                    pages = f" (pages {node['start_index']}-{node['end_index']})"
                line = f"[{node_id}] {title}{pages}"
                if summary:
                    line += f"\n    Summary: {summary}"
                lines.append(line)
            return "\n".join(lines)
        else:
            return json.dumps(self.structure, indent=2, ensure_ascii=False)

    def get_tree_json(self) -> dict:
        """Return the full tree data as a dictionary."""
        return self.tree_data

    @classmethod
    def from_json(
        cls,
        json_data: dict | str,
        adapter: PageIndexLLMAdapter,
        expert_knowledge: Optional[str] = None,
        model: Optional[str] = None,
    ) -> PageIndexRetriever:
        """Create a retriever from a JSON file path or dict."""
        if isinstance(json_data, str):
            with open(json_data, "r", encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = json_data
        return cls(tree=data, adapter=adapter, expert_knowledge=expert_knowledge, model=model)
