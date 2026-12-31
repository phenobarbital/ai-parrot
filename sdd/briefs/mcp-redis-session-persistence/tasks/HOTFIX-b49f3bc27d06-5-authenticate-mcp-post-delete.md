# HOTFIX-b49f3bc27d06-5: POST y DELETE de mcp-servers deben identificar al usuario autenticado

**Feature**: BRIEF-b49f3bc27d06
**Spec**: `sdd/briefs/mcp-redis-session-persistence.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: HOTFIX-b49f3bc27d06-4
**Assigned-to**: sdd-worker

## Context

Aprobado por el propietario el 2026-12-30. `issue:43a50dd8292c`: `POST /{agent}/mcp-servers` y `DELETE /{agent}/mcp-servers/{server}` responden 401 a usuarios autenticados. `_get_user_id_from_handler` lee `handler._session`, que nada asigna; `@user_session()` asigna `handler.session`. Las pruebas lo ocultaban asignando `_session` a mano.

## Scope

1. `_get_user_id_from_handler` resuelve el usuario con `parrot.auth.session_identity.resolve_user_id(handler.request, handler.session)`, la misma función que usan el turno de chat y la restauración de preferencias, para que POST guarde y DELETE borre con el mismo id que se lee después.
2. Sin sesión o sin usuario resoluble, sigue respondiendo 401.
3. Las pruebas deben pasar por los decoradores reales (`is_authenticated`, `user_session`) sin asignar `_session` ni `session` a mano.

Fuera de alcance: `credentials.py` (`issue:7747b75aa7d6`), tenant en preferencias o credenciales (`issue:fcdf25acdf61`), la persistencia entre peticiones con sesiones Redis y el resto de la lógica de POST y DELETE. No refactorizar.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py` | MODIFY | Resolver el usuario autenticado. |
| `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` | MODIFY | Quitar la asignación manual y probar POST y DELETE por los decoradores reales. |
| `packages/ai-parrot/tests/unit/test_mcp_helper_handler.py` | MODIFY | Adaptar `_make_handler` a `session` sin debilitar aserciones. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.auth.session_identity import resolve_user_id
```

### Existing Signatures to Use

- `resolve_user_id(request, session=None) -> str | None` en `packages/ai-parrot/src/parrot/auth/session_identity.py`: usa primero `request.user` y después `user_id` de la sesión, plano o bajo `session`.
- `_get_user_id_from_handler(handler)` en `mcp_helper.py`; lo llaman `MCPHelperHandler.post` y `MCPServerItemHandler.delete`.
- `user_session` de `navigator_auth.decorators`: en vistas de clase asigna `self.session`, `self.user`, `request.session` y `request.user`.
- `MCPPersistenceService.remove_user_mcp_config(user_id, agent_id, server_name)`.
- `delete_vault_credential(user_id, name)`, ya importado en `mcp_helper.py`.

### Does NOT Exist

Ningún código asigna `_session` a estas vistas. `BaseView.session` sin el decorador es un método corrutina, no los datos de sesión.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/test_mcp_helper_handler.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/mcp_helper.py#_get_user_id_from_handler",
    "sym:packages/ai-parrot/src/parrot/auth/session_identity.py#resolve_user_id"
  ]
}
```

## Implementation Blueprint

1. Quitar `view._session = session` de la prueba de integración y añadir una regresión de DELETE por el handler real; comprobar que fallan con 401.
2. Cambiar `_get_user_id_from_handler`.
3. Comprobar que POST guarda y DELETE borra preferencia y credencial con el id autenticado, y que sin usuario ambos responden 401 sin efectos.

## Acceptance Criteria

- [x] POST y DELETE funcionan para un usuario autenticado sin asignar atributos de la vista a mano.
- [x] El id usado en Vault y persistencia es el de `resolve_user_id`, también cuando difiere del `user_id` de la sesión.
- [x] Sin usuario resoluble, POST y DELETE responden 401 sin Vault, sin persistencia y sin tocar clientes.
- [ ] Pasan los comandos indicados.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py -q`
- `pytest packages/ai-parrot/tests/unit/test_mcp_helper_handler.py -q`
- `pytest packages/ai-parrot-server/tests/studio/test_tooling_identity.py -q`

## Test Specification

Probar a través de los handlers reales, sustituyendo solo dependencias externas (Vault, DocumentDB, cliente MCP). Verificar argumentos y efectos.

## Agent Instructions

Implementar en el sub-worktree asignado. Verificar rutas y firmas antes de editar. Usar el entorno compartido con PYTHONPATH del worktree. No registrar texto de excepciones remotas ni parámetros secretos.

## Completion Note

Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 223 s · Tokens: n/a. Entrega integrada en `5b083d4fa3`; corrección de revisión en `5419112316`.

La corrección de revisión queda fuera del alcance original: al desaparecer el 401, POST permitía a un usuario sin tenant ejecutar comandos en el servidor mediante parámetros no declarados (`command`, `args`). Ahora POST solo acepta los parámetros declarados en el catálogo. El revisor lo comprobó de nuevo.

Validación merge sobre `5419112316`: `failed` con 26 fallos, todos presentes en la ejecución anterior de la tarea 4 (los ficheros sin cambios ya en verde se omitieron). El criterio 4 queda sin marcar por ellos.

Límites conocidos: POST sin filtro PBAC (`issue:1812e7081f0b`), SSRF en destinos declarados (`issue:c18f1cca282f`), DELETE con nombre distinto del slug (`issue:2260e96b14e7`), secretos websocket en claro y restauración sin filtro de parámetros (`issue:18e38d6d4e9b`), tenant en preferencias (`issue:fcdf25acdf61`), sesiones Redis (`issue:13bbb4f4df38`).
