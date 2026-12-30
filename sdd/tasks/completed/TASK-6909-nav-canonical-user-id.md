# TASK-6909: Usar el user_id local de Navigator como identidad canónica

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6826, TASK-6827, TASK-6830, TASK-6838
**Assigned-to**: unassigned
**Discovered-from**: `issue:fb0475cfb6dd`

## Context

Los backends externos (Azure y otros) publican `user.id` con el identificador del proveedor y `user.user_id` con el
usuario local (`navigator_auth/backends/external.py:1403-1413`). `resolve_user_id` y `_request_user_id` prefieren `id`,
por lo que la comparación con `session["user_id"]` responde 401 a todo usuario SSO. Ver §3 M3 y §5 AC 4.

Decisión del propietario (2026-12-30): el `user_id` local es canónico en todo el sistema, también para el historial.
`threads.py`, `artifacts.py`, `chat_interaction.py`, `semantic.py` y `ui_surfaces.py` ya lo prefieren.

## Scope

**Ladder**: R2 · reuses `resolve_user_id` — verified: `packages/ai-parrot/src/parrot/auth/session_identity.py:92` · est. 15 LOC

- Anteponer `user_id` a `id` en `_IDENTITY_ID_ATTRS` y actualizar las docstrings del módulo y de `resolve_user_id`.
- Hacer que `_request_user_id` siga el mismo orden (`user_id`, `id`, `userid`, `username`).
- Conservar las comparaciones estrictas entre sesión, petición, Bearer y `RequestScope`. No aceptar "cualquiera coincide".

**NOT in scope**: Migrar historial. El guardado con el id del proveedor deja de encontrarse para usuarios SSO. La guía
de TASK-6849 debe avisarlo. No ejecutar ni escribir ninguna migración.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/auth/session_identity.py` | MODIFY | Orden canónico de atributos y docstrings |
| `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py` | MODIFY | Mismo orden en `_request_user_id` |
| `packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py` | MODIFY | Regresión SSO y sujeto contradictorio |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from parrot.auth.session_identity import resolve_user_id  # packages/ai-parrot-server/src/parrot/handlers/scope.py:12
from parrot.handlers.scope import RequestScope  # packages/ai-parrot-server/src/parrot/handlers/navigator_access.py:24
```

### Existing Signatures to Use

- `resolve_user_id` · `packages/ai-parrot/src/parrot/auth/session_identity.py:92` — `def resolve_user_id(request: Any, session: Any = None) -> str | None:`
- `_request_user_id` · `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py:92` — `def _request_user_id(request: web.Request) -> str | None:`

### Does NOT Exist

- No hay un id local en `Identity` si falta `user_id`. En ese caso se conserva `id` como respaldo.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/auth/session_identity.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/navigator_access.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/session_identity.py#resolve_user_id",
    "sym:packages/ai-parrot-server/src/parrot/handlers/navigator_access.py#_request_user_id"
  ]
}
```

## Implementation Notes

`resolve_user_id` clava caché, límites de uso, ámbito e historial. Revisar sus consumidores antes de editar
(`wikitoolkit symbols blast resolve_user_id`). No registrar tokens ni identificadores del proveedor.

## Implementation Blueprint

### Steps (in order)

1. Añadir primero la regresión y comprobar que falla con 401.
2. Aplicar los dos cambios de orden.
3. Ejecutar la validación y las pruebas existentes de `resolve_user_id`.

### `packages/ai-parrot/src/parrot/auth/session_identity.py` (MODIFY)

```python
_IDENTITY_ID_ATTRS: tuple[str, ...] = ("user_id", "id", "userid", "object_id", "upn", "username")
# FILL IN: docstrings que hoy describen `Identity.id` como campo canónico [AC 4]
```

**Why** — `id` pertenece al proveedor en los backends externos. `user_id` es el usuario local en ambos casos.

### `packages/ai-parrot-server/src/parrot/handlers/navigator_access.py` (MODIFY)

```python
    for name in ("user_id", "id", "userid", "username"):
```

**Why** — El sujeto de la petición debe compararse en el mismo espacio de identificadores que la sesión.

### `packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py` (MODIFY)

```python
@pytest.mark.asyncio
async def test_sso_identity_uses_the_local_user_id(auth_harness: dict[str, object]) -> None:
    """An external account id on user.id never replaces the local Navigator user id."""
# FILL IN: cookie y Bearer con user.id del proveedor y user.user_id local; user_id contradictorio da 401 [AC 4]
```

**Why** — Reproduce el 401 de `issue:fb0475cfb6dd` sin depender de un IdP real.

### FILL IN checklist

- [ ] `session_identity.py` — docstrings coherentes con el nuevo orden (AC 4).
- [ ] `test_navigator_auth_1.py` — casos SSO por cookie y Bearer, y sujeto contradictorio (AC 4).

## Acceptance Criteria

- [ ] AC 4 — Un usuario SSO con `user.id` del proveedor y `user.user_id` local obtiene contexto con el id local, por cookie y por Bearer.
- [ ] AC 4 — `resolve_user_id` devuelve el id local para ese usuario y `id` cuando no existe `user_id`.
- [ ] AC 4 — Un `user.user_id` distinto del de la sesión sigue dando 401, aunque `user.id` coincida.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_navigator_auth_1.py -q`

## Test Specification

Probar `resolve_user_id` directamente y a través de `navigator_request_identity`. El doble `_Request` solo fija
`user.id`, por lo que la prueba debe asignar un `SimpleNamespace` con ambos campos.

## Agent Instructions

Trabaja en el worktree de FEAT-1089. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Cierra la tarea
con el flujo habitual. No cierres el issue: lo hace `/sdd-done`.

## Completion Note

- Task: TASK-6909
- Feature: navigator-auth-1
- Implementation SHA: ede7369e4b1d9d2e99a14ca3227787fb80ebe2cf
- Closed at (UTC): 2026-12-30T00:57:47+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
