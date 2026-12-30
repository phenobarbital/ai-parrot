# TASK-6833: Aislar la autorización del turno en AgentTalk._post_with_agent

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6829, TASK-6832
**Assigned-to**: unassigned

## Context

El turno del agente puede perder el contexto de permisos durante la preparación, la llamada o la iteración asíncrona. Ver §3 M4: Autorización HTTP y §5 AC 5.

## Scope

**Ladder**: R7 · reuses `ToolManager` — verified: `packages/ai-parrot/src/parrot/tools/manager.py:2042`. Does NOT Exist `protected_dispatch` (query: `rg 'def protected_dispatch' packages`) · est. 110 LOC **Estado actual de la rama** (sustituye las afirmaciones Does NOT Exist de esta línea): `protected_dispatch` ya existe en `packages/ai-parrot/src/parrot/tools/manager.py` (TASK-6828) y `guard_navigator_credentials` / `navigator_request_identity` en `handlers/navigator_access.py` (TASK-6826/6827). Reutilizarlos, no recrearlos; no es un conflicto de alcance.

M4: Autorización HTTP · Vincular decisión a turno e invocación · AC 4, AC 5. La estimación corresponde al módulo completo.

- En _post_with_agent descarta tenant y permission_context del cliente, conserva el contexto autorizado de servidor y falla si se pierde. Envuelve el ciclo completo del turno en protected_dispatch con callback ligado a tool:execute y al nombre efectivo.
- Sin permiso no se inicia herramienta, conexión ni escritura de historial. La cancelación libera el enlace y no altera el turno siguiente.

El responsable aprobó la opción B el 2026-12-30. Tras una denegación durante el turno tampoco se guarda el historial parcial, se publica el turno ni se registra la respuesta como completada.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | Aislar la autorización del turno en AgentTalk._post_with_agent |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | Compartir la denegación entre despachos y tareas del turno protegido |
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | Omitir historial, instantáneas y publicación tras una denegación |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | Omitir la respuesta completada en la memoria del agente |
| `packages/ai-parrot/tests/unit/bots/test_turn_publish_after_save.py` | MODIFY | Comprobar respuestas parciales, cancelación, concurrencia y publicación |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from aiohttp import web  # packages/ai-parrot-server/src/parrot/handlers/agent.py:21
from parrot.auth.permission import PermissionContext  # packages/ai-parrot-server/src/parrot/handlers/agent.py:96
from typing import AsyncIterator, Awaitable, Callable, Dict, Any, List, Optional, Tuple, Union, TYPE_CHECKING  # packages/ai-parrot-server/src/parrot/handlers/agent.py:13
from parrot.handlers.navigator_access import authorize_protected_action  # M4, TASK-6830
from parrot.tools.manager import protected_dispatch  # M4, TASK-6828
```

### Existing Signatures to Use

- `AgentTalk._post_with_agent` · `packages/ai-parrot-server/src/parrot/handlers/agent.py:2692` — `async def _post_with_agent( self, agent: AbstractBot, *, data: Dict[str, Any], attachments: Dict[str, Any], qs: Dict[str, Any], method_name: Optional[str], user_id: Optional[str], user_session: Optional[str], request_session: Any, is_user_bot: bool, ) -> web.Response:`
- `ToolManager.execute_tool` · `packages/ai-parrot/src/parrot/tools/manager.py:2042` — `async def execute_tool( self, tool_name: str, parameters: Dict[str, Any], permission_context: Optional["PermissionContext"] = None, *, return_tool_result: bool = False, request_tools: Optional[Mapping[str, Any]] = None, ) -> Any:`

### Does NOT Exist

- No hay garantía de que construir un generador dentro de un contexto proteja su iteración fuera de él.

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
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._post_with_agent",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.execute_tool"
  ]
}
```

## Implementation Notes

TASK-6829 aporta comprobación obligatoria en el despacho protegido. TASK-6832 aporta filtros del gestor de sesión en agent.py.

Al resolver permission_context_for no sustituyas un fallo por None. El callback debe exigir simultáneamente scope de operación y decisión PBAC en cada invocación.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. En _post_with_agent descarta tenant y permission_context del cliente, conserva el contexto autorizado de servidor y falla si se pierde. Envuelve el ciclo completo del turno en protected_dispatch con callback ligado a tool:execute y al nombre efectivo. Motivo — El turno del agente puede perder el contexto de permisos durante la preparación, la llamada o la iteración asíncrona.
2. Mantén agent.session, lease, gestor por sesión, streaming y limpieza ante desconexión. Asegura que el iterador se consume dentro del ámbito y que las tareas separadas no conservan una autorización reutilizable. Es la comprobación de AC 5.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/src/parrot/handlers/agent.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def _post_with_agent(` (verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:2692)
async def _post_with_agent( self, agent: AbstractBot, *, data: Dict[str, Any], attachments: Dict[str, Any], qs: Dict[str, Any], method_name: Optional[str], user_id: Optional[str], user_session: Optional[str], request_session: Any, is_user_bot: bool, ) -> web.Response:
    """Sin permiso no se inicia herramienta, conexión ni escritura de historial."""
# FILL IN: En _post_with_agent descarta tenant y permission_context del cliente, conserva el contexto autorizado de servidor y falla si se pierde [AC 5]
```

**Why** — El turno del agente puede perder el contexto de permisos durante la preparación, la llamada o la iteración asíncrona.

### FILL IN checklist

- [ ] `agent.py` — Usar el ámbito de autorización en AgentTalk (AC 5).

## Acceptance Criteria

- [ ] AC 5 — Sin permiso no se inicia herramienta, conexión ni escritura de historial. La cancelación libera el enlace y no altera el turno siguiente.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest tests/handlers/test_chatbothandler_pbac.py tests/handlers/test_toollist_pbac.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py -q`

## Test Specification

Mantén agent.session, lease, gestor por sesión, streaming y limpieza ante desconexión. Asegura que el iterador se consume dentro del ámbito y que las tareas separadas no conservan una autorización reutilizable.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6833
- Feature: navigator-auth-1
- Implementation SHA: fe8b980479eed734467abd0f92ae9c311ffb0710
- Closed at (UTC): 2026-12-30T14:29:24+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| review | Manual implementation review. Independent review outstanding. |
| scope | The approved option B covers refusals after admission. The dispatch outcome is shared with nested same-principal checks and child tasks. Both save paths and completed-agent memory check it. Reviewed the AgentTalk entry and stream gates from 8d70abeb92 alongside the new persistence changes. Swallowed refusal, cancellation, parallel allowed turns and history-disabled publication are covered. |
| tested_head | a0ae070ab25ac2f19dddaa5152e2ef686ecf0a3f |
| tests | 1080 feature and regression tests, 41 observer tests, 6 UI tests passed. Ruff and techwiki passed. |
