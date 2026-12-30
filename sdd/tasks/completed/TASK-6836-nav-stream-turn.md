# TASK-6836: Autorizar streams y turnos antes de transmitir

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6829, TASK-6830
**Assigned-to**: unassigned

## Context

Una cabecera de éxito enviada demasiado pronto impide comunicar un fallo de autorización HTTP. Ver §3 M4: Autorización HTTP y §5 AC 5.

## Scope

**Ladder**: R7 · reuses `ToolManager` — verified: `packages/ai-parrot/src/parrot/tools/manager.py:2042`. Does NOT Exist `protected_dispatch` (query: `rg 'def protected_dispatch' packages`) · est. 110 LOC **Estado actual de la rama** (sustituye las afirmaciones Does NOT Exist de esta línea): `protected_dispatch` ya existe en `packages/ai-parrot/src/parrot/tools/manager.py` (TASK-6828) y `guard_navigator_credentials` / `navigator_request_identity` en `handlers/navigator_access.py` (TASK-6826/6827). Reutilizarlos, no recrearlos; no es un conflicto de alcance.

M4: Autorización HTTP · Vincular decisión a turno e invocación · AC 4, AC 5. La estimación corresponde al módulo completo.

- Comprueba sujeto, tenant, scope y agent:chat al resolver la conexión y antes de preparar SSE, NDJSON o chunked. En _bot_session mantén el enlace protegido durante toda la iteración. Revalida turnos WS sin aceptar identidad del mensaje.
- Las tres modalidades HTTP rechazan antes del 200. WS rechaza cambios de tenant y el siguiente turno no hereda contexto. Se mantienen los controles SaaS de acceso anónimo.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/stream.py` | MODIFY | Proteger la conexión y cada turno de streaming |
| `packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py` | MODIFY | Verificar la frontera SaaS antes de transmitir |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from aiohttp import web  # packages/ai-parrot-server/src/parrot/handlers/stream.py:7
from parrot.auth.permission import PermissionContext  # packages/ai-parrot-server/src/parrot/handlers/stream.py:43
import pytest  # packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py:46
from parrot.handlers.navigator_access import authorize_protected_action  # M4, TASK-6830
from parrot.tools.manager import protected_dispatch  # M4, TASK-6828
```

### Existing Signatures to Use

- `StreamHandler._check_pbac_agent_access` · `packages/ai-parrot-server/src/parrot/handlers/stream.py:238` — `async def _check_pbac_agent_access(self, request: web.Request, bot_id: str | None) -> None:`
- `StreamHandler._resolve_connection` · `packages/ai-parrot-server/src/parrot/handlers/stream.py:217` — `async def _resolve_connection(self, request: web.Request) -> _StreamConnection:`
- `StreamHandler._bot_session` · `packages/ai-parrot-server/src/parrot/handlers/stream.py:361` — `async def _bot_session(self, request: web.Request, context: _StreamRequest) -> AsyncIterator[None]:`
- `StreamHandler._handle_message` · `packages/ai-parrot-server/src/parrot/handlers/stream.py:932` — `async def _handle_message( self, ws: web.WebSocketResponse, data: dict, request: web.Request, connection: _StreamConnection, default_session_id: str, ):`
- `ToolManager.execute_tool` · `packages/ai-parrot/src/parrot/tools/manager.py:2042` — `async def execute_tool( self, tool_name: str, parameters: Dict[str, Any], permission_context: Optional["PermissionContext"] = None, *, return_tool_result: bool = False, request_tools: Optional[Mapping[str, Any]] = None, ) -> Any:`
- `TestStreamRoutesRejectAnonymous.test_stream_route_rejects_anonymous` · `packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py:198` — `async def test_stream_route_rejects_anonymous( self, aiohttp_client, anon_app, method, path ):`
- `TestWsSubprotocolPreauth.test_valid_subprotocol_token_no_longer_401` · `packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py:218` — `async def test_valid_subprotocol_token_no_longer_401( self, aiohttp_client, anon_app ):`

### Does NOT Exist

- La comprobación inicial de una conexión no autoriza automáticamente cada turno.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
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
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._check_pbac_agent_access",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._resolve_connection",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._bot_session",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._handle_message",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.execute_tool",
    "sym:packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py#TestStreamRoutesRejectAnonymous.test_stream_route_rejects_anonymous",
    "sym:packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py#TestWsSubprotocolPreauth.test_valid_subprotocol_token_no_longer_401"
  ]
}
```

## Implementation Notes

TASK-6829 aporta protected_dispatch con revalidación previa al efecto. TASK-6830 aporta authorize_protected_action.

La validación de tokens WS se modifica en TASK-6843. Esta tarea deja preparados los controles de conexión y turno de StreamHandler sin crear otro decodificador.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Comprueba sujeto, tenant, scope y agent:chat al resolver la conexión y antes de preparar SSE, NDJSON o chunked. En _bot_session mantén el enlace protegido durante toda la iteración. Revalida turnos WS sin aceptar identidad del mensaje. Motivo — Una cabecera de éxito enviada demasiado pronto impide comunicar un fallo de autorización HTTP.
2. Ejercita aplicación anónima, usuario autorizado y fallo de PDP antes de emitir bytes. Tras empezar, finaliza con el error de protocolo, libera el enlace y evita ejecuciones posteriores. Es la comprobación de AC 5.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/src/parrot/handlers/stream.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def _check_pbac_agent_access(self, request: web.Request, bot_id: str | None) -> None:` (verified: packages/ai-parrot-server/src/parrot/handlers/stream.py:238)
async def _check_pbac_agent_access(self, request: web.Request, bot_id: str | None) -> None:
    """Rechazar antes de preparar la respuesta cuando falte una decisión válida."""
# FILL IN: Proteger la conexión y cada turno de streaming [AC 5]
```

**Why** — Una cabecera de éxito enviada demasiado pronto impide comunicar un fallo de autorización HTTP.

### `packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `class TestStreamRoutesRejectAnonymous:` (verified: packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py:184)
async def test_stream_denied_before_headers(self) -> None:
    """No enviar 200 antes del permiso de agente."""
# FILL IN: Verificar la frontera SaaS antes de transmitir [AC 5]
```

**Why** — Las tres modalidades HTTP rechazan antes del 200. WS rechaza cambios de tenant y el siguiente turno no hereda contexto. Se mantienen los controles SaaS de acceso anónimo.

### FILL IN checklist

- [ ] `stream.py` — Proteger la conexión y cada turno de streaming (AC 5).
- [ ] `test_saas_auth_hardening.py` — Verificar la frontera SaaS antes de transmitir (AC 5).

## Acceptance Criteria

- [ ] AC 5 — Las tres modalidades HTTP rechazan antes del 200. WS rechaza cambios de tenant y el siguiente turno no hereda contexto. Se mantienen los controles SaaS de acceso anónimo.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py packages/ai-parrot-server/tests/unit/test_stream_auth.py -q`

## Test Specification

Ejercita aplicación anónima, usuario autorizado y fallo de PDP antes de emitir bytes. Tras empezar, finaliza con el error de protocolo, libera el enlace y evita ejecuciones posteriores.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6836
- Feature: navigator-auth-1
- Implementation SHA: 5e69cfa6e00e084699aae596c0015a6867f379f7
- Closed at (UTC): 2026-12-29T19:05:12+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 385s · Tokens: 190586 total. 72 failures in stream tests outside the task list, to be fixed at feature end |
