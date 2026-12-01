"""Tests for mounting the repository glossary plane in the wiki."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.operations import GLOSSARY_OPERATIONS
from parrot.knowledge.wiki.glossary.service import GlossaryService
from parrot.knowledge.wiki.mcp_server import abuild_wiki_tools, close_bundle
from parrot.knowledge.wiki.operations import WikiPageInput, WikiQueryInput, op_query
from parrot.knowledge.wiki.project import WikiProjectConfig
from parrot.knowledge.wiki.store import BaseWikiStore, WikiPageRecord, create_wiki_store
from parrot.knowledge.wiki.transport import build_operation_descriptors


def _git_init(path: Path) -> None:
    """Make ``path`` a repository root."""
    subprocess.run(["git", "init", "-q", str(path)], check=True)


async def _repo_with_plane(tmp_path: Path) -> GlossaryService:
    """Create a repository-root glossary plane with one known term."""
    _git_init(tmp_path)
    service = GlossaryService.from_root(tmp_path)
    await service.add_term(GlossaryTerm(name="Fast Lane", definition="The quick SDD path."))
    return service


async def _seed_store(root: Path, config: WikiProjectConfig) -> BaseWikiStore:
    """Create a minimal local retrieval plane for wiki queries."""
    store = create_wiki_store(config.storage_path(root), wiki_name=config.wiki_name, backend=config.backend)
    await store.upsert_pages([WikiPageRecord(concept_id="page", title="Page", body="Body")])
    return store


@pytest.mark.asyncio
async def test_op_query_preamble(tmp_path: Path) -> None:
    """Only a matching glossary term prepends a definitions block to query output."""
    service = await _repo_with_plane(tmp_path)
    config = WikiProjectConfig(wiki_name="glossary-query")
    store = await _seed_store(tmp_path, config)

    plain = await op_query(store, WikiQueryInput(question="fast lane"))
    same = await op_query(store, WikiQueryInput(question="no glossary words"), glossary_dir=service.plane_dir)
    no_match_plain = await op_query(store, WikiQueryInput(question="no glossary words"))
    with_glossary = await op_query(store, WikiQueryInput(question="fast lane"), glossary_dir=service.plane_dir)

    assert same.text == no_match_plain.text
    assert with_glossary.text.startswith("<glossary>")
    assert "Fast Lane" in with_glossary.text
    assert "<glossary>" not in plain.text


@pytest.mark.asyncio
async def test_glossary_ops_mounted(tmp_path: Path) -> None:
    """A built glossary plane adds and invokes the five glossary descriptors."""
    no_plane_root = tmp_path / "no-plane"
    no_plane_root.mkdir()
    no_plane_config = WikiProjectConfig(wiki_name="no-plane")
    await _seed_store(no_plane_root, no_plane_config)
    no_plane_bundle = await abuild_wiki_tools(no_plane_root, no_plane_config, read_repair=False)

    plane_root = tmp_path / "plane"
    plane_root.mkdir()
    await _repo_with_plane(plane_root)
    plane_config = WikiProjectConfig(wiki_name="plane")
    await _seed_store(plane_root, plane_config)
    plane_bundle = await abuild_wiki_tools(plane_root, plane_config, read_repair=False)
    try:
        no_plane_names = {descriptor.name for descriptor in build_operation_descriptors(no_plane_bundle)}
        descriptors = {descriptor.name: descriptor for descriptor in build_operation_descriptors(plane_bundle)}

        assert not no_plane_names & set(GLOSSARY_OPERATIONS)
        assert set(GLOSSARY_OPERATIONS) <= set(descriptors)

        arguments = {
            "glossary_define": {"term": "Fast Lane"},
            "glossary_resolve": {"text": "Use the Fast Lane"},
            "glossary_list": {},
            "glossary_add": {"name": "Slow Lane", "definition": "The deliberate SDD path."},
            "glossary_gaps": {},
        }
        for name, values in arguments.items():
            result = await descriptors[name].invoke(descriptors[name].input_model(**values))
            assert not result.is_error
    finally:
        await close_bundle(no_plane_bundle)
        await close_bundle(plane_bundle)


@pytest.mark.asyncio
async def test_glossary_namespace_federated(tmp_path: Path) -> None:
    """A bare ``term:`` id routes to the glossary namespace through wiki reads."""
    await _repo_with_plane(tmp_path)
    config = WikiProjectConfig(wiki_name="glossary-namespace")
    await _seed_store(tmp_path, config)
    bundle = await abuild_wiki_tools(tmp_path, config, read_repair=False)
    try:
        descriptors = {descriptor.name: descriptor for descriptor in build_operation_descriptors(bundle)}
        page = await bundle.read_store.get_page("term:fast-lane")
        query = await descriptors["wiki_query"].invoke(WikiQueryInput(question="Fast Lane"))
        page_result = await descriptors["wiki_page"].invoke(WikiPageInput(page_id="term:fast-lane"))

        assert page is not None
        assert page["namespace"] == "glossary"
        assert "glossary::term:fast-lane" in query.text
        assert page_result.data["namespace"] == "glossary"
    finally:
        await close_bundle(bundle)
