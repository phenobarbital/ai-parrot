# TASK-6840: Unificar permisos de catálogo e invocación MCP

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6839
**Assigned-to**: unassigned

## Context

Los nombres directos y agregados deben producir la misma decisión también en la lectura del catálogo como recurso. Ver §3 M6: Delegación MCP y §5 AC 7.

## Scope

**Ladder**: R7 · reuses `PBACGuard` — verified: `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:459`. Does NOT Exist `require_mount_grant` (query: `rg 'def require_mount_grant' packages`) · est. 85 LOC

M6: Delegación MCP · Adaptación de principal y permisos · AC 6, AC 7. La estimación corresponde al módulo completo.

- Integra require_mount_grant en PBACGuard. Exige autorización del agente y tool:execute con write sobre mcp:agent:{agente}:tool:{herramienta}. Para listar exige además read. Usa el resolver inyectado y no confíes en la lista ya entregada.
- La denegación oculta la herramienta y produce isError en invocación autenticada sin ejecutar nada. Un nombre desconocido o ausencia de resolver se deniega.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py` | MODIFY | Unificar permisos de catálogo e invocación MCP |
| `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py` | MODIFY | Unificar permisos de catálogo e invocación MCP |
| `packages/ai-parrot-server/tests/mcp/test_pbac_guard.py` | MODIFY | Comparar listado, lectura e invocación |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from aiohttp import web  # packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:54
from parrot.auth.permission import PermissionContext, build_principal_context  # packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:56
from parrot.auth.context import _pctx_var  # packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:48
import pytest  # packages/ai-parrot-server/tests/mcp/test_pbac_guard.py:17
```

### Existing Signatures to Use

- `_AgentBoundMCPServer._guard` · `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:153` — `async def _guard(self, request: web.Request) -> web.Response | None:`
- `_AggregateMCPServer._guard` · `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:231` — `async def _guard(self, request: web.Request) -> web.Response | None:`
- `AgentMCPMount._policy_filter_from_pbac` · `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:435` — `async def _policy_filter_from_pbac(self, agent_name: str, tool_name: str) -> bool:`
- `AgentMCPMount._effective_policy_filter` · `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:410` — `def _effective_policy_filter(self) -> ToolPolicyFilter | None:`
- `PBACGuard._permitted` · `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:459` — `async def _permitted(self, pctx: PermissionContext, tool_name: str) -> bool:`
- `PBACGuard.tools_list` · `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:518` — `async def tools_list(self, params: dict[str, Any], pctx: PermissionContext) -> dict[str, Any]:`
- `PBACGuard.tools_call` · `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:535` — `async def tools_call(self, params: dict[str, Any], pctx: PermissionContext) -> dict[str, Any]:`
- `TestPBACGuard.test_tools_list_filtered_by_policy` · `packages/ai-parrot-server/tests/mcp/test_pbac_guard.py:131` — `async def test_tools_list_filtered_by_policy(self, guard, denied_pctx):`
- `TestPBACGuard.test_tools_call_reverifies_policy` · `packages/ai-parrot-server/tests/mcp/test_pbac_guard.py:137` — `async def test_tools_call_reverifies_policy(self, guard, denied_pctx):`
- `_pctx` · `packages/ai-parrot-server/tests/mcp/test_pbac_guard.py:60` — `def _pctx(user_id: str) -> PermissionContext:`
- `_pctx_var` · `packages/ai-parrot/src/parrot/auth/context.py:33` — `_pctx_var: contextvars.ContextVar["PermissionContext | None"] = (`

### Does NOT Exist

- La forma agente__herramienta no tiene una política independiente y un filtro opcional no acredita permiso.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/mcp/principal_guard.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/mcp/agent_mount.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/mcp/test_pbac_guard.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/mcp/agent_mount.py#_AgentBoundMCPServer._guard",
    "sym:packages/ai-parrot-server/src/parrot/mcp/agent_mount.py#_AggregateMCPServer._guard",
    "sym:packages/ai-parrot-server/src/parrot/mcp/agent_mount.py#AgentMCPMount._policy_filter_from_pbac",
    "sym:packages/ai-parrot-server/src/parrot/mcp/agent_mount.py#AgentMCPMount._effective_policy_filter",
    "sym:packages/ai-parrot-server/src/parrot/mcp/principal_guard.py#PBACGuard._permitted",
    "sym:packages/ai-parrot-server/src/parrot/mcp/principal_guard.py#PBACGuard.tools_list",
    "sym:packages/ai-parrot-server/src/parrot/mcp/principal_guard.py#PBACGuard.tools_call",
    "sym:packages/ai-parrot-server/tests/mcp/test_pbac_guard.py#TestPBACGuard.test_tools_list_filtered_by_policy",
    "sym:packages/ai-parrot-server/tests/mcp/test_pbac_guard.py#TestPBACGuard.test_tools_call_reverifies_policy",
    "sym:packages/ai-parrot-server/tests/mcp/test_pbac_guard.py#_pctx",
    "sym:packages/ai-parrot/src/parrot/auth/context.py#_pctx_var"
  ]
}
```

## Implementation Notes

TASK-6839 aporta resolve_principal y scopes en principal_guard.py.

Comprueba primero acceso al agente directo y a cada agente del agregado. El catálogo de recursos y los dos modos de nombre han de invocar la misma función. Un cliente de máquina no adquiere identidad humana.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Integra require_mount_grant en PBACGuard. Exige autorización del agente y tool:execute con write sobre mcp:agent:{agente}:tool:{herramienta}. Para listar exige además read. Usa el resolver inyectado y no confíes en la lista ya entregada. Motivo — Los nombres directos y agregados deben producir la misma decisión también en la lectura del catálogo como recurso.
2. Aplica el mismo filtro a recursos y al agregado, incluidos filtros personalizados y recargas. Una excepción no abre el catálogo. Conserva auditoría sin argumentos, tamaños y plazos. Simula cambio de política entre lista y llamada. Es la comprobación de AC 7.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def _permitted(self, pctx: PermissionContext, tool_name: str) -> bool:` (verified: packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:459)
async def require_mount_grant(self, pctx: PermissionContext, resource: str) -> bool:
    """Exigir scope de ejecución y PBAC de agente y herramienta. Denegar cualquier fallo."""

async def _permitted(self, pctx: PermissionContext, tool_name: str) -> bool:
    """Reevaluar la misma identidad y recurso canónico en tools/list y tools/call."""
# FILL IN: Integra require_mount_grant en PBACGuard [AC 7]
```

**Why** — Los nombres directos y agregados deben producir la misma decisión también en la lectura del catálogo como recurso.

### `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `def setup(self, app: web.Application) -> web.Application:` (verified: packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:344)
# _AgentBoundMCPServer y _AggregateMCPServer usan la misma firma (2).
# Distinguir por clase y por resource_resolver=resource_from_aggregate en el segundo.
async def _policy_filter_from_pbac(self, agent_name: str, tool_name: str) -> bool:
    """La denegación oculta la herramienta y produce isError en invocación autenticada sin ejecutar nada."""
# FILL IN: Integra require_mount_grant en PBACGuard [AC 7]
```

**Why** — Los nombres directos y agregados deben producir la misma decisión también en la lectura del catálogo como recurso.

### `packages/ai-parrot-server/tests/mcp/test_pbac_guard.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `class TestPBACGuard:` (verified: packages/ai-parrot-server/tests/mcp/test_pbac_guard.py:130)
async def test_grant_revoked_after_list(self) -> None:
    """Ocultar y denegar antes del despacho en ambos nombres."""
# FILL IN: Comparar listado, lectura e invocación [AC 7]
```

**Why** — La denegación oculta la herramienta y produce isError en invocación autenticada sin ejecutar nada. Un nombre desconocido o ausencia de resolver se deniega.

### FILL IN checklist

- [ ] `principal_guard.py` — Aplicar la autorización por principal (AC 7).
- [ ] `agent_mount.py` — Cablear las dos formas del montaje (AC 7).
- [ ] `test_pbac_guard.py` — Comparar listado, lectura e invocación (AC 7).

## Acceptance Criteria

- [ ] AC 7 — La denegación oculta la herramienta y produce isError en invocación autenticada sin ejecutar nada. Un nombre desconocido o ausencia de resolver se deniega.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/mcp/test_pbac_guard.py packages/ai-parrot-server/tests/mcp/test_agent_mount.py -q`

## Test Specification

Aplica el mismo filtro a recursos y al agregado, incluidos filtros personalizados y recargas. Una excepción no abre el catálogo. Conserva auditoría sin argumentos, tamaños y plazos. Simula cambio de política entre lista y llamada.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6840
- Feature: navigator-auth-1
- Implementation SHA: 9df14ca2afb4421ef5c4e0a673a454f4b7dd50a4
- Closed at (UTC): 2026-12-29T19:52:35+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 2 (codex gpt-6.2-sol stopped on a stale import reference) · Duration: 262s · Tokens: 162649 total. Outside the task list: test_oauth_end_to_end_mocked needs read/write scopes; test_wire_agent_mount end-to-end needs Redis |
