# TASK-6848: Conservar resource en el canje del proveedor saliente

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

## Context

El descriptor puede incluir resource al autorizar, pero el canje no mantiene ese vínculo. Ver §3 M9: OAuth saliente y §5 AC 9.

## Scope

**Ladder**: R6 · reuses `_exchange_code` — verified: `packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py:190` · est. 5 LOC

M9: OAuth saliente · Propagar un parámetro del descriptor · AC 9. La estimación corresponde al módulo completo.

- Lee únicamente resource del mismo descriptor en _exchange_code. Si está presente valida URI absoluta sin fragmento y conserva el valor exacto al construir el formulario. Ante error falla antes de abrir la sesión HTTP.
- La petición al proveedor no recibe el Bearer entrante ni parámetros adicionales no autorizados. Un descriptor sin resource mantiene su cuerpo anterior. Un valor inválido no hace E/S.

**NOT in scope**: Modificar el emisor o la autenticación de entrada.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py` | MODIFY | Restringir el parámetro saliente al recurso declarado |
| `packages/ai-parrot/tests/unit/auth/test_oauth2_descriptor.py` | MODIFY | Interceptar el formulario del proveedor |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from typing import Any, Awaitable, Callable, Dict, List, Literal, Mapping, Optional, Sequence, Tuple, Union  # packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py:15
import pytest  # packages/ai-parrot/tests/unit/auth/test_oauth2_descriptor.py:3
from urllib.parse import urlsplit  # biblioteca estándar
from parrot.auth.oauth2.descriptor import StandardOAuth2Manager  # packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py:163
```

### Existing Signatures to Use

- `StandardOAuth2Manager._exchange_code` · `packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py:190` — `async def _exchange_code(self, code: str, code_verifier: Optional[str]) -> Dict[str, Any]:`
- `StandardOAuth2Manager.authorization_url_extra_params` · `packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py:186` — `def authorization_url_extra_params(self) -> Dict[str, str]:`
- `test_descriptor_validation_and_secrets_from_conf` · `packages/ai-parrot/tests/unit/auth/test_oauth2_descriptor.py:20` — `def test_descriptor_validation_and_secrets_from_conf():`

### Does NOT Exist

- extra_authorize_params no se transfiere automáticamente al formulario del canje.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/auth/test_oauth2_descriptor.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py#StandardOAuth2Manager._exchange_code",
    "sym:packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py#StandardOAuth2Manager.authorization_url_extra_params",
    "sym:packages/ai-parrot/tests/unit/auth/test_oauth2_descriptor.py#test_descriptor_validation_and_secrets_from_conf"
  ]
}
```

## Implementation Notes

El canje del descriptor se ejercita con un proveedor simulado, independiente de la entrada MCP.

Valida antes de iniciar la sesión aiohttp. Conserva exactamente los parámetros previos ante ausencia del recurso. No copies el resto de parámetros de autorización al canje ni uses credenciales de otro usuario.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Lee únicamente resource del mismo descriptor en _exchange_code. Si está presente valida URI absoluta sin fragmento y conserva el valor exacto al construir el formulario. Ante error falla antes de abrir la sesión HTTP. Motivo — El descriptor puede incluir resource al autorizar, pero el canje no mantiene ese vínculo.
2. Intercepta el POST con dobles locales y verifica coincidencia byte a byte, ausencia del campo, valor vacío, URI relativa, fragmento y parámetros ajenos. Conserva verifier, secreto condicional, CSRF, PKCE y credenciales separadas por identidad. Es la comprobación de AC 9.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `async def _exchange_code(self, code: str, code_verifier: Optional[str]) -> Dict[str, Any]:` (verified: packages/ai-parrot/src/parrot/auth/oauth2/descriptor.py:190)
async def _exchange_code(self, code: str, code_verifier: Optional[str]) -> Dict[str, Any]:
    """Enviar el mismo resource del descriptor validado si se configuró. Propagar fallos del canje."""
# FILL IN: Restringir el parámetro saliente al recurso declarado [AC 9]
```

**Why** — El descriptor puede incluir resource al autorizar, pero el canje no mantiene ese vínculo.

### `packages/ai-parrot/tests/unit/auth/test_oauth2_descriptor.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `def test_descriptor_validation_and_secrets_from_conf():` (verified: packages/ai-parrot/tests/unit/auth/test_oauth2_descriptor.py:20)
async def test_exchange_preserves_resource() -> None:
    """Comparar autorización y formulario sin tráfico real."""
# FILL IN: Interceptar el formulario del proveedor [AC 9]
```

**Why** — La petición al proveedor no recibe el Bearer entrante ni parámetros adicionales no autorizados. Un descriptor sin resource mantiene su cuerpo anterior. Un valor inválido no hace E/S.

### FILL IN checklist

- [ ] `descriptor.py` — Restringir el parámetro saliente al recurso declarado (AC 9).
- [ ] `test_oauth2_descriptor.py` — Interceptar el formulario del proveedor (AC 9).

## Acceptance Criteria

- [ ] AC 9 — La petición al proveedor no recibe el Bearer entrante ni parámetros adicionales no autorizados. Un descriptor sin resource mantiene su cuerpo anterior. Un valor inválido no hace E/S.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/auth/test_oauth2_descriptor.py -q`

## Test Specification

Intercepta el POST con dobles locales y verifica coincidencia byte a byte, ausencia del campo, valor vacío, URI relativa, fragmento y parámetros ajenos. Conserva verifier, secreto condicional, CSRF, PKCE y credenciales separadas por identidad.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6848
- Feature: navigator-auth-1
- Implementation SHA: 626ad0a2de98ff9e0f9c8511fd361c9896b2ad86
- Closed at (UTC): 2026-12-29T18:23:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 365s · Tokens: n/a |
