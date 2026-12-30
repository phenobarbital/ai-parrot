---
jira: NAV-11039
type: feature
base_branch: dev
feature_id: FEAT-1089
projects: [ai-parrot, ai-parrot-server, parrot-formdesigner, ai-parrot-integrations]
tags: [navigator-auth, oauth2, mcp, pbac, multi-tenant, websocket]
docs:
  policy: required
  pages: [wiki/security/auth/navigator-auth-1.md]
---

# Feature Specification: Adecuación de AI-Parrot a navigator-auth 1.0

**Feature ID**: FEAT-1089
**Date**: 2026-12-27
**Author**: Jesus Lara
**Status**: approved
**Target version**: AI-Parrot con `navigator-auth>=1.1.1,<2`

## 1. Motivation & Business Requirements

### Problem Statement

El informe local `artifacts/navigator_auth_1.md` (27 de diciembre, `388a90444e`) probó
navigator-auth 1.0.0 y navigator-session 1.2.1, mientras el lock instala 0.29.8 y 1.1.1.
Las 167 pruebas históricas no acreditan una instalación limpia, una migración ni el
consentimiento real de un cliente público. Un cliente MCP sin credenciales recibió un
401 cuyo enlace de descubrimiento devolvió 404. La introspección con una identidad
fija tampoco permite validar clientes públicos independientes en Navigator 1.0.

En los handlers hay errores de evaluación que permiten continuar. Al mismo tiempo,
un scope OAuth puede convertirse en rol interno y un tenant por defecto puede ocultar
una pertenencia ambigua. La actualización debe preservar la separación de usuarios,
organizaciones y credenciales aun cuando falle una dependencia.

### Goals

1. Reproducir la combinación soportada en un entorno limpio y conservar passkeys y PBAC.
2. Exigir identidad, pertenencia, autorización por operación y PBAC en las rutas protegidas. Impedir efectos tras una denegación.
3. Servir metadatos MCP verificables y admitir delegación de usuario con consentimiento, PKCE y revocación en ambos montajes.
4. Alinear perfiles CLI/UI, autenticación WS y autorización saliente sin compartir credenciales entre superficies.
5. Entregar un procedimiento de corte reversible con evidencias separadas de las pruebas locales.

### Non-Goals (explicitly out of scope)

- Ejecutar el corte, modificar archivos ignorados, migrar la base, emitir secretos o cambiar navigator-auth desde este repositorio.
- Deferred: altas de permisos administrativos y rutas técnicas reales sin autorización expresa. La lista inicial está vacía.
- Deferred: unificar los protocolos de A2A, MS Agent SDK, MCP autónomo y el Bearer de servicio de LiveAvatar. Se auditan los límites.
- Deferred: un segundo emisor OAuth o una API nueva de introspección entre clientes. La integración usa el contexto validado por Navigator.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:cc7b46536c119a871974ce2801c33670374b8d22236ec47cef4e4ac23f163740 evaluation_digest=sha256:7308d7e525b5b7b45d45f1ff85a2f0ca67d353e46eb36a8c676bee98756086d0 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Navigator autentica, emite tokens y decide políticas. AI-Parrot identifica la operación,
resuelve el tenant y aplica el resultado antes de crear una sesión de agente, abrir
un stream o ejecutar una herramienta. Conservar `bot.session()` y sus comprobaciones.
La protección se define por la ruta y la operación, nunca por la presencia accidental del PDP.

### Component Diagram

```text
Cliente → filtro de transporte → AuthHandler → identidad y tenant de servidor
                                             ↓
                                scope aplicable + PDP del agente
                                             ↓
                          catálogo filtrado → nueva decisión al invocar
                                             ↓
                             herramienta → autorización propia del proveedor
Cliente MCP ← 401 con resource_metadata → GET público → emisor Navigator
```

### Integration Points

| Superficie | Admisión | Comprobación adicional |
|---|---|---|
| Agentes, chat, streaming y catálogos HTTP | Sesión Navigator vigente, incluido Bearer propio con usuario, o 3LO de usuario | Tenant inequívoco, acción y recurso concretos. Aplicar también a reanudaciones y turnos WS. |
| Administración propia | Sesión propia, `first_party_only()` en operaciones que se reserven al titular | Mantener el control de propietario y las políticas de administración vigentes. |
| Ruta técnica optativa | Par exacto de recurso aiohttp y verbo registrado, `X-API-KEY` única y opt-in de Navigator | Backend activo, clave vigente, solo esa petición, sin cookie nueva ni identidad humana. |
| MCP de agentes con Navigator | `AuthMethod.BEARER`, token 3LO validado por el middleware | Audiencia exacta del recurso, permisos por agente y herramienta, misma decisión en el agregado. |
| MCP de agentes con `OAUTH2_EXTERNAL` | Introspección del proveedor en cada petición protegida, incluso con sesión abierta | Exigir usuario y audiencia del proveedor. Sin caché positiva ni sustitución automática de BEARER. |
| A2A, MS Agent SDK, MCP autónomo y LiveAvatar | Mantienen su propio protocolo | Inventariar exclusiones y comprobar que su credencial no da acceso a un agente protegido. |

**Transporte y errores.** Antes de Navigator, en la superficie gestionada por AI-Parrot,
rechazar con 400 claves en URL (`apikey`, `api_key` y variantes de mayúsculas, incluso vacías,
duplicadas o codificadas), cabeceras de autenticación repetidas y clave combinada con
Authorization o cookie de sesión. El filtro solo descarta formatos o canales prohibidos.
No autentica. Una clave en ruta humana da 403 con o sin APIKeyAuth. Si Navigator identifica
una clave por otro canal, rechazarla también tras autenticación. No interceptar los protocolos
independientes. Desde navigator-auth 1.1.1 una ruta marcada con `allow_basic_apikeys` o
`AllowBasicAPIKeysMixin` acepta una clave como contraseña de `Authorization: Basic`, y
`allow_entra_bearer` admite tokens Entra de recurso. AI-Parrot no activa esos marcadores en
ninguna ruta propia. En una ruta sin marcar, Basic conserva su comportamiento de login y el
filtro no debe romperlo. Basic combinado con `X-API-KEY` se rechaza con 400. Con cookie y Bearer propio exigir la identidad del Bearer validado, sin
recuperarse de un Bearer inválido usando la cookie.

| Condición | Resultado observable |
|---|---|
| Credencial ausente, inválida, caducada, revocada, de máquina en ruta humana o audiencia incorrecta | 401. En MCP incluir `WWW-Authenticate: Bearer` con enlace PRM incluso si Navigator corta antes del handler. |
| Tenant ambiguo o ajeno, scope insuficiente, denegación explícita | 403, conservar `insufficient_scope` cuando corresponda. En listado ocultar cada elemento denegado. |
| Falta PDP, contexto de evaluación inutilizable, respuesta mal formada o error de infraestructura propio | 503 antes de transmitir, sin catálogo parcial. Respetar errores de autenticación que Navigator ya haya emitido. |
| Denegación dentro de JSON-RPC ya autenticado | Omitir la herramienta en `tools/list` y devolver `isError: true` en `tools/call`, sin invocación. Un error de evaluación no devuelve un catálogo sin filtrar. |
| Fallo tras iniciar un stream o WS | Finalizar el turno con el error del protocolo, cerrar el acceso y liberar el contexto. Ninguna ejecución posterior. |

**Scopes propuestos para validar con el registro del entorno.** Mantener `default` como
mínimo de rutas sin declaración cuando así lo exige Navigator. Para delegación exigir
además `read` en listados y `write` al conversar, reanudar, transmitir o ejecutar.
En MCP, `tools/list` requiere `read` y solo anuncia herramientas para las que se cumple
también el requisito de ejecución (`write` y PBAC). `tools/call` vuelve a exigir `write` y
PBAC aunque no haya habido listado. `initialize` y transporte requieren el mínimo
del recurso. Una sesión propia sin scopes pasa por los demás controles. Un token
OAuth sin scopes nunca se reclasifica como sesión propia. No asignar scopes a roles.

**Delegación.** En el [flujo MCP HTTP](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization)
usar una URI HTTPS canónica por endpoint, derivada del origen público configurado
y la ruta efectiva del montaje. En el perfil Navigator configurar `resource_server_url`
como URL pública del agregado `/mcp`, conservar el prefijo del proxy una sola vez
y sustituir el sufijo por la ruta efectiva de cada agente. Rechazar configuración
ambigua, fragmentos o consultas. La URI que figura en PRM debe coincidir con
`resource` en autorización y canje y con la audiencia del token. La audiencia del
agregado no sirve en la ruta directa. Para HTTP de agentes usar el identificador de
recurso del servicio configurado por el host (`PARROT_AUTH_RESOURCE_URL`, NavConfig,
obligatorio para activar ese perfil). No deducirlo de Host ni de datos del cliente.

Registrar cada cliente público con URI de retorno exacta y permisos mínimos.
El cliente vincula `state` de un solo uso, PKCE S256 y el recurso al intento.
Navigator gestiona autenticación, consentimiento y canje. Aplicar las recomendaciones de
[RFC 9700](https://www.rfc-editor.org/rfc/rfc9700.html). Verificar firma, emisor JWT
configurado, vigencia, usuario, `client_id`, `jti`, generación, revocación y
`aud` con marcador `user` y recurso exacto. Rechazar `app` y el marcador aislado.
Comprobar el emisor de descubrimiento y el emisor JWT según sus contratos separados.
Sin soporte de revocación operativo no activar delegación. Ninguna caché de introspección
o sesión MCP sustituye la validación por petición.

### Data Models

Reutilizar `RequestScope` y `PermissionContext`. La identidad normalizada contiene
`user_id`, `tenant_id`, roles internos de la sesión, canal y, en `extra`, tipo de
credencial, scopes concedidos inmutables y cliente OAuth cuando proceda. No copiar
el JWT ni secretos. La marca de autenticación, el usuario y el contexto Bearer
deben proceder de la misma petición validada. Comparar su sujeto con el de la sesión.
En un entorno compartido, exigir resolución explícita y pertenencia vigente. Ni el
primer programa ni `user_id`, `client_id`, un prefijo JWT, cuerpo o query eligen tenant.
`default_tenant_id` solo declara un montaje mono-tenant, incompatible con modo compartido
y con cualquier pertenencia contradictoria. Si el tenant no está autorizado, denegar.

### New Public Interfaces

Solo cambia el contrato HTTP documentado, el parámetro de configuración descrito
arriba y el cableado de validación indicado en §3. Sin tablas propias ni SDK nuevo.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Dependencias | R2 | Restricciones existentes — verified: `pyproject.toml:199` | AC 1 | Ajustar manifiestos, regenerar lock y verificar resolución | ~5 |
| M2: PDP | R5 | `PDP(evaluator=...)` — `packages/ai-parrot/pyproject.toml:116` | AC 2 | Inyección por constructor | ~2 |
| M3: Identidad | R7 | `permission_context_for` — verified: `packages/ai-parrot-server/src/parrot/handlers/caller_context.py:29`. Does NOT Exist `guard_navigator_credentials` (query: `rg 'def guard_navigator_credentials' packages`) | AC 3, AC 4, AC 10 | Filtro de transporte, identidad por petición y guía | ~115 |
| M4: Autorización HTTP | R7 | `ToolManager` — verified: `packages/ai-parrot/src/parrot/tools/manager.py:2042`. Does NOT Exist `protected_dispatch` (query: `rg 'def protected_dispatch' packages`) | AC 4, AC 5 | Vincular decisión a turno e invocación | ~110 |
| M5: Descubrimiento MCP | R7 | PRM — verified: `packages/ai-parrot-server/src/parrot/mcp/oauth_server.py:648`. Does NOT Exist `register_mount_metadata` (query: `rg 'def register_mount_metadata' packages`) | AC 6, AC 7 | Registro selectivo, reto e introspección por petición | ~50 |
| M6: Delegación MCP | R7 | `PBACGuard` — verified: `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:459`. Does NOT Exist `require_mount_grant` (query: `rg 'def require_mount_grant' packages`) | AC 6, AC 7 | Adaptación de principal y permisos | ~85 |
| M7: WebSockets | R7 | `TokenValidator` — verified: `packages/ai-parrot/src/parrot/core/ws_auth.py:77`. Does NOT Exist `validate_navigator_token` (query: `rg 'def validate_navigator_token' packages`) | AC 8 | Validar mediante IdP de la aplicación | ~65 |
| M8: Dispositivo | R2 | Opciones CLI y perfiles — verified: `packages/ai-parrot/src/parrot/cli/login.py:422` | AC 9 | Valores predeterminados y ayuda | ~5 |
| M9: OAuth saliente | R6 | `_exchange_code` — verified: `packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py:190` | AC 9 | Propagar un parámetro del descriptor | ~5 |

Totals: 9 modules — reuse 2 · stdlib/platform 0 · dependency 1 · single change 1 · new 5 · deferred 3 · est. new LOC 442

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | Cuatro manifiestos, un lock, §7 | — |
| M2 | yes | Constructor y resultado sin cambiar ABI | — |
| M3 | no | 400/401/403/503 según §2 | Revisar orden de middleware, exclusiones y pertenencia |
| M4 | no | Contexto aislado y denegación antes del despacho | Verificar todas las ramas de streaming y reanudación |
| M5 | no | Registrar solo GET de PRM y comprobar el enlace del 401 | Aislar el comportamiento del validador externo en ambos montajes |
| M6 | no | Adaptador en BEARER, PBAC canónico | Revisar el ciclo de vida de sesiones y tareas MCP |
| M7 | no | Mismo IdP en handshake y primer mensaje | Revisar compatibilidad de validadores inyectados |
| M8 | yes | Aplicar los valores de §3 y respetar opciones explícitas | — |
| M9 | yes | Solo `resource` desde parámetros confiables, sin alterar otros proveedores | — |

Los identificadores de módulo de §6 delimitan los archivos de cada entrega. Las firmas
sin ancla son nuevas. Las firmas existentes se conservan salvo la anotación de retorno
de la comprobación de AgentTalk y los parámetros de petición de WS indicados.

### Module 1: Versiones reproducibles

- **Path**: `pyproject.toml`,
  `packages/ai-parrot/pyproject.toml`,
  `packages/ai-parrot-server/pyproject.toml`,
  `packages/parrot-formdesigner/pyproject.toml`,
  `uv.lock`,
  `packages/ai-parrot-server/tests/unit/test_navigator_auth_lock.py`
- **Depends on**: Ninguno.

**Interface Skeleton** (contrato declarativo, sin API Python)

- `navigator-auth>=1.1.1,<2` en raíz, core y FormDesigner. Conservar `[passkey]` en servidor.
  El piso excluye 1.0.x por la inyección SQL previa a la autenticación que corrige 1.1.0.
- `navigator-session>=1.2.0` en raíz y core. Mantener extras y marcadores de navigator-api y verificar 4.0.1.
- Regenerar `uv.lock` con uv. Revisar cambios transitivos y comentarios obsoletos. No apuntar a checkouts locales.
- Probar los cuatro manifiestos y el lock con `tomllib` y `packaging` ya declarado por el servidor. Verificar los límites, el extra passkey y las versiones resueltas sin consultar la instalación activa.

### Module 2: PDP compartido

- **Path**: `packages/ai-parrot/src/parrot/auth/pbac.py`,
  `packages/ai-parrot/tests/auth/test_pbac_setup.py`
- **Depends on**: M1 por el constructor público.

**Interface Skeleton**

```python
def setup_pbac(  # verified: packages/ai-parrot/src/parrot/auth/pbac.py:69
    app: web.Application, policy_dir: str = "policies", cache_ttl: int = 30,
    default_effect: Optional[object] = None,
) -> "tuple[Optional[PDP], Optional[PolicyEvaluator], Optional[Guardian]]":
    """Inyectar evaluator en PDP y conservar idempotencia. Abortar ante fallo SaaS."""
```

Sustituir la escritura privada por `PDP(storage=yaml_storage, evaluator=evaluator)`.
Revisar también las lecturas en los sitios modificados y usar `pdp.evaluator`.
El arranque heredado puede devolver la triple ausencia. M4 impide que esto abra rutas
protegidas. Tras el arranque comprobar identidad del evaluador y diagnosticar
`missing_required_policies(app)` con las rutas reales. Evaluar URIs y acciones además de nombres.

### Module 3: Transporte, sesión y pertenencia

- **Path**: `app.py`,
  `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py`,
  `packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py`,
  `wiki/security/auth/navigator-auth-1.md`
- **Depends on**: M1 por mecanismo, controles de scope y API keys de Navigator.

**Interface Skeleton**

```python
async def guard_navigator_credentials(
    request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]
) -> web.StreamResponse:
    """Rechazar transporte ambiguo antes de AuthHandler. Nunca crear sesión ni interpretar JWT."""

async def navigator_request_identity(
    request: web.Request, *, resource: str | None, channel: str, single_tenant: str | None = None
) -> PermissionContext:
    """Exigir sujeto validado y pertenencia. Fallar con 401, 403 o 503 según §2."""
```

Instalar antes de `auth.setup(self.app)` y documentar el mismo orden para hosts
embebidos. Limitar el filtro a rutas gestionadas por Navigator. La lista técnica
es un conjunto inmutable de pares (nombre de ruta, método), vacío en producción.
Una prueba registra un único POST con `apikey_required()`. La lista solo
permite presentar la clave. Navigator decide su validez. Usar el resolver de
`handlers/scope.py` antes de construir el contexto. Descartar los valores de
respaldo de `permission_context_for` cuando falta pertenencia. Rechazar toda
delegación sin recurso esperado, cliente autorizado, revocación verificable o
coincidencia de sujeto. Verificar la autorización del cliente para ese recurso con
evidencia de servidor de Navigator. Un `client_id` presente por sí solo no prueba
autorización. Integrar la lista de verificación de §7 en la guía.
La evidencia de cliente y recurso debe proceder de una API de navigator-auth que la
versión 1.1.1 no ofrece (`issue:5a354ef8d09f`). No sustituirla por una lista del host.
El `user_id` local de Navigator es la identidad canónica. El `id` de los backends
externos pertenece al proveedor y solo sirve de respaldo.

### Module 4: HTTP protegido y ejecución

- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`,
  `packages/ai-parrot-server/src/parrot/handlers/chat.py`,
  `packages/ai-parrot-server/src/parrot/handlers/bots.py`,
  `packages/ai-parrot-server/src/parrot/handlers/stream.py`,
  `packages/ai-parrot/src/parrot/tools/manager.py`,
  `tests/handlers/test_chatbothandler_pbac.py`,
  `tests/handlers/test_toollist_pbac.py`,
  `packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py`,
  `packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py`,
  `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py`,
  `packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py`,
  `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py`,
  `packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py`
- **Depends on**: M2 y M3.

**Interface Skeleton**

```python
# handlers/navigator_access.py, ampliación del archivo creado por M3
async def authorize_protected_action(
    request: web.Request, *, action: str, resource_name: str
) -> PermissionContext:
    """Autorizar el recurso resuelto y sus scopes. Denegar errores de PBAC y contextos incompletos."""

# tools/manager.py
def protected_dispatch(
    context: PermissionContext, check: Callable[[str], Awaitable[None]]
) -> AbstractContextManager[None]:
    """Acotar el control obligatorio al turno y restaurarlo incluso si se cancela la tarea."""

async def execute_tool(  # verified: packages/ai-parrot/src/parrot/tools/manager.py:2042
    self, tool_name: str, parameters: Dict[str, Any], permission_context: Optional["PermissionContext"] = None,
    *, return_tool_result: bool = False, request_tools: Optional[Mapping[str, Any]] = None,
) -> Any:
    """Comprobar el nombre efectivo antes de cualquier despacho protegido. Impedir ejecución al denegar."""

async def _check_pbac_agent_access(  # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:477
    self, agent_id: str, action: str = "agent:chat"
) -> web.Response | None:
    """Solo una autorización explícita permite continuar con el agente."""
async def _filter_tools_for_user(self, tool_manager: "ToolManager") -> None:  # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:549
    """Aplicar la lista permitida al gestor de sesión. Abortar si el filtrado falla."""
async def _filter_mcp_servers_for_user(self, mcp_server_configs: list) -> list:  # verified: packages/ai-parrot-server/src/parrot/handlers/agent.py:685
    """Devolver solo servidores permitidos. No conectar si la evaluación falla."""
async def _check_pbac_chatbot_access(self, chatbot_name: str) -> "web.Response | None":  # verified: packages/ai-parrot-server/src/parrot/handlers/chat.py:49
    """Autorizar el chatbot concreto antes de usarlo, también en streaming."""
async def _check_pbac_agent_access(self, request: web.Request, bot_id: str | None) -> None:  # verified: packages/ai-parrot-server/src/parrot/handlers/stream.py:238
    """Rechazar antes de preparar la respuesta cuando falte una decisión válida."""
```

Aplicar la misma regla en `ChatbotHandler._get_one/_get_all` y `ToolList.get`.
Usar `agent:list`, `agent:chat`, `tool:list` y `tool:execute` según el recurso.
Un conjunto permitido vacío sigue vacío. Filtrar un gestor de sesión sin modificar
herramientas compartidas. Vincular el control obligatorio con ContextVar en el
turno protegido, cubriendo iteración asíncrona, reanudación, funciones simples,
herramientas de petición y despacho remoto. Comprobar antes del primer efecto
en `_execute_tool_impl`. Usar el contexto vinculado aunque el argumento sea
`None`, rechazar identidades contradictorias y denegar si falta el evaluador.
La comprobación invoca directamente la política de ejecución y el scope aplicable.
Preservar los controles adicionales del resolver y el comportamiento fuera del
turno protegido. No depender de un resolver por defecto permisivo.

Preparar en TASK-6830 las fixtures de gestor, SSE y reanudación que consumen
TASK-6831 a TASK-6834. Las pruebas positivas deben vincular el contexto de servidor,
usuario, pertenencia y PDP permisivo para la acción concreta. Mantener casos negativos
sin contexto y con denegación. No introducir excepciones de producción para los dobles.

### Module 5: Metadatos de recurso MCP

- **Path**: `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py`,
  `packages/ai-parrot-server/src/parrot/mcp/oauth_server.py`,
  `packages/ai-parrot-server/src/parrot/mcp/transports/base.py`,
  `packages/ai-parrot-server/tests/mcp/test_prm_metadata.py`,
  `packages/ai-parrot-server/tests/mcp/test_agent_mount.py`,
  `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py`
- **Depends on**: M3 por el orden de entrada.

**Interface Skeleton**

```python
def setup(self, app: web.Application) -> web.Application:  # verified: packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:344
    """Registrar cada PRM una vez. Rechazar colisiones y configuración insegura."""
def register_mount_metadata(self, router: web.UrlDispatcher) -> None:
    """Registrar solo la lectura pública de los metadatos de este recurso."""
async def _handle_protected_resource_metadata(self, request: web.Request) -> web.Response:  # verified: packages/ai-parrot-server/src/parrot/mcp/oauth_server.py:648
    """Publicar recurso, servidor de autorización y scopes de la configuración comprobada."""
def _resource_metadata_url(self, request: web.Request) -> str:  # verified: packages/ai-parrot-server/src/parrot/mcp/transports/base.py:282
    """Apuntar a la ruta pública efectiva sin confiar en cabeceras de origen."""
```

En `OAuthRoutesMixin` separar el registro PRM del emisor. Montar GET
`{ruta}/.well-known/oauth-protected-resource` por agente y agregado para BEARER
y OAUTH2_EXTERNAL. Conservar el recurso declarado del proveedor externo.
Registrar la excepción pública exacta de metadatos sin excluir el transporte.
Envolver las respuestas y excepciones 401 de esas rutas en el filtro exterior M3
para añadir el reto si falta, sin perder errores de Navigator. No registrar
registro dinámico, autorización ni canje local. Alias, prefijos y configuración
se resuelven al iniciar, sin modificar la plantilla compartida.

En TASK-6838, `AgentMCPMount.setup` desactiva la caché en cada instancia de
`ExternalOAuthValidator` del agente y del agregado antes de registrar las rutas.
Usar una opción privada por instancia que `get_token_info` respete tanto en lectura
como en escritura. Conservar firmas y comportamiento del MCP autónomo. No vaciar
una caché compartida por petición. TASK-6839 exige el resultado de esa introspección
antes de resolver el principal. Un token inactivo devuelve 401 con PRM y un error de
validación impide el despacho. Nunca reutilizar una decisión previa.

### Module 6: Principal y autorización MCP

- **Path**: `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py`,
  `packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py`,
  `packages/ai-parrot-server/tests/mcp/test_principal_resolution.py`,
  `packages/ai-parrot-server/tests/mcp/test_pbac_guard.py`,
  `packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py`,
  `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py`,
  `packages/ai-parrot-server/src/parrot/mcp/transports/base.py`
- **Depends on**: M3 y M5.

**Interface Skeleton**

```python
async def _authenticate_bearer(self, request: web.Request) -> web.Response | None:  # verified: packages/ai-parrot-server/src/parrot/mcp/transports/base.py:253
    """Usar identidad de middleware validada, sin convertir respuestas HTTP en un usuario."""
async def resolve_principal(  # verified: packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:128
    request: Any, mount_config: Any, *, audit_hook: AuditHook | None = None,
) -> "PermissionContext | web.Response":
    """Vincular principal y tenant comprobados. Auditar toda denegación sin material sensible."""
async def require_mount_grant(self, pctx: PermissionContext, resource: str) -> bool:
    """Exigir scope de ejecución y PBAC de agente y herramienta. Denegar cualquier fallo."""
async def _permitted(self, pctx: PermissionContext, tool_name: str) -> bool:  # verified: packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:459
    """Reevaluar la misma identidad y recurso canónico en tools/list y tools/call."""
def _principal(self, request: web.Request) -> Any:  # verified: packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py:325
    """Vincular la sesión delegada a usuario, tenant, cliente y recurso sin almacenar el token."""
```

Hacer de `require_mount_grant` un método de `PBACGuard` con `self` y el resolver
inyectado por el montaje. Recibir la identidad M3 en `request["mcp_user"]` como
diccionario normalizado. Exigir Bearer efectivo en MCP protegido. Un montaje de agentes
con Navigator no admite el modo anónimo ni una clave técnica como delegación humana.
Preservar modos independientes ya configurados sin elevar permisos. El adaptador
externo no deduce un usuario de `client_id`. Descartar scopes como fuente de roles
también en ese camino. Usar `mcp:agent:{agente}:tool:{herramienta}` para ambos nombres,
incluso tras recarga. Verificar el agente ya en la entrada directa y cada agente al
enumerar el agregado. El adaptador de políticas de recursos debe consultar la misma
guardia. Proteger también `/info` de exposición de recuentos sin autorización.

Comparar la vinculación completa serializada de forma inequívoca en sesión local y
compartida, incluidos GET, POST y DELETE. Fallar ante sesiones antiguas incompletas.
Restaurar `_pctx_var` en finally al finalizar el trabajo, incluso en lotes, cancelación
o excepción. Mantener auditoría, límites y tiempos de espera. No registrar argumentos
ni tokens. El almacenamiento de sesión no conserva decisiones de autorización.

### Module 7: WebSockets de usuario y voz

- **Path**: `packages/ai-parrot/src/parrot/core/ws_auth.py`,
  `packages/ai-parrot-server/src/parrot/handlers/user.py`,
  `packages/ai-parrot-server/src/parrot/handlers/voice_ws.py`,
  `packages/ai-parrot-integrations/src/parrot/voice/handler.py`,
  `packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py`,
  `packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py`,
  `packages/ai-parrot-integrations/tests/voice/test_voice_ws_require_auth.py`,
  `packages/ai-parrot-server/src/parrot/handlers/stream.py`,
  `packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py`
- **Depends on**: M1 y M4 por la entrada de stream.

**Interface Skeleton**

```python
async def validate_navigator_token(request: web.Request, token: str) -> tuple[str | None, dict[str, Any]] | None:
    """Validar mediante el IdP activo, incluida revocación. Fallar cerrado ante error o ausencia."""
async def validate(self, token: str, *, request: web.Request | None = None) -> Optional[AuthenticatedUser]:  # verified: packages/ai-parrot/src/parrot/core/ws_auth.py:77
    """Exigir contexto Navigator en su perfil. Un rechazo de un validador inyectado es definitivo."""
async def _validate_token(self, token: str, *, request: web.Request) -> Optional[Dict[str, Any]]:  # verified: packages/ai-parrot-server/src/parrot/handlers/user.py:179
    """Usar la petición de la conexión actual y rechazar un sujeto distinto al de la sesión."""
async def _decode_token_context(self, request: web.Request, token: str) -> tuple[str | None, Dict[str, Any]] | None:  # verified: packages/ai-parrot-server/src/parrot/handlers/stream.py:698
    """Conservar la pareja del IdP sin usar el prefijo del token para elegir tenant."""
```

Pasar la petición desde el handshake a la validación del subprotocolo y del primer
mensaje, por conexión, sin guardarla en un singleton. Actualizar los auxiliares privados
que necesiten recibirla. Mantener la interfaz de validadores inyectados de un argumento.
En el perfil Navigator exigir firma vigente, emisor, audiencia, caducidad, revocación,
generación y usuario activo, aplicando los controles de M3 a la delegación.
Para voz y usuario sin recurso delegado definido, admitir solo usuario propio válido.
Evitar el segundo intento con secreto estático o usuario de prueba tras fallo.
Mantener separados los validadores explícitos de otros protocolos. No admitir actividad
protegida antes de autenticar. Revalidar en cada nuevo turno y cerrar al revocar.

### Module 8: Cliente de dispositivo

- **Path**: `packages/ai-parrot/src/parrot/cli/login.py`,
  `packages/ai-parrot/tests/cli/test_login.py`,
  `packages/ai-parrot-server/src/parrot/server/ui/serving.py`,
  `packages/ai-parrot-server/tests/test_auth_sdk_serving.py`,
  `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts`,
  `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.test.ts`
- **Depends on**: Ninguno.

**Interface Skeleton**

```python
def login(server: str, client_id: str, scopes: Optional[str], no_browser: bool, allow_insecure_http: bool) -> None:  # verified: packages/ai-parrot/src/parrot/cli/login.py:431
    """Solicitar default read salvo selección explícita. Propagar invalid_scope sin ampliar permisos."""
```

Valores de respaldo del perfil de dispositivo CLI, servidor y SDK de UI
`default read`, conservando el orden de precedencia de los perfiles explícitos.
No pedir `openid` ni `offline_access` automáticamente. Usar el identificador público
generado de cada registro vía `PARROT_CLI_CLIENT_ID` o perfiles UI. No depender del
literal histórico `parrot-cli` en despliegues. Mantener POST básico, MFA y PKCE.
Un token de dispositivo con `aud=user` solo sirve donde el contrato de destino lo
admita. No usarlo para sustituir el flujo con recurso de agente o MCP.
HTTP de agentes lo admite solo para los `client_id` exactos que el host enumera en
`PARROT_AUTH_DEVICE_CLIENTS`, vacío por defecto. MCP nunca lo admite. Chatear exige
pedir `write` de forma explícita.

### Module 9: Canje saliente

- **Path**: `packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py`,
  `packages/ai-parrot/tests/unit/auth/test_oauth2_descriptor.py`
- **Depends on**: Ninguno.

**Interface Skeleton**

```python
async def _exchange_code(self, code: str, code_verifier: Optional[str]) -> Dict[str, Any]:  # verified: packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py:190
    """Enviar el mismo resource del descriptor validado si se configuró. Propagar fallos del canje."""
```

En `StandardOAuth2Manager` copiar solo `resource` de `extra_authorize_params`
si es una URI absoluta válida sin fragmento. Rechazar un valor inválido antes de
contactar al proveedor. Conservar PKCE, estado de un solo uso, registro de proveedores,
autorización independiente y almacenamiento por identidad. No reenviar credenciales de entrada.


## Worktree Strategy

**Isolation** — per-spec. Un worktree desde `origin/dev` para FEAT-1089, con
sub-worktrees de tarea. Las flechas apuntan al requisito.

| Módulo | Requiere | Evidencia |
|---|---|---|
| M2 | M1 | Constructor público del PDP |
| M3 | M1 | Indicadores de autenticación y scopes de 1.0 |
| M4 | M2, M3 | Evaluador compartido y `navigator_request_identity` |
| M5 | M3 | Filtro anterior a Navigator para completar el reto |
| M6 | M3, M5 | Identidad y recurso anunciado por montaje |
| M7 | M1, M4 | Validación de Navigator y ciclo de vida protegido del stream |

M1, M8 y M9 no tienen dependencias previas. M1 es exclusivo (`parallel: false`)
por el lock. Serializar cambios en `navigator_access.py` (M3/M4/M5), `stream.py`
y `test_saas_auth_hardening.py` (TASK-6836 → TASK-6843), `agent_mount.py` y `transports/base.py` (M5/M6).
M3 entrega el arnés de integración que amplían M4 y M6. La guía forma parte de M3
y se coteja al cerrar el conjunto. Sin otra spec previa pendiente. El ensayo con
la plataforma y la base compartida queda fuera del worktree.

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_navigator_auth_lock` | M1 | Leer el workspace y las entradas de uv.lock. Fallar si falta una distribución, cambia un límite o extra obligatorio o se resuelve una versión incompatible, aunque la instalación local sea válida. |
| `test_transport_rejected_before_backend` | M3 | URL codificada, duplicados, mezcla de clave y sesión o Bearer, ruta o método incorrecto. Contador del backend a cero. |
| `test_request_identity_requires_membership` | M3 | Usuario contradictorio, varios programas, organización ajena, claim de tenant sin respaldo y ausencia de revocación. Comparar un cliente autorizado con otro sin permiso para el mismo recurso y audiencia. |
| `test_protected_dispatch_denies_before_effect` | M4 | PDP ausente, contexto incompleto, excepción, lista vacía, fallo de filtrado y revocación entre catálogo y ejecución. Probar función simple, herramienta, remoto y reanudación. |
| `test_mount_metadata_registration` | M5 | Una ruta PRM por recurso, prefijo externo, Host no confiable, colisión y ausencia de endpoints emisores. |
| `test_grant_is_not_a_role` | M6 | Scope con nombre de rol, permiso interno sin scope, identidad de máquina, cruce de sesión y cliente. Denegar por ambas rutas MCP. |
| `test_ws_revocation_is_final` | M7 | Firma anterior retirada, expiración, revocación, caída del IdP y error de validador. Nunca invocar un segundo decodificador. |


### Integration Tests

| Prueba | Evidencia observable |
|---|---|
| Instalación limpia y arranque | TASK-6824 adjunta la evidencia de instalación de §4. TASK-6825 verifica el arranque de AuthHandler, Guardian y PDP. Setup repetido conserva evaluador antes y después de startup. |
| Políticas y claves | Ejercitar ambos nombres de URI de identidades, usuarios propietarios y terceros. APIKeyAuth activo e inactivo. Solo el POST de prueba con clave válida funciona sin crear sesión. |
| Agente, chat, catálogo y streaming | Sesión propia válida y 3LO autorizado. Repetir con usuario ajeno y con PDP caído. SSE, NDJSON, chunked y WS. Sin respuesta de éxito anticipada, conexiones externas, efectos ni historial nuevo al denegar. |
| Montaje real aiohttp | `AgentMCPMount.setup()` con AuthHandler y sin registro manual. Seguir el enlace exacto del 401 hasta un 200 y verificar resource, issuer y scopes. Comprobar agente, agregado y proveedor externo. |
| Sesiones MCP y concurrencia | Dos clientes, dos tenants y el mismo usuario. Cambiar permiso entre lista y llamada, repetir contra el agregado y probar GET/DELETE cruzados. Tras cancelación, el siguiente turno no hereda contexto. |
| `test_external_mount_rechecks_revocation` | TASK-6842 prueba agente y agregado con el validador real y proveedor aiohttp local. Tras inicializar, dos llamadas con idéntico token, sesión y reloj. Introspección activa y después inactiva. Dos consultas adicionales, una ejecución total, segundo resultado 401 con PRM. Repetir con error del proveedor y sin efectos adicionales. |
| `test_stream_ws_rechecks_each_turn` | TASK-6843 abre un WS real y completa un turno. Antes del siguiente, revocar, retirar firma o simular caída del IdP por separado. Exigir error de protocolo y cierre sin segundo despacho ni escritura. Otro socket válido funciona sin heredar contexto. |
| CLI, UI y salida | Interceptar formularios de dispositivo y canje con servidor local. Probar resource idéntico, ausente e inválido antes de enviar. Cubrir PKCE, selección explícita, MFA, scopes rechazados y ausencia de Bearer de entrada en solicitudes del proveedor. Si se pide `default read` y solo se concede `read`, comprobar que la CLI guarda únicamente `read`. |

### Validation Contract

runners:
- kind: pytest
  tests:
  - packages/ai-parrot/tests/auth/test_pbac_setup.py
  - packages/ai-parrot-server/tests/unit/test_navigator_auth_lock.py
  - packages/ai-parrot/tests/tools/test_ambient_context.py
  - packages/ai-parrot/tests/tools/test_request_tool_enforcement.py
  - packages/ai-parrot/tests/tools/test_tooldefinition_enforcement.py
  - packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py
  - packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py
  - packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py
  - packages/ai-parrot-server/tests/mcp/test_agent_mount_config.py
  - packages/ai-parrot-server/tests/mcp/test_streamable_http.py
  - tests/handlers/test_chatbothandler_pbac.py
  - tests/handlers/test_toollist_pbac.py
  - packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py
  - packages/ai-parrot-server/tests/mcp/test_prm_metadata.py
  - packages/ai-parrot-server/tests/mcp/test_agent_mount.py
  - packages/ai-parrot-server/tests/mcp/test_principal_resolution.py
  - packages/ai-parrot-server/tests/mcp/test_pbac_guard.py
  - packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py
  - packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py
  - packages/ai-parrot-integrations/tests/voice/test_voice_ws_require_auth.py
  - packages/ai-parrot/tests/cli/test_login.py
  - packages/ai-parrot-server/tests/test_auth_sdk_serving.py
  - packages/ai-parrot/tests/unit/auth/test_oauth2_descriptor.py
  - packages/ai-parrot/tests/unit/auth/test_pbac_fail_closed.py
  - packages/ai-parrot-server/tests/unit/test_stream_auth.py
  - packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py
  markers: none
- kind: vitest
  cwd: packages/ai-parrot-server/ui
  tests:
  - src/lib/auth-sdk/config.test.ts

### Test Data / Fixtures

Aplicación aiohttp local, políticas mínimas que permitan o denieguen explícitamente,
almacén de revocación controlable, reloj fijo y clientes sintéticos sin secretos reales.
El arnés nuevo de M3 aloja los casos de frontera M3/M4/M6. Extender los tests que hoy
exigen apertura al fallar, manteniendo controles positivos y el arranque heredado.
Usar un espía para comprobar **cero invocaciones** y otro para el proveedor saliente.
Guardar evidencias saneadas en `artifacts/logs/FEAT-1089/`.

**Cobertura de cierre.** Tras implementar todas las tareas, cotejar los informes
de merge y feature con las 26 rutas pytest y la prueba Vitest de §4. No aceptar
omisiones. Si el selector busca la ruta de Vitest desde la raíz y la omite, incluir
`--task-file sdd/tasks/active/TASK-6847-nav-device-ui.md` en la selección del nivel
correspondiente (usar `completed/` tras finalizarla) o adjuntar la ejecución explícita
de `pnpm exec vitest run src/lib/auth-sdk/config.test.ts` desde `packages/ai-parrot-server/ui`.

**Instalación obligatoria para AC 1.** Usar una copia desechable de los cambios
con entorno nuevo y sin `PYTHONPATH` heredado, fuera del checkout y de los worktrees.
Ejecutar `uv lock --check` y `uv sync --frozen --no-editable --package ai-parrot-server --package parrot-formdesigner --extra passkey`
solo en esa copia. Con su intérprete aislado, importar `parrot`, `parrot.server`,
`parrot_formdesigner`, `navigator_auth.backends.passkey` y `webauthn`.
Registrar en `artifacts/logs/FEAT-1089/clean-install.log` la huella del lock,
comandos, resultados, origen de los módulos y versiones instaladas frente al lock.
Bloquear el cierre si hay discrepancias, instalación local ajena o falta evidencia.

**Ensayo de preproducción obligatorio para habilitar delegación.** En un entorno
aislado y con dos clientes públicos registrados, ejecutar descubrimiento, consentimiento,
redirección, PKCE S256, canje y llamada real. Repetir con cancelación de consentimiento,
state reutilizado, verifier incorrecto, recurso distinto y revocación tras la primera
llamada. Verificar que la siguiente solicitud se rechaza sin esperar un TTL. El ensayo
tiene evidencia propia y queda fuera de las pruebas deterministas.

## 5. Acceptance Criteria

- [ ] **AC 1**. Prueba de manifiestos y lock aprobada. Evidencia de §4 con instalación congelada independiente, `navigator-auth[passkey]>=1.1.1,<2`, `navigator-session>=1.2.0` y `navigator-api==4.0.1`.
- [ ] **AC 2**. El PDP conserva el evaluador público después del arranque. Se auditan nombres, URIs y decisiones efectivas. Ningún permiso administrativo adicional se activa por defecto.
- [ ] **AC 3**. La matriz de transporte de §2 se cumple con y sin APIKeyAuth. La prueba positiva técnica no deja sesión y su clave nunca abre una ruta humana.
- [ ] **AC 4**. Sesión válida y delegación autorizada funcionan. Contexto ausente, rol inventado, tenant ambiguo o cruzado, scope insuficiente y token de máquina se rechazan.
- [ ] **AC 5**. PDP caído o denegación impiden efectos, incluso en streaming, listas, reanudaciones y llamadas directas. Sin filtración entre peticiones concurrentes.
- [ ] **AC 6**. Cada 401 MCP enlaza a su PRM público. El recurso coincide con autorización, canje y audiencia. No aparece un segundo emisor.
- [ ] **AC 7**. Misma decisión por herramienta directa y agregada. Sesiones aisladas. BEARER y OAUTH2_EXTERNAL rechazan audiencia incorrecta y revocación en la siguiente petición sin caché positiva. Verificar los contadores de §4. Guardar evidencia 3LO antes de activar el perfil.
- [ ] **AC 8**. WS de stream, usuario y voz rechazan firma inválida, revocación y validación indisponible. Verificar en stream el cierre antes del segundo turno de §4. Ninguna identidad técnica hereda privilegios humanos.
- [ ] **AC 9**. CLI y UI respetan registro y scopes. El canje externo conserva el recurso configurado y usa exclusivamente las credenciales de su proveedor.
- [ ] **AC 10**. Pasan el contrato de validación y `parrot sdd techwiki check`. La guía incluye matriz de acceso, configuración, dependencias y restauración. Solo comprobación previa de migraciones. Toda ejecución requiere ventana autorizada, escrituras detenidas y respaldo verificado. Sin símbolos, archivos o dependencias fuera de §3, §6 y §7.


## 6. Codebase Contract

### Verified Imports

```python
from aiohttp import web  # verified: packages/ai-parrot-server/src/parrot/mcp/transports/base.py:5
from navigator_auth.abac.pdp import PDP  # verified: packages/ai-parrot/src/parrot/auth/pbac.py:125
from navigator_session import get_session  # verified: packages/ai-parrot-server/src/parrot/handlers/caller_context.py:12
from parrot.auth.permission import PermissionContext, UserSession  # verified: packages/ai-parrot-server/src/parrot/handlers/caller_context.py:14
from parrot.handlers.scope import RequestScope, get_scope_resolver  # verified: packages/ai-parrot-server/src/parrot/handlers/caller_context.py:16
from parrot.auth.context import _pctx_var  # verified: packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:55
from parrot.mcp.config import AuthMethod, MCPServerConfig  # verified: packages/ai-parrot-server/src/parrot/mcp/transports/base.py:6
```

### Existing Class Signatures

Las firmas de §3 y las siguientes se verificaron en la base indicada abajo.
Las referencias `navigator_auth/` corresponden a la distribución instalada 1.0.0,
sin cambios en archivos de dependencias. El objetivo pasó a 1.1.1 (incluye FEAT-144):
revalidar esas anclas y sus números de línea tras TASK-6824.

| Símbolo y contrato existente | Localización |
|---|---|
| `PDP(storage: AbstractStorage, policies: Optional[Iterable[AbstractPolicy]] = None, yaml_storage: Optional[YAMLStorage] = None, evaluator: Optional[PolicyEvaluator] = None)`, propiedad `evaluator` y `missing_required_policies(app: web.Application) -> dict[str, set[str]]` | `navigator_auth/abac/pdp.py:98`, `:145`, `:458` |
| `AuthHandler.get_session(self, request: web.Request) -> web.Response`. La ruta de middleware comprueba revocación y publica el mecanismo, contexto y claims. La ruta excluida es de mejor esfuerzo. | `navigator_auth/auth.py:1548`, `:2032`, `:2175`, `:2312`, `:2355` |
| `request_token_scopes(request: Any) -> Optional[frozenset]` y `enforce_scopes(request: Any, *scopes: str, any_of: bool = False, first_party: bool = True, content_type: str = "application/json") -> None` | `navigator_auth/scopes.py:119`, `:177`, `:238` |
| `is_oauth_user_token(payload: Mapping[str, Any]) -> bool` exige usuario, cliente y jti. Evaluar audiencia y autorización por separado. | `navigator_auth/backends/oauth2/models.py:345`, `navigator_auth/backends/oauth2/backend.py:1311`, `:2838` |
| `SessionScopeResolver.resolve(self, request: web.Request) -> RequestScope` y `permission_context_for(request: web.Request, scope: RequestScope) -> PermissionContext \| None` | `packages/ai-parrot-server/src/parrot/handlers/scope.py:117`, `packages/ai-parrot-server/src/parrot/handlers/caller_context.py:29` |
| `PermissionContext.session`, `channel`, `extra`. `build_principal_context(principal: str, *, channel: str, tenant_id: Optional[str] = None, roles: Optional[frozenset[str]] = None) -> PermissionContext` presupone tenant derivable si se omite. | `packages/ai-parrot/src/parrot/auth/permission.py:131`, `:176` |
| `PBACPermissionResolver.can_execute(self, context: PermissionContext, tool_name: str, required_permissions: set[str]) -> bool`. El camino de ImportError devuelve True, por lo que M4 exige su comprobación explícita. | `packages/ai-parrot/src/parrot/auth/resolver.py:289`, `:315` |
| `AgentMCPMountConfig` tiene `agents`, `base_path`, `aggregate_enabled`, `default_tenant_id` y `resource_server_url`. `MCPServerConfig` expone `auth_method`, `oauth2_issuer_url` y `oauth_scope`. | `packages/ai-parrot-server/src/parrot/mcp/config.py:45`, `:155`, `:162`, `:170` |
| `PBACGuard.tools_list(self, params: dict[str, Any], pctx: PermissionContext) -> dict[str, Any]` y `tools_call` con la misma firma | `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:518`, `:535` |

### Integration Points

| Componente | Evidencia y consecuencia |
|---|---|
| Versión | `pyproject.toml:199` y `:200`, `packages/ai-parrot/pyproject.toml:116` y `:117`. `uv.lock:8933`, `:8986`, `:9044` fijan API, auth y session. |
| Arranque | `app.py:298` instala AuthHandler. `app.py:345` y `packages/ai-parrot/src/parrot/auth/pbac.py:143` reutilizan el PDP. `app.py:314` a `:336` contienen exclusiones de otros protocolos. |
| Catálogo y ejecución | `packages/ai-parrot-server/src/parrot/handlers/bots.py:612`, `:667`, `:1309`. El contexto ambiental de `packages/ai-parrot/src/parrot/tools/ambient_context.py:22` solo transporta identidad. En `packages/ai-parrot/src/parrot/tools/manager.py:2114` y `:2289` la decisión depende de la presencia de contexto y resolver. |
| Transporte MCP | `packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py:284` solo registra transporte e info. `packages/ai-parrot-server/tests/mcp/test_prm_metadata.py:32` añade rutas manualmente. `packages/ai-parrot-server/src/parrot/mcp/oauth_server.py:624` incluye también rutas del emisor. |
| Identidad MCP | `packages/ai-parrot-server/src/parrot/mcp/transports/base.py:232` y `:253` producen formas distintas. `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:75`, `:174`, `:222`, `:459` y `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:435` definen resolución, asignación de roles, recurso y filtro. |
| Límites independientes | `packages/ai-parrot-server/src/parrot/mcp/parrot_server.py:54` permite anónimos por defecto. `packages/ai-parrot-server/src/parrot/a2a/security.py:1533`, `packages/ai-parrot-integrations/src/parrot/integrations/msagentsdk/wrapper.py:374` y `packages/ai-parrot-server/src/parrot/handlers/openai_compat.py:106` usan credenciales propias. |
| Clientes | `packages/ai-parrot/src/parrot/cli/login.py:343` y `:422` proporcionan PKCE y selección de cliente. `packages/ai-parrot-server/src/parrot/server/ui/serving.py:559` y `:570` leen los perfiles. `packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py:186` expone parámetros de autorización. |

### Does NOT Exist (Anti-Hallucination)

- Las cinco consultas R7 de §3 no devolvieron definiciones en `packages/` ni en navigator-auth 1.0. Los helpers vecinos resuelven sesión, contexto ambiental, rutas del emisor, PBAC o decodificación por separado. Ni aiohttp ni la biblioteca estándar combinan esas operaciones con pertenencia, acción y políticas de AI-Parrot.
- No hay contrato de introspección multi-cliente en Navigator 1.0. `navigator_auth/backends/oauth2/backend.py:3745` coteja el cliente que llama con el de la credencial. No basarse en tenant ni roles suministrados por esa respuesta.
- `AuthHandler.get_session` no devuelve un diccionario de principal. `AgentMCPMount.setup` no registra PRM por sí solo en la base. El registro de dispositivo no garantiza `openid` ni una audiencia de recurso.
- No asumir que un decorador fuerza transporte por cabecera. `navigator_auth/backends/api.py:91` también acepta `apikey` en URL. `navigator_auth/decorators.py:720` ofrece `apikey_required`.

### Edit Sites (Blueprint Anchors)

Verified against: `b2b9505e4a`. Filas comprobadas con `grep -Fxc` sobre la línea
completa, incluida la indentación del archivo. Cada archivo se lista una vez por
su módulo inicial. Los sitios compartidos siguen el orden de Worktree Strategy.

| File | Action | Verbatim anchor line | Verified at | Occurrences | Module |
|---|---|---|---|---|---|
| `pyproject.toml` | MODIFY | `"navigator-auth>=0.28.8",` | `pyproject.toml:199` | 1 | M1 |
| `packages/ai-parrot/pyproject.toml` | MODIFY | `"navigator-auth>=0.29.6",` | `packages/ai-parrot/pyproject.toml:116` | 1 | M1 |
| `packages/ai-parrot-server/pyproject.toml` | MODIFY | `"navigator-auth[passkey]>=0.28.9",` | `packages/ai-parrot-server/pyproject.toml:99` | 1 | M1 |
| `packages/parrot-formdesigner/pyproject.toml` | MODIFY | `"navigator-auth>=0.28.0",  # FEAT-241 API; 0.28.0 builds on Python 3.13+` | `packages/parrot-formdesigner/pyproject.toml:43` | 1 | M1 |
| `uv.lock` | MODIFY | `name = "navigator-auth"` | `uv.lock:8986` | 1 | M1 |
| `packages/ai-parrot-server/tests/unit/test_navigator_auth_lock.py` | CREATE | — | — | — | M1 |
| `packages/ai-parrot/src/parrot/auth/pbac.py` | MODIFY | `pdp = PDP(storage=yaml_storage)` | `packages/ai-parrot/src/parrot/auth/pbac.py:268` | 1 | M2 |
| `packages/ai-parrot/tests/auth/test_pbac_setup.py` | MODIFY | `def test_setup_pbac_is_idempotent_per_app(sample_policies_dir: Path):` | `packages/ai-parrot/tests/auth/test_pbac_setup.py:163` | 1 | M2 |
| `app.py` | MODIFY | `auth = AuthHandler()` | `app.py:298` | 1 | M3 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `async def _check_pbac_agent_access(` | `packages/ai-parrot-server/src/parrot/handlers/agent.py:477` | 1 | M4 |
| `packages/ai-parrot-server/src/parrot/handlers/chat.py` | MODIFY | `async def _check_pbac_chatbot_access(self, chatbot_name: str) -> "web.Response \| None":` | `packages/ai-parrot-server/src/parrot/handlers/chat.py:49` | 1 | M4 |
| `packages/ai-parrot-server/src/parrot/handlers/bots.py` | MODIFY | `class ToolList(_PBACHandlerMixin, BaseView):` | `packages/ai-parrot-server/src/parrot/handlers/bots.py:1298` | 1 | M4 |
| `packages/ai-parrot-server/src/parrot/handlers/stream.py` | MODIFY | `async def _check_pbac_agent_access(self, request: web.Request, bot_id: str \| None) -> None:` | `packages/ai-parrot-server/src/parrot/handlers/stream.py:238` | 1 | M4 |
| `packages/ai-parrot/src/parrot/tools/manager.py` | MODIFY | `async def execute_tool(` | `packages/ai-parrot/src/parrot/tools/manager.py:2042` | 1 | M4 |
| `tests/handlers/test_chatbothandler_pbac.py` | MODIFY | `class TestChatbotHandlerPBAC:` | `tests/handlers/test_chatbothandler_pbac.py:14` | 1 | M4 |
| `tests/handlers/test_toollist_pbac.py` | MODIFY | `class TestToolListPBAC:` | `tests/handlers/test_toollist_pbac.py:18` | 1 | M4 |
| `packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py` | MODIFY | `class TestStreamRoutesRejectAnonymous:` | `packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py:184` | 1 | M4 |
| `packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py` | MODIFY | `def _talk(monkeypatch: pytest.MonkeyPatch) -> AgentTalk:` | `packages/ai-parrot-server/tests/handlers/test_agent_tool_manager_scope.py:70` | 1 | M4 |
| `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py` | MODIFY | `def _post_handler(monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any], accept: str = "") -> tuple[Any, Any]:` | `packages/ai-parrot-server/tests/handlers/test_agenttalk_sse_stream.py:185` | 1 | M4 |
| `packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py` | MODIFY | `def view():` | `packages/ai-parrot-server/tests/test_agenttalk_resume_unit.py:126` | 1 | M4 |
| `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py` | MODIFY | `def setup(self, app: web.Application) -> web.Application:` | `packages/ai-parrot-server/src/parrot/mcp/agent_mount.py:344` | 1 | M5 |
| `packages/ai-parrot-server/src/parrot/mcp/oauth_server.py` | MODIFY | `async def _handle_protected_resource_metadata(self, request: web.Request) -> web.Response:` | `packages/ai-parrot-server/src/parrot/mcp/oauth_server.py:648` | 1 | M5 |
| `packages/ai-parrot-server/src/parrot/mcp/transports/base.py` | MODIFY | `def _resource_metadata_url(self, request: web.Request) -> str:` | `packages/ai-parrot-server/src/parrot/mcp/transports/base.py:282` | 1 | M5 |
| `packages/ai-parrot-server/tests/mcp/test_prm_metadata.py` | MODIFY | `class TestPRM:` | `packages/ai-parrot-server/tests/mcp/test_prm_metadata.py:56` | 1 | M5 |
| `packages/ai-parrot-server/tests/mcp/test_agent_mount.py` | MODIFY | `class TestAgentMCPMount:` | `packages/ai-parrot-server/tests/mcp/test_agent_mount.py:124` | 1 | M5 |
| `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py` | MODIFY | `async def resolve_principal(` | `packages/ai-parrot-server/src/parrot/mcp/principal_guard.py:128` | 1 | M6 |
| `packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py` | MODIFY | `def _principal(self, request: web.Request) -> Any:` | `packages/ai-parrot-server/src/parrot/mcp/transports/streamable_http.py:325` | 1 | M6 |
| `packages/ai-parrot-server/tests/mcp/test_principal_resolution.py` | MODIFY | `class TestPrincipalResolution:` | `packages/ai-parrot-server/tests/mcp/test_principal_resolution.py:65` | 1 | M6 |
| `packages/ai-parrot-server/tests/mcp/test_pbac_guard.py` | MODIFY | `class TestPBACGuard:` | `packages/ai-parrot-server/tests/mcp/test_pbac_guard.py:130` | 1 | M6 |
| `packages/ai-parrot/src/parrot/core/ws_auth.py` | MODIFY | `async def validate(self, token: str) -> Optional[AuthenticatedUser]:` | `packages/ai-parrot/src/parrot/core/ws_auth.py:77` | 1 | M7 |
| `packages/ai-parrot-server/src/parrot/handlers/user.py` | MODIFY | `async def _validate_token(self, token: str) -> Optional[Dict[str, Any]]:` | `packages/ai-parrot-server/src/parrot/handlers/user.py:179` | 1 | M7 |
| `packages/ai-parrot-server/src/parrot/handlers/voice_ws.py` | MODIFY | `async def _authenticate(` | `packages/ai-parrot-server/src/parrot/handlers/voice_ws.py:233` | 1 | M7 |
| `packages/ai-parrot-integrations/src/parrot/voice/handler.py` | MODIFY | `async def _authenticate_from_protocol(` | `packages/ai-parrot-integrations/src/parrot/voice/handler.py:1096` | 1 | M7 |
| `packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py` | MODIFY | `async def test_voice_ws_subprotocol_echoes_jwt_only(aiohttp_client: Any) -> None:` | `packages/ai-parrot-server/tests/handlers/test_voice_ws_auth.py:195` | 1 | M7 |
| `packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py` | MODIFY | `async def test_repeated_authentication_of_one_socket_is_idempotent() -> None:` | `packages/ai-parrot-server/tests/handlers/test_user_socket_manager.py:39` | 1 | M7 |
| `packages/ai-parrot-integrations/tests/voice/test_voice_ws_require_auth.py` | MODIFY | `async def test_invalid_token_does_not_authenticate(voice_app) -> None:` | `packages/ai-parrot-integrations/tests/voice/test_voice_ws_require_auth.py:97` | 1 | M7 |
| `packages/ai-parrot/src/parrot/cli/login.py` | MODIFY | `DEFAULT_SCOPES = ("openid", "profile", "email")` | `packages/ai-parrot/src/parrot/cli/login.py:38` | 1 | M8 |
| `packages/ai-parrot/tests/cli/test_login.py` | MODIFY | `def test_login_device_grant_happy_path(monkeypatch, tmp_path):` | `packages/ai-parrot/tests/cli/test_login.py:201` | 1 | M8 |
| `packages/ai-parrot-server/src/parrot/server/ui/serving.py` | MODIFY | `_AUTH_SDK_DEFAULT_SCOPE = "read"` | `packages/ai-parrot-server/src/parrot/server/ui/serving.py:401` | 1 | M8 |
| `packages/ai-parrot-server/tests/test_auth_sdk_serving.py` | MODIFY | `class TestConfigDocument:` | `packages/ai-parrot-server/tests/test_auth_sdk_serving.py:178` | 1 | M8 |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts` | MODIFY | `const DEFAULT_DEVICE_SCOPE = "read";` | `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts:22` | 1 | M8 |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.test.ts` | MODIFY | `it("explicit device scope applies to the advertised client", () => {` | `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.test.ts:68` | 1 | M8 |
| `packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py` | MODIFY | `async def _exchange_code(self, code: str, code_verifier: Optional[str]) -> Dict[str, Any]:` | `packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py:190` | 1 | M9 |
| `packages/ai-parrot/tests/unit/auth/test_oauth2_descriptor.py` | MODIFY | `def test_descriptor_validation_and_secrets_from_conf():` | `packages/ai-parrot/tests/unit/auth/test_oauth2_descriptor.py:20` | 1 | M9 |
| `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py` | CREATE | — | — | — | M3 |
| `packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py` | CREATE | — | — | — | M3 |
| `wiki/security/auth/navigator-auth-1.md` | CREATE | — | — | — | M3 |


## 7. Implementation Notes & Constraints

### Patterns to Follow

- Mantener aiohttp, NavConfig, E/S asíncrona y la separación core/servidor. No importar handlers en core. Eventos de decisión con correlación, acción, recurso y motivo saneado. Nunca tokens, secretos, argumentos ni URLs con credenciales.
- La validación de la sesión y la política son controles independientes. Conservar MFA, CSRF, restricciones de usuario y políticas del tenant. No compartir roles, gestores mutados ni decisiones entre peticiones.
- Usar las claves `AUTH_MECHANISM_KEY` y `AUTH_BEARER_CONTEXT_KEY` de `navigator_auth/conf.py:115` y `:125`. La señal `authenticated` aislada no prueba una delegación. Revisar `OAUTH_ALLOW_PUBLIC_CLIENTS`, `OAUTH_UNDECLARED_HANDLER_SCOPES`, `OAUTH_SCOPES` y `AUTH_ISSUER_URL` en `navigator_auth/conf.py:927`, `:933`, `:945` y `:1016`, además de `AUTH_TOKEN_ISSUER` en `:423`.

### Known Risks / Gotchas

| Riesgo | Medida verificable |
|---|---|
| El diagnóstico por nombre oculta diferencias de URI | El montaje local cargó 52 políticas y señaló solo `api_keys_admin_access`. Es una observación, no una cifra fija. Probar `/api/v1/user_identity*` y `/api/v1/user/identities*` con rol permitido y denegado según la política aprobada. `policies/auth_model_admin_access.yaml:10` solo contiene la URI antigua. |
| Ampliar administración al importar ejemplos | No copiar YAML en bloque. Mantener denegada la gestión de claves ajenas sin autorización. Condicionar `clients_admin_access` a ClientManager y escritura autorizada. Reservar `mfa_admin_access` a `security_admin` si se aprueba la baja de OTP. Revisar `policies/auth_crud_admin_access.yaml:5`, `policies/defaults.yaml:72` y `:93`, `policies/superusers.yaml:12` contra acciones reales. Si una regla amplia concede una operación no aprobada, bloquear el corte hasta corregir la política del entorno. |
| Instalaciones heredadas sin PDP o sin tenant | Inventariar rutas antes del cambio. Provisionar políticas y resolver de pertenencia. Validar acceso positivo antes de activar tráfico. Jamás volver a permitir por error. |
| Una respuesta 401 anterior al transporte pierde PRM | Probar el orden real de middleware con el proxy público y sin exclusión de agentes. |
| Los clientes de dispositivo pierden acceso al exigir recurso | Navigator 1.0 conserva el marcador simple cuando no hay recurso. Comprobar audiencia emitida por operación. Si el perfil no sirve, mantener desactivada esa operación delegada y usar autorización por código con recurso. |

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| navigator-auth | >=1.1.1,<2 | PDP público, OAuth, scopes y opt-in de claves. Conservar el extra passkey. |
| navigator-session | >=1.2.0 | Contrato de sesión de la plataforma. |
| navigator-api | 4.0.1 en el lock verificado | Comprobar integración conservando marcadores y extras. |

### Condiciones de despliegue y reversión

1. **Antes de la ventana**. Operaciones inventaría servicios y vistas que consumen
   `auth.clients`, incluidos NavigatorToolkit, FormDesigner y PostgreSQL. Comprobar
   dependencias de columnas retiradas, integridad de tenants y vista de usuarios.
   Inventariar clientes, grants, scopes y redirecciones sin exportar secretos al repo.
   Ejecutar únicamente `navauth self upgrade --check`. Inventariar pendientes,
   revisar cambios de checksum y ensayar la restauración en un entorno aislado.
   No aplicar migraciones en esta fase. Sin selección explícita se incluyen todos
   los conjuntos, incluido `oauth2/002`.
   Los enlaces Azure sin evidencia de tenant deben volver a vincularse para autenticar tokens
   de recurso Entra, y todo reemplazo propio de `api_keys_admin_access` debe permitir
   `apikey:rotate` a quien rote claves ajenas.
2. **Configuración**. Revisar fuera de Git `settings/settings.py` en cada entorno.
   Retirar `CYPHER_TYPE` heredado y el respaldo de `AUTH_TOKEN_SECRET` en
   `PARTNER_KEY`. Aprovisionar material independiente por backend habilitado.
   Verificar TokenAuth, TrocToken y APIKeyAuth aunque no estén activos localmente.
   No reactivar TrocToken v1. Confirmar política pública, revocación y emisores.
   Renombrar `ENABLE_AUDIT_LOG`, `AUDIT_*` y `OTEL_*` al prefijo `NAVAUTH_` (los nombres
   antiguos se ignoran) y fijar `AUTH_LOGIN_MAX_ATTEMPTS` si se quiere conservar 20
   (el valor por defecto baja a 10). Desplegar primero Argon2id en modo lectura en todos los
   nodos con `AUTH_PWD_ALGORITHM=pbkdf2_sha256` y cambiar a `argon2id` después; volver a una
   versión anterior a 1.1.0 bloquea a los usuarios ya migrados. Revisar las políticas con
   `conditions` (incluidas las de `policies/`): ahora se aplican en la decisión principal.
   Actualizar los clientes que dependan de las respuestas 401 o 412 del login por contraseña,
   que pasan a ser 403.
3. **Corte coordinado**. Solo tras ensayo y autorización operativa, dentro de la
   ventana, detener escrituras, crear el respaldo de corte y verificarlo. Abortar si falta
   cualquiera de estas garantías. Solo entonces ejecutar `navauth self upgrade`
   antes de arrancar 1.1.1. Confirmar `identity/010_api_keys_rotation.sql`
   e `identity/011_azure_identity_tenant.sql` incluso con los nuevos perfiles
   desactivados. Sin `011` el canje de Azure falla con 400. `oauth2/002` retira columnas
   e invalida credenciales previas. Recrear clientes en `auth.oauth_clients`,
   redistribuir identificadores, rotar claves necesarias y repetir consentimiento.
   Repetir el chequeo sin pendientes, probar login, MFA, aislamiento y revocación
   antes de abrir tráfico. Ver [guía de plataforma 1.0.0](https://github.com/phenobarbital/navigator-auth/blob/a668bae83a67b264613883fe803d11ed3218de47/docs/upgrade-1.0/plataforma.md).
4. **Abortar** ante cualquier acceso indebido, revocación sin comprobar, consumidor
   incompatible o prueba crítica fallida. Antes de migrar, volver a la imagen anterior.
   Tras aplicar cambios destructivos o ante estado parcial incierto, aislar tráfico,
   restaurar base e imágenes compatibles y reconciliar
   escrituras posteriores al respaldo. Revertir auth antes de session. Repetir pruebas.

## Decisions

```yaml
schema_version: 1
document_id: navigator-auth-1
entries:
  - id: navigator-delegated-access
    statement: AI-Parrot requires a Navigator-validated user, server-resolved tenant, resource-bound grant and PBAC decision for delegated agent access.
    relation: requires
    about: [auth, server]
    targets: [file:packages/ai-parrot-server/src/parrot/mcp/principal_guard.py, file:packages/ai-parrot-server/src/parrot/handlers/agent.py]
    rationale: La introspección de Navigator 1.0 solo sirve al mismo cliente confidencial y los scopes de un token no acreditan roles ni pertenencia.
    rejected_alternatives: ["Introspección con una identidad fija para todos los clientes públicos"]
    contradicts: []
    supersedes: []
```

## Consequences

<!-- decision-audit: input_digest=sha256:cc7b46536c119a871974ce2801c33670374b8d22236ec47cef4e4ac23f163740 evaluation_digest=sha256:7308d7e525b5b7b45d45f1ff85a2f0ca67d353e46eb36a8c676bee98756086d0 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, integrations, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: multi-tenant, navigator-auth, oauth2, pbac, websocket
- Targets resolved: 2/2
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "integrations",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 2,
    "targets_total": 2,
    "unmapped_tags": [
      "multi-tenant",
      "navigator-auth",
      "oauth2",
      "pbac",
      "websocket"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:7308d7e525b5b7b45d45f1ff85a2f0ca67d353e46eb36a8c676bee98756086d0",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:cc7b46536c119a871974ce2801c33670374b8d22236ec47cef4e4ac23f163740",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:64f6e72f1e10c1cf1d5d32c7b144f81aec15554062087a5adb14eb37ed06378a",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] ¿Qué sistema emite los tokens? Navigator. AI-Parrot consume el contexto validado y publica metadatos de recurso.
- [x] ¿Se ejecuta la migración con esta entrega? El informe separa preparación y corte coordinado. El cambio del repositorio no ejecuta la migración.
- [ ] **Seguridad y propietarios de despliegue**. Identificar excepciones autorizadas por ruta, método, rol y acción. Sin aprobación rige la lista vacía y no se amplían políticas.
- [ ] **Plataforma**. Confirmar emisores, URLs públicas, modos de tenant, IDs generados y perfiles de scopes propuestos por operación. Comprobar los tokens de dispositivo antes de habilitar cada operación.
- [ ] **Operaciones**. Adjuntar inventario de consumidores, ventana, prueba de restauración y ensayo 3LO antes del corte.

## 9. Design Research Cross-Check

Status: skipped (entrada directa mediante informe técnico, sin brainstorm o propuesta SDD aceptada ni entrevista completada).

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

## 10. Documentation

- **Policy**: required
- **Pages**
  - `wiki/security/auth/navigator-auth-1.md` — crear como guía de migración con matriz de permisos, orden de montaje, perfiles CLI/UI, ejemplo de descubrimiento y canje sin secretos, pruebas de humo y reversión de §7.
- **API modules** — `parrot.auth.pbac`, `parrot.handlers.navigator_access`, `parrot.mcp.agent_mount` y `parrot.core.ws_auth`.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-27 | Codex | Especificación inicial derivada del informe de compatibilidad. |
| 0.2 | 2026-12-29 | Codex | Revisión de aceptación para 1.1.1, corte coordinado, revocación por petición y turno, fixtures y selección de regresiones. |
| 0.3 | 2026-12-30 | Claude | Decisiones del propietario: identidad local canónica, clientes de dispositivo listados por el host y evidencia de cliente por recurso desde navigator-auth. |
