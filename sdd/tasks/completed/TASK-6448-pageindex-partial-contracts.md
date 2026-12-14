# TASK-6448: Contratos de selección, resultados y presupuesto

---

**Feature**: FEAT-1028 — PageIndex Partial Search
**Spec**: `sdd/specs/pageindex-partial-search.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6447
**Assigned-to**: unassigned

## Context

Implementa M1 de la spec aprobada, con alcance verificable y sin cambiar las decisiones de §2. Extends partial.py and uses PartialSearchError created by TASK-6447; creates extraction test file.

## Scope

**Ladder**: R7 · reuses `segments.py:150`, `:231`; ausencia N1 · est. ~320 LOC

La estimación es la fila del módulo completo, compartida entre sus tareas; no sumar la fila repetida.

- Añadir ExtractSelection, PartialOptions, FragmentHit, Excerpt y PartialResult con campos exactos de §2.
- Rechazar extras, bool/string/float en enteros nuevos, selectores incompatibles, límites incompletos, señales desconocidas y score no finito; validación dependiente de longitud permanece en extracción.
- Separar texto fuente, presentación y framing; alinear citation_urls con citations y documentar contadores sin introducir campo url en Citation.

**NOT in scope**: otros módulos/archivos, nuevos símbolos públicos fuera de §3, dependencias, UI, endpoints, OCR, migración de bibliotecas reales, benchmarks de un corpus no suministrado.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py` | MODIFY | Cinco modelos de entrada/salida restantes |
| `packages/ai-parrot/tests/knowledge/pageindex/test_partial_extraction.py` | CREATE | Invariantes entre modelos de selección y procedencia |

## Codebase Contract (Anti-Hallucination)

Base verificada estáticamente: `7911391d7520d44d5bd97c88ee54dd8041b76796`. Se releen firmas y se ejecuta `grep -Fxc` por ancla actual. Las dependencias futuras se identifican como tales, no como código ya existente.

### Verified Imports

```python
from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, StrictInt
from parrot.knowledge.pageindex.citations import Citation
from parrot.knowledge.pageindex.segments import SegmentRead
import pytest
from pathlib import Path
```

Imports stdlib son de Python; Pydantic/numpy/pytest son dependencias existentes. Los símbolos de repositorio se verifican en las firmas siguientes. Imports de dependencias SDD se permiten solo después de comprobar su entrega.

PartialSearchError and canonical models are supplied by TASK-6447, not current-base imports.

### Existing Signatures to Use

```python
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
```

### Does NOT Exist

- ExtractSelection/PartialResult no existen en base; se crean aquí.
- Citation no tiene atributo url.
- read_segments.start/end no son slices de caracteres.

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
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/segments.py#SegmentRead",
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/citations.py#Citation"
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

## Implementation Blueprint

### Steps (in order)

1. Añadir ExtractSelection, PartialOptions, FragmentHit, Excerpt y PartialResult con campos exactos de §2. — **why**: garantizar el contrato observable definido por la spec.
2. Rechazar extras, bool/string/float en enteros nuevos, selectores incompatibles, límites incompletos, señales desconocidas y score no finito; validación dependiente de longitud permanece en extracción. — **why**: mantener procedencia e identidad sin alterar compatibilidad.
3. Separar texto fuente, presentación y framing; alinear citation_urls con citations y documentar contadores sin introducir campo url en Citation. — **why**: hacer explícitos los límites y fallos entre capas.
4. Ejecutar pruebas propias y revisar todos los criterios — **why**: confirmar evidencia antes de cerrar TASK-6448.

### `packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py` (MODIFY)

```python
# AFTER dependency TASK-6447: attach after `"""Canonical PageIndex coordinates and partial retrieval contracts."""`.
# occurrences: 1 expected from that dependency blueprint; 0 in current checkout.
# FILL IN: verify grep -Fxc and record actual line/count after dependency lands;
# stop on missing/ambiguous anchor. This is a planned anchor, not verified existing code.
from typing import Literal, Optional
from pydantic import BaseModel, ConfigDict, StrictInt
from parrot.knowledge.pageindex.citations import Citation
from parrot.knowledge.pageindex.segments import SegmentRead

class ExtractSelection(BaseModel):
    """Exactly one page/segment selector and an optional strict half-open slice."""
    model_config = ConfigDict(extra="forbid", strict=True)
    page: Optional[StrictInt] = None
    paragraph: Optional[StrictInt] = None
    seq: Optional[StrictInt] = None
    start: Optional[StrictInt] = None
    end: Optional[StrictInt] = None
class PartialOptions(BaseModel):
    """Positive rendered-character and fragment budgets, with API server ceilings."""
    model_config = ConfigDict(extra="forbid", strict=True)
    max_chars: StrictInt = 12000
    max_passage_chars: StrictInt = 4000
    max_fragments: StrictInt = 3
class FragmentHit(BaseModel):
    """Finite ranking signal bound to a manifest window."""
    model_config = ConfigDict(extra="forbid", strict=True)
    doc_id: str
    manifest_id: str
    window_id: str
    score: float
    signals: list[str]
class Excerpt(BaseModel):
    """Verbatim source range and only the delivered reads/citations."""
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str
    unit_id: str
    start: StrictInt
    end: StrictInt
    page: Optional[StrictInt] = None
    paragraph: Optional[StrictInt] = None
    role: Literal["evidence", "table_header"]
    reads: list[SegmentRead]
    citations: list[Citation]
    citation_urls: list[Optional[str]]
class PartialResult(BaseModel):
    """Snapshot-bound extraction with observable presentation costs and progress."""
    model_config = ConfigDict(extra="forbid", strict=True)
    tree_name: str
    doc_id: str
    revision: str
    manifest_id: str
    generation: StrictInt
    canonical_version: str
    unit_length: Optional[StrictInt] = None
    paragraph_count: Optional[StrictInt] = None
    excerpts: list[Excerpt]
    text: str
    rendered_text: str
    framed: str
    truncated: bool
    next_cursor: Optional[str] = None
    source_chars: StrictInt
    rendered_chars: StrictInt
    payload_chars: StrictInt
    diagnostics: list[str]

# FILL IN: validators implement selector combinations, strict numbers, finite scores,
# lexical/semantic signal allowlist and aligned citation URLs — AC-1–AC-3.
# FILL IN: translate new validation failures to PartialSearchError where public boundaries require it.
# FILL IN: retain every canonical definition added by the dependency; merge imports once.
```

**Why**: Cinco modelos de entrada/salida restantes. Aplicar dentro del archivo/clase indicado, conservando el resto; no reemplazar el archivo completo con este fragmento. Los imports se fusionan al inicio y los métodos se indentan dentro de su clase. Los casos de Test Specification acotan los FILL IN.

### `packages/ai-parrot/tests/knowledge/pageindex/test_partial_extraction.py` (CREATE)

```python
"""Strict selections, exact evidence, and structural partial extraction."""
import pytest
from pathlib import Path

def test_selection_and_result_invariants(tmp_path: Path) -> None:
    """Reject ambiguous selectors, coerced numbers and mismatched citation provenance."""
    # FILL IN: implement fixture and assertions from Test Specification / local AC-1–AC-4.
    raise NotImplementedError
```

**Why**: Invariantes entre modelos de selección y procedencia. El punto de partida contiene el archivo nuevo; completar sus invariantes sin añadir interfaces fuera de la spec. Los casos de Test Specification acotan los FILL IN.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/pageindex/partial.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.
- [ ] `packages/ai-parrot/tests/knowledge/pageindex/test_partial_extraction.py` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.

## Acceptance Criteria

- [ ] AC-1: page y seq son excluyentes; paragraph requiere page; start/end se aportan juntos.
- [ ] AC-2: valores nuevos estrictos rechazan coerción y presupuestos no positivos; defaults 12000/4000/3.
- [ ] AC-3: hits/resultados no admiten señales inválidas ni citas/URLs desalineadas; errores mantienen códigos serializables.
- [ ] AC-4: pruebas ejercitan invariantes nuevas entre campos; no se prueban trivialidades de Pydantic ni slicing de Python.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/pageindex/test_partial_extraction.py -q`

## Test Specification

Parametrizar combinaciones page/paragraph/seq y límites, incluyendo cero, vacío válido start=end, bool/string/float. Probar hit no finito, señales desconocidas y dos citas con una URL; comprobar fallos de contrato explícitos. No afirmar límites de longitud antes de resolver el texto.

Activar `.venv` compartida y ejecutar con `PYTHONPATH=packages/ai-parrot/src` en worktree; no `uv sync`. Guardar logs en `artifacts/logs/FEAT-1028/`. Ejecutar black (120 columnas) y ruff en los archivos Python modificados. Los tests del blueprint son scaffolds de planificación; todos deben implementar aserciones reales y no contener stubs al finalizar.

## Agent Instructions

1. Ejecutar dentro del worktree de FEAT-1028 provisionado por `$sdd-start`; no implementar en dev.
2. Leer `sdd/specs/pageindex-partial-search.spec.md` y comprobar dependencias done en `sdd/tasks/index/pageindex-partial-search.json`.
3. Revalidar imports, firmas y anclas (incluidas las creadas por dependencias); actualizar el contrato antes de editar ante drift, no inventar APIs.
4. Declarar plan breve y completar solo los archivos de esta tarea; conservar cambios ajenos.
5. Implementar los blueprints, resolver cada FILL IN, ejecutar Validation Commands y las comprobaciones de formato/lint aplicables.
6. Commit únicamente de archivos declarados. Cerrar mediante `parrot sdd task finalize` con TaskCompletionEvidence real y HEAD exacto; el finalizador escribe Completion Note y mueve el archivo. No usar close_task.sh ni mover archivos manualmente.

## Completion Note


- Task: TASK-6448
- Feature: pageindex-partial-search
- Implementation SHA: 0a365fb7e80e6ba2c4de2baa18e49b232b2ee985
- Closed at (UTC): 2026-12-14T21:14:18+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 157s · Tokens: 702327/7046 |
