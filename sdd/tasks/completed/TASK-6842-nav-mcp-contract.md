# TASK-6842: Probar la delegación MCP y el aislamiento entre clientes

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6837, TASK-6840, TASK-6841
**Assigned-to**: unassigned

## Context

Los tests de principal por separado no prueban la cadena completa del montaje con middleware. Ver §3 M6: Delegación MCP y §5 AC 7.

## Scope

**Ladder**: R7 · reuses `PBACGuard` — verified: `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:459`. Does NOT Exist `require_mount_grant` (query: `rg 'def require_mount_grant' packages`) · est. 85 LOC

M6: Delegación MCP · Adaptación de principal y permisos · AC 6, AC 7. La estimación corresponde al módulo completo.

- Monta AgentMCPMount y AuthHandler en el arnés de M3. Usa dos clientes públicos sintéticos, dos tenants y un sujeto compartido. Sigue el reto y verifica resource, audiencia, exclusión de claves y scopes por operación en agente y agregado.
- Ambos caminos rechazan con el mismo criterio y cero invocaciones. No se monta emisor secundario. El ensayo 3LO real se documenta como condición operativa separada.
- Probar la revocación inmediata de OAUTH2_EXTERNAL en agente y agregado con proveedor aiohttp local y el validador real de TASK-6838.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py` | MODIFY | Probar la delegación MCP y el aislamiento entre clientes |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from typing import Any  # biblioteca estándar
from parrot.mcp.agent_mount import AgentMCPMount  # packages/ai-parrot-server/tests/mcp/test_agent_mount.py:5
from parrot.mcp.config import AgentMCPMountConfig, MCPServerConfig  # packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:51
from parrot.mcp.config import AuthMethod, MCPServerConfig  # packages/ai-parrot-server/tests/mcp/test_prm_metadata.py:8
import pytest  # packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py:46
from aiohttp import web  # packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py:47
from navigator_auth import AuthHandler  # app.py:6
```

### Existing Signatures to Use

- `AgentMCPMount.setup` · `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:344` — `def setup(self, app: web.Application) -> web.Application:`
- `PBACGuard.tools_call` · `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:535` — `async def tools_call(self, params: dict[str, Any], pctx: PermissionContext) -> dict[str, Any]:`
- `StreamableHttpMCPServer._principal` · `packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py:325` — `def _principal(self, request: web.Request) -> Any:`

### Does NOT Exist

- El servidor local de pruebas no acredita consentimiento real ni una migración de producción.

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
    "sym:packages/ai-parrot-server/src/parrot/mcp/agent_mount.py#AgentMCPMount.setup",
    "sym:packages/ai-parrot-server/src/parrot/mcp/principal_guard.py#PBACGuard.tools_call",
    "sym:packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py#StreamableHttpMCPServer._principal"
  ]
}
```

## Implementation Notes

TASK-6837 aporta arnés HTTP en test_navigator_auth_1.py. TASK-6840 aporta require_mount_grant en las dos rutas. TASK-6841 aporta vinculación de Mcp-Session-Id.

Configura dobles de emisión sin claves reales. Cambia la decisión en la siguiente llamada y mide el contador incluso al ejecutar sin listado. Registra que la prueba de consentimiento con servidor externo permanece fuera de CI.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Monta AgentMCPMount y AuthHandler en el arnés de M3. Usa dos clientes públicos sintéticos, dos tenants y un sujeto compartido. Sigue el reto y verifica resource, audiencia, exclusión de claves y scopes por operación en agente y agregado. Motivo — Los tests de principal por separado no prueban la cadena completa del montaje con middleware.
2. Repite listado, lectura, ejecución y reutilización de sesión con audiencia errónea, jti revocado, fallo del almacén, cliente cambiado, cancelación y roles inventados. Prueba rotación y revocación en la siguiente petición sin esperar TTL. Es la comprobación de AC 7.
3. Añade test_external_mount_rechecks_revocation con la matriz de §4. Mide desde el final de initialize para excluir el tráfico de creación de sesión.
4. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py` (MODIFY)

```python
# AFTER — `async def test_request_identity_requires_membership(` (firma multilínea con fixtures) en packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py (alta de TASK-6826)
# occurrences: 1 prevista al integrar la dependencia. Verificar con grep -Fxc antes de editar.
# El archivo no existe en la base. Si cambia la firma, reconciliar con la tarea creadora.
async def test_delegated_mount_session_isolation() -> None:
    """Probar reto, catálogo, ejecución y rechazo cruzado en ambas rutas."""
# FILL IN: Cubrir audiencia, scopes y vinculación de la sesión Navigator [AC 7]

async def test_external_mount_rechecks_revocation(aiohttp_client: Any) -> None:
    """Medir dos introspecciones y una sola ejecución en cada montaje externo."""
# FILL IN: Usar el proveedor local activo y después inactivo con la misma sesión [AC 7]
```

**Why** — Ambos caminos rechazan con el mismo criterio y cero invocaciones. No se monta emisor secundario. El ensayo 3LO real se documenta como condición operativa separada.

### FILL IN checklist

- [ ] `test_navigator_auth_1.py` — Probar la delegación MCP y el aislamiento entre clientes (AC 7).

## Acceptance Criteria

- [ ] AC 7 — Ambos caminos rechazan con el mismo criterio y cero invocaciones. No se monta emisor secundario. El ensayo 3LO real se documenta como condición operativa separada.
- [ ] AC 7 — Por montaje externo, dos tools/call con igual token y sesión producen dos introspecciones y una única ejecución. Tras revocación, 401 con PRM. Si el proveedor falla, cero efectos nuevos.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py packages/ai-parrot-server/tests/mcp/test_pbac_guard.py -q`

## Test Specification

Parametriza ruta directa y agregada. Tras initialize toma los contadores de referencia. Mantén reloj, token y Mcp-Session-Id constantes. Responde activo con usuario, permisos, audiencia válida y expiración futura, después inactivo. Repite con error del proveedor en la segunda consulta. No sustituyas validate_token ni get_token_info. Verifica que el reto apunta al PRM del montaje.

Repite listado, lectura, ejecución y reutilización de sesión con audiencia errónea, jti revocado, fallo del almacén, cliente cambiado, cancelación y roles inventados. Prueba rotación y revocación en la siguiente petición sin esperar TTL.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6842
- Feature: navigator-auth-1
- Implementation SHA: f87e54bf15082feeb435baf576b037f5f987cde5
- Closed at (UTC): 2026-12-30T14:29:38+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| review | Manual implementation review. Independent review outstanding. |
| scope | Reviewed both direct and aggregate mount cases. Revocation and provider outage after a successful call cause the second introspection and no further execution. Navigator tests simulate identity and storage, check audience, scopes, client and tenant changes, and exercise rotation and revocation. Live client grants and 3LO remain separate release gates under issue:5a354ef8d09f. |
| tested_head | a0ae070ab25ac2f19dddaa5152e2ef686ecf0a3f |
| tests | 1080 feature and regression tests, 41 observer tests, 6 UI tests passed. Ruff and techwiki passed. |
