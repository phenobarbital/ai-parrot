"""
Skill trigger middleware for the prompt pipeline.

Factory function that creates a PromptMiddleware detecting /trigger patterns
at the start of user messages, stripping the prefix, setting the activated
SkillDefinition on the bot instance, and handling reserved /skills and /help
triggers.
"""

from typing import TYPE_CHECKING, Any, Callable, Dict, Optional

from parrot.bots.middleware import PromptMiddleware

from .file_registry import SkillFileRegistry
from .resolver import detect_trigger
from .tenancy import current_active_skill, set_active_skill

if TYPE_CHECKING:
    from parrot.bots.abstract import AbstractBot


def create_skill_trigger_middleware(
    registry: SkillFileRegistry,
    bot: "AbstractBot",
    priority: int = -10,
    *,
    view_provider: Optional[Callable[[], Any]] = None,
) -> PromptMiddleware:
    """Create a PromptMiddleware that detects /trigger patterns.

    The middleware intercepts user messages starting with ``/``, looks up the
    trigger in the registry, and if found:
    - Sets the request-local active skill to the matching SkillDefinition
    - Preserves ``bot._active_skill`` for legacy bot implementations
    - Returns the remaining text after the trigger

    Reserved triggers ``/skills`` and ``/help`` return a formatted listing
    of available skills.

    Args:
        registry: The SkillFileRegistry to look up triggers in.
        bot: The bot instance — used to set ``_active_skill`` via closure.
        priority: Middleware priority (lower runs first). Default ``-10``.
        view_provider: Optional callable returning the current per-request
            SkillView (FEAT-707). The constructor registry is used when it
            returns ``None`` or is not provided.

    Returns:
        A configured PromptMiddleware instance.
    """

    def _reg() -> Any:
        current = view_provider() if view_provider is not None else None
        return current if current is not None else registry

    async def transform(query: str, context: Dict[str, Any]) -> str:
        """Apply one trigger unless the resolver/integration already chose a skill."""
        if current_active_skill() is not None:
            return query
        match = detect_trigger(query, _reg())
        if match.skill is not None:
            set_active_skill(match.skill)
            bot._active_skill = match.skill
        return match.question

    return PromptMiddleware(
        name="skill_trigger",
        priority=priority,
        transform=transform,
    )
