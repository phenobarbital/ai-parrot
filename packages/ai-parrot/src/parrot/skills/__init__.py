"""
AI-Parrot Skills Module (top-level namespace).

Git-like versioned skill/knowledge registry that enables agents to:
- Document learned skills and patterns
- Version control with unified diffs
- Search and discover relevant skills
- Auto-extract skills from conversations

Usage:
    from parrot.skills import (
        SkillRegistry,
        SkillRegistryMixin,
        create_skill_tools,
    )

    # Option 1: Use mixin
    class MyAgent(SkillRegistryMixin, AbstractBot):
        enable_skill_registry = True

    # Option 2: Use registry directly
    registry = SkillRegistry(namespace="my_org/my_agent")
    await registry.configure()

    skill, version = await registry.upload_skill(
        name="Database Query Pattern",
        content="# How to query efficiently...",
        agent_id="my_agent",
    )

Every export resolves lazily on first access (PEP 562): importing a submodule such as
``parrot.skills.models`` runs this package first, and the eager imports pulled ``parrot.bots`` and the
navconfig bootstrap into import-light consumers such as the ``parrot sdd`` helpers (issue:f82571ff889e).
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .models import (
        Skill,
        SkillVersion,
        SkillMetadata,
        SkillCategory,
        SkillStatus,
        ContentType,
        SkillSource,
        SkillDefinition,
        SkillSearchResult,
        UploadSkillArgs,
        SearchSkillArgs,
        ReadSkillArgs,
        ExtractedSkill,
        SkillLoadReport,
        SkillLoadReject,
        SkillTokenLimitError,
    )
    from .parsers import (
        parse_skill_file,
        parse_skill_directory,
    )
    from .file_registry import (
        SkillFileRegistry,
    )
    from .loader import (
        SkillsDirectoryLoader,
    )
    from .prompt import (
        render_skills_prompt_layer,
    )
    from .middleware import (
        create_skill_trigger_middleware,
    )
    from .store import (
        SkillRegistry,
        create_skill_registry,
        compute_unified_diff,
        apply_unified_diff,
    )
    from .tools import (
        SkillRegistryToolkit,
        SkillFileToolkit,
        create_skill_tools,
    )
    from .tenancy import (
        SkillView,
        TenantTreeReport,
        current_active_skill,
        current_skill_tenant,
        set_active_skill,
        validate_tenant_id,
    )
    from .mixin import (
        SkillRegistryMixin,
        SkillRegistryHooks,
    )
    from .resolver import (
        SkillTurn,
        SkillTurnResolver,
        detect_trigger,
    )
    from .routing import (
        RoutedSkill,
        SkillRouter,
        SkillRoutingIndex,
    )

_LAZY_EXPORTS: dict[str, str] = {
    "Skill": ".models",
    "SkillVersion": ".models",
    "SkillMetadata": ".models",
    "SkillCategory": ".models",
    "SkillStatus": ".models",
    "ContentType": ".models",
    "SkillSource": ".models",
    "SkillDefinition": ".models",
    "SkillSearchResult": ".models",
    "UploadSkillArgs": ".models",
    "SearchSkillArgs": ".models",
    "ReadSkillArgs": ".models",
    "ExtractedSkill": ".models",
    "SkillLoadReport": ".models",
    "SkillLoadReject": ".models",
    "SkillTokenLimitError": ".models",
    "parse_skill_file": ".parsers",
    "parse_skill_directory": ".parsers",
    "SkillFileRegistry": ".file_registry",
    "SkillsDirectoryLoader": ".loader",
    "render_skills_prompt_layer": ".prompt",
    "create_skill_trigger_middleware": ".middleware",
    "SkillRegistry": ".store",
    "create_skill_registry": ".store",
    "compute_unified_diff": ".store",
    "apply_unified_diff": ".store",
    "SkillRegistryToolkit": ".tools",
    "SkillFileToolkit": ".tools",
    "create_skill_tools": ".tools",
    "SkillView": ".tenancy",
    "TenantTreeReport": ".tenancy",
    "current_active_skill": ".tenancy",
    "current_skill_tenant": ".tenancy",
    "set_active_skill": ".tenancy",
    "validate_tenant_id": ".tenancy",
    "SkillRegistryMixin": ".mixin",
    "SkillRegistryHooks": ".mixin",
    "SkillTurn": ".resolver",
    "SkillTurnResolver": ".resolver",
    "detect_trigger": ".resolver",
    "RoutedSkill": ".routing",
    "SkillRouter": ".routing",
    "SkillRoutingIndex": ".routing",
}


def __getattr__(name: str) -> Any:
    """Resolve a package export on first access and cache it."""
    module_name = _LAZY_EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module_name, __name__), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    """Expose the lazy exports to :func:`dir`."""
    return sorted(set(globals()) | set(_LAZY_EXPORTS))


__all__ = [
    # Models
    "Skill",
    "SkillVersion",
    "SkillMetadata",
    "SkillCategory",
    "SkillStatus",
    "ContentType",
    "SkillSource",
    "SkillDefinition",
    "SkillSearchResult",
    "UploadSkillArgs",
    "SearchSkillArgs",
    "ReadSkillArgs",
    "ExtractedSkill",
    "SkillLoadReport",
    "SkillLoadReject",
    "SkillTokenLimitError",
    # Parsers
    "parse_skill_file",
    "parse_skill_directory",
    # File Registry
    "SkillFileRegistry",
    # Loader
    "SkillsDirectoryLoader",
    # Prompt layer factory
    "render_skills_prompt_layer",
    # Middleware
    "create_skill_trigger_middleware",
    # Store
    "SkillRegistry",
    "create_skill_registry",
    "compute_unified_diff",
    "apply_unified_diff",
    # Tools
    "SkillRegistryToolkit",
    "SkillFileToolkit",
    "create_skill_tools",
    # Mixin
    "SkillRegistryMixin",
    "SkillRegistryHooks",
    # Routing
    "SkillTurn",
    "SkillTurnResolver",
    "detect_trigger",
    "RoutedSkill",
    "SkillRouter",
    "SkillRoutingIndex",
    # Tenancy (FEAT-707)
    "SkillView",
    "TenantTreeReport",
    "current_active_skill",
    "current_skill_tenant",
    "set_active_skill",
    "validate_tenant_id",
]
