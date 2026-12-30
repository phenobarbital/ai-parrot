# TASK-6849: Documentation — wiki/security/auth/navigator-auth-1.md

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M
**Depends-on**: TASK-6842, TASK-6844, TASK-6845, TASK-6846, TASK-6847, TASK-6848, TASK-6909, TASK-6910
**Assigned-to**: unassigned

## Context

La activación depende del estado real de políticas, credenciales y consumidores de la base compartida. Ver §3 M3: Identidad y §5 AC 10.

## Scope

**Ladder**: R7 · reuses `permission_context_for` — verified: `packages/ai-parrot-server/src/parrot/handlers/caller_context.py:29`. Does NOT Exist `guard_navigator_credentials` (query: `rg 'def guard_navigator_credentials' packages`) · est. 115 LOC **Estado actual de la rama** (sustituye las afirmaciones Does NOT Exist de esta línea): `protected_dispatch` ya existe en `packages/ai-parrot/src/parrot/tools/manager.py` (TASK-6828) y `guard_navigator_credentials` / `navigator_request_identity` en `handlers/navigator_access.py` (TASK-6826/6827). Reutilizarlos, no recrearlos; no es un conflicto de alcance.

M3: Identidad · Filtro de transporte, identidad por petición y guía · AC 3, AC 4, AC 10. La estimación corresponde al módulo completo.

- Crea una sola guía con sdd/templates/techwiki-page.md. Contrasta cada ejemplo con los contratos entregados. Incluye la matriz de rutas y scopes, orden de montaje, perfiles CLI y UI, WS, metadatos de agente y agregado y canje con resource sin datos reales.
- Entregar el procedimiento y sus condiciones de aceptación sin ejecutar cambios operativos.

**NOT in scope**: Ejecutar el corte o modificar archivos de aplicación.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/security/auth/navigator-auth-1.md` | CREATE | Documentation — wiki/security/auth/navigator-auth-1.md |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Sin imports nuevos. Usar las referencias de API del módulo que define cada símbolo.

### Existing Signatures to Use

- `setup_pbac` · `packages/ai-parrot/src/parrot/auth/pbac.py:69` — `def setup_pbac( app: web.Application, policy_dir: str = "policies", cache_ttl: int = 30, default_effect: Optional[object] = None, ) -> "tuple[Optional[PDP], Optional[PolicyEvaluator], Optional[Guardian]]":`
- `AgentMCPMount.setup` · `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:344` — `def setup(self, app: web.Application) -> web.Application:`
- `TokenValidator.validate` · `packages/ai-parrot/src/parrot/core/ws_auth.py:77` — `async def validate(self, token: str) -> Optional[AuthenticatedUser]:`
- `login` · `packages/ai-parrot/src/parrot/cli/login.py:431` — `def login(server: str, client_id: str, scopes: Optional[str], no_browser: bool, allow_insecure_http: bool) -> None:`
- `StandardOAuth2Manager._exchange_code` · `packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py:190` — `async def _exchange_code(self, code: str, code_verifier: Optional[str]) -> Dict[str, Any]:`

### Does NOT Exist

- La prueba de CI no prueba la restauración de la base ni permite habilitar permisos de administración.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/security/auth/navigator-auth-1.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/pbac.py#setup_pbac",
    "sym:packages/ai-parrot-server/src/parrot/mcp/agent_mount.py#AgentMCPMount.setup",
    "sym:packages/ai-parrot/src/parrot/core/ws_auth.py#TokenValidator.validate",
    "sym:packages/ai-parrot/src/parrot/cli/login.py#login",
    "sym:packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py#StandardOAuth2Manager._exchange_code"
  ]
}
```

## Implementation Notes

TASK-6842 aporta ejemplos verificados de matriz HTTP y MCP. TASK-6844 aporta contrato de autenticación de usuario WS. TASK-6845 aporta validación de voz con IdP. TASK-6846 aporta opciones de dispositivo de la CLI. TASK-6847 aporta perfiles de dispositivo del SDK. TASK-6848 aporta ejemplo de resource en el canje saliente.

Incluye navauth self upgrade --check, copia y ensayo de restauración, retirada de CYPHER_TYPE y respaldo AUTH_TOKEN_SECRET en PARTNER_KEY, claves independientes y política de security_admin. Documenta first_party_only, lista técnica vacía, riesgos de defaults y superusers, clientes con redirección exacta, PKCE S256 y state de un uso. La reversión tras oauth2/002 requiere imágenes y base, auth antes de session, nunca TrocToken v1.

La guía fija el piso `navigator-auth>=1.1.1` y recoge del §7 del spec el corte de 1.1.x: solo `navauth self upgrade --check` antes de la ventana. Reservar `navauth self upgrade` para el corte tras autorización, ensayo de restauración, parada de escrituras y respaldo verificado, antes de arrancar 1.1.1. Incluir `identity/010` y `011`, revinculación de enlaces Azure, `apikey:rotate`, prefijo `NAVAUTH_`, despliegue en dos fases de Argon2id, políticas con `conditions` y los marcadores Basic/Entra que AI-Parrot no activa.

Confirmar la entrega de los símbolos documentados de TASK-6824, TASK-6825, TASK-6826, TASK-6827, TASK-6828, TASK-6829, TASK-6830, TASK-6831, TASK-6832, TASK-6833, TASK-6834, TASK-6835, TASK-6836, TASK-6837, TASK-6838, TASK-6839, TASK-6840, TASK-6841, TASK-6842, TASK-6843, TASK-6844, TASK-6845, TASK-6846, TASK-6847, TASK-6848. El índice expresa la clausura transitiva de esos requisitos.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Crea una sola guía con sdd/templates/techwiki-page.md. Contrasta cada ejemplo con los contratos entregados. Incluye la matriz de rutas y scopes, orden de montaje, perfiles CLI y UI, WS, metadatos de agente y agregado y canje con resource sin datos reales. Motivo — La activación depende del estado real de políticas, credenciales y consumidores de la base compartida.
2. Incluye comprobaciones de §7, inventario de auth.clients y vistas, diagnóstico efectivo por URI y permiso, prueba pública 3LO con dos clientes y revocación inmediata, copia restaurable, ventana, rotación y reversión. Distingue simulación y evidencia operativa pendiente. Es la comprobación de AC 10.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `wiki/security/auth/navigator-auth-1.md` (CREATE)

```markdown
---
title: Migración a navigator-auth 1.1.1
summary: Configuración, límites de acceso, comprobaciones y reversión de AI-Parrot.
---
# Migración a navigator-auth 1.1.1
## Purpose
## Public API
- [setup_pbac](ref:parrot.auth.pbac)
- [navigator_request_identity](ref:parrot.handlers.navigator_access)
- [AgentMCPMount](ref:parrot.mcp.agent_mount)
- [TokenValidator](ref:parrot.core.ws_auth)
## Configuration & Parameters
## Usage Examples
## Gotchas
## Related
- [Conexiones OAuth](delegated-auth-web-deployment.md)
<!-- FILL IN: Crea una sola guía con sdd/templates/techwiki-page.md. Contrasta cada ejemplo con los contratos entregados. Incluye la matriz de rutas y scopes, orden de montaje, perfiles CLI y UI, WS, metadatos de agente y agregado y canje con resource sin datos reales. [AC 10] -->
```

**Why** — La activación depende del estado real de políticas, credenciales y consumidores de la base compartida.

### FILL IN checklist

- [ ] `navigator-auth-1.md` — Documentation — wiki/security/auth/navigator-auth-1.md (AC 10).

## Acceptance Criteria

- [ ] AC 10 — La página pasa techwiki check y enlaza las APIs reales. Documenta el corte destructivo oauth2/002, recreación en auth.oauth_clients y restauración conjunta. No ejecuta migraciones ni publica secretos.
- [ ] AC 10 — La guía limita la fase previa a --check. El comando de escritura aparece solo dentro del corte autorizado, después de detener escrituras y verificar el respaldo y antes del arranque. Describe el aborto por falta de garantías y la restauración ante migración parcial.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/navigator-auth-1.spec.md --root .`

## Test Specification

Revisa el orden de cada ejemplo contra §7. Documenta que el comando sin restricción abarca oauth2/002 aunque solo se pretendan las migraciones de identidad. Contrasta los cuatro enlaces de API de §10. No ejecutes comandos de migración.

Incluye comprobaciones de §7, inventario de auth.clients y vistas, diagnóstico efectivo por URI y permiso, prueba pública 3LO con dos clientes y revocación inmediata, copia restaurable, ventana, rotación y reversión. Distingue simulación y evidencia operativa pendiente.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6849
- Feature: navigator-auth-1
- Implementation SHA: a078f2b11b0be44f5edc579798f7d1d0c09fb0e6
- Closed at (UTC): 2026-12-30T14:29:40+00:00
- Fix commits: a0ae070ab25ac2f19dddaa5152e2ef686ecf0a3f

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| review | Manual implementation review. Independent review outstanding. |
| scope | Reviewed the migration guide against the deployment conditions. Only the check command appears before cutover. Backup verification and write suspension precede the destructive migration. Client recreation, joint recovery, legacy HITL pauses and public delegation restrictions are documented. No deployment or migration was performed. |
| tested_head | a0ae070ab25ac2f19dddaa5152e2ef686ecf0a3f |
| tests | 1080 feature and regression tests, 41 observer tests, 6 UI tests passed. Ruff and techwiki passed. |
