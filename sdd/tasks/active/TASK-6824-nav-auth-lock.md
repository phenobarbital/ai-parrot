# TASK-6824: Alinear manifiestos y lock

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

## Context

El entorno local y uv.lock resuelven versiones distintas. La instalación limpia debe funcionar sin rutas editables a otros proyectos. Ver §3 M1: Dependencias y §5 AC 1.

## Scope

**Ladder**: R2 · reuses Restricciones existentes — verified: `pyproject.toml:199` · est. 5 LOC

M1: Dependencias · Ajustar manifiestos y regenerar lock · AC 1. La estimación corresponde al módulo completo.

- Ajusta los límites de raíz, core, servidor y FormDesigner. Conserva los marcadores de plataforma de navigator-api y el extra passkey. Regenera el lock desde un checkout desechable y revisa cambios transitivos.
- Auth 1.x, session >=1.2.0 y API 4.0.1 reproducibles. Ninguna referencia local, secreto o actualización ajena en el lock.
- El piso de navigator-auth es 1.1.1 en los cuatro manifiestos: excluye 1.0.x (inyección SQL previa a la autenticación) e incluye FEAT-144.

**NOT in scope**: Migrar esquemas, cambiar el entorno compartido o editar políticas.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `pyproject.toml` | MODIFY | Actualizar restricciones del workspace |
| `packages/ai-parrot/pyproject.toml` | MODIFY | Alinear los límites del núcleo |
| `packages/ai-parrot-server/pyproject.toml` | MODIFY | Mantener el extra passkey y limitar auth a 1.x |
| `packages/parrot-formdesigner/pyproject.toml` | MODIFY | Actualizar la dependencia de formularios |
| `uv.lock` | MODIFY | Regenerar y comprobar resolución |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Sin imports nuevos. Usar los manifiestos ya declarados en §6.

### Existing Signatures to Use

- `pyproject.toml:199` — `"navigator-auth>=0.28.8",`
- `packages/ai-parrot/pyproject.toml:116` — `"navigator-auth>=0.29.6",`
- `packages/ai-parrot-server/pyproject.toml:99` — `"navigator-auth[passkey]>=0.28.9",`
- `packages/parrot-formdesigner/pyproject.toml:43` — `"navigator-auth>=0.28.0",  # FEAT-241 API; 0.28.0 builds on Python 3.13+`
- `uv.lock:8986` — `name = "navigator-auth"`

### Does NOT Exist

- No existe un único manifiesto que fije los cuatro consumidores.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "pyproject.toml",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/pyproject.toml",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/pyproject.toml",
      "action": "MODIFY"
    },
    {
      "path": "packages/parrot-formdesigner/pyproject.toml",
      "action": "MODIFY"
    },
    {
      "path": "uv.lock",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Exclusiva por el resolvedor global de uv, los manifiestos compartidos y uv.lock.

Mantén navigator-api 4.0.1. La prueba de instalación se realiza con una copia desechable y entorno propio, sin ejecutar uv sync en un worktree ni en el checkout compartido.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Ajusta los límites de raíz, core, servidor y FormDesigner. Conserva los marcadores de plataforma de navigator-api y el extra passkey. Regenera el lock desde un checkout desechable y revisa cambios transitivos. Motivo — El entorno local y uv.lock resuelven versiones distintas. La instalación limpia debe funcionar sin rutas editables a otros proyectos.
2. Compara uv lock --check con una instalación congelada en un entorno temporal separado, incluida ai-parrot-server[passkey]. Importa las tres distribuciones consumidoras y registra versiones sin alterar la .venv compartida. Es la comprobación de AC 1.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `pyproject.toml` (MODIFY)

```toml
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `"navigator-auth>=0.28.8",` (verified: pyproject.toml:199)
"navigator-auth>=1.1.1,<2",
"navigator-session>=1.2.0",
# FILL IN: Actualizar restricciones del workspace [AC 1]
```

**Why** — El entorno local y uv.lock resuelven versiones distintas. La instalación limpia debe funcionar sin rutas editables a otros proyectos.

### `packages/ai-parrot/pyproject.toml` (MODIFY)

```toml
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `"navigator-auth>=0.29.6",` (verified: packages/ai-parrot/pyproject.toml:116)
"navigator-auth>=1.1.1,<2",
"navigator-session>=1.2.0",
# FILL IN: Alinear los límites del núcleo [AC 1]
```

**Why** — El entorno local y uv.lock resuelven versiones distintas. La instalación limpia debe funcionar sin rutas editables a otros proyectos.

### `packages/ai-parrot-server/pyproject.toml` (MODIFY)

```toml
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `"navigator-auth[passkey]>=0.28.9",` (verified: packages/ai-parrot-server/pyproject.toml:99)
"navigator-auth[passkey]>=1.1.1,<2",
# FILL IN: Mantener el extra passkey y limitar auth a 1.x [AC 1]
```

**Why** — El entorno local y uv.lock resuelven versiones distintas. La instalación limpia debe funcionar sin rutas editables a otros proyectos.

### `packages/parrot-formdesigner/pyproject.toml` (MODIFY)

```toml
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `"navigator-auth>=0.28.0",  # FEAT-241 API; 0.28.0 builds on Python 3.13+` (verified: packages/parrot-formdesigner/pyproject.toml:43)
"navigator-auth>=1.1.1,<2",
# FILL IN: Actualizar la dependencia de formularios [AC 1]
```

**Why** — El entorno local y uv.lock resuelven versiones distintas. La instalación limpia debe funcionar sin rutas editables a otros proyectos.

### `uv.lock` (MODIFY)

```bash
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `name = "navigator-auth"` (verified: uv.lock:8986)
uv lock --upgrade-package navigator-auth --upgrade-package navigator-session
uv lock --check
# FILL IN: Regenerar y comprobar resolución [AC 1]
```

**Why** — El entorno local y uv.lock resuelven versiones distintas. La instalación limpia debe funcionar sin rutas editables a otros proyectos.

### FILL IN checklist

- [ ] `pyproject.toml` — Actualizar restricciones del workspace (AC 1).
- [ ] `pyproject.toml` — Alinear los límites del núcleo (AC 1).
- [ ] `pyproject.toml` — Mantener el extra passkey y limitar auth a 1.x (AC 1).
- [ ] `pyproject.toml` — Actualizar la dependencia de formularios (AC 1).
- [ ] `uv.lock` — Regenerar y comprobar resolución (AC 1).

## Acceptance Criteria

- [ ] AC 1 — Auth 1.x, session >=1.2.0 y API 4.0.1 reproducibles. Ninguna referencia local, secreto o actualización ajena en el lock.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot/tests/auth/test_pbac_setup.py packages/ai-parrot/tests/unit/auth/test_pbac_fail_closed.py -q`

## Test Specification

Compara uv lock --check con una instalación congelada en un entorno temporal separado, incluida ai-parrot-server[passkey]. Importa las tres distribuciones consumidoras y registra versiones sin alterar la .venv compartida.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

Pendiente de implementación y evidencia de validación.
