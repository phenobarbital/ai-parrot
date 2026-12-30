# HOTFIX-b49f3bc27d06-6: POST de mcp-servers debe aplicar permisos y rechazar destinos internos

**Feature**: BRIEF-b49f3bc27d06
**Spec**: `sdd/briefs/mcp-redis-session-persistence.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: HOTFIX-b49f3bc27d06-5
**Assigned-to**: sdd-worker

## Context

Aprobado por el propietario el 2026-12-30. `issue:1812e7081f0b`: `POST /{agent}/mcp-servers` no comprueba el acceso al agente ni el filtro PBAC de servidores MCP que aplican `PATCH` y la restauración. `issue:c18f1cca282f`: acepta destinos internos (loopback, red privada, metadatos de la nube).

## Scope

1. `POST` comprueba primero `authorize_protected_action(request, action="agent:configure", resource_name=agent_id)` (como `PATCH`), antes de leer el cuerpo. Un rechazo no tiene efectos.
2. `POST` aplica el filtro PBAC de servidores MCP sobre el slug (`req.server`) antes de llamar a la factoría, y sobre `mcp_config.name` si difiere, antes de cualquier secreto, preferencia o cliente. Denegado: 403.
3. Mover el cuerpo de `AgentTalk._filter_mcp_servers_for_user` a una función en `session_mcp.py` que reciba `admit` y `build_context` como argumentos; el método de `AgentTalk` delega en ella pasando sus propios nombres de módulo (`filter_protected_resources`, `self._build_eval_context`), sin cambiar su comportamiento.
4. Rechazar (403, sin efectos) destinos elegidos por el usuario que no sean públicos:
   - `websocket`: `url` con esquema `ws`, `wss`, `http` o `https`, y `parrot.tools.egress.resolve_check(url)`.
   - `quic`: `host` es un literal IP o casa `^[A-Za-z0-9.-]+$`, y `resolve_check` del host (IPv6 entre corchetes).
   - `chrome-devtools`: `browser_url` distinto del valor por defecto del catálogo pasa `resolve_check`; el valor por defecto se sigue admitiendo.
   - `netsuite`: `account_id` casa `^[A-Za-z0-9_-]+$`; se comprueba antes de la factoría (va dentro del nombre de host).
   - Los servidores registrados por el operador (cuando `resolve_preference` devuelve una configuración distinta de la candidata) quedan exentos de la comprobación de URL/host.
5. La restauración de preferencias aplica la misma comprobación de destino y omite el servidor rechazado.
6. El transporte websocket usa `parrot.tools.egress.guarded_session()` cuando la configuración está marcada como solo pública, para que las redirecciones y la resolución DNS no alcancen direcciones internas. Las configuraciones de operador siguen con `ClientSession()`.

Fuera de alcance: `DELETE`, `PATCH`, `get_bot` sin request, `cert_path`, el registro global del proveedor OAuth de NetSuite, secretos en claro y persistencia entre peticiones. No refactorizar.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` | MODIFY | Filtro PBAC compartido y comprobación de destino. |
| `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` | MODIFY | Aplicar permisos y destino en POST. |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Delegar el filtro y comprobar destino al restaurar. |
| `packages/ai-parrot-server/src/parrot/mcp/transports/websocket.py` | MODIFY | Sesión protegida para destinos de usuario. |
| `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` | MODIFY | Pruebas de permisos, destinos, restauración y transporte. |
| `packages/ai-parrot/tests/unit/test_mcp_helper_handler.py` | MODIFY | Simular la autorización sin debilitar aserciones. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.handlers.navigator_access import authorize_protected_action, filter_protected_resources
from parrot.auth.eval_context import build_eval_context
from parrot.tools.egress import EgressBlocked, guarded_session, resolve_check
from navigator_auth.abac.policies.resources import ResourceType
```

### Existing Signatures to Use

- `authorize_protected_action(request, *, action, resource_name)` lanza `HTTPForbidden`, `HTTPUnauthorized` o `HTTPServiceUnavailable`.
- `AgentTalk._filter_mcp_servers_for_user(configs)` en `agent.py`; `evaluator.filter_resources(ctx, ResourceType.MCP, names, "tool:execute").allowed`.
- `resolve_preference(config, app, tenant, user_id)` en `session_mcp.py`: devuelve `config`, la configuración de operador, o `None`.
- `resolve_check(url)` asíncrona; lanza `EgressBlocked`. `guarded_session()` devuelve `aiohttp.ClientSession`.
- `WebSocketMCPSession.connect` crea `self._session = ClientSession()`.
- `_registry.get_server(name).params[*].default` en `mcp_helper.py`.

### Does NOT Exist

No hay un filtro PBAC de MCP fuera de `AgentTalk`. `MCPServerConfig` no tiene un campo de "solo público"; se marca con un atributo, como `bind_activator_tenant`. No existe `params["api_base"]` en el catálogo.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/session_mcp.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/mcp/transports/websocket.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/test_mcp_helper_handler.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/session_mcp.py#resolve_preference",
    "sym:packages/ai-parrot/src/parrot/tools/egress.py#resolve_check"
  ]
}
```

## Implementation Blueprint

1. Escribir las regresiones y comprobar que fallan: agente denegado, servidor MCP denegado, `ws://169.254.169.254/x`, QUIC a `127.0.0.1`, `browser_url` privado, `account_id` con `/`, preferencia guardada con destino interno, transporte marcado contra `127.0.0.1`.
2. Extraer el filtro, añadir la comprobación de destino y el marcado en `session_mcp.py`.
3. Aplicarlos en `post()` y en la restauración; usar `guarded_session()` en el transporte.

## Acceptance Criteria

- [x] Un usuario sin permiso sobre el agente o sobre el servidor MCP recibe 403 y no hay Vault, persistencia ni cliente.
- [x] `POST` rechaza destinos internos de websocket, quic y chrome-devtools y un `account_id` inválido, sin efectos.
- [x] El `browser_url` por defecto, los destinos públicos y los servidores de operador siguen funcionando.
- [x] La restauración no conecta una preferencia con destino interno.
- [x] Un websocket de usuario no alcanza una dirección interna por redirección ni por DNS.
- [ ] Pasan los comandos indicados.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_helper_handler.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_restore_hook.py -q`
- `pytest packages/ai-parrot-server/tests/studio/test_tooling_identity.py -q`

## Test Specification

Probar por los handlers reales, sustituyendo solo dependencias externas (Vault, DocumentDB, cliente MCP, PDP, DNS). Las pruebas no deben depender de DNS ni de red. Verificar efectos.

## Agent Instructions

Implementar en el sub-worktree asignado. Verificar rutas y firmas antes de editar. Usar el entorno compartido con PYTHONPATH del worktree. No registrar URLs con credenciales, texto de excepciones remotas ni parámetros secretos.

## Completion Note

Seat: sonnet · Backend: native · Model: sonnet · Attempts: 2 (el primero, gpt-6.2-sol, no editó nada: el brief prohibía tocar el transporte WebSocket) · Tokens: 232856. Entrega integrada en `da17fe0550`; correcciones de revisión en `956b27b572` y `774622b118`.

Correcciones de revisión: la restauración pasaba a la factoría parámetros no declarados guardados antes de esta rama (permitía ejecutar un comando); ahora solo pasa los del catálogo, y omite el registro si guardaba restricciones de herramientas que no se pueden aplicar. Se ajustó una aserción de `test_mcp_restore_hook.py` que esperaba reenviar `transport`.

Cambios de comportamiento: POST exige PDP y `agent:configure`.

Reuse: R2 (filtro de `AgentTalk`, `authorize_protected_action`, `egress.resolve_check` y `guarded_session`, `resolve_preference`); solo es nuevo el reparto por servidor de la comprobación de destino.

Validación merge sobre `774622b118`: `failed` con 36 fallos; ninguno nuevo frente a la primera ejecución de esta tarea. De los 13 que no estaban en la ejecución de la tarea 5, 12 fallan igual sobre `0d9674a9d7` y `test_mcp_restore_without_mongodb` falla en un acceso a `self.request` anterior a esta tarea (comprobado por lectura). El último criterio queda sin marcar por ellos.

Pendiente en el host: `test_real_redis_round_trip` (requiere Redis local).

Límites conocidos: PATCH con URL interna (`issue:3d6a5f91d4a0`), chrome-devtools y QUIC (`issue:01d99fd8fd81`), transporte QUIC roto (`issue:7d827c1d4594`), logs WebSocket (`issue:b1f6d281e039`), NetSuite (`issue:66b5174d493d`).
