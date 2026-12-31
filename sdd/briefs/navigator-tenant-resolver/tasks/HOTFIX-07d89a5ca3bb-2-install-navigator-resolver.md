# HOTFIX-07d89a5ca3bb-2: Conectar el selector del despliegue y verificar la autorización de Navigator

**Feature**: BRIEF-07d89a5ca3bb
**Spec**: `sdd/briefs/navigator-tenant-resolver.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: HOTFIX-07d89a5ca3bb-1
**Assigned-to**: unassigned

## Context

En dev, `packages/ai-parrot-server/src/parrot/handlers/scope.py:155` solo elige tenant si hay un programa. El punto de extensión existe en `packages/ai-parrot-server/src/parrot/handlers/scope.py:181`. La aplicación configura la autenticación en `app.py:299` sin instalar un selector de programa activo. En FEAT-1089 (f8a0908fbd), `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py:278` consume ese resolver y la línea 306 rechaza la ambigüedad. La denegación es correcta.

## Scope

Conectar el selector del despliegue y verificar la autorización de Navigator. Mantener los límites del brief y dejar fuera la autenticación MCP autónoma y cualquier cambio en el otro seguimiento de FEAT-1089.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `app.py` | MODIFY | Instalación optativa durante la configuración de Navigator. |
| `packages/ai-parrot-server/src/parrot/handlers/scope.py` | MODIFY | Función de instalación idempotente para hosts aiohttp. |
| `packages/ai-parrot-server/tests/integration/test_navigator_tenant_scope.py` | CREATE | Ejercitar el resolver real y la comprobación de identidad. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.handlers.scope import get_scope_resolver, has_installed_resolver
```

### Existing Signatures to Use

Referencias verificadas en dev (9a59494a18), salvo las indicadas en FEAT-1089 (f8a0908fbd). Comprobar las firmas tras integrar la rama de origen.

- `Main.configure` en `app.py:115`.
- `has_installed_resolver` en `packages/ai-parrot-server/src/parrot/handlers/scope.py:176`.
- `get_scope_resolver` en `packages/ai-parrot-server/src/parrot/handlers/scope.py:181`.
- `navigator_request_identity` en `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py:203` (FEAT-1089).

### Does NOT Exist

El dev de referencia carece de una selección de programa activo estándar en SessionScopeResolver. No asumir un campo de sesión.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "app.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/scope.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/integration/test_navigator_tenant_scope.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:app.py#Main.configure",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#has_installed_resolver",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#get_scope_resolver",
    "sym:packages/ai-parrot-server/src/parrot/handlers/navigator_access.py#navigator_request_identity"
  ]
}
```

## Implementation Blueprint

1. Con FEAT-1089 disponible localmente, verificar navigator_request_identity y sus pruebas. Añadir un instalador que acepte el selector del host en la configuración de la aplicación antes de servir tráfico. Documentar en su docstring la clave de configuración y un ejemplo con estado de sesión validado.
2. Invocarlo en Main.configure junto al montaje de AuthHandler. Conservar resolvers existentes bajo las claves actual y heredada, respetar su precedencia y hacer la operación idempotente. Sin selector dejar el resolver por defecto y el estado de has_installed_resolver intactos.
3. Probar el flujo con el guard real, una sesión y un proveedor de selección controlados. No sustituir get_scope_resolver por un mock. Mantener la validación del sujeto y del token en el guard existente.

## Acceptance Criteria

- [ ] En una app con el selector instalado, A y B con B activo hacen que el contexto autorizado contenga B. Otro usuario no puede heredar B.
- [ ] Sin selección, sin pertenencia o con selección revocada el guard deniega con 403. Una caída produce 503. Una identidad ausente sigue la ruta 401.
- [ ] El resolver personalizado, el heredado y el comportamiento sin configuración permanecen intactos. Probar dos instalaciones seguidas y una petición con tenant manipulado.
- [ ] Pasan los comandos indicados y la revisión de lint de los archivos afectados.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_navigator_tenant_scope.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_navigator_tenant_resolver.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_request_scope.py -q`
- `pytest packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py -q`

## Test Specification

Probar a través de los handlers reales. Sustituir solo las dependencias externas necesarias. Verificar los resultados observables y el estado después de cada petición.

## Agent Instructions

Implementar ahora en la rama local de ejecución del brief, que ya incluye FEAT-1089 en 9b774ce9f4. Revalidar contra dev antes de publicar. Revisar dependencias en `sdd/briefs/navigator-tenant-resolver.index.json`. Verificar rutas y firmas antes de implementar. Usar el entorno compartido con PYTHONPATH del worktree, registrar resultados en `artifacts/logs/` y cerrar con el flujo SDD del repositorio.

## Completion Note

- Task: HOTFIX-07d89a5ca3bb-2
- Feature: navigator-tenant-resolver
- Implementation SHA: 47a8faf0014e8145abffb9910bf00d72b171d1fe
- Closed at (UTC): 2026-12-30T00:49:40+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 3 |
| fix_commits | 0 |
| Close | No omitted acceptance checks. A host must set NAVIGATOR_ACTIVE_PROGRAM_SELECTOR before configuration. No live deployment was contacted. |
| Decision | R2 and R6. Reuse has_installed_resolver and get_scope_resolver (scope.py:232,237 at base), consumed by navigator_access.py:278. Add the missing opt-in installer alongside AuthHandler (app.py:301 at base). |
| Reuse Assessment | Optional Navigator configuration at 0a833c2ef5. Preserve resolver precedence and unconfigured Studio behavior. |
| Review | Verified real chat and OAuth guard paths using the installed resolver, current Navigator session, request-local identity and real permission context. Deployment startup preserves current and legacy resolvers. No configuration leaves the default implicit. Unverified client tenant hints do not select a program. No changes to token or MCP authentication. |
| Validation | All four brief pytest suites passed together (153 tests). New integration suite passed independently (12 tests). Diff-scoped lint completed with no changes or tool errors. Existing app.py F841 on tasker is the sole residual. |

## Host verification pending

test_navigator_auth_1.py::test_no_own_route_enables_key_or_entra_transports :: command=pytest packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py -q :: prerequisite=readable source tree (sandbox placeholder files under parrot/flows/dev_loop raise PermissionError). A git grep of tracked sources found none of the markers.

Host verification (reported by the user, 2026-12-30): test_navigator_auth_1.py 14 passed; the pending check is cleared. test_saas_auth_hardening.py: 75 passed, 1 failed (TestWsSubprotocolPreauth::test_valid_subprotocol_token_no_longer_401), cause not yet confirmed.

The WS subprotocol failure above was a test setup problem (no stored user for the test token), fixed in bfc715d342. Host run reported by the user: test_saas_auth_hardening.py 76 passed (issue:59407de1ead9).

### Retest after FEAT-1089 reached `dev`

Commits replayed on `fix-07d89a5ca3bb-navigator-tenant-resolver` after merging `dev` at `0951107fba`; code HEAD `853e185316`.
The earlier WebSocket test fix (`bfc715d342`) was dropped: `dev` already has a stronger version of that test.

- Host: `test_saas_auth_hardening.py` and `test_navigator_auth_1.py`, 129 passed (reported by the owner).
- Sandbox: 53 focused files, 711 passed, 20 failed, 18 skipped; Studio, 665 passed, 22 failed, 487 skipped.
  The same tests fail with the `dev` source files in place of the changed ones.
