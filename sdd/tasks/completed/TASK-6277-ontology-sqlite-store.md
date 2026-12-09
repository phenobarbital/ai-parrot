# TASK-6277: Backend completo SQLite y factory lazy

**Feature**: FEAT-998 — Ontology Agent empresarial
**Spec**: `sdd/specs/ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6276
**Assigned-to**: unassigned

## Context

Implementar M1 de la especificación aprobada: Backend completo SQLite y factory lazy. Esta tarea produce únicamente los archivos declarados y respeta los contratos de §2/§3/§6.

## Scope

**Ladder**: R7 · reuses GraphDocumentStore/OntologyTraversalStore (contracts.py:26/:106), sqlglot (pyproject.toml:192), DNE-1 · est. 650 LOC (módulo completo)

- Implementar exactamente M1 completo: 14 métodos GraphDocumentStore y 6 OntologyTraversalStore; no stubs ni métodos públicos adicionales.
- Por tenant root/sha256(UTF-8).sqlite, metadata original+schema_version. Rechazar symlinks, escape, vacío y versión desconocida; no usar ctx.arango_db.
- Crear _collections/_documents/_edges y vistas activas documents/edges; JSON conserva _id,_key,_active,_from,_to. Transacción por batch, rollback incluso al cancelar; conexiones aiosqlite por operación, WAL, foreign_keys y busy_timeout=5000.
- CRUD merge/reactivación/conteos, duplicado insert rechazado; triple edge único y endpoints existentes; borrado físico elimina incidentes atómicamente. Lecturas estables por _id; filtros/fields/limit/sort validados. Administración de aristas puede incluir inactivas.
- Recorridos internos recursivos parametrizados con ciclos, dirección y profundidad 1–10. search_by_name case-insensitive y %/_ literales.
- execute_pattern solo patrones declarados y query_templates.sqlite; execute_query dialecto sqlite, AST validador, conexión readonly/query_only, progress handler 2s y máximo 1000 filas. Error sin parcial; cancelación se propaga.
- collection_binds normaliza @Name/Name a :collection_Name, valida colección y colisiones. Columna única document se decodifica JSON; otras proyecciones son mappings.
- Factory respeta registro previo y carga SQLite lazy; sin conexiones al importar.

**NOT in scope**: funcionalidades fuera de §6, nuevos drivers/dependencias, backend PostgreSQL del grafo, escrituras empresariales, administración de políticas en caliente, Workday real y orquestación multicapítulo automática.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py` | CREATE | M1: entrega declarada |
| `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` | MODIFY | M1: entrega declarada |
| `packages/ai-parrot/tests/knowledge/ontology/test_sqlite_store.py` | CREATE | M1: pruebas |

## Codebase Contract (Anti-Hallucination)

Revalidado al planificar contra `5df2c0673f26fff58b9394bb8c8c6679fc332c2f` mediante lectura/AST de fuentes y conteo de anchors. Los contratos futuros se distinguen expresamente de símbolos existentes.

### Verified Imports

```python
from __future__ import annotations
import logging
from pathlib import Path
from collections.abc import Mapping
from typing import Any, ClassVar
import aiosqlite
from parrot.knowledge.ontology.contracts import DynamicQuery, GraphDocumentStore, OntologyTraversalStore, UpsertResult
from parrot.knowledge.ontology.schema import TenantContext, TraversalPattern
from parrot.knowledge.ontology.exceptions import QueryDialectMismatch, QueryValidationError, TraversalPatternUnavailable
from parrot.knowledge.ontology.sqlite_validation import validate_sqlite_query
import pytest
from parrot.knowledge.ontology.contracts import create_ontology_graph_store, DynamicQuery
from parrot.knowledge.ontology.schema import TenantContext, MergedOntology
```

Procedencia: stdlib para utilidades Python; pydantic/PyYAML/pandas/sqlglot/aiosqlite/aiohttp y pytest ya declarados en pyproject.toml. Imports `parrot.*`/`parrot_tools.*` existentes se verifican en las firmas siguientes. Imports a archivos nuevos de esta tarea o sus predecesoras son **contratos planificados**, no símbolos existentes. Revisar el módulo completo antes de añadir cualquier import no listado.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:26` — `GraphDocumentStore`: `class GraphDocumentStore(ABC)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:106` — `OntologyTraversalStore`: `class OntologyTraversalStore(ABC)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:17` — `DynamicQuery`: `class DynamicQuery(BaseModel)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:182` — `create_ontology_graph_store`: `def create_ontology_graph_store(backend: str, **options: Any) -> GraphDocumentStore`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py:172` — `register_ontology_backend`: `def register_ontology_backend(name: str, factory: Callable[..., GraphDocumentStore]) -> None`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:531` — `TenantContext`: `class TenantContext(BaseModel)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:261` — `TraversalPattern`: `class TraversalPattern(BaseModel)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/exceptions.py:27` — `QueryValidationError`: `class QueryValidationError(OntologyError)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/exceptions.py:42` — `QueryDialectMismatch`: `class QueryDialectMismatch(OntologyError)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/exceptions.py:46` — `TraversalPatternUnavailable`: `class TraversalPatternUnavailable(OntologyError)`.
- `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py:454` — `MergedOntology`: `class MergedOntology(BaseModel)`.

### Planned dependency contracts

Imports nuevos de TASK-6276: contracts.UpsertResult y sqlite_validation.validate_sqlite_query; firmas fijadas por esa tarea.

### Does NOT Exist

- No hay backend general SQLite existente. No reutilizar como base el store de contratos ni ejecutar plantillas AQL en SQLite.
- No se permite añadir un símbolo público fuera de los skeletons aprobados para resolver un hueco; informar el gap.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/ontology/test_sqlite_store.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#GraphDocumentStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#OntologyTraversalStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#DynamicQuery",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#create_ontology_graph_store",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py#register_ontology_backend",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#TenantContext",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#TraversalPattern",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/exceptions.py#QueryValidationError",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/exceptions.py#QueryDialectMismatch",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/exceptions.py#TraversalPatternUnavailable",
    "sym:packages/ai-parrot/src/parrot/knowledge/ontology/schema.py#MergedOntology"
  ]
}
```

## Implementation Notes

Async-first, Pydantic v2, logging, tipos/docstrings y helpers privados. No conexiones al importar ni secretos en logs/fixtures. El blueprint es un punto de partida documental: completar todos los FILL IN y no dejar stubs en el código final. Usar Black/ruff para Python tocado.

**Parallel**: true. TASK-6276 crea validate_sqlite_query y UpsertResult neutral; además ambas tareas modifican contracts.py y deben serializarse.

## Implementation Blueprint

### Steps (in order)

1. Implementar esquema y helpers privados de conexión/transacción — porque toda operación debe cerrar recursos y aislar tenant.
2. Completar CRUD y recorridos con los contratos existentes — porque el mismo objeto debe satisfacer ambos ABCs.
3. Conectar validador y límites de ejecución — porque el AST no impide consultas costosas.
4. Añadir factory lazy y pruebas adversarias — porque SQLite debe funcionar sin Arango instalado.

### `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py` (CREATE)

```python
"""Tenant-isolated SQLite ontology instance graph."""
from __future__ import annotations
import logging
from pathlib import Path
from collections.abc import Mapping
from typing import Any, ClassVar
import aiosqlite
from parrot.knowledge.ontology.contracts import DynamicQuery, GraphDocumentStore, OntologyTraversalStore, UpsertResult
from parrot.knowledge.ontology.schema import TenantContext, TraversalPattern
from parrot.knowledge.ontology.exceptions import QueryDialectMismatch, QueryValidationError, TraversalPatternUnavailable
from parrot.knowledge.ontology.sqlite_validation import validate_sqlite_query

class SQLiteOntologyGraphStore(GraphDocumentStore, OntologyTraversalStore):
    """Backend async por tenant, transaccional y acotado; contratos completos."""
    dialect: ClassVar[str] = 'sqlite'
    def __init__(self, root: Path | str) -> None:
        """Raíz de archivos; sin conexiones al importar."""
        self.logger = logging.getLogger(__name__)
        self._root = Path(root)
    async def initialize_tenant(self, ctx: TenantContext) -> None:
        """Esquema idempotente; rechaza tenant/ruta/schema incompatibles."""
        ...  # FILL IN: initialize_tenant conforme a Scope y AC de esta tarea.
    async def ensure_collection(self, ctx: TenantContext, name: str, edge: bool=False) -> None:
        """Valida nombre/tipo; no convierte una colección existente."""
        ...  # FILL IN: ensure_collection conforme a Scope y AC de esta tarea.
    async def upsert_nodes(self, ctx: TenantContext, collection: str, nodes: list[dict[str, Any]], key_field: str) -> UpsertResult:
        """Fusiona/reactiva atómicamente; rollback completo ante error."""
        ...  # FILL IN: upsert_nodes conforme a Scope y AC de esta tarea.
    async def create_edges(self, ctx: TenantContext, edge_collection: str, edges: list[dict[str, Any]]) -> int:
        """Aristas únicas, extremos válidos, batch atómico."""
        ...  # FILL IN: create_edges conforme a Scope y AC de esta tarea.
    async def get_all_nodes(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:
        """Nodos activos ordenados por ID."""
        ...  # FILL IN: get_all_nodes conforme a Scope y AC de esta tarea.
    async def soft_delete_nodes(self, ctx: TenantContext, collection: str, keys: list[str]) -> None:
        """Marca inactivos sin destruir datos."""
        ...  # FILL IN: soft_delete_nodes conforme a Scope y AC de esta tarea.
    async def get_document(self, ctx: TenantContext, collection: str, key: str) -> dict[str, Any] | None:
        """Nodo activo del tenant o None."""
        ...  # FILL IN: get_document conforme a Scope y AC de esta tarea.
    async def upsert_document(self, ctx: TenantContext, collection: str, doc: dict[str, Any]) -> None:
        """Upsert por _key con reglas del batch."""
        ...  # FILL IN: upsert_document conforme a Scope y AC de esta tarea.
    async def insert_document(self, ctx: TenantContext, collection: str, doc: dict[str, Any]) -> None:
        """ValueError ante duplicado o documento inválido."""
        ...  # FILL IN: insert_document conforme a Scope y AC de esta tarea.
    async def remove_document(self, ctx: TenantContext, collection: str, key: str) -> bool:
        """Elimina documento y aristas incidentes en una transacción."""
        ...  # FILL IN: remove_document conforme a Scope y AC de esta tarea.
    async def query_documents(self, ctx: TenantContext, collection: str, filters: dict[str, Any] | None=None, sort_desc: str | None=None, limit: int | None=None) -> list[dict[str, Any]]:
        """Igualdad/orden validados, valores parametrizados."""
        ...  # FILL IN: query_documents conforme a Scope y AC de esta tarea.
    async def get_all_edges(self, ctx: TenantContext, collection: str) -> list[dict[str, Any]]:
        """Aristas físicas para reconciliación."""
        ...  # FILL IN: get_all_edges conforme a Scope y AC de esta tarea.
    async def edges_incident(self, ctx: TenantContext, collection: str, node_id: str) -> list[dict[str, Any]]:
        """Aristas entrantes/salientes del ID validado."""
        ...  # FILL IN: edges_incident conforme a Scope y AC de esta tarea.
    async def remove_edge_by_triple(self, ctx: TenantContext, collection: str, source_id: str, target_id: str, kind: str) -> bool:
        """Elimina exclusivamente la arista indicada."""
        ...  # FILL IN: remove_edge_by_triple conforme a Scope y AC de esta tarea.
    async def is_reachable(self, ctx: TenantContext, start_id: str, target_id: str, *, edge_collection: str, max_depth: int, direction: str='outbound') -> bool:
        """Recorrido parametrizado de nodos activos, ciclos/profundidad acotados."""
        ...  # FILL IN: is_reachable conforme a Scope y AC de esta tarea.
    async def get_document_by_id(self, ctx: TenantContext, doc_id: str) -> dict[str, Any] | None:
        """Valida collection/key y consulta solo el tenant recibido."""
        ...  # FILL IN: get_document_by_id conforme a Scope y AC de esta tarea.
    async def find_by_field(self, ctx: TenantContext, collection: str, field: str, value: Any, *, filters: Mapping[str, Any] | None=None, limit: int=2) -> list[dict[str, Any]]:
        """Búsqueda exacta parametrizada, campo validado."""
        ...  # FILL IN: find_by_field conforme a Scope y AC de esta tarea.
    async def search_by_name(self, ctx: TenantContext, collection: str, needle: str, *, field: str='name', filters: Mapping[str, Any] | None=None, limit: int=10) -> list[dict[str, Any]]:
        """Substring case-insensitive; % y _ de needle son literales."""
        ...  # FILL IN: search_by_name conforme a Scope y AC de esta tarea.
    async def execute_pattern(self, ctx: TenantContext, pattern: TraversalPattern, params: Mapping[str, Any], collection_binds: Mapping[str, str] | None=None) -> list[dict[str, Any]]:
        """Patrón declarado y SQL sqlite; TraversalPatternUnavailable si falta."""
        ...  # FILL IN: execute_pattern conforme a Scope y AC de esta tarea.
    async def execute_query(self, ctx: TenantContext, query: DynamicQuery) -> list[dict[str, Any]]:
        """Lectura validada; QueryDialectMismatch/QueryValidationError; sin fallback."""
        ...  # FILL IN: execute_query conforme a Scope y AC de esta tarea.
```

**Why**: Implementar los 20 métodos abstractos en un backend concreto; centralizar transacciones y validaciones en helpers privados, sin stubs finales.

### `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` (MODIFY)

```python
# Anchor: `    factory = _ONTOLOGY_BACKENDS.get(backend)` (verified contracts.py:198).
# occurrences: 1 (verified: grep -c '    factory = _ONTOLOGY_BACKENDS.get(backend)' packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py)
# AFTER its existing `if factory is not None: return factory(**options)` block:
    if backend == "sqlite":
        from parrot.knowledge.ontology.sqlite_store import SQLiteOntologyGraphStore
        return SQLiteOntologyGraphStore(**options)
# FILL IN: include sqlite in docstring and known backends error; preserve registered override priority.
# Predecessor moves UpsertResult in this file: recheck this unique anchor after it lands.
```

**Why**: Seleccionar SQLite lazy después de factories registradas y antes de Arango conserva overrides y evita importaciones opcionales.

### `packages/ai-parrot/tests/knowledge/ontology/test_sqlite_store.py` (CREATE)

```python
"""Concrete SQLite instance store contract tests."""
from __future__ import annotations
from pathlib import Path
import pytest
from parrot.knowledge.ontology.contracts import create_ontology_graph_store, DynamicQuery
from parrot.knowledge.ontology.schema import TenantContext, MergedOntology

@pytest.mark.asyncio
async def test_crud_and_reopen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Dos tenants, mismos IDs: upsert counters, merge/reactivación, duplicados, orden, filtros y persistencia."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_edges_and_reachability(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Deduplicar triples; recorridos por dirección, ciclos y profundidad 1–10; cero salto no basta."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_atomicity_and_active_views(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Batch inválido/cancelado revierte; soft deletion oculta nodo y aristas; remove borra incidentes."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_path_and_query_boundaries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Rechazar tenant vacío, symlinks, schema desconocido, binds colisionados, dialecto/patrón no declarado."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.

@pytest.mark.asyncio
async def test_query_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """1001 filas/deadline fallan sin truncar; siguiente consulta funciona; cancelación propagada."""
    ...  # FILL IN: construir entradas y asserts observables descritos en el docstring.
```

**Why**: Aislar cada caso con tmp_path y dobles locales: las pruebas no deben consultar servicios externos.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `packages/ai-parrot/src/parrot/knowledge/ontology/contracts.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `packages/ai-parrot/tests/knowledge/ontology/test_sqlite_store.py` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.

## Acceptance Criteria

- [ ] AC1–2: instancia concreta, CRUD y recorridos completos, persistencia y rollback.
- [ ] AC3: consultas/patrones/binds inválidos y límites fallan sin mutación ni datos parciales.
- [ ] AC4: registered factory gana; camino SQLite no importa graph_store ni Arango.
- [ ] Todos los recursos cierran tras éxito/error/cancelación; siguiente operación viable.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/ontology/test_sqlite_store.py -q`

## Test Specification

Fixtures locales construyen TenantContext/MergedOntology sin servidor. Parametrizar métodos públicos y errores; usar progress-handler/deadline controlado para límites, sin sleeps largos ni tiempo de pared frágil.

En worktree, activar el venv compartido y usar `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src` para las pruebas declaradas; no ejecutar `uv sync`. Guardar logs bajo `artifacts/logs/FEAT-998/`. Los nuevos tests se crean con esta tarea o proceden de una dependencia explícita; no interpretar su ausencia actual como un skip.

## Agent Instructions

1. Trabajar en el worktree de FEAT-998 con el flujo sdd-start; leer spec y verificar dependencias done en `sdd/tasks/index/ontology-agent.json`.
2. Revalidar contratos y anchors antes de editar. Para archivo creado por dependencia, comprobar el anchor planificado tras su aterrizaje. Informar drift, no inventar APIs.
3. Implementar solo archivos declarados; completar blueprint y Acceptance Criteria. No revertir cambios de otros agentes; adaptar las ediciones al estado de dependencias.
4. Ejecutar Validation Commands, Black/ruff aplicables y registrar evidencia. Commit solo archivos de tarea y estado SDD propio.
5. Cerrar mediante `parrot sdd task close TASK-6277 ontology-agent verified`; no mover task files manualmente.

## Completion Note


- Task: TASK-6277
- Feature: ontology-agent
- Implementation SHA: 72395f16fae409f5324647d77aea61599f1fdca3
- Closed at (UTC): 2026-12-09T14:57:40+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 591s · Tokens: 2717424/34476 |
