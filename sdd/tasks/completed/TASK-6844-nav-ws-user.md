# TASK-6844: Vincular UserSocketManager a la petición de la conexión

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6843
**Assigned-to**: unassigned

## Context

UserSocketManager valida mensajes con un secreto local y administra varias conexiones por usuario. Ver §3 M7: WebSockets y §5 AC 8.

## Scope

**Ladder**: R7 · reuses `TokenValidator` — verified: `packages/ai-parrot/src/parrot/core/ws_auth.py:77`. Does NOT Exist `validate_navigator_token` (query: `rg 'def validate_navigator_token' packages`) · est. 65 LOC

M7: WebSockets · Validar mediante IdP de la aplicación · AC 8. La estimación corresponde al módulo completo.

- Conserva la petición en datos privados de la conexión, nunca en el gestor compartido ni en datos de cliente. Pásala como argumento de solo palabra clave a _validate_token, usando el helper de M7. Rechaza un sujeto contradictorio o delegado sin recurso definido.
- Token revocado, firma antigua o IdP inactivo no registran un usuario. Dos sockets válidos del mismo usuario conservan la limpieza al cerrar el último.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/user.py` | MODIFY | Propagar la petición de la conexión |
| `packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py` | MODIFY | Probar cambio de sujeto y limpieza por conexión |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from typing import Dict, List, Any, Optional, Callable, Set  # packages/ai-parrot-server/src/parrot/handlers/user.py:16
from aiohttp import web  # packages/ai-parrot-server/src/parrot/handlers/user.py:19
from parrot.handlers.user import UserSocketManager  # packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py:10
from unittest.mock import AsyncMock, MagicMock  # packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py:6
from parrot.core.ws_auth import validate_navigator_token  # M7, TASK-6843
```

### Existing Signatures to Use

- `TokenValidator.validate` · `packages/ai-parrot/src/parrot/core/ws_auth.py:77` — `async def validate(self, token: str) -> Optional[AuthenticatedUser]:`
- `UserSocketManager._validate_token` · `packages/ai-parrot-server/src/parrot/handlers/user.py:179` — `async def _validate_token(self, token: str) -> Optional[Dict[str, Any]]:`
- `UserSocketManager._handle_auth` · `packages/ai-parrot-server/src/parrot/handlers/user.py:219` — `async def _handle_auth(self, ws: web.WebSocketResponse, data: Dict[str, Any], client_info: Dict[str, Any]) -> bool:`
- `UserSocketManager.on_connect` · `packages/ai-parrot-server/src/parrot/handlers/user.py:489` — `async def on_connect(self, ws: web.WebSocketResponse, channel: str, client_info: Dict[str, Any], session: Any):`
- `UserSocketManager.on_message` · `packages/ai-parrot-server/src/parrot/handlers/user.py:505` — `async def on_message( self, ws: web.WebSocketResponse, channel: str, msg_type: str, msg_content: Any, username: str, client_info: Dict[str, Any], session: Any, ):`
- `make_manager` · `packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py:25` — `def make_manager() -> UserSocketManager:`
- `test_repeated_authentication_of_one_socket_is_idempotent` · `packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py:39` — `async def test_repeated_authentication_of_one_socket_is_idempotent() -> None:`
- `test_multiple_sockets_share_canonical_username_and_cleanup_last_socket` · `packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py:57` — `async def test_multiple_sockets_share_canonical_username_and_cleanup_last_socket() -> None:`

### Does NOT Exist

- Un nombre de usuario del mensaje o la mera existencia del socket no demuestra identidad.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/user.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/core/ws_auth.py#TokenValidator.validate",
    "sym:packages/ai-parrot-server/src/parrot/handlers/user.py#UserSocketManager._validate_token",
    "sym:packages/ai-parrot-server/src/parrot/handlers/user.py#UserSocketManager._handle_auth",
    "sym:packages/ai-parrot-server/src/parrot/handlers/user.py#UserSocketManager.on_connect",
    "sym:packages/ai-parrot-server/src/parrot/handlers/user.py#UserSocketManager.on_message",
    "sym:packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py#make_manager",
    "sym:packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py#test_repeated_authentication_of_one_socket_is_idempotent",
    "sym:packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py#test_multiple_sockets_share_canonical_username_and_cleanup_last_socket"
  ]
}
```

## Implementation Notes

TASK-6843 aporta validate_navigator_token en core.ws_auth.

Para el método anterior _validate_token(token), actualiza todos sus consumidores del archivo y las pruebas a request como argumento de solo palabra clave. La petición no debe serializarse en Redis ni enviarse al cliente.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Conserva la petición en datos privados de la conexión, nunca en el gestor compartido ni en datos de cliente. Pásala como argumento de solo palabra clave a _validate_token, usando el helper de M7. Rechaza un sujeto contradictorio o delegado sin recurso definido. Motivo — UserSocketManager valida mensajes con un secreto local y administra varias conexiones por usuario.
2. Verifica el subprotocolo o primer mensaje antes de registrar, suscribir o enviar. Revalida al iniciar actividad protegida y limpia el estado al cerrar. Mantén idempotencia y desconexión independiente entre dos sockets. Es la comprobación de AC 8.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/src/parrot/handlers/user.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def _validate_token(self, token: str) -> Optional[Dict[str, Any]]:` (verified: packages/ai-parrot-server/src/parrot/handlers/user.py:179)
async def _validate_token(self, token: str, *, request: web.Request) -> Optional[Dict[str, Any]]:
    """Usar la petición de la conexión actual y rechazar un sujeto distinto al de la sesión."""
# FILL IN: Propagar la petición de la conexión [AC 8]
```

**Why** — UserSocketManager valida mensajes con un secreto local y administra varias conexiones por usuario.

### `packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def test_repeated_authentication_of_one_socket_is_idempotent() -> None:` (verified: packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py:39)
async def test_user_socket_rejects_changed_subject() -> None:
    """No modificar registro ni suscripciones ante cambio de usuario."""
# FILL IN: Probar cambio de sujeto y limpieza por conexión [AC 8]
```

**Why** — Token revocado, firma antigua o IdP inactivo no registran un usuario. Dos sockets válidos del mismo usuario conservan la limpieza al cerrar el último.

### FILL IN checklist

- [ ] `user.py` — Propagar la petición de la conexión (AC 8).
- [ ] `test_user_socket_manager.py` — Probar cambio de sujeto y limpieza por conexión (AC 8).

## Acceptance Criteria

- [ ] AC 8 — Token revocado, firma antigua o IdP inactivo no registran un usuario. Dos sockets válidos del mismo usuario conservan la limpieza al cerrar el último.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py -q`

## Test Specification

Verifica el subprotocolo o primer mensaje antes de registrar, suscribir o enviar. Revalida al iniciar actividad protegida y limpia el estado al cerrar. Mantén idempotencia y desconexión independiente entre dos sockets.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6844
- Feature: navigator-auth-1
- Implementation SHA: f1bb29889938eba00db98e7b8332f34a8c221b74
- Closed at (UTC): 2026-12-29T20:26:29+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 173s · Tokens: 122566 total. An idle revoked socket still receives broadcasts until its next protected message; live IdP WebSocket run not done |
