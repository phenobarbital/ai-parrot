# TASK-6910: Admitir clientes de dispositivo listados en las rutas HTTP de agentes

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6909, TASK-6846
**Assigned-to**: unassigned
**Discovered-from**: `issue:b61844f4c23d`

## Context

El flujo de dispositivo de navigator-auth 1.1.1 no admite `resource`, así que sus tokens llevan `aud="user"` y
`navigator_request_identity` los rechaza con 401. La CLI y la UI no pueden usar ninguna ruta protegida. Ver §3 M8 y §5 AC 9.

Decisión del propietario (2026-12-30): admitirlos solo en HTTP de agentes, nunca en MCP, y solo para los `client_id`
que el host enumere. Los valores predeterminados siguen siendo `default read`.

## Scope

**Ladder**: R2 · reuses `navigator_request_identity` — verified: `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py:203` · est. 30 LOC

- Leer `PARROT_AUTH_DEVICE_CLIENTS` (NavConfig, `client_id` exactos separados por comas). Ausente o vacío no admite ninguno.
- Admitir un token OAuth cuyo `aud` sea exactamente la cadena `"user"` solo si su `client_id` validado está en la lista.
- Pasar esa lista únicamente desde `_admit_protected_action`. El valor predeterminado del parámetro es vacío, así MCP no cambia.
- Mantener sujeto, `client_id`, scopes, pertenencia y PBAC. `agent:chat` sigue exigiendo `write`.

**NOT in scope**: Cambiar los scopes predeterminados de CLI, servidor o SDK. Autorización de cliente por recurso
(`issue:5a354ef8d09f`, pendiente de una API de navigator-auth). `navigator_bearer_identity` y los servidores MCP.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py` | MODIFY | Lista de clientes y parámetro opcional |
| `packages/ai-parrot/src/parrot/cli/login.py` | MODIFY | Ayuda de `--scopes`: chat necesita `write` |
| `packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py` | MODIFY | Admisión, rechazo y scope insuficiente |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from navconfig import config  # packages/ai-parrot-server/src/parrot/handlers/navigator_access.py:9
from navigator_auth.scopes import enforce_scopes, request_token_scopes  # packages/ai-parrot-server/src/parrot/handlers/navigator_access.py:15
```

### Existing Signatures to Use

- `navigator_request_identity` · `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py:203` — `async def navigator_request_identity(`
- `_admit_protected_action` · `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py` — `async def _admit_protected_action(`
- `_resource_audience` · `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py:75` — `def _resource_audience(claims: object, resource: str | None) -> bool:`
- `login` · `packages/ai-parrot/src/parrot/cli/login.py` — `@click.option("--scopes", default=None, help="Space- or comma-separated scopes (default: default read).")`

### Does NOT Exist

- El token no indica que proceda del flujo de dispositivo. La lista admite cualquier token sin recurso de ese cliente, por
  lo que cada `client_id` listado debe ser un registro dedicado a dispositivo.
- navigator-auth 1.1.1 no acepta `resource` en `/oauth2/device_authorization`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-server/src/parrot/handlers/navigator_access.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/cli/login.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/navigator_access.py#navigator_request_identity",
    "sym:packages/ai-parrot-server/src/parrot/handlers/navigator_access.py#_admit_protected_action",
    "sym:packages/ai-parrot/src/parrot/cli/login.py#login"
  ]
}
```

## Implementation Notes

`enforce_scopes` ya responde 403 `insufficient_scope`. Comprobar que la respuesta nombra el scope que falta y no
sustituirla por otra. No registrar tokens ni la lista de clientes.

## Implementation Blueprint

### Steps (in order)

1. Añadir las pruebas y comprobar que el caso admitido falla con 401.
2. Añadir la lista y el parámetro, y pasarlo desde `_admit_protected_action`.
3. Actualizar la ayuda de `--scopes` y validar.

### `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py` (MODIFY)

```python
#: NavConfig key listing the exact client ids whose resource-less device tokens the agent HTTP routes accept.
_DEVICE_CLIENTS_KEY = "PARROT_AUTH_DEVICE_CLIENTS"


async def navigator_request_identity(
    request: web.Request,
    *,
    resource: str | None,
    channel: str,
    single_tenant: str | None = None,
    device_clients: frozenset[str] = frozenset(),
) -> PermissionContext:
    ...
            device = _value(claims, "aud") == "user" and client_id in device_clients
            if not device and (resource is None or not _resource_audience(claims, resource)):
                raise web.HTTPUnauthorized(reason="Navigator resource audience is invalid")
# FILL IN: lectura de la lista en _admit_protected_action, sin elementos vacíos, y docstring del parámetro [AC 9]
```

**Why** — La excepción es explícita, la decide el host y no alcanza a MCP porque su llamada no pasa la lista.

### `packages/ai-parrot/src/parrot/cli/login.py` (MODIFY)

```python
# FILL IN: ayuda de --scopes que indique que chatear requiere añadir write, sin cambiar DEFAULT_SCOPES [AC 9]
```

**Why** — Con el valor predeterminado de solo lectura el usuario debe saber qué pedir para chatear.

### `packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py` (MODIFY)

```python
@pytest.mark.asyncio
async def test_device_token_needs_a_listed_client(auth_harness: dict[str, object]) -> None:
    """A resource-less token passes only for a client the host listed."""
# FILL IN: casos de la especificación de pruebas [AC 4, AC 9]
```

**Why** — Fija que la lista vacía rechaza y que MCP no hereda la excepción.

### FILL IN checklist

- [ ] `navigator_access.py` — lectura de la lista y docstring (AC 9).
- [ ] `login.py` — ayuda de `--scopes` (AC 9).
- [ ] `test_navigator_auth_1.py` — casos admitidos y rechazados (AC 4, AC 9).

## Acceptance Criteria

- [ ] AC 9 — Un token con `aud="user"` de un cliente listado obtiene contexto en HTTP de agentes. Sin lista, o con otro cliente, da 401.
- [ ] AC 9 — Con `default read` se permite `agent:list` y `agent:chat` da 403 por scope insuficiente. Con `write` pasa a la decisión PBAC.
- [ ] AC 4 — Un cliente listado con audiencia de otro recurso, `app` o lista `["user"]` sigue dando 401.
- [ ] AC 6 — La llamada de MCP no pasa la lista y rechaza el mismo token.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py -q`

## Test Specification

Variar solo la lista, el cliente, la audiencia y los scopes. Probar los scopes con `authorize_protected_action`, porque
`navigator_request_identity` no conoce la acción. Repetir la suite existente de audiencias sin cambios.

## Agent Instructions

Trabaja en el worktree de FEAT-1089. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Cierra la tarea
con el flujo habitual. No cierres el issue: lo hace `/sdd-done`.

## Completion Note

- Task: TASK-6910
- Feature: navigator-auth-1
- Implementation SHA: 5125341e4963bc2dffc8a27d4963df160f1c282a
- Closed at (UTC): 2026-12-30T01:03:48+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
