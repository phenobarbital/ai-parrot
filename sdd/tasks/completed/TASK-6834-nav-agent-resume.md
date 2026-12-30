# TASK-6834: Reautorizar AgentTalk._handle_hitl_resume

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6833
**Assigned-to**: unassigned

## Context

Una respuesta humana puede llegar después de que cambien las pertenencias o los permisos. Ver §3 M4: Autorización HTTP y §5 AC 5.

## Scope

**Ladder**: R7 · reuses `ToolManager` — verified: `packages/ai-parrot/src/parrot/tools/manager.py:2042`. Does NOT Exist `protected_dispatch` (query: `rg 'def protected_dispatch' packages`) · est. 110 LOC **Estado actual de la rama** (sustituye las afirmaciones Does NOT Exist de esta línea): `protected_dispatch` ya existe en `packages/ai-parrot/src/parrot/tools/manager.py` (TASK-6828) y `guard_navigator_credentials` / `navigator_request_identity` en `handlers/navigator_access.py` (TASK-6826/6827). Reutilizarlos, no recrearlos; no es un conflicto de alcance.

M4: Autorización HTTP · Vincular decisión a turno e invocación · AC 4, AC 5. La estimación corresponde al módulo completo.

- En _handle_hitl_resume resuelve de nuevo usuario, tenant y agente antes de entrar al procesamiento interno. Verifica coincidencia con el turno esperado y aplica el mismo protected_dispatch usado en el turno normal.
- Una interacción autorizada se reanuda una sola vez. Un cambio de identidad o revocación no consume la interacción ni ejecuta herramientas.

El responsable autorizó el 2026-12-30 conservar el tenant de origen en la suspensión y rechazar la reanudación si falta o difiere, incluido el acceso al catálogo de la pausa.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Reautorizar AgentTalk._handle_hitl_resume |
| `packages/ai-parrot-server/src/parrot/human/suspended_store.py` | MODIFY | Conservar y validar el tenant junto a la identidad del turno |
| `packages/ai-parrot-server/tests/test_suspended_store.py` | MODIFY | Verificar la serialización y el rechazo de pausas antiguas |
| `packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py` | MODIFY | Probar la reanudación con tenant verificado |
| `packages/ai-parrot-server/tests/test_hitl_web_suspend_resume.py` | MODIFY | Comprobar el tenant al suspender y reanudar |
| `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` | MODIFY | Aislar catálogos de pausas de otro tenant |
| `packages/ai-parrot/tests/human/test_hitl_audit_ingress.py` | MODIFY | Conservar la identidad autenticada y la correlación de auditoría |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from aiohttp import web  # packages/ai-parrot-server/src/parrot/handlers/agent.py:21
from typing import AsyncIterator, Awaitable, Callable, Dict, Any, List, Optional, Tuple, Union, TYPE_CHECKING  # packages/ai-parrot-server/src/parrot/handlers/agent.py:13
from parrot.handlers.navigator_access import authorize_protected_action  # M4, TASK-6830
from parrot.tools.manager import protected_dispatch  # M4, TASK-6828
```

### Existing Signatures to Use

- `AgentTalk._handle_hitl_resume` · `packages/ai-parrot-server/src/parrot/handlers/agent.py:2057` — `async def _handle_hitl_resume( self, hitl_response: dict, agent: Any, session_id: Optional[str], user_id: Optional[str], request_session: Any, ) -> web.Response:`
- `ToolManager.execute_tool` · `packages/ai-parrot/src/parrot/tools/manager.py:2042` — `async def execute_tool( self, tool_name: str, parameters: Dict[str, Any], permission_context: Optional["PermissionContext"] = None, *, return_tool_result: bool = False, request_tools: Optional[Mapping[str, Any]] = None, ) -> Any:`

### Does NOT Exist

- El id de interacción no acredita autorización ni sustituye la sesión.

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
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_hitl_resume",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.execute_tool"
  ]
}
```

## Implementation Notes

TASK-6833 aporta mismo agent.py y enlace del turno protegido.

Comprueba que el rechazo precede a la primera escritura en el flujo HITL. No cambies los códigos de interacción caducada o ya respondida. Si falta contexto previo, vuelve a construirlo con el sujeto validado.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. En _handle_hitl_resume resuelve de nuevo usuario, tenant y agente antes de entrar al procesamiento interno. Verifica coincidencia con el turno esperado y aplica el mismo protected_dispatch usado en el turno normal. Motivo — Una respuesta humana puede llegar después de que cambien las pertenencias o los permisos.
2. Conserva las comprobaciones de destinatario, TTL, respuesta previa y restauración del canal web. Rechaza antes de consumir la interacción si cambió el permiso. Prueba que un rechazo no escribe resultados. Es la comprobación de AC 5.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def _handle_hitl_resume(` (verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:2057)
async def _handle_hitl_resume( self, hitl_response: dict, agent: Any, session_id: Optional[str], user_id: Optional[str], request_session: Any, ) -> web.Response:
    """Una interacción autorizada se reanuda una sola vez."""
# FILL IN: En _handle_hitl_resume resuelve de nuevo usuario, tenant y agente antes de entrar al procesamiento interno [AC 5]
```

**Why** — Una respuesta humana puede llegar después de que cambien las pertenencias o los permisos.

### FILL IN checklist

- [ ] `agent.py` — Usar el ámbito de autorización en AgentTalk (AC 5).

## Acceptance Criteria

- [ ] AC 5 — Una interacción autorizada se reanuda una sola vez. Un cambio de identidad o revocación no consume la interacción ni ejecuta herramientas.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py -q`
- `pytest packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py -q`

## Test Specification

Conserva las comprobaciones de destinatario, TTL, respuesta previa y restauración del canal web. Rechaza antes de consumir la interacción si cambió el permiso. Prueba que un rechazo no escribe resultados.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6834
- Feature: navigator-auth-1
- Implementation SHA: 9153a6d7a9e0205da891dc5f5d323427dcd0e34b
- Closed at (UTC): 2026-12-30T14:29:32+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| review | Manual implementation review. Independent review outstanding. |
| scope | The approved tenant binding supplements the receipt and winner checks from 3ce47fabf2. Both dataset lookup and receipt require the stored interaction, bot, tenant, user and session to match. The tenant comes from the authenticated turn. Missing or foreign tenants cannot consume the reply. The original-turn audit and duplicate response tests passed. |
| tested_head | a0ae070ab25ac2f19dddaa5152e2ef686ecf0a3f |
| tests | 1080 feature and regression tests, 41 observer tests, 6 UI tests passed. Ruff and techwiki passed. |
