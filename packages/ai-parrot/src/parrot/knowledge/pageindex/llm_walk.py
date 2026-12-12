"""Bounded LLM-guided descent over a PageIndex tree."""

from __future__ import annotations

import logging
from typing import Optional, Sequence

from pydantic import BaseModel, Field

from .framing import frame_text
from .llm_adapter import PageIndexLLMAdapter
from .schemas import TreeSearchResult, WalkStep
from .utils import find_node_by_id, structure_to_list

logger = logging.getLogger("parrot.knowledge.pageindex.llm_walk")


class LLMWalkSettings(BaseModel):
    """Validated character, frontier and step budgets for one walk."""

    max_steps: int = Field(default=4, ge=1)
    max_frontier_nodes: int = Field(default=40, ge=1)
    max_expand_per_step: int = Field(default=4, ge=1)
    max_selected: int = Field(default=12, ge=1)
    max_seed_nodes: int = Field(default=8, ge=0)
    summary_chars: int = Field(default=160, ge=0)
    full_outline_max_chars: int = Field(default=6000, ge=0)


def _roots(tree: dict | list) -> list[dict]:
    """Normalize a PageIndex wrapper, root node, or root list."""
    roots: object = tree.get("structure", []) if isinstance(tree, dict) and "structure" in tree else tree
    if isinstance(roots, dict):
        return [roots]
    if isinstance(roots, list):
        return [node for node in roots if isinstance(node, dict)]
    return []


def _children(node: dict) -> list[dict]:
    """Return the child dictionaries of one node."""
    children = node.get("nodes", [])
    if isinstance(children, dict):
        return [children]
    if isinstance(children, list):
        return [child for child in children if isinstance(child, dict)]
    return []


def _node_id(node: dict) -> Optional[str]:
    """Return a node identifier as text when present."""
    node_id = node.get("node_id")
    return None if node_id is None else str(node_id)


def _render_node(node: dict, summary_chars: int, *, search_hit: bool = False) -> Optional[str]:
    """Render one compact record without including node body text."""
    node_id = _node_id(node)
    if node_id is None:
        return None
    title = " ".join(str(node.get("title") or "Untitled").split())
    summary = " ".join(str(node.get("summary") or node.get("prefix_summary") or "").split())[:summary_chars]
    hit_marker = " [search hit]" if search_hit else ""
    return f"[{node_id}]{hit_marker} {title} — {summary} ({len(_children(node))} children)"


def _render_nodes(nodes: Sequence[dict], summary_chars: int, *, seed_ids: set[str] | None = None) -> str:
    """Render compact records for a frontier in its established order."""
    seeds = seed_ids or set()
    lines = [
        line
        for node in nodes
        if (line := _render_node(node, summary_chars, search_hit=_node_id(node) in seeds)) is not None
    ]
    return "\n".join(lines)


def _bounded_outline(nodes: Sequence[dict], settings: LLMWalkSettings) -> Optional[str]:
    """Return the complete compact outline only when it fits the shortcut budget."""
    if settings.full_outline_max_chars == 0:
        return None

    lines: list[str] = []
    length = 0
    for node in nodes:
        line = _render_node(node, settings.summary_chars)
        if line is None:
            continue
        new_length = length + len(line) + (1 if lines else 0)
        if new_length > settings.full_outline_max_chars:
            return None
        lines.append(line)
        length = new_length
    return "\n".join(lines)


def _prompt(
    query: str,
    rendered_nodes: str,
    *,
    shortcut: bool,
    expert_knowledge: Optional[str],
) -> str:
    """Build one walk prompt with all document-derived node data framed."""
    mode = "Compact outline" if shortcut else "Current frontier"
    expert = f"\nExpert knowledge: {expert_knowledge}\n" if expert_knowledge else ""
    framed_nodes = frame_text(rendered_nodes, source="document")
    return (
        "Choose document nodes that can answer the query. Select relevant shown node_id values and expand only "
        "shown branches whose children should be inspected.\n"
        f"Query: {query}\n"
        f"{expert}"
        f"{mode}:\n{framed_nodes}\n"
        "Return a structured WalkStep answer."
    )


def _ordered_unique_nodes(nodes: Sequence[dict], limit: int) -> list[dict]:
    """Deduplicate nodes by identifier and apply a hard node limit."""
    result: list[dict] = []
    seen: set[str] = set()
    for node in nodes:
        node_id = _node_id(node)
        if node_id is None or node_id in seen:
            continue
        seen.add(node_id)
        result.append(node)
        if len(result) == limit:
            break
    return result


async def llm_tree_walk(
    tree: dict | list,
    query: str,
    adapter: PageIndexLLMAdapter,
    *,
    seeds: Sequence[str] = (),
    settings: Optional[LLMWalkSettings] = None,
    expert_knowledge: Optional[str] = None,
) -> TreeSearchResult:
    """Select ordered unique IDs by a compact shortcut or bounded descent.

    Only shown IDs may be selected or expanded. Never send node text.
    Adapter/parsing errors return selections collected before the failure.
    """
    settings = settings or LLMWalkSettings()
    roots = _roots(tree)
    all_nodes = structure_to_list(roots)
    if not all_nodes:
        return TreeSearchResult(thinking="", node_list=[])

    outline = _bounded_outline(all_nodes, settings)
    selected: list[str] = []
    selected_ids: set[str] = set()
    thinking: list[str] = []

    async def run_step(frontier: Sequence[dict], *, shortcut: bool, seed_ids: set[str] | None = None) -> WalkStep:
        """Render, call, and validate one structured walk step."""
        rendered = outline if shortcut else _render_nodes(frontier, settings.summary_chars, seed_ids=seed_ids)
        prompt = _prompt(query, rendered or "", shortcut=shortcut, expert_knowledge=expert_knowledge)
        response = await adapter.ask_structured(prompt, output_type=WalkStep)
        return WalkStep.model_validate(response)

    if outline is not None:
        try:
            step = await run_step(all_nodes, shortcut=True)
        except Exception as exc:  # noqa: BLE001 - adapter and validation failures are fail-soft by contract
            logger.warning("LLM tree walk shortcut failed; returning no selections: %s", exc)
            return TreeSearchResult(thinking="", node_list=[])
        shown_ids = {_node_id(node) for node in all_nodes}
        for node_id in step.select:
            if node_id in shown_ids and node_id not in selected_ids:
                selected.append(node_id)
                selected_ids.add(node_id)
                if len(selected) == settings.max_selected:
                    break
        return TreeSearchResult(thinking=step.thinking, node_list=selected)

    seed_nodes: list[dict] = []
    seed_ids: set[str] = set()
    if settings.max_seed_nodes:
        for seed in seeds:
            seed_id = str(seed)
            if seed_id in seed_ids:
                continue
            node = find_node_by_id(roots, seed_id)
            if node is None:
                continue
            seed_nodes.append(node)
            seed_ids.add(seed_id)
            if len(seed_nodes) == settings.max_seed_nodes:
                break

    initial_candidates = [*seed_nodes, *roots]
    frontier = _ordered_unique_nodes(initial_candidates, settings.max_frontier_nodes)
    if len(_ordered_unique_nodes(initial_candidates, len(initial_candidates) or 1)) > len(frontier):
        logger.debug("Truncated initial LLM walk frontier to %d nodes", settings.max_frontier_nodes)

    for step_number in range(1, settings.max_steps + 1):
        if not frontier:
            break
        shown_ids = {_node_id(node) for node in frontier}
        try:
            step = await run_step(frontier, shortcut=False, seed_ids=seed_ids if step_number == 1 else None)
        except Exception as exc:  # noqa: BLE001 - adapter and validation failures are fail-soft by contract
            logger.warning("LLM tree walk step %d failed; returning prior selections: %s", step_number, exc)
            break

        thinking.append(step.thinking)
        for node_id in step.select:
            if node_id in shown_ids and node_id not in selected_ids:
                selected.append(node_id)
                selected_ids.add(node_id)
                if len(selected) == settings.max_selected:
                    break
        if len(selected) == settings.max_selected:
            break

        expand_ids: list[str] = []
        for node_id in step.expand:
            if node_id in shown_ids and node_id not in expand_ids:
                expand_ids.append(node_id)
                if len(expand_ids) == settings.max_expand_per_step:
                    break
        if not expand_ids:
            break

        candidates: list[dict] = []
        for node_id in expand_ids:
            node = next((item for item in frontier if _node_id(item) == node_id), None)
            if node is not None:
                candidates.extend(_children(node))
        frontier = _ordered_unique_nodes(candidates, settings.max_frontier_nodes)
        if len(_ordered_unique_nodes(candidates, len(candidates) or 1)) > len(frontier):
            logger.debug("Truncated LLM walk frontier to %d nodes", settings.max_frontier_nodes)

    return TreeSearchResult(thinking="\n".join(thinking), node_list=selected)
