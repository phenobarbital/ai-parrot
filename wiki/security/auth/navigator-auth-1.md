---
title: Migración a navigator-auth 1.1.1
summary: Configuración, límites de acceso, comprobaciones y reversión de AI-Parrot.
---

# Migración a navigator-auth 1.1.1

## Purpose

Esta guía cubre `navigator-auth[passkey]>=1.1.1,<2` y `navigator-session>=1.2.0`.
**Mantener desactivada la delegación pública** hasta que el emisor compruebe la concesión del cliente
para cada recurso y se verifique su revocación en el entorno. En navigator-auth 1.1.1 un cliente
puede solicitar una audiencia sin acreditar esa concesión. El seguimiento está en FEAT-152 de
navigator-auth e `issue:5a354ef8d09f` de AI-Parrot. Las pruebas locales simulan emisión y almacenamiento.

## Public API

- [setup_pbac](ref:parrot.auth.pbac) comparte el evaluador del PDP de la aplicación.
- [guard_navigator_credentials y navigator_request_identity](ref:parrot.handlers.navigator_access) validan transporte e identidad.
- [protected_dispatch](ref:parrot.tools.manager) vincula el permiso de ejecución a cada turno.
- [AgentMCPMount](ref:parrot.mcp.agent_mount) registra los transportes y sus metadatos de recurso protegido (PRM).
- [TokenValidator](ref:parrot.core.ws_auth) valida con el IdP activo y la petición de la conexión.
- [StandardOAuth2Manager](ref:parrot.auth.oauth2.descriptor) conserva el recurso durante el canje saliente.

## Configuration & Parameters

Registrar `guard_navigator_credentials` antes de `AuthHandler.setup(app)`. Configurar el resolver de
pertenencia y el PDP antes de servir tráfico. Comprobar el evaluador compartido al instalar
`BotManager` y pasar el resolver PBAC al montaje MCP. Excluir únicamente el GET de cada PRM
dentro de esos montajes. Revisar por separado las exclusiones de A2A, MS Agent SDK y MCP autónomo.

| Superficie | Scopes OAuth además del mínimo del emisor | Política y límites |
|---|---|---|
| Catálogos HTTP | `read` | `agent:list` o `tool:list` por elemento |
| Conversación, reanudación, voz HTTP y streaming | `write` | `agent:chat` y `tool:execute` por herramienta, incluidas las integradas |
| Métodos de gestión, p. ej. `shutdown` o `refresh_data` | `write` | `agent:configure`. Los métodos propios de conversación siguen con `agent:chat` |
| MCP de agente y agregado | `read` para lectura, `read write` para anunciar herramientas, `write` para invocarlas | PBAC del agente y de la herramienta en cada llamada, incluso sin listado |
| WebSocket de usuario y voz | Credencial propia de Navigator | Usar la petición de la conexión. En voz con subprotocolo `jwt` devolver solo su nombre. Rechazar delegación, máquinas y suplantación |

El mínimo habitual es `default`. Revisar `OAUTH_UNDECLARED_HANDLER_SCOPES`, `OAUTH_SCOPES`,
`OAUTH_ALLOW_PUBLIC_CLIENTS`, el emisor de descubrimiento `AUTH_ISSUER_URL` y el emisor JWT
`AUTH_TOKEN_ISSUER`. Una sesión propia conserva los controles de tenant, MFA, CSRF y PBAC.
Los scopes nunca conceden roles. Usar `first_party_only()` en operaciones reservadas al titular.
La lista técnica `TECHNICAL_APIKEY_ROUTES` está vacía. Una excepción requiere nombre de ruta,
verbo, marcador y backend de claves activos. Rechazar claves en URL y credenciales mezcladas.
AI-Parrot no habilita los marcadores `allow_basic_apikeys`, `AllowBasicAPIKeysMixin` ni
`allow_entra_bearer` en sus rutas.

Si se deniega una herramienta durante un turno protegido, el bot descarta la respuesta parcial.
No guarda el turno en el historial, no lo publica y no registra una respuesta completada en la
memoria del agente. Los fragmentos ya enviados y los efectos de acciones anteriores permanecen.

Cada pausa de aprobación humana (HITL) conserva el tenant autorizado por el servidor. Para recuperar
el catálogo y reanudar la interacción deben coincidir el tenant, el usuario, la sesión, el agente
y la interacción. Las pausas antiguas sin tenant devuelven 403. Antes del despliegue conviene
resolverlas o avisar a los usuarios de que tendrán que iniciar otro turno.

## Usage Examples

En un entorno de ensayo con clientes exclusivos de dispositivo, configurar por separado los perfiles.
La lista `PARROT_AUTH_DEVICE_CLIENTS` está vacía por defecto. Solo admite el marcador simple
`aud="user"` en HTTP de agentes para esos identificadores. No se aplica a MCP. La CLI y la interfaz
solicitan `default read` por defecto. Añadir `write` únicamente a los perfiles que vayan a conversar.

```dotenv
PARROT_AUTH_RESOURCE_URL=https://agents.example/api
PARROT_AUTH_DEVICE_CLIENTS=cli-device,web-device,native-device
PARROT_AUTH_DEVICE_CLIENT_ID=web-device
PARROT_AUTH_DEVICE_SCOPE=default read write
PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID=native-device
PARROT_AUTH_NATIVE_DEVICE_SCOPE=default read
```

```bash
parrot login --server https://agents.example --client-id cli-device --scopes "default read write"
```

Para el perfil `AuthMethod.BEARER` de Navigator, fijar `resource_server_url=https://agents.example/mcp`.
Un prefijo de proxy externo se incluye una sola vez. Comprobar el enlace `resource_metadata`
de cada 401 incluso si lo originó Navigator.

| Recurso anunciado | GET público |
|---|---|
| `https://agents.example/mcp/agents/probe` | `/mcp/agents/probe/.well-known/oauth-protected-resource` |
| `https://agents.example/mcp` | `/mcp/.well-known/oauth-protected-resource` |

En el ensayo 3LO usar dos clientes públicos con retorno exacto, PKCE S256 y `state` de un uso.
Vincular al intento el mismo `resource` en PRM, autorización y canje. Para un proveedor saliente,
configurar en el descriptor `extra_authorize_params={"resource": "https://agents.example/mcp"}`.
Verificar firma, emisor, vigencia, usuario, cliente, generación, `jti` y audiencia con `user` y el
recurso exacto. Probar también el rechazo del otro recurso, un cliente sin concesión y un tenant
ajeno. Reutilizar la sesión tras revocar el token y exigir 401 con PRM y cero efectos nuevos.
Con `OAUTH2_EXTERNAL` verificar la audiencia configurada del proveedor y una introspección por
petición aun con sesión abierta. Dos llamadas, primero activa y luego revocada, deben producir dos
consultas y una ejecución. Repetir con el proveedor caído. Registrar resultados sin credenciales.

## Gotchas

### Preparación sin escrituras

1. Inventariar consumidores de `auth.clients`, vistas PostgreSQL, NavigatorToolkit, FormDesigner,
   columnas retiradas, tenants, clientes, redirecciones y permisos. Ejecutar solo
   `navauth self upgrade --check`. Revisar pendientes y checksums. Ensayar la restauración aislada.
2. Retirar `CYPHER_TYPE` y el respaldo de `AUTH_TOKEN_SECRET` en `PARTNER_KEY`. Separar claves de
   TokenAuth, APIKeyAuth y TrocToken. Nunca reactivar TrocToken v1. Migrar `ENABLE_AUDIT_LOG`,
   `AUDIT_*` y `OTEL_*` al prefijo `NAVAUTH_`. Revisar `AUTH_LOGIN_MAX_ATTEMPTS` (10 por defecto)
   y clientes de login que esperen 401 o 412 en lugar de 403.
3. Probar las políticas con `conditions`, `defaults` y `superusers` por URI, acción y rol permitido
   y denegado. Comparar `/api/v1/user_identity*` y `/api/v1/user/identities*`. Reservar la baja de
   OTP a `security_admin` si se autoriza. Revisar `clients_admin_access` con ClientManager y exigir
   `apikey:rotate` para rotar claves ajenas en `api_keys_admin_access`.
4. Preparar primero todos los nodos para leer Argon2id con `AUTH_PWD_ALGORITHM=pbkdf2_sha256`.
   Solo después cambiar la escritura a `argon2id`. Una imagen anterior a 1.1.0 impide el acceso
   de usuarios ya convertidos. El historial SSO se busca por el identificador local de Navigator.
   El historial guardado bajo el identificador del proveedor requiere una migración aparte.

### Corte autorizado y reversión

Dentro de la ventana autorizada, confirmar el ensayo de restauración, detener escrituras y verificar
el respaldo de corte. Abortar si falta una garantía. Solo entonces ejecutar `navauth self upgrade`
antes de arrancar 1.1.1. Sin selección explícita se aplican todos los conjuntos. Confirmar
`identity/010_api_keys_rotation.sql` e `identity/011_azure_identity_tenant.sql`. Revincular cuentas
Azure sin evidencia del tenant. La migración destructiva `oauth2/002` retira columnas e invalida
credenciales. Recrear clientes en `auth.oauth_clients`, redistribuir identificadores, rotar claves
y repetir consentimiento. Verificar que no quedan pendientes y probar login, MFA, aislamiento
y revocación antes de abrir tráfico.

Abortar ante permisos inesperados, incompatibilidades o validación incompleta. Antes de migrar,
recuperar la imagen previa. Tras una migración destructiva o parcial, aislar tráfico y restaurar
conjuntamente base de datos e imágenes compatibles. Revertir auth antes de session, reconciliar
escrituras posteriores al respaldo y repetir las pruebas.

## Related

- [Conexiones OAuth](delegated-auth-web-deployment.md)
