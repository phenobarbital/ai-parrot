"""PageIndex: Vectorless, reasoning-based RAG with hierarchical tree indexing.

Builds a semantic tree structure from PDF/Markdown documents and uses
LLM reasoning for agentic, context-aware retrieval.
"""
from .schemas import (
    PageIndexNode,
    TreeSearchResult,
    TocItem,
)
from .builder import build_page_index
from .md_builder import md_to_tree
from .retriever import PageIndexRetriever
from .llm_adapter import PageIndexLLMAdapter
from .store import JSONTreeStore
from .content_store import NodeContentStore
from .pdf_to_markdown import extract_markdown_per_page
from .tree_ops import splice_subtree, delete_node, reindex_node_ids
from .hybrid_search import HybridPageIndexSearch
from .llm_walk import LLMWalkSettings, llm_tree_walk
from .ingest import TwoStepIngester, IngestedMarkdown
from .toolkit import PageIndexToolkit, PageIndexWriteDenied
from .loader import PageIndexLoader
from .generation import GenerationInfo, StaleGenerationError
from .locks import TreeLockTimeout
from .segments import DocumentRevision, ReadResult, Segment, SegmentAddress
from .segment_store import SegmentStore
from .layout import LayoutProfile, NoTextLayerError, PDFStructureError, UnreadablePDFError, analyze_layout
from .layout_structure import StructureReport
from .read_ledger import ReadLedger
from .citations import Citation, validate_citations
from .agentic import EvidenceBundle
from .optimizer import OptimizeReport, OptimizerSettings

__all__ = [
    "build_page_index",
    "md_to_tree",
    "PageIndexRetriever",
    "PageIndexLLMAdapter",
    "PageIndexNode",
    "TreeSearchResult",
    "TocItem",
    "JSONTreeStore",
    "NodeContentStore",
    "extract_markdown_per_page",
    "splice_subtree",
    "delete_node",
    "reindex_node_ids",
    "HybridPageIndexSearch",
    "LLMWalkSettings",
    "llm_tree_walk",
    "TwoStepIngester",
    "IngestedMarkdown",
    "PageIndexToolkit",
    "PageIndexWriteDenied",
    "PageIndexLoader",
    "GenerationInfo",
    "StaleGenerationError",
    "TreeLockTimeout",
    "Segment",
    "DocumentRevision",
    "SegmentAddress",
    "ReadResult",
    "SegmentStore",
    "LayoutProfile",
    "NoTextLayerError",
    "PDFStructureError",
    "StructureReport",
    "UnreadablePDFError",
    "analyze_layout",
    "ReadLedger",
    "Citation",
    "validate_citations",
    "EvidenceBundle",
    "OptimizerSettings",
    "OptimizeReport",
]
