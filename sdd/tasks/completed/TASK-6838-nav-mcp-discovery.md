# TASK-6838: Publicar PRM y completar retos de ambos montajes

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6830
**Assigned-to**: unassigned

## Context

El montaje registra transporte sin el GET anunciado por el reto. El registro OAuth completo también expone un emisor local. Ver §3 M5: Descubrimiento MCP y §5 AC 6.

## Scope

**Ladder**: R7 · reuses PRM — verified: `packages/ai-parrot-server/src/parrot/mcp/oauth_server.py:648`. Does NOT Exist `register_mount_metadata` (query: `rg 'def register_mount_metadata' packages`) · est. 50 LOC

M5: Descubrimiento MCP · Registro selectivo, reto e introspección por petición · AC 6, AC 7. La estimación corresponde al módulo completo.

- Separa register_mount_metadata del conjunto de rutas OAuth. Registra exactamente una lectura pública PRM por agente y agregado en BEARER y OAUTH2_EXTERNAL. Construye la URI HTTPS por ruta desde la configuración, conservando el prefijo del proxy una vez. Rechaza colisiones y URI ambigua, sin confiar en Host.
- Cada 401 apunta a GET 200 con resource, authorization_servers y scopes correctos. No quedan rutas locales de registro, autorización o canje ni exclusiones de transporte.
- Desactivar la lectura y escritura de caché positiva del validador OAUTH2_EXTERNAL en agente y agregado antes de registrar rutas. Conservar la conducta autónoma y la plantilla compartida.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py` | MODIFY | Publicar PRM y completar retos de ambos montajes |
| `packages/ai-parrot-server/src/parrot/mcp/oauth_server.py` | MODIFY | Separar PRM y controlar la caché del validador por instancia |
| `packages/ai-parrot-server/src/parrot/mcp/transports/base.py` | MODIFY | Publicar PRM y completar retos de ambos montajes |
| `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py` | MODIFY | Publicar PRM y completar retos de ambos montajes |
| `packages/ai-parrot-server/tests/mcp/test_prm_metadata.py` | MODIFY | Seguir el reto en una aplicación real |
| `packages/ai-parrot-server/tests/mcp/test_agent_mount.py` | MODIFY | Comprobar prefijos, agregado y colisiones |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from aiohttp import web  # packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:47
from parrot.mcp.config import AgentMCPMountConfig, MCPServerConfig  # packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:51
from parrot.mcp.config import AuthMethod, MCPServerConfig  # packages/ai-parrot-server/tests/mcp/test_prm_metadata.py:8
from parrot.mcp.agent_mount import AgentMCPMount  # packages/ai-parrot-server/tests/mcp/test_agent_mount.py:5
import pytest  # packages/ai-parrot/tests/auth/test_pbac_setup.py:12
from collections.abc import Awaitable, Callable  # packages/ai-parrot-server/src/parrot/handlers/caller_context.py:6
```

### Existing Signatures to Use

- `AgentMCPMount.setup` · `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:344` — `def setup(self, app: web.Application) -> web.Application:`
- `AgentMCPMount._build_server_config` · `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:320` — `def _build_server_config(self, name: str, path: str) -> MCPServerConfig:`
- `OAuthRoutesMixin._handle_protected_resource_metadata` · `packages/ai-parrot-server/src/parrot/mcp/oauth_server.py:648` — `async def _handle_protected_resource_metadata(self, request: web.Request) -> web.Response:`
- `OAuthRoutesMixin._add_oauth_routes` · `packages/ai-parrot-server/src/parrot/mcp/oauth_server.py:624` — `def _add_oauth_routes(self, router: web.UrlDispatcher):`
- `OAuthRoutesMixin._oauth_paths` · `packages/ai-parrot-server/src/parrot/mcp/oauth_server.py:611` — `def _oauth_paths(self) -> Dict[str, str]:`
- `RemoteMCPServerBase._resource_metadata_url` · `packages/ai-parrot-server/src/parrot/mcp/transports/base.py:282` — `def _resource_metadata_url(self, request: web.Request) -> str:`
- `RemoteMCPServerBase._unauthorized_response` · `packages/ai-parrot-server/src/parrot/mcp/transports/base.py:304` — `def _unauthorized_response( self, message: str, www_authenticate: str = 'Bearer realm="mcp"', *, request: "web.Request | None" = None, ) -> web.Response:`
- `_make_app` · `packages/ai-parrot-server/tests/mcp/test_prm_metadata.py:17` — `def _make_app(*, resource_server_url=None, issuer_url="https://auth.example.com", scopes=None):`
- `TestPRM.test_401_carries_resource_metadata` · `packages/ai-parrot-server/tests/mcp/test_prm_metadata.py:79` — `async def test_401_carries_resource_metadata(self, client):`
- `TestAgentMCPMount.test_creates_per_agent_endpoint` · `packages/ai-parrot-server/tests/mcp/test_agent_mount.py:125` — `def test_creates_per_agent_endpoint(self, app, bot_manager, cfg):`
- `TestAgentMCPMount.test_aggregate_prefix` · `packages/ai-parrot-server/tests/mcp/test_agent_mount.py:136` — `def test_aggregate_prefix(self, app, bot_manager, cfg_agg):`
- `AgentMCPMountConfig` · `packages/ai-parrot-server/src/parrot/mcp/config.py:19` — `class AgentMCPMountConfig(BaseModel):`
- `MCPServerConfig` · `packages/ai-parrot-server/src/parrot/mcp/config.py:131` — `class MCPServerConfig:`
- `ExternalOAuthValidator.get_token_info` · `packages/ai-parrot-server/src/parrot/mcp/oauth_server.py:310` — `async def get_token_info(self, token: str) -> Dict[str, Any]:`
- `ExternalOAuthValidator.__init__` · `packages/ai-parrot-server/src/parrot/mcp/oauth_server.py:255` — `def __init__(self, introspection_endpoint: str, client_id: str, client_secret: str, resource_server_url: Optional[str] = None, http_timeout: float = 15.0)`

### Does NOT Exist

- _register_routes no monta PRM. _add_oauth_routes registra también endpoints de emisor.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/mcp/agent_mount.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/mcp/oauth_server.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/mcp/transports/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/handlers/navigator_access.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/mcp/test_prm_metadata.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/mcp/test_agent_mount.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/mcp/oauth_server.py#ExternalOAuthValidator.__init__",
    "sym:packages/ai-parrot-server/src/parrot/mcp/oauth_server.py#ExternalOAuthValidator.get_token_info",
    "sym:packages/ai-parrot-server/src/parrot/mcp/agent_mount.py#AgentMCPMount.setup",
    "sym:packages/ai-parrot-server/src/parrot/mcp/agent_mount.py#AgentMCPMount._build_server_config",
    "sym:packages/ai-parrot-server/src/parrot/mcp/oauth_server.py#OAuthRoutesMixin._handle_protected_resource_metadata",
    "sym:packages/ai-parrot-server/src/parrot/mcp/oauth_server.py#OAuthRoutesMixin._add_oauth_routes",
    "sym:packages/ai-parrot-server/src/parrot/mcp/oauth_server.py#OAuthRoutesMixin._oauth_paths",
    "sym:packages/ai-parrot-server/src/parrot/mcp/transports/base.py#RemoteMCPServerBase._resource_metadata_url",
    "sym:packages/ai-parrot-server/src/parrot/mcp/transports/base.py#RemoteMCPServerBase._unauthorized_response",
    "sym:packages/ai-parrot-server/tests/mcp/test_prm_metadata.py#_make_app",
    "sym:packages/ai-parrot-server/tests/mcp/test_prm_metadata.py#TestPRM.test_401_carries_resource_metadata",
    "sym:packages/ai-parrot-server/tests/mcp/test_agent_mount.py#TestAgentMCPMount.test_creates_per_agent_endpoint",
    "sym:packages/ai-parrot-server/tests/mcp/test_agent_mount.py#TestAgentMCPMount.test_aggregate_prefix",
    "sym:packages/ai-parrot-server/src/parrot/mcp/config.py#AgentMCPMountConfig",
    "sym:packages/ai-parrot-server/src/parrot/mcp/config.py#MCPServerConfig"
  ]
}
```

## Implementation Notes

TASK-6830 aporta escritor previo de navigator_access.py con el filtro exterior.

Fija GET {ruta}/.well-known/oauth-protected-resource. En Navigator la URL pública base acaba en /mcp. Sustituye ese sufijo por la ruta concreta, separa emisor de descubrimiento y emisor JWT y no publiques authorize, register ni token. Conserva el proveedor externo.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Separa register_mount_metadata del conjunto de rutas OAuth. Registra exactamente una lectura pública PRM por agente y agregado en BEARER y OAUTH2_EXTERNAL. Construye la URI HTTPS por ruta desde la configuración, conservando el prefijo del proxy una vez. Rechaza colisiones y URI ambigua, sin confiar en Host. Motivo — El montaje registra transporte sin el GET anunciado por el reto. El registro OAuth completo también expone un emisor local.
2. En el filtro exterior añade el enlace del recurso a los 401 devueltos o lanzados por Navigator, sin perder errores ni demás retos. Prueba el montaje real sin registro manual y sigue el enlace exacto. Conserva el recurso declarado del proveedor externo. Es la comprobación de AC 6.
3. Inicializa una opción privada de caché por validador. En AgentMCPMount.setup desactívala en ambos servidores externos antes de registrar rutas. Con reloj fijo, comprobar dos consultas al proveedor por dos validaciones y la conducta autónoma previa.
4. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `def setup(self, app: web.Application) -> web.Application:` (verified: packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:344)
def setup(self, app: web.Application) -> web.Application:
    """Registrar cada PRM una vez. Rechazar colisiones y configuración insegura."""
# FILL IN: Separa register_mount_metadata del conjunto de rutas OAuth [AC 6]
# FILL IN: Desactivar la caché en external_oauth de cada servidor externo antes de exponerlo [AC 7]
```

**Why** — El montaje registra transporte sin el GET anunciado por el reto. El registro OAuth completo también expone un emisor local.

### `packages/ai-parrot-server/src/parrot/mcp/oauth_server.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def _handle_protected_resource_metadata(self, request: web.Request) -> web.Response:` (verified: packages/ai-parrot-server/src/parrot/mcp/oauth_server.py:648)
def register_mount_metadata(self, router: web.UrlDispatcher) -> None:
    """Registrar solo la lectura pública de los metadatos de este recurso."""

async def _handle_protected_resource_metadata(self, request: web.Request) -> web.Response:
    """Publicar recurso, servidor de autorización y scopes de la configuración comprobada."""
# FILL IN: Separar PRM de las rutas del emisor [AC 6]

# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def get_token_info(self, token: str) -> Dict[str, Any]:` (verified: packages/ai-parrot-server/src/parrot/mcp/oauth_server.py:310)
# FILL IN: Inicializar la opción privada en __init__ y condicionar tanto la lectura como la escritura en get_token_info [AC 7]
```

**Why** — El montaje registra transporte sin el GET anunciado por el reto. El registro OAuth completo también expone un emisor local.

### `packages/ai-parrot-server/src/parrot/mcp/transports/base.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `def _resource_metadata_url(self, request: web.Request) -> str:` (verified: packages/ai-parrot-server/src/parrot/mcp/transports/base.py:282)
def _resource_metadata_url(self, request: web.Request) -> str:
    """Apuntar a la ruta pública efectiva sin confiar en cabeceras de origen."""
# FILL IN: Enlazar la ruta PRM registrada para el montaje [AC 6]
```

**Why** — El montaje registra transporte sin el GET anunciado por el reto. El registro OAuth completo también expone un emisor local.

### `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py` (MODIFY)

```python
# UPDATE — `async def guard_navigator_credentials(` en packages/ai-parrot-server/src/parrot/handlers/navigator_access.py (alta de TASK-6827)
# occurrences: 1 prevista al integrar la dependencia. Verificar con grep -Fxc antes de editar.
# El archivo no existe en la base. Si cambia la firma, reconciliar con la tarea creadora.
async def guard_navigator_credentials(
    request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]
) -> web.StreamResponse:
    """Rechazar transporte ambiguo antes de AuthHandler. Nunca crear sesión ni interpretar JWT."""
# FILL IN: Separa register_mount_metadata del conjunto de rutas OAuth [AC 6]
# FILL IN: Desactivar la caché en external_oauth de cada servidor externo antes de exponerlo [AC 7]
```

**Why** — El montaje registra transporte sin el GET anunciado por el reto. El registro OAuth completo también expone un emisor local.

### `packages/ai-parrot-server/tests/mcp/test_prm_metadata.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `class TestPRM:` (verified: packages/ai-parrot-server/tests/mcp/test_prm_metadata.py:56)
async def test_mount_metadata_registration(self) -> None:
    """Seguir el reto sin registrar manualmente las rutas OAuth."""
# FILL IN: Seguir el reto en una aplicación real [AC 6]
```

**Why** — Cada 401 apunta a GET 200 con resource, authorization_servers y scopes correctos. No quedan rutas locales de registro, autorización o canje ni exclusiones de transporte.

### `packages/ai-parrot-server/tests/mcp/test_agent_mount.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `class TestAgentMCPMount:` (verified: packages/ai-parrot-server/tests/mcp/test_agent_mount.py:124)
def test_prm_route_collision(self) -> None:
    """Impedir la segunda ruta pública con la misma URI."""
# FILL IN: Comprobar prefijos, agregado y colisiones [AC 6]
# FILL IN: Verificar aislamiento de la caché en ambos montajes frente al validador autónomo [AC 7]
```

**Why** — Cada 401 apunta a GET 200 con resource, authorization_servers y scopes correctos. No quedan rutas locales de registro, autorización o canje ni exclusiones de transporte.

### FILL IN checklist

- [ ] `agent_mount.py` — Cablear las dos formas del montaje (AC 6).
- [ ] `oauth_server.py` — Separar PRM y condicionar lectura y escritura de caché por instancia (AC 6, AC 7).
- [ ] `base.py` — Adaptar el transporte remoto (AC 6).
- [ ] `navigator_access.py` — Publicar PRM y completar retos de ambos montajes (AC 6).
- [ ] `test_prm_metadata.py` — Seguir el reto en una aplicación real (AC 6).
- [ ] `test_agent_mount.py` — Comprobar prefijos, agregado y colisiones (AC 6).

## Acceptance Criteria

- [ ] AC 6 — Cada 401 apunta a GET 200 con resource, authorization_servers y scopes correctos. No quedan rutas locales de registro, autorización o canje ni exclusiones de transporte.
- [ ] AC 7 — Ningún montaje externo reutiliza ni guarda respuestas activas o tokens en la caché. El servidor autónomo conserva su política incluso si comparte plantilla con el montaje.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/mcp/test_prm_metadata.py packages/ai-parrot-server/tests/mcp/test_agent_mount.py -q`
- `pytest packages/ai-parrot-server/tests/mcp/test_agent_mount_config.py -q`

## Test Specification

Ejercita el validador real de cada montaje con proveedor local y reloj fijo. Comprueba peticiones sucesivas y ausencia de entradas nuevas en la caché. No simules get_token_info ni vacíes la caché entre llamadas. TASK-6842 comprueba la revocación en transporte real.

En el filtro exterior añade el enlace del recurso a los 401 devueltos o lanzados por Navigator, sin perder errores ni demás retos. Prueba el montaje real sin registro manual y sigue el enlace exacto. Conserva el recurso declarado del proveedor externo.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6838
- Feature: navigator-auth-1
- Implementation SHA: ee2ac654db959b996e69089e0a2631b398d129a8
- Closed at (UTC): 2026-12-29T19:18:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 537s · Tokens: n/a |
