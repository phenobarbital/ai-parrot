# TASK-6827: Rechazar canales de credenciales ambiguos antes de autenticar

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6826
**Assigned-to**: unassigned

## Context

El backend acepta apikey en query. Un decorador de ruta actúa demasiado tarde para impedir esa entrega. Ver §3 M3: Identidad y §5 AC 3.

## Scope

**Ladder**: R7 · reuses `permission_context_for` — verified: `packages/ai-parrot-server/src/parrot/handlers/caller_context.py:29`. Does NOT Exist `guard_navigator_credentials` (query: `rg 'def guard_navigator_credentials' packages`) · est. 115 LOC

M3: Identidad · Filtro de transporte, identidad por petición y guía · AC 3, AC 4, AC 10. La estimación corresponde al módulo completo.

- Registra guard_navigator_credentials antes de AuthHandler.setup en la aplicación. Rechaza variantes decodificadas, repetidas o vacías de apikey y api_key, cabeceras repetidas y clave mezclada con Bearer o cookie de sesión. Delimita rutas Navigator sin interceptar protocolos independientes.
- 400 antes de llamar al backend por ambigüedad, 403 por clave humana incluso sin backend. La única prueba positiva técnica no abre sesión ni autoriza otro verbo.

- navigator-auth 1.1.1 añade transporte opt-in: `allow_basic_apikeys` / `AllowBasicAPIKeysMixin` (clave como contraseña Basic) y `allow_entra_bearer`. No activar esos marcadores. Probar que ninguna ruta propia los lleva, que Basic con `X-API-KEY` da 400 y que el filtro no altera el login Basic de una ruta sin marcar.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py` | MODIFY | Rechazar canales de credenciales ambiguos antes de autenticar |
| `app.py` | MODIFY | Instalar el filtro de transporte antes de auth.setup |
| `packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py` | MODIFY | Rechazar canales de credenciales ambiguos antes de autenticar |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from navigator_auth import AuthHandler  # app.py:6
from aiohttp import web  # packages/ai-parrot-server/src/parrot/handlers/caller_context.py:10
from collections.abc import Awaitable, Callable  # packages/ai-parrot-server/src/parrot/handlers/caller_context.py:6
import pytest  # packages/ai-parrot/tests/auth/test_pbac_setup.py:12
from parrot.handlers.navigator_access import guard_navigator_credentials  # alta local en packages/ai-parrot-server/src/parrot/handlers/navigator_access.py, M3
from navigator_auth.decorators import apikey_required  # navigator_auth/decorators.py:720
from typing import Any  # packages/ai-parrot-server/src/parrot/handlers/caller_context.py:8
```

### Existing Signatures to Use

- `Main.configure` · `app.py:115` — `def configure(self):`
- `permission_context_for` · `packages/ai-parrot-server/src/parrot/handlers/caller_context.py:29` — `async def permission_context_for(request: web.Request, scope: RequestScope) -> PermissionContext | None:`

### Does NOT Exist

- Ni allow_apikeys ni apikey_required garantizan transporte exclusivo por cabecera.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/navigator_access.py",
      "action": "MODIFY"
    },
    {
      "path": "app.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:app.py#Main.configure",
    "sym:packages/ai-parrot-server/src/parrot/handlers/caller_context.py#permission_context_for"
  ]
}
```

## Implementation Notes

TASK-6826 aporta navigator_access.py y el arnés de identidad.

Incluye ambas variantes de nombre de clave con codificación y mayúsculas. A2A, MS Agent SDK, LiveAvatar y MCP autónomo no adquieren sesión Navigator por presentar sus propias credenciales. Comprueba que ninguna exclusión los confunde con agentes.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Registra guard_navigator_credentials antes de AuthHandler.setup en la aplicación. Rechaza variantes decodificadas, repetidas o vacías de apikey y api_key, cabeceras repetidas y clave mezclada con Bearer o cookie de sesión. Delimita rutas Navigator sin interceptar protocolos independientes. Motivo — El backend acepta apikey en query. Un decorador de ruta actúa demasiado tarde para impedir esa entrega.
2. Usa una lista inmutable vacía en producción y un POST técnico de prueba con apikey_required(). Comprueba método y nombre, backend activo e inactivo y ausencia de cookie nueva. No rescates un Bearer inválido con la cookie. Es la comprobación de AC 3.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py` (MODIFY)

```python
# AFTER — `async def navigator_request_identity(` en packages/ai-parrot-server/src/parrot/handlers/navigator_access.py (alta de TASK-6826)
# occurrences: 1 prevista al integrar la dependencia. Verificar con grep -Fxc antes de editar.
# El archivo no existe en la base. Si cambia la firma, reconciliar con la tarea creadora.
@web.middleware
async def guard_navigator_credentials(
    request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]
) -> web.StreamResponse:
    """Rechazar transporte ambiguo antes de AuthHandler. Nunca crear sesión ni interpretar JWT."""
# FILL IN: Registra guard_navigator_credentials antes de AuthHandler.setup en la aplicación [AC 3]
```

**Why** — El backend acepta apikey en query. Un decorador de ruta actúa demasiado tarde para impedir esa entrega.

### `app.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# BEFORE — `auth = AuthHandler()` (verified: app.py:298)
self.app.middlewares.append(guard_navigator_credentials)
auth = AuthHandler()
auth.setup(self.app)
# FILL IN: Instalar el filtro de transporte antes de auth.setup [AC 3]
```

**Why** — El backend acepta apikey en query. Un decorador de ruta actúa demasiado tarde para impedir esa entrega.

### `packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py` (MODIFY)

```python
# AFTER — `async def test_request_identity_requires_membership(` (firma multilínea con fixtures) en packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py (alta de TASK-6826)
# occurrences: 1 prevista al integrar la dependencia. Verificar con grep -Fxc antes de editar.
# El archivo no existe en la base. Si cambia la firma, reconciliar con la tarea creadora.
@pytest.mark.asyncio
async def test_transport_rejected_before_backend() -> None:
    """Medir llamadas al backend con clave ausente, repetida, mixta y de ruta técnica."""
# FILL IN: Usa una lista inmutable vacía en producción y un POST técnico de prueba con apikey_required() [AC 3]
```

**Why** — 400 antes de llamar al backend por ambigüedad, 403 por clave humana incluso sin backend. La única prueba positiva técnica no abre sesión ni autoriza otro verbo.

### FILL IN checklist

- [ ] `navigator_access.py` — Rechazar canales de credenciales ambiguos antes de autenticar (AC 3).
- [ ] `app.py` — Instalar el filtro de transporte antes de auth.setup (AC 3).
- [ ] `test_navigator_auth_1.py` — Rechazar canales de credenciales ambiguos antes de autenticar (AC 3).

## Acceptance Criteria

- [ ] AC 3 — 400 antes de llamar al backend por ambigüedad, 403 por clave humana incluso sin backend. La única prueba positiva técnica no abre sesión ni autoriza otro verbo.
- [ ] AC 3 — Ninguna ruta de AI-Parrot activa `__allow_basic_apikeys__` ni el marcador de Entra resource bearer. Basic con `X-API-KEY` se rechaza antes del backend y el login Basic sin marcar sigue funcionando.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py -q`

## Test Specification

Usa una lista inmutable vacía en producción y un POST técnico de prueba con apikey_required(). Comprueba método y nombre, backend activo e inactivo y ausencia de cookie nueva. No rescates un Bearer inválido con la cookie.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6827
- Feature: navigator-auth-1
- Implementation SHA: 52c76abcbe63fe7adac839609d59aa019b215907
- Closed at (UTC): 2026-12-29T18:28:47+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 (plus one empty codex delivery on a stale anchor) · Duration: 171s · Tokens: 147598 total |
