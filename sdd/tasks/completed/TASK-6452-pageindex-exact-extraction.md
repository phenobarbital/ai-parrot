# TASK-6452: Slices estrictos, citas y continuación por unidad

---

**Feature**: FEAT-1028 — PageIndex Partial Search
**Spec**: `sdd/specs/pageindex-partial-search.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6448
**Assigned-to**: unassigned

## Context

Implementa M4 de la spec aprobada, con alcance verificable y sin cambiar las decisiones de §2. Consumes ExtractSelection/PartialResult and serializes writes to partial.py/test_partial_extraction.py from TASK-6448.

## Scope

**Ladder**: R7 · reuses `read_ledger.py:69`, `citations.py:47`; ausencia N4 · est. ~300 LOC

La estimación es la fila del módulo completo, compartida entre sus tareas; no sumar la fila repetida.

- Implementar extract_range: page/paragraph local y seq relativo a Segment.text, validación estricta de límites y revisión/manifiesto; no retrieval ni proveedor.
- Devolver slice exacto completo, incluso vacío, o budget_too_small; sin expansión, clipping ni mínimo500. Whole-page continúa por bloques completos y nunca promete progreso imposible.
- Registrar solo spans entregados en ReadLedger y crear Citation por rango exacto; whitespace/separadores no mapeados no originan citas falsas. Propagar flags y framing.
- Construir contadores source_chars/rendered_chars/payload_chars, ps1 cursor <=8KiB ligado a snapshot/selección y presupuesto creciente; private helpers reutilizables para recortes posteriores.

**NOT in scope**: otros módulos/archivos, nuevos símbolos públicos fuera de §3, dependencias, UI, endpoints, OCR, migración de bibliotecas reales, benchmarks de un corpus no suministrado.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py` | MODIFY | Extracción exacta y helpers de render/cursor |
| `packages/ai-parrot/tests/knowledge/pageindex/test_partial_extraction.py` | MODIFY | Slices, citas duplicadas y progreso |

## Codebase Contract (Anti-Hallucination)

Base verificada estáticamente: `7911391d7520d44d5bd97c88ee54dd8041b76796`. Se releen firmas y se ejecuta `grep -Fxc` por ancla actual. Las dependencias futuras se identifican como tales, no como código ya existente.

### Verified Imports

```python
from typing import Optional
from pathlib import Path
import pytest
from parrot.knowledge.pageindex.segments import DocumentRevision, SegmentRead, ReadResult, SegmentAddress
from parrot.knowledge.pageindex.read_ledger import ReadLedger
from parrot.knowledge.pageindex.citations import Citation
from parrot.knowledge.pageindex.framing import frame_segments, frame_text
```

Imports stdlib son de Python; Pydantic/numpy/pytest son dependencias existentes. Los símbolos de repositorio se verifican en las firmas siguientes. Imports de dependencias SDD se permiten solo después de comprobar su entrega.

Canonical models/error from TASK-6447; selection/output models from TASK-6448; all remain in the same partial.py.

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:59
class DocumentRevision(BaseModel):
    doc_id: str
    revision: str
    source: SourceInfo
    segmenter: str = 'v1'
    scored_by: Optional[str] = None
    created_at: str
    segments: list[Segment]

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:97
class SegmentRead(BaseModel):
    address: SegmentAddress
    seq: int
    kind: SegmentKind
    text: str
    start: int
    end: int
    truncated: bool = False
    flags: list[str] = Field(default_factory=list)

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:110
class ReadResult(BaseModel):
    tree_name: str
    doc_id: str
    revision: str
    generation: Optional[int] = None
    segments: list[SegmentRead]
    truncated: bool = False
    next_cursor: Optional[str] = None
    framed: str

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:71
class SegmentAddress(BaseModel):
    doc_id: str
    revision: str
    seq: int
    page: Optional[int] = None
    ordinal: int
    section: Optional[list[str]] = None

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/read_ledger.py:47
class ReadLedger:
    # Existing class; relevant methods listed separately.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/read_ledger.py:69
def record(self, result: ReadResult) -> None:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/read_ledger.py:90
def covered(self, doc_id: str, revision: str, seq: int) -> list[Range]:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/citations.py:47
class Citation(BaseModel):
    doc_id: str
    revision: str
    seq: int
    page: Optional[int] = None
    ordinal: int
    section: Optional[list[str]] = None
    start: int
    end: int
    excerpt: str
    label: str
    document: str

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/framing.py:33
def frame_segments(reads: Sequence[SegmentRead], *, source: str) -> str:
    # Existing implementation, not a new declaration.

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/framing.py:39
def frame_text(text: str, *, source: str, flagged: bool=False) -> str:
    # Existing implementation, not a new declaration.
```

### Does NOT Exist

- extract_range no existe en base.
- read_segments.start/end seleccionan seq y admiten clamping; no sirven para slice estricto.
- Citation no tiene url y find_covered_match puede elegir otra ocurrencia textual.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/pageindex/test_partial_extraction.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py#DocumentRevision",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py#SegmentRead",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py#ReadResult",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py#SegmentAddress",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/read_ledger.py#ReadLedger",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/read_ledger.py#ReadLedger.record",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/read_ledger.py#ReadLedger.covered",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/citations.py#Citation",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/framing.py#frame_segments",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/framing.py#frame_text"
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
- `packages/ai-parrot/src/parrot/knowledge/pageindex/read_ledger.py` — contrato existente verificado.
- `packages/ai-parrot/src/parrot/knowledge/pageindex/citations.py` — contrato existente verificado.
- `packages/ai-parrot/src/parrot/knowledge/pageindex/framing.py` — contrato existente verificado.

## Implementation Blueprint

### Steps (in order)

1. Implementar extract_range: page/paragraph local y seq relativo a Segment.text, validación estricta de límites y revisión/manifiesto; no retrieval ni proveedor. — **why**: garantizar el contrato observable definido por la spec.
2. Devolver slice exacto completo, incluso vacío, o budget_too_small; sin expansión, clipping ni mínimo500. Whole-page continúa por bloques completos y nunca promete progreso imposible. — **why**: mantener procedencia e identidad sin alterar compatibilidad.
3. Registrar solo spans entregados en ReadLedger y crear Citation por rango exacto; whitespace/separadores no mapeados no originan citas falsas. Propagar flags y framing. — **why**: hacer explícitos los límites y fallos entre capas.
4. Construir contadores source_chars/rendered_chars/payload_chars, ps1 cursor <=8KiB ligado a snapshot/selección y presupuesto creciente; private helpers reutilizables para recortes posteriores. — **why**: evitar estados incoherentes y regresiones de integración.
5. Ejecutar pruebas propias y revisar todos los criterios — **why**: confirmar evidencia antes de cerrar TASK-6452.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py` (MODIFY)

```python
# AFTER dependency TASK-6447: attach after `"""Canonical PageIndex coordinates and partial retrieval contracts."""`.
# occurrences: 1 expected from that dependency blueprint; 0 in current checkout.
# FILL IN: verify grep -Fxc and record actual line/count after dependency lands;
# stop on missing/ambiguous anchor. This is a planned anchor, not verified existing code.
def extract_range(
    manifest: OffsetManifest, revision: DocumentRevision, selection: ExtractSelection, *,
    tree_name: str, generation: int, options: PartialOptions,
    cursor: Optional[str] = None,
) -> PartialResult:
    """Return an exact canonical slice or whole-unit continuation with strict provenance."""
    # FILL IN: identity, selector and bounds checks — AC-1.
    # FILL IN: map exact source pieces to delivered SegmentRead/Citation — AC-2.
    # FILL IN: render, measure and either return whole slice or budget_too_small — AC-3.
    # FILL IN: private bounded ps1 codec and progress validation — AC-4.
    raise NotImplementedError

# FILL IN: private helpers compose results/ledger/cursor without adding public interfaces.
# A root source_url is not in this signature; default URLs to null here.
# API wiring later supplies trusted snapshot URL context via private composition helpers.
# Recompute final rendered costs if URL presentation changes; never clip cited strings.
```

**Why**: Extracción exacta y helpers de render/cursor. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### `packages/ai-parrot/tests/knowledge/pageindex/test_partial_extraction.py` (MODIFY)

```python
# AFTER dependency TASK-6448: attach after `"""Strict selections, exact evidence, and structural partial extraction."""`.
# occurrences: 1 expected from that dependency blueprint; 0 in current checkout.
# FILL IN: verify grep -Fxc and record actual line/count after dependency lands;
# stop on missing/ambiguous anchor. This is a planned anchor, not verified existing code.
import pytest
from pathlib import Path

def test_exact_slice_strict_errors(tmp_path: Path) -> None:
    """Exact [125:300], empty slices and invalid ranges remain distinct."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_exact_citations_after_clipping(tmp_path: Path) -> None:
    """Repeated text cites only the selected final offsets and pages."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_budget_and_cursor_progress(tmp_path: Path) -> None:
    """Exact slices stay atomic and whole-unit continuation always progresses."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError
```

**Why**: Slices, citas duplicadas y progreso. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.
- [ ] `packages/ai-parrot/tests/knowledge/pageindex/test_partial_extraction.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.

## Acceptance Criteria

- [ ] AC-1: [125:300], [0:0] y extremo final devuelven exactamente la unidad elegida; fuera de rango/invertido/coerción produce código explícito.
- [ ] AC-2: citas y ledger cubren solo lo entregado, incluyendo repetición/CRLF/páginas; flags/framing se conservan.
- [ ] AC-3: límite cuenta presentación; slice nunca se corta; required_chars informa mínimo, payload_chars usa JSON compacto sin su propio campo.
- [ ] AC-4: cursor valida generación/revisión/manifiesto/selección y límite8KiB; aumento permitido, reducción/cambio/manipulación/legacy rechazados.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/pageindex/test_partial_extraction.py packages/ai-parrot/tests/knowledge/pageindex/test_read_tools.py packages/ai-parrot/tests/knowledge/pageindex/test_citations.py -q`

## Test Specification

Usar página36 con párrafo3 y duplicados en dos páginas; inspeccionar rangos exactos del ledger, no solo excerpts. Monkeypatch de búsqueda/LLM/embedding para demostrar cero llamadas. Cubrir Unicode fuera de BMP, límites negativos, bool/string, whitespace-only, vacío y unidad atómica mayor que presupuesto. Serializar cursor alterado o >8KiB y verificar rechazo sin rutas/texto en detalles.

Activar `.venv` compartida y ejecutar con `PYTHONPATH=packages/ai-parrot/src` en worktree; no `uv sync`. Guardar logs en `artifacts/logs/FEAT-1028/`. Ejecutar black (120 columnas) y ruff en los archivos Python modificados. Los tests del blueprint son scaffolds de planificación; todos deben implementar aserciones reales y no contener stubs al finalizar.

## Agent Instructions

1. Ejecutar dentro del worktree de FEAT-1028 provisionado por `$sdd-start`; no implementar en dev.
2. Leer `sdd/specs/pageindex-partial-search.spec.md` y comprobar dependencias done en `sdd/tasks/index/pageindex-partial-search.json`.
3. Revalidar imports, firmas y anclas (incluidas las creadas por dependencias); actualizar el contrato antes de editar ante drift, no inventar APIs.
4. Declarar plan breve y completar solo los archivos de esta tarea; conservar cambios ajenos.
5. Implementar los blueprints, resolver cada FILL IN, ejecutar Validation Commands y las comprobaciones de formato/lint aplicables.
6. Commit únicamente de archivos declarados. Cerrar mediante `parrot sdd task finalize` con TaskCompletionEvidence real y HEAD exacto; el finalizador escribe Completion Note y mueve el archivo. No usar close_task.sh ni mover archivos manualmente.

## Completion Note


- Task: TASK-6452
- Feature: pageindex-partial-search
- Implementation SHA: 92ba7f769d31fdab664bb9e6dce6378521a81180
- Closed at (UTC): 2026-12-14T21:31:38+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 627s · Tokens: 228270/80755 |
