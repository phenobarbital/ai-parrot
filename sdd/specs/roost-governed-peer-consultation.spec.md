---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-integrations]
tags: [roost, ontology-agent, inter-agent, pbac, governance]
docs:
  policy: required
  pages: [wiki/mcp/roost/governed-peer-consultation.md]
  api_modules: [parrot.roost.hosting, parrot.roost.peers, parrot.knowledge.ontology.peer_tools]
---

# Feature Specification: Consulta gobernada a agentes peer vía Roost

**Feature ID**: FEAT-1009
**Date**: 2026-12-11
**Author**: Jesus Lara
**Status**: approved
**Target version**: next minor

---

## 1. Motivation & Business Requirements

### Problem Statement

Un `OntologyAgent` (FEAT-1007) debe poder encontrar otros agentes por capacidad y consultarles
información sin declararlos como tool ni usar A2A. Roost (FEAT-747) ya tiene el directorio, el
protocolo y la identidad del usuario en el mensaje, pero:

- ningún código de producción construye un `RoostEndpoint`;
- `RoostToolkit.send` solo alcanza peers in-process y expone `request` / `inform` / `subscribe`;
- el receptor LLM se despierta sin la identidad del usuario;
- la exposición por roles de un agente (PBAC sobre `agent:<nombre>`) solo se aplica con un request
  HTTP: por Roost, un agente restringido —el caso Workday— sería visible y respondería a cualquiera;
- fuera del proceso, el codec serializa la identidad como un `str()` con pérdida, así que un peer de
  red no puede saber quién pregunta.

### Goals

- **G1** — Cualquier bot puede, por opt-in, montar su propio `RoostEndpoint` a partir del
  `RoostAgentConfig` con el que está registrado, y arrancarlo y detenerlo con su ciclo de vida.
- **G2** — Un toolkit de solo consulta con dos tools: buscar peers por capacidad y preguntar a un peer.
- **G3** — Doble llave. *Llave del llamante*: el grant de Roost del agente, acotado por turno con los
  patrones que la policy ontológica concede (nombres de agente y capacidades). *Llave del destino*: la
  policy PBAC del agente destino, evaluada con la identidad del usuario al buscar y otra vez al servir.
- **G4** — El peer despertado ejecuta su turno con la identidad del usuario que originó la consulta.
- **G5** — Alcance de un dominio de confianza: carriers in-process, mismo host y red. Lo inalcanzable
  no se ofrece.
- **G6** — `OntologyAgent` recibe el toolkit como una fábrica más de FEAT-1007, sin cambiar su esquema.

### Non-Goals (explicitly out of scope)

- La superficie A2A y `AgentTool` ("B como tool de A").
- El esquema de FEAT-1007 (`ToolGrant` / `OperationDef` / `GovernanceDef`) y la clase `OntologyAgent`.
- El transporte Matrix crew, su `RoostEndpointFactory` y `handle_roost_wake`.
- El contenido del satélite `ai-parrot-squawk`.
- El comportamiento del PBAC en las rutas HTTP existentes (incluido su fail-open).
- `RoostToolkit` (se conserva tal cual para sus usuarios actuales).
- Deferred: consulta a agentes `Locality.REMOTE` entre dominios de confianza — lo justificaría el
  cliente squawk (o un carrier A2A) con verificación de token; hoy la identidad viaja sin firmar.
- Deferred: sección `delegates:` / `peers:` de primera clase en el YAML ontológico — lo justificaría
  un segundo agente que repita el patrón de operación.
- Deferred: performativa `request` (ejecutar una capacidad en el peer) desde un agente gobernado — lo
  justificaría un modelo de tools con escritura en FEAT-1007.
- Deferred: Contract Net, `report`, `watch` y `subscribe` desde el turno gobernado — lo justificaría
  un caso de uso que necesite negociación o streams.
- Deferred: política por capacidad individual en el lado destino — lo justificaría un agente que
  exponga capacidades con audiencias distintas; este corte protege al agente completo.
- Deferred: consulta a peers `deterministic` (traducir la pregunta a un request estructurado) — lo
  justificaría un peer sin LLM que deba responder; este corte solo ofrece peers `llm_backed`.
- Deferred: registro automático de la fábrica `Roost` dentro de `OntologyAgent` — lo justificaría que
  FEAT-1007 esté construido y un segundo agente la registre a mano.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:ca2de6041d45f74aa951c6594b74a12a5b5433b4e43128cfe2b9bb86c1f6fd98 evaluation_digest=sha256:7b4fb6d89d36beb078f20458db0a0f14aebd55389aa66b3fe3fed7096c8a6ba3 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Cuatro piezas en core y una fábrica para el agente ontológico.

1. **Hosting** (`parrot/roost/hosting.py`, `parrot/bots/mixins/roost.py`). `RoostPeerMixin` construye
   en `configure()` un `RoostEndpoint` con el mismo `RoostAgentConfig` que el registro tiene para ese
   nombre de agente (una sola fuente del grant), lo arranca, lo publica en `self.roost_endpoint` (el
   atributo que `AgentTool` ya busca) y lo detiene en `shutdown()`. Sin anuncio Roost en el registro,
   el mixin no monta nada y lo registra en el log.
2. **Servicio con identidad**. El endpoint recibe un `serve_guard` opcional que se evalúa antes de
   despertar al LLM. El guard del hosting rechaza si el mensaje no trae un `PermissionContext` o si la
   policy PBAC del agente servido deniega a ese usuario. El wake de core ejecuta
   `agent.ask(prompt, permission_context=<identidad del llamante>)`.
3. **Consulta** (`parrot/roost/peers.py`). `PeerToolkit.find_peers` y `PeerToolkit.ask_peer`. Resuelve
   dirección y carrier desde el registro, fija timeout, saltos, `trace_id` y `conversation_id`, y
   devuelve fallos tipados. Solo ofrece peers `llm_backed`, no `REMOTE`, cuyo carrier esté configurado
   en el endpoint, dentro de los patrones permitidos y que la policy del destino permita ver.
4. **Identidad en la red**. El codec serializa el `PermissionContext` como un diccionario y lo
   reconstruye al decodificar, para que los carriers de mismo host y red lleven usuario, tenant y roles.
5. **Fábrica ontológica** (`parrot/knowledge/ontology/peer_tools.py`). Una `ToolkitFactory` de
   FEAT-1007 que devuelve un `PeerToolkit` por turno sobre el endpoint compartido, con los patrones
   tomados de `GraphPolicy.scope["peers"]` de las policies que conceden el toolkit.

**Reglas de autorización (normativas)**

- *Llave del llamante.* `find_peers` devuelve solo coincidencias que el grant de Roost del agente
  cubre **y** cuyo nombre de agente o id de capacidad casa (`fnmatch`) con algún patrón permitido.
  `ask_peer` exige lo mismo. Con `allowed_peers=None` (bot no ontológico) solo aplica el grant; con
  una lista vacía no se permite nada.
- *Grant por nombre o por capacidad.* `RoostEndpoint.query` acepta un `capability` opcional: autoriza
  si el grant cubre el nombre del receptor, o si cubre `capability` y el registro confirma que el
  receptor la anuncia. Sin registro, un `capability` no autoriza.
- *Llave del destino.* La acción evaluada es `agent:chat` sobre `agent:<nombre>`, la misma que usa el
  chat HTTP, de modo que una sola policy protege ambas entradas.
  - Agente sin policy registrada: visible y consultable (decisión del usuario).
  - Agente con policy: se evalúa con la identidad del usuario. Sin identidad, sin evaluador o si la
    evaluación lanza una excepción: **denegado** (decisión del usuario: fail-closed si hay policy).
- *Sin fuga de existencia.* Un agente denegado no aparece en `find_peers`. `ask_peer` devuelve el
  mismo resultado `unavailable` para un peer inexistente, fuera de alcance, fuera de los patrones o
  denegado. El rechazo del lado servidor usa el texto fijo `not available`.
- *Solo lectura.* El toolkit no expone ninguna otra performativa. La respuesta del peer es salida de
  tool no confiable: nunca alimenta una decisión de policy.
- *Ejecución local.* Las dos tools corren en el proceso del llamante, sin ruta de ejecución remota;
  el Non-Goal "sin ejecutores remotos" de FEAT-1007 se mantiene. El trabajo del peer lo gobierna el peer.

Forma en el YAML de FEAT-1007 (sin claves nuevas):

```yaml
operations:
  consult_hr:
    group: peers
    description: consultar al agente de RR. HH. sobre datos de empleados
    tools:
      - {toolkit: Roost, method: find_peers}
      - {toolkit: Roost, method: ask_peer}
# GraphPolicy.scope.peers: ["workday-agent", "hr.*"]            -> llave del llamante
# PBAC agent:workday-agent, action agent:chat, roles [hr_admin]  -> llave del destino
```

### Component Diagram

```
OntologyAgent turn ──ToolkitFactory "Roost"──→ PeerToolkit(allowed_peers)
                                                   │ find_peers          │ ask_peer
                                                   ▼                     ▼
                          AgentRegistry.find_capability(viewer)   RoostEndpoint.query(capability)
                                   │ agent_access_allowed               │ carrier (in-process | shm | bus)
                                   ▼                                    ▼
                              PolicyEvaluator                 peer RoostEndpoint._serve_wake
                                                                        │ serve_guard → agent_access_allowed
                                                                        ▼
                                                    bot wake → agent.ask(permission_context=caller)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `RoostEndpoint` | modifies | parámetro `serve_guard`; `query(capability=)` |
| `AgentRegistry` | modifies | registra qué agentes tienen policy; `find_capability(viewer=, enforce_agent_policy=)` |
| `parrot.auth.agent_guard` | extends | `agent_access_allowed` evalúa desde un `PermissionContext` |
| `JsonCodec` (`roost/codec.py`) | modifies | ida y vuelta del `PermissionContext` |
| `AbstractBot.configure` / `shutdown` | extends | `RoostPeerMixin` (cooperativo, antes del bot en el MRO) |
| `AbstractToolkit` | extends | `PeerToolkit` |
| `AgentTool` | uses | lee `agent.roost_endpoint`, que el mixin ahora publica |
| FEAT-1007 `ToolkitFactory` / `ToolBuildRequest` / `SourceUnavailable` | uses | fábrica `Roost` |

### Data Models

```python
class PeerMatch(BaseModel):                 # lo que find_peers devuelve al LLM
    peer: str                               # nombre del agente
    capability: str
    locality: str                           # "in_process" | "same_host" | "same_network"
```

No hay otros modelos nuevos. Los resultados de `ask_peer` son diccionarios con `status`.

### New Public Interfaces

```python
from parrot.bots.mixins.roost import RoostPeerMixin
from parrot.roost.peers import PeerToolkit
from parrot.knowledge.ontology.peer_tools import peer_toolkit_factory

class HRConsultingAgent(RoostPeerMixin, OntologyAgent):
    def __init__(self, **kwargs):
        super().__init__(
            toolkit_factories={"Roost": peer_toolkit_factory(lambda: self.roost_endpoint)}, **kwargs
        )
```

---

## 3. Module Breakdown

### Approved review repair (2026-12-11)

The owner approved the corrected policy contract for `fixgroup:1e42f591e939` after review.
This amendment supersedes the original successful-load-only policy record and file-policy bypass
in M1, including contrary instructions in already-completed original tasks.

- Agent-targeting policies loaded from files protect discovery and serving, including wildcard
  resources, explicit denies and role/group allowlists. Public access requires a confirmed absence
  of agent-targeting policy, not merely a failed subject match. Policy lookup errors deny.
- Non-empty class, config and DB declarations restrict the agent before parsing and loading.
  Missing evaluators, malformed declarations, partial conversion and load failures keep that source
  unready. Each declaration source is tracked independently; only its own successful registration
  clears its failure. No automatic replay of declarations is required by this repair.
- Add `AgentRegistry.agent_policy_ready(name)` and private per-source readiness state, and check
  them at both the discovery and serving boundaries. A permissive evaluator default or an unrelated
  allow policy cannot override a pending/failed declaration. Existing HTTP behavior stays unchanged.
- `make_bot_wake` forwards the resolved caller's user ID for valid `PermissionContext` values,
  retains turn persistence defaults and always resets its ContextVars.
- `clear_registry` clears declaration/readiness state without removing shared evaluator policies.
  Log evaluation exception class names without policy text, and document nested guard/wake/factory
  callbacks. Update the existing governed-peer-consultation wiki page to remove the repaired gaps.

Repair edit sites are existing functions in `auth/agent_guard.py`, `registry/registry.py`,
`roost/hosting.py` and the existing nested factory in `knowledge/ontology/peer_tools.py`.
The only new public symbol is `AgentRegistry.agent_policy_ready`; private policy-discovery and
source-readiness helpers are permitted inside the existing modules. No new dependency or module.
Existing test files may be extended: `tests/auth/test_agent_access_by_identity.py`,
`tests/registry/test_register_db_bot_policies.py`, `tests/roost/test_peer_policy_directory.py`,
`tests/roost/test_peer_consultation_flow.py`, `tests/roost/test_hosting.py`.
All paths above are under the existing `packages/ai-parrot/src/parrot/` or
`packages/ai-parrot/` roots respectively. Source contracts are reverified against feature HEAD
`41e0f0f56bd182c489dfb616fe7ca87647cca92b`, which already implements the original tasks.

Repair ladder: R5, modify existing M1/M4/M6/M7 implementations, approximately 120 source LOC;
reuse `PolicyIndex.all`, `ResourcePolicy.covers_resource`, `PolicyEvaluator.check_access`,
the registry's existing registration paths and the existing Roost callbacks. The four follow-up
tasks serialize shared files and preserve completed original-task evidence.

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Agent policy by identity | R7 | `to_eval_context` — verified: `packages/ai-parrot/src/parrot/auth/permission.py:240`; `PolicyEvaluator.check_access` (navigator-auth, `packages/ai-parrot/pyproject.toml:105`); `AgentRegistry.find_capability` — verified: `packages/ai-parrot/src/parrot/registry/registry.py:1676`. Nothing evaluates an agent policy without a request: Does NOT Exist `parrot.auth.agent_guard.agent_access_allowed` (query: `grep -rn "to_eval_context" packages/ai-parrot/src/parrot/auth/agent_guard.py packages/ai-parrot/src/parrot/registry/`) | G3, AC 3, AC 4, AC 5 | 1 function, 1 registry method, 2 parameters | ~70 |
| M2: Identity over the wire | R7 | `permission_userinfo` — verified: `packages/ai-parrot/src/parrot/auth/permission.py:219`; `JsonCodec._encode_permission_context` — verified: `packages/ai-parrot/src/parrot/roost/codec.py:120`. Nothing rebuilds the context: Does NOT Exist `PermissionContext.to_dict` (query: `grep -n "def to_dict" packages/ai-parrot/src/parrot/auth/permission.py`) | G4, G5, AC 8 | encode branch + decode helper | ~40 |
| M3: Endpoint serving guard and capability grant | R7 | `RoostEndpoint._serve_wake` — verified: `packages/ai-parrot/src/parrot/roost/endpoint.py:293`; `RoostEndpoint._refuse` — verified: `endpoint.py:340`; `GrantPolicy.allows` — verified: `packages/ai-parrot/src/parrot/roost/grant.py:24`. No host veto before a wake and no capability-based query grant: Does NOT Exist `RoostEndpoint.serve_guard` (query: `grep -n "serve_guard\|capability: Optional" packages/ai-parrot/src/parrot/roost/endpoint.py`) | G3, G4, AC 6, AC 10 | 1 ctor parameter, 1 query parameter, ~15 lines | ~25 |
| M4: Bot hosting | R7 | `RoostEndpoint.__init__` — verified: `endpoint.py:74`; `GatingDispatcher` — verified: `packages/ai-parrot/src/parrot/roost/gating.py:64`; `InProcessCarrier` — verified: `packages/ai-parrot/src/parrot/roost/carriers/inprocess.py:22`; `squawk_bridge.resolve_authority` — verified: `packages/ai-parrot/src/parrot/roost/squawk_bridge.py:155`; `BaseBot.ask(permission_context=)` — verified: `packages/ai-parrot/src/parrot/bots/base.py:1418`. Nothing in core builds an endpoint for a bot: Does NOT Exist `parrot.roost.hosting` (query: `grep -rn "RoostEndpoint(" packages/*/src`) | G1, G4, AC 1, AC 6, AC 7 | 3 functions, 1 mixin, 1 ContextVar | ~170 |
| M5: PeerToolkit | R7 | `AbstractToolkit` — verified: `packages/ai-parrot/src/parrot/tools/toolkit.py:232`; `RoostEndpoint.query` — verified: `endpoint.py:618`; caller pattern `AgentTool._execute_roost` — verified: `packages/ai-parrot/src/parrot/tools/agent.py:305`. `RoostToolkit.send` cannot be reused (in-process only, exposes writes): Does NOT Exist `parrot.roost.peers` (query: `grep -rn "find_peers\|ask_peer" packages/*/src`) | G2, G3, G5, AC 2, AC 3, AC 9, AC 10 | 1 toolkit, 2 tools, 1 model | ~140 |
| M6: Ontology toolkit factory | R7 | FEAT-1007 `ToolkitFactory` / `ToolBuildRequest` / `SourceUnavailable` — `sdd/specs/declarative-ontology-agent.spec.md:508-526` (not built yet). Does NOT Exist `parrot.knowledge.ontology.peer_tools` (query: `grep -rn "peer_toolkit_factory" packages/*/src`) | G6, AC 11 | 1 function | ~35 |
| M7: Documentation | R7 | `wiki/mcp/roost/README.md` (existing section). Does NOT Exist `wiki/mcp/roost/governed-peer-consultation.md` (query: `ls wiki/mcp/roost`) | AC 12 | 1 wiki page | 0 |

Totals: 7 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 7 · deferred 7 · est. new LOC 480

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | signatures, deny/allow table and action name fixed in §2 and the skeleton | — |
| M2 | yes | wire shape fixed in the skeleton | — |
| M3 | yes | two parameters, behaviour fixed | — |
| M4 | no | — | lifecycle ordering against `AbstractBot.configure` and carrier selection need judgement |
| M5 | yes | result shapes and the filtering order fixed in the skeleton | — |
| M6 | no | — | depends on FEAT-1007 symbols that are not built; the contract must be re-verified first |
| M7 | yes | page path and outline fixed in §10 | — |

### Module 1: Agent policy by identity
- **Path**: `packages/ai-parrot/src/parrot/auth/agent_guard.py`, `packages/ai-parrot/src/parrot/registry/registry.py`
- **Responsibility**: decide, without an HTTP request, whether an identity may consult an agent, and
  filter directory matches by that decision.
- **Depends on**: existing code only
- **Interface Skeleton**:
  ```python
  # auth/agent_guard.py  (modifies; new function next to enforce_agent_access — verified: agent_guard.py:172)
  PEER_ACTION = "agent:chat"

  def agent_access_allowed(
      evaluator: object | None,
      bot_name: str,
      context: "PermissionContext | None",
      *,
      has_policy: bool,
      action: str = PEER_ACTION,
  ) -> bool:
      """Whether `context` may consult agent `bot_name`. Never raises.

      has_policy False -> inspect the evaluator's resource policies before treating the agent as
      public. File-defined exact and wildcard agent policies are evaluated with the caller identity.
      No evaluator and no declared policy, or a confirmed absence of applicable policies, remains public.
      Policy discovery failures deny; never infer public access from an unmatched evaluation result.
      has_policy True  -> False when evaluator or context is None, when navigator-auth cannot be
      imported, or when building the EvalContext (to_eval_context — verified: permission.py:240) or
      evaluator.check_access(ctx=..., resource_type=ResourceType.AGENT, resource_name=bot_name,
      action=action, env=Environment()) raises; otherwise result.allowed. A denial is logged at
      WARNING with bot and user id only. enforce_agent_access is not changed."""

  # registry/registry.py  (modifies)
  class AgentRegistry:
      def has_agent_policy(self, name: str) -> bool:
          """True when non-empty policy rules were declared for agent `name` by
          _collect_and_register_policies (verified: registry.py:457) or register_db_bot_policies
          (verified: registry.py:546), including before setup or when parsing/loading fails.
          File policies are additionally detected by agent_access_allowed; this record is not an
          exhaustive list of policies loaded into the evaluator."""

      def agent_policy_ready(self, name: str) -> bool:
          """False while any declared policy source for `name` has not loaded successfully.

          No declarations is ready. Track class/config and DB sources independently: success for
          one source cannot clear a failure for another. Both find_capability's policy filter and
          make_serve_guard check readiness before calling agent_access_allowed. A declared loading
          failure denies even when the evaluator's default effect or another policy would allow.
          """

      def find_capability(
          self,
          query: str,
          *,
          caller: Optional[str] = None,
          limit: int = 5,
          include_remote: bool = True,                    # verified: registry.py:1682
          viewer: "PermissionContext | None" = None,
          enforce_agent_policy: bool = False,
      ) -> List[CapabilityMatch]:
          """Unchanged when enforce_agent_policy is False. When True, drop every match whose agent
          is not agent_policy_ready(match.agent_name), or fails
          agent_access_allowed(self.evaluator, match.agent_name, viewer,
          has_policy=self.has_agent_policy(match.agent_name)); the filter runs before ranking and
          the limit, so a denied agent never consumes a result slot."""
  ```

### Module 2: Identity over the wire
- **Path**: `packages/ai-parrot/src/parrot/roost/codec.py`
- **Responsibility**: carry the caller's `PermissionContext` across non-in-process carriers.
- **Depends on**: existing code only
- **Interface Skeleton**:
  ```python
  # roost/codec.py  (modifies)
  class JsonCodec:
      @staticmethod
      def _encode_permission_context(permission_context: Any) -> Any:   # verified: codec.py:120
          """A PermissionContext becomes {"__pctx__": 1, "user_id", "tenant_id", "roles" (sorted),
          "groups", "programs", "channel"}, from permission_userinfo (verified: permission.py:219).
          None, to_dict() objects and the lossy str fallback keep their current behaviour."""

      @staticmethod
      def _decode_permission_context(value: Any) -> Any:
          """Rebuild a PermissionContext(session=UserSession(...), channel=...) from the tagged
          dict; groups and programs go to session.metadata. Any other value is returned as is.
          A tagged dict with a missing or non-string user_id / tenant_id decodes to None, so the
          serving guard fails closed. decode() (verified: codec.py:73) applies it to
          message_data["permission_context"]."""
  ```

### Module 3: Endpoint serving guard and capability grant
- **Path**: `packages/ai-parrot/src/parrot/roost/endpoint.py`
- **Responsibility**: let a host veto a wake, and authorize a query by receiver name or capability.
- **Depends on**: existing code only
- **Interface Skeleton**:
  ```python
  # roost/endpoint.py  (modifies)
  ServeGuard = Callable[[RoostMessage], Optional[str]]
  """Returns a refusal detail, or None to serve. Must not raise."""

  class RoostEndpoint:
      def __init__(self, *, ..., wake: Optional[WakeCallback] = None,   # verified: endpoint.py:86
                   serve_guard: Optional[ServeGuard] = None, ...) -> None: ...

      async def _serve_wake(self, msg: RoostMessage, dispatch: Dispatch) -> None:   # verified: endpoint.py:293
          """When serve_guard is set and returns a detail: await self._refuse(msg, detail), then
          self._resolve_pending(msg), and do not call wake. Otherwise unchanged. With
          serve_guard None the behaviour is exactly today's (Matrix crew is not affected)."""

      async def query(self, question: Any, *, receiver: AgentAddress, ...,
                      conversation_id: Optional[str] = None,           # verified: endpoint.py:627
                      capability: Optional[str] = None) -> Any:
          """Grant check (replaces the single line at endpoint.py:652): allowed when
          grant.allows(config, receiver.name), or when capability is given, grant.allows(config,
          capability) holds, self.registry is not None and the receiver's registry metadata
          advertises exactly that capability. Otherwise GrantDenied(receiver.name).
          capability is not sent on the wire."""
  ```

### Module 4: Bot hosting
- **Path**: `packages/ai-parrot/src/parrot/roost/hosting.py`, `packages/ai-parrot/src/parrot/bots/mixins/roost.py`
- **Responsibility**: build, start and stop a bot's endpoint; serve inbound queries as the caller.
- **Depends on**: M1, M3
- **Interface Skeleton**:
  ```python
  # roost/hosting.py  (new)
  current_roost_hops: ContextVar[int]
  """Chain depth of the Roost turn being served; 0 outside one. Read by PeerToolkit."""

  def make_serve_guard(agent_name: str, registry: "AgentRegistry") -> ServeGuard:
      """Refuse with the fixed detail 'not available' when resolve_authority(msg) (verified:
      squawk_bridge.py:155) is not a PermissionContext, or when agent_access_allowed(
      registry.evaluator, agent_name, authority, has_policy=registry.has_agent_policy(agent_name))
      is False. The detail never names the agent or the reason."""

  def make_bot_wake(agent: "AbstractBot", *, timeout: float = 60.0) -> WakeCallback:
      """WakeCallback (verified: endpoint.py:44) for a core bot. Serves only an addressed QUERY;
      anything else returns None. Sets current_roost_hops to msg.hops for the turn. Calls
      agent.ask(prompt, permission_context=<resolved authority>, user_id=<authority.session.user_id>)
      for a valid PermissionContext, retaining existing persistence defaults, under asyncio.wait_for, with the
      message budget (envelope.budget_ms) when present, else `timeout`. Replies INFORM with
      content=response.to_text() (verified: models/responses.py:263) and
      tokens=response.usage.total_tokens (verified: models/basic.py:82), or a typed FAILURE
      (TIMEOUT / INTERNAL with the exception class name only). Never raises."""

  def build_bot_endpoint(
      agent: "AbstractBot",
      *,
      registry: "AgentRegistry",
      carriers: Mapping[CarrierKind, Carrier],
      wake_timeout: float = 60.0,
  ) -> Optional[RoostEndpoint]:
      """Endpoint for `agent`, or None when registry.get_metadata(agent.name) (verified:
      registry.py:741) has no roost advert. Uses that same RoostAgentConfig for the endpoint and
      the dispatcher, one ProtocolEngine, GrantPolicy(), agent.tool_manager, the registry,
      make_bot_wake and make_serve_guard. permission_context is left None so the request-scoped
      identity is stamped (verified: endpoint.py:121)."""

  # bots/mixins/roost.py  (new)
  class RoostPeerMixin:
      """Place before the bot class in the MRO. Opt-in peer consultation over Roost."""

      enable_roost: bool = True
      roost_wake_timeout: float = 60.0
      roost_endpoint: Optional[RoostEndpoint] = None

      def roost_carriers(self) -> Mapping[CarrierKind, Carrier]:
          """Carriers for this agent's endpoint. Default: the process-wide InProcessCarrier
          shared by every bot of this process. Override to add same-host or network carriers."""

      async def configure(self, app: Any = None) -> None:   # verified: bots/abstract.py:2246
          """await super().configure(app); then, when enable_roost and no endpoint exists yet,
          build_bot_endpoint with the global agent registry, start it and set roost_endpoint.
          A missing advert logs one INFO line and leaves roost_endpoint None. Idempotent."""

      async def shutdown(self, **kwargs: Any) -> None:      # verified: bots/abstract.py:6141
          """Stop the endpoint (errors logged, not raised), clear roost_endpoint, then
          await super().shutdown(**kwargs)."""
  ```

### Module 5: PeerToolkit
- **Path**: `packages/ai-parrot/src/parrot/roost/peers.py`
- **Responsibility**: the two read-only LLM tools.
- **Depends on**: M1, M3, M4 (`current_roost_hops`)
- **Interface Skeleton**:
  ```python
  # roost/peers.py  (new)
  class PeerMatch(BaseModel):
      peer: str
      capability: str
      locality: str

  class PeerToolkit(AbstractToolkit):   # AbstractToolkit verified: tools/toolkit.py:232
      """Find and consult other agents of this trust domain. Read-only."""

      def __init__(
          self,
          endpoint: RoostEndpoint,
          *,
          allowed_peers: Optional[Sequence[str]] = None,
          timeout: float = 60.0,
          **kwargs: Any,
      ) -> None:
          """allowed_peers: fnmatch patterns over agent names and capability ids. None adds no
          restriction beyond the endpoint's grant; an empty sequence allows nothing."""

      async def find_peers(self, query: str) -> list[dict]:
          """Find agents that can answer, by capability, category or keyword.

          registry.find_capability(query, caller=endpoint.agent_name, include_remote=False,
          viewer=<_pctx_var.get()>, enforce_agent_policy=True), then keep a match only when its
          backing is 'llm_backed', the carrier of its registry advert is configured on the endpoint,
          it is not the caller itself, and its agent name or cap_id matches allowed_peers.
          Returns PeerMatch dicts; [] when the endpoint has no registry."""

      async def ask_peer(self, peer: str, question: str, capability: Optional[str] = None) -> dict:
          """Ask another agent a question and wait for its answer.

          Applies the same eligibility rules as find_peers to `peer` (and `capability` when given),
          including the destination policy for the current user. Not eligible ->
          {"status": "unavailable"}, identical for an unknown, unreachable, out-of-scope or denied
          peer. Otherwise endpoint.query(question, receiver=AgentAddress(name=peer,
          carrier=<advert carrier>), capability=capability, timeout=self.timeout,
          hops=current_roost_hops.get(), trace_id=<ambient trace id when it is a valid wire
          identifier>, conversation_id=<fresh uuid hex>).
          Success -> {"status": "ok", "peer": peer, "answer": <answer>, "conversation_id": ...}.
          GrantDenied -> {"status": "unavailable"}. RoostFailure -> {"status": "failed",
          "code": <FailureCode value>}; a POLICY failure is reported as {"status": "unavailable"}.
          The answer is untrusted peer output."""
  ```

### Module 6: Ontology toolkit factory
- **Path**: `packages/ai-parrot/src/parrot/knowledge/ontology/peer_tools.py`
- **Responsibility**: adapt `PeerToolkit` to FEAT-1007's per-turn toolkit factories.
- **Depends on**: M5, FEAT-1007 Module 4 (`guarded_tools.py`)
- **Interface Skeleton**:
  ```python
  # knowledge/ontology/peer_tools.py  (new)
  PEER_SCOPE_KEY = "peers"

  def peer_toolkit_factory(
      endpoint: Callable[[], Optional[RoostEndpoint]], *, timeout: float = 60.0
  ) -> "ToolkitFactory":
      """ToolkitFactory for the toolkit name 'Roost'.

      On each call: raise SourceUnavailable('peer consultation is not available') when
      endpoint() is None or its registry is None. Otherwise return a new PeerToolkit over the
      shared endpoint with allowed_peers = the sorted union of policy.scope.get('peers', [])
      over request.policies. A policy that grants the toolkit with no 'peers' scope contributes
      nothing, so the union can be empty and then nothing is reachable. The toolkit owns no
      resource: the endpoint is never closed by the turn."""
  ```

### Module 7: Documentation
- **Path**: `wiki/mcp/roost/governed-peer-consultation.md`
- **Responsibility**: the page listed in §10.
- **Depends on**: M1–M6
- **Interface Skeleton**: none (documentation only).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_no_policy_is_allowed` | M1 | `has_policy=False` allows with evaluator and context both `None` |
| `test_policy_denies_without_identity_or_evaluator` | M1 | `has_policy=True` and `context=None`, or `evaluator=None`, denies |
| `test_policy_denies_when_evaluator_raises` | M1 | `check_access` raising returns `False` |
| `test_policy_follows_evaluator_result` | M1 | allowed / denied follow `result.allowed`; the action is `agent:chat` |
| `test_has_agent_policy_recorded_on_registration` | M1 | non-empty declarations are recorded before parsing/loading; failures stay restricted and not ready |
| `test_find_capability_hides_denied_agent` | M1 | a denied agent is dropped before the limit is applied |
| `test_find_capability_unchanged_without_flag` | M1 | `enforce_agent_policy=False` returns today's result |
| `test_codec_roundtrips_permission_context` | M2 | user, tenant, roles, groups, programs and channel survive |
| `test_codec_malformed_identity_decodes_to_none` | M2 | a tagged dict without `user_id` yields `None` |
| `test_serve_guard_refuses_without_waking` | M3 | wake is not called; the caller gets `failure(POLICY)` |
| `test_serve_guard_absent_keeps_behaviour` | M3 | no guard: wake runs as before |
| `test_query_grant_by_capability` | M3 | grant `hr.*` reaches an agent that advertises `hr.people` |
| `test_query_capability_not_advertised_denied` | M3 | a capability the receiver does not advertise raises `GrantDenied` |
| `test_build_endpoint_none_without_advert` | M4 | no roost advert returns `None` |
| `test_wake_runs_as_caller` | M4 | `agent.ask` receives the caller's `PermissionContext` and its user ID |
| `test_wake_typed_failures` | M4 | timeout and exception become `TIMEOUT` / `INTERNAL` |
| `test_serve_guard_requires_identity` | M4 | a message with no authority is refused with `not available` |
| `test_mixin_starts_and_stops_endpoint` | M4 | `configure` sets `roost_endpoint`; `shutdown` stops and clears it |
| `test_find_peers_filters` | M5 | drops deterministic, remote, unconfigured-carrier, self and out-of-pattern matches |
| `test_ask_peer_unavailable_is_uniform` | M5 | unknown, out-of-scope and denied peers return the same dict |
| `test_ask_peer_passes_hops_timeout_conversation` | M5 | `query` receives hops, timeout and a fresh conversation id |
| `test_ask_peer_maps_failures` | M5 | `RoostFailure` and `GrantDenied` map to the documented shapes |
| `test_empty_allowed_peers_allows_nothing` | M5 | `allowed_peers=[]` finds and reaches nothing |
| `test_factory_scope_union` | M6 | `allowed_peers` is the union of `scope["peers"]` |
| `test_factory_source_unavailable` | M6 | no endpoint raises `SourceUnavailable` |

### Integration Tests
| Test | Description |
|---|---|
| `test_workday_agent_hidden_and_refused_without_role` | two in-process bots; a user without the role does not find the restricted agent and `ask_peer` returns `unavailable`; a direct `query` is refused by the peer |
| `test_workday_agent_answers_with_role` | the same setup with the role: found, asked, and the peer's turn sees the caller's principal |
| `test_peer_over_bus_carrier_keeps_identity` | a query through the JSON codec reaches the wake with a rebuilt `PermissionContext` |

### Validation Contract

tests:
- packages/ai-parrot/tests/auth/test_agent_guard.py
- packages/ai-parrot/tests/auth/test_agent_access_by_identity.py
- packages/ai-parrot/tests/registry/test_register_db_bot_policies.py
- packages/ai-parrot/tests/roost/test_endpoint.py
- packages/ai-parrot/tests/roost/test_codec_bus.py
- packages/ai-parrot/tests/roost/test_directory.py
- packages/ai-parrot/tests/roost/test_gate_ls3_directory_lookup.py
- packages/ai-parrot/tests/roost/test_agent_tool_roost.py
- packages/ai-parrot/tests/roost/test_peer_policy_directory.py
- packages/ai-parrot/tests/roost/test_codec_identity.py
- packages/ai-parrot/tests/roost/test_serve_guard.py
- packages/ai-parrot/tests/roost/test_hosting.py
- packages/ai-parrot/tests/roost/test_peers.py
- packages/ai-parrot/tests/roost/test_peer_consultation_flow.py
- packages/ai-parrot/tests/knowledge/ontology/test_peer_tools.py
markers: none

### Test Data / Fixtures

```python
# Reuse the make_endpoint helper pattern of packages/ai-parrot/tests/roost/test_endpoint.py:24
# over InProcessCarrier. A fake evaluator exposes check_access(...) returning an object with
# `.allowed`; identities are built with parrot.auth.permission.build_principal_context.
```

---

## 5. Acceptance Criteria

- [ ] **AC 1** — A bot with `RoostPeerMixin` and a Roost advert in the registry has a started
      `roost_endpoint` after `configure()` and none after `shutdown()`; a bot without an advert has none.
- [ ] **AC 2** — `find_peers` and `ask_peer` are the only tools `PeerToolkit` exposes; no call path
      from them sends `request`, `inform`, `subscribe` or a CFP.
- [ ] **AC 3** — An agent with a registered policy that denies the current user is absent from
      `find_peers`, and `ask_peer` on it returns `{"status": "unavailable"}`.
- [ ] **AC 4** — An agent with no registered policy is found and answers, subject to the caller key.
- [ ] **AC 5** — With a registered policy, a missing identity, a missing evaluator or an evaluator
      error denies (discovery and serving).
- [ ] **AC 6** — A query that reaches a hosted peer directly (bypassing the toolkit) without an
      identity, or with an identity its policy denies, is refused with `failure(POLICY)` and the
      detail `not available`; the peer's LLM is not woken.
- [ ] **AC 7** — A woken peer's turn runs with the caller's `PermissionContext`.
- [ ] **AC 8** — The identity survives the JSON codec: user id, tenant id, roles, groups, programs
      and channel.
- [ ] **AC 9** — `find_peers` never returns a `REMOTE` match, a `deterministic` peer, the caller
      itself, or a peer whose carrier the endpoint has not configured.
- [ ] **AC 10** — With `allowed_peers` set, a peer is reachable only when its name or the capability
      matches a pattern; a grant scope `hr.*` reaches an agent advertising `hr.people` by capability.
- [ ] **AC 11** — `peer_toolkit_factory` yields a per-turn `PeerToolkit` whose patterns are the union
      of `scope["peers"]` of the granting policies, and raises `SourceUnavailable` with no endpoint.
- [ ] **AC 12** — `wiki/mcp/roost/governed-peer-consultation.md` exists (`parrot sdd techwiki check`).
- [ ] **AC 13** — With `serve_guard=None` and `enforce_agent_policy=False`, existing Roost tests pass
      unchanged (no breaking change to `RoostEndpoint`, `find_capability` or `RoostToolkit`).
- [ ] **AC 14** — No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies.
- [ ] All tests in the Validation Contract pass.

### Review repair acceptance criteria

- [ ] **R1** — A file-policy-only agent is hidden and refused for a denied user, and available to
      an authorized user; exact/wildcard resources and explicit denies are covered using the real PDP.
- [ ] **R2** — An agent with no declared or applicable policy remains public; policy inspection
      failures deny instead of treating an unknown policy state as public.
- [ ] **R3** — Every non-empty declared source blocks discovery and direct serving until it loads,
      including missing evaluators, conversion/load errors, a permissive evaluator default and
      another source's successful load. A successful retry of that source restores readiness.
- [ ] **R4** — Wake calls carry the caller's user ID and permission context; persistence defaults,
      timeout/failure replies and ContextVar cleanup remain compatible.
- [ ] **R5** — Registry clearing resets declaration/readiness records, evaluation failures log only
      safe exception metadata, nested callbacks have docstrings, and documentation describes R1–R4.

---

## 6. Codebase Contract

> Verified against `78bbac0f49` (local `dev` after merging `origin/dev` at `e427027df5`).
> Paths below are relative to `packages/ai-parrot/src/parrot/` unless they start with `packages/` or `sdd/`.

### Verified Imports
```python
from parrot.roost.endpoint import RoostEndpoint, RoostFailure, WakeCallback  # roost/endpoint.py:44,63,71
from parrot.roost.directory import CapabilityMatch, InterAgentGrant, Locality, RoostAgentConfig  # roost/directory.py:13-43
from parrot.roost.grant import GrantDenied, GrantPolicy                      # roost/grant.py:14,18
from parrot.roost.gating import Dispatch, GatingDispatcher, HandlerRegistry  # roost/gating.py:39,54,64
from parrot.roost.messages import AgentAddress, FailureInfo, RoostMessage    # roost/messages.py:42
from parrot.roost.performatives import CarrierKind, FailureCode, InteractionProtocol, Performative  # roost/performatives.py:53
from parrot.roost.protocols import ProtocolEngine                            # roost/protocols.py:218
from parrot.roost.carriers.inprocess import InProcessCarrier                 # roost/carriers/inprocess.py:22
from parrot.roost import squawk_bridge                                       # roost/squawk_bridge.py
from parrot.auth.context import _pctx_var                                    # auth/context.py:33
from parrot.auth.permission import (                                         # auth/permission.py
    PermissionContext, UserSession, build_principal_context, permission_userinfo, to_eval_context,
)                                                                            # :88, :22, :176, :219, :240
from parrot.tools.toolkit import AbstractToolkit                             # tools/toolkit.py:232
from navigator_auth.abac.policies.resources import ResourceType              # used at auth/agent_guard.py:216
from navigator_auth.abac.policies.environment import Environment             # used at auth/agent_guard.py:217
```

### Existing Class Signatures
```python
# roost/endpoint.py
WakeCallback = Callable[[RoostMessage, Dispatch], Awaitable[Optional[RoostMessage]]]  # line 44
class RoostEndpoint:                                                          # line 71
    def __init__(self, *, agent_name: str, config: Optional[RoostAgentConfig], engine: ProtocolEngine,
                 dispatcher: GatingDispatcher, carriers: Mapping[CarrierKind, Carrier],
                 tool_manager: "ToolManager", blackboard=None, ledger=None, working_memory=None,
                 wake: Optional[WakeCallback] = None, registry: Optional["AgentRegistry"] = None,
                 grant: Optional[GrantPolicy] = None, permission_context: Any = None,
                 auth_token: Optional[str] = None, sweep_interval: float = 0.25) -> None: ...  # line 74
    def address(self) -> AgentAddress: ...                                    # line 116
    def _caller_authority(self) -> tuple[Any, Optional[str]]: ...             # line 121
    async def start(self) -> None: ...                                        # line 137
    async def stop(self) -> None: ...                                         # line 148
    async def _serve_wake(self, msg: RoostMessage, dispatch: Dispatch) -> None: ...  # line 293
    async def _refuse(self, msg: RoostMessage, detail: str) -> None: ...      # line 340 (failure POLICY)
    async def _run_tool(self, msg: RoostMessage) -> None: ...                 # line 349
    async def _resolve_pending(self, msg: RoostMessage) -> None: ...          # line 421
    async def query(self, question: Any, *, receiver: AgentAddress, timeout: Optional[float] = None,
                    expected_schema: Optional[dict] = None, hops: int = 0, trace_id: str | None = None,
                    conversation_id: Optional[str] = None) -> Any: ...        # line 618; grant check line 652

# roost/directory.py
class RoostAgentConfig(BaseModel):                                            # line 28
    capabilities: list[str]; categories: list[str]; keywords: list[str]
    carrier: CarrierKind = CarrierKind.IN_PROCESS                             # line 35
    backing: Literal["deterministic", "llm_backed"] = "llm_backed"            # line 38
    grant: Optional[InterAgentGrant] = None                                   # line 39
class CapabilityMatch(BaseModel):                                             # line 43
    agent_name: str; cap_id: str; locality: Locality; cost: float; kind: str = "local"; backing: str = "llm_backed"

# roost/grant.py
class GrantPolicy:
    def allows(self, config: Optional[RoostAgentConfig], cap_id: str) -> bool: ...  # line 24

# roost/messages.py
class AgentAddress(BaseModel):                                                # line 42
    name: str; carrier: CarrierKind = CarrierKind.IN_PROCESS; endpoint: Optional[str] = None
class RoostMessage: permission_context: Any = None                            # line 75; .hops, .envelope, .reply(...)

# roost/performatives.py
class CarrierKind(str, Enum): IN_PROCESS, SAME_HOST, NETWORK, MATRIX          # line 53

# roost/squawk_bridge.py
def resolve_authority(msg: RoostMessage) -> Any: ...                          # line 155

# roost/codec.py
def encode(self, msg: RoostMessage) -> bytes: ...                             # line 43
def decode(self, data: bytes) -> RoostMessage: ...                            # line 73
def _encode_permission_context(permission_context: Any) -> Any: ...           # line 120 (staticmethod)

# registry/registry.py
class BotMetadata: roost: Optional[RoostAgentConfig] = None                   # line 92
class AgentRegistry:
    self._evaluator: Any = None                                               # line 388
    @property
    def evaluator(self) -> Any: ...                                           # line 424
    def _collect_and_register_policies(self, name, factory, bot_config) -> None: ...  # line 457; load at 534
    def register_db_bot_policies(self, name: str, permissions) -> int: ...    # line 546; load at 593
    def get_metadata(self, name: str) -> Optional[BotMetadata]: ...           # line 741
    def find_capability(self, query: str, *, caller: Optional[str] = None, limit: int = 5,
                        include_remote: bool = True) -> List[CapabilityMatch]: ...  # line 1676

# auth/agent_guard.py
async def enforce_agent_access(evaluator, bot_name: str, request: Optional[web.Request]) -> None: ...  # line 172

# bots
class AbstractBot: async def configure(self, app=None) -> None: ...           # bots/abstract.py:2246
class AbstractBot: async def shutdown(self, **kwargs) -> None: ...            # bots/abstract.py:6141
async def ask(self, ..., permission_context: Optional[Any] = None, ...): ...  # bots/base.py:1404 (param at 1418)

# models
class AIMessage: def to_text(self) -> str: ...                                # models/responses.py:263
class AIMessage: usage: CompletionUsage                                       # models/responses.py:144
class CompletionUsage: total_tokens: int = 0                                  # models/basic.py:82

# tools/agent.py
roost_target = getattr(self.agent, "roost_endpoint", None)                    # line 181
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `agent_access_allowed` | `PolicyEvaluator.check_access` | same call shape as `enforce_agent_access` | `auth/agent_guard.py:232` |
| `find_capability(viewer=)` | `agent_access_allowed` | filter before `rank(...)[:limit]` | `registry/registry.py:1732` |
| `serve_guard` | `RoostEndpoint._refuse` | call before `self.wake` | `roost/endpoint.py:293`, `:340` |
| `make_bot_wake` | `BaseBot.ask(permission_context=)` | keyword argument | `bots/base.py:1418` |
| `RoostPeerMixin` | `AbstractBot.configure` / `shutdown` | cooperative `super()` | `bots/abstract.py:2246`, `:6141` |
| `PeerToolkit.ask_peer` | `RoostEndpoint.query` | method call | `roost/endpoint.py:618` |
| `peer_toolkit_factory` | FEAT-1007 `ToolkitFactory` | callable contract | `sdd/specs/declarative-ontology-agent.spec.md:520` (unverified — not built; check before use) |

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.roost.hosting`~~, ~~`parrot.roost.peers`~~, ~~`parrot.bots.mixins.roost`~~ — created by this feature.
- ~~`parrot.auth.agent_guard.agent_access_allowed`~~, ~~`AgentRegistry.has_agent_policy`~~ — created by this feature.
- ~~`PermissionContext.to_dict`~~ — does not exist; the codec falls back to `str()` today.
- ~~`RoostEndpoint.serve_guard`~~, ~~`RoostEndpoint.query(capability=...)`~~ — added by M3.
- ~~`parrot.knowledge.ontology.guarded_tools`~~ (`ToolkitFactory`, `ToolBuildRequest`, `SourceUnavailable`,
  `GraphPolicy`), ~~`parrot.bots.ontology.OntologyAgent`~~ — FEAT-1007, spec and tasks only; not on `dev`.
- ~~`parrot.knowledge.ontology.peer_tools`~~ — created by M6.
- ~~a core hop-depth ContextVar~~ — `ctx.current_hops` belongs to the Matrix crew package only.
- ~~a `CarrierKind` for remote agents~~ — only `IN_PROCESS`, `SAME_HOST`, `NETWORK`, `MATRIX`.
- ~~`RoostToolkit.find_peers` / `ask_peer`~~ — `RoostToolkit` is not changed.

### Edit Sites (Blueprint Anchors)

Verified against: `78bbac0f49`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/auth/agent_guard.py` | MODIFY | `async def enforce_agent_access(` | `agent_guard.py:172` | 1 |
| `packages/ai-parrot/src/parrot/registry/registry.py` | MODIFY | `self._evaluator: Any = None` | `registry.py:388` | 1 |
| `packages/ai-parrot/src/parrot/registry/registry.py` | MODIFY | `self._evaluator.load_policies(policies)` (first: followed by `self.logger.info(` / `"AgentRegistry: registered %d policy rule(s) for agent '%s'",`; second: followed by `except Exception as exc:  # pylint: disable=broad-except` / `"AgentRegistry: failed to register DB policies for %s: %s",`) | `registry.py:534`, `:593` | 2 |
| `packages/ai-parrot/src/parrot/registry/registry.py` | MODIFY | `include_remote: bool = True,` | `registry.py:1682` | 1 |
| `packages/ai-parrot/src/parrot/registry/registry.py` | MODIFY | `if not include_remote:` | `registry.py:1730` | 1 |
| `packages/ai-parrot/src/parrot/roost/codec.py` | MODIFY | `def _encode_permission_context(permission_context: Any) -> Any:` | `codec.py:120` | 1 |
| `packages/ai-parrot/src/parrot/roost/codec.py` | MODIFY | `**message_data,` | `codec.py:96` | 1 |
| `packages/ai-parrot/src/parrot/roost/endpoint.py` | MODIFY | `wake: Optional[WakeCallback] = None,` | `endpoint.py:86` | 1 |
| `packages/ai-parrot/src/parrot/roost/endpoint.py` | MODIFY | `self.working_memory, self.wake, self.registry = working_memory, wake, registry` | `endpoint.py:97` | 1 |
| `packages/ai-parrot/src/parrot/roost/endpoint.py` | MODIFY | `async def _serve_wake(self, msg: RoostMessage, dispatch: Dispatch) -> None:` | `endpoint.py:293` | 1 |
| `packages/ai-parrot/src/parrot/roost/endpoint.py` | MODIFY | `if not self.grant.allows(self.config, receiver.name):` | `endpoint.py:652` | 1 |
| `packages/ai-parrot/src/parrot/roost/endpoint.py` | MODIFY | `conversation_id: Optional[str] = None,` (second: inside `async def query(`, after `trace_id: str \| None = None,`) | `endpoint.py:627` | 2 |
| `packages/ai-parrot/src/parrot/roost/hosting.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/roost/peers.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/bots/mixins/roost.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/knowledge/ontology/peer_tools.py` | CREATE | — | — | — |
| `wiki/mcp/roost/governed-peer-consultation.md` | CREATE | — | — | — |
| `packages/ai-parrot/tests/auth/test_agent_access_by_identity.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/roost/test_peer_policy_directory.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/roost/test_codec_identity.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/roost/test_serve_guard.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/roost/test_hosting.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/roost/test_peers.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/roost/test_peer_consultation_flow.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/knowledge/ontology/test_peer_tools.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Publish the caller identity on `_pctx_var` only for the duration of a query and map `RoostFailure`
  / `GrantDenied` to return values, as `AgentTool._execute_roost` does (`tools/agent.py:305-331`).
- Fail closed on the serving side when authority is missing, as `_run_tool` does (`roost/endpoint.py:351-355`).
- A wake callback never raises and reports the tokens it spent (`roost/endpoint.py:33-44`; model:
  `handle_roost_wake`, `packages/ai-parrot-integrations/src/parrot/integrations/matrix/crew/crew_wrapper.py:236`).
- Endpoint tests use the `make_endpoint` helper shape over `InProcessCarrier`
  (`packages/ai-parrot/tests/roost/test_endpoint.py:24`).
- Lazy-import navigator-auth inside the function and treat `ImportError` as in `agent_guard.py:215-219`
  (here it denies when the agent has a policy).
- Every tool method has a docstring; it is the LLM-facing description.

### Known Risks / Gotchas
- **FEAT-1007 is not built.** M6 is written against its spec (rewritten and approved 2026-12-10). The
  task for M6 must re-verify `ToolkitFactory`, `ToolBuildRequest.policies`, `SourceUnavailable` and
  `GraphPolicy.scope` against the code and correct this contract first.
- **FEAT-1007 read-only gate.** `PeerToolkit` declares no `access` metadata, so the registered factory
  is the reviewed read-only allowlist, as FEAT-1007 defines for tools without that metadata.
- **`endpoint.py` is a hot file.** Every recent Roost fix touches it. M3 keeps both changes additive
  and inert by default.
- **Two grant sources.** `find_capability` reads the grant from the registry advert and `query` from
  the endpoint config; `build_bot_endpoint` passes the same object, so they cannot diverge.
- **Identity is unsigned.** The serialized context is trusted only inside one trust domain; this is
  why `REMOTE` matches are never offered.
- **Existence leak.** Timing aside, `find_peers` and `ask_peer` give the same answer for a missing and
  a denied peer; error text must never carry the policy name or reason.
- **Prompt injection.** The peer's answer is model input for the caller. It is returned as tool
  output and never used for a policy decision.
- **Loops.** `current_roost_hops` continues the chain depth, so A→B→A is cut by the engine's hop limit.
- **Evaluator cache.** `check_access` caches by user; a role change is seen after the cache TTL, as
  on the HTTP routes.

### External Dependencies
None. `navigator-auth` and `jsonschema` are already declared (`packages/ai-parrot/pyproject.toml:105`, `:97`).

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M1 | File-policy discovery uses the installed evaluator's `_index` and `ResourcePolicy.covers_resource` behind a narrow private helper | this private integration must fail closed if unavailable or incompatible; do not infer no policy from `matched_policy=None` | navigator-auth exposes a public resource-policy lookup |
| M4 | one process-wide `InProcessCarrier` by default | same-host and network peers need `roost_carriers()` overridden by the application | a deployment runs agents in more than one process |

---

## Decisions

```yaml
schema_version: 1
document_id: roost-governed-peer-consultation
entries:
  - id: destination-policy-fail-closed
    statement: A peer agent with a registered PBAC policy is hidden and refuses to serve when the caller identity is missing or the policy evaluation fails.
    relation: requires
    about: [auth, bots]
    targets: ["file:packages/ai-parrot/src/parrot/auth/agent_guard.py"]
    contradicts: []
    supersedes: []
    rationale: "User decision 2026-12-11: deny when the destination agent has a policy; an agent without a policy stays visible."
    rejected_alternatives: ["fail-open as on the HTTP routes", "deny every peer on any evaluator failure"]
  - id: peer-consultation-read-only
    statement: Governed peer consultation exposes only find and query; no other Roost performative is reachable from PeerToolkit.
    relation: forbids
    about: [tools, bots]
    targets: ["sym:packages/ai-parrot/src/parrot/roost/endpoint.py#RoostEndpoint"]
    contradicts: []
    supersedes: []
    rationale: "FEAT-1007 guarded tools are read-only; request executes a capability on the receiver."
    rejected_alternatives: ["grant RoostToolkit.send behind a query-only guard"]
```

## Consequences

<!-- decision-audit: input_digest=sha256:ca2de6041d45f74aa951c6594b74a12a5b5433b4e43128cfe2b9bb86c1f6fd98 evaluation_digest=sha256:7b4fb6d89d36beb078f20458db0a0f14aebd55389aa66b3fe3fed7096c8a6ba3 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:roost-governed-peer-consultation#peer-consultation-read-only@1; scope: sym:packages/ai-parrot/src/parrot/roost/endpoint.py#RoostEndpoint; message: sym:packages/ai-parrot/src/parrot/roost/endpoint.py#RoostEndpoint impacts 53 dependent(s): sym:packages/ai-parrot-integrations/tests/test_matrix_roost_ask_agent.py#_real_endpoint, sym:packages/ai-parrot-integrations/tests/test_matrix_roost_ask_agent.py#test_hop_budget_is_enforced_over_real_endpoints, sym:packages/ai-parrot-integrations/tests/test_matrix_roost_wake.py#_endpoint, sym:packages/ai-parrot-integrations/tests/test_matrix_roost_wake.py#test_one_hop_over_real_endpoints_seeds_the_served_depth, sym:packages/ai-parrot/tests/roost/test_endpoint.py#make_endpoint, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_addressed_inform_wakes_once, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_args_cannot_override_the_requested_tool, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_broadcast_inform_is_stored_by_reference, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_budgeted_conversation_warns_once_when_wake_reports_no_tokens, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_expired_conversation_emits_failure_timeout_to_the_requester, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_failing_tool_yields_typed_failure_not_timeout, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_find_and_mount_degrades_when_satellite_is_missing, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_hop_limit_is_enforced_on_the_wire, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_hop_limit_on_the_caller_side_fails_the_query_instead_of_returning_a_result, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_hop_limit_on_the_caller_side_fails_the_request_instead_of_timing_out, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_query_carries_the_caller_authority, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_query_outside_grant_is_denied, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_refuse_rejects_pending_request_with_typed_failure, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_request_falls_back_to_pctx_var, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_request_returns_native_object_and_uses_manager_guard, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_request_with_receiver_outside_grant_is_denied, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_request_without_authority_is_refused_with_policy_failure, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_unadvertised_capability_is_refused, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_unbudgeted_conversation_does_not_warn_about_tokens, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_wake_reported_tokens_trip_the_conversation_token_budget, sym:packages/ai-parrot/tests/roost/test_endpoint_background_turns.py#_endpoint, sym:packages/ai-parrot/tests/roost/test_endpoint_background_turns.py#test_failing_wake_is_logged_and_the_next_message_is_still_served, sym:packages/ai-parrot/tests/roost/test_endpoint_background_turns.py#test_mutual_forwarding_chain_ends_in_hop_limit_not_timeout, sym:packages/ai-parrot/tests/roost/test_endpoint_background_turns.py#test_serving_tool_can_query_a_third_agent, sym:packages/ai-parrot/tests/roost/test_endpoint_background_turns.py#test_stop_cancels_an_in_flight_turn_and_closes_its_conversation, sym:packages/ai-parrot/tests/roost/test_endpoint_background_turns.py#test_woken_agent_can_make_an_onward_query, sym:packages/ai-parrot/tests/roost/test_gate_ls1_wakes.py#_channel, sym:packages/ai-parrot/tests/roost/test_gate_ls1_wakes.py#_endpoint, sym:packages/ai-parrot/tests/roost/test_gate_ls2_inform_no_reply.py#_endpoint, sym:packages/ai-parrot/tests/roost/test_gate_ls2_inform_no_reply.py#test_inform_updates_state_without_outbound_messages, sym:packages/ai-parrot/tests/roost/test_gate_ls4_by_reference.py#_endpoint, sym:packages/ai-parrot/tests/roost/test_gate_ls4_by_reference.py#test_arrow_table_by_reference, sym:packages/ai-parrot/tests/roost/test_query_conversation_id.py#make_endpoint, sym:packages/ai-parrot/tests/roost/test_query_conversation_id.py#test_invalid_conversation_id_is_rejected_before_anything_is_sent, sym:packages/ai-parrot/tests/roost/test_query_conversation_id.py#test_omitted_conversation_id_still_mints_a_fresh_one, sym:packages/ai-parrot/tests/roost/test_query_conversation_id.py#test_reusing_an_open_conversation_id_fails_closed_and_spares_the_first, sym:packages/ai-parrot/tests/roost/test_query_conversation_id.py#test_supplied_conversation_id_is_used_end_to_end, sym:packages/ai-parrot/tests/roost/test_query_trace.py#make_endpoint, sym:packages/ai-parrot/tests/roost/test_query_trace.py#test_audit_storage_failure_fails_closed_and_cleans_waiter, sym:packages/ai-parrot/tests/roost/test_query_trace.py#test_invalid_trace_has_no_side_effects, sym:packages/ai-parrot/tests/roost/test_query_trace.py#test_query_cancellation_and_terminal_races, sym:packages/ai-parrot/tests/roost/test_query_trace.py#test_query_local_and_swept_timeout, sym:packages/ai-parrot/tests/roost/test_query_trace.py#test_query_trace_exchange, sym:packages/ai-parrot/tests/roost/test_query_trace.py#test_query_trace_isolation_and_existing_contracts, sym:packages/ai-parrot/tests/roost/test_query_trace.py#test_remote_sweep_timeout_retains_trace, sym:packages/ai-parrot/tests/roost/test_salary_flow_end_to_end.py#_endpoint, sym:packages/ai-parrot/tests/roost/test_salary_flow_end_to_end.py#test_salary_question_end_to_end, sym:packages/ai-parrot/tests/roost/test_toolkit.py#test_send_query_outside_the_grant_is_denied

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, integrations, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: governance, inter-agent, ontology-agent, pbac, roost
- Targets resolved: 2/2
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "integrations",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 2,
    "targets_total": 2,
    "unmapped_tags": [
      "governance",
      "inter-agent",
      "ontology-agent",
      "pbac",
      "roost"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:7b4fb6d89d36beb078f20458db0a0f14aebd55389aa66b3fe3fed7096c8a6ba3",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:c9ece631c8607f58f8777f2e780bf5f49ff2a5cf1929818c08c062ff0410bc08",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/roost/endpoint.py#RoostEndpoint impacts 53 dependent(s): sym:packages/ai-parrot-integrations/tests/test_matrix_roost_ask_agent.py#_real_endpoint, sym:packages/ai-parrot-integrations/tests/test_matrix_roost_ask_agent.py#test_hop_budget_is_enforced_over_real_endpoints, sym:packages/ai-parrot-integrations/tests/test_matrix_roost_wake.py#_endpoint, sym:packages/ai-parrot-integrations/tests/test_matrix_roost_wake.py#test_one_hop_over_real_endpoints_seeds_the_served_depth, sym:packages/ai-parrot/tests/roost/test_endpoint.py#make_endpoint, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_addressed_inform_wakes_once, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_args_cannot_override_the_requested_tool, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_broadcast_inform_is_stored_by_reference, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_budgeted_conversation_warns_once_when_wake_reports_no_tokens, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_expired_conversation_emits_failure_timeout_to_the_requester, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_failing_tool_yields_typed_failure_not_timeout, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_find_and_mount_degrades_when_satellite_is_missing, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_hop_limit_is_enforced_on_the_wire, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_hop_limit_on_the_caller_side_fails_the_query_instead_of_returning_a_result, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_hop_limit_on_the_caller_side_fails_the_request_instead_of_timing_out, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_query_carries_the_caller_authority, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_query_outside_grant_is_denied, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_refuse_rejects_pending_request_with_typed_failure, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_request_falls_back_to_pctx_var, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_request_returns_native_object_and_uses_manager_guard, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_request_with_receiver_outside_grant_is_denied, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_request_without_authority_is_refused_with_policy_failure, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_unadvertised_capability_is_refused, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_unbudgeted_conversation_does_not_warn_about_tokens, sym:packages/ai-parrot/tests/roost/test_endpoint.py#test_wake_reported_tokens_trip_the_conversation_token_budget, sym:packages/ai-parrot/tests/roost/test_endpoint_background_turns.py#_endpoint, sym:packages/ai-parrot/tests/roost/test_endpoint_background_turns.py#test_failing_wake_is_logged_and_the_next_message_is_still_served, sym:packages/ai-parrot/tests/roost/test_endpoint_background_turns.py#test_mutual_forwarding_chain_ends_in_hop_limit_not_timeout, sym:packages/ai-parrot/tests/roost/test_endpoint_background_turns.py#test_serving_tool_can_query_a_third_agent, sym:packages/ai-parrot/tests/roost/test_endpoint_background_turns.py#test_stop_cancels_an_in_flight_turn_and_closes_its_conversation, sym:packages/ai-parrot/tests/roost/test_endpoint_background_turns.py#test_woken_agent_can_make_an_onward_query, sym:packages/ai-parrot/tests/roost/test_gate_ls1_wakes.py#_channel, sym:packages/ai-parrot/tests/roost/test_gate_ls1_wakes.py#_endpoint, sym:packages/ai-parrot/tests/roost/test_gate_ls2_inform_no_reply.py#_endpoint, sym:packages/ai-parrot/tests/roost/test_gate_ls2_inform_no_reply.py#test_inform_updates_state_without_outbound_messages, sym:packages/ai-parrot/tests/roost/test_gate_ls4_by_reference.py#_endpoint, sym:packages/ai-parrot/tests/roost/test_gate_ls4_by_reference.py#test_arrow_table_by_reference, sym:packages/ai-parrot/tests/roost/test_query_conversation_id.py#make_endpoint, sym:packages/ai-parrot/tests/roost/test_query_conversation_id.py#test_invalid_conversation_id_is_rejected_before_anything_is_sent, sym:packages/ai-parrot/tests/roost/test_query_conversation_id.py#test_omitted_conversation_id_still_mints_a_fresh_one, sym:packages/ai-parrot/tests/roost/test_query_conversation_id.py#test_reusing_an_open_conversation_id_fails_closed_and_spares_the_first, sym:packages/ai-parrot/tests/roost/test_query_conversation_id.py#test_supplied_conversation_id_is_used_end_to_end, sym:packages/ai-parrot/tests/roost/test_query_trace.py#make_endpoint, sym:packages/ai-parrot/tests/roost/test_query_trace.py#test_audit_storage_failure_fails_closed_and_cleans_waiter, sym:packages/ai-parrot/tests/roost/test_query_trace.py#test_invalid_trace_has_no_side_effects, sym:packages/ai-parrot/tests/roost/test_query_trace.py#test_query_cancellation_and_terminal_races, sym:packages/ai-parrot/tests/roost/test_query_trace.py#test_query_local_and_swept_timeout, sym:packages/ai-parrot/tests/roost/test_query_trace.py#test_query_trace_exchange, sym:packages/ai-parrot/tests/roost/test_query_trace.py#test_query_trace_isolation_and_existing_contracts, sym:packages/ai-parrot/tests/roost/test_query_trace.py#test_remote_sweep_timeout_retains_trace, sym:packages/ai-parrot/tests/roost/test_salary_flow_end_to_end.py#_endpoint, sym:packages/ai-parrot/tests/roost/test_salary_flow_end_to_end.py#test_salary_question_end_to_end, sym:packages/ai-parrot/tests/roost/test_toolkit.py#test_send_query_outside_the_grant_is_denied",
      "participants": [
        {
          "decision_id": "adr:spec:roost-governed-peer-consultation#peer-consultation-read-only",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/roost/endpoint.py#RoostEndpoint"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:ca2de6041d45f74aa951c6594b74a12a5b5433b4e43128cfe2b9bb86c1f6fd98",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:7c7563c5c038c4104ab3ab46fe2891f91ea72a456244636934719281e43be573",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] ¿Qué alcance entrega la feature, dado que no hay carrier para agentes REMOTE? — *Resolved in
      proposal*: "Un dominio de confianza": in-process, mismo host y red; los REMOTE se filtran; el
      remoto entre dominios queda como feature posterior.
- [x] ¿Ensamblador y toolkit genéricos o exclusivos de OntologyAgent? — *Resolved in proposal*:
      "Genérico en core"; `OntologyAgent` solo registra la fábrica y sus guardas.
- [x] ¿La policy nombra peers por nombre de agente o por capacidad? — *Resolved in proposal*: "Ambos".
- [x] ¿Puede un agente expuesto ser visible solo para ciertos roles (caso Workday)? — *Resolved in
      proposal*: sí; la policy PBAC del agente destino se evalúa con la identidad del usuario en el
      descubrimiento y en el servicio (doble llave).
- [x] ¿Qué pasa con un agente anunciado en Roost sin policy PBAC registrada? — *Resolved in
      proposal*: "un agente sin policy es visible by default"; sigue sujeto a la llave del llamante.
- [x] ¿La restricción del destino es por agente completo o por capacidad individual? — *Resolved in
      proposal*: por agente.
- [x] ¿Qué ocurre cuando el evaluador PBAC falla? — *Resolved 2026-12-11 (user)*: denegar si el
      agente destino tiene policy registrada; un agente sin policy sigue visible.
- [ ] `allowed_from` de FEAT-1007 compara por igualdad y solo argumentos, así que no puede expresar
      patrones (`hr.*`) ni filtrar resultados de búsqueda. Este spec lleva los patrones a la fábrica
      (`scope["peers"]`) en lugar de a una guarda con nombre. Confirmar al implementar M6 que
      `ToolBuildRequest.policies` trae el `scope` de las policies. — *Owner: implementador de M6*
- [ ] Nombre del grupo de operación en el YAML (`peers`): FEAT-747 reserva "delegate" para FEAT-590.
      No bloquea; es un valor de configuración del agente. — *Owner: Jesus Lara*

---

## 9. Design Research Cross-Check

> Status: skipped (exploration doc status is `review`, not `accepted`) · Transcript: none

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/mcp/roost/governed-peer-consultation.md` — create: cómo un bot monta su endpoint
    (`RoostPeerMixin`), las dos tools, la doble llave con el ejemplo Workday, la fábrica `Roost` para
    `OntologyAgent`, el alcance de un dominio de confianza y los dos atajos conocidos.
- **API modules**:
  - `parrot.roost.hosting`
  - `parrot.roost.peers`
  - `parrot.knowledge.ontology.peer_tools`

---

## Worktree Strategy

- **Isolation**: one feature worktree; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph**:
  - M4 → M1 (`make_serve_guard` calls `agent_access_allowed` and `has_agent_policy`).
  - M4 → M3 (`build_bot_endpoint` passes `serve_guard`).
  - M5 → M1 (`find_capability(viewer=, enforce_agent_policy=)`), M5 → M3 (`query(capability=)`),
    M5 → M4 (`current_roost_hops`).
  - M6 → M5 (`PeerToolkit`).
  - M7 → M1–M6.
  - M1, M2 and M3 have no edge between them and run concurrently.
- **Shared files**: `registry/registry.py` is touched only by M1; `roost/endpoint.py` only by M3;
  `roost/codec.py` only by M2. The integration test file `test_peer_consultation_flow.py` belongs to M5.
- **Exclusive resources**: none (no lockfile, migration or native rebuild).
- **Cross-feature dependencies**: M6 needs FEAT-1007 Module 4 (`guarded_tools.py`) merged into `dev`.
  M1–M5 and M7 do not depend on FEAT-1007.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-11 | Jesus Lara | Initial draft from `sdd/proposals/roost-governed-peer-consultation.proposal.md` |
| 0.2 | 2026-12-11 | Owner approval via Codex | Enforce file policies, fail closed for unloaded declarations, preserve public agents, and repair caller attribution/diagnostics (`fixgroup:1e42f591e939`) |
