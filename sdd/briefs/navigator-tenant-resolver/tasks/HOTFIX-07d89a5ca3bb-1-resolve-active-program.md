# HOTFIX-07d89a5ca3bb-1: Validar el programa activo antes de construir RequestScope

**Feature**: BRIEF-07d89a5ca3bb
**Spec**: `sdd/briefs/navigator-tenant-resolver.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

## Context

En dev, `packages/ai-parrot-server/src/parrot/handlers/scope.py:155` solo elige tenant si hay un programa. El punto de extensión existe en `packages/ai-parrot-server/src/parrot/handlers/scope.py:181`. La aplicación configura la autenticación en `app.py:299` sin instalar un selector de programa activo. En FEAT-1089 (f8a0908fbd), `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py:278` consume ese resolver y la línea 306 rechaza la ambigüedad. La denegación es correcta.

## Scope

Validar el programa activo antes de construir RequestScope. Mantener los límites del brief y dejar fuera la autenticación MCP autónoma y cualquier cambio en el otro seguimiento de FEAT-1089.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/scope.py` | MODIFY | Adaptador NavigatorTenantResolver y contrato asíncrono de selección. |
| `packages/ai-parrot-server/tests/handlers/test_navigator_tenant_resolver.py` | CREATE | Matriz de pertenencia, denegaciones y errores. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from aiohttp import web
from navigator_auth.conf import AUTH_SESSION_OBJECT
from navigator_session import get_session
from parrot.auth.session_identity import resolve_user_id
```

### Existing Signatures to Use

Referencias verificadas en dev (9a59494a18), salvo las indicadas en FEAT-1089 (f8a0908fbd). Comprobar las firmas tras integrar la rama de origen.

- `ScopeResolver` en `packages/ai-parrot-server/src/parrot/handlers/scope.py:98`.
- `RequestScope.__post_init__` en `packages/ai-parrot-server/src/parrot/handlers/scope.py:68`.
- `SessionScopeResolver.resolve` en `packages/ai-parrot-server/src/parrot/handlers/scope.py:117`.

### Does NOT Exist

El dev de referencia carece de una selección de programa activo estándar en SessionScopeResolver. No asumir un campo de sesión.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/scope.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_navigator_tenant_resolver.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#ScopeResolver",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#RequestScope.__post_init__",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#SessionScopeResolver.resolve"
  ]
}
```

## Implementation Blueprint

1. Implementar NavigatorTenantResolver con la firma async resolve(self, request: web.Request) -> RequestScope. Reutilizar la lectura de identidad, grupos y flags del resolver de sesión. Preservar el comportamiento histórico de SessionScopeResolver cuando se usa solo.
2. Definir un callback asíncrono del host que devuelva el programa activo o None para el sujeto autenticado. Usar pertenencias vigentes de Navigator verificadas por el servidor. Un error de lectura debe poder distinguirse de un usuario sin programas. Nunca usar los datos del cliente para resolver el programa.
3. Comparar la propuesta con el conjunto autorizado original antes de construir un nuevo RequestScope. Excluir vacíos y valores inválidos. Sin selección elegir solo la pertenencia única. Rechazar selección contradictoria, incluso para administradores. Conservar tenants completos y flags legítimos sin arrastrar pertenencias de una petición previa.
4. Mantener el contrato de identidad ausente. Representar la falta de selección con tenant=None para que el guard protegido responda 403 y propagar indisponibilidad como 503. Impedir que el resultado de una petición cambie otra.

## Acceptance Criteria

- [ ] Una cuenta con A y B y selección B conserva sus grupos y ambas pertenencias. Sin selección queda sin tenant. Cambiar el orden de los programas no cambia la decisión.
- [ ] Probar cero, uno, duplicados, vacíos, selector ajeno, revocación de B y selección caducada cuando solo queda A. El superusuario no obtiene acceso implícito.
- [ ] Dos peticiones concurrentes con sujetos distintos mantienen resultados independientes. Un fallo del selector produce 503 y los campos enviados por el cliente no alteran la selección.
- [ ] Pasan los comandos indicados y la revisión de lint de los archivos afectados.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_navigator_tenant_resolver.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_request_scope.py -q`

## Test Specification

Crear casos parametrizados para la matriz de aceptación y pruebas de regresión contra el comportamiento anterior. Verificar también que la entrada no se muta.

## Agent Instructions

Implementar ahora en la rama local de ejecución del brief, que ya incluye FEAT-1089 en 9b774ce9f4. Revalidar contra dev antes de publicar. Revisar dependencias en `sdd/briefs/navigator-tenant-resolver.index.json`. Verificar rutas y firmas antes de implementar. Usar el entorno compartido con PYTHONPATH del worktree, registrar resultados en `artifacts/logs/` y cerrar con el flujo SDD del repositorio.

## Completion Note

- Task: HOTFIX-07d89a5ca3bb-1
- Feature: navigator-tenant-resolver
- Implementation SHA: fa6dcb870b961c9b1a33668ff4cdadbd8e0f83f0
- Closed at (UTC): 2026-12-30T00:47:13+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 6 |
| fix_commits | 0 |
| Close | No omitted task criteria. Deployment provides current server-side state keyed by user and session. |
| Decision | R2 and R6. Share SessionScopeResolver parsing (scope.py:117 at base) using the existing ScopeResolver contract consumed by navigator_access.py:278. No server handler selected an active program. Validate before RequestScope.__post_init__ can add the proposed tenant. |
| Reuse Assessment | Navigator session membership at a99d87a738. Preserve existing behavior for Studio, surfaces and default resolver callers. |
| Review | Checked the resolver against the original session programs before constructing RequestScope. The default retains raw list semantics. Only authenticated identities reach the server callback. Explicit nonmembers cannot trigger fallback and dependency errors return 503. Repeated dispatch checks use a request-local decision and revalidate current membership. Covered concurrent subjects, sessions, revocation and non-mutation. |
| Validation | pytest packages/ai-parrot-server/tests/handlers/test_navigator_tenant_resolver.py -q (19 passed), pytest packages/ai-parrot-server/tests/handlers/test_request_scope.py -q (108 passed), Ruff and Black clean. |

## Post-review (2026-12-30)

Independent code-reviewer pass over a99d87a738..de03016e65. CRITICAL fixed in d843429460: WebSocket turns no longer keep a pinned program selection. Deferred: issue:af8d90580ed8, issue:9dc5b4384b19, issue:d4388a6d5e05, issue:5f4de2dff2f8, issue:d0fa9e58c936, issue:0bcbc0b4e6c1. The fix was not re-reviewed. Final run: 153 passed, 1 failed (sandbox prerequisite, see HOTFIX-07d89a5ca3bb-2).

Owner decision (2026-12-30): the broader superuser rule is limited to Studio views (0af37befa4, issue:0e252c41ca36). The adapter honours only userinfo superuser=True.
