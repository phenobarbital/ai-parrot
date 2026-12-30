# TASK-6831: Cerrar el acceso al agente ante fallos de PBAC

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6830
**Assigned-to**: unassigned

## Context

La comprobación AgentTalk devuelve None cuando faltan Guardian, evaluador o contexto. Ver §3 M4: Autorización HTTP y §5 AC 4.

## Scope

**Ladder**: R7 · reuses `ToolManager` — verified: `packages/ai-parrot/src/parrot/tools/manager.py:2042`. Does NOT Exist `protected_dispatch` (query: `rg 'def protected_dispatch' packages`) · est. 110 LOC **Estado actual de la rama** (sustituye las afirmaciones Does NOT Exist de esta línea): `protected_dispatch` ya existe en `packages/ai-parrot/src/parrot/tools/manager.py` (TASK-6828) y `guard_navigator_credentials` / `navigator_request_identity` en `handlers/navigator_access.py` (TASK-6826/6827). Reutilizarlos, no recrearlos; no es un conflicto de alcance.

M4: Autorización HTTP · Vincular decisión a turno e invocación · AC 4, AC 5. La estimación corresponde al módulo completo.

- Cambia solo _check_pbac_agent_access a la firma anulable de M4. Invoca authorize_protected_action con el agente resuelto y la acción recibida. Conserva la identidad en la petición, nunca en un bot compartido.
- Una denegación y un fallo no alcanzan la sesión del agente. Una petición autorizada mantiene el comportamiento previo.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Cerrar el acceso al agente ante fallos de PBAC |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from aiohttp import web  # packages/ai-parrot-server/src/parrot/handlers/agent.py:21
from parrot.handlers.navigator_access import authorize_protected_action  # M4, TASK-6830
```

### Existing Signatures to Use

- `AgentTalk._check_pbac_agent_access` · `packages/ai-parrot-server/src/parrot/handlers/agent.py:477` — `async def _check_pbac_agent_access( self, agent_id: str, action: str = "agent:chat", ) -> web.Response:`
- `PermissionContext` · `packages/ai-parrot/src/parrot/auth/permission.py:88` — `class PermissionContext:`

### Does NOT Exist

- No existe un permiso implícito por ausencia de decoradores PBAC.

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
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._check_pbac_agent_access",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#PermissionContext"
  ]
}
```

## Implementation Notes

TASK-6830 aporta authorize_protected_action para agent:chat.

Para 401/403/503 conserva el estado y evita devolver texto de excepciones al cliente. Solo se modifica el método de autorización. Los consumidores post y patch se revisan en TASK-6832.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Cambia solo _check_pbac_agent_access a la firma anulable de M4. Invoca authorize_protected_action con el agente resuelto y la acción recibida. Conserva la identidad en la petición, nunca en un bot compartido. Motivo — La comprobación AgentTalk devuelve None cuando faltan Guardian, evaluador o contexto.
2. Devuelve None solo ante permiso explícito. Conserva las respuestas de autenticación y devuelve el error saneado de autorización o disponibilidad. Distingue response is not None en el contrato de los consumidores. Es la comprobación de AC 4.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def _check_pbac_agent_access(` (verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:477)
async def _check_pbac_agent_access(
    self, agent_id: str, action: str = "agent:chat"
) -> web.Response | None:
    """Solo una autorización explícita permite continuar con el agente."""
# FILL IN: Cambia solo _check_pbac_agent_access a la firma anulable de M4 [AC 4]
```

**Why** — La comprobación AgentTalk devuelve None cuando faltan Guardian, evaluador o contexto.

### FILL IN checklist

- [ ] `agent.py` — Usar el ámbito de autorización en AgentTalk (AC 4).

## Acceptance Criteria

- [ ] AC 4 — Una denegación y un fallo no alcanzan la sesión del agente. Una petición autorizada mantiene el comportamiento previo.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest tests/handlers/test_chatbothandler_pbac.py -q`
- `pytest packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py -q`

## Test Specification

Devuelve None solo ante permiso explícito. Conserva las respuestas de autenticación y devuelve el error saneado de autorización o disponibilidad. Distingue response is not None en el contrato de los consumidores.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6831
- Feature: navigator-auth-1
- Implementation SHA: af5ad40a92b4fb66fe84ac9e938c3b79134b666c
- Closed at (UTC): 2026-12-29T19:05:08+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 389s · Tokens: 131267 total. Follow-up fix 782bd7dbaf (outside this task's file list) registers agent:configure |
