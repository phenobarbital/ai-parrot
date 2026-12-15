# TASK-6453: Recortes temáticos múltiples, tablas y presupuesto

---

**Feature**: FEAT-1028 — PageIndex Partial Search
**Spec**: `sdd/specs/pageindex-partial-search.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6452
**Assigned-to**: unassigned

## Context

Implementa M4 de la spec aprobada, con alcance verificable y sin cambiar las decisiones de §2. Reuses extraction render/ledger/cursor helpers and serializes partial.py/test_partial_extraction.py from TASK-6452.

## Scope

**Ladder**: R7 · reuses `read_ledger.py:69`, `citations.py:47`; ausencia N4 · est. ~300 LOC

La estimación es la fila del módulo completo, compartida entre sus tareas; no sumar la fila repetida.

- Implementar select_excerpts desde hits verificables, sin invocar búsqueda; expansión por tema solo dentro de eligible_seqs y del mismo contexto.
- Si tema no cabe, reducir a párrafos; párrafo gigante a frases con puntuación segura sin partir decimales; si no existe límite seguro, unidad atómica/error explícito.
- Conservar filas completas y encabezados como Excerpt role=table_header con su procedencia; no inventar encabezados en tablas aplanadas.
- Fusionar solapes/adyacencias compatibles y ordenar documentalmente varias menciones; … es presentación. Incluir presupuesto por pasaje, max_fragments y continuación antes de unidad que no cabe.

**NOT in scope**: otros módulos/archivos, nuevos símbolos públicos fuera de §3, dependencias, UI, endpoints, OCR, migración de bibliotecas reales, benchmarks de un corpus no suministrado.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py` | MODIFY | Selección estructural desde FragmentHit |
| `packages/ai-parrot/tests/knowledge/pageindex/test_partial_extraction.py` | MODIFY | Temas/tablas/elegibilidad/presupuesto multi-hit |

## Codebase Contract (Anti-Hallucination)

Base verificada estáticamente: `7911391d7520d44d5bd97c88ee54dd8041b76796`. Se releen firmas y se ejecuta `grep -Fxc` por ancla actual. Las dependencias futuras se identifican como tales, no como código ya existente.

### Verified Imports

```python
from typing import Optional, Sequence
from pathlib import Path
import pytest
from parrot.knowledge.pageindex.segments import DocumentRevision
```

Imports stdlib son de Python; Pydantic/numpy/pytest son dependencias existentes. Los símbolos de repositorio se verifican en las firmas siguientes. Imports de dependencias SDD se permiten solo después de comprobar su entrega.

FragmentHit from TASK-6448; private extraction helpers and extract_range from TASK-6452.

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

# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/read_ledger.py:69
def record(self, result: ReadResult) -> None:
    # Existing implementation, not a new declaration.
```

### Does NOT Exist

- select_excerpts no existe en base.
- No hay encabezado recuperable garantizado en una tabla aplanada.
- Unión con … no es un único span fuente.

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
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/citations.py#Citation",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/read_ledger.py#ReadLedger.record"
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
- `packages/ai-parrot/src/parrot/knowledge/pageindex/citations.py` — contrato existente verificado.
- `packages/ai-parrot/src/parrot/knowledge/pageindex/read_ledger.py` — contrato existente verificado.

## Implementation Blueprint

### Steps (in order)

1. Implementar select_excerpts desde hits verificables, sin invocar búsqueda; expansión por tema solo dentro de eligible_seqs y del mismo contexto. — **why**: garantizar el contrato observable definido por la spec.
2. Si tema no cabe, reducir a párrafos; párrafo gigante a frases con puntuación segura sin partir decimales; si no existe límite seguro, unidad atómica/error explícito. — **why**: mantener procedencia e identidad sin alterar compatibilidad.
3. Conservar filas completas y encabezados como Excerpt role=table_header con su procedencia; no inventar encabezados en tablas aplanadas. — **why**: hacer explícitos los límites y fallos entre capas.
4. Fusionar solapes/adyacencias compatibles y ordenar documentalmente varias menciones; … es presentación. Incluir presupuesto por pasaje, max_fragments y continuación antes de unidad que no cabe. — **why**: evitar estados incoherentes y regresiones de integración.
5. Ejecutar pruebas propias y revisar todos los criterios — **why**: confirmar evidencia antes de cerrar TASK-6453.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py` (MODIFY)

```python
# AFTER dependency TASK-6447: attach after `"""Canonical PageIndex coordinates and partial retrieval contracts."""`.
# occurrences: 1 expected from that dependency blueprint; 0 in current checkout.
# FILL IN: verify grep -Fxc and record actual line/count after dependency lands;
# stop on missing/ambiguous anchor. This is a planned anchor, not verified existing code.
def select_excerpts(
    manifest: OffsetManifest, revision: DocumentRevision, hits: Sequence[FragmentHit], *,
    tree_name: str, generation: int, eligible_seqs: set[int], options: PartialOptions,
    cursor: Optional[str] = None,
) -> PartialResult:
    """Expand eligible evidence without breaking rows, provenance or continuation progress."""
    # FILL IN: verify hit identity; select within authorized structural ranges — AC-1.
    # FILL IN: topic/paragraph/safe-sentence fallback and headers as separate spans — AC-2.
    # FILL IN: merge/order/cite and account all rendered characters — AC-3.
    # FILL IN: deterministic candidate selection and budget-increasing continuation — AC-4.
    raise NotImplementedError

# Reuse private exact-extraction result/ledger helpers; do not copy a second renderer.
# shortcut: conservative punctuation boundaries; improve only with measured real-corpus need.
# FILL IN: private global cursor support consumed by API assembly; no public cursor plugin API.
```

**Why**: Selección estructural desde FragmentHit. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### `packages/ai-parrot/tests/knowledge/pageindex/test_partial_extraction.py` (MODIFY)

```python
# AFTER dependency TASK-6448: attach after `"""Strict selections, exact evidence, and structural partial extraction."""`.
# occurrences: 1 expected from that dependency blueprint; 0 in current checkout.
# FILL IN: verify grep -Fxc and record actual line/count after dependency lands;
# stop on missing/ambiguous anchor. This is a planned anchor, not verified existing code.
import pytest
from pathlib import Path

def test_structural_boundaries(tmp_path: Path) -> None:
    """True separators and two distant mentions preserve complete prose."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_table_header_provenance(tmp_path: Path) -> None:
    """Complete rows and repeated headers retain separate source ranges."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError

def test_filtered_excerpt_progress(tmp_path: Path) -> None:
    """Expansion cannot cross permissions and never returns a stuck cursor."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError
```

**Why**: Temas/tablas/elegibilidad/presupuesto multi-hit. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.
- [ ] `packages/ai-parrot/tests/knowledge/pageindex/test_partial_extraction.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.

## Acceptance Criteria

- [ ] AC-1: dos menciones generan varios recortes y …; ningún rango/encabezado cruza ownership o segmento no elegible.
- [ ] AC-2: --- en frontmatter/fences/Setext/tablas no divide tema; filas completas y encabezados propios; estructura inexistente no se inventa.
- [ ] AC-3: citas salen de rangos finales, páginas independientes, presentación <=presupuesto contando etiquetas/encabezados/repeticiones.
- [ ] AC-4: unidad mínima insuficiente da required_chars; cursores deterministas avanzan y se ligan a selección/configuración.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/pageindex/test_partial_extraction.py -q`

## Test Specification

Dos hits del mismo tema, solapados y separados por contenido omitido; tabla con fila deseada fuera del primer presupuesto; encabezado autorizado/no autorizado. Frontmatter inicial, fences, Setext y tabla falsa. Frases con decimal y párrafo sin puntuación. Confirmar que aumentar presupuesto retoma selección previa sin omitir ni repetir evidencia por deriva de cursor.

Activar `.venv` compartida y ejecutar con `PYTHONPATH=packages/ai-parrot/src` en worktree; no `uv sync`. Guardar logs en `artifacts/logs/FEAT-1028/`. Ejecutar black (120 columnas) y ruff en los archivos Python modificados. Los tests del blueprint son scaffolds de planificación; todos deben implementar aserciones reales y no contener stubs al finalizar.

## Agent Instructions

1. Ejecutar dentro del worktree de FEAT-1028 provisionado por `$sdd-start`; no implementar en dev.
2. Leer `sdd/specs/pageindex-partial-search.spec.md` y comprobar dependencias done en `sdd/tasks/index/pageindex-partial-search.json`.
3. Revalidar imports, firmas y anclas (incluidas las creadas por dependencias); actualizar el contrato antes de editar ante drift, no inventar APIs.
4. Declarar plan breve y completar solo los archivos de esta tarea; conservar cambios ajenos.
5. Implementar los blueprints, resolver cada FILL IN, ejecutar Validation Commands y las comprobaciones de formato/lint aplicables.
6. Commit únicamente de archivos declarados. Cerrar mediante `parrot sdd task finalize` con TaskCompletionEvidence real y HEAD exacto; el finalizador escribe Completion Note y mueve el archivo. No usar close_task.sh ni mover archivos manualmente.

## Completion Note


- Task: TASK-6453
- Feature: pageindex-partial-search
- Implementation SHA: 859bb8c6f5d20b89cd5271112b5554ee327e5ce8
- Closed at (UTC): 2026-12-14T21:48:51+00:00
- Fix commits: 859bb8c6f5d20b89cd5271112b5554ee327e5ce8

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol (attempt 1, empty: sub-worktree removed by orchestrator cleanup) then kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 2 · Duration: 667s · Tokens: 5018968/27606 · salvaged, completed by worker (attempt 3) · feedback coder-feedback:7521047c82c56fa23f968789 (dead-helper-and-silent-skip-no-progress, fixed 859bb8c6) |
