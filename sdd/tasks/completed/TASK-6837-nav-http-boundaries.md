# TASK-6837: Probar denegaciones HTTP, reanudación y despacho concurrente

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6834, TASK-6835, TASK-6836, TASK-6910
**Assigned-to**: unassigned

## Context

Los controles repartidos entre handlers y gestor necesitan una prueba observable en la última llamada. Ver §3 M4: Autorización HTTP y §5 AC 5.

## Scope

**Ladder**: R7 · reuses `ToolManager` — verified: `packages/ai-parrot/src/parrot/tools/manager.py:2042`. Does NOT Exist `protected_dispatch` (query: `rg 'def protected_dispatch' packages`) · est. 110 LOC **Estado actual de la rama** (sustituye las afirmaciones Does NOT Exist de esta línea): `protected_dispatch` ya existe en `packages/ai-parrot/src/parrot/tools/manager.py` (TASK-6828) y `guard_navigator_credentials` / `navigator_request_identity` en `handlers/navigator_access.py` (TASK-6826/6827). Reutilizarlos, no recrearlos; no es un conflicto de alcance.

M4: Autorización HTTP · Vincular decisión a turno e invocación · AC 4, AC 5. La estimación corresponde al módulo completo.

- Amplía el arnés de M3 con un espía local, uno de proveedor, historial observado y un evaluador que cambia su decisión después del listado. Ejecuta agente, chat, SSE, NDJSON, chunked, reanudación, herramienta directa y petición concurrente.
- Cero invocaciones, escrituras o conexiones tras rechazo. Un turno válido ejecuta una vez. Los fallos tardíos terminan el protocolo sin datos ni credenciales.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py` | MODIFY | Probar denegaciones HTTP, reanudación y despacho concurrente |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from unittest.mock import AsyncMock, MagicMock  # packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py:44
import pytest  # packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py:46
from aiohttp import web  # packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py:47
from parrot.tools.manager import protected_dispatch  # M4, TASK-6828
from parrot.tools.manager import ToolManager  # packages/ai-parrot/src/parrot/tools/manager.py:305
```

### Existing Signatures to Use

- `AgentTalk._handle_hitl_resume` · `packages/ai-parrot-server/src/parrot/handlers/agent.py:2057` — `async def _handle_hitl_resume( self, hitl_response: dict, agent: Any, session_id: Optional[str], user_id: Optional[str], request_session: Any, ) -> web.Response:`
- `ChatHandler.post` · `packages/ai-parrot-server/src/parrot/handlers/chat.py:220` — `async def post(self, *args, **kwargs):`
- `StreamHandler._bot_session` · `packages/ai-parrot-server/src/parrot/handlers/stream.py:361` — `async def _bot_session(self, request: web.Request, context: _StreamRequest) -> AsyncIterator[None]:`
- `ToolManager._execute_tool_impl` · `packages/ai-parrot/src/parrot/tools/manager.py:2114` — `async def _execute_tool_impl( self, tool_name: str, parameters: Dict[str, Any], permission_context: Optional["PermissionContext"] = None, *, return_tool_result: bool = False, observation: Optional["_Observation"] = None, request_tools: Optional[Mapping[str, Any]] = None, ) -> Any:`

### Does NOT Exist

- Un catálogo filtrado o un 403 aislado no demuestra que la herramienta no se haya ejecutado.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/agent.py#AgentTalk._handle_hitl_resume",
    "sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler.post",
    "sym:packages/ai-parrot-server/src/parrot/handlers/stream.py#StreamHandler._bot_session",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._execute_tool_impl"
  ]
}
```

## Implementation Notes

TASK-6834 aporta AgentTalk y reanudación protegida. TASK-6835 aporta ChatHandler.post protegido. TASK-6836 aporta turno StreamHandler protegido.

El caso positivo conserva el efecto una sola vez. Cubre sesión y 3LO válidos, rechazo de client_credentials y contextos arbitrarios, rollout SaaS y heredado, lista vacía y revocación después de listar. No se toca manager.py en esta tarea.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Amplía el arnés de M3 con un espía local, uno de proveedor, historial observado y un evaluador que cambia su decisión después del listado. Ejecuta agente, chat, SSE, NDJSON, chunked, reanudación, herramienta directa y petición concurrente. Motivo — Los controles repartidos entre handlers y gestor necesitan una prueba observable en la última llamada.
2. Simula pérdida del PDP, respuesta mal formada, revocación, tenant cruzado y contexto inyectado. Comprueba los controles positivos y negativos, la restauración tras cancelación y que no se conecta ningún MCP rechazado. Es la comprobación de AC 5.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py` (MODIFY)

```python
# AFTER — `async def test_request_identity_requires_membership(` (firma multilínea con fixtures) en packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py (alta de TASK-6826)
# occurrences: 1 prevista al integrar la dependencia. Verificar con grep -Fxc antes de editar.
# El archivo no existe en la base. Si cambia la firma, reconciliar con la tarea creadora.
async def test_protected_dispatch_denies_before_effect() -> None:
    """Verificar cero efectos y ausencia de fuga de contexto al cancelar."""
# FILL IN: Simula pérdida del PDP, respuesta mal formada, revocación, tenant cruzado y contexto inyectado [AC 5]
```

**Why** — Cero invocaciones, escrituras o conexiones tras rechazo. Un turno válido ejecuta una vez. Los fallos tardíos terminan el protocolo sin datos ni credenciales.

### FILL IN checklist

- [ ] `test_navigator_auth_1.py` — Probar denegaciones HTTP, reanudación y despacho concurrente (AC 5).

## Acceptance Criteria

- [ ] AC 5 — Cero invocaciones, escrituras o conexiones tras rechazo. Un turno válido ejecuta una vez. Los fallos tardíos terminan el protocolo sin datos ni credenciales.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py -q`

## Test Specification

Para agente, SSE y reanudación, retirar por separado el contexto vinculado y el permiso del PDP. Verificar cero efectos y en reanudación cero consumos de la interacción. Repetir con una petición nueva autorizada.

Simula pérdida del PDP, respuesta mal formada, revocación, tenant cruzado y contexto inyectado. Comprueba los controles positivos y negativos, la restauración tras cancelación y que no se conecta ningún MCP rechazado.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6837
- Feature: navigator-auth-1
- Implementation SHA: 0b5f81051b2fa6b77f0c14c3b6c8598c3a8e21f6
- Closed at (UTC): 2026-12-30T14:29:35+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| review | Manual implementation review. Independent review outstanding. |
| scope | The HTTP tests exercise refused MCP registration, missing and malformed decisions after listing, the shared history writer, tenant mismatches, and authorized and cancelled dispatch. Reviewed the streaming tests alongside the handler framing regressions and the new partial-turn tests. |
| tested_head | a0ae070ab25ac2f19dddaa5152e2ef686ecf0a3f |
| tests | 1080 feature and regression tests, 41 observer tests, 6 UI tests passed. Ruff and techwiki passed. |
