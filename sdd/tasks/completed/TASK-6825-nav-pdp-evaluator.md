# TASK-6825: Compartir el evaluador mediante el constructor del PDP

**Feature**: FEAT-1089 — Adecuación de AI-Parrot a navigator-auth 1.0
**Spec**: `sdd/specs/navigator-auth-1.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S
**Depends-on**: TASK-6824
**Assigned-to**: unassigned

## Context

La inyección privada tras construir el PDP puede divergir del evaluador del Guardian. Ver §3 M2: PDP y §5 AC 2.

## Scope

**Ladder**: R5 · reuses `PDP(evaluator=...)` — `packages/ai-parrot/pyproject.toml:116` · est. 2 LOC

M2: PDP · Inyección por constructor · AC 2. La estimación corresponde al módulo completo.

- Pasa evaluator en el constructor y retira exclusivamente el injerto de pdp._evaluator. Mantén cache_ttl, efecto por defecto, retorno e idempotencia. Deja intacto el arranque heredado y el aborto en SaaS.
- La política cargada decide antes y después de startup. La ausencia de políticas o un fallo conserva la conducta de cada modo. El diagnóstico no habilita permisos.

**NOT in scope**: Ampliar permisos, modificar otros archivos o activar perfiles en producción.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/auth/pbac.py` | MODIFY | Inyectar el evaluador al construir el PDP |
| `packages/ai-parrot/tests/auth/test_pbac_setup.py` | MODIFY | Verificar idempotencia, identidad y startup |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from navigator_auth.abac.pdp import PDP  # packages/ai-parrot/src/parrot/auth/pbac.py:125
from navigator_auth import AuthHandler  # packages/ai-parrot-server/tests/integration/test_saas_auth_hardening.py:48
from aiohttp import web  # packages/ai-parrot/src/parrot/auth/pbac.py:28
from parrot.auth.pbac import setup_pbac  # packages/ai-parrot/tests/auth/test_pbac_setup.py:50
```

### Existing Signatures to Use

- `setup_pbac` · `packages/ai-parrot/src/parrot/auth/pbac.py:69` — `def setup_pbac( app: web.Application, policy_dir: str = "policies", cache_ttl: int = 30, default_effect: Optional[object] = None, ) -> "tuple[Optional[PDP], Optional[PolicyEvaluator], Optional[Guardian]]":`
- `_fail_open_or_closed` · `packages/ai-parrot/src/parrot/auth/pbac.py:42` — `def _fail_open_or_closed( reason: str, ) -> "tuple[Optional[PDP], Optional[PolicyEvaluator], Optional[Guardian]]":`
- `test_setup_pbac_is_idempotent_per_app` · `packages/ai-parrot/tests/auth/test_pbac_setup.py:163` — `def test_setup_pbac_is_idempotent_per_app(sample_policies_dir: Path):`
- `test_setup_pbac_with_policies_loads_and_registers` · `packages/ai-parrot/tests/auth/test_pbac_setup.py:92` — `def test_setup_pbac_with_policies_loads_and_registers(sample_policies_dir: Path):`

### Does NOT Exist

- PDP.set_evaluator no es el contrato público de 1.0.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/auth/pbac.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/auth/test_pbac_setup.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/auth/pbac.py#setup_pbac",
    "sym:packages/ai-parrot/src/parrot/auth/pbac.py#_fail_open_or_closed",
    "sym:packages/ai-parrot/tests/auth/test_pbac_setup.py#test_setup_pbac_is_idempotent_per_app",
    "sym:packages/ai-parrot/tests/auth/test_pbac_setup.py#test_setup_pbac_with_policies_loads_and_registers"
  ]
}
```

## Implementation Notes

TASK-6824 aporta navigator-auth 1.x con PDP(evaluator=).

Prueba también missing_required_policies(app) con handlers reales. Verifica por acción y rol las URI /api/v1/user_identity* y /api/v1/user/identities* y que los privilegios de claves, clientes y baja de OTP permanecen cerrados sin política aprobada. No fijes el número de políticas a 52 ni edites los YAML.

Verificación sobre `d71874bb85`. Revalidar las anclas tras integrar las dependencias. Los símbolos señalados como altas se incorporan en el módulo indicado. No registrar tokens, argumentos ni secretos.

## Implementation Blueprint

### Steps (in order)

1. Pasa evaluator en el constructor y retira exclusivamente el injerto de pdp._evaluator. Mantén cache_ttl, efecto por defecto, retorno e idempotencia. Deja intacto el arranque heredado y el aborto en SaaS. Motivo — La inyección privada tras construir el PDP puede divergir del evaluador del Guardian.
2. Compara por identidad el evaluador entregado, pdp.evaluator y el segundo setup. Ejecuta startup real en un caso aislado y comprueba la misma instancia y un único middleware. Usa los diagnósticos de políticas por nombre junto con decisiones reales. Es la comprobación de AC 2.
3. Ejecuta los comandos de validación y conserva la evidencia saneada en `artifacts/logs/FEAT-1089/`.

### `packages/ai-parrot/src/parrot/auth/pbac.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `pdp = PDP(storage=yaml_storage)` (verified: packages/ai-parrot/src/parrot/auth/pbac.py:268)
pdp = PDP(storage=yaml_storage, evaluator=evaluator)
# FILL IN: Inyectar el evaluador al construir el PDP [AC 2]
```

**Why** — La inyección privada tras construir el PDP puede divergir del evaluador del Guardian.

### `packages/ai-parrot/tests/auth/test_pbac_setup.py` (MODIFY)

```python
# occurrences: 1 (grep -Fxc, línea completa)
# UPDATE — `def test_setup_pbac_is_idempotent_per_app(sample_policies_dir: Path):` (verified: packages/ai-parrot/tests/auth/test_pbac_setup.py:163)
assert first[0].evaluator is first[1]
assert second[0].evaluator is first[1]
# FILL IN: Verificar idempotencia, identidad y startup [AC 2]
```

**Why** — La política cargada decide antes y después de startup. La ausencia de políticas o un fallo conserva la conducta de cada modo. El diagnóstico no habilita permisos.

### FILL IN checklist

- [ ] `pbac.py` — Inyectar el evaluador al construir el PDP (AC 2).
- [ ] `test_pbac_setup.py` — Verificar idempotencia, identidad y startup (AC 2).

## Acceptance Criteria

- [ ] AC 2 — La política cargada decide antes y después de startup. La ausencia de políticas o un fallo conserva la conducta de cada modo. El diagnóstico no habilita permisos.
- [ ] AC 2 — Arranque aiohttp con AuthHandler, Guardian y PDP. Verificar identidad del evaluador tras startup y repetir setup sin duplicar middleware. Probar decisiones por rol y acción en ambas URI de identidades.
- [ ] Pasan los comandos acotados de esta tarea sin alterar archivos fuera del contrato.

## Validation Commands

- `pytest packages/ai-parrot/tests/auth/test_pbac_setup.py packages/ai-parrot/tests/unit/auth/test_pbac_fail_closed.py -q`

## Test Specification

Compara por identidad el evaluador entregado, pdp.evaluator y el segundo setup. Ejecuta startup real en un caso aislado y comprueba la misma instancia y un único middleware. Usa los diagnósticos de políticas por nombre junto con decisiones reales.

Evidencia — registrar los casos, el resultado y cualquier dependencia no disponible.

## Agent Instructions

Trabaja en el worktree de FEAT-1089 que provisiona `$sdd-start`. Comprueba dependencias y firmas antes de editar. Usa la .venv compartida con PYTHONPATH de los paquetes modificados. Completa los bloques sin conservar marcadores, valida y registra el HEAD de implementación mediante `parrot sdd task finalize`.

## Completion Note

- Task: TASK-6825
- Feature: navigator-auth-1
- Implementation SHA: 04b110a83002fa58c9c8a49a8df83c2e3eb105da
- Closed at (UTC): 2026-12-29T18:04:59+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 2 · Duration: 439s · Tokens: n/a |
