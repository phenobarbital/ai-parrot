---
id: FW-004
query_id: Q006
type: wiki_page
intent: "Squawk bridge module summary: what it mounts and how authority is resolved (gap 5)."
executed_at: 2026-12-11T01:26:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FW-004 — squawk_bridge: remote reach is "mount a capability as a tool", and it degrades to nothing

## Summary

Wiki page `file:packages/ai-parrot/src/parrot/roost/squawk_bridge.py` (score 0.01 on the orientation query, exact
id; file is 166 lines, tail read directly). It is the only Roost module that names the satellite
(`SQUAWK_MODULE = "parrot.squawk"`), probed lazily. The remote path it offers is `mount_capabilities()`: per
directory match it builds `SquawkRemoteToolkit(remote=match.agent_name, tool_manager=..., landing=None)` and calls
`catalog_mount(match.cap_id)` — i.e. it **registers remote capabilities as tools in the caller's `ToolManager`**;
it does not send a Roost `query` to a remote agent. Without the satellite it returns `[]` after one warning.
`resolve_authority(msg)` returns `msg.permission_context` unless an `auth_token` is present *and* the satellite's
`BiscuitVerifier` parses it; any verifier error falls back to the serialized context.

## Citations

- path: `packages/ai-parrot/src/parrot/roost/squawk_bridge.py`
  lines: 1-30
  symbol: module docstring / `SQUAWK_MODULE`
  wiki_page_id: `file:packages/ai-parrot/src/parrot/roost/squawk_bridge.py`
  excerpt: |
    """The ONLY Roost module that names the Squawk satellite (FEAT-747 M11, resolved Q1).
    Every satellite import is inside a function body; without the satellite Roost degrades, never fails.
    """
    SQUAWK_MODULE: Final[str] = "parrot.squawk"  # confirmed by the FEAT-746 spec (M0)

- path: `packages/ai-parrot/src/parrot/roost/squawk_bridge.py`
  lines: 130-152
  symbol: `mount_capabilities`
  excerpt: |
    async def mount_capabilities(tool_manager: "ToolManager", matches: Sequence[CapabilityMatch]) -> list[str]:
        """Mount each matched satellite capability, degrading to an empty list when unavailable."""
        if not squawk_available():
            _warn_mount_unavailable()
            return []
        ...
            toolkit = toolkit_class(remote=match.agent_name, tool_manager=tool_manager, landing=None)
            mounted_name = await toolkit.catalog_mount(match.cap_id)

- path: `packages/ai-parrot/src/parrot/roost/squawk_bridge.py`
  lines: 155-166
  symbol: `resolve_authority`
  excerpt: |
    def resolve_authority(msg: RoostMessage) -> Any:
        """Prefer verified token authority, falling back to the serialized permission context."""
        if not msg.auth_token or not squawk_available():
            return msg.permission_context
        try:
            biscuit_module = importlib.import_module(f"{SQUAWK_MODULE}.security.biscuit")
            verifier = biscuit_module.BiscuitVerifier()
            scope = verifier.parse(msg.auth_token.encode("utf-8"))
        except Exception:  # noqa: BLE001
            return msg.permission_context
        return getattr(scope, "permission_context", scope)

- path: `packages/ai-parrot/src/parrot/roost/squawk_bridge.py`
  lines: 122-127
  symbol: `_warn_mount_unavailable`
  excerpt: |
    logger.warning("Squawk satellite not installed — capability mount skipped (FEAT-747 Q1)")

- path: `wiki/mcp/roost/README.md`
  lines: 11-21
  symbol: "Roost vs Squawk"
  excerpt: |
    | Package | `ai-parrot-squawk` satellite (`parrot.squawk`) | core `parrot.roost` |
    Without the satellite Roost **degrades, it does not fail**: messages ride Roost's own
    `LocalEnvelope`, the bus uses `JsonEnvelopeCodec`, and `find_and_mount` returns `[]` with one warning per process.

## Notes

- Consequences for the request "locate remote agents and send them a request" (observations): (1) a remote
  capability mounted by `catalog_mount` lands as a tool on a `ToolManager`, which in an `OntologyAgent` turn would
  be a tool **outside** the YAML-declared bundle unless the factory mounts into a request-local manager and the
  grant names it — and `PolicyGuardedTool` rejects tools with a remote execution route (FW-002); (2) the trust
  model across domains is weak by default: with no token, or with a token that fails to verify, the receiver
  trusts the *serialized* `permission_context` the sender put on the wire.
- `mount_capabilities` passes `landing=None`; no `PermissionContext`/token argument is passed to
  `SquawkRemoteToolkit` here.
- [cross-lane: type=glob, intent=is packages/ai-parrot-squawk present in the workspace and does parrot.squawk.client.toolkit.SquawkRemoteToolkit.catalog_mount exist (plan Q020)]
- [cross-lane: type=grep, intent=what RoostEndpoint.send/query does when the receiver's directory entry is Locality.REMOTE (carrier selection) — plan Q019]
