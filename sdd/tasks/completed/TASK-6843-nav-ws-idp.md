# TASK-6843: Validar tokens WebSocket mediante el IdP activo

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6836
**Assigned-to**: unassigned

## Context

Los decodificadores estáticos no comparten la revocación ni la rotación de claves del IdP activo. Ver §3 M7: WebSockets y §5 AC 8.

## Scope

**Ladder**: R7 · reuses `TokenValidator` — verified: `packages/ai-parrot/src/parrot/core/ws_auth.py:77`. Does NOT Exist `validate_navigator_token` (query: `rg 'def validate_navigator_token' packages`) · est. 65 LOC

M7: WebSockets · Validar mediante IdP de la aplicación · AC 8. La estimación corresponde al módulo completo.

- Añade validate_navigator_token al core y el parámetro request opcional a TokenValidator.validate. Comprueba firma, emisor, vigencia, audiencia, generación, revocación y usuario activo con el IdP de la petición. Conserva la pareja de retorno y considera el prefijo solo para detectar contradicciones.
- No se crea usuario de prueba ni se reintenta con secreto local. Un WS revocado no inicia otro turno. Los validadores explícitos mantienen su contrato.
- Extender la suite SaaS de TASK-6836 con una conexión WS real y dos turnos. Revocar entre turnos sin volver a conectar.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/core/ws_auth.py` | MODIFY | Validar con el IdP de la aplicación |
| `packages/ai-parrot-server/src/parrot/handlers/stream.py` | MODIFY | Proteger la conexión y cada turno de streaming |
| `packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py` | MODIFY | Cubrir revocación entre turnos en un WS de stream |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import pytest  # packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py:46
from aiohttp import web  # packages/ai-parrot-server/src/parrot/handlers/stream.py:7
from typing import Any  # packages/ai-parrot-server/src/parrot/handlers/caller_context.py:8
from typing import Dict, Optional  # biblioteca estándar
from parrot.core.ws_auth import validate_navigator_token  # alta M7, solo stream.py
```

### Existing Signatures to Use

- `StreamHandler._decode_token_context` · `packages/ai-parrot-server/src/parrot/handlers/stream.py:698` — `async def _decode_token_context(self, request: web.Request, token: str) -> tuple[str | None, Dict[str, Any]] | None:`
- `StreamHandler._authenticate_token` · `packages/ai-parrot-server/src/parrot/handlers/stream.py:814` — `async def _authenticate_token(self, request: web.Request, token: str) -> bool:`
- `StreamHandler.stream_websocket` · `packages/ai-parrot-server/src/parrot/handlers/stream.py:612` — `async def stream_websocket(self, request: web.Request) -> web.WebSocketResponse:`
- `TokenValidator.validate` · `packages/ai-parrot/src/parrot/core/ws_auth.py:77` — `async def validate(self, token: str) -> Optional[AuthenticatedUser]:`
- `PermissionContext` · `packages/ai-parrot/src/parrot/auth/permission.py:88` — `class PermissionContext:`
- `TestWsSubprotocolPreauth` · `packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py:217` — `class TestWsSubprotocolPreauth:`

### Does NOT Exist

- Una firma JWT válida no prueba que el token siga activo. Core no debe importar handlers del servidor.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/core/ws_auth.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/stream.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py#TestWsSubprotocolPreauth",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._decode_token_context",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._authenticate_token",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler.stream_websocket",
    "sym:packages/ai-parrot/src/parrot/core/ws_auth.py#TokenValidator.validate",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#PermissionContext"
  ]
}
```

## Implementation Notes

TASK-6836 aporta el ciclo de turno protegido en stream.py y la suite test_saas_auth_hardening.py que amplía la prueba WS.

El helper de core no importa el adaptador de servidor. Desde stream aplica la pertenencia de M3 a la delegación y conserva la identidad que usa el limitador. Mantén revocación y generación en cada nuevo turno.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Añade validate_navigator_token al core y el parámetro request opcional a TokenValidator.validate. Comprueba firma, emisor, vigencia, audiencia, generación, revocación y usuario activo con el IdP de la petición. Conserva la pareja de retorno y considera el prefijo solo para detectar contradicciones. Motivo — Los decodificadores estáticos no comparten la revocación ni la rotación de claves del IdP activo.
2. Reutiliza el helper en stream. En delegación exige también los controles de identidad y recurso de servidor. Mantén validadores explícitos de un argumento y trata su rechazo como definitivo. Prueba rotación, fallo de almacenamiento y token revocado tras conectar. Es la comprobación de AC 8.
3. Ejecuta test_stream_ws_rechecks_each_turn para cada fallo. Verifica que el segundo turno nunca llega al bot y que el siguiente socket autorizado parte de contexto limpio.
4. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot/src/parrot/core/ws_auth.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def validate(self, token: str) -> Optional[AuthenticatedUser]:` (verified: packages/ai-parrot/src/parrot/core/ws_auth.py:77)
async def validate_navigator_token(request: web.Request, token: str) -> tuple[str | None, dict[str, Any]] | None:
    """Validar mediante el IdP activo, incluida revocación. Fallar cerrado ante error o ausencia."""

async def validate(self, token: str, *, request: web.Request | None = None) -> Optional[AuthenticatedUser]:
    """Exigir contexto Navigator en su perfil. Un rechazo de un validador inyectado es definitivo."""
# FILL IN: Validar con el IdP de la aplicación [AC 8]
```

**Why** — Los decodificadores estáticos no comparten la revocación ni la rotación de claves del IdP activo.

### `packages/ai-parrot-server/src/parrot/handlers/stream.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def _decode_token_context(self, request: web.Request, token: str) -> tuple[str | None, Dict[str, Any]] | None:` (verified: packages/ai-parrot-server/src/parrot/handlers/stream.py:698)
async def _decode_token_context(self, request: web.Request, token: str) -> tuple[str | None, Dict[str, Any]] | None:
    """Conservar la pareja del IdP sin usar el prefijo del token para elegir tenant."""
# FILL IN: Proteger la conexión y cada turno de streaming [AC 8]
```

**Why** — Los decodificadores estáticos no comparten la revocación ni la rotación de claves del IdP activo.

### `packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `class TestWsSubprotocolPreauth:` (verified: packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py:217)
class TestWsSubprotocolPreauth:
    # Conservar también los casos existentes de handshake.
    @pytest.mark.parametrize("failure", ["revoked", "retired_key", "idp_unavailable"])
    async def test_stream_ws_rechecks_each_turn(self, aiohttp_client: Any, failure: str) -> None:
        """Impedir un segundo turno tras perder la validación del IdP."""
# FILL IN: Conectar, completar un turno, invalidar el token y exigir error y cierre sin segundo efecto [AC 8]
```

**Why** — Una respuesta al handshake distinta de 401 no demuestra revalidación de una conexión abierta.

### FILL IN checklist

- [ ] `ws_auth.py` — Validar con el IdP de la aplicación (AC 8).
- [ ] `stream.py` — Proteger la conexión y cada turno de streaming (AC 8).
- [ ] `test_saas_auth_hardening.py` — Cubrir revocación entre turnos en un WS de stream (AC 8).

## Acceptance Criteria

- [ ] AC 8 — No se crea usuario de prueba ni se reintenta con secreto local. Un WS revocado no inicia otro turno. Los validadores explícitos mantienen su contrato.
- [ ] AC 8 — Tras un primer turno válido, revocación, firma retirada o IdP caído causan error de protocolo y cierre sin segundo despacho, escritura de historial ni intento con secreto estático. Un socket nuevo autorizado conserva su propia identidad.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py packages/ai-parrot-server/tests/unit/test_stream_auth.py packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py -q`

## Test Specification

Usa aiohttp_client y ws_connect sobre StreamHandler con sesión y PDP válidos, IdP controlable y espías de despacho e historial. Registra el primer éxito y los contadores antes de invalidar la credencial. Envía el segundo mensaje sobre la misma conexión. Verifica el error, el cierre y contadores inalterados. No sustituyas el método de revalidación bajo prueba.

Reutiliza el helper en stream. En delegación exige también los controles de identidad y recurso de servidor. Mantén validadores explícitos de un argumento y trata su rechazo como definitivo. Prueba rotación, fallo de almacenamiento y token revocado tras conectar.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6843
- Feature: navigator-auth-1
- Implementation SHA: 5f3533337c85e18887ae45521e26b5ecb03d9f56
- Closed at (UTC): 2026-12-29T20:20:12+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 2 (codex gpt-6.2-sol stopped on the M3 client-resource gap, issue:5a354ef8d09f) · Duration: 560s · Tokens: 219655 total. Formatter skipped core/ws_auth.py (out_of_scope). 78 older stream test failures outside the task list; formdesigner audio_ws: issue:dd186321343e |
