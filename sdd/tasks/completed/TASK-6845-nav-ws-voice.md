# TASK-6845: Validar subprotocolos y mensajes de voz por conexión

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6843
**Assigned-to**: unassigned

## Context

Las rutas de voz reciben credenciales por subprotocolo y por mensaje y comparten validadores entre conexiones. Ver §3 M7: WebSockets y §5 AC 8.

## Scope

**Ladder**: R7 · reuses `TokenValidator` — verified: `packages/ai-parrot/src/parrot/core/ws_auth.py:77`. Does NOT Exist `validate_navigator_token` (query: `rg 'def validate_navigator_token' packages`) · est. 65 LOC

M7: WebSockets · Validar mediante IdP de la aplicación · AC 8. La estimación corresponde al módulo completo.

- Pasa request por conexión hasta la validación Navigator en AuthenticatedVoiceWS y VoiceChatHandler. Preserva validadores explícitos con validate(token). Un token inválido no se rescata probando otro canal ni se sustituye por un usuario anónimo.
- Ningún mensaje, audio ni sesión protegida comienza antes de autenticar. Se cierra al revocar y se conserva la compatibilidad con los validadores de prueba.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/voice_ws.py` | MODIFY | Mantener la validación del handshake y primer mensaje |
| `packages/ai-parrot-integrations/src/parrot/voice/handler.py` | MODIFY | Mantener el contexto en el canal de voz |
| `packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py` | MODIFY | Probar revocación y validadores inyectados |
| `packages/ai-parrot-integrations/tests/voice/test_voice_ws_require_auth.py` | MODIFY | Comprobar reapertura de turno tras revocar |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from aiohttp import WSMsgType, web  # packages/ai-parrot-server/src/parrot/handlers/voice_ws.py:15
from navigator_session import get_session  # packages/ai-parrot-server/src/parrot/handlers/voice_ws.py:17
from parrot.core.ws_auth import AuthenticatedUser, TokenValidator  # noqa: E402,F401  # packages/ai-parrot-integrations/src/parrot/voice/handler.py:121
import pytest  # packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py:8
```

### Existing Signatures to Use

- `TokenValidator.validate` · `packages/ai-parrot/src/parrot/core/ws_auth.py:77` — `async def validate(self, token: str) -> Optional[AuthenticatedUser]:`
- `AuthenticatedVoiceWS.handle` · `packages/ai-parrot-server/src/parrot/handlers/voice_ws.py:77` — `async def handle(self, request: web.Request) -> web.WebSocketResponse:`
- `AuthenticatedVoiceWS._authenticate` · `packages/ai-parrot-server/src/parrot/handlers/voice_ws.py:233` — `async def _authenticate( self, ws: web.WebSocketResponse, token: Optional[str], ) -> Optional[AuthenticatedUser]:`
- `AuthenticatedVoiceWS._watch_session` · `packages/ai-parrot-server/src/parrot/handlers/voice_ws.py:276` — `async def _watch_session( self, request: web.Request, ws: web.WebSocketResponse, user: AuthenticatedUser, ) -> None:`
- `VoiceChatHandler._authenticate_from_protocol` · `packages/ai-parrot-integrations/src/parrot/voice/handler.py:1096` — `async def _authenticate_from_protocol( self, request: web.Request ) -> tuple[Optional[str], Optional[AuthenticatedUser]]:`
- `VoiceChatHandler._authenticate_from_query` · `packages/ai-parrot-integrations/src/parrot/voice/handler.py:1132` — `async def _authenticate_from_query(self, request: web.Request) -> Optional[AuthenticatedUser]:`
- `VoiceChatHandler._handle_auth` · `packages/ai-parrot-integrations/src/parrot/voice/handler.py:1783` — `async def _handle_auth(self, connection: WebSocketConnection, message: Dict[str, Any]) -> None:`
- `VoiceChatHandler._handle_message` · `packages/ai-parrot-integrations/src/parrot/voice/handler.py:1742` — `async def _handle_message(self, connection: WebSocketConnection, message: Dict[str, Any]) -> None:`
- `VoiceChatHandler._handle_start_session` · `packages/ai-parrot-integrations/src/parrot/voice/handler.py:1888` — `async def _handle_start_session(self, connection: WebSocketConnection, message: Dict[str, Any]) -> None:`
- `_validator` · `packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py:98` — `def _validator() -> TokenValidator:`
- `test_voice_ws_fail_closed` · `packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py:253` — `async def test_voice_ws_fail_closed( aiohttp_client: Any, case: str, expected_code: int, manager_called: bool, ) -> None:`
- `test_voice_ws_subprotocol_echoes_jwt_only` · `packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py:195` — `async def test_voice_ws_subprotocol_echoes_jwt_only(aiohttp_client: Any) -> None:`
- `voice_app` · `packages/ai-parrot-integrations/tests/voice/test_voice_ws_require_auth.py:35` — `async def voice_app(aiohttp_client):`
- `test_invalid_token_does_not_authenticate` · `packages/ai-parrot-integrations/tests/voice/test_voice_ws_require_auth.py:97` — `async def test_invalid_token_does_not_authenticate(voice_app) -> None:`

### Does NOT Exist

- La interfaz inyectada de un argumento no garantiza que acepte request.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/voice_ws.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-integrations/src/parrot/voice/handler.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-integrations/tests/voice/test_voice_ws_require_auth.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/core/ws_auth.py#TokenValidator.validate",
    "sym:packages/ai-parrot-server/src/parrot/handlers/voice_ws.py#AuthenticatedVoiceWS.handle",
    "sym:packages/ai-parrot-server/src/parrot/handlers/voice_ws.py#AuthenticatedVoiceWS._authenticate",
    "sym:packages/ai-parrot-server/src/parrot/handlers/voice_ws.py#AuthenticatedVoiceWS._watch_session",
    "sym:packages/ai-parrot-integrations/src/parrot/voice/handler.py#VoiceChatHandler._authenticate_from_protocol",
    "sym:packages/ai-parrot-integrations/src/parrot/voice/handler.py#VoiceChatHandler._authenticate_from_query",
    "sym:packages/ai-parrot-integrations/src/parrot/voice/handler.py#VoiceChatHandler._handle_auth",
    "sym:packages/ai-parrot-integrations/src/parrot/voice/handler.py#VoiceChatHandler._handle_message",
    "sym:packages/ai-parrot-integrations/src/parrot/voice/handler.py#VoiceChatHandler._handle_start_session",
    "sym:packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py#_validator",
    "sym:packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py#test_voice_ws_fail_closed",
    "sym:packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py#test_voice_ws_subprotocol_echoes_jwt_only",
    "sym:packages/ai-parrot-integrations/tests/voice/test_voice_ws_require_auth.py#voice_app",
    "sym:packages/ai-parrot-integrations/tests/voice/test_voice_ws_require_auth.py#test_invalid_token_does_not_authenticate"
  ]
}
```

## Implementation Notes

TASK-6843 aporta TokenValidator.validate con request.

Para validadores inyectados conserva el contrato de un argumento sin reintentar tras TypeError. Separa el caso Navigator configurado al construir el handler de los dobles de prueba. La autenticación por subprotocolo y primer mensaje debe converger en el mismo control.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Pasa request por conexión hasta la validación Navigator en AuthenticatedVoiceWS y VoiceChatHandler. Preserva validadores explícitos con validate(token). Un token inválido no se rescata probando otro canal ni se sustituye por un usuario anónimo. Motivo — Las rutas de voz reciben credenciales por subprotocolo y por mensaje y comparten validadores entre conexiones.
2. Prueba subprotocolo y primer mensaje, tiempo agotado, logout, token retirado y fallo del IdP. Revalida antes de iniciar otro turno. Mantén separada la credencial de servicio de LiveAvatar y la política de FormDesigner. Es la comprobación de AC 8.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/src/parrot/handlers/voice_ws.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def _authenticate(` (verified: packages/ai-parrot-server/src/parrot/handlers/voice_ws.py:233)
async def _authenticate( self, ws: web.WebSocketResponse, token: Optional[str], ) -> Optional[AuthenticatedUser]:
    """Ningún mensaje, audio ni sesión protegida comienza antes de autenticar."""
# FILL IN: Mantener la validación del handshake y primer mensaje [AC 8]
```

**Why** — Las rutas de voz reciben credenciales por subprotocolo y por mensaje y comparten validadores entre conexiones.

### `packages/ai-parrot-integrations/src/parrot/voice/handler.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def _authenticate_from_protocol(` (verified: packages/ai-parrot-integrations/src/parrot/voice/handler.py:1096)
async def _authenticate_from_protocol( self, request: web.Request ) -> tuple[Optional[str], Optional[AuthenticatedUser]]:
    """Ningún mensaje, audio ni sesión protegida comienza antes de autenticar."""
# FILL IN: Mantener el contexto en el canal de voz [AC 8]
```

**Why** — Las rutas de voz reciben credenciales por subprotocolo y por mensaje y comparten validadores entre conexiones.

### `packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def test_voice_ws_subprotocol_echoes_jwt_only(aiohttp_client: Any) -> None:` (verified: packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py:195)
async def test_ws_revocation_is_final() -> None:
    """Rechazar la credencial sin intentar otro validador."""
# FILL IN: Probar revocación y validadores inyectados [AC 8]
```

**Why** — Ningún mensaje, audio ni sesión protegida comienza antes de autenticar. Se cierra al revocar y se conserva la compatibilidad con los validadores de prueba.

### `packages/ai-parrot-integrations/tests/voice/test_voice_ws_require_auth.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def test_invalid_token_does_not_authenticate(voice_app) -> None:` (verified: packages/ai-parrot-integrations/tests/voice/test_voice_ws_require_auth.py:97)
async def test_voice_turn_rechecks_revocation() -> None:
    """Revalidar antes de iniciar otro turno de voz."""
# FILL IN: Comprobar reapertura de turno tras revocar [AC 8]
```

**Why** — Ningún mensaje, audio ni sesión protegida comienza antes de autenticar. Se cierra al revocar y se conserva la compatibilidad con los validadores de prueba.

### FILL IN checklist

- [ ] `voice_ws.py` — Mantener la validación del handshake y primer mensaje (AC 8).
- [ ] `handler.py` — Mantener el contexto en el canal de voz (AC 8).
- [ ] `test_voice_ws_auth.py` — Probar revocación y validadores inyectados (AC 8).
- [ ] `test_voice_ws_require_auth.py` — Comprobar reapertura de turno tras revocar (AC 8).

## Acceptance Criteria

- [ ] AC 8 — Ningún mensaje, audio ni sesión protegida comienza antes de autenticar. Se cierra al revocar y se conserva la compatibilidad con los validadores de prueba.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py packages/ai-parrot-integrations/tests/voice/test_voice_ws_require_auth.py -q`

## Test Specification

Prueba subprotocolo y primer mensaje, tiempo agotado, logout, token retirado y fallo del IdP. Revalida antes de iniciar otro turno. Mantén separada la credencial de servicio de LiveAvatar y la política de FormDesigner.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6845
- Feature: navigator-auth-1
- Implementation SHA: cfe9c943d09e27eb49885e9d79b0ce87bdb5dc76
- Closed at (UTC): 2026-12-29T20:36:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 385s · Tokens: 171980 total. Audio inside an open turn and idle sockets are rechecked only at the next turn; live IdP run not done; 2 older lint findings in voice/handler.py |
