---
kind: brief
slug: mcp-redis-session-persistence
key: "b49f3bc27d06"
base_branch: dev
source:
  type: ledger
  ref: "issue:b49f3bc27d06"
  url: null
jira_issue_key: null
ledger_issue: "issue:b49f3bc27d06"
ledger_issues: ["issue:b49f3bc27d06"]
claim_actor: "agent:sdd-brief"
created: "2026-12-30"
---

# Conservar la configuración MCP de AgentTalk entre peticiones con Redis

## Problem

El ledger registra un bug major de FEAT-1089. PATCH confirma la configuración de servidores MCP y el POST siguiente pierde las herramientas al recargar la sesión desde Redis. Además quedan conexiones abiertas.

> Since fbc04ef174 the requested MCP servers go to the caller's session ToolManager, not the shared agent (fixes issue:3555519827a4). navigator SessionData keeps a ToolManager in memory only, so with RedisStorage the next request loads a session without it: PATCH reports success but later POSTs do not have those tools. The tool_config path already had this limit. MCP clients opened by each PATCH are also never disconnected. Suggested fix: persist the MCP config per user and agent (MCPPersistenceService) and reconnect, or cache managers server-side.

## Root cause

En FEAT-1089 (f8a0908fbd), `packages/ai-parrot-server/src/parrot/handlers/agent.py:998` guarda un ToolManager en la sesión. En la instalación inspeccionada, navigator_session/data.py:184 reserva los objetos no serializables para memoria y navigator_session/storages/redis.py:301 escribe solo session_data(). En la línea 2735 del handler la recuperación en frío hidrata toolkits OAuth, sin reconstruir los servidores de PATCH. En ambas ramas, `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:315` guarda también un diccionario cuando se usa tool_config. Ese camino necesita restauración y filtrado de datos sensibles.

## Research findings

Dependencia de implementación. El dev inspeccionado aún llama a _add_mcp_servers sobre el agente en `packages/ai-parrot-server/src/parrot/handlers/agent.py:1790`. La rama local de ejecución ya incluye fbc04ef174. Verificar el test de aislamiento de FEAT-1089 antes de cambiar el handler. Conservar ese aislamiento. No revertir el cambio ni tomar la rama en desarrollo como base de publicación.

El test de FEAT-1089 usa un dict en una sola petición. El servicio persistente de preferencias usa usuario, agente y nombre en `packages/ai-parrot-server/src/parrot/handlers/mcp_persistence.py:56`. Reutilizar ese ámbito para PATCH compartiría preferencias entre sesiones. La sesión Navigator ya ofrece un ciclo de vida y un almacén para descriptores serializables. La resolución de tenants y la autenticación MCP autónoma se tratan por separado.

## Decisions

- Mantener la duración de la sesión. Guardar solo descriptores permitidos o referencias a configuración de servidor, vinculados a tenant, usuario, agente y sesión autenticados. Sin caché global de gestores ni migración al almacén de preferencias.
- Aplicar las políticas al guardar y volver a comprobarlas antes de conectar y usar las herramientas. Rechazar configuraciones que requieran persistir secretos sin referencia segura. Evitar éxitos ficticios al fallar la conexión o la escritura.
- Cubrir las dos formas de PATCH, sesiones frías y calientes, cancelación, revocación y sustitución. Mantener el comportamiento de las herramientas ajenas a MCP y la restauración de preferencias explícitamente guardadas. No modificar el transporte WebSocket.
- Excepción para HOTFIX-b49f3bc27d06-6 (2026-12-30). El propietario aprobó corregir el acceso a red interna de POST; para ello el orquestador permite un único cambio en el transporte WebSocket: usar la sesión protegida cuando el destino lo eligió el usuario. El propietario no aprobó este punto de forma expresa; se le informa al cerrar. Los destinos de operador no cambian.

## Fix plan

- HOTFIX-b49f3bc27d06-1 — Guardar descriptores MCP seguros con el alcance de la sesión Navigator.
- HOTFIX-b49f3bc27d06-2 — Restaurar las herramientas en una sesión fría y cerrar los clientes por petición.

## Validation commands

Validar ahora sobre la revisión local 9b774ce9f4 de FEAT-1089, con el entorno compartido activo y los directorios src de ai-parrot-server y ai-parrot del worktree en PYTHONPATH. Guardar los registros en `artifacts/logs/`.

- `pytest packages/ai-parrot-server/tests/unit/test_session_mcp_descriptors.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_mcp_persistence_redis.py -q`
- `pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py -q`
- `pytest packages/ai-parrot-server/tests/integration/test_navigator_auth_1_session_mcp.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_restore_hook.py -q`
