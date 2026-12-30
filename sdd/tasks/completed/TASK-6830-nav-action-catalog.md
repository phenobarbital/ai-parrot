# TASK-6830: Autorizar acciones y filtrar los catálogos HTTP

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6825, TASK-6827
**Assigned-to**: unassigned

## Context

Los catálogos actuales pueden devolver todos los elementos cuando falta el evaluador. Ver §3 M4: Autorización HTTP y §5 AC 4.

## Scope

**Ladder**: R7 · reuses `ToolManager` — verified: `packages/ai-parrot/src/parrot/tools/manager.py:2042`. Does NOT Exist `protected_dispatch` (query: `rg 'def protected_dispatch' packages`) · est. 110 LOC **Estado actual de la rama** (sustituye las afirmaciones Does NOT Exist de esta línea): `protected_dispatch` ya existe en `packages/ai-parrot/src/parrot/tools/manager.py` (TASK-6828) y `guard_navigator_credentials` / `navigator_request_identity` en `handlers/navigator_access.py` (TASK-6826/6827). Reutilizarlos, no recrearlos; no es un conflicto de alcance.

M4: Autorización HTTP · Vincular decisión a turno e invocación · AC 4, AC 5. La estimación corresponde al módulo completo.

- Añade authorize_protected_action a la frontera compartida. Toma PARROT_AUTH_RESOURCE_URL de NavConfig, exige el mínimo configurado y read para listar o write para conversar y ejecutar con delegación. Consulta el PDP del recurso preciso y mantén las comprobaciones del tenant.
- agent:list y tool:list respetan 401, 403 y 503. Una lista permitida vacía no se repuebla y los elementos del host siguen excluidos.
- Preparar los dobles de AgentTalk que usarán TASK-6831 a TASK-6834 con identidad validada y autorización explícita por recurso. Mantener el rechazo por contexto ausente.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py` | MODIFY | Autorizar acciones y filtrar los catálogos HTTP |
| `packages/ai-parrot-server/src/parrot/handlers/bots.py` | MODIFY | Aplicar la lista permitida al catálogo de agentes y herramientas |
| `tests/handlers/test_chatbothandler_pbac.py` | MODIFY | Actualizar expectativas de acceso de agentes |
| `tests/handlers/test_toollist_pbac.py` | MODIFY | Cubrir fallos y conjunto permitido vacío |
| `packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py` | MODIFY | Preparar identidad y permiso del gestor de sesión |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | Vincular la autorización de servidor en la fixture SSE |
| `packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py` | MODIFY | Proveer petición autorizada para reanudación HITL |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from aiohttp.test_utils import make_mocked_request  # packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py:19
from parrot.handlers.agent import AgentTalk  # packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py:20
from typing import Any  # packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py:14
from aiohttp import web  # packages/ai-parrot-server/src/parrot/handlers/caller_context.py:10
from parrot.auth.permission import PermissionContext, UserSession  # packages/ai-parrot-server/src/parrot/handlers/caller_context.py:14
from navconfig import config  # packages/ai-parrot-server/src/parrot/server/ui/serving.py:26
from navigator_auth.abac.policies.resources import ResourceType as _ResourceType  # packages/ai-parrot-server/src/parrot/handlers/bots.py:12
import pytest  # tests/handlers/test_chatbothandler_pbac.py:10
from unittest.mock import AsyncMock, MagicMock, patch  # tests/handlers/test_chatbothandler_pbac.py:11
from navigator_auth.scopes import enforce_scopes  # navigator_auth/scopes.py:177
from parrot.handlers.navigator_access import authorize_protected_action  # alta M4, solo handlers consumidores
```

### Existing Signatures to Use

- `setup_pbac` · `packages/ai-parrot/src/parrot/auth/pbac.py:69` — `def setup_pbac( app: web.Application, policy_dir: str = "policies", cache_ttl: int = 30, default_effect: Optional[object] = None, ) -> "tuple[Optional[PDP], Optional[PolicyEvaluator], Optional[Guardian]]":`
- `_PBACHandlerMixin._get_pbac_evaluator` · `packages/ai-parrot-server/src/parrot/handlers/bots.py:50` — `def _get_pbac_evaluator(self):`
- `ChatbotHandler._get_one` · `packages/ai-parrot-server/src/parrot/handlers/bots.py:612` — `async def _get_one(self, name: str):`
- `ChatbotHandler._get_all` · `packages/ai-parrot-server/src/parrot/handlers/bots.py:667` — `async def _get_all(self):`
- `ToolList.get` · `packages/ai-parrot-server/src/parrot/handlers/bots.py:1309` — `async def get(self):`
- `TestChatbotHandlerPBAC._make_handler` · `tests/handlers/test_chatbothandler_pbac.py:17` — `def _make_handler(self, has_pdp: bool = True, evaluator_allows: bool = True):`
- `TestChatbotHandlerPBAC.test_get_one_no_pbac` · `tests/handlers/test_chatbothandler_pbac.py:97` — `async def test_get_one_no_pbac(self):`
- `TestChatbotHandlerPBAC.test_get_all_no_pbac_returns_all` · `tests/handlers/test_chatbothandler_pbac.py:113` — `async def test_get_all_no_pbac_returns_all(self):`
- `TestToolListPBAC._make_handler` · `tests/handlers/test_toollist_pbac.py:21` — `def _make_handler(self, has_pdp: bool = True, allowed_tools=None):`
- `TestToolListPBAC.test_get_no_pbac_returns_all` · `tests/handlers/test_toollist_pbac.py:60` — `async def test_get_no_pbac_returns_all(self):`
- `TestToolListPBAC.test_get_evaluator_error_fails_open` · `tests/handlers/test_toollist_pbac.py:108` — `async def test_get_evaluator_error_fails_open(self):`
- `TestToolListHostEntries.test_host_and_walk_entries_are_not_listed` · `tests/handlers/test_toollist_pbac.py:155` — `async def test_host_and_walk_entries_are_not_listed(self):`
- `TestToolListHostEntries.test_builtin_entries_are_listed_from_their_class` · `tests/handlers/test_toollist_pbac.py:170` — `async def test_builtin_entries_are_listed_from_their_class(self):`
- `PermissionContext` · `packages/ai-parrot/src/parrot/auth/permission.py:88` — `class PermissionContext:`
- `_talk` · `packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py:70` — `def _talk(monkeypatch: pytest.MonkeyPatch) -> AgentTalk:`
- `_post_handler` · `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py:185` — `def _post_handler(monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any], accept: str = "") -> tuple[Any, Any]:`
- `view` · `packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py:126` — `def view():`

### Does NOT Exist

- El atributo allowed ausente no equivale a una autorización global.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/navigator_access.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/bots.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/handlers/test_chatbothandler_pbac.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/handlers/test_toollist_pbac.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py#view",
    "sym:packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py#_post_handler",
    "sym:packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py#_talk",
    "sym:packages/ai-parrot/src/parrot/auth/pbac.py#setup_pbac",
    "sym:packages/ai-parrot-server/src/parrot/handlers/bots.py#_PBACHandlerMixin._get_pbac_evaluator",
    "sym:packages/ai-parrot-server/src/parrot/handlers/bots.py#ChatbotHandler._get_one",
    "sym:packages/ai-parrot-server/src/parrot/handlers/bots.py#ChatbotHandler._get_all",
    "sym:packages/ai-parrot-server/src/parrot/handlers/bots.py#ToolList.get",
    "sym:tests/handlers/test_chatbothandler_pbac.py#TestChatbotHandlerPBAC._make_handler",
    "sym:tests/handlers/test_chatbothandler_pbac.py#TestChatbotHandlerPBAC.test_get_one_no_pbac",
    "sym:tests/handlers/test_chatbothandler_pbac.py#TestChatbotHandlerPBAC.test_get_all_no_pbac_returns_all",
    "sym:tests/handlers/test_toollist_pbac.py#TestToolListPBAC._make_handler",
    "sym:tests/handlers/test_toollist_pbac.py#TestToolListPBAC.test_get_no_pbac_returns_all",
    "sym:tests/handlers/test_toollist_pbac.py#TestToolListPBAC.test_get_evaluator_error_fails_open",
    "sym:tests/handlers/test_toollist_pbac.py#TestToolListHostEntries.test_host_and_walk_entries_are_not_listed",
    "sym:tests/handlers/test_toollist_pbac.py#TestToolListHostEntries.test_builtin_entries_are_listed_from_their_class",
    "sym:packages/ai-parrot/src/parrot/auth/permission.py#PermissionContext"
  ]
}
```

## Implementation Notes

TASK-6825 aporta pdp.evaluator compartido. TASK-6827 aporta navigator_request_identity y el mismo navigator_access.py.

Acepta acciones explícitas agent:list, agent:chat, tool:list y tool:execute. Para agentes y chat recibe siempre un nombre resuelto. La API solo devuelve PermissionContext en éxito. No emitas un catálogo parcial ante fallo de infraestructura.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Añade authorize_protected_action a la frontera compartida. Toma PARROT_AUTH_RESOURCE_URL de NavConfig, exige el mínimo configurado y read para listar o write para conversar y ejecutar con delegación. Consulta el PDP del recurso preciso y mantén las comprobaciones del tenant. Motivo — Los catálogos actuales pueden devolver todos los elementos cuando falta el evaluador.
2. En ChatbotHandler y ToolList conserva únicamente entradas expresamente permitidas. Sustituye las expectativas de apertura por 503 ante PDP ausente, contexto incompleto, excepción o respuesta mal formada. Conserva la distinción entre denegación individual, lista vacía y error global. Es la comprobación de AC 4.
3. Prepara los tres auxiliares de prueba antes del cambio de AgentTalk. Usa el mismo contrato de identidad y autorización que en los catálogos, sin sustituir el turno ni el despacho bajo prueba.
4. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py` (MODIFY)

```python
# AFTER — `async def navigator_request_identity(` en packages/ai-parrot-server/src/parrot/handlers/navigator_access.py (alta de TASK-6826)
# occurrences: 1 prevista al integrar la dependencia. Verificar con grep -Fxc antes de editar.
# El archivo no existe en la base. Si cambia la firma, reconciliar con la tarea creadora.
async def authorize_protected_action(
    request: web.Request, *, action: str, resource_name: str
) -> PermissionContext:
    """Autorizar el recurso resuelto y sus scopes. Denegar errores de PBAC y contextos incompletos."""
# FILL IN: Añade authorize_protected_action a la frontera compartida [AC 4]
```

**Why** — Los catálogos actuales pueden devolver todos los elementos cuando falta el evaluador.

### `packages/ai-parrot-server/src/parrot/handlers/bots.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `class ToolList(_PBACHandlerMixin, BaseView):` (verified: packages/ai-parrot-server/src/parrot/handlers/bots.py:1298)
async def _get_one(self, name: str):
    """agent:list y tool:list respetan 401, 403 y 503."""
# FILL IN: Aplicar la lista permitida al catálogo de agentes y herramientas [AC 4]
```

**Why** — Los catálogos actuales pueden devolver todos los elementos cuando falta el evaluador.

### `tests/handlers/test_chatbothandler_pbac.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `class TestChatbotHandlerPBAC:` (verified: tests/handlers/test_chatbothandler_pbac.py:14)
async def test_catalog_rejects_missing_pdp(self) -> None:
    """Sin PDP no se devuelve el listado de agentes."""
# FILL IN: Actualizar expectativas de acceso de agentes [AC 4]
```

**Why** — agent:list y tool:list respetan 401, 403 y 503. Una lista permitida vacía no se repuebla y los elementos del host siguen excluidos.

### `tests/handlers/test_toollist_pbac.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `class TestToolListPBAC:` (verified: tests/handlers/test_toollist_pbac.py:18)
async def test_tool_list_failed_evaluation(self) -> None:
    """Una excepción no libera el catálogo."""
# FILL IN: Cubrir fallos y conjunto permitido vacío [AC 4]
```

**Why** — agent:list y tool:list respetan 401, 403 y 503. Una lista permitida vacía no se repuebla y los elementos del host siguen excluidos.

### `packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `def _talk(monkeypatch: pytest.MonkeyPatch) -> AgentTalk:` (verified: packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py:70)
def _talk(monkeypatch: pytest.MonkeyPatch) -> AgentTalk:
    """Preparar identidad y permiso del gestor de sesión."""
# FILL IN: Usar una petición con sujeto, pertenencia, tenant y PDP para el agente y sus herramientas. Mantener las comprobaciones de aislamiento [AC 5]
```

**Why** — El acceso interno al turno no atraviesa la autenticación HTTP.

### `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `def _post_handler(monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any], accept: str = "") -> tuple[Any, Any]:` (verified: packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py:185)
def _post_handler(monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any], accept: str = "") -> tuple[Any, Any]:
    """Vincular la autorización de servidor en la fixture SSE."""
# FILL IN: Sustituir el éxito vacío del mock de acceso por una decisión que vincule PermissionContext en la petición. Conservar selectores y streaming [AC 5]
```

**Why** — Un retorno None aislado pierde la identidad que consume el turno.

### `packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `def view():` (verified: packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py:126)
def view() -> _FakeAgentTalk:
    """Crear una vista con petición de servidor para las pruebas de reanudación."""
# FILL IN: Dar a la vista un usuario y tenant coherentes con la interacción y una decisión por agente. Conservar los casos anónimos y cruzados [AC 5]
```

**Why** — Un identificador de usuario sin evidencia de sesión no acredita permiso para reanudar.

### FILL IN checklist

- [ ] `navigator_access.py` — Autorizar acciones y filtrar los catálogos HTTP (AC 4).
- [ ] `bots.py` — Aplicar la lista permitida al catálogo de agentes y herramientas (AC 4).
- [ ] `test_chatbothandler_pbac.py` — Actualizar expectativas de acceso de agentes (AC 4).
- [ ] `test_toollist_pbac.py` — Cubrir fallos y conjunto permitido vacío (AC 4).
- [ ] `test_agent_tool_manager_scope.py` — Preparar identidad y permiso del gestor de sesión (AC 5).
- [ ] `test_agenttalk_sse_stream.py` — Vincular la autorización de servidor en la fixture SSE (AC 5).
- [ ] `test_agenttalk_resume_unit.py` — Proveer petición autorizada para reanudación HITL (AC 5).

## Acceptance Criteria

- [ ] AC 4 — agent:list y tool:list respetan 401, 403 y 503. Una lista permitida vacía no se repuebla y los elementos del host siguen excluidos.
- [ ] AC 5 — Las tres suites de AgentTalk conservan sus aserciones positivas con contexto de servidor, pertenencia y permiso concretos. Los casos negativos no reciben esa autorización por defecto.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest tests/handlers/test_chatbothandler_pbac.py tests/handlers/test_toollist_pbac.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py -q`

## Test Specification

Aislar los dobles por petición. Conservar la cobertura de herramientas privadas, SSE, destinatario, TTL y consumo único. Las pruebas de extremo a extremo de contexto ausente y PDP caído corresponden a TASK-6837.

En ChatbotHandler y ToolList conserva únicamente entradas expresamente permitidas. Sustituye las expectativas de apertura por 503 ante PDP ausente, contexto incompleto, excepción o respuesta mal formada. Conserva la distinción entre denegación individual, lista vacía y error global.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6830
- Feature: navigator-auth-1
- Implementation SHA: 25c64ed69b3875eb36a872667720a49867696fa9
- Closed at (UTC): 2026-12-29T18:46:35+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 3 (1 empty on a stale reference; 2 native sonnet, adopted after a contract refresh) · Duration: 175s · Tokens: n/a. Known follow-up: 24 tests outside the task list rely on open access; artifacts/logs/FEAT-1089/TASK-6830-fallout.log |
