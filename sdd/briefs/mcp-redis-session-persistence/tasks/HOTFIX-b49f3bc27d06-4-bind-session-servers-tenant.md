# HOTFIX-b49f3bc27d06-4: Ligar los servidores MCP de sesión al tenant y rechazar en POST lo no permitido

**Feature**: BRIEF-b49f3bc27d06
**Spec**: `sdd/briefs/mcp-redis-session-persistence.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M
**Depends-on**: HOTFIX-b49f3bc27d06-1
**Assigned-to**: sdd-worker

## Context

Aprobado por el propietario el 2026-12-30.

- `issue:04ec405a2fa4`: un servidor activado con `POST /{agent}/mcp-servers` bajo un tenant se sigue listando y ejecutando tras cambiar de tenant en la misma sesión.
- `issue:a4fd282621cb`: POST acepta (200) servidores stdio para un tenant que después los turnos ocultan.

## Scope

1. POST resuelve el tenant en el servidor con `get_scope_resolver(app).resolve(request)`, igual que el turno de chat, nunca desde el cuerpo. Un `HTTPException` se propaga; cualquier otro fallo responde 503 (fail closed). No usar `resolve_request_tenant`, que degrada un fallo a `None`.
2. POST aplica `session_mcp.resolve_preference(config, app, tenant, user_id)` ANTES de guardar secretos en Vault, persistir la preferencia o abrir un cliente. Si devuelve `None`, responde 403 sin efectos secundarios y sin repetir parámetros. Si devuelve una configuración, conectar con esa. Así un tenant no puede activar stdio.
3. Registrar el tenant activador en la configuración del cliente ANTES de `add_mcp_server`, de modo que viaje con `_mcp_configs` (`adopt_clients` comparte ese registro).
4. En el turno, ocultar un servidor propio de la sesión cuyo tenant registrado difiera del actual (sin registro equivale a `None`). No cerrar el cliente.
5. Un POST de un servidor ya activo bajo OTRO tenant no responde "already active" ni devuelve sus herramientas: tras pasar la política, cierra el cliente anterior una vez y activa el nuevo. Con el mismo tenant se mantiene el comportamiento actual.

Fuera de alcance: GET activos, DELETE, la persistencia en DocumentDB y la restauración de preferencias. No refactorizar.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` | MODIFY | Tenant, política previa a efectos y registro del activador. |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Comparar el tenant registrado en `_shadow_refused_session_servers`. |
| `packages/ai-parrot-server/src/parrot/handlers/session_mcp.py` | MODIFY | Ayudas para registrar y leer el tenant activador. |
| `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` | MODIFY | Regresiones de cambio de tenant y de rechazo en POST. |
| `packages/ai-parrot/tests/unit/test_mcp_helper_handler.py` | MODIFY | Proveer el resolvedor de ámbito a las pruebas existentes de POST sin debilitar aserciones. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.handlers.scope import get_scope_resolver
from parrot.handlers import session_mcp
```

`mcp_helper.py` importa módulos hermanos como `parrot.handlers.*`.

### Existing Signatures to Use

- `MCPHelperHandler.post` en `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py`: hoy guarda en Vault antes de llamar a la fábrica; hay que construir y validar la configuración primero.
- `_get_tool_manager(request, agent_id)` en el mismo archivo.
- `resolve_preference(config, app, tenant, user_id)` en `session_mcp.py`.
- `AgentTalk._shadow_refused_session_servers` en `agent.py`.
- `get_scope_resolver` en `packages/ai-parrot-server/src/parrot/handlers/scope.py`.
- `MCPToolManagerMixin.get_mcp_config`, `list_mcp_servers`, `add_mcp_server`, `remove_mcp_server`.

### Does NOT Exist

`MCPServerConfig` no tiene hoy ningún campo de tenant activador.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/agent.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/session_mcp.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/test_mcp_helper_handler.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py#MCPHelperHandler.post",
    "sym:packages/ai-parrot-server/src/parrot/handlers/session_mcp.py#resolve_preference",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._shadow_refused_session_servers"
  ]
}
```

## Implementation Blueprint

1. Escribir primero las regresiones por el handler POST real y por un turno real, y comprobar que fallan sin el arreglo. El cambio de tenant debe probarse con la MISMA política para ambos tenants.
2. Reordenar POST: validar, fábrica, tenant, política, duplicado, Vault, conexión, persistencia.
3. Añadir la comparación de tenant al turno.

## Acceptance Criteria

- [ ] Con políticas idénticas, un servidor activado bajo un tenant no se lista ni ejecuta bajo otro, y su cliente sigue abierto.
- [ ] POST de un servidor stdio para un tenant responde 403 sin Vault, sin persistencia y sin cliente. Sin tenant sigue funcionando como antes.
- [ ] POST bajo otro tenant de un servidor ya activo lo sustituye y cierra el anterior una sola vez.
- [ ] Un fallo al resolver el ámbito responde 503 sin efectos.
- [ ] Pasan los comandos indicados.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_helper_handler.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_session_mcp_descriptors.py -q`
- `pytest packages/ai-parrot-server/tests/studio/test_tooling_identity.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_thales_handler.py -q`

## Test Specification

Probar a través de los handlers reales, sustituyendo solo dependencias externas. Verificar efectos secundarios (Vault, persistencia, clientes abiertos y cerrados).

## Agent Instructions

Implementar en el sub-worktree asignado. Verificar rutas y firmas antes de editar. Usar el entorno compartido con PYTHONPATH del worktree. No registrar texto de excepciones remotas ni parámetros secretos.

## Completion Note

(pendiente)
