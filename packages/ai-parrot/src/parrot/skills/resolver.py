"""One request-local decision for explicit triggers and optional routing."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Optional

from pydantic import BaseModel

from .models import SkillDefinition
from .routing import RoutedSkill, SkillRouter, render_routed_skills
from .tenancy import current_active_skill, set_active_skill


@dataclass(frozen=True)
class TriggerMatch:
    """Detected skill plus the question sent to the model."""

    skill: Optional[SkillDefinition]
    question: str
    is_direct: bool = False


def detect_trigger(query: str, view: Any) -> TriggerMatch:
    """Detect only a leading slash; preserve reserved listing behavior."""
    if not query or not query.startswith("/") or view is None:
        return TriggerMatch(skill=None, question=query)

    parts = query.split(None, 1)
    trigger = parts[0]
    remaining = parts[1] if len(parts) > 1 else ""

    if trigger in ("/skills", "/help"):
        skills = view.list_skills()
        if not skills:
            return TriggerMatch(skill=None, question="No skills available.", is_direct=True)
        listing = "\n".join(f"- {', '.join(skill.triggers)}: {skill.description}" for skill in skills if skill.triggers)
        return TriggerMatch(skill=None, question=f"Available skills:\n{listing}", is_direct=True)

    skill = view.get(trigger)
    if skill is not None:
        return TriggerMatch(skill=skill, question=remaining)
    return TriggerMatch(skill=None, question=query)


class SkillTurn(BaseModel):
    """Resolved model-facing question and separately rendered routing tail."""

    question: str
    triggered: str | None
    routed: list[RoutedSkill]
    routed_context: str
    direct_response: Optional[str] = None


class SkillTurnResolver:
    """Preserve preset skills, detect once and optionally route remaining text."""

    def __init__(
        self,
        *,
        view_provider: Callable[[], Any],
        router: Optional[SkillRouter] = None,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        """Store request-time providers for trigger detection and routing."""
        self._view_provider = view_provider
        self._router = router
        self.logger = logger or logging.getLogger(__name__)

    async def resolve(self, question: str) -> SkillTurn:
        """Resolve one turn without mutating its canonical input."""
        active_skill = current_active_skill()
        resolved_question = question
        parts = question.split(None, 1) if question and question.startswith("/") else []
        reserved_listing = bool(parts and parts[0] in ("/skills", "/help"))
        bare_trigger = False

        direct_response: Optional[str] = None
        if active_skill is None:
            match = detect_trigger(question, self._view_provider())
            resolved_question = match.question
            if match.is_direct:
                direct_response = match.question
            if match.skill is not None:
                active_skill = match.skill
                set_active_skill(active_skill)
                bare_trigger = len(parts) == 1
                if bare_trigger:
                    # The model still needs a user message: providers reject empty content.
                    resolved_question = f"Apply the '{active_skill.name}' skill."

        routed: list[RoutedSkill] = []
        if self._router is not None and not reserved_listing and not bare_trigger:
            exclude = {active_skill.name} if active_skill is not None else set()
            routed = await self._router.route(resolved_question, exclude=exclude)

        return SkillTurn(
            question=resolved_question,
            triggered=active_skill.name if active_skill is not None else None,
            routed=routed,
            routed_context=render_routed_skills(routed),
            direct_response=direct_response,
        )
