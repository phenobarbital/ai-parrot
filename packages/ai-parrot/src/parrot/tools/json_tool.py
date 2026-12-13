"""Serialize JSON data using a tool schema compatible with strict function calling."""

import json
from typing import Annotated, Any, Dict, Union, List
from pydantic import BaseModel, Field, WithJsonSchema
from parrot.tools.abstract import AbstractTool, ToolResult
from datamodel.parsers.json import JSONContent


class ToJsonArgs(BaseModel):
    """Advertise JSON text while accepting legacy Python containers at runtime."""

    # Free-form dicts and List[Any] cannot be expressed as strict OpenAI objects
    # and array items. JSON text preserves arbitrary keys and nested values.
    data: Annotated[Union[str, Dict[str, Any], List[Any]], WithJsonSchema({"type": "string"})] = Field(
        ...,
        description="Data to convert to JSON. Send objects and arrays as a JSON-encoded string; plain text is also accepted.",
    )


class ToJsonTool(AbstractTool):
    """
    Tool to convert data to JSON using datamodel.parsers.json.
    """

    name = "to_json"
    description = "Converts input data to JSON format."
    args_schema = ToJsonArgs

    async def _execute(self, data: Any, **kwargs: Any) -> ToolResult:
        """Serialize containers or text, decoding JSON object/array strings first."""
        try:
            if isinstance(data, str):
                try:
                    decoded = json.loads(data)
                except json.JSONDecodeError:
                    pass
                else:
                    if isinstance(decoded, (dict, list)):
                        data = decoded
            json_lib = JSONContent()
            result = json_lib.dumps(data)
            return ToolResult(result=result, status="success")
        except Exception as e:
            self.logger.error(f"Error converting to JSON: {e}")
            return ToolResult(status="error", error=str(e), result=None)
