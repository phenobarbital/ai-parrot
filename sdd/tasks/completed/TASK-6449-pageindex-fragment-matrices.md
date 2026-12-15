# TASK-6449: Matrices semánticas inmutables de fragmentos

---

**Feature**: FEAT-1028 — PageIndex Partial Search
**Spec**: `sdd/specs/pageindex-partial-search.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6447
**Assigned-to**: unassigned

## Context

Implementa M3 de la spec aprobada, con alcance verificable y sin cambiar las decisiones de §2. Consumes OffsetManifest, FragmentWindow and canonical identity from TASK-6447; owns embedding_store.py.

## Scope

**Ladder**: R7 · reuses `hybrid_search.py:198`, `embedding_store.py:264`; ausencia N3 · est. ~260 LOC

La estimación es la fila del módulo completo, compartida entre sus tareas; no sumar la fila repetida.

- Añadir build_fragment_matrix/load_fragment_matrix a NodeEmbeddingStore, usando embed_fn/model_id/dimension/caché existentes.
- Persistir embeddings/fragments/<matrix_id>.npy y .json separados de matrices de nodos; ID por modelo/dimensión/versión/digest de ventanas, orden exacto y checksum.
- Validar rutas, forma, finitud, identidad y orden, cargar sin pickle, escribir atómicamente y fsync; mismos inputs reutilizan artefactos, bytes incompatibles abortan.
- Devolver IDs de ventana; no aceptar rangos atribuidos a vectores de nodos. Tratar manifiestos vacíos sin llamadas de embedding innecesarias.

**NOT in scope**: otros módulos/archivos, nuevos símbolos públicos fuera de §3, dependencias, UI, endpoints, OCR, migración de bibliotecas reales, benchmarks de un corpus no suministrado.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py` | MODIFY | Persistencia/caché separada de vectores por ventana |
| `packages/ai-parrot/tests/knowledge/pageindex/test_partial_search.py` | CREATE | Integridad y orden de matriz fake |

## Codebase Contract (Anti-Hallucination)

Base verificada estáticamente: `7911391d7520d44d5bd97c88ee54dd8041b76796`. Se releen firmas y se ejecuta `grep -Fxc` por ancla actual. Las dependencias futuras se identifican como tales, no como código ya existente.

### Verified Imports

```python
from typing import Callable, Optional
import numpy as np
from pathlib import Path
import pytest
```

Imports stdlib son de Python; Pydantic/numpy/pytest son dependencias existentes. Los símbolos de repositorio se verifican en las firmas siguientes. Imports de dependencias SDD se permiten solo después de comprobar su entrega.

Verified planned import from TASK-6447: `from parrot.knowledge.pageindex.partial import OffsetManifest`.

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py:47
class NodeEmbeddingStore:
    # Existing class; relevant methods listed separately.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py:79
def __init__(self, storage_dir: str | Path, model_id: str, dimension: int, cache_size: int=512) -> None:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py:264
def build_tree_matrix(self, tree_name: str, nodes: list[dict], embed_fn: Callable[[list[str]], np.ndarray], *, generation_id: int=0) -> tuple[np.ndarray, list[str]]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py:399
def load_tree_matrix(self, tree_name: str, *, generation_id: int=0) -> Optional[tuple[np.ndarray, list[str]]]:
    # Existing implementation, not a new declaration.
```

### Does NOT Exist

- build_fragment_matrix/load_fragment_matrix no existen en base.
- build_tree_matrix devuelve node_ids, no window_ids ni char_range.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/pageindex/test_partial_search.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py#NodeEmbeddingStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py#NodeEmbeddingStore.__init__",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py#NodeEmbeddingStore.build_tree_matrix",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py#NodeEmbeddingStore.load_tree_matrix"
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

- `packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py` — contrato existente verificado.

## Implementation Blueprint

### Steps (in order)

1. Añadir build_fragment_matrix/load_fragment_matrix a NodeEmbeddingStore, usando embed_fn/model_id/dimension/caché existentes. — **why**: garantizar el contrato observable definido por la spec.
2. Persistir embeddings/fragments/<matrix_id>.npy y .json separados de matrices de nodos; ID por modelo/dimensión/versión/digest de ventanas, orden exacto y checksum. — **why**: mantener procedencia e identidad sin alterar compatibilidad.
3. Validar rutas, forma, finitud, identidad y orden, cargar sin pickle, escribir atómicamente y fsync; mismos inputs reutilizan artefactos, bytes incompatibles abortan. — **why**: hacer explícitos los límites y fallos entre capas.
4. Devolver IDs de ventana; no aceptar rangos atribuidos a vectores de nodos. Tratar manifiestos vacíos sin llamadas de embedding innecesarias. — **why**: evitar estados incoherentes y regresiones de integración.
5. Ejecutar pruebas propias y revisar todos los criterios — **why**: confirmar evidencia antes de cerrar TASK-6449.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py` (MODIFY)

```python
# ATTACH within/revise `class NodeEmbeddingStore:` (verified: packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py:47)
# occurrences: 1 (verified: grep -Fxc, HEAD 7911391d7520)
from parrot.knowledge.pageindex.partial import OffsetManifest

# Add within NodeEmbeddingStore; keep its node matrix API unchanged.
def build_fragment_matrix(
    self, tree_name: str, manifest: OffsetManifest,
    embed_fn: Callable[[list[str]], np.ndarray],
) -> str:
    """Persist validated immutable fragment vectors and return their matrix identity."""
    # FILL IN: reuse configured model/cache; exact window text and deterministic IDs — AC-1.
    # FILL IN: atomic array/metadata publication, checksum and collision checks — AC-2.
    raise NotImplementedError

def load_fragment_matrix(
    self, tree_name: str, matrix_id: str,
) -> Optional[tuple[np.ndarray, list[str]]]:
    """Read exact validated vectors/order without pickle, or None when absent."""
    # FILL IN: validate path, IDs, checksum, dtype/shape/finiteness; never substitute — AC-2–AC-3.
    raise NotImplementedError
```

**Why**: Persistencia/caché separada de vectores por ventana. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### `packages/ai-parrot/tests/knowledge/pageindex/test_partial_search.py` (CREATE)

```python
"""Fragment matrix identity and localization regressions."""
import pytest
from pathlib import Path

def test_fragment_matrix_roundtrip(tmp_path: Path) -> None:
    """Fake vectors preserve immutable matrix identity and exact window order."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_matrix_identity_and_degradation(tmp_path: Path) -> None:
    """Bad checksum, shape, model or ordering cannot return usable evidence."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError
```

**Why**: Integridad y orden de matriz fake. El punto de partida contiene el archivo nuevo; completar sus invariantes sin añadir interfaces fuera de la spec. Los casos de Test Specification acotan los FILL IN.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/pageindex/embedding_store.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.
- [ ] `packages/ai-parrot/tests/knowledge/pageindex/test_partial_search.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.

## Acceptance Criteria

- [ ] AC-1: filas y window_ids coinciden exactamente, incluyendo ventana final; reaprovechar caché no mezcla modelos.
- [ ] AC-2: corrupción, traversal/symlink exterior y colisiones no se aceptan; np.load no permite pickle.
- [ ] AC-3: ausencia retorna None; incompatibilidad/corrupción es explícita y nunca se interpreta como otra matriz.
- [ ] AC-4: matriz de nodos y pruebas legacy intactas; únicamente embed_fn fake en tests.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/pageindex/test_partial_search.py packages/ai-parrot/tests/knowledge/pageindex/test_embedding_store.py -q`

## Test Specification

Usar embed_fn fake de dimensiones conocidas y contador de llamadas. Alterar orden, checksum, filas, dimensión, modelo, NaN/Inf y symlink a tmp externo. Simular fallo entre escrituras array/sidecar. Confirmar que no se modifica ninguna matriz legacy.

Activar `.venv` compartida y ejecutar con `PYTHONPATH=packages/ai-parrot/src` en worktree; no `uv sync`. Guardar logs en `artifacts/logs/FEAT-1028/`. Ejecutar black (120 columnas) y ruff en los archivos Python modificados. Los tests del blueprint son scaffolds de planificación; todos deben implementar aserciones reales y no contener stubs al finalizar.

## Agent Instructions

1. Ejecutar dentro del worktree de FEAT-1028 provisionado por `$sdd-start`; no implementar en dev.
2. Leer `sdd/specs/pageindex-partial-search.spec.md` y comprobar dependencias done en `sdd/tasks/index/pageindex-partial-search.json`.
3. Revalidar imports, firmas y anclas (incluidas las creadas por dependencias); actualizar el contrato antes de editar ante drift, no inventar APIs.
4. Declarar plan breve y completar solo los archivos de esta tarea; conservar cambios ajenos.
5. Implementar los blueprints, resolver cada FILL IN, ejecutar Validation Commands y las comprobaciones de formato/lint aplicables.
6. Commit únicamente de archivos declarados. Cerrar mediante `parrot sdd task finalize` con TaskCompletionEvidence real y HEAD exacto; el finalizador escribe Completion Note y mueve el archivo. No usar close_task.sh ni mover archivos manualmente.

## Completion Note


- Task: TASK-6449
- Feature: pageindex-partial-search
- Implementation SHA: d6dbc7a2ce9ec80ef8ed28fc73fd409fb5c2684d
- Closed at (UTC): 2026-12-14T21:15:41+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 224s · Tokens: n/a |
