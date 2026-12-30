"""Derived GraphIndex/PageIndex rebuild (FEAT-481, spec Module 13, D3).

Mirrors the ``LLMWikiToolkit`` construction pattern already used by
``agents/fireflies_wiki.py`` (``_build_wiki_toolkit``/
``_build_pageindex_toolkit``) — a **new**, independent wiring for this
subsystem's own wiki plane (never a shared instance with that agent,
G11). **Derived only (D3/R1):** this plane is rebuilt from the vault
every ingest; it is never the content authority (the Obsidian vault
pages are) and never the dedup gate (``MeetingRegistry`` is, spec
Module 2) — a missing/stale GraphIndex must never block ingest or cause
a re-download.

**Storage location.** No new ``conf.py`` key is needed: this plane's
storage lives at ``<vault>/.wiki_kb/graph`` — a hidden directory
alongside the vault (like ``.obsidian/``), never inside ``Wiki/`` (which
holds only Claude-managed *content* pages, spec §4) and never confused
with Obsidian-visible material.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Literal, cast

from parrot.clients.factory import LLMFactory
from parrot.knowledge.graphindex.factory import build_graph_memory_toolkit
from parrot.knowledge.pageindex.llm_adapter import PageIndexLLMAdapter
from parrot.knowledge.pageindex.toolkit import PageIndexToolkit
from parrot.knowledge.wiki.models import WikiConfig
from parrot.knowledge.wiki.store import BaseWikiStore
from parrot.knowledge.wiki.toolkit import LLMWikiToolkit
from parrot.knowledge.wiki.vault_scan import scan_vault

from . import conf

logger = logging.getLogger(__name__)

#: This subsystem's own wiki plane name — distinct from
#: ``agents/fireflies_wiki.py``'s ``wiki_name`` (no shared instance, G11).
WIKI_KB_GRAPH_WIKI_NAME = "fireflies_wiki_kb"

#: Retrieval-plane backends this subsystem accepts (mirrors
#: ``WikiConfig.storage_backend``).
_ALLOWED_GRAPH_BACKENDS = frozenset({"sqlite", "memory", "arangodb"})


def _graph_backend() -> Literal["sqlite", "memory", "arangodb"]:
    """Resolve :data:`conf.WIKI_KB_GRAPH_BACKEND`, validated.

    Returns the configured backend (``sqlite`` / ``memory`` / ``arangodb``);
    an unknown value falls back to ``sqlite`` with a warning so a typo never
    crashes the (non-fatal, D3) derived-plane rebuild.
    """
    backend = (conf.WIKI_KB_GRAPH_BACKEND or "sqlite").strip().lower()
    if backend not in _ALLOWED_GRAPH_BACKENDS:
        logger.warning(
            "Unknown WIKI_KB_GRAPH_BACKEND %r; falling back to 'sqlite' (allowed: %s).",
            conf.WIKI_KB_GRAPH_BACKEND,
            sorted(_ALLOWED_GRAPH_BACKENDS),
        )
        return "sqlite"
    return cast(Literal["sqlite", "memory", "arangodb"], backend)


def _build_arango_wiki_store(wiki_name: str) -> Any:
    """Build a server-hosted :class:`ArangoDBWikiStore` for the retrieval plane.

    Connection credentials come from ``<WIKI_KB_ARANGO_CREDENTIALS_PREFIX>_*``
    env vars (default ``ARANGODB_*``) resolved via ``resolve_arango_params``;
    the database name from :data:`conf.WIKI_KB_ARANGO_DATABASE` (fallback
    ``wiki_<wiki_name>``). The constructor is synchronous and opens NO
    connection — the store connects lazily on first use, so a misconfigured
    server never breaks agent construction, only the (non-fatal) rebuild.

    Args:
        wiki_name: The wiki plane name (database/view naming).

    Returns:
        An unconnected :class:`ArangoDBWikiStore`.
    """
    from parrot.knowledge.wiki.arango_store import ArangoDBWikiStore
    from parrot.knowledge.wiki.project import WikiProjectConfig, resolve_arango_params

    project_config = WikiProjectConfig(
        wiki_name=wiki_name,
        backend="arangodb",
        arango_database=conf.WIKI_KB_ARANGO_DATABASE or None,
        arango_credentials_env=conf.WIKI_KB_ARANGO_CREDENTIALS_PREFIX,
        arango_text_analyzer=conf.WIKI_KB_ARANGO_TEXT_ANALYZER,
    )
    arango_params = resolve_arango_params(project_config)
    return ArangoDBWikiStore(
        arango_params,
        database=arango_params["database"],
        wiki_name=wiki_name,
        text_analyzer=conf.WIKI_KB_ARANGO_TEXT_ANALYZER,
    )


def graph_storage_dir(vault_path: str | Path) -> Path:
    """Directory backing this subsystem's own GraphIndex/PageIndex plane.

    Args:
        vault_path: The Obsidian vault root.

    Returns:
        ``<vault_path>/.wiki_kb/graph`` — see the module docstring.
    """
    return Path(vault_path) / ".wiki_kb" / "graph"


def _build_pageindex_toolkit(storage: Path) -> PageIndexToolkit | None:
    """Build the PageIndex authoring plane (mirrors ``agents/fireflies_wiki.py``).

    Args:
        storage: This subsystem's wiki storage root.

    Returns:
        A :class:`PageIndexToolkit`, or ``None`` when construction fails
        (retrieval-only degradation — never blocks ingest).
    """
    try:
        _, model_id = LLMFactory.parse_llm_string(conf.WIKI_KB_LLM_CHEAP)
        adapter = PageIndexLLMAdapter(LLMFactory.create(conf.WIKI_KB_LLM_CHEAP), model=model_id)
        pageindex_dir = storage / "pageindex"
        pageindex_dir.mkdir(parents=True, exist_ok=True)
        return PageIndexToolkit(adapter, storage_dir=pageindex_dir)
    except Exception:  # noqa: BLE001 — authoring plane is optional
        logger.warning("PageIndexToolkit unavailable; wiki pages will be written to the retrieval plane only.")
        return None


async def build_wiki_kb_graph_toolkit(
    vault_path: str | Path,
    *,
    wiki_name: str = WIKI_KB_GRAPH_WIKI_NAME,
) -> LLMWikiToolkit:
    """Construct this subsystem's own :class:`LLMWikiToolkit`.

    Args:
        vault_path: The Obsidian vault root.
        wiki_name: The wiki plane name (default
            :data:`WIKI_KB_GRAPH_WIKI_NAME`).

    Returns:
        The wired :class:`LLMWikiToolkit`.
    """
    storage = graph_storage_dir(vault_path)
    storage.mkdir(parents=True, exist_ok=True)

    pageindex_toolkit = _build_pageindex_toolkit(storage)
    graph_toolkit = await build_graph_memory_toolkit(storage / "graphindex", tenant_id=wiki_name, agent_id=wiki_name)

    # Retrieval-plane backend (Amendment A6): "sqlite" (default) keeps the local
    # <vault>/.wiki_kb/graph/wiki.db; "arangodb" moves the pages + FTS retrieval
    # plane to a server-hosted ArangoDB (built here so WIKI_KB_ARANGO_* — custom
    # database / credentials prefix — are honoured, then injected). "memory" is
    # built by LLMWikiToolkit from `storage_backend`. The PageIndex + GraphIndex
    # planes stay local regardless.
    backend = _graph_backend()
    store = _build_arango_wiki_store(wiki_name) if backend == "arangodb" else None

    wiki_config = WikiConfig(wiki_name=wiki_name, storage_dir=storage, sync_graph=True, storage_backend=backend)
    return LLMWikiToolkit(pageindex_toolkit, graph_toolkit, None, wiki_config, agent_id=wiki_name, store=store)


async def close_wiki_kb_graph_toolkit(toolkit: Any) -> None:
    """Release persistence and store handles held by a graph toolkit.

    Safe to call on real :class:`LLMWikiToolkit` instances as well as test
    doubles; any cleanup error is logged rather than masking the caller's
    outcome.
    """
    if toolkit is None:
        return
    store = getattr(toolkit, "_store", None)
    close_store = getattr(store, "close", None)
    if callable(close_store):
        try:
            res = close_store()
            if asyncio.iscoroutine(res):
                await res
        except Exception:  # noqa: BLE001
            logger.debug("Ignoring error closing wiki store", exc_info=True)

    gi = getattr(toolkit, "_gi", None)
    publisher = getattr(gi, "_publisher", None)
    persistence = getattr(publisher, "_persistence", None)
    close_persistence = getattr(persistence, "close", None)
    if callable(close_persistence):
        try:
            res = close_persistence()
            if asyncio.iscoroutine(res):
                await res
        except Exception:  # noqa: BLE001
            logger.debug("Ignoring error closing graph persistence", exc_info=True)

    close_tk = getattr(toolkit, "_close", None)
    if callable(close_tk):
        try:
            res = close_tk()
            if asyncio.iscoroutine(res):
                await res
        except Exception:  # noqa: BLE001
            logger.debug("Ignoring error closing wiki toolkit", exc_info=True)


async def rebuild_graph_index(
    toolkit: LLMWikiToolkit,
    *,
    vault_path: str | Path,
    wiki_name: str = WIKI_KB_GRAPH_WIKI_NAME,
) -> dict[str, Any]:
    """Rebuild the derived plane from the vault (D3 — after every ingest).

    Args:
        toolkit: The :class:`LLMWikiToolkit` from
            :func:`build_wiki_kb_graph_toolkit`.
        vault_path: The Obsidian vault root.
        wiki_name: The wiki plane name.

    Returns:
        The ``ingest_obsidian_vault`` report dict (augmented with
        ``retrieval_store`` counts when a :class:`BaseWikiStore` is wired).
        A failure here is never fatal to the ingest that triggered it — the
        derived plane being stale must never block ingest or a fetch decision
        (D3/R1); callers should catch and log, not abort the operation.
    """
    # Contract rule #1 (spec references, obsidian-wiki-operating-contract.md
    # line 36): "Never access Private/. Do not read, list, search, index,
    # summarize, move, modify, or traverse it." The loader's own defaults
    # only exclude .obsidian/.trash/.git — Private/ must be excluded here
    # explicitly, or every derived-plane rebuild would silently index it.
    # Ensure the PageIndex tree exists before incremental ingest on a fresh vault.
    pi = getattr(toolkit, "_pi", None)
    if isinstance(pi, PageIndexToolkit):
        try:
            await pi.get_tree(wiki_name)
        except (KeyError, FileNotFoundError, ValueError):
            await pi.create_tree(wiki_name, doc_name=Path(vault_path).name)

    report = await toolkit.ingest_obsidian_vault(
        wiki_name, str(vault_path), incremental=True, extra_skip_patterns=["Private"]
    )

    # Sync the vault into the WikiStore retrieval plane (SQLite / memory /
    # ArangoDB). `ingest_obsidian_vault` populates PageIndex + GraphIndex,
    # whereas `LLMWikiToolkit.search()` queries `toolkit._store` when present.
    store = getattr(toolkit, "_store", None)
    if isinstance(store, BaseWikiStore):
        scan, stats = await asyncio.to_thread(
            scan_vault,
            Path(vault_path),
            extra_exclude_dirs=("Private", ".wiki_kb"),
        )
        records = [fs.record for fs in scan.files] + list(scan.dir_records)
        edges = list(scan.import_edges) + list(scan.dir_edges)
        if records:
            await store.upsert_pages(records)
        if edges:
            await store.add_edges(edges)
        if isinstance(report, dict):
            report["retrieval_store"] = {
                "notes": stats.notes,
                "tags": stats.tags,
                "pages_upserted": len(records),
                "edges_added": len(edges),
            }
    return report
