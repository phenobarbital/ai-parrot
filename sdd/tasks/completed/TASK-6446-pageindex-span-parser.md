# TASK-6446: Parser de segmentos con spans de origen

---

**Feature**: FEAT-1028 — PageIndex Partial Search
**Spec**: `sdd/specs/pageindex-partial-search.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implementa M1 de la spec aprobada, con alcance verificable y sin cambiar las decisiones de §2. No dependencies: extends the existing split_blocks parser and creates its coordinate regression file.

## Scope

**Ladder**: R7 · reuses `segments.py:150`, `:231`; ausencia N1 · est. ~320 LOC

La estimación es la fila del módulo completo, compartida entre sus tareas; no sumar la fila repetida.

- Implementar split_blocks_with_spans con recorrido de offsets originales, sin str.find; cada pieza conserva igualdad exacta del slice origen/bloque.
- Hacer split_blocks una proyección del mismo parser conservando su salida v1, SegmentKind, seq, ordinal y revision_id; representar normalizaciones CRLF mediante piezas.
- Mantener reconocimiento legacy de headings, listas, código, captions y tablas. Los límites temáticos y el ordinal exclusivo de prosa pertenecen al manifiesto posterior, no alteran segmentación v1.

**NOT in scope**: otros módulos/archivos, nuevos símbolos públicos fuera de §3, dependencias, UI, endpoints, OCR, migración de bibliotecas reales, benchmarks de un corpus no suministrado.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py` | MODIFY | Parser compartido y nueva salida de spans |
| `packages/ai-parrot/tests/knowledge/pageindex/test_partial_coordinates.py` | CREATE | Regresiones de mapeo y salida legacy |

## Codebase Contract (Anti-Hallucination)

Base verificada estáticamente: `7911391d7520d44d5bd97c88ee54dd8041b76796`. Se releen firmas y se ejecuta `grep -Fxc` por ancla actual. Las dependencias futuras se identifican como tales, no como código ya existente.

### Verified Imports

```python
from typing import Optional
from pathlib import Path
import pytest
from parrot.knowledge.pageindex.segments import Segment, SegmentKind, split_blocks, segment_pages, segment_text, revision_id
```

Imports stdlib son de Python; Pydantic/numpy/pytest son dependencias existentes. Los símbolos de repositorio se verifican en las firmas siguientes. Imports de dependencias SDD se permiten solo después de comprobar su entrega.



### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:33
class Segment(BaseModel):
    seq: int
    kind: SegmentKind
    page: Optional[int] = None
    ordinal: int
    section: Optional[list[str]] = None
    level: Optional[int] = None
    text: str
    tokens: int
    sha16: str
    flags: list[str] = Field(default_factory=list)
    injection: Optional[InjectionMark] = None

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:150
def split_blocks(markdown: str) -> list[tuple[SegmentKind, str, Optional[int]]]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:231
def segment_pages(pages: list[tuple[int, str]]) -> list[Segment]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:240
def segment_text(text: str, section: list[str], *, seq_start: int=0) -> list[Segment]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:249
def revision_id(segments: Sequence[Segment]) -> str:
    # Existing implementation, not a new declaration.
```

### Does NOT Exist

- split_blocks_with_spans no existe en base; se crea aquí.
- Segment.ordinal cuenta bloques, no párrafos exclusivos.
- No existe un char_range de página en Segment.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/pageindex/test_partial_coordinates.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py#Segment",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py#split_blocks",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py#segment_pages",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py#segment_text",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py#revision_id"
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

- `packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py` — contrato existente verificado.

## Implementation Blueprint

### Steps (in order)

1. Implementar split_blocks_with_spans con recorrido de offsets originales, sin str.find; cada pieza conserva igualdad exacta del slice origen/bloque. — **why**: garantizar el contrato observable definido por la spec.
2. Hacer split_blocks una proyección del mismo parser conservando su salida v1, SegmentKind, seq, ordinal y revision_id; representar normalizaciones CRLF mediante piezas. — **why**: mantener procedencia e identidad sin alterar compatibilidad.
3. Mantener reconocimiento legacy de headings, listas, código, captions y tablas. Los límites temáticos y el ordinal exclusivo de prosa pertenecen al manifiesto posterior, no alteran segmentación v1. — **why**: hacer explícitos los límites y fallos entre capas.
4. Ejecutar pruebas propias y revisar todos los criterios — **why**: confirmar evidencia antes de cerrar TASK-6446.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py` (MODIFY)

```python
# ATTACH within/revise `def split_blocks(markdown: str) -> list[tuple[SegmentKind, str, Optional[int]]]:` (verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:150)
# occurrences: 1 (verified: grep -Fxc, HEAD 7911391d7520)
def split_blocks_with_spans(
    markdown: str,
) -> list[tuple[SegmentKind, str, Optional[int], list[tuple[int, int, int, int]]]]:
    """Return legacy blocks and exact original/block coordinate pieces."""
    # FILL IN: move the existing parser into one offset-tracking traversal — spec AC4.
    # Preserve text, kinds, ordering and heading levels; never locate duplicate text by find().
    raise NotImplementedError


def split_blocks(markdown: str) -> list[tuple[SegmentKind, str, Optional[int]]]:
    """Project the shared parser onto the unchanged v1 block contract."""
    return [(kind, text, level) for kind, text, level, _ in split_blocks_with_spans(markdown)]
```

**Why**: Parser compartido y nueva salida de spans. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### `packages/ai-parrot/tests/knowledge/pageindex/test_partial_coordinates.py` (CREATE)

```python
"""Coordinate provenance and legacy segmentation regressions."""
import pytest
from pathlib import Path

def test_canonical_span_roundtrip(tmp_path: Path) -> None:
    """Repeated text, CRLF and Unicode retain exact source/block pieces."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_legacy_split_projection(tmp_path: Path) -> None:
    """Projection preserves all legacy block outputs and addresses."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError
```

**Why**: Regresiones de mapeo y salida legacy. El punto de partida contiene el archivo nuevo; completar sus invariantes sin añadir interfaces fuera de la spec. Los casos de Test Specification acotan los FILL IN.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.
- [ ] `packages/ai-parrot/tests/knowledge/pageindex/test_partial_coordinates.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.

## Acceptance Criteria

- [ ] AC-1: cada span cumple longitudes y texto idénticos, con emoji, marcas combinadas, espacios y repeticiones.
- [ ] AC-2: split_blocks, segment_pages, segment_text y revision_id conservan resultados legacy.
- [ ] AC-3: no se añade otro parser divergente ni se renumeran segmentos.
- [ ] AC-4: pasan las pruebas propias y test_segments; ningún test requiere red.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/pageindex/test_partial_coordinates.py packages/ai-parrot/tests/knowledge/pageindex/test_segments.py -q`

## Test Specification

Comparar fixtures de títulos CRLF, fences sin cerrar, listas indentadas, tablas, captions, líneas vacías y párrafos repetidos. Verificar los cuatro offsets de cada pieza, no solo el texto concatenado. No añadir fixtures globales.

Activar `.venv` compartida y ejecutar con `PYTHONPATH=packages/ai-parrot/src` en worktree; no `uv sync`. Guardar logs en `artifacts/logs/FEAT-1028/`. Ejecutar black (120 columnas) y ruff en los archivos Python modificados. Los tests del blueprint son scaffolds de planificación; todos deben implementar aserciones reales y no contener stubs al finalizar.

## Agent Instructions

1. Ejecutar dentro del worktree de FEAT-1028 provisionado por `$sdd-start`; no implementar en dev.
2. Leer `sdd/specs/pageindex-partial-search.spec.md` y comprobar dependencias done en `sdd/tasks/index/pageindex-partial-search.json`.
3. Revalidar imports, firmas y anclas (incluidas las creadas por dependencias); actualizar el contrato antes de editar ante drift, no inventar APIs.
4. Declarar plan breve y completar solo los archivos de esta tarea; conservar cambios ajenos.
5. Implementar los blueprints, resolver cada FILL IN, ejecutar Validation Commands y las comprobaciones de formato/lint aplicables.
6. Commit únicamente de archivos declarados. Cerrar mediante `parrot sdd task finalize` con TaskCompletionEvidence real y HEAD exacto; el finalizador escribe Completion Note y mueve el archivo. No usar close_task.sh ni mover archivos manualmente.

## Completion Note


- Task: TASK-6446
- Feature: pageindex-partial-search
- Implementation SHA: 6f5b8505ead2053fc8477876db8a761d89bc2e2e
- Closed at (UTC): 2026-12-14T21:00:32+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 221s · Tokens: 951853/7332 |
