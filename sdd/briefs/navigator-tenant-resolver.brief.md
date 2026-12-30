---
kind: brief
slug: navigator-tenant-resolver
key: "07d89a5ca3bb"
base_branch: dev
source:
  type: ledger
  ref: "issue:07d89a5ca3bb"
  url: null
jira_issue_key: null
ledger_issue: "issue:07d89a5ca3bb"
ledger_issues: ["issue:07d89a5ca3bb"]
claim_actor: "agent:sdd-brief"
created: "2026-12-30"
---

# Resolver el tenant activo de una sesión Navigator multiprograma

## Problem

El ledger registra una carencia funcional de severidad major en FEAT-1089.

> FEAT-1089 keeps 403 for ambiguous or missing tenant membership (owner decision 2026-12-30). The default SessionScopeResolver resolves a tenant only when the session has exactly one program, so users with several programs, superusers included, cannot use protected routes. Deliver as its own feature on the existing ScopeResolver contract (handlers/scope.py, app['scope_resolver']): server-side tenant selection with verified membership; client input never picks an unverified tenant. Split out of issue:65265c847f01. Independent of issue:b49f3bc27d06.

El punto 1 de `issue:65265c847f01` describe la falta de una selección de programa autorizada para usuarios de Navigator. Con varios programas y sin un tenant activo inequívoco, las rutas protegidas de FEAT-1089 responden 403. Una cuenta sin pertenencias sigue sin tener acceso. Este seguimiento no reclama el issue mixto ni cierra la parte de MCP autónomo.

## Root cause

En dev, `packages/ai-parrot-server/src/parrot/handlers/scope.py:155` solo elige tenant si hay un programa. El punto de extensión existe en `packages/ai-parrot-server/src/parrot/handlers/scope.py:181`. La aplicación configura la autenticación en `app.py:299` sin instalar un selector de programa activo. En FEAT-1089 (f8a0908fbd), `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py:278` consume ese resolver y la línea 306 rechaza la ambigüedad. La denegación es correcta.

## Research findings

RequestScope añade automáticamente el tenant recibido a sus pertenencias en `packages/ai-parrot-server/src/parrot/handlers/scope.py:88`. Validar contra ese resultado sería circular. El issue relacionado `issue:0c17fd78ba82` documenta cómo reemplazar el tenant puede arrastrar pertenencias anteriores. Los consumidores de Studio y los permisos de lectura comparten este contrato. Conservar los resolvers que ya aporta el host y los indicadores de permisos.

Base de publicación dev. Para comprobar el flujo de autorización completo, actualizar la rama con dev tras la integración de FEAT-1089 y volver a localizar las referencias. No copiar los cambios de su worktree.

## Decisions

- Instalar un adaptador optativo para despliegues Navigator. El host aporta el programa activo desde estado de servidor asociado al usuario y sesión actuales. No hay un campo estándar de programa activo verificado.
- Validar el programa contra pertenencias vigentes antes de construir el ámbito. Sin selector explícito, solo una pertenencia inequívoca permite selección automática. Una selección explícita ajena o caducada se deniega incluso si queda un solo programa. Sin pertenencia, o con varias sin selección, mantener 403 en las rutas protegidas. Un fallo del proveedor corresponde a 503.
- Evitar excepciones por superusuario y cualquier elección por query, cuerpo, cabeceras sin validar, client_id o primer elemento. No introducir endpoint de selección, permisos nuevos ni cambios de autenticación en MCP.

## Fix plan

- HOTFIX-07d89a5ca3bb-1 — Validar el programa activo antes de construir RequestScope.
- HOTFIX-07d89a5ca3bb-2 — Conectar el selector del despliegue y verificar la autorización de Navigator.

## Validation commands

Ejecutar tras integrar FEAT-1089, con el entorno compartido activo y los directorios src de ai-parrot-server y ai-parrot del worktree en PYTHONPATH. Guardar los registros en `artifacts/logs/`.

- `pytest packages/ai-parrot-server/tests/handlers/test_navigator_tenant_resolver.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_request_scope.py -q`
- `pytest packages/ai-parrot-server/tests/integration/test_navigator_tenant_scope.py -q`
- `pytest packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py -q`
