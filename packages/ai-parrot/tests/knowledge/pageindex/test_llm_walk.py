"""Offline regression tests for bounded LLM-guided PageIndex descent."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from parrot.knowledge.pageindex.llm_walk import LLMWalkSettings, llm_tree_walk
from parrot.knowledge.pageindex.schemas import TreeSearchResult, WalkStep
from parrot.knowledge.pageindex.utils import structure_to_list


def make_tree(depth: int, branching: int) -> dict:
    """Build uniquely identified nodes with summaries and private text markers."""
    next_id = 0

    def build(level: int) -> dict:
        """Build one deterministic subtree in preorder."""
        nonlocal next_id
        node_id = f"node_{next_id:04d}"
        next_id += 1
        node = {
            "node_id": node_id,
            "title": f"Title {node_id}",
            "summary": f"Summary for {node_id}",
            "text": f"PRIVATE_BODY_{node_id}",
            "nodes": [],
        }
        if level < depth:
            node["nodes"] = [build(level + 1) for _ in range(branching)]
        return node

    return build(0)


class RecordingAdapter:
    """Record prompts and replay scripted WalkStep values or failures."""

    def __init__(self, responses: list[Any]) -> None:
        self.responses = iter(responses)
        self.prompts: list[str] = []

    async def ask_structured(
        self,
        prompt: str,
        output_type: type,
        temperature: float = 0.0,
        system_prompt: str | None = None,
    ) -> Any:
        """Capture the call and emit its scripted answer."""
        del temperature, system_prompt
        assert output_type is WalkStep
        self.prompts.append(prompt)
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


def shown_ids(prompt: str) -> list[str]:
    """Extract compact node records from a captured prompt."""
    return [line.split("]", 1)[0][1:] for line in prompt.splitlines() if line.startswith("[")]


@pytest.mark.asyncio
async def test_walk_small_tree_single_call() -> None:
    """A fitting outline uses one call, including at the exact boundary."""
    tree = make_tree(depth=0, branching=0)
    line = "[node_0000] Title node_0000 — Summary for node_0000 (0 children)"
    exact_adapter = RecordingAdapter([WalkStep(thinking="found", select=["node_0000", "node_0000", "foreign"])])

    result = await llm_tree_walk(
        tree,
        "query",
        exact_adapter,
        settings=LLMWalkSettings(full_outline_max_chars=len(line)),
    )

    assert result == TreeSearchResult(thinking="found", node_list=["node_0000"])
    assert len(exact_adapter.prompts) == 1
    assert "Compact outline:" in exact_adapter.prompts[0]

    for budget in (len(line) - 1, 0):
        descent_adapter = RecordingAdapter([WalkStep(thinking="stop", select=[], expand=[])])
        await llm_tree_walk(
            tree,
            "query",
            descent_adapter,
            settings=LLMWalkSettings(full_outline_max_chars=budget),
        )
        assert "Current frontier:" in descent_adapter.prompts[0]


@pytest.mark.asyncio
async def test_walk_large_tree_is_bounded() -> None:
    """A 1,106-node tree respects call and frontier caps."""
    tree = make_tree(depth=3, branching=10)
    del tree["nodes"][-1]["nodes"][-1]["nodes"][-5:]
    assert len(structure_to_list(tree)) == 1106

    root_children = [node["node_id"] for node in tree["nodes"]]
    first_grandchildren = [node["node_id"] for node in tree["nodes"][0]["nodes"]]
    adapter = RecordingAdapter(
        [
            WalkStep(thinking="root", expand=[tree["node_id"]]),
            WalkStep(thinking="children", expand=root_children),
            WalkStep(thinking="grandchildren", expand=first_grandchildren),
        ]
    )
    settings = LLMWalkSettings(
        max_steps=3,
        max_frontier_nodes=7,
        max_expand_per_step=2,
        full_outline_max_chars=1,
    )

    await llm_tree_walk(tree, "query", adapter, settings=settings)

    assert len(adapter.prompts) <= settings.max_steps
    assert len(adapter.prompts) == 3
    assert all(len(shown_ids(prompt)) <= settings.max_frontier_nodes for prompt in adapter.prompts)


@pytest.mark.asyncio
@pytest.mark.parametrize("outline_budget", [10_000, 0])
async def test_walk_never_sends_node_text(outline_budget: int) -> None:
    """Neither shortcut nor descent prompts expose body text."""
    tree = make_tree(depth=1, branching=2)
    adapter = RecordingAdapter([WalkStep(thinking="done", expand=[])])

    await llm_tree_walk(
        tree,
        "query",
        adapter,
        settings=LLMWalkSettings(full_outline_max_chars=outline_budget),
    )

    assert all("PRIVATE_BODY_" not in prompt for prompt in adapter.prompts)


@pytest.mark.asyncio
async def test_walk_drops_ids_outside_frontier() -> None:
    """Foreign select and expand ids are ignored at every step."""
    tree = make_tree(depth=1, branching=2)
    root_id = tree["node_id"]
    child_id = tree["nodes"][0]["node_id"]
    adapter = RecordingAdapter(
        [
            {"thinking": "root", "select": ["foreign", root_id, root_id], "expand": ["foreign", root_id]},
            WalkStep(thinking="child", select=["foreign", child_id], expand=[]),
        ]
    )

    result = await llm_tree_walk(
        tree,
        "query",
        adapter,
        settings=LLMWalkSettings(full_outline_max_chars=0),
    )

    assert result.node_list == [root_id, child_id]


@pytest.mark.asyncio
async def test_walk_seeds_in_first_frontier() -> None:
    """Valid unique seeds precede roots; unknown and disabled seeds are absent."""
    tree = make_tree(depth=2, branching=2)
    first_seed = tree["nodes"][0]["nodes"][0]["node_id"]
    second_seed = tree["nodes"][1]["node_id"]
    adapter = RecordingAdapter([WalkStep(thinking="stop", expand=[])])

    await llm_tree_walk(
        tree,
        "query",
        adapter,
        seeds=[first_seed, "unknown", first_seed, second_seed],
        settings=LLMWalkSettings(max_seed_nodes=2, full_outline_max_chars=0),
    )

    assert shown_ids(adapter.prompts[0])[:3] == [first_seed, second_seed, tree["node_id"]]
    assert adapter.prompts[0].count("[search hit]") == 2
    assert "unknown" not in adapter.prompts[0]

    zero_seed_adapter = RecordingAdapter([WalkStep(thinking="stop", expand=[])])
    await llm_tree_walk(
        tree,
        "query",
        zero_seed_adapter,
        seeds=[first_seed],
        settings=LLMWalkSettings(max_seed_nodes=0, full_outline_max_chars=0),
    )
    assert shown_ids(zero_seed_adapter.prompts[0]) == [tree["node_id"]]


@pytest.mark.asyncio
async def test_walk_expand_cap_and_stop_conditions() -> None:
    """Expansion, selection, and empty-expansion stop conditions are enforced."""
    tree = make_tree(depth=2, branching=3)
    root_id = tree["node_id"]
    child_ids = [node["node_id"] for node in tree["nodes"]]
    first_grandchildren = [node["node_id"] for node in tree["nodes"][0]["nodes"]]
    adapter = RecordingAdapter(
        [
            WalkStep(thinking="root", expand=[root_id]),
            WalkStep(thinking="cap", expand=child_ids),
            WalkStep(thinking="stop", expand=[]),
        ]
    )

    await llm_tree_walk(
        tree,
        "query",
        adapter,
        settings=LLMWalkSettings(max_expand_per_step=1, full_outline_max_chars=0),
    )

    assert shown_ids(adapter.prompts[2]) == first_grandchildren

    selected_adapter = RecordingAdapter([WalkStep(thinking="enough", select=[root_id], expand=[root_id])])
    selected = await llm_tree_walk(
        tree,
        "query",
        selected_adapter,
        settings=LLMWalkSettings(max_selected=1, full_outline_max_chars=0),
    )
    assert selected.node_list == [root_id]
    assert len(selected_adapter.prompts) == 1

    empty_adapter = RecordingAdapter([WalkStep(thinking="empty", expand=[])])
    await llm_tree_walk(tree, "query", empty_adapter, settings=LLMWalkSettings(full_outline_max_chars=0))
    assert len(empty_adapter.prompts) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [RuntimeError("offline"), {"select": [], "expand": []}])
async def test_walk_step_failure_returns_partial(failure: Any, caplog: pytest.LogCaptureFixture) -> None:
    """Raised and malformed second steps retain first-step selections."""
    tree = make_tree(depth=1, branching=2)
    root_id = tree["node_id"]
    adapter = RecordingAdapter([WalkStep(thinking="partial", select=[root_id], expand=[root_id]), failure])

    result = await llm_tree_walk(
        tree,
        "query",
        adapter,
        settings=LLMWalkSettings(full_outline_max_chars=0),
    )

    assert result.node_list == [root_id]
    assert "returning prior selections" in caplog.text


@pytest.mark.asyncio
async def test_walk_frames_document_text() -> None:
    """Every outline and frontier is framed as document data."""
    for budget in (10_000, 0):
        adapter = RecordingAdapter([WalkStep(thinking="done", expand=[])])
        await llm_tree_walk(
            make_tree(depth=0, branching=0),
            "query",
            adapter,
            settings=LLMWalkSettings(full_outline_max_chars=budget),
        )
        assert '<document_text source="document">' in adapter.prompts[0]
        assert "</document_text>" in adapter.prompts[0]


def test_walk_settings_validation() -> None:
    """Positive and nonnegative budget constraints reject invalid values."""
    positive = ("max_steps", "max_frontier_nodes", "max_expand_per_step", "max_selected")
    nonnegative = ("max_seed_nodes", "summary_chars", "full_outline_max_chars")

    for field in positive:
        with pytest.raises(ValidationError):
            LLMWalkSettings(**{field: 0})
    for field in nonnegative:
        assert getattr(LLMWalkSettings(**{field: 0}), field) == 0
    for field in (*positive, *nonnegative):
        with pytest.raises(ValidationError):
            LLMWalkSettings(**{field: -1})

    from parrot.knowledge.pageindex import LLMWalkSettings as ExportedSettings
    from parrot.knowledge.pageindex import llm_tree_walk as exported_walk

    assert ExportedSettings is LLMWalkSettings
    assert exported_walk is llm_tree_walk


@pytest.mark.asyncio
async def test_walk_empty_tree_returns_without_call() -> None:
    """An empty tree returns an empty result without contacting the adapter."""
    adapter = RecordingAdapter([])

    result = await llm_tree_walk([], "query", adapter)

    assert result == TreeSearchResult(thinking="", node_list=[])
    assert adapter.prompts == []
