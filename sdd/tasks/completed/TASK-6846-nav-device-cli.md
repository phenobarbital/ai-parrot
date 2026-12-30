# TASK-6846: Alinear scopes y ayuda del cliente CLI

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Los scopes predeterminados incluyen openid y omiten el mínimo default esperado por rutas sin declaración. Ver §3 M8: Dispositivo y §5 AC 9.

## Scope

**Ladder**: R2 · reuses Opciones CLI y perfiles — verified: `packages/ai-parrot/src/parrot/cli/login.py:422` · est. 5 LOC

M8: Dispositivo · Valores predeterminados y ayuda · AC 9. La estimación corresponde al módulo completo.

- Fija DEFAULT_SCOPES en default y read y actualiza la ayuda de --scopes. Mantén --client-id, PARROT_CLI_CLIENT_ID y la selección explícita sin ampliar grants ni solicitar offline_access automáticamente.
- La solicitud por defecto es default read. La configuración explícita manda y el registro local conserva solo read cuando se pide default read y el proveedor concede únicamente read. El token de dispositivo no sustituye al 3LO con audiencia de recurso.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/cli/login.py` | MODIFY | Cambiar valor de respaldo y ayuda de Click |
| `packages/ai-parrot/tests/cli/test_login.py` | MODIFY | Comprobar solicitud y scopes concedidos |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
import click  # packages/ai-parrot/src/parrot/cli/login.py:24
from parrot.cli import login as login_module  # packages/ai-parrot/tests/cli/test_login.py:14
import pytest  # packages/ai-parrot/tests/cli/test_login.py:9
from click.testing import CliRunner  # packages/ai-parrot/tests/cli/test_login.py:10
```

### Existing Signatures to Use

- `login` · `packages/ai-parrot/src/parrot/cli/login.py:431` — `def login(server: str, client_id: str, scopes: Optional[str], no_browser: bool, allow_insecure_http: bool) -> None:`
- `DEFAULT_SCOPES` · `packages/ai-parrot/src/parrot/cli/login.py:38` — `DEFAULT_SCOPES = ("openid", "profile", "email")`
- `_login_flow` · `packages/ai-parrot/src/parrot/cli/login.py:330` — `async def _login_flow(server: str, client_id: str, scopes: List[str], open_browser: bool) -> LoginRecord:`
- `_FakeAuthorizationServer.post` · `packages/ai-parrot/tests/cli/test_login.py:72` — `def post(self, url: str, data: Dict[str, str]) -> _FakeResponse:`
- `test_login_device_grant_happy_path` · `packages/ai-parrot/tests/cli/test_login.py:201` — `def test_login_device_grant_happy_path(monkeypatch, tmp_path):`
- `_FakeAuthorizationServer.__init__` · `packages/ai-parrot/tests/cli/test_login.py:43` — `def __init__(self) -> None:`

### Does NOT Exist

- El alias parrot-cli no garantiza un cliente registrado y openid no es universal.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/cli/login.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/cli/test_login.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/cli/login.py#login",
    "sym:packages/ai-parrot/src/parrot/cli/login.py#DEFAULT_SCOPES",
    "sym:packages/ai-parrot/src/parrot/cli/login.py#_login_flow",
    "sym:packages/ai-parrot/tests/cli/test_login.py#_FakeAuthorizationServer.post",
    "sym:packages/ai-parrot/tests/cli/test_login.py#test_login_device_grant_happy_path",
    "sym:packages/ai-parrot/tests/cli/test_login.py#_FakeAuthorizationServer.__init__"
  ]
}
```

## Delegation Contract

```json
{
  "schema_version": 1,
  "task_id": "TASK-6846",
  "spec_path": "sdd/specs/navigator-auth-1.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/cli/login.py",
      "action": "modify",
      "expected_sha256": "b46ae4a12966506f3b6fdfa61d4632fbe398f7e6b024ad45666520f3b3e4f455",
      "planned_changes": "Ajusta únicamente DEFAULT_SCOPES y el texto de ayuda de --scopes en el comando login.",
      "blocks": [
        "cli-default"
      ]
    },
    {
      "path": "packages/ai-parrot/tests/cli/test_login.py",
      "action": "modify",
      "expected_sha256": "4ac073429d07e812d6f583f0f27d61e71fe30d2612ece2753cd47b6286a90e07",
      "planned_changes": "Actualiza el proveedor simulado y parametriza la prueba de dispositivo para el valor predeterminado, los argumentos explícitos y el rechazo de scope.",
      "blocks": [
        "cli-tests"
      ]
    }
  ],
  "references": [],
  "implementation_blocks": [
    "cli-default",
    "cli-tests"
  ],
  "acceptance_criteria": [
    "La solicitud por defecto es default read. La configuración explícita manda y el registro local conserva solo read cuando se pide default read y el proveedor concede únicamente read. El token de dispositivo no sustituye al 3LO con audiencia de recurso."
  ],
  "validation_commands": [
    [
      "pytest",
      "packages/ai-parrot/tests/cli/test_login.py",
      "-q"
    ]
  ]
}
```

```python id=cli-default
# Reemplazar la constante y la opción homónima en sus ubicaciones actuales.
DEFAULT_SCOPES = ("default", "read")
@click.option("--scopes", default=None, help="Space- or comma-separated scopes (default: default read).")
```

```python id=cli-tests
# Inicializar en _FakeAuthorizationServer.__init__ y sobrescribir por escenario.
self.expected_client = "parrot-cli"
self.expected_scope = "default read"
self.granted_scope = "default read"
self.reject_scope = False
# En post para dispositivo, validar ambos campos y conservar las comprobaciones PKCE.
assert data["client_id"] == self.expected_client
assert data["scope"] == self.expected_scope
if self.reject_scope:
    return _FakeResponse(400, {"error": "invalid_scope"})
# En el canje comprobar self.expected_client y responder con self.granted_scope en scope.
# En test_login_device_grant_happy_path usar los casos siguientes, sin cambiar refresh ni logout.
# 1. Sin opciones, guardar ["default", "read"] y verificar PKCE y polling.
# 2. PARROT_CLI_CLIENT_ID=registered-client, --scopes read, pedir y conceder read, guardar solo ["read"].
# 3. Activar reject_scope. Verificar una solicitud, salida 2 y ausencia de archivo de login.
# 4. Solicitar default read, conceder solo read y comprobar saved.scopes == ["read"].
```

## Implementation Notes

El formulario Click y el proveedor simulado se verifican sin servidor UI.

Prueba por separado el valor de respaldo y --scopes explícito usando el servidor falso. Evita imponer el respaldo al token concedido por el proveedor. No uses parrot-cli como identificador de despliegue.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Fija DEFAULT_SCOPES en default y read y actualiza la ayuda de --scopes. Mantén --client-id, PARROT_CLI_CLIENT_ID y la selección explícita sin ampliar grants ni solicitar offline_access automáticamente. Motivo — Los scopes predeterminados incluyen openid y omiten el mínimo default esperado por rutas sin declaración.
2. Ajusta el proveedor simulado y prueba el formulario de dispositivo, PKCE S256, selección explícita de identificador generado, respuesta de scope limitado e invalid_scope. Comprueba que no hay reintento con permisos mayores. Es la comprobación de AC 9.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot/src/parrot/cli/login.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `DEFAULT_SCOPES = ("openid", "profile", "email")` (verified: packages/ai-parrot/src/parrot/cli/login.py:38)
DEFAULT_SCOPES = ("default", "read")
# Ayuda de --scopes: Space- or comma-separated scopes (default: default read).
# FILL IN: Cambiar valor de respaldo y ayuda de Click [AC 9]
```

**Why** — Los scopes predeterminados incluyen openid y omiten el mínimo default esperado por rutas sin declaración.

### `packages/ai-parrot/tests/cli/test_login.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `def test_login_device_grant_happy_path(monkeypatch, tmp_path):` (verified: packages/ai-parrot/tests/cli/test_login.py:201)
assert data["scope"] == self.expected_scope
assert data["code_challenge_method"] == "S256"
# FILL IN: Comprobar solicitud y scopes concedidos [AC 9]
```

**Why** — La solicitud por defecto es default read. La configuración explícita manda y el registro local conserva solo read cuando se pide default read y el proveedor concede únicamente read. El token de dispositivo no sustituye al 3LO con audiencia de recurso.

### FILL IN checklist

- [ ] `login.py` — Cambiar valor de respaldo y ayuda de Click (AC 9).
- [ ] `test_login.py` — Comprobar solicitud y scopes concedidos (AC 9).

## Acceptance Criteria

- [ ] AC 9 — La solicitud por defecto es default read. La configuración explícita manda y el registro local conserva solo read cuando se pide default read y el proveedor concede únicamente read. El token de dispositivo no sustituye al 3LO con audiencia de recurso.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot/tests/cli/test_login.py -q`

## Test Specification

Configura por separado solicitud y concesión en el proveedor. En el caso reducido comprueba que LoginStore persiste solo read después de pedir default read.

Ajusta el proveedor simulado y prueba el formulario de dispositivo, PKCE S256, selección explícita de identificador generado, respuesta de scope limitado e invalid_scope. Comprueba que no hay reintento con permisos mayores.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6846
- Feature: navigator-auth-1
- Implementation SHA: 27a7c51979c9d1878710a8fdb01db781e4da5f5b
- Closed at (UTC): 2026-12-29T18:05:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 174s · Tokens: n/a |
