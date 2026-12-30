"""Session-scoped MCP configuration for AgentTalk.

A server name alone references a host configuration. Resolve it only after
authorization, never copying the resolved credentials into the session.
"""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, ValidationError, field_validator

from parrot.tools.spec import agent_tooling_ref

Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}$")]


class SessionServer(BaseModel):
    """Allow only public endpoints or opaque host names and tool selectors."""

    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True, frozen=True)

    name: Identifier
    url: str | None = None
    allowed_tools: list[Identifier] | None = None
    blocked_tools: list[Identifier] | None = None

    @field_validator("url")
    @classmethod
    def public_endpoint(cls, value: str | None) -> str | None:
        """Require a standard HTTPS endpoint. Custom paths can carry tokens, so use a host reference."""
        if value is None:
            return None
        parsed = HttpUrl(value)
        if (
            parsed.scheme != "https"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query is not None
            or parsed.fragment is not None
            or parsed.path.rstrip("/") not in ("", "/mcp", "/sse", "/events")
            or "@" in value
            or any(char.isspace() for char in value)
        ):
            raise ValueError("Unsafe MCP endpoint")
        return str(parsed)


class _Document(BaseModel):
    """Strictly revalidate the entire document after each Navigator load."""

    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    version: Literal["v1"]
    scope: str
    servers: list[SessionServer]


def session_mcp_key(session: Any, agent: Any, user_id: str | None, tenant: str | None) -> str | None:
    """Bind the document to Navigator's own session ID and the server-resolved principal and agent."""
    session_id = getattr(session, "session_id", None)
    ref = agent_tooling_ref(agent)
    if not session_id or not user_id or not ref:
        return None
    identity = json.dumps([session_id, tenant, str(user_id), str(ref)], separators=(",", ":"))
    return "parrot:mcp:" + hashlib.sha256(identity.encode()).hexdigest()


def requested_servers(data: dict[str, Any]) -> list[SessionServer] | None:
    """Read both PATCH shapes without mutation. Nested wins, omission preserves, [] clears."""
    config = data.get("tool_config")
    source = config if isinstance(config, dict) and "mcp_servers" in config else data
    if "mcp_servers" not in source:
        return None
    raw = source["mcp_servers"]
    if isinstance(raw, list):
        try:
            servers = [SessionServer.model_validate(item) for item in raw]
            return list({server.name: server for server in servers}.values())
        except ValidationError:
            pass
    # Do not expose a Pydantic error containing raw request data, even as a chained exception.
    raise ValueError("Invalid MCP configuration. Use public HTTPS endpoints or named host configurations.")


def read_servers(session: Any, key: str | None) -> list[SessionServer]:
    """Ignore missing, stale, malformed, or foreign documents as a unit."""
    if not key or key not in session:
        return []
    try:
        document = _Document.model_validate(session[key])
    except ValidationError:
        return []
    servers = document.servers
    if document.scope != key or len({entry.name for entry in servers}) != len(servers):
        return []
    return servers


def write_servers(session: Any, key: str, updates: list[SessionServer] | None) -> None:
    """Merge by server name and reassign the complete value to trigger Navigator change tracking."""
    if updates is None:
        return
    merged = {server.name: server for server in read_servers(session, key)} if updates else {}
    merged.update({server.name: server for server in updates})
    document = _Document(version="v1", scope=key, servers=list(merged.values()))
    session[key] = document.model_dump(mode="json", exclude_none=True)
