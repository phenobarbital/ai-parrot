# TASK-6451: Ranking léxico y semántico de ventanas elegibles

---

**Feature**: FEAT-1028 — PageIndex Partial Search
**Spec**: `sdd/specs/pageindex-partial-search.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6448, TASK-6449
**Assigned-to**: unassigned

## Context

Implementa M3 de la spec aprobada, con alcance verificable y sin cambiar las decisiones de §2. Consumes FragmentHit from TASK-6448 and fragment matrix loader plus test_partial_search.py from TASK-6449.

## Scope

**Ladder**: R7 · reuses `hybrid_search.py:198`, `embedding_store.py:264`; ausencia N3 · est. ~260 LOC

La estimación es la fila del módulo completo, compartida entre sus tareas; no sumar la fila repetida.

- Añadir search_fragments separado de búsqueda por nodos; corpus completo de ventanas elegibles, cacheado por snapshot/manifiestos y filtro.
- Tokenizar con re.finditer(r"\w+", text), casefold y spans originales; cobertura de términos distintos sum(log(1+(D+1)/(df+1))), df por documento elegible y BM25 como desempate, sin stopwords inglesas.
- Embebir solo query, cargar matrices exactas, coseno positivo finito y RRF k=60; desempate doc_id/unit_id/start; jamás filtrar por top-k tradicional de nodos.
- Respetar use_bm25/use_vec, semantic_status explícito y no_localization_signal si no hay señal utilizable. CPU intensiva en procesos; reusar adaptadores para I/O síncrono sin bloquear loop ni crear proveedores.

**NOT in scope**: otros módulos/archivos, nuevos símbolos públicos fuera de §3, dependencias, UI, endpoints, OCR, migración de bibliotecas reales, benchmarks de un corpus no suministrado.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py` | MODIFY | Ranking por ventanas y degradación explícita |
| `packages/ai-parrot/tests/knowledge/pageindex/test_partial_search.py` | MODIFY | Rareza, paráfrasis, filtros y ausencia de escrituras |

## Codebase Contract (Anti-Hallucination)

Base verificada estáticamente: `7911391d7520d44d5bd97c88ee54dd8041b76796`. Se releen firmas y se ejecuta `grep -Fxc` por ancla actual. Las dependencias futuras se identifican como tales, no como código ya existente.

### Verified Imports

```python
from typing import Sequence
from pathlib import Path
import pytest
```

Imports stdlib son de Python; Pydantic/numpy/pytest son dependencias existentes. Los símbolos de repositorio se verifican en las firmas siguientes. Imports de dependencias SDD se permiten solo después de comprobar su entrega.

Planned imports: `from parrot.knowledge.pageindex.partial import FragmentHit, OffsetManifest` from TASK-6448/TASK-6447; matrix methods from TASK-6449.

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:58
class HybridPageIndexSearch:
    # Existing class; relevant methods listed separately.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:85
def __init__(self, tree: dict[str, Any], adapter: Optional[PageIndexLLMAdapter]=None, reranker: Optional[Any]=None, model: Optional[str]=None, default_bm25_k: int=20, content_loader: Optional[Callable[[str], Optional[str]]]=None, embedding_store: Optional['NodeEmbeddingStore']=None, embed_fn: Optional[Callable[[list[str]], 'np.ndarray']]=None, use_vec_rank: bool=False, use_embedding_walk: bool=False, *, tree_name: Optional[str]=None, generation_id: int=0, walk_adapter: Optional[PageIndexLLMAdapter]=None, walk_settings: Optional[LLMWalkSettings]=None) -> None:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:198
def _rebuild_bm25(self) -> None:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:230
def _vec_rank(self, query: str, top_k: int) -> list[str]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:330
async def search(self, query: str, top_k: int=10, use_bm25: bool=True, use_llm_walk: bool=False, use_vec: Optional[bool]=None, use_embedding_walk: Optional[bool]=None, rerank: bool=False) -> list[dict[str, Any]]:
    # Existing implementation, not a new declaration.
```

### Does NOT Exist

- search_fragments no existe en base.
- _vec_rank devuelve node_ids y puede reconstruir índices: no se reutiliza como localizador parcial.
- La búsqueda actual corta cuerpos BM25 a 4000 caracteres.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/pageindex/test_partial_search.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch.__init__",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch._rebuild_bm25",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch._vec_rank",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py#HybridPageIndexSearch.search"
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

- `packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py` — contrato existente verificado.

## Implementation Blueprint

### Steps (in order)

1. Añadir search_fragments separado de búsqueda por nodos; corpus completo de ventanas elegibles, cacheado por snapshot/manifiestos y filtro. — **why**: garantizar el contrato observable definido por la spec.
2. Tokenizar con re.finditer(r"\w+", text), casefold y spans originales; cobertura de términos distintos sum(log(1+(D+1)/(df+1))), df por documento elegible y BM25 como desempate, sin stopwords inglesas. — **why**: mantener procedencia e identidad sin alterar compatibilidad.
3. Embebir solo query, cargar matrices exactas, coseno positivo finito y RRF k=60; desempate doc_id/unit_id/start; jamás filtrar por top-k tradicional de nodos. — **why**: hacer explícitos los límites y fallos entre capas.
4. Respetar use_bm25/use_vec, semantic_status explícito y no_localization_signal si no hay señal utilizable. CPU intensiva en procesos; reusar adaptadores para I/O síncrono sin bloquear loop ni crear proveedores. — **why**: evitar estados incoherentes y regresiones de integración.
5. Ejecutar pruebas propias y revisar todos los criterios — **why**: confirmar evidencia antes de cerrar TASK-6451.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py` (MODIFY)

```python
# ATTACH within/revise `class HybridPageIndexSearch:` (verified: packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py:58)
# occurrences: 1 (verified: grep -Fxc, HEAD 7911391d7520)
from parrot.knowledge.pageindex.partial import FragmentHit, OffsetManifest

# Add within HybridPageIndexSearch; leave search(partial legacy) behavior intact.
async def search_fragments(
    self, query: str, manifests: Sequence[OffsetManifest], *,
    eligible_seqs: dict[str, set[int]], top_k: int,
    use_bm25: bool = True, use_vec: bool = True,
) -> tuple[list[FragmentHit], str]:
    """Rank eligible source windows without rebuilding persisted indexes."""
    # FILL IN: resolve manifest-keyed eligibility before corpus statistics — AC-1–AC-2.
    # FILL IN: distinct-term coverage + BM25 tie-break and positive cosine + RRF60 — AC-2–AC-3.
    # FILL IN: status/degradation and zero writes/document embeddings — AC-3–AC-4.
    raise NotImplementedError

# shortcut: rebuild filtered BM25 in memory; persist only if measured cold cost justifies it.
# FILL IN: private process-safe CPU helpers and snapshot/filter-keyed cache — spec §3 M3.
```

**Why**: Ranking por ventanas y degradación explícita. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### `packages/ai-parrot/tests/knowledge/pageindex/test_partial_search.py` (MODIFY)

```python
# AFTER dependency TASK-6449: attach after `"""Fragment matrix identity and localization regressions."""`.
# occurrences: 1 expected from that dependency blueprint; 0 in current checkout.
# FILL IN: verify grep -Fxc and record actual line/count after dependency lands;
# stop on missing/ambiguous anchor. This is a planned anchor, not verified existing code.
import pytest
from pathlib import Path

def test_tail_hit_and_distinct_terms(tmp_path: Path) -> None:
    """Tail evidence and distinct rare terms survive legacy node truncation."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_semantic_window_provenance(tmp_path: Path) -> None:
    """A token-disjoint paraphrase resolves the correct fake-vector window."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_filtered_localization_and_no_writes(tmp_path: Path) -> None:
    """Scope-limited statistics and semantic degradation never write indices."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError
```

**Why**: Rareza, paráfrasis, filtros y ausencia de escrituras. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/pageindex/hybrid_search.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.
- [ ] `packages/ai-parrot/tests/knowledge/pageindex/test_partial_search.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.

## Acceptance Criteria

- [ ] AC-1: evidence >4000 aparece incluso fuera del top-k de nodos; ventanas con spans no elegibles no se rankean.
- [ ] AC-2: términos distintos raros vencen repeticiones; df usa documentos del scope; español conserva tokens.
- [ ] AC-3: paráfrasis fake devuelve ventana exacta; incompatible/ausente/fallo genera degradación explícita, nunca procedencia inventada.
- [ ] AC-4: consultas no escriben ni embeben documentos ni llaman LLM; flags sin señal dan no_localization_signal.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/pageindex/test_partial_search.py packages/ai-parrot/tests/knowledge/pageindex/test_hybrid_search.py -q`

## Test Specification

Construir corpus sintético de 35 correos con cola y repetición adversarial; query española y empate determinista. Monkeypatch de toda escritura/build y LLM para fallar si se invocan. Modificar scope/ownership sin cambiar texto y comprobar que el cache no filtra estadísticas ni candidatos. Cubrir not_configured, unavailable y failed y el caso de matriz válida.

Activar `.venv` compartida y ejecutar con `PYTHONPATH=packages/ai-parrot/src` en worktree; no `uv sync`. Guardar logs en `artifacts/logs/FEAT-1028/`. Ejecutar black (120 columnas) y ruff en los archivos Python modificados. Los tests del blueprint son scaffolds de planificación; todos deben implementar aserciones reales y no contener stubs al finalizar.

## Agent Instructions

1. Ejecutar dentro del worktree de FEAT-1028 provisionado por `$sdd-start`; no implementar en dev.
2. Leer `sdd/specs/pageindex-partial-search.spec.md` y comprobar dependencias done en `sdd/tasks/index/pageindex-partial-search.json`.
3. Revalidar imports, firmas y anclas (incluidas las creadas por dependencias); actualizar el contrato antes de editar ante drift, no inventar APIs.
4. Declarar plan breve y completar solo los archivos de esta tarea; conservar cambios ajenos.
5. Implementar los blueprints, resolver cada FILL IN, ejecutar Validation Commands y las comprobaciones de formato/lint aplicables.
6. Commit únicamente de archivos declarados. Cerrar mediante `parrot sdd task finalize` con TaskCompletionEvidence real y HEAD exacto; el finalizador escribe Completion Note y mueve el archivo. No usar close_task.sh ni mover archivos manualmente.

## Completion Note


- Task: TASK-6451
- Feature: pageindex-partial-search
- Implementation SHA: 92ba7f769d31fdab664bb9e6dce6378521a81180
- Closed at (UTC): 2026-12-14T21:31:24+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 610s · Tokens: n/a |
