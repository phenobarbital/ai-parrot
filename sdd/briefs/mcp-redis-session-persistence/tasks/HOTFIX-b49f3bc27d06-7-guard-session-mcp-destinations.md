# HOTFIX-b49f3bc27d06-7: PATCH mcp_servers debe rechazar destinos internos

**Feature**: BRIEF-b49f3bc27d06
**Spec**: `sdd/briefs/mcp-redis-session-persistence.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: HOTFIX-b49f3bc27d06-6
**Assigned-to**: sdd-worker

## Context

Aprobado por el propietario el 2026-12-30. `issue:3d6a5f91d4a0`: `PATCH /{agent}` acepta en `mcp_servers` una URL HTTPS interna (loopback, red privada, metadatos de la nube) cuando no hay tenant ni política. `AgentTalk` la conecta en ese PATCH y en cada turno posterior.

## Scope

1. Una URL es **elegida por el usuario sin control del operador** cuando `server.url` no es `None` y:
   - si `server.name` está en `policy.mcp_servers`: `"url"` está en `tenant_fields` de ese host;
   - si no: `tenant is None` y `not policy.apply_to_global`.
   Las URLs que pasan la lista `mcp_endpoints` de la política y las de hosts del operador quedan exentas (sin cambios).
2. En `_authorized_mcp_servers` (PATCH, turno de chat y listado GET), comprobar esas URLs con `parrot.tools.egress.resolve_check`. Rechazada: en escritura, 403 `MCP configuration is not permitted`, sin efectos (ni sesión, ni cliente); en lectura, el servidor se omite. Los demás servidores no cambian.
3. La conexión de esas URLs debe quedar protegida frente a redirecciones y DNS: marcar la configuración con `PUBLIC_ONLY_ATTR` (ya existe en `parrot.mcp.transports.websocket`) al construir `MCPServerConfig` en `_add_mcp_servers_to_tool_manager`. La marca no puede llegar como argumento de `MCPServerConfig(...)` ni venir del usuario.
4. `HttpMCPSession` y `SseMCPSession` usan `parrot.tools.egress.guarded_session()` cuando la configuración está marcada; en SSE también el listener (`sse_client.EventSource(..., session=...)`), y esa sesión se cierra en `disconnect()` y si la conexión falla. Sin marca, el comportamiento no cambia.

Fuera de alcance: `websocket.py`, `POST`, `DELETE`, restauración de preferencias, `ephemeral.py`, `user_objects.py`, QUIC, chrome-devtools. No refactorizar.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` | MODIFY | Decidir y comprobar las URLs elegidas por el usuario. |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Aplicar la comprobación y marcar la configuración. |
| `packages/ai-parrot-server/src/parrot/mcp/transports/http.py` | MODIFY | Sesión protegida para destinos marcados. |
| `packages/ai-parrot-server/src/parrot/mcp/transports/sse.py` | MODIFY | Igual, incluido el listener SSE. |
| `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` | MODIFY | Regresiones y DNS simulado. |
| `packages/ai-parrot-server/tests/integration/test_navigator_auth_1_session_mcp.py` | MODIFY | Solo si hace falta simular DNS. |
| `packages/ai-parrot-server/tests/unit/test_session_mcp_descriptors.py` | MODIFY | Solo si hace falta. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.tools.egress import EgressBlocked, guarded_session, resolve_check
from parrot.tools.tooling_policy import get_tenant_tooling_policy
from parrot.mcp.transports.websocket import PUBLIC_ONLY_ATTR
```

### Existing Signatures to Use

- `session_mcp.resolve_servers(servers, app, tenant, user_id, *, writing=False) -> list[dict]`; `SessionServer(name, url, allowed_tools, blocked_tools)`.
- `policy.mcp_servers: dict[str, HostMCPServer]`, `HostMCPServer.tenant_fields`, `policy.apply_to_global`.
- `AgentTalk._authorized_mcp_servers(agent, servers, tenant, user_id, *, writing=False)` y `_add_mcp_servers_to_tool_manager(tool_manager, mcp_configs)` en `agent.py`. `_authorized_mcp_servers` ya lanza 403 en escritura si `len(configs) != len(servers)`.
- `resolve_check(url)` asíncrona; lanza `EgressBlocked` (subclase de `OSError`). `guarded_session(**kwargs)` devuelve `aiohttp.ClientSession`.
- `HttpMCPSession.connect` crea `aiohttp.ClientSession(timeout=..., headers=...)`; `SseMCPSession.connect` arranca `_listen_sse` antes de crear `self._session`.

### Does NOT Exist

`MCPServerConfig` no tiene campo de "solo público". `UserObjectsHandler._add_mcp_servers_to_tool_manager` no tiene llamadores: no es un camino de PATCH.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/session_mcp.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/mcp/transports/http.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/mcp/transports/sse.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/integration/test_navigator_auth_1_session_mcp.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/unit/test_session_mcp_descriptors.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/session_mcp.py#resolve_servers",
    "sym:packages/ai-parrot/src/parrot/tools/egress.py#resolve_check"
  ]
}
```

## Implementation Blueprint

1. Escribir las regresiones y comprobar que fallan: PATCH con `https://127.0.0.1/mcp`, `https://169.254.169.254/mcp` y un nombre que resuelve a red privada (403, sesión sin cambios, sin cliente); descriptor ya guardado que ahora resuelve a red privada (no se conecta en el turno); HTTP y SSE marcados no alcanzan `127.0.0.1` por redirección ni por DNS; URL permitida por `mcp_endpoints` y host de operador sin cambios.
2. Añadir la comprobación en `session_mcp.py` y aplicarla en `agent.py`.
3. Usar la sesión protegida en `http.py` y `sse.py`.

## Acceptance Criteria

- [x] PATCH con un destino interno devuelve 403 sin guardar ni conectar.
- [x] Un descriptor guardado con destino interno no se conecta.
- [x] La conexión HTTP o SSE de una URL de usuario no alcanza una dirección interna por redirección ni por DNS.
- [x] URLs públicas, URLs permitidas por la política y hosts del operador siguen funcionando.
- [x] Pasan los comandos indicados.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py -q`
- `pytest packages/ai-parrot-server/tests/integration/test_navigator_auth_1_session_mcp.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_session_mcp_descriptors.py -q`

## Test Specification

Probar por los handlers y transportes reales, sustituyendo solo dependencias externas (cliente MCP, PDP, DNS). Las pruebas no deben depender de DNS ni de red externa (`example.org` debe simularse). Verificar efectos.

## Agent Instructions

Implementar en el sub-worktree asignado. Verificar rutas y firmas antes de editar. Usar el entorno compartido con PYTHONPATH del worktree. No registrar URLs con credenciales, texto de excepciones remotas ni parámetros secretos.

## Completion Note

Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 508s · Tokens: n/a. Sin correcciones de revisión.

Los tests de `test_navigator_auth_1_session_mcp.py` y `test_session_mcp_descriptors.py` no necesitaron cambios.

Verificación: los tres comandos indicados pasan (114 + 2 omitidos, 1, 26); además `test_mcp_helper_handler.py` 24 y `test_mcp_restore_hook.py` 10 (2 omitidos). Validación merge: `failed` con 36 fallos, los mismos que la ejecución final de la tarea 6.

Cambios de comportamiento: una URL propia que no resuelve o resuelve a una dirección no pública devuelve 403 en PATCH y se omite, sin log, en el turno de chat y en GET.

Revisión independiente: los criterios se cumplen. Sugerencias no aplicadas: registrar los descartes, limitar el tiempo de la consulta DNS, unificar la comprobación con `admit_destination`, quitar la rama `CancelledError` de `sse.py`, y faltan pruebas para `apply_to_global` y cancelación SSE. Las URLs permitidas por `mcp_endpoints` no usan sesión protegida.

Hallazgo previo fuera de alcance (`issue:88b3fc8b7599`, crítico): un POST de chat con `method_name` puede llamar a `add_*_mcp_server` sin ninguno de estos controles.

Reuse: R2 (`egress.resolve_check`, `guarded_session`, `PUBLIC_ONLY_ATTR`, política de tooling); nuevo solo `guard_session_destinations` y `_create_http_session`.
