# TASK-6832: Restringir herramientas y conexiones MCP al conjunto permitido

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6831
**Assigned-to**: unassigned

## Context

Un fallo del filtrado antes de conectar servidores o registrar herramientas puede exponer credenciales a un recurso denegado. Ver §3 M4: Autorización HTTP y §5 AC 5.

## Scope

**Ladder**: R7 · reuses `ToolManager` — verified: `packages/ai-parrot/src/parrot/tools/manager.py:2042`. Does NOT Exist `protected_dispatch` (query: `rg 'def protected_dispatch' packages`) · est. 110 LOC **Estado actual de la rama** (sustituye las afirmaciones Does NOT Exist de esta línea): `protected_dispatch` ya existe en `packages/ai-parrot/src/parrot/tools/manager.py` (TASK-6828) y `guard_navigator_credentials` / `navigator_request_identity` en `handlers/navigator_access.py` (TASK-6826/6827). Reutilizarlos, no recrearlos; no es un conflicto de alcance.

M4: Autorización HTTP · Vincular decisión a turno e invocación · AC 4, AC 5. La estimación corresponde al módulo completo.

- Asegura que post y patch consumen la decisión antes de hidratar o conectar. Restringe herramientas del gestor de sesión y configuraciones MCP a filtered.allowed para tool:execute. Comprueba también scopes al exponer herramientas.
- Un conjunto vacío produce cero herramientas o conexiones. Un error no devuelve los objetos sin filtrar ni deja mutaciones compartidas.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Restringir herramientas y conexiones MCP al conjunto permitido |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from aiohttp import web  # packages/ai-parrot-server/src/parrot/handlers/agent.py:21
from ..tools.manager import ToolManager, get_toolkit_owner  # packages/ai-parrot-server/src/parrot/handlers/agent.py:50
from parrot.handlers.navigator_access import authorize_protected_action  # M4, TASK-6830
```

### Existing Signatures to Use

- `AgentTalk._filter_tools_for_user` · `packages/ai-parrot-server/src/parrot/handlers/agent.py:549` — `async def _filter_tools_for_user(self, tool_manager: "ToolManager") -> None:`
- `AgentTalk._filter_mcp_servers_for_user` · `packages/ai-parrot-server/src/parrot/handlers/agent.py:685` — `async def _filter_mcp_servers_for_user(self, mcp_server_configs: list) -> list:`
- `AgentTalk.post` · `packages/ai-parrot-server/src/parrot/handlers/agent.py:2380` — `async def post(self):`
- `AgentTalk.patch` · `packages/ai-parrot-server/src/parrot/handlers/agent.py:3258` — `async def patch(self):`
- `PBACPermissionResolver.can_execute` · `packages/ai-parrot/src/parrot/auth/resolver.py:289` — `async def can_execute( self, context: PermissionContext, tool_name: str, required_permissions: set[str], ) -> bool:`

### Does NOT Exist

- Una lista denied vacía no prueba que allowed contenga todos los recursos.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/agent.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._filter_tools_for_user",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._filter_mcp_servers_for_user",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.post",
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk.patch",
    "sym:packages/ai-parrot/src/parrot/auth/resolver.py#PBACPermissionResolver.can_execute"
  ]
}
```

## Implementation Notes

TASK-6831 aporta misma clase AgentTalk en agent.py y decisión de entrada.

Evita modificar los métodos de autorización, reanudación y turno que tienen su propia tarea. Si la carga captura una excepción del filtro, propaga la denegación antes de la conexión, sin restaurar la lista inicial.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Asegura que post y patch consumen la decisión antes de hidratar o conectar. Restringe herramientas del gestor de sesión y configuraciones MCP a filtered.allowed para tool:execute. Comprueba también scopes al exponer herramientas. Motivo — Un fallo del filtrado antes de conectar servidores o registrar herramientas puede exponer credenciales a un recurso denegado.
2. Valida la forma del resultado y aborta con 503 en errores, incluso en rutas de respaldo. Prueba allowed vacío, configuración desconocida y dos gestores concurrentes sin tocar el registro compartido. Es la comprobación de AC 5.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def _filter_tools_for_user(self, tool_manager: "ToolManager") -> None:` (verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:549)
async def _filter_tools_for_user(self, tool_manager: "ToolManager") -> None:
    """Aplicar la lista permitida al gestor de sesión. Abortar si el filtrado falla."""

async def _filter_mcp_servers_for_user(self, mcp_server_configs: list) -> list:
    """Devolver solo servidores permitidos. No conectar si la evaluación falla."""
# FILL IN: Asegura que post y patch consumen la decisión antes de hidratar o conectar [AC 5]
```

**Why** — Un fallo del filtrado antes de conectar servidores o registrar herramientas puede exponer credenciales a un recurso denegado.

### FILL IN checklist

- [ ] `agent.py` — Usar el ámbito de autorización en AgentTalk (AC 5).

## Acceptance Criteria

- [ ] AC 5 — Un conjunto vacío produce cero herramientas o conexiones. Un error no devuelve los objetos sin filtrar ni deja mutaciones compartidas.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest tests/handlers/test_toollist_pbac.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py -q`

## Test Specification

Valida la forma del resultado y aborta con 503 en errores, incluso en rutas de respaldo. Prueba allowed vacío, configuración desconocida y dos gestores concurrentes sin tocar el registro compartido.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6832
- Feature: navigator-auth-1
- Implementation SHA: 824b474db57295dc654479626ba57f3190dcae2b
- Closed at (UTC): 2026-12-29T19:35:34+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 1565s · Tokens: 170302 total. 8 tests outside the task list assert the old fail-open behaviour, to be fixed at feature end |
