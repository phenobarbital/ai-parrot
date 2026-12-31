# TASK-6824: Alinear manifiestos y lock

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned

## Context

El entorno local y uv.lock resuelven versiones distintas. La instalación limpia debe funcionar sin rutas editables a otros proyectos. Ver §3 M1: Dependencias y §5 AC 1.

## Scope

**Ladder**: R2 · reuses Restricciones existentes — verified: `pyproject.toml:199` · est. 5 LOC

M1: Dependencias · Ajustar manifiestos, regenerar lock y verificar resolución · AC 1. La estimación corresponde al módulo completo.

- Ajusta los límites de raíz, core, servidor y FormDesigner. Conserva los marcadores de plataforma de navigator-api y el extra passkey. Regenera el lock desde un checkout desechable y revisa cambios transitivos.
- `navigator-auth>=1.1.1,<2`, `navigator-session>=1.2.0` y `navigator-api==4.0.1` reproducibles, con passkey en el servidor. Ninguna referencia local, secreto o actualización ajena en el lock.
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
| `packages/ai-parrot-server/tests/unit/test_navigator_auth_lock.py` | CREATE | Verificar los manifiestos y las versiones del lock sin usar la instalación activa |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Solo para el test del servidor. Python 3.11+ y `packaging` ya declarado en `packages/ai-parrot-server/pyproject.toml:43`.

```python
from pathlib import Path
import tomllib
from packaging.requirements import Requirement
from packaging.version import Version
```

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
    },
    {
      "path": "packages/ai-parrot-server/tests/unit/test_navigator_auth_lock.py",
      "action": "CREATE"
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
3. Añade la prueba determinista del lock. Adjunta el informe de instalación independiente de §4 antes de finalizar. Los tests PBAC de la instalación compartida solo cubren regresiones.
4. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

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

### `packages/ai-parrot-server/tests/unit/test_navigator_auth_lock.py` (CREATE)

```python
"""Compatibilidad de los manifiestos y el lock de Navigator."""
from pathlib import Path
import tomllib
from packaging.requirements import Requirement
from packaging.version import Version


def test_navigator_auth_lock() -> None:
    """Contrastar las cuatro declaraciones con todas las resoluciones del lock."""
    root = Path(__file__).resolve().parents[4]
    with (root / "uv.lock").open("rb") as source:
        packages = tomllib.load(source)["package"]
    # FILL IN: Validar las restricciones y la procedencia según Test Specification [AC 1]
```

**Why** — Las pruebas PBAC pueden pasar con versiones instaladas distintas de las bloqueadas.

### FILL IN checklist

- [ ] `pyproject.toml` — Actualizar restricciones del workspace (AC 1).
- [ ] `pyproject.toml` — Alinear los límites del núcleo (AC 1).
- [ ] `pyproject.toml` — Mantener el extra passkey y limitar auth a 1.x (AC 1).
- [ ] `pyproject.toml` — Actualizar la dependencia de formularios (AC 1).
- [ ] `uv.lock` — Regenerar y comprobar resolución (AC 1).
- [ ] `test_navigator_auth_lock.py` — Verificar los manifiestos y las versiones del lock sin usar la instalación activa (AC 1).

## Acceptance Criteria

- [ ] AC 1 — `navigator-auth>=1.1.1,<2`, `navigator-session>=1.2.0` y `navigator-api==4.0.1` reproducibles, con passkey en el servidor. Ninguna referencia local, secreto o actualización ajena en el lock.
- [ ] AC 1 — Consta `artifacts/logs/FEAT-1089/clean-install.log` con huella de uv.lock, `uv lock --check`, instalación congelada en copia desechable y versiones, procedencia e imports de §4. Cualquier fallo o evidencia ausente impide cerrar la tarea.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot/tests/auth/test_pbac_setup.py packages/ai-parrot/tests/unit/auth/test_pbac_fail_closed.py -q`
- `pytest packages/ai-parrot-server/tests/unit/test_navigator_auth_lock.py -q`

## Test Specification

Lee `tool.uv.constraint-dependencies` en raíz, `project.dependencies` en core y FormDesigner y `project.optional-dependencies.passkey` en servidor. Comprueba con `Requirement` los límites de M1, el extra `navigator-auth[passkey]` y los extras y marcadores de navigator-api en core. Exige entradas para las tres distribuciones Navigator y webauthn en el lock. Valida cada versión Navigator con `Version` y rechaza orígenes locales de esas dependencias. Los miembros del workspace sí pueden ser locales.

En copia limpia con entorno propio y sin PYTHONPATH heredado, ejecuta `uv lock --check` y `uv sync --frozen --no-editable --package ai-parrot-server --package parrot-formdesigner --extra passkey`. Verifica desde ese entorno la matriz de imports y versiones de §4. No ejecutes sync en el worktree ni en el checkout compartido.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida solo para pytest de regresión. La instalación congelada requiere el entorno aislado de §4. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

**Completed by**: Claude (sesión host, /sdd-start TASK-6824)
**Date**: 2026-12-29
**Implementation SHA**: 6cc54b039e

- **Lock**: `navigator-auth` 0.29.8 → 1.1.1 y `navigator-session` 1.1.1 → 1.2.1, regenerado en copia desechable. `navigator-api` sigue en 4.0.1. Sin otras versiones cambiadas. `navigator-auth` añade las dependencias `aiosmtplib` y `navigator-eventbus`, ya presentes en el lock.
- **Manifiestos**: límites de M1 en los cuatro. Se retiraron los comentarios sobre versiones que el nuevo piso excluye.
- **Validación**: 15 pruebas PBAC y `test_navigator_auth_lock` aprobadas. Esta última falla con el lock anterior. `uv lock --check`, ruff, black y `parrot sdd lint` sin hallazgos.
- **Instalación limpia (AC 1)**: PASS con Python 3.13.14. 239 distribuciones sin discrepancias con el lock y los cinco imports de §4 desde el entorno aislado. sha256 de uv.lock `8ed734636711d81db19fdce5a5521989d21ed87c176f97e219d033de0510bb47`. Informe en `artifacts/logs/FEAT-1089/clean-install.log` del worktree (ruta ignorada por git).

**Deviations from spec**: cierre con `close_task.sh` en lugar de `parrot sdd task finalize`, que exige referencias de validación del motor de coders, inexistentes en una sesión host.
