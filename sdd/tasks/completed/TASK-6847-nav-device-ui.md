# TASK-6847: Alinear el perfil de dispositivo del servidor y el SDK web

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

## Context

El servidor y el SDK web tienen valores de respaldo independientes que deben producir la misma solicitud. Ver §3 M8: Dispositivo y §5 AC 9.

## Scope

**Ladder**: R2 · reuses Opciones CLI y perfiles — verified: `packages/ai-parrot/src/parrot/cli/login.py:422` · est. 5 LOC

M8: Dispositivo · Valores predeterminados y ayuda · AC 9. La estimación corresponde al módulo completo.

- Usa default read en _AUTH_SDK_DEFAULT_SCOPE y DEFAULT_DEVICE_SCOPE. Conserva preferencia de opciones explícitas, perfiles anunciados, normalización, restricción HTTPS y prohibición de offline_access en dispositivo público.
- El servidor y la UI resuelven default read cuando procede y no añaden scopes a selecciones explícitas. Un perfil inválido permanece desactivado.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/src/parrot/server/ui/serving.py` | MODIFY | Unificar respaldo standalone y nativo |
| `packages/ai-parrot-server/tests/test_auth_sdk_serving.py` | MODIFY | Probar valores predeterminados y configurados |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts` | MODIFY | Alinear el respaldo del SDK |
| `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.test.ts` | MODIFY | Verificar precedencia en el SDK |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from navconfig import config  # packages/ai-parrot-server/src/parrot/server/ui/serving.py:26
from parrot.server.ui import serving  # packages/ai-parrot-server/tests/test_auth_sdk_serving.py:14
import pytest  # packages/ai-parrot-server/tests/test_auth_sdk_serving.py:11
```

```typescript
import { fetchPublicAuthConfig, resolveAuthConfig } from "./config";  // packages/ai-parrot-server/ui/src/lib/auth-sdk/config.test.ts:2
import { afterEach, describe, it, expect, vi } from "vitest";  // packages/ai-parrot-server/ui/src/lib/auth-sdk/config.test.ts:1
```

### Existing Signatures to Use

- `_AUTH_SDK_DEFAULT_SCOPE` · `packages/ai-parrot-server/src/parrot/server/ui/serving.py:401` — `_AUTH_SDK_DEFAULT_SCOPE = "read"`
- `_standalone_device_profile` · `packages/ai-parrot-server/src/parrot/server/ui/serving.py:554` — `def _standalone_device_profile(app: web.Application, secure_base: bool) -> dict[str, str] | None:`
- `_native_device_profile` · `packages/ai-parrot-server/src/parrot/server/ui/serving.py:565` — `def _native_device_profile(app: web.Application, secure_base: bool) -> dict[str, str] | None:`
- `_normalize_scope` · `packages/ai-parrot-server/src/parrot/server/ui/serving.py:542` — `def _normalize_scope(raw: str) -> str | None:`
- `TestConfigDocument.test_methods_follow_backends_and_upstream_intersection` · `packages/ai-parrot-server/tests/test_auth_sdk_serving.py:212` — `async def test_methods_follow_backends_and_upstream_intersection(self, fake_dist, aiohttp_client, monkeypatch):`
- `TestConfigDocument.test_scope_is_normalised_and_defaulted` · `packages/ai-parrot-server/tests/test_auth_sdk_serving.py:281` — `async def test_scope_is_normalised_and_defaulted(self, fake_dist, aiohttp_client, monkeypatch):`
- `TestConfigDocument.test_native_profile_published` · `packages/ai-parrot-server/tests/test_auth_sdk_serving.py:289` — `async def test_native_profile_published(self, fake_dist, aiohttp_client, monkeypatch):`
- `normalizeDevice(clientId: string | undefined, scope: string | undefined): DeviceProfile | null` — `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts:67`

### Does NOT Exist

- No hay una constante compartida automáticamente entre Python y TypeScript.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/src/parrot/server/ui/serving.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/tests/test_auth_sdk_serving.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/ui/src/lib/auth-sdk/config.test.ts",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/server/ui/serving.py#_AUTH_SDK_DEFAULT_SCOPE",
    "sym:packages/ai-parrot-server/src/parrot/server/ui/serving.py#_standalone_device_profile",
    "sym:packages/ai-parrot-server/src/parrot/server/ui/serving.py#_native_device_profile",
    "sym:packages/ai-parrot-server/src/parrot/server/ui/serving.py#_normalize_scope",
    "sym:packages/ai-parrot-server/tests/test_auth_sdk_serving.py#TestConfigDocument.test_methods_follow_backends_and_upstream_intersection",
    "sym:packages/ai-parrot-server/tests/test_auth_sdk_serving.py#TestConfigDocument.test_scope_is_normalised_and_defaulted",
    "sym:packages/ai-parrot-server/tests/test_auth_sdk_serving.py#TestConfigDocument.test_native_profile_published"
  ]
}
```

## Implementation Notes

Los perfiles de serving y del SDK se prueban con configuración local sin invocar la CLI.

Actualiza también la documentación del valor de respaldo de normalizeDevice. Conserva los valores explícitos read y read profile en las pruebas que comprueban precedencia.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Usa default read en _AUTH_SDK_DEFAULT_SCOPE y DEFAULT_DEVICE_SCOPE. Conserva preferencia de opciones explícitas, perfiles anunciados, normalización, restricción HTTPS y prohibición de offline_access en dispositivo público. Motivo — El servidor y el SDK web tienen valores de respaldo independientes que deben producir la misma solicitud.
2. Prueba el perfil nativo y standalone con y sin configuración y las opciones de la UI con Vitest. Mantén las muestras read explícitas. Comprueba ausencia de perfil si falta registro o ruta, sin cambiar login básico o MFA. Es la comprobación de AC 9.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot-server/src/parrot/server/ui/serving.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `_AUTH_SDK_DEFAULT_SCOPE = "read"` (verified: packages/ai-parrot-server/src/parrot/server/ui/serving.py:401)
_AUTH_SDK_DEFAULT_SCOPE = "default read"
# FILL IN: Unificar respaldo standalone y nativo [AC 9]
```

**Why** — El servidor y el SDK web tienen valores de respaldo independientes que deben producir la misma solicitud.

### `packages/ai-parrot-server/tests/test_auth_sdk_serving.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `class TestConfigDocument:` (verified: packages/ai-parrot-server/tests/test_auth_sdk_serving.py:178)
assert body["standaloneDevice"]["scope"] == "default read"
# Caso nativo independiente
assert body["nativeDevice"]["scope"] == "default read"
# FILL IN: Probar valores predeterminados y configurados [AC 9]
```

**Why** — El servidor y la UI resuelven default read cuando procede y no añaden scopes a selecciones explícitas. Un perfil inválido permanece desactivado.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts` (MODIFY)

```typescript
// occurrences: 1 (grep -Fxc, línea completa)
// UPDATE — `const DEFAULT_DEVICE_SCOPE = "read";` (verified: packages/ai-parrot-server/ui/src/lib/auth-sdk/config.ts:22)
const DEFAULT_DEVICE_SCOPE = "default read";
// FILL IN: Alinear el respaldo del SDK [AC 9]
```

**Why** — El servidor y el SDK web tienen valores de respaldo independientes que deben producir la misma solicitud.

### `packages/ai-parrot-server/ui/src/lib/auth-sdk/config.test.ts` (MODIFY)

```typescript
// occurrences: 1 (grep -Fxc, línea completa)
// UPDATE — `it("explicit device scope applies to the advertised client", () => {` (verified: packages/ai-parrot-server/ui/src/lib/auth-sdk/config.test.ts:68)
it("uses the registered device fallback", () => {
    const cfg = resolveAuthConfig({ apiBase: API, deviceClientId: "public-client" });
    expect(cfg.standaloneDevice?.scope).toBe("default read");
});
// FILL IN: Verificar precedencia en el SDK [AC 9]
```

**Why** — El servidor y la UI resuelven default read cuando procede y no añaden scopes a selecciones explícitas. Un perfil inválido permanece desactivado.

### FILL IN checklist

- [ ] `serving.py` — Unificar respaldo standalone y nativo (AC 9).
- [ ] `test_auth_sdk_serving.py` — Probar valores predeterminados y configurados (AC 9).
- [ ] `config.ts` — Alinear el respaldo del SDK (AC 9).
- [ ] `config.test.ts` — Verificar precedencia en el SDK (AC 9).

## Acceptance Criteria

- [ ] AC 9 — El servidor y la UI resuelven default read cuando procede y no añaden scopes a selecciones explícitas. Un perfil inválido permanece desactivado.
- [ ] AC 9 — Adjuntar el resultado de Vitest para `src/lib/auth-sdk/config.test.ts` desde el directorio de UI. Comprobar la inclusión efectiva de esa suite según §4 al validar el conjunto.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/test_auth_sdk_serving.py -q`
- `vitest run src/lib/auth-sdk/config.test.ts`

## Test Specification

Prueba el perfil nativo y standalone con y sin configuración y las opciones de la UI con Vitest. Mantén las muestras read explícitas. Comprueba ausencia de perfil si falta registro o ruta, sin cambiar login básico o MFA.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

Ejecuta Vitest desde packages/ai-parrot-server/ui con el binario local y pytest desde la raíz.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6847
- Feature: navigator-auth-1
- Implementation SHA: a5849acc2ca5b3ac99bf464748100b0aeda30342
- Closed at (UTC): 2026-12-29T18:22:59+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 2 · Duration: 399s · Tokens: n/a |
