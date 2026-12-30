# TASK-6835: Aplicar identidad y control de ejecución en ChatHandler

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6829, TASK-6830
**Assigned-to**: unassigned

## Context

El chatbot conserva ramas que permiten continuar ante un error de política o un nombre vacío. Ver §3 M4: Autorización HTTP y §5 AC 5.

## Scope

**Ladder**: R7 · reuses `ToolManager` — verified: `packages/ai-parrot/src/parrot/tools/manager.py:2042`. Does NOT Exist `protected_dispatch` (query: `rg 'def protected_dispatch' packages`) · est. 110 LOC **Estado actual de la rama** (sustituye las afirmaciones Does NOT Exist de esta línea): `protected_dispatch` ya existe en `packages/ai-parrot/src/parrot/tools/manager.py` (TASK-6828) y `guard_navigator_credentials` / `navigator_request_identity` en `handlers/navigator_access.py` (TASK-6826/6827). Reutilizarlos, no recrearlos; no es un conflicto de alcance.

M4: Autorización HTTP · Vincular decisión a turno e invocación · AC 4, AC 5. La estimación corresponde al módulo completo.

- Aplica el control concreto en ChatHandler.get y post y en _check_pbac_chatbot_access, sin recurrir al comodín. Conserva bot.session y el tenant comprobado. No aceptes contexto suministrado por el cliente.
- Una decisión negativa impide entrar a la sesión o continuar el turno. El caso válido conserva chat y streaming. Se restaura el enlace en cancelación.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/chat.py` | MODIFY | Validar el chatbot concreto antes de usarlo |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from aiohttp import web  # packages/ai-parrot-server/src/parrot/handlers/chat.py:10
from parrot.auth.permission import PermissionContext, UserSession  # packages/ai-parrot-server/src/parrot/handlers/caller_context.py:14
from parrot.handlers.navigator_access import authorize_protected_action  # M4, TASK-6830
from parrot.tools.manager import protected_dispatch  # M4, TASK-6828
```

### Existing Signatures to Use

- `ChatHandler._check_pbac_chatbot_access` · `packages/ai-parrot-server/src/parrot/handlers/chat.py:49` — `async def _check_pbac_chatbot_access(self, chatbot_name: str) -> "web.Response | None":`
- `ChatHandler.post` · `packages/ai-parrot-server/src/parrot/handlers/chat.py:220` — `async def post(self, *args, **kwargs):`
- `ChatHandler.get` · `packages/ai-parrot-server/src/parrot/handlers/chat.py:117` — `async def get(self, **kwargs):`
- `ToolManager.execute_tool` · `packages/ai-parrot/src/parrot/tools/manager.py:2042` — `async def execute_tool( self, tool_name: str, parameters: Dict[str, Any], permission_context: Optional["PermissionContext"] = None, *, return_tool_result: bool = False, request_tools: Optional[Mapping[str, Any]] = None, ) -> Any:`

### Does NOT Exist

- El nombre ausente no corresponde a un agente universalmente permitido.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/chat.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler._check_pbac_chatbot_access",
    "sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler.post",
    "sym:packages/ai-parrot-server/src/parrot/handlers/chat.py#ChatHandler.get",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.execute_tool"
  ]
}
```

## Implementation Notes

TASK-6829 aporta control de invocación protegido de ToolManager. TASK-6830 aporta authorize_protected_action.

La revalidación real de extremo a extremo con chat se añade en TASK-6837. El catálogo constituye una comprobación de regresión complementaria.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Aplica el control concreto en ChatHandler.get y post y en _check_pbac_chatbot_access, sin recurrir al comodín. Conserva bot.session y el tenant comprobado. No aceptes contexto suministrado por el cliente. Motivo — El chatbot conserva ramas que permiten continuar ante un error de política o un nombre vacío.
2. Vincula protected_dispatch durante toda la respuesta, incluida iteración de streams y métodos personalizados. Distingue rechazo antes de transmitir y error de protocolo tras iniciar la respuesta. Es la comprobación de AC 5.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/src/parrot/handlers/chat.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def _check_pbac_chatbot_access(self, chatbot_name: str) -> "web.Response | None":` (verified: packages/ai-parrot-server/src/parrot/handlers/chat.py:49)
async def _check_pbac_chatbot_access(self, chatbot_name: str) -> "web.Response | None":
    """Autorizar el chatbot concreto antes de usarlo, también en streaming."""
# FILL IN: Aplica el control concreto en ChatHandler.get y post y en _check_pbac_chatbot_access, sin recurrir al comodín [AC 5]
```

**Why** — El chatbot conserva ramas que permiten continuar ante un error de política o un nombre vacío.

### FILL IN checklist

- [ ] `chat.py` — Validar el chatbot concreto antes de usarlo (AC 5).

## Acceptance Criteria

- [ ] AC 5 — Una decisión negativa impide entrar a la sesión o continuar el turno. El caso válido conserva chat y streaming. Se restaura el enlace en cancelación.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest tests/handlers/test_chatbothandler_pbac.py -q`
- `pytest packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py -q`

## Test Specification

Vincula protected_dispatch durante toda la respuesta, incluida iteración de streams y métodos personalizados. Distingue rechazo antes de transmitir y error de protocolo tras iniciar la respuesta.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6835
- Feature: navigator-auth-1
- Implementation SHA: 5bc887b2233e22d0b2687ca0c897c17cd257b57e
- Closed at (UTC): 2026-12-29T19:05:10+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 551s · Tokens: n/a |

### Final review (2026-12-29)

Fixed after closure: `ChatHandler.post` turned any user-bot lookup error into 503, so chatting with a system bot by
name failed (the user-bot table is keyed by UUID). Attributed to this delivery (gpt-6.2-sol, codex).
feedback NOT recorded: the execution had already ended.
