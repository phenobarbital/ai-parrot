# TASK-6828: Vincular la identidad del turno en ToolManager.execute_tool

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

## Context

ToolManager puede compartirse entre peticiones y el argumento de contexto puede llegar vacío o como marcador ambiental. Ver §3 M4: Autorización HTTP y §5 AC 5.

## Scope

**Ladder**: R7 · reuses `ToolManager` — verified: `packages/ai-parrot/src/parrot/tools/manager.py:2042`. Does NOT Exist `protected_dispatch` (query: `rg 'def protected_dispatch' packages`) · est. 110 LOC

M4: Autorización HTTP · Vincular decisión a turno e invocación · AC 4, AC 5. La estimación corresponde al módulo completo.

- Define protected_dispatch como contexto síncrono con ContextVar local a la tarea para el par contexto y comprobación asíncrona. Restaura exactamente el token previo en finally. En execute_tool conserva la firma y resuelve el marcador sin permitir anular la identidad obligatoria mediante None.
- La identidad protegida viaja por las dos ramas del observador, no queda en self y se restaura al salir. Sin enlace se mantiene el contrato previo.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | Vincular la identidad del turno en ToolManager.execute_tool |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from typing import Dict, List, Any, Mapping, Optional, Set, Union, Callable, TYPE_CHECKING  # packages/ai-parrot/src/parrot/tools/manager.py:2
from parrot.auth.permission import PermissionContext, UserSession  # packages/ai-parrot-server/src/parrot/handlers/caller_context.py:14
from contextlib import AbstractContextManager, contextmanager  # biblioteca estándar
from collections.abc import Awaitable  # biblioteca estándar
from contextvars import ContextVar  # packages/ai-parrot/src/parrot/tools/ambient_context.py:13
```

### Existing Signatures to Use

- `ToolManager.execute_tool` · `packages/ai-parrot/src/parrot/tools/manager.py:2042` — `async def execute_tool( self, tool_name: str, parameters: Dict[str, Any], permission_context: Optional["PermissionContext"] = None, *, return_tool_result: bool = False, request_tools: Optional[Mapping[str, Any]] = None, ) -> Any:`
- `PermissionContext` · `packages/ai-parrot/src/parrot/auth/permission.py:88` — `class PermissionContext:`
- `ambient_permission_context` · `packages/ai-parrot/src/parrot/tools/ambient_context.py:32` — `def ambient_permission_context() -> Any:`

### Does NOT Exist

- AMBIENT_PERMISSION_CONTEXT no transporta una comprobación PBAC obligatoria.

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
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.execute_tool",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#PermissionContext",
    "sym:packages/ai-parrot/src/parrot/tools/ambient_context.py#ambient_permission_context"
  ]
}
```

## Implementation Notes

El ámbito del gestor usa contexto local a cada tarea asíncrona y la API existente de permisos.

Mantén la función protected_dispatch en el módulo, fuera de ToolManager. Su callback recibe el nombre efectivo y falla con una excepción al denegar. El enlace queda inactivo por defecto y debe invalidarse al salir incluso para una tarea hija que conserve una copia del contexto.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Define protected_dispatch como contexto síncrono con ContextVar local a la tarea para el par contexto y comprobación asíncrona. Restaura exactamente el token previo en finally. En execute_tool conserva la firma y resuelve el marcador sin permitir anular la identidad obligatoria mediante None. Motivo — ToolManager puede compartirse entre peticiones y el argumento de contexto puede llegar vacío o como marcador ambiental.
2. Compara usuario y tenant de los contextos explícitos, impide suplantación y conserva observación y return_tool_result. Prueba anidamiento, cancelación y dos tareas simultáneas. Deja la comprobación por nombre al método interno. Es la comprobación de AC 5.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot/src/parrot/tools/manager.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def execute_tool(` (verified: packages/ai-parrot/src/parrot/tools/manager.py:2042)
def protected_dispatch(
    context: PermissionContext, check: Callable[[str], Awaitable[None]]
) -> AbstractContextManager[None]:
    """Acotar el control obligatorio al turno y restaurarlo incluso si se cancela la tarea."""

async def execute_tool(
    self, tool_name: str, parameters: Dict[str, Any], permission_context: Optional["PermissionContext"] = None,
    *, return_tool_result: bool = False, request_tools: Optional[Mapping[str, Any]] = None,
) -> Any:
    """Comprobar el nombre efectivo antes de cualquier despacho protegido. Impedir ejecución al denegar."""
# FILL IN: Define protected_dispatch como contexto síncrono con ContextVar local a la tarea para el par contexto y comprobación asíncrona [AC 5]
```

**Why** — ToolManager puede compartirse entre peticiones y el argumento de contexto puede llegar vacío o como marcador ambiental.

### FILL IN checklist

- [ ] `manager.py` — Asegurar el despacho por tarea asíncrona (AC 5).

## Acceptance Criteria

- [ ] AC 5 — La identidad protegida viaja por las dos ramas del observador, no queda en self y se restaura al salir. Sin enlace se mantiene el contrato previo.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest tests/handlers/test_toollist_pbac.py -q`
- `pytest packages/ai-parrot/tests/tools/test_ambient_context.py packages/ai-parrot/tests/tools/test_request_tool_enforcement.py -q`

## Test Specification

Compara usuario y tenant de los contextos explícitos, impide suplantación y conserva observación y return_tool_result. Prueba anidamiento, cancelación y dos tareas simultáneas. Deja la comprobación por nombre al método interno.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6828
- Feature: navigator-auth-1
- Implementation SHA: b99e3deaf9cb174344604e1382df68041c39848d
- Closed at (UTC): 2026-12-29T18:00:22+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 123s · Tokens: 111889 total |
