"""Tests for the framework wrappers around glossary operations."""

from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.operations import GLOSSARY_OPERATIONS
from parrot.knowledge.wiki.glossary.service import GlossaryService
from parrot_tools.wiki.glossary import create_glossary_tools


def test_factory_empty_without_service() -> None:
    """No glossary plane means no glossary wrappers are mounted."""
    assert create_glossary_tools(None) == []


async def test_wrappers_match_operations(tmp_path) -> None:
    """Wrappers share descriptor schemas and execute through the public interface."""
    service = GlossaryService.from_dir(tmp_path / "plane", read_only=False)
    await service.add_term(GlossaryTerm(name="Sábana", definition="Weekly report."))

    tools = create_glossary_tools(service)
    assert [tool.name for tool in tools] == list(GLOSSARY_OPERATIONS)
    for tool in tools:
        model, description = GLOSSARY_OPERATIONS[tool.name]
        assert tool.description == description
        assert tool.args_schema is model
        assert tool.args_schema.model_json_schema() == model.model_json_schema()

    define = next(tool for tool in tools if tool.name == "glossary_define")
    result = await define.execute(term="sabana")
    assert result.success
    assert result.result["terms"][0]["name"] == "Sábana"
