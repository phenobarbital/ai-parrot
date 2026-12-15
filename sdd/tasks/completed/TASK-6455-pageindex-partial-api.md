# TASK-6455: API PageIndex: extract y búsqueda parcial opcional

---

**Feature**: FEAT-1028 — PageIndex Partial Search
**Spec**: `sdd/specs/pageindex-partial-search.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6451, TASK-6453, TASK-6454
**Assigned-to**: unassigned

## Context

Implementa M5 de la spec aprobada, con alcance verificable y sin cambiar las decisiones de §2. Consumes search_fragments from TASK-6451, extraction/render/global-cursor helpers from TASK-6453, and published manifests/index_partial plus shared toolkit.py from TASK-6454.

## Scope

**Ladder**: R7 · reuses `toolkit.py:1818`, `bookstore/library.py:777`; ausencia N5 · est. ~240 LOC

La estimación es la fila del módulo completo, compartida entre sus tareas; no sumar la fila repetida.

- Exponer firmas exactas de §3 y herramientas pageindex_extract/search/retrieve; parámetros nuevos StrictInt y validación directa Python + schema LLM antes de leer/proveedor.
- Resolver un único snapshot, revisión/manifiesto esperados y elegibilidad por categorías AND/metadata/ownership antes de ranking y antes de emitir. Mapa ausente en cualquier documento elegible exige reindex_required con IDs.
- Presupuesto global12000/pasaje4000/fragmentos3, techo read_max_chars, sin mínimo500. Cursores globales ps1 repetidos como response_cursor en cada resultado; validación completa de query/filtros/ranking/snapshot.
- Resolver metadata.source_url del snapshot, solo HTTP(S) sin credenciales, #page final por cita; completar URLs mediante helpers privados antes de contar presentación. retrieve devuelve str parcial y línea de continuación sin recortar luego texto citado.
- Añadir readiness/identidad/longitudes/conteos a list_documents/outline. partial=False conserva firmas posicionales/retornos/resultados y rechaza cursor parcial; extract visible sin LLM, index_partial permanece escritura.

**NOT in scope**: otros módulos/archivos, nuevos símbolos públicos fuera de §3, dependencias, UI, endpoints, OCR, migración de bibliotecas reales, benchmarks de un corpus no suministrado.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` | MODIFY | Lectura directa, modo parcial y schemas |
| `packages/ai-parrot/tests/knowledge/pageindex/test_partial_integration.py` | CREATE | Pipeline, schemas, filtros, costes y regresión |
| `packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py` | MODIFY | Integración (orquestador): añadir extract a _READ_DELEGATES; TASK-6457 conserva el resto de la fachada |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py` | MODIFY | Corrección de revisión: un tema sobredimensionado se reduce a los párrafos de la ventana del hit |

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

Planned imports: `from parrot.knowledge.pageindex.partial import extract_range, select_excerpts` (TASK-6452, TASK-6453); search_fragments TASK-6451, manifest store/index TASK-6454.

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:225
class PageIndexToolkit(AbstractToolkit):
    write_tools: frozenset[str] = frozenset({'pageindex_create_tree', 'pageindex_delete_tree', 'pageindex_rename_tree', 'pageindex_vacuum_tree', 'pageindex_optimize', 'pageindex_index_segments', 'pageindex_insert_markdown', 'pageindex_insert_ebook', 'pageindex_insert_content', 'pageindex_import_file', 'pageindex_import_pdf', 'pageindex_import_folder', 'pageindex_tag_node', 'pageindex_add_node', 'pageindex_update_node', 'pageindex_update_node_content', 'pageindex_delete_node'})
    llm_dependent_tools: frozenset[str] = frozenset({'pageindex_insert_content', 'pageindex_import_file', 'pageindex_import_folder', 'pageindex_search_documents_scoped', 'pageindex_agentic_retrieve'})

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1818
async def search(self, tree_name: str, query: str, top_k: int=10, use_bm25: bool=True, use_llm_walk: Optional[bool]=None, rerank: bool=False, categories: Optional[list[str]]=None, metadata_filter: Optional[dict[str, Any]]=None) -> list[dict[str, Any]]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1891
async def retrieve(self, tree_name: str, query: str, top_k: int=5) -> str:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1198
async def read_pages(self, tree_name: str, doc_id: str, pages: str, max_chars: int=12000, cursor: Optional[str]=None) -> dict[str, Any]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1245
async def read_segments(self, tree_name: str, doc_id: Optional[str]=None, start: Optional[int]=None, end: Optional[int]=None, node_id: Optional[str]=None, max_chars: int=12000, cursor: Optional[str]=None) -> dict[str, Any]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:775
def get_tools(self, permission_context: Any=None, resolver: Any=None) -> list:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:505
def _authorize_write(self, tree_name: str, op: str) -> None:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1098
async def list_documents(self, tree_name: str) -> list[dict[str, Any]]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1168
async def outline(self, tree_name: str, node_id: Optional[str]=None, max_depth: int=3, max_chars: int=6000) -> dict[str, Any]:
    # Existing implementation, not a new declaration.
```

### Does NOT Exist

- extract y los nuevos kwargs no existen en base.
- El presupuesto del lector legacy aplica mínimo500; el nuevo no.
- read_segments no cambia a semántica de caracteres.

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
      "path": "packages/ai-parrot/tests/knowledge/pageindex/test_partial_integration.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.search",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.retrieve",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.read_pages",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.read_segments",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.get_tools",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit._authorize_write",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.list_documents",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.outline"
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

1. Exponer firmas exactas de §3 y herramientas pageindex_extract/search/retrieve; parámetros nuevos StrictInt y validación directa Python + schema LLM antes de leer/proveedor. — **why**: garantizar el contrato observable definido por la spec.
2. Resolver un único snapshot, revisión/manifiesto esperados y elegibilidad por categorías AND/metadata/ownership antes de ranking y antes de emitir. Mapa ausente en cualquier documento elegible exige reindex_required con IDs. — **why**: mantener procedencia e identidad sin alterar compatibilidad.
3. Presupuesto global12000/pasaje4000/fragmentos3, techo read_max_chars, sin mínimo500. Cursores globales ps1 repetidos como response_cursor en cada resultado; validación completa de query/filtros/ranking/snapshot. — **why**: hacer explícitos los límites y fallos entre capas.
4. Resolver metadata.source_url del snapshot, solo HTTP(S) sin credenciales, #page final por cita; completar URLs mediante helpers privados antes de contar presentación. retrieve devuelve str parcial y línea de continuación sin recortar luego texto citado. — **why**: evitar estados incoherentes y regresiones de integración.
5. Añadir readiness/identidad/longitudes/conteos a list_documents/outline. partial=False conserva firmas posicionales/retornos/resultados y rechaza cursor parcial; extract visible sin LLM, index_partial permanece escritura. — **why**: cerrar exposición pública con la política ya existente.
6. Ejecutar pruebas propias y revisar todos los criterios — **why**: confirmar evidencia antes de cerrar TASK-6455.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` (MODIFY)

```python
# ATTACH within/revise `class PageIndexToolkit(AbstractToolkit):` (verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:225)
# occurrences: 1 (verified: grep -Fxc, HEAD 7911391d7520)
from parrot.knowledge.pageindex.partial import extract_range, select_excerpts

# Within PageIndexToolkit: add extract, revise search/retrieve in place, keep old positional args.
async def extract(
    self, tree_name: str, doc_id: str, *, page: Optional[StrictInt] = None,
    paragraph: Optional[StrictInt] = None, seq: Optional[StrictInt] = None,
    start: Optional[StrictInt] = None, end: Optional[StrictInt] = None,
    max_chars: StrictInt = 12000, cursor: Optional[str] = None,
    expected_revision: Optional[str] = None, expected_manifest: Optional[str] = None,
) -> dict[str, Any]:
    """Extract exact known coordinates from one snapshot without retrieval or provider calls."""
    # FILL IN: strict validation, pin snapshot, expected identities and call extract_range — AC-1.
    raise NotImplementedError

async def search(
    self, tree_name: str, query: str, top_k: int = 10,
    use_bm25: bool = True, use_llm_walk: Optional[bool] = None,
    rerank: bool = False, categories: Optional[list[str]] = None,
    metadata_filter: Optional[dict[str, Any]] = None, *, partial: bool = False,
    max_chars: StrictInt = 12000, max_passage_chars: StrictInt = 4000,
    max_fragments: StrictInt = 3, cursor: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Preserve legacy search; opt in to scope-safe partial evidence with a global budget."""
    # FILL IN: retain existing body for partial=False; reject partial cursors there — AC-4.
    # FILL IN: eligibility, search_fragments, select_excerpts, URL/cost/global continuation — AC-2.
    raise NotImplementedError

async def retrieve(
    self, tree_name: str, query: str, top_k: int = 5, *, partial: bool = False,
    max_chars: StrictInt = 12000, max_passage_chars: StrictInt = 4000,
    max_fragments: StrictInt = 3, cursor: Optional[str] = None,
) -> str:
    """Return legacy text or final partial rendered text with explicit continuation."""
    # FILL IN: preserve legacy branch; partial branch consumes search without body aggregation — AC-4.
    raise NotImplementedError

# FILL IN: additive metadata in list_documents/outline; schema/tool classification — AC-3.
# Validate all new numeric values before wrapper coercion or reads/provider calls.
# Use snapshot source_url only through private URL helpers; no new public signatures.
```

**Why**: Lectura directa, modo parcial y schemas. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### `packages/ai-parrot/tests/knowledge/pageindex/test_partial_integration.py` (CREATE)

```python
"""PageIndex partial API integration and compatibility."""
import pytest
from pathlib import Path

def test_import_extract_search_pipeline(tmp_path: Path) -> None:
    """Synthetic imports support paragraph/slice extraction and partial continuation."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_tool_schema_and_error_fidelity(tmp_path: Path) -> None:
    """Python/tool schemas preserve strict integers, error codes and write policy."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_filtered_expansion_no_scope_leak(tmp_path: Path) -> None:
    """Eligibility and snapshot constraints cover ranking, expansion and headers."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_legacy_default_unchanged(tmp_path: Path) -> None:
    """Positional legacy defaults and string retrieve remain compatible."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_output_reduction_with_complete_evidence(tmp_path: Path) -> None:
    """Both expected excerpts fit while rendered output shrinks versus full body."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError
```

**Why**: Pipeline, schemas, filtros, costes y regresión. El punto de partida contiene el archivo nuevo; completar sus invariantes sin añadir interfaces fuera de la spec. Los casos de Test Specification acotan los FILL IN.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.
- [ ] `packages/ai-parrot/tests/knowledge/pageindex/test_partial_integration.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.

## Acceptance Criteria

- [ ] AC-1: página36/párrafo3/[125:300] en API/tools devuelven los mismos spans sin búsqueda; invalid_range/invalid_budget conservan código.
- [ ] AC-2: filtros/scope/ownership y cursores cubren también expansión/encabezados; URLs corresponden a páginas finales y no revelan credenciales/rutas.
- [ ] AC-3: readiness/longitudes disponibles sin descargar texto; read_only bloquea index_partial Python/tool y extract funciona sin LLM.
- [ ] AC-4: partial=False coincide con golden legacy; retrieve parcial es str sin recorte posterior; tests reportan tamaños y latencia fría/caliente sin SLA artificial.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/pageindex/test_partial_integration.py packages/ai-parrot/tests/knowledge/pageindex/test_read_tools.py -q`

## Test Specification

PDF sintético temporal con PyMuPDF existente, páginas vacías y tablas; fixtures de35 correos, query con dos spans esperados y presupuesto bajo. Probar respuesta multipasaje con cursor idéntico y avance global, query/filter/config/generation alterados, aumento vs reducción. Herramienta real valida bool/string sin coerción. Reimportar concurrentemente, editar body y verificar revisión antigua no presentada como actual. Medir caracteres y latencia con reloj monotónico y escribir resultados en artifacts/logs/FEAT-1028/, sin thresholds ni red.

Activar `.venv` compartida y ejecutar con `PYTHONPATH=packages/ai-parrot/src` en worktree; no `uv sync`. Guardar logs en `artifacts/logs/FEAT-1028/`. Ejecutar black (120 columnas) y ruff en los archivos Python modificados. Los tests del blueprint son scaffolds de planificación; todos deben implementar aserciones reales y no contener stubs al finalizar.

## Agent Instructions

1. Ejecutar dentro del worktree de FEAT-1028 provisionado por `$sdd-start`; no implementar en dev.
2. Leer `sdd/specs/pageindex-partial-search.spec.md` y comprobar dependencias done en `sdd/tasks/index/pageindex-partial-search.json`.
3. Revalidar imports, firmas y anclas (incluidas las creadas por dependencias); actualizar el contrato antes de editar ante drift, no inventar APIs.
4. Declarar plan breve y completar solo los archivos de esta tarea; conservar cambios ajenos.
5. Implementar los blueprints, resolver cada FILL IN, ejecutar Validation Commands y las comprobaciones de formato/lint aplicables.
6. Commit únicamente de archivos declarados. Cerrar mediante `parrot sdd task finalize` con TaskCompletionEvidence real y HEAD exacto; el finalizador escribe Completion Note y mueve el archivo. No usar close_task.sh ni mover archivos manualmente.

## Completion Note


- Task: TASK-6455
- Feature: pageindex-partial-search
- Implementation SHA: 286a8ce550c797981c1efe0456769027ac7ded29
- Closed at (UTC): 2026-12-15T00:26:21+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a · Residual red: bookstore test_facade_serves_same_names_as_pageindex_toolkit (retrieve/search partial params) is owned by TASK-6457 |
