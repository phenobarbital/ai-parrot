# TASK-6454: Importación v2, reindexación explícita e invalidación

---

**Feature**: FEAT-1028 — PageIndex Partial Search
**Spec**: `sdd/specs/pageindex-partial-search.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6450
**Assigned-to**: unassigned

## Context

Implementa M2 de la spec aprobada, con alcance verificable y sin cambiar las decisiones de §2. Consumes set_partial/save_partial/load_partial and extends test_partial_publication.py from TASK-6450; fragment build from TASK-6449 is transitive.

## Scope

**Ladder**: R7 · reuses `segment_store.py:65`, `generation.py:176`; ausencia N2 · est. ~220 LOC

La estimación es la fila del módulo completo, compartida entre sus tareas; no sumar la fila repetida.

- Integrar captura canónica en import_pdf, insert_markdown, insert_ebook e insert_content antes de descartar _pages/textos de sección; conservar páginas vacías y no reconstruir fuentes perdidas.
- Preparar manifiesto/embeddings fuera del lock; hash/layout v2, revision.segmenter=v2, set_partial junto a revisión. Hash final incorpora referencia semántica sin ciclo de identidad matriz/manifiesto.
- Añadir index_partial autorizado; reconstruir solo desde unidades canónicas persistidas, reindex_required cuando faltan. Respuesta exacta tree_name/doc_id/revision/manifest_id/generation/windows/semantic_status.
- Deduplicación legacy informa partial_ready=false y acción de reimportación sin duplicar; editar cuerpo retira elegibilidad parcial en la misma transacción; delete/optimize/rename conservan ownership y referencias.
- Registrar pageindex_index_partial en write_tools al introducirlo para que nunca quede visible como lectura en read_only.

**NOT in scope**: otros módulos/archivos, nuevos símbolos públicos fuera de §3, dependencias, UI, endpoints, OCR, migración de bibliotecas reales, benchmarks de un corpus no suministrado.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` | MODIFY | Preparación, index_partial y lifecycle de imports |
| `packages/ai-parrot/tests/knowledge/pageindex/test_partial_publication.py` | MODIFY | Reindexado, deduplicación e invalidación |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py` | MODIFY | Integración (orquestador): delegar index_partial en _WRITE_DELEGATES para que la fachada sirva los mismos nombres que PageIndexToolkit; TASK-6457 conserva el resto de la fachada |

## Codebase Contract (Anti-Hallucination)

Base verificada estáticamente: `7911391d7520d44d5bd97c88ee54dd8041b76796`. Se releen firmas y se ejecuta `grep -Fxc` por ancla actual. Las dependencias futuras se identifican como tales, no como código ya existente.

### Verified Imports

```python
from typing import Any
from pathlib import Path
import pytest
```

Imports stdlib son de Python; Pydantic/numpy/pytest son dependencias existentes. Los símbolos de repositorio se verifican en las firmas siguientes. Imports de dependencias SDD se permiten solo después de comprobar su entrega.

Planned imports: `from parrot.knowledge.pageindex.partial import build_offset_manifest, canonical_revision_id` (TASK-6447); matrix methods TASK-6449, set_partial/load_partial TASK-6450.

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:225
class PageIndexToolkit(AbstractToolkit):
    write_tools: frozenset[str] = frozenset({'pageindex_create_tree', 'pageindex_delete_tree', 'pageindex_rename_tree', 'pageindex_vacuum_tree', 'pageindex_optimize', 'pageindex_index_segments', 'pageindex_insert_markdown', 'pageindex_insert_ebook', 'pageindex_insert_content', 'pageindex_import_file', 'pageindex_import_pdf', 'pageindex_import_folder', 'pageindex_tag_node', 'pageindex_add_node', 'pageindex_update_node', 'pageindex_update_node_content', 'pageindex_delete_node'})
    llm_dependent_tools: frozenset[str] = frozenset({'pageindex_insert_content', 'pageindex_import_file', 'pageindex_import_folder', 'pageindex_search_documents_scoped', 'pageindex_agentic_retrieve'})

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1527
async def index_segments(self, tree_name: str, node_id: Optional[str]=None) -> dict[str, Any]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:505
def _authorize_write(self, tree_name: str, op: str) -> None:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:2598
def _stage_document(self, txn: WriteTransaction, revision: DocumentRevision, roots: list[dict[str, Any]]) -> None:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:2613
def _new_revision(doc_id: str, segments: list, source: SourceInfo, report: Optional[ScanReport]) -> DocumentRevision:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:2825
async def update_node_content(self, tree_name: str, node_id: str, body: str) -> dict[str, Any]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:2296
async def import_pdf(self, tree_name: str, pdf_path: str, parent_node_id: Optional[str]=None, with_summaries: bool=True, with_doc_description: bool=False, doc_id: Optional[str]=None, structure_mode: str='auto') -> dict[str, Any]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:2094
async def insert_markdown(self, tree_name: str, markdown: str, parent_node_id: Optional[str]=None, doc_name: Optional[str]=None, doc_id: Optional[str]=None) -> dict[str, Any]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:2174
async def insert_ebook(self, tree_name: str, sections: list[dict[str, Any]], parent_node_id: Optional[str]=None, doc_id: Optional[str]=None) -> dict[str, Any]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:2251
async def insert_content(self, tree_name: str, content: str, parent_node_id: Optional[str]=None, hint: Optional[str]=None) -> dict[str, Any]:
    # Existing implementation, not a new declaration.
```

### Does NOT Exist

- index_partial no existe en base.
- index_segments legacy no recupera Markdown original por página.
- Documento deduplicado no implica mapa v2 disponible.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/pageindex/test_partial_publication.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.index_segments",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit._authorize_write",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit._stage_document",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit._new_revision",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.update_node_content",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.import_pdf",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.insert_markdown",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.insert_ebook",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.insert_content"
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

- `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` — contrato existente verificado.

## Implementation Blueprint

### Steps (in order)

1. Integrar captura canónica en import_pdf, insert_markdown, insert_ebook e insert_content antes de descartar _pages/textos de sección; conservar páginas vacías y no reconstruir fuentes perdidas. — **why**: garantizar el contrato observable definido por la spec.
2. Preparar manifiesto/embeddings fuera del lock; hash/layout v2, revision.segmenter=v2, set_partial junto a revisión. Hash final incorpora referencia semántica sin ciclo de identidad matriz/manifiesto. — **why**: mantener procedencia e identidad sin alterar compatibilidad.
3. Añadir index_partial autorizado; reconstruir solo desde unidades canónicas persistidas, reindex_required cuando faltan. Respuesta exacta tree_name/doc_id/revision/manifest_id/generation/windows/semantic_status. — **why**: hacer explícitos los límites y fallos entre capas.
4. Deduplicación legacy informa partial_ready=false y acción de reimportación sin duplicar; editar cuerpo retira elegibilidad parcial en la misma transacción; delete/optimize/rename conservan ownership y referencias. — **why**: evitar estados incoherentes y regresiones de integración.
5. Registrar pageindex_index_partial en write_tools al introducirlo para que nunca quede visible como lectura en read_only. — **why**: cerrar exposición pública con la política ya existente.
6. Ejecutar pruebas propias y revisar todos los criterios — **why**: confirmar evidencia antes de cerrar TASK-6454.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` (MODIFY)

```python
# ATTACH within/revise `class PageIndexToolkit(AbstractToolkit):` (verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:225)
# occurrences: 1 (verified: grep -Fxc, HEAD 7911391d7520)
from parrot.knowledge.pageindex.partial import build_offset_manifest, canonical_revision_id

# Add within PageIndexToolkit; register pageindex_index_partial in existing write_tools.
async def index_partial(self, tree_name: str, doc_id: str) -> dict[str, Any]:
    """Explicitly rebuild from stored canonical units under the normal write policy."""
    self._authorize_write(tree_name, "index_partial")
    # FILL IN: pin snapshot, require canonical units and prepare artifacts outside lock — AC-1–AC-2.
    # FILL IN: publish matching revision/ref with set_partial and return the §3 result — AC-2.
    raise NotImplementedError

# FILL IN: import_pdf consumes captured _pages before they are discarded — AC-1.
# FILL IN: markdown/ebook/content use original section texts before segmentation — AC-1.
# FILL IN: _new_revision/_stage_document v2 path and strict dedup readiness — AC-2–AC-3.
# FILL IN: update_node_content removes all document partial_refs with body_edited in same txn — AC-4.
# Retain v1 behavior for legacy calls; no implicit canonical reconstruction or live-library migration.
```

**Why**: Preparación, index_partial y lifecycle de imports. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### `packages/ai-parrot/tests/knowledge/pageindex/test_partial_publication.py` (MODIFY)

```python
# AFTER dependency TASK-6450: attach after `"""Atomic partial artifact publication and document lifecycle."""`.
# occurrences: 1 expected from that dependency blueprint; 0 in current checkout.
# FILL IN: verify grep -Fxc and record actual line/count after dependency lands;
# stop on missing/ambiguous anchor. This is a planned anchor, not verified existing code.
import pytest
from pathlib import Path

def test_partial_index_lifecycle(tmp_path: Path) -> None:
    """Canonical rebuild is explicit, idempotent and denied under read-only."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_reimport_readiness(tmp_path: Path) -> None:
    """Legacy dedup reports required migration without duplicating a document."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_edit_delete_optimize_rename(tmp_path: Path) -> None:
    """Document edits invalidate partial eligibility and tree mutations retain ownership."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError
```

**Why**: Reindexado, deduplicación e invalidación. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.
- [ ] `packages/ai-parrot/tests/knowledge/pageindex/test_partial_publication.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.

## Acceptance Criteria

- [ ] AC-1: imports nuevos conservan texto canónico exacto; ausencia de fuente produce reindex_required, sin falsa migración.
- [ ] AC-2: index_partial comprueba permiso antes de proveedor/escritura y publica referencias coherentes; mismo contenido es idempotente.
- [ ] AC-3: dedup de v1 informa partial_ready=false/reimportación y no duplica; v1 sigue legible.
- [ ] AC-4: body_edited invalida todo el documento; delete/rename/optimize y snapshots conservan referencias/ownership correctos.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/pageindex/test_partial_publication.py packages/ai-parrot/tests/knowledge/pageindex/test_generation_integration.py -q`

## Test Specification

Stubs locales de builders para PDF/ebook y documentos sintéticos; distinguir primera importación, dedup legacy, reimportación completa y rebuild de mapa existente. Instrumentar lock/proveedor para comprobar preparación fuera del lock. Publicar mientras se mantiene lector viejo; invalidar un hijo y comprobar todas las raíces del doc. No migrar biblioteca real.

Activar `.venv` compartida y ejecutar con `PYTHONPATH=packages/ai-parrot/src` en worktree; no `uv sync`. Guardar logs en `artifacts/logs/FEAT-1028/`. Ejecutar black (120 columnas) y ruff en los archivos Python modificados. Los tests del blueprint son scaffolds de planificación; todos deben implementar aserciones reales y no contener stubs al finalizar.

## Agent Instructions

1. Ejecutar dentro del worktree de FEAT-1028 provisionado por `$sdd-start`; no implementar en dev.
2. Leer `sdd/specs/pageindex-partial-search.spec.md` y comprobar dependencias done en `sdd/tasks/index/pageindex-partial-search.json`.
3. Revalidar imports, firmas y anclas (incluidas las creadas por dependencias); actualizar el contrato antes de editar ante drift, no inventar APIs.
4. Declarar plan breve y completar solo los archivos de esta tarea; conservar cambios ajenos.
5. Implementar los blueprints, resolver cada FILL IN, ejecutar Validation Commands y las comprobaciones de formato/lint aplicables.
6. Commit únicamente de archivos declarados. Cerrar mediante `parrot sdd task finalize` con TaskCompletionEvidence real y HEAD exacto; el finalizador escribe Completion Note y mueve el archivo. No usar close_task.sh ni mover archivos manualmente.

## Completion Note


- Task: TASK-6454
- Feature: pageindex-partial-search
- Implementation SHA: 0443aa5c135edb951a8184c9cc70f9954f13f958
- Closed at (UTC): 2026-12-14T23:33:41+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a · review fixes recorded in review: b13fc809 (TASK-6447 manifest validator, feedback coder-feedback:faaedb7ccb1d98cd0a92e2c2), 0443aa5c (bookstore facade delegates index_partial) |
