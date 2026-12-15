# TASK-6457: Delegación parcial y permisos de LibraryPageIndexToolkit

---

**Feature**: FEAT-1028 — PageIndex Partial Search
**Spec**: `sdd/specs/pageindex-partial-search.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6456
**Assigned-to**: unassigned

## Context

Implementa M5 de la spec aprobada, con alcance verificable y sin cambiar las decisiones de §2. Consumes Bookstore partial wrappers and extends test_partial_search.py created by TASK-6456; underlying PageIndex methods arrive transitively from TASK-6455.

## Scope

**Ladder**: R7 · reuses `toolkit.py:1818`, `bookstore/library.py:777`; ausencia N5 · est. ~240 LOC

La estimación es la fila del módulo completo, compartida entre sus tareas; no sumar la fila repetida.

- Añadir extract a _READ_DELEGATES e index_partial a _WRITE_DELEGATES usando _make_delegator para preservar firma/docstring.
- Actualizar search/retrieve con firmas exactas PageIndex; en partial=True delegar retrieve al toolkit y evitar agregación local de cuerpos/truncado posterior.
- Conservar clasificación/permiso por scope y autorización de escritura antes de delegar; ruta parcial funciona sin LLM aun cuando el camino legacy valida configuración LLM.
- Completar paridad Python/herramientas/fachadas con mismas citas, presupuestos y cursores; sin nuevos endpoints ni API pública extra.

**NOT in scope**: otros módulos/archivos, nuevos símbolos públicos fuera de §3, dependencias, UI, endpoints, OCR, migración de bibliotecas reales, benchmarks de un corpus no suministrado.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py` | MODIFY | Delegates y firmas parciales completas |
| `packages/ai-parrot/tests/knowledge/bookstore/test_partial_search.py` | MODIFY | Paridad de fachada, permisos y no-body-load |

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

Generated delegates target extract/index_partial from TASK-6455/TASK-6454; Bookstore wrappers/tests supplied by TASK-6456.

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:114
class LibraryPageIndexToolkit(AbstractToolkit):
    llm_dependent_tools: frozenset[str] = PageIndexToolkit.llm_dependent_tools

# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:343
async def search(self, tree_name: str, query: str, top_k: int=10, use_bm25: bool=True, use_llm_walk: Optional[bool]=None, rerank: bool=False, categories: Optional[list[str]]=None, metadata_filter: Optional[dict[str, Any]]=None) -> list[dict[str, Any]]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:383
async def retrieve(self, tree_name: str, query: str, top_k: int=5) -> str:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:468
def _make_delegator(name: str, write: bool) -> Callable[..., Any]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:245
async def _aclassify(self, tree_name: str) -> tuple[str, Optional[BookCard], str]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:249
async def _aauthorize(self, tree_name: str, op: str) -> None:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:253
async def _toolkit_for(self, tree_name: str) -> PageIndexToolkit:
    # Existing implementation, not a new declaration.
```

### Does NOT Exist

- _READ_DELEGATES no incluye extract todavía.
- retrieve de la fachada agrega cuerpos en base; no basta con extender solo search.
- _WRITE_DELEGATES no incluye index_partial en base.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/bookstore/test_partial_search.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#LibraryPageIndexToolkit",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#LibraryPageIndexToolkit.search",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#LibraryPageIndexToolkit.retrieve",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#_make_delegator",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#LibraryPageIndexToolkit._aclassify",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#LibraryPageIndexToolkit._aauthorize",
    "sym:packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py#LibraryPageIndexToolkit._toolkit_for"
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

- `packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py` — contrato existente verificado.

## Implementation Blueprint

### Steps (in order)

1. Añadir extract a _READ_DELEGATES e index_partial a _WRITE_DELEGATES usando _make_delegator para preservar firma/docstring. — **why**: garantizar el contrato observable definido por la spec.
2. Actualizar search/retrieve con firmas exactas PageIndex; en partial=True delegar retrieve al toolkit y evitar agregación local de cuerpos/truncado posterior. — **why**: mantener procedencia e identidad sin alterar compatibilidad.
3. Conservar clasificación/permiso por scope y autorización de escritura antes de delegar; ruta parcial funciona sin LLM aun cuando el camino legacy valida configuración LLM. — **why**: hacer explícitos los límites y fallos entre capas.
4. Completar paridad Python/herramientas/fachadas con mismas citas, presupuestos y cursores; sin nuevos endpoints ni API pública extra. — **why**: evitar estados incoherentes y regresiones de integración.
5. Ejecutar pruebas propias y revisar todos los criterios — **why**: confirmar evidencia antes de cerrar TASK-6457.

### `packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py` (MODIFY)

```python
# ATTACH within/revise `class LibraryPageIndexToolkit(AbstractToolkit):` (verified: packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py:114)
# occurrences: 1 (verified: grep -Fxc, HEAD 7911391d7520)
# Update existing tuples outside the class: add extract to _READ_DELEGATES
# and index_partial to _WRITE_DELEGATES; retain all other entries.
# _make_delegator copies PageIndexToolkit signatures/docstrings after dependencies land.

# Revise the following methods within LibraryPageIndexToolkit in place.
async def search(
    self, tree_name: str, query: str, top_k: int = 10,
    use_bm25: bool = True, use_llm_walk: Optional[bool] = None,
    rerank: bool = False, categories: Optional[list[str]] = None,
    metadata_filter: Optional[dict[str, Any]] = None, *, partial: bool = False,
    max_chars: StrictInt = 12000, max_passage_chars: StrictInt = 4000,
    max_fragments: StrictInt = 3, cursor: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Delegate complete partial options under the existing scope classification."""
    # FILL IN: retain legacy branch/checks; partial branch forwards all kwargs — AC-1–AC-2.
    raise NotImplementedError

async def retrieve(
    self, tree_name: str, query: str, top_k: int = 5, *, partial: bool = False,
    max_chars: StrictInt = 12000, max_passage_chars: StrictInt = 4000,
    max_fragments: StrictInt = 3, cursor: Optional[str] = None,
) -> str:
    """Delegate partial retrieval without loading or truncating complete node bodies."""
    # FILL IN: resolve scope/toolkit once and call toolkit.retrieve for partial=True — AC-3.
    # Preserve existing legacy aggregation only on partial=False — AC-4.
    raise NotImplementedError

# FILL IN: verify generated extract/index_partial signatures and write gating — AC-1–AC-2.
```

**Why**: Delegates y firmas parciales completas. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### `packages/ai-parrot/tests/knowledge/bookstore/test_partial_search.py` (MODIFY)

```python
# AFTER dependency TASK-6456: attach after `"""Bookstore and library facade partial retrieval parity."""`.
# occurrences: 1 expected from that dependency blueprint; 0 in current checkout.
# FILL IN: verify grep -Fxc and record actual line/count after dependency lands;
# stop on missing/ambiguous anchor. This is a planned anchor, not verified existing code.
import pytest
from pathlib import Path

def test_python_tool_facade_parity(tmp_path: Path) -> None:
    """PageIndex, Bookstore and routed facade return identical partial evidence."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_partial_facade_never_loads_full_body(tmp_path: Path) -> None:
    """Partial retrieve bypasses legacy full-body aggregation and truncation."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_partial_facade_permissions(tmp_path: Path) -> None:
    """Generated delegates retain strict signatures and scope write authorization."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError
```

**Why**: Paridad de fachada, permisos y no-body-load. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/bookstore/pageindex.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.
- [ ] `packages/ai-parrot/tests/knowledge/bookstore/test_partial_search.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.

## Acceptance Criteria

- [ ] AC-1: firmas generadas/explícitas coinciden con §3; ningún kwarg de selección/budget/cursor se pierde.
- [ ] AC-2: clasificación y autorización scope se aplican también a extract/index_partial; read_only impide escritura.
- [ ] AC-3: retrieve parcial no llama load_current/body aggregation/_bound_parts y conserva continuación y citas.
- [ ] AC-4: legacy facade y defaults siguen pasando; cobertura integrada incluye no-LLM y libros homónimos.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/bookstore/test_partial_search.py packages/ai-parrot/tests/knowledge/bookstore/test_pageindex_facade.py -q`

## Test Specification

Monkeypatch content.load_current y _bound_parts para fallar si la ruta parcial los toca; comparar inspect.signature y schema de herramientas. Probar tree de scope privado/global y operación de escritura denegada antes del builder. Reusar fixtures locales en el mismo archivo, sin conftest compartido.

Activar `.venv` compartida y ejecutar con `PYTHONPATH=packages/ai-parrot/src` en worktree; no `uv sync`. Guardar logs en `artifacts/logs/FEAT-1028/`. Ejecutar black (120 columnas) y ruff en los archivos Python modificados. Los tests del blueprint son scaffolds de planificación; todos deben implementar aserciones reales y no contener stubs al finalizar.

## Agent Instructions

1. Ejecutar dentro del worktree de FEAT-1028 provisionado por `$sdd-start`; no implementar en dev.
2. Leer `sdd/specs/pageindex-partial-search.spec.md` y comprobar dependencias done en `sdd/tasks/index/pageindex-partial-search.json`.
3. Revalidar imports, firmas y anclas (incluidas las creadas por dependencias); actualizar el contrato antes de editar ante drift, no inventar APIs.
4. Declarar plan breve y completar solo los archivos de esta tarea; conservar cambios ajenos.
5. Implementar los blueprints, resolver cada FILL IN, ejecutar Validation Commands y las comprobaciones de formato/lint aplicables.
6. Commit únicamente de archivos declarados. Cerrar mediante `parrot sdd task finalize` con TaskCompletionEvidence real y HEAD exacto; el finalizador escribe Completion Note y mueve el archivo. No usar close_task.sh ni mover archivos manualmente.

## Completion Note


- Task: TASK-6457
- Feature: pageindex-partial-search
- Implementation SHA: 094b6692df28ab6e5d4d9c66fa7b7d2845f26596
- Closed at (UTC): 2026-12-15T01:23:25+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: n/a · Tokens: n/a |
