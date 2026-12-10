# TASK-6276: Contratos neutrales y validación SQL SQLite

**Feature**: FEAT-998 — Ontology Agent empresarial
**Spec**: `sdd/specs/ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implementar M1 de la especificación aprobada: Contratos neutrales y validación SQL SQLite. Esta tarea produce únicamente los archivos declarados y respeta los contratos de §2/§3/§6.

## Scope

**Ladder**: R7 · reuses GraphDocumentStore/OntologyTraversalStore (contracts.py:26/:106), sqlglot (pyproject.toml:192), DNE-1 · est. 650 LOC (módulo completo)

- Mover UpsertResult a contracts.py y reexportarlo conservando identidad, inserted/updated/unchanged=0; eliminar TYPE_CHECKING circular.
- Aceptar una sentencia SELECT/UNION o WITH no recursivo. Revisar AST completo: solo documents/edges o aliases CTE; rechazar nombres calificados, tablas físicas/sistema, escrituras, PRAGMA, ATTACH/DETACH, extensiones y referencias a archivos.
- Permitir json_extract/lower/upper/length/coalesce/cast/count/sum/avg/min/max, comparación, booleanos, GROUP/ORDER y placeholders. Rechazar cualquier función o nodo ejecutable no autorizado; max_depth no habilita CTE recursivo de usuario.
- No implementar ejecución ni factory SQLite todavía; el límite temporal/filas pertenece al backend. No añadir dependencias.

**NOT in scope**: funcionalidades fuera de §6, nuevos drivers/dependencias, backend PostgreSQL del grafo, escrituras empresariales, administración de políticas en caliente, Workday real y orquestación multicapítulo automática.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` | MODIFY | M1: entrega declarada |
| `packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py` | MODIFY | M1: entrega declarada |
| `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py` | CREATE | M1: entrega declarada |
| `packages/ai-parrot/tests/knowledge/ontology/test_sqlite_validation.py` | CREATE | M1: pruebas |

## Codebase Contract (Anti-Hallucination)

Revalidado al planificar contra `5df2c0673f26fff58b9394bb8c8c6679fc332c2f` mediante lectura/AST de fuentes y conteo de anchors. Los contratos futuros se distinguen expresamente de símbolos existentes.

### Verified Imports

```python
from .contracts import UpsertResult as UpsertResult
from __future__ import annotations
import sqlglot
from sqlglot import exp
from parrot.knowledge.ontology.exceptions import QueryValidationError
from parrot.knowledge.ontology.validators import register_query_validator
from pathlib import Path
import pytest
from parrot.knowledge.ontology.sqlite_validation import validate_sqlite_query
```

Procedencia: stdlib para utilidades Python; pydantic/PyYAML/pandas/sqlglot/aiosqlite/aiohttp y pytest ya declarados en pyproject.toml. Imports `parrot.*`/`parrot_tools.*` existentes se verifican en las firmas siguientes. Imports a archivos nuevos de esta tarea o sus predecesoras son **contratos planificados**, no símbolos existentes. Revisar el módulo completo antes de añadir cualquier import no listado.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:17` — `DynamicQuery`: `class DynamicQuery(BaseModel)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:26` — `GraphDocumentStore`: `class GraphDocumentStore(ABC)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:106` — `OntologyTraversalStore`: `class OntologyTraversalStore(ABC)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py:24` — `UpsertResult`: `class UpsertResult(BaseModel)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/validators.py:107` — `register_query_validator`: `def register_query_validator(dialect: str, validator: Callable[[str, int | None], Awaitable[str]]) -> None`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/validators.py:120` — `validate_query`: `async def validate_query(dialect: str, text: str, max_depth: int | None=None) -> str`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/exceptions.py:27` — `QueryValidationError`: `class QueryValidationError(OntologyError)`.

### Planned dependency contracts

Los símbolos nuevos de esta tarea se definen en los bloques siguientes; no asumir que ya existen.

### Does NOT Exist

- No existe sqlite_validation.py ni backend SQLite de instancias. SQLiteContractGraphStore es especializado; no heredarlo.
- No se permite añadir un símbolo público fuera de los skeletons aprobados para resolver un hueco; informar el gap.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/ontology/test_sqlite_validation.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#DynamicQuery",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#GraphDocumentStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#OntologyTraversalStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py#UpsertResult",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/validators.py#register_query_validator",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/validators.py#validate_query",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/exceptions.py#QueryValidationError"
  ]
}
```

## Implementation Notes

Async-first, Pydantic v2, logging, tipos/docstrings y helpers privados. No conexiones al importar ni secretos en logs/fixtures. El blueprint es un punto de partida documental: completar todos los FILL IN y no dejar stubs en el código final. Usar Black/ruff para Python tocado.

**Parallel**: true. Independiente: crea el validador y neutraliza UpsertResult; no consume archivos nuevos de otras tareas.

## Implementation Blueprint

### Steps (in order)

1. Mover y reexportar UpsertResult — porque el backend nuevo no puede importar graph_store.
2. Implementar AST allowlist y registrar el dialecto — porque readonly por sí solo no limita tablas/funciones.
3. Añadir casos adversarios anidados y compatibilidad — porque el rechazo debe sobrevivir a UNION/CTE y preservar AQL.

### `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` (MODIFY)

```python
# BEFORE `class DynamicQuery(BaseModel):` (verified contracts.py:17).
# occurrences: 1 (verified: grep -c 'class DynamicQuery(BaseModel):' packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py)
class UpsertResult(BaseModel):
    """Result of a batch upsert operation, independent of the database backend."""
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0

# FILL IN: remove the TYPE_CHECKING import and its graph_store block (lines 7,13–14).
# Keep DynamicQuery, all ABC methods and the factory unchanged in this task.
```

**Why**: Trasladar el objeto neutral elimina el import circular y permite importar SQLite sin Arango.

### `packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py` (MODIFY)

```python
# REPLACE `class UpsertResult(BaseModel):` and its complete body (verified graph_store.py:24–35).
# occurrences: 1 (verified: grep -c 'class UpsertResult(BaseModel):' packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py)
from .contracts import UpsertResult as UpsertResult

# FILL IN: fold the re-export into the existing contracts imports and remove unused BaseModel import.
# No wrapper/subclass: old and new import paths must refer to the identical class object.
```

**Why**: Mantener identidad, campos y valores por defecto conserva consumidores Arango existentes.

### `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py` (CREATE)

```python
"""Read-only SQLite AST validation for ontology instance queries."""
from __future__ import annotations
import sqlglot
from sqlglot import exp
from parrot.knowledge.ontology.exceptions import QueryValidationError
from parrot.knowledge.ontology.validators import register_query_validator

async def validate_sqlite_query(text: str, max_depth: int | None = None) -> str:
    """Return validated query text or raise QueryValidationError; never execute SQL."""
    # FILL IN: recursive AST validation and allowlists specified in Scope; AC3.
    ...

register_query_validator("sqlite", validate_sqlite_query)
```

**Why**: Registrar mediante el hook existente mantiene intacta la validación AQL. El AST permite revisar subconsultas y CTEs sin filtros regex.

### `packages/ai-parrot/tests/knowledge/ontology/test_sqlite_validation.py` (CREATE)

```python
"""SQLite AST validation and neutral upsert result regression tests."""
from __future__ import annotations
from pathlib import Path
import pytest
from parrot.knowledge.ontology.sqlite_validation import validate_sqlite_query
from parrot.knowledge.ontology.exceptions import QueryValidationError

@pytest.mark.asyncio
async def test_allowed_reads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """SELECT/UNION/CTE no recursivo sobre vistas, aliases, binds y funciones permitidas pasan."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_reject_nested_escapes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Parametrizar mutación, subquery/UNION/CTE, tablas privadas/sistema, ATTACH, PRAGMA, extensión y SQL múltiple."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

def test_neutral_result_compatibility(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """UpsertResult conserva defaults; import antiguo y neutral son el mismo objeto; contratos no importan graph_store."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_registry_and_aql_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Registro sqlite despacha al validador; registro y validación AQL conservan comportamiento."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.
```

**Why**: Aislar cada caso con tmp_path y dobles locales: las pruebas no deben consultar servicios externos.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_validation.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `packages/ai-parrot/tests/knowledge/ontology/test_sqlite_validation.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.

## Acceptance Criteria

- [ ] AC3: corpus permitido/rechazado verifica todo el AST, no búsqueda de palabras.
- [ ] AC4: import neutral no carga graph_store; identidad del alias y defaults comprobados por separado.
- [ ] AC15: solo cuatro archivos declarados; sin cambios a dependencias o router.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_sqlite_validation.py -q`
- `pytest packages/ai-parrot/tests/knowledge/ontology/test_contracts.py -q`

## Test Specification

Usar SQL maligno dentro de subconsultas, CTE y ramas UNION; comprobar resultados/errores, no detalles del AST interno. Separar prueba de import neutral de la prueba que intencionalmente importa el alias Arango.

En worktree, activar el venv compartido y usar `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src` para las pruebas declaradas; no ejecutar `uv sync`. Guardar logs bajo `artifacts/logs/FEAT-998/`. Los nuevos tests se crean con esta tarea o proceden de una dependencia explícita; no interpretar su ausencia actual como un skip.

## Agent Instructions

1. Trabajar en el worktree de FEAT-998 con el flujo sdd-start; leer spec y verificar dependencias done en `sdd/tasks/index/ontology-agent.json`.
2. Revalidar contratos y anchors antes de editar. Para archivo creado por dependencia, comprobar el anchor planificado tras su aterrizaje. Informar drift, no inventar APIs.
3. Implementar solo archivos declarados; completar blueprint y Acceptance Criteria. No revertir cambios de otros agentes; adaptar las ediciones al estado de dependencias.
4. Ejecutar Validation Commands, Black/ruff aplicables y registrar evidencia. Commit solo archivos de tarea y estado SDD propio.
5. Cerrar mediante `parrot sdd task close TASK-6276 ontology-agent verified`; no mover task files manualmente.

## Completion Note


- Task: TASK-6276
- Feature: ontology-agent
- Implementation SHA: 2c7d2cfdae294d8583b1b4c0bf3643a6e48d068e
- Closed at (UTC): 2026-12-09T14:44:25+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 3 (kimi-k3 x2 failed validation, then sol) · Duration: 733s final attempt · Tokens: n/a |
