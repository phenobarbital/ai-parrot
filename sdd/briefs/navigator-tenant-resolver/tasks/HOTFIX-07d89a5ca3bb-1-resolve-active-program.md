# HOTFIX-07d89a5ca3bb-1: Validar el programa activo antes de construir RequestScope

**Feature**: BRIEF-07d89a5ca3bb
**Spec**: `sdd/briefs/navigator-tenant-resolver.brief.md`
**Status**: pending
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

Pendiente de implementación y verificación.
