"""Framework wrappers for the glossary operations (FEAT-917)."""

from __future__ import annotations

from typing import Any

from parrot.knowledge.wiki.glossary.operations import (
    GLOSSARY_OPERATIONS,
    op_glossary_add,
    op_glossary_define,
    op_glossary_gaps,
    op_glossary_list,
    op_glossary_resolve,
)
from parrot.knowledge.wiki.glossary.service import GlossaryService
from parrot.tools.abstract import AbstractTool, ToolResult
from parrot_tools.wiki.tools import _to_tool_result


class _GlossaryTool(AbstractTool):
    """Shared plumbing: name, description, and schema come from glossary operations."""

    _operation: Any = None

    def __init__(self, service: GlossaryService) -> None:
        """Bind the wrapper to one glossary service."""
        super().__init__(name=self.name, description=self.description)
        self._service = service

    async def _execute(self, **kwargs: Any) -> ToolResult:
        """Validate the arguments with the operation input model and run it."""
        params = self.args_schema(**kwargs)
        return _to_tool_result(await type(self)._operation(self._service, params))


class GlossaryDefineTool(_GlossaryTool):
    """Define an internal term of this project's glossary."""

    name = "glossary_define"
    args_schema, description = GLOSSARY_OPERATIONS[name]
    _operation = staticmethod(op_glossary_define)


class GlossaryResolveTool(_GlossaryTool):
    """Find glossary terms that appear in free text."""

    name = "glossary_resolve"
    args_schema, description = GLOSSARY_OPERATIONS[name]
    _operation = staticmethod(op_glossary_resolve)


class GlossaryListTool(_GlossaryTool):
    """List terms in this project's glossary."""

    name = "glossary_list"
    args_schema, description = GLOSSARY_OPERATIONS[name]
    _operation = staticmethod(op_glossary_list)


class GlossaryAddTool(_GlossaryTool):
    """Add or update a glossary term."""

    name = "glossary_add"
    args_schema, description = GLOSSARY_OPERATIONS[name]
    _operation = staticmethod(op_glossary_add)


class GlossaryGapsTool(_GlossaryTool):
    """List jargon candidates that lack glossary terms."""

    name = "glossary_gaps"
    args_schema, description = GLOSSARY_OPERATIONS[name]
    _operation = staticmethod(op_glossary_gaps)


def create_glossary_tools(service: GlossaryService | None) -> list[AbstractTool]:
    """Return glossary operation tools or an empty list without a mounted plane."""
    if service is None:
        return []
    return [
        GlossaryDefineTool(service),
        GlossaryResolveTool(service),
        GlossaryListTool(service),
        GlossaryAddTool(service),
        GlossaryGapsTool(service),
    ]
