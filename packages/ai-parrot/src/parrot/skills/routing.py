"""Cosine-ranked skill routing under one per-turn body budget."""

from __future__ import annotations

import logging
from typing import Awaitable, Callable, Collection, List, Literal, Optional, Sequence, Tuple

import numpy as np
from pydantic import BaseModel

from .models import SkillDefinition
from .parsers import _count_tokens
from .store import SkillRegistry

EmbedFn = Callable[[str], Awaitable[np.ndarray]]


def _normalized_vector(value: np.ndarray) -> np.ndarray:
    """Return one validated, normalized float32 vector."""
    try:
        vector = np.asarray(value, dtype=np.float32)
    except (TypeError, ValueError) as exc:
        raise ValueError("Embedding must be a numeric vector") from exc

    if vector.ndim != 1 or vector.size == 0:
        raise ValueError("Embedding must be a non-empty one-dimensional vector")
    if not np.all(np.isfinite(vector)):
        raise ValueError("Embedding must contain only finite values")

    norm = float(np.linalg.norm(vector))
    if not np.isfinite(norm) or norm <= 0.0:
        raise ValueError("Embedding must have a finite non-zero norm")
    return np.ascontiguousarray(vector / norm, dtype=np.float32)


class RoutedSkill(BaseModel):
    """One full skill body chosen for the request tail."""

    name: str
    source: Literal["file", "registry"]
    similarity: float
    token_count: int
    content: str


class SkillRoutingIndex:
    """Replacement index over name, description and trigger embeddings."""

    def __init__(self, embed: EmbedFn) -> None:
        """Initialize an empty index using the supplied embedding callback."""
        self._embed = embed
        self._entries: List[Tuple[SkillDefinition, np.ndarray]] = []

    async def rebuild(self, skills: Sequence[SkillDefinition]) -> None:
        """Replace entries atomically; an empty input clears the index."""
        if not skills:
            self._entries = []
            return

        replacement: List[Tuple[SkillDefinition, np.ndarray]] = []
        dimension: Optional[int] = None
        for skill in skills:
            searchable_text = f"{skill.name}\n{skill.description}\n{' '.join(skill.triggers)}"
            vector = _normalized_vector(await self._embed(searchable_text))
            if dimension is None:
                dimension = vector.size
            elif vector.size != dimension:
                raise ValueError("Skill embeddings must have matching dimensions")
            replacement.append((skill, vector))

        self._entries = replacement

    def search(
        self,
        query_embedding: np.ndarray,
        *,
        threshold: float,
        max_results: int,
    ) -> List[Tuple[SkillDefinition, float]]:
        """Return qualifying cosine matches in descending order."""
        if max_results <= 0 or not self._entries:
            return []

        query_vector = _normalized_vector(query_embedding)
        matches: List[Tuple[SkillDefinition, float]] = []
        for skill, vector in self._entries:
            if vector.size != query_vector.size:
                raise ValueError("Query and skill embeddings must have matching dimensions")
            similarity = float(np.dot(query_vector, vector))
            if similarity >= threshold:
                matches.append((skill, similarity))

        matches.sort(key=lambda item: (-item[1], item[0].name))
        return matches[:max_results]

    def __len__(self) -> int:
        """Return the number of indexed file skills."""
        return len(self._entries)


class SkillRouter:
    """Merge both skill populations within count and token budgets."""

    def __init__(
        self,
        *,
        embed: EmbedFn,
        index_provider: Callable[[], Optional[SkillRoutingIndex]],
        registry_provider: Callable[[], Optional[SkillRegistry]],
        max_skills: int,
        max_tokens: int,
        threshold: float,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        """Store request-time providers and routing limits."""
        self._embed = embed
        self._index_provider = index_provider
        self._registry_provider = registry_provider
        self._max_skills = max_skills
        self._max_tokens = max_tokens
        self._threshold = threshold
        self.logger = logger or logging.getLogger(__name__)

    async def route(self, question: str, *, exclude: Collection[str] = ()) -> List[RoutedSkill]:
        """Embed once, merge, rank and budget candidates; fail open on errors."""
        if self._max_skills <= 0 or self._max_tokens <= 0:
            return []

        try:
            index = self._index_provider()
            registry = self._registry_provider()
            if (index is None or len(index) == 0) and registry is None:
                return []

            query_embedding = _normalized_vector(await self._embed(question))
            excluded_names = set(exclude)
            candidates: dict[str, Tuple[RoutedSkill, float]] = {}

            if registry is not None:
                registry_size = max(
                    len(getattr(registry, "_skill_ids", ())),
                    len(getattr(registry, "_skills", {})),
                )
                registry_results = await registry.search_skills(
                    question,
                    max_results=max(self._max_skills, registry_size, 1),
                    query_embedding=query_embedding,
                )
                for result in registry_results:
                    name = result.skill.metadata.name
                    if name in excluded_names or result.similarity_score < self._threshold:
                        continue
                    routed = RoutedSkill(
                        name=name,
                        source="registry",
                        similarity=result.similarity_score,
                        token_count=_count_tokens(result.content),
                        content=result.content,
                    )
                    usefulness = float(result.skill.usefulness_score)
                    existing = candidates.get(name)
                    if existing is None or (-routed.similarity, -usefulness) < (
                        -existing[0].similarity,
                        -existing[1],
                    ):
                        candidates[name] = (routed, usefulness)

            if index is not None:
                for skill, similarity in index.search(
                    query_embedding,
                    threshold=self._threshold,
                    max_results=len(index),
                ):
                    if skill.name in excluded_names:
                        continue
                    candidates[skill.name] = (
                        RoutedSkill(
                            name=skill.name,
                            source="file",
                            similarity=similarity,
                            token_count=skill.token_count,
                            content=skill.template_body,
                        ),
                        0.0,
                    )

            ranked = sorted(
                candidates.values(),
                key=lambda item: (-item[0].similarity, -item[1], item[0].name),
            )
            selected: List[RoutedSkill] = []
            tokens_used = 0
            for candidate, _usefulness in ranked:
                if candidate.token_count > self._max_tokens - tokens_used:
                    continue
                selected.append(candidate)
                tokens_used += candidate.token_count
                if len(selected) >= self._max_skills:
                    break
            return selected
        except Exception as exc:
            self.logger.debug("Skill routing failed: %s", exc, exc_info=True)
            return []


def render_routed_skills(routed: Sequence[RoutedSkill]) -> str:
    """Render full bodies in a relevant_skills block, or an empty string."""
    if not routed:
        return ""

    sections = ["<relevant_skills>"]
    for skill in routed:
        sections.extend((f"### {skill.name}", skill.content))
    sections.append("</relevant_skills>")
    return "\n\n".join(sections)
