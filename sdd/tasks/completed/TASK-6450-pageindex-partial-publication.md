# TASK-6450: Publicación atómica y retención de manifiestos

---

**Feature**: FEAT-1028 — PageIndex Partial Search
**Spec**: `sdd/specs/pageindex-partial-search.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6449
**Assigned-to**: unassigned

## Context

Implementa M2 de la spec aprobada, con alcance verificable y sin cambiar las decisiones de §2. Consumes NodeEmbeddingStore.load_fragment_matrix from TASK-6449 to validate publication; OffsetManifest comes transitively from TASK-6447.

## Scope

**Ladder**: R7 · reuses `segment_store.py:65`, `generation.py:176`; ausencia N2 · est. ~220 LOC

La estimación es la fila del módulo completo, compartida entre sus tareas; no sumar la fila repetida.

- Añadir save_partial/load_partial y WriteTransaction.set_partial; fijar partial_ref en todas las raíces del mismo documento y validar revisión asociada.
- Antes del swap, validar rangos, hash, identidad y matrices referenciadas; persistir/fsync manifiestos y revisiones. Preparación de embeddings sucede fuera del lock; ninguna llamada a proveedor durante publicación.
- Extender mark_superseded/sweep_unreferenced/delete_tree mediante helpers privados: gracia desde desreferenciación y matrices protegidas mientras cualquier manifiesto retenido las referencia.
- Distinguir v1 y v2 sin sobrescribir hashes incompatibles; validación de nombres y contención de rutas/symlinks. No añadir servicios de transacciones ni daemon GC.

**NOT in scope**: otros módulos/archivos, nuevos símbolos públicos fuera de §3, dependencias, UI, endpoints, OCR, migración de bibliotecas reales, benchmarks de un corpus no suministrado.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py` | MODIFY | Manifiestos exactos y lifecycle |
| `packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py` | MODIFY | Staging/verificación antes del swap |
| `packages/ai-parrot/tests/knowledge/pageindex/test_partial_publication.py` | CREATE | Fallos de publicación y retención |

## Codebase Contract (Anti-Hallucination)

Base verificada estáticamente: `7911391d7520d44d5bd97c88ee54dd8041b76796`. Se releen firmas y se ejecuta `grep -Fxc` por ancla actual. Las dependencias futuras se identifican como tales, no como código ya existente.

### Verified Imports

```python
from typing import Optional
from pathlib import Path
import pytest
from parrot.knowledge.pageindex.content_store import _atomic_write
```

Imports stdlib son de Python; Pydantic/numpy/pytest son dependencias existentes. Los símbolos de repositorio se verifican en las firmas siguientes. Imports de dependencias SDD se permiten solo después de comprobar su entrega.

Planned imports: OffsetManifest from TASK-6447; NodeEmbeddingStore.load_fragment_matrix from TASK-6449 (existing class, new method).

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py:25
class SegmentStore:
    # Existing class; relevant methods listed separately.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py:65
def save_revision(self, tree_name: str, rev: DocumentRevision) -> Path:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py:87
def load_revision(self, tree_name: str, doc_id: str, revision: str) -> Optional[DocumentRevision]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py:129
def mark_superseded(self, tree_name: str, pairs: Iterable[tuple[str, str]]) -> int:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py:146
def sweep_unreferenced(self, tree_name: str, tree: dict[str, Any], *, max_age_s: int) -> int:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py:168
def delete_tree(self, tree_name: str) -> int:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py:116
class WriteTransaction:
    # Existing class; relevant methods listed separately.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py:176
def set_revision(self, rev: DocumentRevision) -> None:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py:221
async def _publish_locked(self) -> PublishReport:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/content_store.py:62
def _atomic_write(path: Path, text: str) -> None:
    # Existing implementation, not a new declaration.
```

### Does NOT Exist

- save_partial/load_partial/set_partial no existen en base.
- save_revision v1 no valida identidad de coordenadas ni manifiestos.
- No existe un GC de matrices de fragmentos; se extiende lifecycle actual.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/pageindex/test_partial_publication.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py#SegmentStore",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py#SegmentStore.save_revision",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py#SegmentStore.load_revision",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py#SegmentStore.mark_superseded",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py#SegmentStore.sweep_unreferenced",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py#SegmentStore.delete_tree",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py#WriteTransaction",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py#WriteTransaction.set_revision",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py#WriteTransaction._publish_locked",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/content_store.py#_atomic_write"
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

- `packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py` — contrato existente verificado.
- `packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py` — contrato existente verificado.
- `packages/ai-parrot/src/parrot/knowledge/pageindex/content_store.py` — contrato existente verificado.

## Implementation Blueprint

### Steps (in order)

1. Añadir save_partial/load_partial y WriteTransaction.set_partial; fijar partial_ref en todas las raíces del mismo documento y validar revisión asociada. — **why**: garantizar el contrato observable definido por la spec.
2. Antes del swap, validar rangos, hash, identidad y matrices referenciadas; persistir/fsync manifiestos y revisiones. Preparación de embeddings sucede fuera del lock; ninguna llamada a proveedor durante publicación. — **why**: mantener procedencia e identidad sin alterar compatibilidad.
3. Extender mark_superseded/sweep_unreferenced/delete_tree mediante helpers privados: gracia desde desreferenciación y matrices protegidas mientras cualquier manifiesto retenido las referencia. — **why**: hacer explícitos los límites y fallos entre capas.
4. Distinguir v1 y v2 sin sobrescribir hashes incompatibles; validación de nombres y contención de rutas/symlinks. No añadir servicios de transacciones ni daemon GC. — **why**: evitar estados incoherentes y regresiones de integración.
5. Ejecutar pruebas propias y revisar todos los criterios — **why**: confirmar evidencia antes de cerrar TASK-6450.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py` (MODIFY)

```python
# ATTACH within/revise `class SegmentStore:` (verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py:25)
# occurrences: 1 (verified: grep -Fxc, HEAD 7911391d7520)
from parrot.knowledge.pageindex.partial import OffsetManifest

# Add within SegmentStore; reuse its existing path and atomic-write machinery.
def save_partial(self, tree_name: str, manifest: OffsetManifest) -> Path:
    """Atomically write an immutable validated manifest or reject incompatible bytes."""
    # FILL IN: validate canonical hash, containment, revision and existing bytes — AC-1–AC-2.
    raise NotImplementedError

def load_partial(self, tree_name: str, doc_id: str, manifest_id: str) -> Optional[OffsetManifest]:
    """Read only the exact validated manifest; return None only when absent."""
    # FILL IN: validate stored identities and no-follow containment — AC-2.
    raise NotImplementedError

# FILL IN: extend existing mark_superseded/sweep_unreferenced/delete_tree privately — AC-3.
# Keep old snapshots' manifests and shared matrices alive for the configured grace period.
# shortcut: full JSON load; replace only when profiling justifies byte-range storage.
```

**Why**: Manifiestos exactos y lifecycle. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py` (MODIFY)

```python
# ATTACH within/revise `class WriteTransaction:` (verified: packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py:116)
# occurrences: 1 (verified: grep -Fxc, HEAD 7911391d7520)
from parrot.knowledge.pageindex.partial import OffsetManifest

# Add within WriteTransaction and extend its existing initialization/publication path.
def set_partial(self, manifest: OffsetManifest) -> None:
    """Stage a manifest and matching root references for atomic snapshot publication."""
    # FILL IN: stage against matching revision and all same-document roots — AC-1.
    raise NotImplementedError

# FILL IN: _publish_locked validates referenced manifests/matrices before tree save — AC-1–AC-2.
# FILL IN: fsync new artifacts before swap, restart supersession grace after it — AC-3.
# Reuse the existing stale-generation check, lock and atomic tree publication.
# No provider calls under the lock; a failure must leave the previous snapshot readable.
```

**Why**: Staging/verificación antes del swap. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### `packages/ai-parrot/tests/knowledge/pageindex/test_partial_publication.py` (CREATE)

```python
"""Atomic partial artifact publication and document lifecycle."""
import pytest
from pathlib import Path

def test_publication_failure_keeps_snapshot(tmp_path: Path) -> None:
    """Injected artifact/fsync/stale-generation failures preserve the old snapshot."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_manifest_retention_and_paths(tmp_path: Path) -> None:
    """Grace periods, shared matrix references and hostile paths remain safe."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError
```

**Why**: Fallos de publicación y retención. El punto de partida contiene el archivo nuevo; completar sus invariantes sin añadir interfaces fuera de la spec. Los casos de Test Specification acotan los FILL IN.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/pageindex/segment_store.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.
- [ ] `packages/ai-parrot/src/parrot/knowledge/pageindex/generation.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.
- [ ] `packages/ai-parrot/tests/knowledge/pageindex/test_partial_publication.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.

## Acceptance Criteria

- [ ] AC-1: ningún árbol publicado apunta a artefactos incompletos; fallos de matriz/manifiesto/fsync/generación preservan snapshot anterior.
- [ ] AC-2: identidades/rangos/rutas inválidos y colisiones abortan; no se carga el manifiesto más reciente por conveniencia.
- [ ] AC-3: gracia arranca al desreferenciar y protege snapshots/matrices compartidas; delete_tree limpia su namespace.
- [ ] AC-4: no hay embedding ni otro proveedor bajo lock; pruebas temp aisladas y publicación legacy siguen pasando.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/pageindex/test_partial_publication.py packages/ai-parrot/tests/knowledge/pageindex/test_generation_integration.py -q`

## Test Specification

Crear dos generaciones y dos manifiestos que compartan matriz; avanzar reloj controlado sin sleep. Fallar cada punto durable y verificar archivo del árbol previo y lecturas antiguas. Simular escritor con generación vieja. Probar reindexado de igual revisión pero distinto manifiesto para no perder la referencia superseded.

Activar `.venv` compartida y ejecutar con `PYTHONPATH=packages/ai-parrot/src` en worktree; no `uv sync`. Guardar logs en `artifacts/logs/FEAT-1028/`. Ejecutar black (120 columnas) y ruff en los archivos Python modificados. Los tests del blueprint son scaffolds de planificación; todos deben implementar aserciones reales y no contener stubs al finalizar.

## Agent Instructions

1. Ejecutar dentro del worktree de FEAT-1028 provisionado por `$sdd-start`; no implementar en dev.
2. Leer `sdd/specs/pageindex-partial-search.spec.md` y comprobar dependencias done en `sdd/tasks/index/pageindex-partial-search.json`.
3. Revalidar imports, firmas y anclas (incluidas las creadas por dependencias); actualizar el contrato antes de editar ante drift, no inventar APIs.
4. Declarar plan breve y completar solo los archivos de esta tarea; conservar cambios ajenos.
5. Implementar los blueprints, resolver cada FILL IN, ejecutar Validation Commands y las comprobaciones de formato/lint aplicables.
6. Commit únicamente de archivos declarados. Cerrar mediante `parrot sdd task finalize` con TaskCompletionEvidence real y HEAD exacto; el finalizador escribe Completion Note y mueve el archivo. No usar close_task.sh ni mover archivos manualmente.

## Completion Note


- Task: TASK-6450
- Feature: pageindex-partial-search
- Implementation SHA: 519b3b91569433049909d9732a1dfbf24644a84a
- Closed at (UTC): 2026-12-14T21:53:28+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 2 (attempt 1 empty: Bash hook rewrite blocked the sub-agent) · Duration: ~750s · Tokens: n/a |
