# HOTFIX-b49f3bc27d06-2: Restaurar las herramientas en una sesión fría y cerrar los clientes por petición

**Feature**: BRIEF-b49f3bc27d06
**Spec**: `sdd/briefs/mcp-redis-session-persistence.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: L
**Depends-on**: HOTFIX-b49f3bc27d06-1
**Assigned-to**: sdd-worker

## Context

En FEAT-1089 (f8a0908fbd), `packages/ai-parrot-server/src/parrot/handlers/agent.py:998` guarda un ToolManager en la sesión. En la instalación inspeccionada, navigator_session/data.py:184 reserva los objetos no serializables para memoria y navigator_session/storages/redis.py:301 escribe solo session_data(). En la línea 2735 del handler la recuperación en frío hidrata toolkits OAuth, sin reconstruir los servidores de PATCH. En ambas ramas, `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:315` guarda también un diccionario cuando se usa tool_config. Ese camino necesita restauración y filtrado de datos sensibles.

## Scope

Restaurar las herramientas en una sesión fría y cerrar los clientes por petición. Mantener los límites del brief y dejar fuera la autenticación MCP autónoma y cualquier cambio en el otro seguimiento de FEAT-1089.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Integrar PATCH, POST y listado con la política y el ciclo de vida de la petición. |
| `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` | MODIFY | Evitar persistencia duplicada de credenciales y conexiones de tool_config. |
| `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` | MODIFY | Integrar almacenamiento y ciclo de vida de los descriptores. |
| `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` | MODIFY | PATCH y POST con sesiones diferentes reconstruidas desde Redis; regresiones de cierre y de logs. |
| `packages/ai-parrot/src/parrot/mcp/integration.py` | MODIFY | Cerrar el transporte si falla la conexión y no registrar el texto del error remoto. |
| `packages/ai-parrot/src/parrot/tools/mcp_mixin.py` | MODIFY | No registrar el texto del error remoto al añadir, limpiar o desconectar servidores. |
| `packages/ai-parrot/tests/unit/test_mcp_restore_hook.py` | MODIFY | Usar un doble asíncrono para el filtro de permisos MCP. |

Ampliación de alcance aprobada por el propietario el 2026-12-30 (issue:430b7cc2b487, issue:9e9c7ea2105a, issue:974559a3cc33). El código de la primera entrega ya está en la rama; quedan estos cambios.

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.tools.spec import agent_tooling_ref
from parrot.tools.manager import ToolManager
```

### Existing Signatures to Use

Referencias verificadas en dev (9a59494a18), salvo las indicadas en FEAT-1089 (f8a0908fbd). Comprobar las firmas tras integrar la rama de origen.

- `AgentTalk.patch` en `packages/ai-parrot-server/src/parrot/handlers/agent.py:3258`.
- `AgentTalk._setup_agent_tools` en `packages/ai-parrot-server/src/parrot/handlers/agent.py:1757`.
- `AgentTalk._add_session_mcp_servers` en `packages/ai-parrot-server/src/parrot/handlers/agent.py:970` (FEAT-1089).
- `AgentTalk._add_mcp_servers_to_tool_manager` en `packages/ai-parrot-server/src/parrot/handlers/agent.py:1063`.
- `AgentTalk._hydrate_cold_session` en `packages/ai-parrot-server/src/parrot/handlers/agent.py:1112`.
- `AgentTalk._post_with_agent` en `packages/ai-parrot-server/src/parrot/handlers/agent.py:2692`.
- `AgentTalk.get` en `packages/ai-parrot-server/src/parrot/handlers/agent.py:3474`.
- `AgentTalk._filter_mcp_servers_for_user` en `packages/ai-parrot-server/src/parrot/handlers/agent.py:685`.
- `UserObjectsHandler.configure_tool_manager` en `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:236`.
- `MCPToolManagerMixin.remove_mcp_server` en `packages/ai-parrot/src/parrot/tools/mcp_mixin.py:363`.
- `agent_tooling_ref` en `packages/ai-parrot/src/parrot/tools/spec.py:74`.

### Does NOT Exist

El dev de referencia todavía carece de AgentTalk._add_session_mcp_servers. SessionData no serializa gestores vivos.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/user_objects.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/session_mcp.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/mcp/integration.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/tools/mcp_mixin.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/test_mcp_restore_hook.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.patch",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._setup_agent_tools",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._add_session_mcp_servers",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._add_mcp_servers_to_tool_manager",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._hydrate_cold_session",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.get",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._filter_mcp_servers_for_user",
    "sym:packages/ai-parrot-server/src/parrot/handlers/user_objects.py#UserObjectsHandler.configure_tool_manager",
    "sym:packages/ai-parrot/src/parrot/tools/mcp_mixin.py#MCPToolManagerMixin.remove_mcp_server",
    "sym:packages/ai-parrot/src/parrot/tools/spec.py#agent_tooling_ref",
    "sym:packages/ai-parrot/src/parrot/mcp/integration.py#MCPClient.connect",
    "sym:packages/ai-parrot/src/parrot/mcp/integration.py#MCPClient.disconnect",
    "sym:packages/ai-parrot/src/parrot/tools/mcp_mixin.py#MCPToolManagerMixin.add_mcp_server"
  ]
}
```

## Implementation Blueprint

1. Confirmar la presencia del aislamiento de FEAT-1089. Aplicar las comprobaciones de identidad y PBAC antes de procesar mcp_servers y tool_config.mcp_servers. Evitar dobles conexiones y la copia de parámetros sensibles a la clave heredada de tool_config. Conservar las herramientas ajenas a MCP.
2. Preparar el cambio en un gestor exclusivo del llamante, propagar fallos de conexión y confirmar la escritura con la API de sesión instalada. Tratar un rechazo explícito del backend como error. Evitar doble guardado por el middleware. No confirmar una actualización fallida ni perder la configuración previa.
3. En POST, tras recuperar los toolkits OAuth, leer la configuración del ámbito actual aunque haya un gestor parcial. Revalidar permisos antes de cada reconexión y filtrar herramientas antes de ejecutar. Hacer coherente el listado GET sin exponer parámetros. Respetar la restauración de preferencias persistentes y no duplicar servidores.
4. Cerrar solo clientes creados por la petición al concluir su uso, también en error, cancelación, cambio de configuración y fin de streaming. No cerrar clientes heredados del agente ni dejar referencias compartidas. Verificar los puntos de salida de PATCH y POST.

### Ampliación (trabajo pendiente)

Los pasos 1 a 4 ya están implementados en la rama. Implementar solo lo siguiente, sin refactorizar nada más.

5. `MCPClient.connect` (integration.py): si `list_tools` falla tras `session.connect()`, el `disconnect()` actual vuelve sin hacer nada porque `_connected` es False. Cerrar la sesión exactamente una vez también en ese caso y en una cancelación (`asyncio.CancelledError`), y relanzar el error original aunque el cierre falle. Un `disconnect()` posterior no debe cerrar de nuevo.
6. Logs: en los fallos de conexión, alta, limpieza y desconexión de `MCPClient.connect` y de `MCPToolManagerMixin` (mcp_mixin.py), registrar el nombre del servidor y `type(e).__name__`, nunca el texto de la excepción ni `exc_info`. Revisar también los registros de `MCPEnabledMixin.add_mcp_server` y de la ejecución de `MCPToolProxy` en integration.py. La excepción propagada no cambia.
7. `test_mcp_restore_hook.py`: en `_make_self`, definir `_filter_mcp_servers_for_user` como `AsyncMock` que devuelve las configuraciones recibidas. No debilitar aserciones.
8. Añadir en `test_agent_mcp_redis_session.py` regresiones que fallen sin el arreglo: fallo de `list_tools` cierra la sesión una sola vez, y un error con un secreto simulado no aparece en los logs.

## Acceptance Criteria

- [x] Ejecutar PATCH, guardar en un Redis de prueba aislado y recargar una nueva sesión para POST en un handler distinto. Invocar la herramienta con un transporte simulado. Verificar uso real de Redis y documentar cualquier prueba omitida.
- [x] Probar el mismo flujo con tool_config, gestores calientes, revocación de política entre peticiones, dos sesiones concurrentes y cambio de tenant. El gestor compartido y las herramientas OAuth permanecen intactos.
- [ ] Simular rechazo al guardar, fallo parcial de conexión y cancelación de streaming. Comprobar respuestas de error, ausencia de éxito ficticio y cierre exactamente una vez por cliente propio. El listado y los logs no contienen secretos.
- [ ] Pasan los comandos indicados y la revisión de lint de los archivos afectados.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py -q`
- `pytest packages/ai-parrot-server/tests/integration/test_navigator_auth_1_session_mcp.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_session_mcp_descriptors.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_mcp_persistence_redis.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_restore_hook.py -q`

## Test Specification

Probar a través de los handlers reales. Sustituir solo las dependencias externas necesarias. Verificar los resultados observables y el estado después de cada petición.

## Agent Instructions

Implementar ahora en la rama local de ejecución del brief, que ya incluye FEAT-1089 en 9b774ce9f4. Revalidar contra dev antes de publicar. Revisar dependencias en `sdd/briefs/mcp-redis-session-persistence.index.json`. Verificar rutas y firmas antes de implementar. Usar el entorno compartido con PYTHONPATH del worktree, registrar resultados en `artifacts/logs/` y cerrar con el flujo SDD del repositorio.

## Completion Note

### Cierre tras la ampliación (verificación parcial, con pendientes)

Estado actualizado a `done`: la regresión pendiente `issue:411681b74a55` pasa a HOTFIX-b49f3bc27d06-3, aprobada por el propietario el 2026-12-30. Los pendientes y las comprobaciones diferidas descritos abajo siguen vigentes.

Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1. Los pasos 5 a 8 se integraron en `5e5051153f`. `9734147f8b` corrige 10 pruebas de AgentTalk que la primera entrega había roto: un POST sin almacén de sesión configurado volvía a fallar y `session_manager` clonaba gestores sin servidores MCP. Lint sin errores ni residuos.

Comandos de la tarea: 57 éxitos y 4 omisiones, más 10 éxitos y 2 omisiones en `test_mcp_restore_hook.py`. La validación merge final (`bf4b7775:HOTFIX-b49f3bc27d06-2:merge-final`) termina en `failed` con 51 fallos; todos se reproducen en el árbol base `80e15fc899`.

Host deferred: casos Redis reales de `test_agent_mcp_redis_session.py` y `test_mcp_persistence_redis.py` :: command=`pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py packages/ai-parrot-server/tests/unit/test_mcp_persistence_redis.py -q` :: prerequisite=Redis local

La revisión independiente encontró una regresión no resuelta (`issue:411681b74a55`, major): AgentTalk descarta y no cierra los clientes MCP activados con `POST /{agent}/mcp-servers` cuando la sesión conserva el gestor. Afecta a los criterios 2 y 3. Otros hallazgos: `issue:ef0bd477f89f`, `issue:f17dfd98cedf`, `issue:4481d566aac4`, `issue:1353440ccfed`. PATCH ahora rechaza `headers`, `auth_config` y `transport`; requiere nota de versión.

### Primera entrega

Implementación en `509e29ffd9`, formato en `d4e1cc1dca` y guardado único de PATCH mixto en `5eb99e5be49471e96328aac1392870cf15191a0b`.

Tras la revisión independiente se corrigieron la validación de preferencias y la reversión de cambios de contexto al rechazarse la escritura en `7335de4af6`. Revisión de código tras formato en `a8b3e45c413344cc5dfce06ca4ae45eeb995a939`.

En `ddb9cbf863` se validaron también los nombres resueltos por las fábricas, se reservaron los servidores heredados y se amplió la reversión de los índices del catálogo. La revisión de implementación tras el formato es `b981c4a7c06ccc8c9aa564e764e7e67dc9d1a21b`.

Las 24 pruebas nuevas pasaron, incluidas las dos variantes sobre Redis real con claves únicas, rechazo de una escritura obsoleta, ejecución del proxy, cancelación y limpieza tras un fallo de registro. Ruff, Black y lint de SDD sin errores. Los cinco archivos de prueba del brief suman 57 éxitos, 6 fallos y 2 omisiones previstas por importación correcta. Evidencias en `artifacts/logs/b49f3bc27d06-{baseline,verified-head,verified-head-lint,aggregate-lint,transport-baseline,upstream-error}.log`.

Reuse Assessment | `ToolManager.clone` conserva los proxies y crea un registro de clientes independiente. Se excluyen los proxies obsoletos del usuario antes de restaurar.
Decision | Se reutilizan las políticas MCP y de herramientas, `TenantToolingPolicy.resolve_mcp`, la pila de salida del turno y `disconnect_all_mcp`. Se comprueba el rechazo explícito de Navigator antes de confirmar PATCH.
Close | Bloqueado por tres archivos fuera del alcance. En `test_mcp_restore_hook.py` el doble de la comprobación asíncrona de permisos es síncrono y los mismos seis casos fallan en la base. En `parrot/mcp/integration.py` un error de `list_tools` tras conectar deja el transporte sin cerrar antes de que el gestor registre el cliente. Ese módulo y `parrot/tools/mcp_mixin.py` registran el texto del error remoto, que puede contener datos sensibles. No se ha modificado ninguno de esos archivos.
