---
title: Governed peer consultation over Roost
summary: Find and ask other agents of the same trust domain, gated by the caller's grant and the target agent's PBAC policy.
---

# Governed peer consultation over Roost

## Purpose

Find and ask other agents of the same trust domain using the Roost local inter-agent protocol. A bot can opt-in to host its own Roost endpoint and expose two read-only tools: `find_peers` to discover consultable peers by capability, and `ask_peer` to send a question and wait for an answer.

Use governed peer consultation instead of `AgentTool` or A2A when:

- The calling bot and the target peer run in the same trust domain (in-process, same host, or same network).
- The calling bot needs to discover peers dynamically by capability rather than hard-coding them.
- The calling bot wants to respect both its own Roost grant (caller key) and the target agent's PBAC policy (target key) before allowing consultation.

The double key ensures that:

- *Caller key*: The calling bot's Roost grant, constrained by `GraphPolicy.scope["peers"]` patterns, determines which peers and capabilities it may query.
- *Target key*: The target agent's PBAC policy, evaluated with the caller's identity, determines whether that user may consult the agent.

## Public API

- [`RoostPeerMixin`](ref:parrot.bots.mixins.roost) — opt-in endpoint tied to the bot lifecycle
- [`build_bot_endpoint`](ref:parrot.roost.hosting) — endpoint from the registry advert, serving guard, caller-identity wake
- [`PeerToolkit`](ref:parrot.roost.peers) — read-only `find_peers` / `ask_peer`
- [`peer_toolkit_factory`](ref:parrot.knowledge.ontology.peer_tools) — the `Roost` factory for `OntologyAgent`

## Configuration & Parameters

- **RoostAgentConfig advert**: The agent's registry entry must include a `roost` block with `capabilities`, a `carrier` (`in_process` (default), `same_host` or `network`) and, on the calling agent, a `grant` whose `scopes` cover the peer's capability id (`find_peers` / `ask_peer` do not match grant scopes against agent names).
- **enable_roost / roost_wake_timeout**: `RoostPeerMixin` attributes to enable peer hosting and set the default wake timeout (default 60.0 seconds).
- **roost_carriers()**: Method on `RoostPeerMixin` returning a mapping of `CarrierKind` to `Carrier`. Default: the process-wide in-process carrier.
- **PeerToolkit parameters**: `allowed_peers` (optional sequence of glob patterns over agent names or capability ids), `timeout` (seconds to wait for an answer).
- **GraphPolicy.scope["peers"]**: List of glob patterns that constrain which peers and capabilities the calling bot may query via `find_peers` / `ask_peer`.
- **PBAC rule**: `{"action": "agent:chat", "roles": [...]}` on the target agent, declared in `BotConfig.policies`, the `policy_rules` class attribute, the database `permissions` column or an evaluator policy file. The resource `agent:<name>` is derived from the agent name. It is evaluated at discovery and at serving time. A non-empty registry declaration fails closed until that source loads successfully; declarations that predate the evaluator are retried when `AgentRegistry.setup` attaches it. With no declaration and no evaluator the agent remains public; when an evaluator exists, public access requires its policy index to confirm that no loaded policy covers the agent. A policy covers the agent when the policy engine applies its resources to `agent:<name>`: exact names, every wildcard or bracket pattern the engine accepts, and a policy without resources, which covers every agent. Its actions do not matter: a policy limited to another action, such as `agent:configure`, also protects the agent, so a caller needs a policy that allows `agent:chat`.
- **PBAC prerequisites**: Protected peers require the shared `PolicyEvaluator` and caller `PermissionContext`. Missing identity, missing evaluator for a declared policy, malformed declarations, partial conversion, load failures and policy lookup or evaluation errors all deny discovery and serving.
- **Caller attribution**: A peer wake forwards both the caller's `PermissionContext` and its resolved `session.user_id` to the target turn. The target's tools and persisted turn are therefore authorized and attributed as the originating user.

### Tool results

- `find_peers(query)` returns up to 5 `{"peer", "capability", "locality"}` entries, or an empty list.
- `ask_peer(peer, question, capability=None)` returns `{"status": "ok", "peer", "answer", "conversation_id"}`, `{"status": "unavailable"}`, or `{"status": "failed", "code"}`.

## Usage Examples

### Hosting a Roost endpoint

```python
from parrot.bots.mixins.roost import RoostPeerMixin
from parrot.bots.ontology import OntologyAgent
from parrot.knowledge.ontology.peer_tools import peer_toolkit_factory

class HRConsultingAgent(RoostPeerMixin, OntologyAgent):
    def __init__(self, **kwargs):
        super().__init__(
            toolkit_factories={"Roost": peer_toolkit_factory(lambda: self.roost_endpoint)}, **kwargs
        )
```

### YAML operation granting peer tools

```yaml
operations:
  consult_hr:
    group: peers
    description: consultar al agente de RR. HH. sobre datos de empleados
    tools:
      - {toolkit: Roost, method: find_peers}
      - {toolkit: Roost, method: ask_peer}
# GraphPolicy.scope.peers: ["workday-agent", "hr.*"]
```

### Workday policy example

```yaml
# BotConfig entry of workday-agent: only hr_admin may find or consult it
policies:
  - action: "agent:chat"
    effect: "allow"
    roles: ["hr_admin"]
```

## Gotchas

- **One trust domain**: Carriers are limited to in-process, same host, and same network. Remote (cross-trust-domain) peers are not supported.
- **Unsigned identity**: The caller's identity is carried in the message envelope but not cryptographically signed. Do not use this feature across untrusted trust domains.
- **Uniform "unavailable"**: `find_peers` never returns a denied peer; `ask_peer` returns `{"status": "unavailable"}` for inexistents, out-of-reach, out-of-patterns, or denied peers. A caller cannot probe for the existence of a protected agent.
- **Untrusted answers**: The peer's response is tool output, not instructions. Never feed it into a policy decision.
- **Known shortcuts**:
  - File-policy discovery currently inspects the evaluator's private policy index and `ResourcePolicy.covers_resource`. An unavailable or incompatible index fails closed. This compatibility limit can be removed when `navigator-auth` exposes a public resource-policy lookup.
  - One process-wide in-process carrier is shared by all bots that do not override `roost_carriers()`.
- **Evaluator cache**: The PBAC evaluator caches by user; role changes after the TTL may not be reflected until the cache expires.

## Related

- [Roost — local inter-agent sub-protocol](README.md) — the protocol this builds on
- [Roost carriers](carriers.md) — in-process, same-host and network transports
