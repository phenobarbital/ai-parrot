# TASK-6841: Aislar las sesiones, los lotes y la información del transporte

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6839
**Assigned-to**: unassigned

## Context

La clave de sesión actual usa solo el identificador de usuario y permite confundir clientes, organizaciones o recursos. Ver §3 M6: Delegación MCP y §5 AC 7.

## Scope

**Ladder**: R7 · reuses `PBACGuard` — verified: `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:459`. Does NOT Exist `require_mount_grant` (query: `rg 'def require_mount_grant' packages`) · est. 85 LOC

M6: Delegación MCP · Adaptación de principal y permisos · AC 6, AC 7. La estimación corresponde al módulo completo.

- Deriva para delegación una representación estable e inequívoca de usuario, tenant, cliente y recurso antes de recuperar una sesión. Rechaza registros antiguos incompletos y no uses el JWT como clave. Mantén otros perfiles aislados.
- Cada verbo rechaza un vínculo ajeno tanto en memoria como al adoptar el registro compartido. La siguiente petición parte de contexto limpio y /info queda protegido.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py` | MODIFY | Vincular identidad en todo el ciclo de sesión |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from aiohttp import web  # packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py:50
from typing import Any  # packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py:47
from parrot.auth.context import _pctx_var  # packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:48
```

### Existing Signatures to Use

- `published_principal` · `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:192` — `async def published_principal(pctx: PermissionContext) -> AsyncIterator[PermissionContext]:`
- `StreamableHttpMCPServer._principal` · `packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py:325` — `def _principal(self, request: web.Request) -> Any:`
- `StreamableHttpMCPServer._handle_info` · `packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py:309` — `async def _handle_info(self, request: web.Request) -> web.Response:`
- `StreamableHttpMCPServer._handle_streamable_post` · `packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py:629` — `async def _handle_streamable_post(self, request: web.Request) -> web.StreamResponse:`
- `StreamableHttpMCPServer._handle_streamable_get` · `packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py:942` — `async def _handle_streamable_get(self, request: web.Request) -> web.StreamResponse:`
- `StreamableHttpMCPServer._handle_streamable_delete` · `packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py:1102` — `async def _handle_streamable_delete(self, request: web.Request) -> web.Response:`
- `_pctx_var` · `packages/ai-parrot/src/parrot/auth/context.py:33` — `_pctx_var: contextvars.ContextVar["PermissionContext | None"] = (`

### Does NOT Exist

- Mcp-Session-Id no autentica al usuario y el almacenamiento no contiene una autorización permanente.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/mcp/principal_guard.py#published_principal",
    "sym:packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py#StreamableHttpMCPServer._principal",
    "sym:packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py#StreamableHttpMCPServer._handle_info",
    "sym:packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py#StreamableHttpMCPServer._handle_streamable_post",
    "sym:packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py#StreamableHttpMCPServer._handle_streamable_get",
    "sym:packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py#StreamableHttpMCPServer._handle_streamable_delete",
    "sym:packages/ai-parrot/src/parrot/auth/context.py#_pctx_var"
  ]
}
```

## Implementation Notes

TASK-6839 aporta diccionario mcp_user normalizado.

Deriva el vínculo de user_id, tenant_id, client_id y resource de mcp_user. No uses repr de un objeto ni un hash de un token como vínculo de usuario delegado. Las pruebas de integración cruzada se añaden en TASK-6842.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Deriva para delegación una representación estable e inequívoca de usuario, tenant, cliente y recurso antes de recuperar una sesión. Rechaza registros antiguos incompletos y no uses el JWT como clave. Mantén otros perfiles aislados. Motivo — La clave de sesión actual usa solo el identificador de usuario y permite confundir clientes, organizaciones o recursos.
2. Aplica el control a POST, GET, DELETE e info antes de exponer contadores. Restaura _pctx_var en finally abarcando la publicación, el despacho de lotes, cancelación y streams. No dejes que una sesión persistida evite revalidar el Bearer. Es la comprobación de AC 7.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `def _principal(self, request: web.Request) -> Any:` (verified: packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py:325)
def _principal(self, request: web.Request) -> Any:
    """Vincular la sesión delegada a usuario, tenant, cliente y recurso sin almacenar el token."""
# FILL IN: Deriva para delegación una representación estable e inequívoca de usuario, tenant, cliente y recurso antes de recuperar una sesión [AC 7]
```

**Why** — La clave de sesión actual usa solo el identificador de usuario y permite confundir clientes, organizaciones o recursos.

### FILL IN checklist

- [ ] `streamable_http.py` — Vincular identidad en todo el ciclo de sesión (AC 7).

## Acceptance Criteria

- [ ] AC 7 — Cada verbo rechaza un vínculo ajeno tanto en memoria como al adoptar el registro compartido. La siguiente petición parte de contexto limpio y /info queda protegido.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/mcp/test_principal_resolution.py packages/ai-parrot-server/tests/mcp/test_pbac_guard.py -q`
- `pytest packages/ai-parrot-server/tests/mcp/test_streamable_http.py -q`

## Test Specification

Aplica el control a POST, GET, DELETE e info antes de exponer contadores. Restaura _pctx_var en finally abarcando la publicación, el despacho de lotes, cancelación y streams. No dejes que una sesión persistida evite revalidar el Bearer.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6841
- Feature: navigator-auth-1
- Implementation SHA: fe4cd1f5c8987fd7e7fa2e15796cf2e462b81f6a
- Closed at (UTC): 2026-12-29T20:04:48+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 3 (codex gpt-6.2-sol stopped on a stale contract; sonnet a2 adopted as a3) · Tokens: 160979 total. Orchestrator updated the obsolete test in b6e908c95d. Outside the task list: test_agent_mcp_integration isolation and oauth end-to-end need client_id and read/write scopes; the mount wiring test needs Redis |
