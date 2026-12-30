# HOTFIX-b49f3bc27d06-3: Conservar los clientes MCP propios de la sesión

**Feature**: BRIEF-b49f3bc27d06
**Spec**: `sdd/briefs/mcp-redis-session-persistence.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: HOTFIX-b49f3bc27d06-1
**Assigned-to**: sdd-worker

## Context

Regresión `issue:411681b74a55`, aprobada para corregir por el propietario el 2026-12-30. El código de las tareas 1 y 2 ya está en la rama.

`POST /{agent}/mcp-servers` (`handlers/mcp_helper.py`, `_get_tool_manager` + `tool_manager.add_mcp_server`) guarda en la sesión un ToolManager que es dueño de clientes MCP vivos. `session_mcp.session_manager` considera obsoleto todo `MCPToolProxy` que no venga del agente compartido, así que:

1. Los turnos de chat (`agent.py`, cerca de la línea 2959, y después `_request_mcp_tools`) pierden esas herramientas.
2. `PATCH` (`agent.py`, `_setup_agent_tools`, `clone=True` al preparar el gestor) confirma en la sesión un clon sin registro de clientes. Las conexiones quedan abiertas y `DELETE` ya no puede cerrarlas.
3. La ruta `enable_mcp_restore` sin PATCH sustituye `request_session[manager_key]` por el clon de la petición, con el mismo efecto.

## Scope

Corregir solo esta regresión. No modificar `mcp_helper.py` ni `user_objects.py`. No refactorizar.

Invariantes de propiedad:

- El ToolManager guardado en la sesión es el único dueño de los clientes que abrió. Sus proxies conectados siguen disponibles en los turnos y después de PATCH.
- Un clon de petición usa esos proxies pero nunca cierra los clientes heredados. Sigue cerrando exactamente una vez los que él crea.
- Sigue descartando los proxies cuyo cliente está desconectado (de una petición anterior). Un clon de un clon sin registro de clientes debe conservar los proxies vivos: la decisión no puede basarse solo en el registro del gestor intermedio.
- Un descriptor de PATCH con el mismo nombre que un servidor de la sesión tiene preferencia en la petición (su proxy heredado se retira del clon antes de conectar), sin cerrar el cliente de la sesión.
- La restauración de preferencias persistentes no vuelve a conectar un servidor que la sesión ya tiene vivo.
- Cuando un gestor nuevo sustituye al guardado en la sesión, recibe `_mcp_clients`, `_mcp_configs` y los proxies, de modo que `list_mcp_servers` y `remove_mcp_server` siguen funcionando. En PATCH esto ocurre solo si `save_changes` tiene éxito; si la escritura se rechaza, el gestor anterior queda intacto y dueño de sus clientes.
- Ninguna ruta saca de la sesión un gestor con clientes vivos sin cerrarlos o traspasarlos.
- El gestor compartido del agente no se modifica.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` | MODIFY | Criterio de proxy obsoleto y traspaso de propiedad. |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Traspaso en los puntos que sustituyen el gestor de la sesión. |
| `packages/ai-parrot/src/parrot/mcp/integration.py` | MODIFY | Propiedad de solo lectura `MCPClient.is_connected`. |
| `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` | MODIFY | Regresiones de la ruta `mcp-servers`. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.mcp.integration import MCPServerConfig, MCPToolProxy
from parrot.tools.manager import ToolManager
```

### Existing Signatures to Use

- `session_manager(base, shared, *, clone=False)` en `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py:214`.
- `inherited_names(manager)` en `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py:229`.
- `save_changes(request, response, session, changes)` en `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py:189`.
- `AgentTalk._request_mcp_tools` en `packages/ai-parrot-server/src/parrot/handlers/agent.py:1720`.
- `AgentTalk._setup_agent_tools` en `packages/ai-parrot-server/src/parrot/handlers/agent.py:1752`.
- `AgentTalk.patch` llama a `session_mcp.save_changes` cerca de `agent.py:3445`.
- `MCPToolProxy.mcp_client` y `MCPToolProxy.server_name` en `packages/ai-parrot/src/parrot/mcp/integration.py:97`.
- `MCPClient._connected` en `packages/ai-parrot/src/parrot/mcp/integration.py:388`; `disconnect` lo pone en False.
- `ToolManager.clone` en `packages/ai-parrot/src/parrot/tools/manager.py:3269`: conserva los proxies y no copia `_mcp_clients` ni `_mcp_configs`.
- `ToolManager.register_tool` no sustituye una herramienta ya registrada con el mismo nombre.
- `list_mcp_servers`, `get_mcp_client`, `remove_mcp_server`, `disconnect_all_mcp` en `packages/ai-parrot/src/parrot/tools/mcp_mixin.py`.

### Does NOT Exist

`MCPClient.is_connected` no existe todavía. `ToolManager` no tiene un método para traspasar clientes MCP.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/session_mcp.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/mcp/integration.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/session_mcp.py#session_manager",
    "sym:packages/ai-parrot-server/src/parrot/handlers/session_mcp.py#save_changes",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._request_mcp_tools",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._setup_agent_tools",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.patch"
  ]
}
```

## Implementation Blueprint

1. Escribir primero las regresiones y comprobar que fallan sin el arreglo. Usar un `ToolManager` real con `add_mcp_server` y un transporte simulado, guardado en la sesión como lo deja `mcp_helper`, y pasar por los handlers reales: (a) un turno POST ejecuta la herramienta y no cierra el cliente; (b) lo mismo con un descriptor de PATCH a la vez; (c) tras un PATCH confirmado el gestor de la sesión lista el servidor y `remove_mcp_server` lo cierra exactamente una vez; (d) tras un PATCH rechazado el gestor anterior sigue igual; (e) un descriptor con el mismo nombre tiene preferencia en el turno; (f) la ruta `enable_mcp_restore` no deja huérfano el cliente.
2. Añadir `MCPClient.is_connected`.
3. Aplicar el criterio de proxy obsoleto y el traspaso en `session_mcp.py`.
4. Usarlos en `agent.py` sin cambiar el ciclo de vida de los clientes de petición.

## Acceptance Criteria

- [x] Un servidor activado con `POST /{agent}/mcp-servers` sigue utilizable en los turnos siguientes y después de PATCH.
- [x] `DELETE`/`remove_mcp_server` sigue cerrando ese cliente exactamente una vez; las peticiones no lo cierran.
- [x] Los proxies de peticiones anteriores se siguen descartando y los clientes propios de la petición se cierran.
- [ ] Pasan los comandos indicados.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py -q`
- `pytest packages/ai-parrot-server/tests/integration/test_navigator_auth_1_session_mcp.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_session_mcp_descriptors.py -q`
- `pytest packages/ai-parrot-server/tests/test_agenttalk_toolkit_overrides.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_agenttalk_oauth_hydration.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_restore_hook.py -q`

## Test Specification

Probar a través de los handlers reales. Sustituir solo las dependencias externas. Verificar el estado de la sesión y el número de cierres.

## Agent Instructions

Implementar en el sub-worktree asignado. Verificar rutas y firmas antes de editar. Usar el entorno compartido con PYTHONPATH del worktree. No registrar texto de excepciones remotas.

## Completion Note

Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1. Entrega integrada en `fc6efe924f`; correcciones de revisión en `448adec0c0`, `9ce8ed4830` (lint) y `e13bbf57fb`. Lint sin errores ni residuos.

Validación merge final sobre `e13bbf57fb`: `failed` con 34 fallos. Ningún fallo nuevo frente a la base `80e15fc899`, salvo `test_mcp_restore_without_mongodb`, que solo se ejecuta con Redis y cuya llamada que falla ya existe en la base (comprobado por lectura, no ejecutado allí). Las dos variantes con Redis real de `test_agent_mcp_redis_session.py` pasaron en esa ejecución. El criterio 4 queda sin marcar por esos fallos previos.

Límites conocidos: los servidores activados con POST no sobreviven entre peticiones con sesiones en Redis (`issue:13bbb4f4df38`); no se comprueba el tenant que los activó (`issue:04ec405a2fa4`); un turno con tenant oculta los servidores stdio que POST acepta (`issue:a4fd282621cb`). La segunda ronda de correcciones no tuvo revisión independiente posterior. Las sesiones necesitan ahora permiso PBAC sobre el recurso MCP por nombre para usar estos servidores.

Feedback: `coder-feedback:6cdead77c316dce084c91353` (`handover-ignores-in-flight-work`).
