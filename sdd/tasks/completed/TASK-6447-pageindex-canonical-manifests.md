# TASK-6447: Modelos canónicos, identidad v2 y manifiestos

---

**Feature**: FEAT-1028 — PageIndex Partial Search
**Spec**: `sdd/specs/pageindex-partial-search.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6446
**Assigned-to**: unassigned

## Context

Implementa M1 de la spec aprobada, con alcance verificable y sin cambiar las decisiones de §2. Consumes split_blocks_with_spans and modifies test_partial_coordinates.py created by TASK-6446.

## Scope

**Ladder**: R7 · reuses `segments.py:150`, `:231`; ausencia N1 · est. ~320 LOC

La estimación es la fila del módulo completo, compartida entre sus tareas; no sumar la fila repetida.

- Crear los cinco modelos canónicos, PartialSearchError, canonical_revision_id y build_offset_manifest de §2/§3; el resto de modelos se añade en la siguiente tarea.
- Capturar unidades page:N (incluidas páginas vacías) y section:<primer seq> mediante helpers privados desde texto original. Validar piezas, cobertura y límites sin reconstruir páginas concatenando segmentos.
- Asignar paragraph desde 1 solo a prosa y por página; tratar --- fuera de frontmatter/fences/Setext/tablas, reconocer tabla por alineación y conservar header_ranges.
- Generar ventanas <=1200, solape 200 en bloques largos, cobertura hasta el final. Hash v2 de layout/contenido sin doc_id/fecha/scan; manifest SHA-256 incluye metadatos semánticos y excluye su propio ID.

**NOT in scope**: otros módulos/archivos, nuevos símbolos públicos fuera de §3, dependencias, UI, endpoints, OCR, migración de bibliotecas reales, benchmarks de un corpus no suministrado.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py` | CREATE | Modelos canónicos, errores, builder y hashing |
| `packages/ai-parrot/tests/knowledge/pageindex/test_partial_coordinates.py` | MODIFY | Ordinals, identidad y cobertura de ventanas |

## Codebase Contract (Anti-Hallucination)

Base verificada estáticamente: `7911391d7520d44d5bd97c88ee54dd8041b76796`. Se releen firmas y se ejecuta `grep -Fxc` por ancla actual. Las dependencias futuras se identifican como tales, no como código ya existente.

### Verified Imports

```python
from __future__ import annotations
from typing import Any, Literal, Optional, Sequence
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from parrot.knowledge.pageindex.segments import DocumentRevision, Segment
import pytest
from pathlib import Path
```

Imports stdlib son de Python; Pydantic/numpy/pytest son dependencias existentes. Los símbolos de repositorio se verifican en las firmas siguientes. Imports de dependencias SDD se permiten solo después de comprobar su entrega.

Planned dependency import: `split_blocks_with_spans` from segments.py, created by TASK-6446; verify after dependency completion.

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

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py:59
class DocumentRevision(BaseModel):
    doc_id: str
    revision: str
    source: SourceInfo
    segmenter: str = 'v1'
    scored_by: Optional[str] = None
    created_at: str
    segments: list[Segment]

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

- partial.py y los modelos canónicos no existen en base.
- revision_id legacy no distingue distribución de páginas.
- El parser legacy no proporciona ordinal exclusivo de prosa.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/pageindex/test_partial_coordinates.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py#Segment",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py#DocumentRevision",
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

1. Crear los cinco modelos canónicos, PartialSearchError, canonical_revision_id y build_offset_manifest de §2/§3; el resto de modelos se añade en la siguiente tarea. — **why**: garantizar el contrato observable definido por la spec.
2. Capturar unidades page:N (incluidas páginas vacías) y section:<primer seq> mediante helpers privados desde texto original. Validar piezas, cobertura y límites sin reconstruir páginas concatenando segmentos. — **why**: mantener procedencia e identidad sin alterar compatibilidad.
3. Asignar paragraph desde 1 solo a prosa y por página; tratar --- fuera de frontmatter/fences/Setext/tablas, reconocer tabla por alineación y conservar header_ranges. — **why**: hacer explícitos los límites y fallos entre capas.
4. Generar ventanas <=1200, solape 200 en bloques largos, cobertura hasta el final. Hash v2 de layout/contenido sin doc_id/fecha/scan; manifest SHA-256 incluye metadatos semánticos y excluye su propio ID. — **why**: evitar estados incoherentes y regresiones de integración.
5. Ejecutar pruebas propias y revisar todos los criterios — **why**: confirmar evidencia antes de cerrar TASK-6447.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py` (CREATE)

```python
"""Canonical PageIndex coordinates and partial retrieval contracts."""
from __future__ import annotations
from typing import Any, Literal, Optional, Sequence
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from parrot.knowledge.pageindex.segments import DocumentRevision, Segment

class SourceSpan(BaseModel):
    """Equal-length canonical/segment ranges in Python code points."""
    model_config = ConfigDict(extra="forbid", strict=True)
    seq: StrictInt
    unit_start: StrictInt
    unit_end: StrictInt
    segment_start: StrictInt
    segment_end: StrictInt
class StructuralBlock(BaseModel):
    """Structural boundaries and page-local prose ordinal."""
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: str
    start: StrictInt
    end: StrictInt
    paragraph: Optional[StrictInt] = None
    header_ranges: list[tuple[StrictInt, StrictInt]] = Field(default_factory=list)
class CanonicalUnit(BaseModel):
    """Exact extracted page or original unpaged section."""
    model_config = ConfigDict(extra="forbid", strict=True)
    unit_id: str
    page: Optional[StrictInt] = None
    section: Optional[list[str]] = None
    text: str
    spans: list[SourceSpan]
    blocks: list[StructuralBlock]
class FragmentWindow(BaseModel):
    """Nonempty canonical window with versioned content/range identity."""
    model_config = ConfigDict(extra="forbid", strict=True)
    window_id: str
    unit_id: str
    start: StrictInt
    end: StrictInt
class OffsetManifest(BaseModel):
    """Validated immutable coordinate and fragment-index artifact."""
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal[1] = 1
    canonical_version: Literal["pageindex-text-v2"] = "pageindex-text-v2"
    doc_id: str
    revision: str
    manifest_id: str
    units: list[CanonicalUnit]
    windows: list[FragmentWindow]
    matrix_id: Optional[str] = None
    embedding_model: Optional[str] = None
    embedding_dimension: Optional[StrictInt] = None
class PartialSearchError(ValueError):
    """Closed public error code and serializable, non-sensitive details."""
    def __init__(self, code: str, details: dict[str, Any]) -> None:
        # FILL IN: validate the spec §2 closed code set and sanitize details — AC-3.
        raise NotImplementedError

def canonical_revision_id(segments: Sequence[Segment], units: Sequence[CanonicalUnit]) -> str:
    """Hash versioned content and layout, excluding timestamps and scan flags."""
    # FILL IN: canonical JSON and first 16 SHA-256 hex digits — AC-2.
    raise NotImplementedError

def build_offset_manifest(revision: DocumentRevision, units: list[CanonicalUnit]) -> OffsetManifest:
    """Validate complete provenance and build deterministic windows/manifest."""
    # FILL IN: private traversal, structural boundaries, 1200/200 windows and SHA-256 — AC-1–AC-4.
    raise NotImplementedError

# FILL IN: model validators and private unit-building helpers enforce spec §2 invariants.
# No additional public models/functions, no filesystem/provider calls in this module layer.
```

**Why**: Modelos canónicos, errores, builder y hashing. El punto de partida contiene el archivo nuevo; completar sus invariantes sin añadir interfaces fuera de la spec. Los casos de Test Specification acotan los FILL IN.

### `packages/ai-parrot/tests/knowledge/pageindex/test_partial_coordinates.py` (MODIFY)

```python
# AFTER dependency TASK-6446: attach after `"""Coordinate provenance and legacy segmentation regressions."""`.
# occurrences: 1 expected from that dependency blueprint; 0 in current checkout.
# FILL IN: verify grep -Fxc and record actual line/count after dependency lands;
# stop on missing/ambiguous anchor. This is a planned anchor, not verified existing code.
import pytest
from pathlib import Path

def test_page_paragraph_mapping(tmp_path: Path) -> None:
    """Physical page 36 exposes only prose ordinals and retains empty pages."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_layout_changes_revision(tmp_path: Path) -> None:
    """Layout or whitespace changes v2 identity while v1 remains stable."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_manifest_coverage_and_identity(tmp_path: Path) -> None:
    """Windows cover long tails and reject inconsistent mappings or hashes."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError
```

**Why**: Ordinals, identidad y cobertura de ventanas. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.
- [ ] `packages/ai-parrot/tests/knowledge/pageindex/test_partial_coordinates.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.

## Acceptance Criteria

- [ ] AC-1: unidades, párrafos, spans y encabezados satisfacen los contratos de §2; ningún span usa coincidencia ambigua.
- [ ] AC-2: hashes deterministas distinguen layout/espacios; flags y fechas no cambian identidad; v1 permanece intacto.
- [ ] AC-3: error inicia por código y expone code/details; tipos y rangos inválidos no pasan validación.
- [ ] AC-4: ventanas cubren la cola >4000 y respetan límites de bloque; manifiesto inválido produce source_map_mismatch.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/pageindex/test_partial_coordinates.py packages/ai-parrot/tests/knowledge/pageindex/test_segments.py -q`

## Test Specification

Probar página 36 con título, lista, tabla, código y captions antes del tercer párrafo; CRLF, texto duplicado, whitespace entre bloques, tablas sin alineación, Setext, frontmatter y separadores dentro de fences. Comparar hashes al cambiar solo layout, solo fecha y solo flags; probar último carácter en bloques >1200 y >4000.

Activar `.venv` compartida y ejecutar con `PYTHONPATH=packages/ai-parrot/src` en worktree; no `uv sync`. Guardar logs en `artifacts/logs/FEAT-1028/`. Ejecutar black (120 columnas) y ruff en los archivos Python modificados. Los tests del blueprint son scaffolds de planificación; todos deben implementar aserciones reales y no contener stubs al finalizar.

## Agent Instructions

1. Ejecutar dentro del worktree de FEAT-1028 provisionado por `$sdd-start`; no implementar en dev.
2. Leer `sdd/specs/pageindex-partial-search.spec.md` y comprobar dependencias done en `sdd/tasks/index/pageindex-partial-search.json`.
3. Revalidar imports, firmas y anclas (incluidas las creadas por dependencias); actualizar el contrato antes de editar ante drift, no inventar APIs.
4. Declarar plan breve y completar solo los archivos de esta tarea; conservar cambios ajenos.
5. Implementar los blueprints, resolver cada FILL IN, ejecutar Validation Commands y las comprobaciones de formato/lint aplicables.
6. Commit únicamente de archivos declarados. Cerrar mediante `parrot sdd task finalize` con TaskCompletionEvidence real y HEAD exacto; el finalizador escribe Completion Note y mueve el archivo. No usar close_task.sh ni mover archivos manualmente.

## Completion Note


- Task: TASK-6447
- Feature: pageindex-partial-search
- Implementation SHA: aa6d6e47468deca9157cda22c712fea5297e321b
- Closed at (UTC): 2026-12-14T21:09:15+00:00
- Fix commits: aa6d6e47468deca9157cda22c712fea5297e321b

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 304s · Tokens: 3337312/22432 · feedback coder-feedback:f21781e07e6b1a5aa2ae2a67 (str-find-offset-mapping-ignores-crlf, fixed aa6d6e47) |
