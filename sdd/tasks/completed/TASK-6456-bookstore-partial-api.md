# TASK-6456: Extracción y búsqueda parcial en Bookstore

---

**Feature**: FEAT-1028 — PageIndex Partial Search
**Spec**: `sdd/specs/pageindex-partial-search.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6455
**Assigned-to**: unassigned

## Context

Implementa M5 de la spec aprobada, con alcance verificable y sin cambiar las decisiones de §2. Consumes PageIndexToolkit.extract/search and their strict public contract from TASK-6455; owns Bookstore library/toolkit files.

## Scope

**Ladder**: R7 · reuses `toolkit.py:1818`, `bookstore/library.py:777`; ausencia N5 · est. ~240 LOC

La estimación es la fila del módulo completo, compartida entre sus tareas; no sumar la fila repetida.

- Añadir extract y opciones parciales de search_book a Bookstore y BookstoreToolkit con firmas exactas; resolver book/scope/doc una vez por llamada.
- Propagar selección, expected_revision/manifest, presupuesto y cursor; preservar PartialSearchError code/details, no aplanarlo en éxito o mensaje sin atributos.
- Registrar extract en read_tools y mantener BookstoreToolkit de solo lectura; conservar nombres y top_k legacy y campos de identidad del libro.
- Verificar aislamiento de libros homónimos en scopes distintos y schemas equivalentes sin depender de un LLM.

**NOT in scope**: otros módulos/archivos, nuevos símbolos públicos fuera de §3, dependencias, UI, endpoints, OCR, migración de bibliotecas reales, benchmarks de un corpus no suministrado.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/bookstore/library.py` | MODIFY | Resolución libro/scope y delegación |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/toolkit.py` | MODIFY | Herramientas bookstore_extract/search_book |
| `packages/ai-parrot/tests/knowledge/bookstore/test_partial_search.py` | CREATE | Paridad y aislamiento de Bookstore |
| `packages/ai-parrot/tests/knowledge/bookstore/test_toolkit.py` | MODIFY | Integración (orquestador): la superficie de lectura exacta incluye bookstore_extract (16 herramientas) |

## Codebase Contract (Anti-Hallucination)

Base verificada estáticamente: `7911391d7520d44d5bd97c88ee54dd8041b76796`. Se releen firmas y se ejecuta `grep -Fxc` por ancla actual. Las dependencias futuras se identifican como tales, no como código ya existente.

### Verified Imports

```python
from typing import Any, Optional
from pydantic import StrictInt
from pathlib import Path
import pytest
```

Imports stdlib son de Python; Pydantic/numpy/pytest son dependencias existentes. Los símbolos de repositorio se verifican en las firmas siguientes. Imports de dependencias SDD se permiten solo después de comprobar su entrega.

PageIndexToolkit.extract and partial search kwargs are supplied by TASK-6455; verify after it lands.

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:309
class Bookstore:
    # Existing class; relevant methods listed separately.

# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:777
async def search_book(self, book_id: str, query: str, top_k: int=8) -> list[dict[str, Any]]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:1470
async def read_pages(self, book_id: str, pages: str, max_chars: int=12000, cursor: Optional[str]=None) -> dict[str, Any]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:1310
async def _document_of(self, card: Any, toolkit: PageIndexToolkit) -> dict[str, Any]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:1463
def _book_result(card: Any, result: dict[str, Any]) -> dict[str, Any]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/toolkit.py:32
class BookstoreToolkit(AbstractToolkit):
    read_tools: frozenset[str] = frozenset({'agentic_retrieve', 'catalog_search', 'communities', 'find_books', 'get_card', 'get_community', 'get_toc', 'list_books', 'outline', 'read_pages', 'read_section', 'read_segments', 'related_books', 'search', 'search_book'})

# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/toolkit.py:135
async def search_book(self, book_id: str, query: str, top_k: int=8) -> list[dict[str, Any]]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/toolkit.py:201
async def read_pages(self, book_id: str, pages: str, max_chars: int=12000, cursor: Optional[str]=None) -> dict[str, Any]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:742
def resolve_book(self, book_id: str) -> tuple[BookCard, LibraryLocation]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:394
async def _ready_toolkit(self, scope: str) -> PageIndexToolkit:
    # Existing implementation, not a new declaration.
```

### Does NOT Exist

- Bookstore.extract y BookstoreToolkit.extract no existen en base.
- BookstoreToolkit no incorpora index_partial: permanece lectura.
- BookstoreError legacy por sí solo no garantiza code/details.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/bookstore/library.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/bookstore/toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/bookstore/test_partial_search.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore.search_book",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore.read_pages",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore._document_of",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore._book_result",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/toolkit.py#BookstoreToolkit",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/toolkit.py#BookstoreToolkit.search_book",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/toolkit.py#BookstoreToolkit.read_pages",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore.resolve_book",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/library.py#Bookstore._ready_toolkit"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Extender las clases/funciones verificadas, conservar API legacy y usar helpers privados para lógica compartida. No introducir una capa genérica nueva. Cada modificación se limita a los métodos señalados en Scope y Blueprint.

### Key Constraints

- La spec §2 y §3 son normativas; no inventar contratos ni modificar firmas públicas fijadas.
- Python con type hints/docstrings Google; logger del módulo, nunca print; no nuevas dependencias.
- I/O async-first y CPU intensiva nueva en procesos; ningún proveedor real en tests.
- Los FILL IN son instrucciones de planificación: resolverlos todos antes de completar implementación.
- Mantener cambios ajenos; no tocar conftest, manifests ni lockfile.

### References in Codebase

- `packages/ai-parrot/src/parrot/knowledge/bookstore/library.py` — contrato existente verificado.
- `packages/ai-parrot/src/parrot/knowledge/bookstore/toolkit.py` — contrato existente verificado.

## Implementation Blueprint

### Steps (in order)

1. Añadir extract y opciones parciales de search_book a Bookstore y BookstoreToolkit con firmas exactas; resolver book/scope/doc una vez por llamada. — **why**: garantizar el contrato observable definido por la spec.
2. Propagar selección, expected_revision/manifest, presupuesto y cursor; preservar PartialSearchError code/details, no aplanarlo en éxito o mensaje sin atributos. — **why**: mantener procedencia e identidad sin alterar compatibilidad.
3. Registrar extract en read_tools y mantener BookstoreToolkit de solo lectura; conservar nombres y top_k legacy y campos de identidad del libro. — **why**: hacer explícitos los límites y fallos entre capas.
4. Verificar aislamiento de libros homónimos en scopes distintos y schemas equivalentes sin depender de un LLM. — **why**: evitar estados incoherentes y regresiones de integración.
5. Ejecutar pruebas propias y revisar todos los criterios — **why**: confirmar evidencia antes de cerrar TASK-6456.

### `packages/ai-parrot/src/parrot/knowledge/bookstore/library.py` (MODIFY)

```python
# ATTACH within/revise `class Bookstore:` (verified: packages/ai-parrot/src/parrot/knowledge/bookstore/library.py:309)
# occurrences: 1 (verified: grep -Fxc, HEAD 7911391d7520)
async def extract(
    self, book_id: str, *, page: Optional[StrictInt] = None,
    paragraph: Optional[StrictInt] = None, seq: Optional[StrictInt] = None,
    start: Optional[StrictInt] = None, end: Optional[StrictInt] = None,
    max_chars: StrictInt = 12000, cursor: Optional[str] = None,
    expected_revision: Optional[str] = None, expected_manifest: Optional[str] = None,
) -> dict[str, Any]:
    """Resolve one book/scope and delegate strict extraction with book identity."""
    card, loc = self.resolve_book(book_id)
    toolkit = await self._ready_toolkit(loc.scope)
    doc = await self._document_of(card, toolkit)
    result = await toolkit.extract(
        card.tree_name, doc["doc_id"], page=page, paragraph=paragraph, seq=seq,
        start=start, end=end, max_chars=max_chars, cursor=cursor,
        expected_revision=expected_revision, expected_manifest=expected_manifest,
    )
    return self._book_result(card, result)

async def search_book(
    self, book_id: str, query: str, top_k: int = 8, *, partial: bool = False,
    max_chars: StrictInt = 12000, max_passage_chars: StrictInt = 4000,
    max_fragments: StrictInt = 3, cursor: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Forward optional partial retrieval while retaining legacy book search defaults."""
    # FILL IN: preserve existing scope resolution and forward every new kwarg — AC-1–AC-2.
    raise NotImplementedError

# Keep PartialSearchError attributes by propagation; do not catch it as generic ValueError.
# FILL IN: verify all wrapper paths preserve strict schema and readonly behavior — AC-3.
```

**Why**: Resolución libro/scope y delegación. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### `packages/ai-parrot/src/parrot/knowledge/bookstore/toolkit.py` (MODIFY)

```python
# ATTACH within/revise `class BookstoreToolkit(AbstractToolkit):` (verified: packages/ai-parrot/src/parrot/knowledge/bookstore/toolkit.py:32)
# occurrences: 1 (verified: grep -Fxc, HEAD 7911391d7520)
async def extract(
    self, book_id: str, *, page: Optional[StrictInt] = None,
    paragraph: Optional[StrictInt] = None, seq: Optional[StrictInt] = None,
    start: Optional[StrictInt] = None, end: Optional[StrictInt] = None,
    max_chars: StrictInt = 12000, cursor: Optional[str] = None,
    expected_revision: Optional[str] = None, expected_manifest: Optional[str] = None,
) -> dict[str, Any]:
    """Extract exact canonical coordinates from a book without searching it."""
    return await self._bookstore.extract(
        book_id, page=page, paragraph=paragraph, seq=seq, start=start, end=end,
        max_chars=max_chars, cursor=cursor, expected_revision=expected_revision,
        expected_manifest=expected_manifest,
    )

async def search_book(
    self, book_id: str, query: str, top_k: int = 8, *, partial: bool = False,
    max_chars: StrictInt = 12000, max_passage_chars: StrictInt = 4000,
    max_fragments: StrictInt = 3, cursor: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Search one book with optional bounded excerpts and explicit continuation."""
    return await self._bookstore.search_book(
        book_id, query, top_k=max(1, min(top_k, 50)), partial=partial,
        max_chars=max_chars, max_passage_chars=max_passage_chars,
        max_fragments=max_fragments, cursor=cursor,
    )

# FILL IN: add "extract" to read_tools and retain all current read tool names — AC-3.
# Complete Google-style Args/Returns/Raises so tool schemas describe strict slice units.
```

**Why**: Herramientas bookstore_extract/search_book. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### `packages/ai-parrot/tests/knowledge/bookstore/test_partial_search.py` (CREATE)

```python
"""Bookstore and library facade partial retrieval parity."""
import pytest
from pathlib import Path

def test_bookstore_partial_parity(tmp_path: Path) -> None:
    """Library and LLM tool preserve exact slices, budgets and revision expectations."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_bookstore_scope_errors(tmp_path: Path) -> None:
    """Homonymous books cannot cross scope and errors retain code/details."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError
```

**Why**: Paridad y aislamiento de Bookstore. El punto de partida contiene el archivo nuevo; completar sus invariantes sin añadir interfaces fuera de la spec. Los casos de Test Specification acotan los FILL IN.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/bookstore/library.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.
- [ ] `packages/ai-parrot/src/parrot/knowledge/bookstore/toolkit.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.
- [ ] `packages/ai-parrot/tests/knowledge/bookstore/test_partial_search.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.

## Acceptance Criteria

- [ ] AC-1: wrappers Python/tools propagan todos los argumentos de §3 y devuelven los mismos rangos que PageIndex.
- [ ] AC-2: homónimos, scope, revisión/manifiesto y cursor no se mezclan; errores mantienen code/details.
- [ ] AC-3: extract en read_tools sin LLM; ninguna operación nueva de escritura en BookstoreToolkit.
- [ ] AC-4: defaults legacy y top_k anterior se conservan; tests locales no invocan proveedores.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/bookstore/test_partial_search.py -q`

## Test Specification

Spy estricto de toolkit recibe cada kwarg; test integrado con dos scopes y mismo título/doc_id relativo. Comparar dumps de spans ignorando solo identidad de libro añadida. Probar invalid_range, budget_too_small, revision_mismatch y cursor_mismatch por Python y wrapper real; verificar códigos no perdidos.

Activar `.venv` compartida y ejecutar con `PYTHONPATH=packages/ai-parrot/src` en worktree; no `uv sync`. Guardar logs en `artifacts/logs/FEAT-1028/`. Ejecutar black (120 columnas) y ruff en los archivos Python modificados. Los tests del blueprint son scaffolds de planificación; todos deben implementar aserciones reales y no contener stubs al finalizar.

## Agent Instructions

1. Ejecutar dentro del worktree de FEAT-1028 provisionado por `$sdd-start`; no implementar en dev.
2. Leer `sdd/specs/pageindex-partial-search.spec.md` y comprobar dependencias done en `sdd/tasks/index/pageindex-partial-search.json`.
3. Revalidar imports, firmas y anclas (incluidas las creadas por dependencias); actualizar el contrato antes de editar ante drift, no inventar APIs.
4. Declarar plan breve y completar solo los archivos de esta tarea; conservar cambios ajenos.
5. Implementar los blueprints, resolver cada FILL IN, ejecutar Validation Commands y las comprobaciones de formato/lint aplicables.
6. Commit únicamente de archivos declarados. Cerrar mediante `parrot sdd task finalize` con TaskCompletionEvidence real y HEAD exacto; el finalizador escribe Completion Note y mueve el archivo. No usar close_task.sh ni mover archivos manualmente.

## Completion Note


- Task: TASK-6456
- Feature: pageindex-partial-search
- Implementation SHA: 70978583dd8128e0b69dda1c7b705544fbd01b47
- Closed at (UTC): 2026-12-15T00:57:15+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a · Residual red: bookstore test_facade_serves_same_names_as_pageindex_toolkit owned by TASK-6457 |
