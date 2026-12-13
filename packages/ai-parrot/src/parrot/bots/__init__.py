"""Bot and Agent implementations.

Every export is resolved lazily on first access (PEP 562), the base hierarchy
(``AbstractBot``, ``BaseBot``, ``BasicAgent``, ``Agent``) included, so
``from parrot.bots import X`` works as before while ``import parrot.bots``
imports nothing. Importing any submodule (``parrot.bots.flows.core.gates``,
say) runs this package first. An eager base hierarchy pulled the navconfig
bootstrap into import-light consumers such as the ``parrot sdd`` helpers,
which run in repositories without ``env/`` (issue:f82571ff889e).
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .abstract import AbstractBot
    from .agent import Agent, BasicAgent
    from .base import BaseBot

__all__ = (
    "AbstractBot",
    "Agent",
    "BaseBot",
    "BasicAgent",
    "BasicBot",
    "Chatbot",
    "InfoAgent",
    "VoiceBot",
    "WebAgent",
    "WebSearchAgent",
)


# Lazy imports: every class is resolved on first access only.
# - AbstractBot / BaseBot / Agent / BasicAgent import navconfig (via .abstract).
# - Chatbot is loaded by ``.agent`` as well.
# - WebAgent / WebSearchAgent pull browser and search toolkits.
# - VoiceBot pulls parrot.clients.google.live -> google.genai (optional google-genai)
# - InfoAgent pulls the heavy a2ui/infographic chain via its mixins
_LAZY_ATTRS = {
    "AbstractBot": ".abstract",
    "BaseBot": ".base",
    "Agent": ".agent",
    "BasicAgent": ".agent",
    "BasicBot": ".basic",
    "Chatbot": ".chatbot",
    "WebAgent": ".chrome",
    "WebSearchAgent": ".search",
    "VoiceBot": ".voice",
    "InfoAgent": ".info",
}


def __getattr__(name: str):
    """Resolve lazily-exported bot classes on first attribute access.

    Args:
        name: Attribute being looked up on the ``parrot.bots`` package.

    Returns:
        The resolved attribute.

    Raises:
        AttributeError: If ``name`` is not a lazy export of this package.
    """
    module_name = _LAZY_ATTRS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module

    attr = getattr(import_module(module_name, __name__), name)
    globals()[name] = attr  # cache to avoid repeated import
    return attr


def __dir__() -> list[str]:
    """Return the public attribute names, including lazy exports."""
    return sorted(set(globals()) | set(__all__))
