---
id: F013
query_id: Q007
type: wiki_related
intent: "Neighbours of the Roost endpoint: who references or constructs it."
executed_at: 2026-12-11T01:28:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FW-005]
---

# F013 — Roost scope (one trust domain), carriers, and who builds an endpoint today

## Summary

`wikitoolkit related file:packages/ai-parrot/src/parrot/roost/endpoint.py` lists only **test files** as inbound
references (core `tests/roost/*` and two `ai-parrot-integrations` Matrix tests) plus the package directory — no
bot, mixin, manager or handler module references the endpoint. The wiki pages `wiki/mcp/roost/README.md` and
`wiki/mcp/roost/carriers.md` and the FEAT-747 spec (`sdd/specs/local-inter-agent.spec.md`) add: Roost is scoped to
"one trust domain" / "the same deployment"; there are four carriers (`in_process`, `same_host`, `network`,
`matrix`); the A2A surface is an explicit FEAT-747 non-goal; the only production wiring is an opt-in
`roost_endpoint_factory` on `MatrixCrewTransport` (FEAT-827), whose wake (`MatrixCrewAgentWrapper.handle_roost_wake`)
serves addressed `query` messages by running the agent and replying with `inform`. An addressed `query` therefore
costs an **LLM turn on the receiver** (`WAKE_LLM`), while a `request` runs a deterministic tool (`RUN_TOOL`).

## Citations

- path: `packages/ai-parrot/src/parrot/roost/endpoint.py`
  lines: null
  symbol: `RoostEndpoint` (inbound references)
  wiki_page_id: `file:packages/ai-parrot/src/parrot/roost/endpoint.py` (related)
  excerpt: |
    ← [file:packages/ai-parrot/tests/roost/test_agent_tool_roost.py] (references)
    ← [file:packages/ai-parrot/tests/roost/test_endpoint.py] (references)
    ← [file:packages/ai-parrot/tests/roost/test_query_trace.py] (references)
    ← [file:packages/ai-parrot-integrations/tests/test_matrix_roost_ask_agent.py] (references)
    ← [file:packages/ai-parrot-integrations/tests/test_matrix_roost_wake.py] (references)
    ← [dir:packages/ai-parrot/src/parrot/roost] (contains)

- path: `sdd/specs/local-inter-agent.spec.md`
  lines: 30
  symbol: FEAT-747 Problem Statement
  excerpt: |
    Inside one trust domain, ai-parrot agents still talk to each other through serialized JSON text and an
    LLM turn on both ends. An agent that has been granted inter-agent communication should be able to look
    up who can answer, call them, and receive a typed result it can use directly, with an LLM turn only
    where a decision is needed.

- path: `sdd/specs/local-inter-agent.spec.md`
  lines: 45
  symbol: FEAT-747 G5 — Inter-agent grant
  excerpt: |
    Granted per agent by configuration with a capability-pattern scope (`hr.*`, `*`); a deterministic gate
    the model never sees. [...] locality changes transport, not policy.

- path: `sdd/specs/local-inter-agent.spec.md`
  lines: 52-63
  symbol: FEAT-747 Non-Goals
  excerpt: |
    - Redefining anything FEAT-746 owns: the Squawk envelope, Cap'n Proto RPC, [...] catalog tools
      (`list`/`mount`/`unmount`/`search`/`find`), capability policy gate, Biscuit tokens, served ledger. Roost **consumes** them.
    - A2A JSON-RPC client/server, `A2AMeshDiscovery`, `A2AProxyRouter` — the external surface; adapters come from FEAT-746.
    - A new server (`ai-parrot-server`) surface: no HTTP handler ships in v0 [...]

- path: `sdd/specs/local-inter-agent.spec.md`
  lines: 82
  symbol: FEAT-747 §2 — `RoostToolkit` origin-tool mapping
  excerpt: |
    The LLM never emits a performative. It calls a tool; **`RoostToolkit`** maps the origin tool to the act
    (`report` → `inform`, mounted capability tool → `request`, `ask_agent`/`AgentTool` → `query`,
    `call_for_proposals` → `cfp`, `watch` → `subscribe`, generic `send` with a four-value enum).

- path: `sdd/specs/local-inter-agent.spec.md`
  lines: 247, 525
  symbol: `Locality` / locality classification
  excerpt: |
    IN_PROCESS = 0; SAME_HOST = 1; SAME_NETWORK = 2; REMOTE = 3
    """IN_PROCESS for a local entry on the same registry; SAME_HOST when host_id matches; SAME_NETWORK for NETWORK/MATRIX carriers; REMOTE for a2a/squawk."""

- path: `wiki/mcp/roost/README.md`
  lines: 7-9, 26-29
  symbol: Roost overview / Gating
  excerpt: |
    **Roost** (FEAT-747) is the local sub-protocol agents in the same deployment use to talk to each other
    the serving endpoint resolves authority from `auth_token` when present, else from the serialized
    `PermissionContext`; with neither, PBAC fails closed.

- path: `wiki/mcp/roost/carriers.md`
  lines: 3-11
  symbol: carriers table
  excerpt: |
    Roost has four carriers (`CarrierKind`): `in_process`, `same_host`, `network` and `matrix`.
    | in-process | agents in one process | objects passed by reference, including the `PermissionContext` |
    | network (event bus) | agents on the same network | handle or serialized typed object, never JSON text in `body` |

- path: `wiki/mcp/roost/carriers.md`
  lines: 21-29
  symbol: Delivery model (FEAT-828)
  excerpt: |
    `RoostEndpoint._on_message` does the protocol work inline [...] and hands the two execution branches
    (`WAKE_LLM`, `RUN_TOOL`) to `_spawn_turn`, a tracked background task.
    Two turns for the same agent may now run concurrently [...] no per-endpoint cap is applied.

- path: `wiki/mcp/roost/carriers.md`
  lines: 33-36
  symbol: Network bus configuration
  excerpt: |
    configured through `PARROT_ROOST_BUS_URL` and `PARROT_ROOST_BUS_PREFIX` [...] Both the serialized
    `PermissionContext` and `auth_token` travel on this carrier.

- path: `wiki/mcp/roost/carriers.md`
  lines: 47-76
  symbol: Matrix crew wiring (FEAT-827) — the endpoint construction recipe
  excerpt: |
    `MatrixCrewTransport` does not build Roost endpoints by itself. Pass a `roost_endpoint_factory` [...]
    config = RoostAgentConfig(grant=InterAgentGrant(scopes=[...]))  # who this agent may ask
    return RoostEndpoint(agent_name=agent_name, config=config, engine=engine, wake=wake,
        dispatcher=GatingDispatcher(self_name=agent_name, config=config, engine=engine,
                                    handlers=HandlerRegistry(), grant=GrantPolicy()),
        carriers={CarrierKind.IN_PROCESS: shared_carrier}, tool_manager=tool_manager)
    - `wake` is that agent's `MatrixCrewAgentWrapper.handle_roost_wake`. It serves addressed `query`
      messages only, runs the agent [...] and answers with `inform` (answer text + `tokens`) or a typed `failure`
    - Everything else — engine, carriers, grants, ledger, permission context — is the integrator's choice.

## Notes

- There is **no carrier for `Locality.REMOTE`**: the four `CarrierKind`s stop at network/matrix, and the spec text
  classifies `a2a`/`squawk` registry entries as `REMOTE`. Combined with FW-004, remote reach in Roost today means
  "mount via the satellite", not "send a performative". Whether `send`/`query` to a REMOTE entry fails, and how,
  is for the codebase lane.
- The endpoint is long-lived (it subscribes on carriers and holds conversation state, a ledger and background
  turns via `start()`/`stop()`), while FEAT-1007's `ToolkitFactory` must return a **request-owned** toolkit
  (FW-002). So a `Roost` factory can build a per-turn `RoostToolkit`, but the `RoostEndpoint` it wraps must be
  owned by the agent (built in `configure()`, stopped at shutdown), not by the turn.
- The wake recipe is Matrix-specific (`handle_roost_wake` lives in `ai-parrot-integrations`); a generic
  bot-level wake that answers a `query` by running `bot.ask()` under the caller's authority is not documented
  in the wiki.
- carriers.md line 75-76 still lists the onward-call timeout (`issue:a409d14b8130`) as a "Known limit" while lines
  21-27 say FEAT-828 fixed it — the page contradicts itself; the FEAT-828 text is the newer one.
- [cross-lane: type=grep, intent=confirm `RoostEndpoint(` is constructed nowhere outside tests and the matrix crew factory seam (plan Q013)]
- [cross-lane: type=read, intent=MatrixCrewAgentWrapper.handle_roost_wake — does it bind msg.permission_context before running the agent (gap 4)]
