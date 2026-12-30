# TASK-6826: Resolver sujeto, scopes y pertenencia por petición

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6824
**Assigned-to**: unassigned

## Context

La sesión puede contener varios programas y roles que no pertenecen al token presentado. Ver §3 M3: Identidad y §5 AC 4.

## Scope

**Ladder**: R7 · reuses `permission_context_for` — verified: `packages/ai-parrot-server/src/parrot/handlers/caller_context.py:29`. Does NOT Exist `guard_navigator_credentials` (query: `rg 'def guard_navigator_credentials' packages`) · est. 115 LOC

M3: Identidad · Filtro de transporte, identidad por petición y guía · AC 3, AC 4, AC 10. La estimación corresponde al módulo completo.

- Normaliza en navigator_request_identity una sesión vigente o el Bearer ya validado. Contrasta mecanismo, sujeto, jti, cliente, generación, revocación, emisor y audiencias user + recurso exacto. Exige evidencia de Navigator, sin volver a decodificar. Usa RequestScope antes de permission_context_for y reconstruye el contexto sin su tenant de respaldo.
- 401 para credencial o audiencia inválida, 403 para pertenencia o scope insuficiente y 503 ante dependencia propia no disponible. Roles solo de sesión, scopes inmutables en extra, sin JWT ni secretos.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py` | CREATE | Resolver sujeto, scopes y pertenencia por petición |
| `packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py` | CREATE | Resolver sujeto, scopes y pertenencia por petición |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from collections.abc import Awaitable, Callable  # packages/ai-parrot-server/src/parrot/handlers/caller_context.py:6
from aiohttp import web  # packages/ai-parrot-server/src/parrot/handlers/caller_context.py:10
from parrot.auth.permission import PermissionContext, UserSession  # packages/ai-parrot-server/src/parrot/handlers/caller_context.py:14
from parrot.handlers.scope import RequestScope, get_scope_resolver  # packages/ai-parrot-server/src/parrot/handlers/caller_context.py:16
import pytest  # packages/ai-parrot/tests/auth/test_pbac_setup.py:12
from navigator_session import get_session  # packages/ai-parrot-server/src/parrot/handlers/caller_context.py:12
from parrot.handlers.caller_context import permission_context_for  # packages/ai-parrot-server/src/parrot/handlers/caller_context.py:29
from parrot.handlers.navigator_access import navigator_request_identity  # alta local, M3, solo tests
from navigator_auth.conf import AUTH_BEARER_CONTEXT_KEY, AUTH_MECHANISM_KEY  # navigator_auth/conf.py:115,125
from navigator_auth.scopes import request_token_scopes  # navigator_auth/scopes.py:119
from navigator_auth.backends.oauth2.models import is_oauth_user_token  # navigator_auth/backends/oauth2/models.py:345
```

### Existing Signatures to Use

- `permission_context_for` · `packages/ai-parrot-server/src/parrot/handlers/caller_context.py:29` — `async def permission_context_for(request: web.Request, scope: RequestScope) -> PermissionContext | None:`
- `get_scope_resolver` · `packages/ai-parrot-server/src/parrot/handlers/scope.py:181` — `def get_scope_resolver(app: Any) -> ScopeResolver:`
- `SessionScopeResolver.resolve` · `packages/ai-parrot-server/src/parrot/handlers/scope.py:117` — `async def resolve(self, request: web.Request) -> RequestScope:`
- `PermissionContext` · `packages/ai-parrot/src/parrot/auth/permission.py:88` — `class PermissionContext:`
- `UserSession` · `packages/ai-parrot/src/parrot/auth/permission.py:22` — `class UserSession:`

### Does NOT Exist

- Ni authenticated aislado ni client_id acreditan identidad humana o pertenencia. El primer programa no resuelve ambigüedad.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/navigator_access.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/caller_context.py#permission_context_for",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#get_scope_resolver",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#SessionScopeResolver.resolve",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#PermissionContext",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#UserSession"
  ]
}
```

## Implementation Notes

TASK-6824 aporta contrato de sesión y contexto Bearer 1.x.

Contrato entre tareas — PermissionContext.extra contiene credential_type (session u oauth), scopes (frozenset) y client_id (solo OAuth). El campo channel conserva http o mcp. Identidad y tenant son cadenas no vacías. Usa el mismo esquema en M4 y M6.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Normaliza en navigator_request_identity una sesión vigente o el Bearer ya validado. Contrasta mecanismo, sujeto, jti, cliente, generación, revocación, emisor y audiencias user + recurso exacto. Exige evidencia de Navigator, sin volver a decodificar. Usa RequestScope antes de permission_context_for y reconstruye el contexto sin su tenant de respaldo. Motivo — La sesión puede contener varios programas y roles que no pertenecen al token presentado.
2. Crea el arnés aiohttp con dos usuarios y organizaciones, dos clientes, reloj controlado y revocación simulada. Cubre sujeto contradictorio, programa ambiguo, clave, app, audiencia aislada, scopes vacíos, consentimiento válido y backend caído. Es la comprobación de AC 4.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py` (CREATE)

```python
"""Acceso HTTP basado en la identidad validada por Navigator."""
from collections.abc import Awaitable, Callable
from aiohttp import web
from parrot.auth.permission import PermissionContext, UserSession
from parrot.handlers.caller_context import permission_context_for
from parrot.handlers.scope import RequestScope, get_scope_resolver

async def navigator_request_identity(
    request: web.Request, *, resource: str | None, channel: str, single_tenant: str | None = None
) -> PermissionContext:
    """Exigir sujeto validado y pertenencia. Fallar con 401, 403 o 503 según §2."""
# FILL IN: Normaliza en navigator_request_identity una sesión vigente o el Bearer ya validado [AC 4]
```

**Why** — La sesión puede contener varios programas y roles que no pertenecen al token presentado.

### `packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py` (CREATE)

```python
"""Contratos de acceso Navigator con aplicación local y credenciales sintéticas."""
import pytest
from aiohttp import web
from parrot.handlers.navigator_access import navigator_request_identity

@pytest.mark.asyncio
async def test_request_identity_requires_membership() -> None:
    """Verificar petición propia, delegada y de tenant ambiguo."""
# FILL IN: Crea el arnés aiohttp con dos usuarios y organizaciones, dos clientes, reloj controlado y revocación simulada [AC 4]
```

**Why** — 401 para credencial o audiencia inválida, 403 para pertenencia o scope insuficiente y 503 ante dependencia propia no disponible. Roles solo de sesión, scopes inmutables en extra, sin JWT ni secretos.

### FILL IN checklist

- [ ] `navigator_access.py` — Resolver sujeto, scopes y pertenencia por petición (AC 4).
- [ ] `test_navigator_auth_1.py` — Resolver sujeto, scopes y pertenencia por petición (AC 4).

## Acceptance Criteria

- [ ] AC 4 — 401 para credencial o audiencia inválida, 403 para pertenencia o scope insuficiente y 503 ante dependencia propia no disponible. Roles solo de sesión, scopes inmutables en extra, sin JWT ni secretos.
- [ ] AC 4 — Con audiencia y sujeto válidos, el cliente autorizado por Navigator para el recurso pasa y otro sin autorización no genera contexto. La presencia de client_id por sí sola no acredita permiso.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py -q`

## Test Specification

Usa evidencia de autorización de cliente del servidor para el recurso esperado. Mantén iguales sujeto, tenant, scopes y audiencia al variar el permiso de cliente. Prueba ausencia de evidencia y rechazo explícito. No construyas una lista de confianza desde la petición.

Crea el arnés aiohttp con dos usuarios y organizaciones, dos clientes, reloj controlado y revocación simulada. Cubre sujeto contradictorio, programa ambiguo, clave, app, audiencia aislada, scopes vacíos, consentimiento válido y backend caído.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6826
- Feature: navigator-auth-1
- Implementation SHA: 296190a065bb62e2e35f1589bba600ee2ba214a5
- Closed at (UTC): 2026-12-29T18:05:01+00:00
- Fix commits: 2fc90b0b8e0a1a0bfcacd1f95b7734075f8961c3

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 581s · Tokens: n/a |
