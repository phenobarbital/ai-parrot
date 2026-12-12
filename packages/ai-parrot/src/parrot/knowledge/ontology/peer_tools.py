"""The "Roost" toolkit factory: governed peer consultation for OntologyAgent (FEAT-1009)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Optional

from parrot.knowledge.ontology.guarded_tools import SourceUnavailable, ToolBuildRequest, ToolkitFactory
from parrot.roost.endpoint import RoostEndpoint
from parrot.roost.peers import PeerToolkit

PEER_SCOPE_KEY = "peers"


def peer_toolkit_factory(endpoint: Callable[[], Optional[RoostEndpoint]], *, timeout: float = 60.0) -> ToolkitFactory:
    """ToolkitFactory for the toolkit name "Roost": a per-turn PeerToolkit over the shared endpoint.

    Args:
        endpoint: Returns the agent's Roost endpoint (or None); called on every turn.
        timeout: Seconds ask_peer waits for an answer.

    Returns:
        An async factory; it raises SourceUnavailable when there is no endpoint or no registry.
    """

    async def factory(request: ToolBuildRequest) -> PeerToolkit:
        """Build the turn-scoped toolkit from graph-policy peer scopes.

        Args:
            request: Tool build request whose policy scopes constrain peer names and capabilities.

        Returns:
            A peer toolkit bound to the currently hosted endpoint.

        Raises:
            SourceUnavailable: When the agent has no hosted endpoint or registry.
        """
        current = endpoint()
        if current is None or current.registry is None:
            raise SourceUnavailable("peer consultation is not available")
        allowed = sorted(
            {pattern for policy in request.policies.values() for pattern in policy.scope.get(PEER_SCOPE_KEY, [])}
        )
        return PeerToolkit(current, allowed_peers=allowed, timeout=timeout)

    return factory
