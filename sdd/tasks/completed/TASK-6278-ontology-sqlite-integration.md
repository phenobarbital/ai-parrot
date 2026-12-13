# TASK-6278: Integración SQLite con ontología y compatibilidad

**Feature**: FEAT-998 — Ontology Agent empresarial
**Spec**: `sdd/specs/ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6277
**Assigned-to**: unassigned

## Context

Implementar M1 de la especificación aprobada: Integración SQLite con ontología y compatibilidad. Esta tarea produce únicamente los archivos declarados y respeta los contratos de §2/§3/§6.

## Scope

**Ladder**: R7 · reuses GraphDocumentStore/OntologyTraversalStore (contracts.py:26/:106), sqlglot (pyproject.toml:192), DNE-1 · est. 650 LOC (módulo completo)

- Construir ontología mínima en el propio test; no depender de fixtures de la empresa.
- Usar backend SQLite real con resolver/patrón y AuthorizationChecker existentes; probar independencia Arango en proceso limpio.
- Mantener regresiones existentes de contratos; no modificar código de producción en esta tarea.

**NOT in scope**: funcionalidades fuera de §6, nuevos drivers/dependencias, backend PostgreSQL del grafo, escrituras empresariales, administración de políticas en caliente, Workday real y orquestación multicapítulo automática.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/knowledge/ontology/test_sqlite_ontology_integration.py` | CREATE | M1: pruebas |

## Codebase Contract (Anti-Hallucination)

Revalidado al planificar contra `5df2c0673f26fff58b9394bb8c8c6679fc332c2f` mediante lectura/AST de fuentes y conteo de anchors. Los contratos futuros se distinguen expresamente de símbolos existentes.

### Verified Imports

```python
from __future__ import annotations
from pathlib import Path
import pytest
from parrot.knowledge.ontology.contracts import create_ontology_graph_store, DynamicQuery
from parrot.knowledge.ontology.schema import TenantContext, MergedOntology, TraversalPattern, AuthorizationSpec
from parrot.knowledge.ontology.authorization import AuthorizationChecker
```

Procedencia: stdlib para utilidades Python; pydantic/PyYAML/pandas/sqlglot/aiosqlite/aiohttp y pytest ya declarados en pyproject.toml. Imports `parrot.*`/`parrot_tools.*` existentes se verifican en las firmas siguientes. Imports a archivos nuevos de esta tarea o sus predecesoras son **contratos planificados**, no símbolos existentes. Revisar el módulo completo antes de añadir cualquier import no listado.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:182` — `create_ontology_graph_store`: `def create_ontology_graph_store(backend: str, **options: Any) -> GraphDocumentStore`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:172` — `register_ontology_backend`: `def register_ontology_backend(name: str, factory: Callable[..., GraphDocumentStore]) -> None`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:17` — `DynamicQuery`: `class DynamicQuery(BaseModel)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/authorization.py:91` — `AuthorizationChecker.check`: `async def check(self, spec: AuthorizationSpec, user_context: dict[str, Any], resolved_entities: dict[str, str], tenant_id: str) -> tuple[bool, str | None]`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:531` — `TenantContext`: `class TenantContext(BaseModel)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:261` — `TraversalPattern`: `class TraversalPattern(BaseModel)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:212` — `AuthorizationSpec`: `class AuthorizationSpec(BaseModel)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/authorization.py:72` — `AuthorizationChecker`: `class AuthorizationChecker()`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:454` — `MergedOntology`: `class MergedOntology(BaseModel)`.

### Planned dependency contracts

SQLiteOntologyGraphStore se crea en TASK-6277; importar vía factory pública.

### Does NOT Exist

- No existe test_sqlite_ontology_integration.py. No sustituir SQL real por un fake store.
- No se permite añadir un símbolo público fuera de los skeletons aprobados para resolver un hueco; informar el gap.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/knowledge/ontology/test_sqlite_ontology_integration.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#create_ontology_graph_store",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#register_ontology_backend",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#DynamicQuery",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/authorization.py#AuthorizationChecker.check",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#TenantContext",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#TraversalPattern",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#AuthorizationSpec",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/authorization.py#AuthorizationChecker",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#MergedOntology"
  ]
}
```

## Implementation Notes

Async-first, Pydantic v2, logging, tipos/docstrings y helpers privados. No conexiones al importar ni secretos en logs/fixtures. El blueprint es un punto de partida documental: completar todos los FILL IN y no dejar stubs en el código final. Usar Black/ruff para Python tocado.

**Parallel**: true. TASK-6277 crea SQLiteOntologyGraphStore y habilita create_ontology_graph_store("sqlite"); se prueban esos símbolos reales.

## Implementation Blueprint

### Steps (in order)

1. Crear ontología mínima y tenants locales — porque la prueba debe aislar el contrato del backend del ejemplo empresarial.
2. Ejecutar SQL declarado y autorización reales — porque doubles del store ocultarían fallos de integración.
3. Comprobar importación en proceso limpio y recuperación — porque sys.modules y conexiones previas pueden ocultar dependencias.

### `packages/ai-parrot/tests/knowledge/ontology/test_sqlite_ontology_integration.py` (CREATE)

```python
"""SQLite backend integration with existing ontology contracts."""
from __future__ import annotations
from pathlib import Path
import pytest
from parrot.knowledge.ontology.contracts import create_ontology_graph_store, DynamicQuery
from parrot.knowledge.ontology.schema import TenantContext, MergedOntology, TraversalPattern, AuthorizationSpec
from parrot.knowledge.ontology.authorization import AuthorizationChecker

def test_factory_without_arango(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Proceso aislado bloquea imports graph_store/arango y usa factory SQLite real."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_declared_pattern_with_entities(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ontología mínima local ejecuta plantilla sqlite con binds, documentos y relaciones reales."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_authorization_reachability(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AuthorizationChecker conserva OR/default deny con store SQLite y tenants aislados."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_failure_and_recovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Patrón/dialecto erróneo, deadline y cancelación fallan; después una consulta válida funciona."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

def test_registered_factory_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Override registrado gana y registro se restaura al terminar el test."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.
```

**Why**: Aislar cada caso con tmp_path y dobles locales: las pruebas no deben consultar servicios externos.

### FILL IN checklist

- [ ] `packages/ai-parrot/tests/knowledge/ontology/test_sqlite_ontology_integration.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.

## Acceptance Criteria

- [ ] AC1–4: integración real sin Arango, aislamiento y recuperación tras errores.
- [ ] Regresión test_contracts.py permanece verde, sin editar ese archivo.
- [ ] Sin dependencia de assets empresariales ni red/LLM.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_sqlite_ontology_integration.py -q`
- `pytest packages/ai-parrot/tests/knowledge/ontology/test_contracts.py -q`

## Test Specification

Prueba import guard en subprocess y timeout acotado. Cada prueba que registra un backend restaura el registro para no contaminar tests vecinos.

En worktree, activar el venv compartido y usar `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src` para las pruebas declaradas; no ejecutar `uv sync`. Guardar logs bajo `artifacts/logs/FEAT-998/`. Los nuevos tests se crean con esta tarea o proceden de una dependencia explícita; no interpretar su ausencia actual como un skip.

## Agent Instructions

1. Trabajar en el worktree de FEAT-998 con el flujo sdd-start; leer spec y verificar dependencias done en `sdd/tasks/index/ontology-agent.json`.
2. Revalidar contratos y anchors antes de editar. Para archivo creado por dependencia, comprobar el anchor planificado tras su aterrizaje. Informar drift, no inventar APIs.
3. Implementar solo archivos declarados; completar blueprint y Acceptance Criteria. No revertir cambios de otros agentes; adaptar las ediciones al estado de dependencias.
4. Ejecutar Validation Commands, Black/ruff aplicables y registrar evidencia. Commit solo archivos de tarea y estado SDD propio.
5. Cerrar mediante `parrot sdd task close TASK-6278 ontology-agent verified`; no mover task files manualmente.

## Completion Note


- Task: TASK-6278
- Feature: ontology-agent
- Implementation SHA: a75ca796653e0b61235e3dba27ff3b79742fedea
- Closed at (UTC): 2026-12-09T15:21:01+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 273s · Tokens: 1402223/10172 |
