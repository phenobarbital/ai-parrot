"""Deterministic clustering flag of the dream cycle (FEAT-942 M9)."""

from __future__ import annotations

import ast
import math
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from itertools import permutations
from pathlib import Path

import pytest

import parrot.memory.dream as dream_package
from parrot.memory.dream import BrainStore, DreamCycleRunner, DreamState
from parrot.memory.dream.models import DreamConfig
from parrot.memory.episodic.backends.sqlite import SQLiteEpisodeBackend
from parrot.memory.episodic.models import EpisodeCategory, EpisodeOutcome, EpisodicMemory, MemoryNamespace
from parrot.memory.episodic.store import EpisodicMemoryStore
from parrot.memory.gate import GateReceipt

# At threshold 0.75, a~b and b~c (35 degrees apart) but not a~c (70 degrees apart).
_ANGLES = {"a": 0.0, "b": 35.0, "c": 70.0}


class _AngleEmbedding:
    """Embeds each episode as the unit vector of the angle named by its situation."""

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Return one vector per text, keyed by its first word."""
        return [_vector(text.split()[0]) for text in texts]


def _vector(label: str) -> list[float]:
    """Unit vector for a fixture label."""
    angle = math.radians(_ANGLES[label])
    return [math.cos(angle), math.sin(angle)]


def _episode(label: str, offset: int) -> EpisodicMemory:
    """Build an eligible episode created ``offset`` seconds after a fixed base."""
    return EpisodicMemory(
        tenant_id="acme",
        agent_id="agent-a",
        situation=label,
        action_taken="Verified procedure",
        outcome=EpisodeOutcome.SUCCESS,
        category=EpisodeCategory.TOOL_EXECUTION,
        importance=8,
        lesson_learned=f"Lesson {label}",
        created_at=datetime.now(UTC) - timedelta(minutes=10) + timedelta(seconds=offset),
    )


@pytest.fixture
async def backend(tmp_path: Path) -> AsyncIterator[SQLiteEpisodeBackend]:
    """A real SQLite episode backend."""
    backend = SQLiteEpisodeBackend(tmp_path / "episodes.sqlite3")
    await backend.configure()
    try:
        yield backend
    finally:
        await backend.close()


def _runner(backend: SQLiteEpisodeBackend, tmp_path: Path, config: DreamConfig) -> DreamCycleRunner:
    """Build a runner whose store embeds with the angle fixture."""
    store = EpisodicMemoryStore(backend=backend)
    store._embedding = _AngleEmbedding()
    return DreamCycleRunner(
        store,
        BrainStore(tmp_path / "brain", wiki_name="test-brain"),
        MemoryNamespace(tenant_id="acme", agent_id="agent-a"),
        config=config,
    )


def _grouping(runner: DreamCycleRunner, order: tuple[str, ...], episodes: dict[str, EpisodicMemory]) -> list[list[str]]:
    """Cluster the labelled episodes in ``order`` and return the labels of each group."""
    groups = runner._cluster_by_embedding([episodes[label] for label in order], [_vector(label) for label in order])
    return [[episode.situation for episode in group] for group in groups]


async def test_flag_off_keeps_greedy_grouping(backend: SQLiteEpisodeBackend, tmp_path: Path) -> None:
    """Default output identical to the current algorithm on an order-sensitive fixture (AC21)."""
    config = DreamConfig()
    assert config.deterministic_clustering is False
    runner = _runner(backend, tmp_path, config)
    episodes = {label: _episode(label, index) for index, label in enumerate("abc")}

    assert _grouping(runner, ("a", "b", "c"), episodes) == [["a", "b"], ["c"]]
    assert _grouping(runner, ("b", "a", "c"), episodes) == [["b", "a", "c"]]
    assert _grouping(runner, ("c", "a", "b"), episodes) == [["c", "b"], ["a"]]

    for episode in episodes.values():
        await backend.store(episode)
    report = await runner.run_cycle(DreamState(agent_id="agent-a"))

    assert not report.aborted
    assert report.groups_formed == 2
    assert report.gate_receipts == []


async def test_flag_on_is_order_independent(backend: SQLiteEpisodeBackend, tmp_path: Path) -> None:
    """Same groups for permuted episodes; the report carries one receipt (AC21)."""
    runner = _runner(backend, tmp_path, DreamConfig(deterministic_clustering=True))
    episodes = {label: _episode(label, index) for index, label in enumerate("abc")}

    for order in permutations("abc"):
        groups = _grouping(runner, order, episodes)
        assert [set(group) for group in groups] == [{"a", "b", "c"}]
        # Members keep the collection order of the input.
        assert groups == [list(order)]

    for episode in episodes.values():
        await backend.store(episode)
    report = await runner.run_cycle(DreamState(agent_id="agent-a"))

    assert not report.aborted
    assert report.groups_formed == 1
    assert report.gate_receipts == [
        GateReceipt(stage="cluster", reason="clustered", counts={"items": 3, "clusters": 1})
    ]


def test_dream_package_never_imports_user_derived() -> None:
    """Guard: no module under memory/dream imports memory.user.schemas or memory.user.intentions (AC32)."""
    root = Path(dream_package.__file__).parent
    modules = sorted(root.rglob("*.py"))
    assert modules
    offenders: list[str] = []
    for path in modules:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                names = [base, *(f"{base}.{alias.name}" for alias in node.names)]
            else:
                continue
            for name in names:
                dotted = f".{name}."
                if ".user.schemas." in dotted or ".user.intentions." in dotted:
                    offenders.append(f"{path.name}: {name}")
    assert offenders == []
