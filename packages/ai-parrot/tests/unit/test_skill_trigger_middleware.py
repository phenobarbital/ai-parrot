"""Unit tests for SkillTriggerMiddleware (create_skill_trigger_middleware)."""
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from parrot.memory.skills.middleware import create_skill_trigger_middleware
from parrot.memory.skills.models import SkillDefinition
from parrot.memory.skills.file_registry import SkillFileRegistry
from parrot.skills.tenancy import (
    current_active_skill,
    enter_active_skill_scope,
    exit_active_skill_scope,
    set_active_skill,
)


@pytest.fixture(autouse=True)
def isolated_active_skill() -> Iterator[None]:
    """Reset each test's active state and restore its caller's scope."""
    token = enter_active_skill_scope()
    set_active_skill(None)
    try:
        yield
    finally:
        exit_active_skill_scope(token)


@pytest.fixture
def sample_skill():
    return SkillDefinition(
        name="resumen",
        description="Resume textos",
        triggers=["/resumen"],
        template_body="Genera bullet points",
        token_count=10,
        file_path=Path("/tmp/resumen.md"),
    )


@pytest.fixture
def compound_skill():
    return SkillDefinition(
        name="analisis_financiero",
        description="Analisis financiero",
        triggers=["/analisis_financiero"],
        template_body="Analiza datos financieros",
        token_count=10,
        file_path=Path("/tmp/analisis.md"),
    )


@pytest.fixture
def invoice_skill():
    """Return the second slash-trigger skill used by the no-op regression."""
    return SkillDefinition(
        name="factura",
        description="Procesa facturas",
        triggers=["/factura"],
        template_body="Procesa una factura",
        token_count=10,
        file_path=Path("/tmp/factura.md"),
    )


@pytest.fixture
async def registry_with_skills(tmp_path, sample_skill, compound_skill, invoice_skill):
    reg = SkillFileRegistry(tmp_path)
    await reg.load()
    reg.add(sample_skill)
    reg.add(compound_skill)
    reg.add(invoice_skill)
    return reg


@pytest.fixture
def mock_bot():
    return MagicMock()


class TestSkillTriggerMiddleware:
    @pytest.mark.asyncio
    async def test_detects_trigger(self, registry_with_skills, mock_bot):
        mw = create_skill_trigger_middleware(registry_with_skills, mock_bot)
        result = await mw.apply("/resumen doc Q4", {})
        assert result == "doc Q4"
        assert mock_bot._active_skill.name == "resumen"

    @pytest.mark.asyncio
    async def test_no_trigger(self, registry_with_skills, mock_bot):
        mw = create_skill_trigger_middleware(registry_with_skills, mock_bot)
        result = await mw.apply("normal message", {})
        assert result == "normal message"

    @pytest.mark.asyncio
    async def test_unknown_trigger(self, registry_with_skills, mock_bot):
        mw = create_skill_trigger_middleware(registry_with_skills, mock_bot)
        result = await mw.apply("/unknown text", {})
        assert result == "/unknown text"

    @pytest.mark.asyncio
    async def test_trigger_only(self, registry_with_skills, mock_bot):
        mw = create_skill_trigger_middleware(registry_with_skills, mock_bot)
        result = await mw.apply("/resumen", {})
        assert result == ""
        assert mock_bot._active_skill.name == "resumen"

    @pytest.mark.asyncio
    async def test_middleware_noop_when_skill_active(self, registry_with_skills, mock_bot):
        mw = create_skill_trigger_middleware(registry_with_skills, mock_bot)

        remaining = await mw.apply("/resumen /factura x", {})
        repeated = await mw.apply(remaining, {})

        assert remaining == "/factura x"
        assert repeated == "/factura x"
        assert current_active_skill().name == "resumen"
        assert mock_bot._active_skill.name == "resumen"

    @pytest.mark.asyncio
    async def test_reserved_skills(self, registry_with_skills, mock_bot):
        mw = create_skill_trigger_middleware(registry_with_skills, mock_bot)
        result = await mw.apply("/skills", {})
        assert "resumen" in result.lower()
        assert "available" in result.lower()

    @pytest.mark.asyncio
    async def test_reserved_help(self, registry_with_skills, mock_bot):
        mw = create_skill_trigger_middleware(registry_with_skills, mock_bot)
        result = await mw.apply("/help", {})
        assert "resumen" in result.lower()
        assert "available" in result.lower()

    @pytest.mark.asyncio
    async def test_compound_name(self, registry_with_skills, mock_bot):
        mw = create_skill_trigger_middleware(registry_with_skills, mock_bot)
        result = await mw.apply("/analisis_financiero data Q1", {})
        assert result == "data Q1"
        assert mock_bot._active_skill.name == "analisis_financiero"

    @pytest.mark.asyncio
    async def test_empty_message(self, registry_with_skills, mock_bot):
        mw = create_skill_trigger_middleware(registry_with_skills, mock_bot)
        result = await mw.apply("", {})
        assert result == ""

    @pytest.mark.asyncio
    async def test_none_message(self, registry_with_skills, mock_bot):
        mw = create_skill_trigger_middleware(registry_with_skills, mock_bot)
        result = await mw.apply(None, {})
        assert result is None
