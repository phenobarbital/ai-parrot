# TASK-6829: Comprobar el nombre efectivo en ToolManager._execute_tool_impl

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6828
**Assigned-to**: unassigned

## Context

La selección efectiva de herramienta ocurre después de la entrada pública y puede venir del registro de petición. Ver §3 M4: Autorización HTTP y §5 AC 5.

## Scope

**Ladder**: R7 · reuses `ToolManager` — verified: `packages/ai-parrot/src/parrot/tools/manager.py:2042`. Does NOT Exist `protected_dispatch` (query: `rg 'def protected_dispatch' packages`) · est. 110 LOC

M4: Autorización HTTP · Vincular decisión a turno e invocación · AC 4, AC 5. La estimación corresponde al módulo completo.

- En _execute_tool_impl aplica el callback del enlace protegido tras resolver y validar el nombre real, antes de reutilizar resultados, emitir eventos de inicio, confirmar, despachar remotamente o ejecutar. No confíes en la lista anterior.
- No se llama al cuerpo ni al proveedor al denegar, incluso con resolver ausente. Con permiso se ejecuta una vez y las llamadas no protegidas mantienen su contrato.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | Comprobar el nombre efectivo en ToolManager._execute_tool_impl |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from typing import Dict, List, Any, Mapping, Optional, Set, Union, Callable, TYPE_CHECKING  # packages/ai-parrot/src/parrot/tools/manager.py:2
from parrot.auth.permission import PermissionContext, UserSession  # packages/ai-parrot-server/src/parrot/handlers/caller_context.py:14
```

### Existing Signatures to Use

- `ToolManager._execute_tool_impl` · `packages/ai-parrot/src/parrot/tools/manager.py:2114` — `async def _execute_tool_impl( self, tool_name: str, parameters: Dict[str, Any], permission_context: Optional["PermissionContext"] = None, *, return_tool_result: bool = False, observation: Optional["_Observation"] = None, request_tools: Optional[Mapping[str, Any]] = None, ) -> Any:`
- `PBACPermissionResolver.can_execute` · `packages/ai-parrot/src/parrot/auth/resolver.py:289` — `async def can_execute( self, context: PermissionContext, tool_name: str, required_permissions: set[str], ) -> bool:`

### Does NOT Exist

- El resolver opcional no cubre por sí solo todos los caminos de ejecución.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/manager.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager._execute_tool_impl",
    "sym:packages/ai-parrot/src/parrot/auth/resolver.py#PBACPermissionResolver.can_execute"
  ]
}
```

## Implementation Notes

TASK-6828 aporta protected_dispatch y el enlace local de manager.py.

No alteres la firma pública execute_tool ni dupliques el callback en el observador. Comprueba la rama de cache antes de entregar un resultado reutilizado. El ensayo con revocación y espías está asignado a TASK-6837.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. En _execute_tool_impl aplica el callback del enlace protegido tras resolver y validar el nombre real, antes de reutilizar resultados, emitir eventos de inicio, confirmar, despachar remotamente o ejecutar. No confíes en la lista anterior. Motivo — La selección efectiva de herramienta ocurre después de la entrada pública y puede venir del registro de petición.
2. Para función simple, herramienta abstracta y request_tools impide un resultado exitoso ante rechazo o excepción. Preserva los controles adicionales del resolver, la semántica de errores, executed=False y el tipo de retorno. Es la comprobación de AC 5.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot/src/parrot/tools/manager.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def _execute_tool_impl(` (verified: packages/ai-parrot/src/parrot/tools/manager.py:2114)
async def _execute_tool_impl( self, tool_name: str, parameters: Dict[str, Any], permission_context: Optional["PermissionContext"] = None, *, return_tool_result: bool = False, observation: Optional["_Observation"] = None, request_tools: Optional[Mapping[str, Any]] = None, ) -> Any:
    """No se llama al cuerpo ni al proveedor al denegar, incluso con resolver ausente."""
# FILL IN: En _execute_tool_impl aplica el callback del enlace protegido tras resolver y validar el nombre real, antes de reutilizar resultados, emitir eventos de inicio, confirmar, despachar remotamente o ejecutar [AC 5]
```

**Why** — La selección efectiva de herramienta ocurre después de la entrada pública y puede venir del registro de petición.

### FILL IN checklist

- [ ] `manager.py` — Asegurar el despacho por tarea asíncrona (AC 5).

## Acceptance Criteria

- [ ] AC 5 — No se llama al cuerpo ni al proveedor al denegar, incluso con resolver ausente. Con permiso se ejecuta una vez y las llamadas no protegidas mantienen su contrato.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest tests/handlers/test_toollist_pbac.py -q`
- `pytest packages/ai-parrot/tests/tools/test_request_tool_enforcement.py packages/ai-parrot/tests/tools/test_tooldefinition_enforcement.py -q`

## Test Specification

Para función simple, herramienta abstracta y request_tools impide un resultado exitoso ante rechazo o excepción. Preserva los controles adicionales del resolver, la semántica de errores, executed=False y el tipo de retorno.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6829
- Feature: navigator-auth-1
- Implementation SHA: b99e3deaf9cb174344604e1382df68041c39848d
- Closed at (UTC): 2026-12-29T18:12:13+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 (zero-diff, work merged with TASK-6828) · Duration: 88s · Tokens: 99936 total |
