"""Unit tests for GoogleGenAIClient open-Dict tool parameter JSON Schema handling."""

from __future__ import annotations

from typing import Any, Dict, Literal, Optional, Tuple

import pytest
from google.genai import _common, types
from google.genai.models import (
    _GenerateContentParameters_to_mldev,
    _GenerateContentParameters_to_vertex,
)
from pydantic import BaseModel, Field

from parrot.clients.base import ToolDefinition
from parrot.clients.google import GoogleGenAIClient
from parrot.clients.google.live import LiveToolAdapter
from parrot.tools.abstract import AbstractTool
from parrot.tools.manager import ToolManager


class _ColumnSpec(BaseModel):
    dtype: str = Field(..., description="Column type")
    nullable: bool = True


class _RecursiveNode(BaseModel):
    name: str
    children: list["_RecursiveNode"] = Field(default_factory=list)


_RecursiveNode.model_rebuild()


class _OpenDictToolArgs(BaseModel):
    query: str = Field(..., description="Query string")
    params: Dict[str, Any] = Field(default_factory=dict, description="Open key-value parameters")
    bare_dict: dict = Field(default_factory=dict, description="Untyped open dict")
    typed_dict: Dict[str, str] = Field(default_factory=dict, description="String-valued open dict")
    model_dict: Dict[str, _ColumnSpec] = Field(default_factory=dict, description="Model-valued open dict")
    opt_dict: Optional[Dict[str, Any]] = Field(default=None, description="Optional open dict")
    coords: Tuple[float, float] = Field(default=(0.0, 0.0), description="Fixed-length tuple")
    mode: Literal["strict"] = Field(default="strict", description="Single-value literal")
    status: Optional[Literal["open", "closed"]] = Field(default=None, description="Optional literal")


class _OpenDictTool(AbstractTool):
    name = "run_open_dict_query"
    description = "Execute a query with open dictionary arguments."
    args_schema = _OpenDictToolArgs

    async def _execute(self, **kwargs: Any) -> Dict[str, Any]:
        return kwargs


class _ZeroArgTool(AbstractTool):
    name = "ping_service"
    description = "Zero-argument health check."

    async def _execute(self) -> Dict[str, Any]:
        return {"ok": True}


class TestPrepareToolJsonSchema:
    """Verify _prepare_tool_json_schema preserves open Dict shapes and normalizes edge cases."""

    def _prepare(self, schema: dict) -> dict:
        client = GoogleGenAIClient.__new__(GoogleGenAIClient)
        return client._prepare_tool_json_schema(schema)

    def test_open_dict_variants_preserve_additional_properties_without_empty_properties(self) -> None:
        raw = _OpenDictToolArgs.model_json_schema()
        prepared = self._prepare(raw)
        props = prepared["properties"]

        # Dict[str, Any]
        assert props["params"]["type"] == "object"
        assert props["params"]["additionalProperties"] is True
        assert "properties" not in props["params"]

        # bare dict
        assert props["bare_dict"]["type"] == "object"
        assert props["bare_dict"]["additionalProperties"] is True
        assert "properties" not in props["bare_dict"]

        # Dict[str, str]
        assert props["typed_dict"]["type"] == "object"
        assert props["typed_dict"]["additionalProperties"] == {"type": "string"}
        assert "properties" not in props["typed_dict"]

        # Dict[str, _ColumnSpec] — $ref inside additionalProperties is resolved inline
        assert props["model_dict"]["type"] == "object"
        assert "properties" not in props["model_dict"]
        val_schema = props["model_dict"]["additionalProperties"]
        assert val_schema["type"] == "object"
        assert "dtype" in val_schema["properties"]
        assert "$ref" not in val_schema

        # Optional[Dict[str, Any]] — anyOf branch retains additionalProperties without properties: {}
        opt = props["opt_dict"]
        assert "anyOf" in opt
        obj_branch = next(b for b in opt["anyOf"] if b.get("type") == "object")
        assert obj_branch["additionalProperties"] is True
        assert "properties" not in obj_branch
        assert any(b.get("type") == "null" for b in opt["anyOf"])

    def test_bare_or_empty_nested_object_becomes_open_dict(self) -> None:
        raw = {
            "type": "object",
            "properties": {
                "bare_obj": {"type": "object", "description": "Arbitrary payload"},
                "empty_obj": {"type": "object", "properties": {}, "description": "Hand-written empty object"},
                "closed_obj": {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": False,
                    "description": "Explicitly closed empty object",
                },
            },
        }
        prepared = self._prepare(raw)
        props = prepared["properties"]

        assert props["bare_obj"]["additionalProperties"] is True
        assert "properties" not in props["bare_obj"]

        assert props["empty_obj"]["additionalProperties"] is True
        assert "properties" not in props["empty_obj"]

        assert props["closed_obj"]["additionalProperties"] is False
        assert props["closed_obj"]["properties"] == {}

    def test_hybrid_object_preserves_both_properties_and_additional_properties(self) -> None:
        raw = {
            "type": "object",
            "properties": {
                "payload": {
                    "type": "object",
                    "properties": {"id": {"type": "string"}},
                    "additionalProperties": True,
                }
            },
        }
        prepared = self._prepare(raw)
        payload = prepared["properties"]["payload"]
        assert payload["properties"] == {"id": {"type": "string"}}
        assert payload["additionalProperties"] is True

    def test_tuple_prefix_items_and_single_literal_const_normalized(self) -> None:
        raw = _OpenDictToolArgs.model_json_schema()
        prepared = self._prepare(raw)
        props = prepared["properties"]

        # Tuple[float, float] -> items backfilled, prefixItems removed
        assert props["coords"]["type"] == "array"
        assert props["coords"]["items"] == {"type": "number"}
        assert "prefixItems" not in props["coords"]

        # Literal["strict"] -> const converted to single-item enum
        assert props["mode"]["enum"] == ["strict"]
        assert "const" not in props["mode"]

        # Optional[Literal["open", "closed"]] preserves enum inside anyOf
        str_branch = next(b for b in props["status"]["anyOf"] if b.get("type") == "string")
        assert str_branch["enum"] == ["open", "closed"]

    def test_single_entry_allof_unwrapped(self) -> None:
        raw = {
            "$defs": {"Inner": {"type": "object", "properties": {"x": {"type": "integer"}}}},
            "type": "object",
            "properties": {
                "cfg": {
                    "description": "Config wrapper",
                    "allOf": [{"$ref": "#/$defs/Inner"}],
                }
            },
        }
        prepared = self._prepare(raw)
        cfg = prepared["properties"]["cfg"]
        assert cfg["type"] == "object"
        assert cfg["description"] == "Config wrapper"
        assert cfg["properties"]["x"]["type"] == "integer"
        assert "allOf" not in cfg
        assert "$defs" not in prepared

    def test_recursive_schema_does_not_infinite_loop(self) -> None:
        raw = _RecursiveNode.model_json_schema()
        prepared = self._prepare(raw)
        assert prepared["type"] == "object"
        assert "name" in prepared["properties"]
        assert "children" in prepared["properties"]
        assert "$defs" in prepared

    def test_zero_arg_root_keeps_empty_properties(self) -> None:
        assert self._prepare({}) == {"type": "object", "properties": {}}
        assert self._prepare({"type": "object"}) == {"type": "object", "properties": {}}


class TestFunctionDeclarationBuilders:
    """Verify _build_tools, _build_function_declarations, and LiveToolAdapter emit parameters_json_schema."""

    @pytest.mark.parametrize("model_name", [None, "gemini-2.5-flash", "gemini-3.5-flash", "gemini-4-neon"])
    def test_build_tools_emits_parameters_json_schema_with_open_dicts(self, model_name: Optional[str]) -> None:
        client = GoogleGenAIClient(api_key="fake")
        client.register_tool(_OpenDictTool())
        client.register_tool(_ZeroArgTool())

        tools = client._build_tools("custom_functions", model=model_name)
        assert tools
        decls = {fd.name: fd for tool in tools for fd in (tool.function_declarations or [])}

        fd = decls["run_open_dict_query"]
        assert fd.parameters is None
        assert fd.parameters_json_schema is not None
        props = fd.parameters_json_schema["properties"]
        assert props["params"]["additionalProperties"] is True
        assert "properties" not in props["params"]
        assert props["typed_dict"]["additionalProperties"] == {"type": "string"}

        zero_fd = decls["ping_service"]
        assert zero_fd.parameters is None
        assert zero_fd.parameters_json_schema["type"] == "object"
        assert zero_fd.parameters_json_schema["properties"] == {}

    def test_build_function_declarations_emits_parameters_json_schema(self) -> None:
        client = GoogleGenAIClient(api_key="fake")
        client.register_tool(_OpenDictTool())

        decls = client._build_function_declarations()
        assert len(decls) == 1
        fd = decls[0]
        assert fd.parameters is None
        assert fd.parameters_json_schema is not None
        assert fd.parameters_json_schema["properties"]["params"]["additionalProperties"] is True
        assert "properties" not in fd.parameters_json_schema["properties"]["params"]

    def test_tool_definition_preserves_open_dict(self) -> None:
        client = GoogleGenAIClient(api_key="fake")
        tool_def = ToolDefinition(
            name="custom_rpc",
            description="Invoke RPC with arbitrary payload.",
            input_schema={
                "type": "object",
                "properties": {
                    "method": {"type": "string"},
                    "payload": {"type": "object", "additionalProperties": True},
                },
                "required": ["method", "payload"],
            },
            function=lambda **kwargs: kwargs,
        )
        client._request_tools = {"custom_rpc": tool_def}

        tools = client._build_tools("custom_functions", model="gemini-2.5-flash")
        assert tools
        fd = tools[0].function_declarations[0]
        assert fd.parameters is None
        assert fd.parameters_json_schema["properties"]["payload"] == {
            "type": "object",
            "additionalProperties": True,
        }

    def test_live_tool_adapter_emits_parameters_json_schema(self) -> None:
        manager = ToolManager()
        manager.register_tool(_OpenDictTool())
        live_adapter = LiveToolAdapter(tool_manager=manager)

        decls = live_adapter.get_function_declarations()
        assert len(decls) == 1
        fd = decls[0]
        assert fd.parameters is None
        assert fd.parameters_json_schema is not None
        assert fd.parameters_json_schema["properties"]["params"]["additionalProperties"] is True
        assert "properties" not in fd.parameters_json_schema["properties"]["params"]

    def test_wire_serialization_for_mldev_and_vertex(self) -> None:
        client = GoogleGenAIClient(api_key="fake")
        client.register_tool(_OpenDictTool())
        sdk_tools = client._build_tools("custom_functions", model="gemini-2.5-flash")

        params = types._GenerateContentParameters(
            model="gemini-2.5-flash",
            contents=[{"role": "user", "parts": [{"text": "run query"}]}],
            config=types.GenerateContentConfig(tools=sdk_tools),
        )

        class _FakeApiClient:
            def __init__(self, vertexai: bool) -> None:
                self.vertexai = vertexai
                self._api_client = self

        for converter, is_vertex in (
            (_GenerateContentParameters_to_mldev, False),
            (_GenerateContentParameters_to_vertex, True),
        ):
            body = converter(_FakeApiClient(is_vertex), params.model_dump(exclude_none=True))
            encoded = _common.encode_unserializable_types(body)
            raw_fd = encoded["tools"][0]["functionDeclarations"][0]
            fd_wire = (
                raw_fd.model_dump(exclude_none=True, by_alias=True, mode="json")
                if hasattr(raw_fd, "model_dump")
                else raw_fd
            )
            assert "parametersJsonSchema" in fd_wire
            assert "parameters" not in fd_wire
            wire_params = fd_wire["parametersJsonSchema"]["properties"]["params"]
            assert wire_params["type"] == "object"
            assert wire_params["additionalProperties"] is True
            assert "properties" not in wire_params
