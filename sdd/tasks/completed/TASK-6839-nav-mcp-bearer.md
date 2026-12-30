# TASK-6839: Adaptar el Bearer validado a un principal MCP

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6838
**Assigned-to**: unassigned

## Context

AuthHandler.get_session devuelve una respuesta web y la introspección con una identidad fija no cubre clientes públicos independientes. Ver §3 M6: Delegación MCP y §5 AC 7.

## Scope

**Ladder**: R7 · reuses `PBACGuard` — verified: `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:459`. Does NOT Exist `require_mount_grant` (query: `rg 'def require_mount_grant' packages`) · est. 85 LOC

M6: Delegación MCP · Adaptación de principal y permisos · AC 6, AC 7. La estimación corresponde al módulo completo.

- Exige Bearer OAuth de usuario ya validado por Navigator y usa navigator_request_identity con el recurso efectivo. Produce mcp_user normalizado sin token. Rechaza ausencia de middleware, cliente de máquina, audiencia incorrecta o sesión incoherente. No recurras a introspección si falla BEARER.
- Un token válido tiene canal MCP, usuario, tenant y roles de sesión. El contexto no persiste JWT ni usa scopes como roles. El error 401 conserva PRM y el rechazo queda auditado.
- En OAUTH2_EXTERNAL exigir resultado activo de la petición actual y audiencia del proveedor antes de publicar mcp_user. No usar la sesión MCP ni otro mecanismo al fallar la introspección.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/mcp/transports/base.py` | MODIFY | Adaptar el Bearer validado a un principal MCP |
| `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py` | MODIFY | Adaptar el Bearer validado a un principal MCP |
| `packages/ai-parrot-server/tests/mcp/test_principal_resolution.py` | MODIFY | Comprobar procedencia de roles y pertenencia |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from aiohttp import web  # packages/ai-parrot-server/src/parrot/mcp/transports/base.py:5
from parrot.auth.permission import PermissionContext, build_principal_context  # packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:56
from parrot.mcp.config import AuthMethod, MCPServerConfig  # packages/ai-parrot-server/tests/mcp/test_prm_metadata.py:8
import pytest  # packages/ai-parrot-server/tests/mcp/test_principal_resolution.py:3
from parrot.handlers.navigator_access import navigator_request_identity  # M3, TASK-6826
```

### Existing Signatures to Use

- `RemoteMCPServerBase._authenticate_bearer` · `packages/ai-parrot-server/src/parrot/mcp/transports/base.py:253` — `async def _authenticate_bearer(self, request: web.Request) -> web.Response | None:`
- `RemoteMCPServerBase._authenticate_oauth_external` · `packages/ai-parrot-server/src/parrot/mcp/transports/base.py:232` — `async def _authenticate_oauth_external(self, request: web.Request) -> web.Response | None:`
- `resolve_principal` · `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:128` — `async def resolve_principal( request: Any, mount_config: Any, *, audit_hook: AuditHook | None = None, ) -> "PermissionContext | web.Response":`
- `resolve_tenant` · `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:75` — `def resolve_tenant(token_info: dict[str, Any], mount_config: Any) -> str | None:`
- `TestPrincipalResolution.test_principal_from_oauth_and_api_key` · `packages/ai-parrot-server/tests/mcp/test_principal_resolution.py:66` — `async def test_principal_from_oauth_and_api_key(self, oauth_req, apikey_req, cfg_with_default):`
- `TestPrincipalResolution.test_tenant_precedence` · `packages/ai-parrot-server/tests/mcp/test_principal_resolution.py:84` — `def test_tenant_precedence(self, info, expected, cfg_with_default):`
- `oauth_req` · `packages/ai-parrot-server/tests/mcp/test_principal_resolution.py:31` — `def oauth_req():`
- `PermissionContext` · `packages/ai-parrot/src/parrot/auth/permission.py:88` — `class PermissionContext:`
- `AuthMethod.BEARER` · `packages/ai-parrot-server/src/parrot/mcp/config.py:16` — `BEARER = "bearer"  # navigator-auth session-based`

### Does NOT Exist

- La introspección Navigator 1.0 no es multi-cliente ni entrega tenant fiable.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/mcp/transports/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/mcp/principal_guard.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/mcp/test_principal_resolution.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/mcp/transports/base.py#RemoteMCPServerBase._authenticate_bearer",
    "sym:packages/ai-parrot-server/src/parrot/mcp/transports/base.py#RemoteMCPServerBase._authenticate_oauth_external",
    "sym:packages/ai-parrot-server/src/parrot/mcp/principal_guard.py#resolve_principal",
    "sym:packages/ai-parrot-server/src/parrot/mcp/principal_guard.py#resolve_tenant",
    "sym:packages/ai-parrot-server/tests/mcp/test_principal_resolution.py#TestPrincipalResolution.test_principal_from_oauth_and_api_key",
    "sym:packages/ai-parrot-server/tests/mcp/test_principal_resolution.py#TestPrincipalResolution.test_tenant_precedence",
    "sym:packages/ai-parrot-server/tests/mcp/test_principal_resolution.py#oauth_req",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#PermissionContext",
    "sym:packages/ai-parrot-server/src/parrot/mcp/config.py#AuthMethod.BEARER"
  ]
}
```

## Implementation Notes

TASK-6838 aporta el recurso canónico, la introspección por petición en los montajes externos y los cambios previos de transports/base.py.

M3 aporta extra con credential_type, scopes y client_id. mcp_user transporta los datos de esa identidad, user_id, tenant_id, roles, scopes, client_id y resource. Evita registrar el Bearer o almacenarlo. No llames a AuthHandler.get_session como si devolviera claims.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Exige Bearer OAuth de usuario ya validado por Navigator y usa navigator_request_identity con el recurso efectivo. Produce mcp_user normalizado sin token. Rechaza ausencia de middleware, cliente de máquina, audiencia incorrecta o sesión incoherente. No recurras a introspección si falla BEARER. Motivo — AuthHandler.get_session devuelve una respuesta web y la introspección con una identidad fija no cubre clientes públicos independientes.
2. Resuelve el tenant con pertenencia de servidor. Permite el valor fijo solo en montaje mono-tenant compatible. Separa scopes de roles en todos los perfiles. En OAuth externo elimina client_id como sustituto del usuario y conserva la validación del proveedor. Es la comprobación de AC 7.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/src/parrot/mcp/transports/base.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def _authenticate_bearer(self, request: web.Request) -> web.Response | None:` (verified: packages/ai-parrot-server/src/parrot/mcp/transports/base.py:253)
async def _authenticate_bearer(self, request: web.Request) -> web.Response | None:
    """Usar identidad de middleware validada, sin convertir respuestas HTTP en un usuario."""
# FILL IN: Exige Bearer OAuth de usuario ya validado por Navigator y usa navigator_request_identity con el recurso efectivo [AC 7]
```

**Why** — AuthHandler.get_session devuelve una respuesta web y la introspección con una identidad fija no cubre clientes públicos independientes.

### `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def resolve_principal(` (verified: packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:128)
async def resolve_principal(
    request: Any, mount_config: Any, *, audit_hook: AuditHook | None = None,
) -> "PermissionContext | web.Response":
    """Vincular principal y tenant comprobados. Auditar toda denegación sin material sensible."""
# FILL IN: Exige Bearer OAuth de usuario ya validado por Navigator y usa navigator_request_identity con el recurso efectivo [AC 7]
```

**Why** — AuthHandler.get_session devuelve una respuesta web y la introspección con una identidad fija no cubre clientes públicos independientes.

### `packages/ai-parrot-server/tests/mcp/test_principal_resolution.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `class TestPrincipalResolution:` (verified: packages/ai-parrot-server/tests/mcp/test_principal_resolution.py:65)
async def test_grant_is_not_a_role(self) -> None:
    """No incorporar scopes OAuth a los roles del usuario."""
# FILL IN: Comprobar procedencia de roles y pertenencia [AC 7]
```

**Why** — Un token válido tiene canal MCP, usuario, tenant y roles de sesión. El contexto no persiste JWT ni usa scopes como roles. El error 401 conserva PRM y el rechazo queda auditado.

### FILL IN checklist

- [ ] `base.py` — Adaptar el transporte remoto (AC 7).
- [ ] `principal_guard.py` — Aplicar la autorización por principal (AC 7).
- [ ] `test_principal_resolution.py` — Comprobar procedencia de roles y pertenencia (AC 7).

## Acceptance Criteria

- [ ] AC 7 — Un token válido tiene canal MCP, usuario, tenant y roles de sesión. El contexto no persiste JWT ni usa scopes como roles. El error 401 conserva PRM y el rechazo queda auditado.
- [ ] AC 7 — Introspección inactiva, ausente, errónea o con audiencia ajena impide publicar el principal y despachar. Un token inactivo devuelve 401 con PRM. BEARER nunca llama al proveedor externo.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/mcp/test_principal_resolution.py packages/ai-parrot-server/tests/mcp/test_prm_metadata.py -q`

## Test Specification

Usa el validador por montaje de TASK-6838. Comprueba que ninguna identidad previa sobrevive a una validación negativa. Verifica que el canal externo exige sujeto humano y no copia tokens ni usa client_id como sujeto.

Resuelve el tenant con pertenencia de servidor. Permite el valor fijo solo en montaje mono-tenant compatible. Separa scopes de roles en todos los perfiles. En OAuth externo elimina client_id como sustituto del usuario y conserva la validación del proveedor.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6839
- Feature: navigator-auth-1
- Implementation SHA: fe74ed2503d8120f82b6ebc8ea446d53a7c6f0e7
- Closed at (UTC): 2026-12-29T19:43:37+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 282s · Tokens: 167603 total |
