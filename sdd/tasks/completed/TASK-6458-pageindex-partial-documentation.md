# TASK-6458: Documentation — wiki/knowledge/pageindex-partial-search.md

---

**Feature**: FEAT-1028 — PageIndex Partial Search
**Spec**: `sdd/specs/pageindex-partial-search.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6446, TASK-6447, TASK-6448, TASK-6449, TASK-6450, TASK-6451, TASK-6452, TASK-6453, TASK-6454, TASK-6455, TASK-6456, TASK-6457
**Assigned-to**: unassigned

## Context

Implementa M6 de la spec aprobada, con alcance verificable y sin cambiar las decisiones de §2. Consumes documented split_blocks_with_spans from TASK-6446; Consumes documented canonical models/manifests from TASK-6447; Consumes documented selection/result models from TASK-6448; Consumes documented fragment matrix methods from TASK-6449; Consumes documented manifest publication methods from TASK-6450; Consumes documented search_fragments from TASK-6451; Consumes documented extract_range from TASK-6452; Consumes documented select_excerpts from TASK-6453; Consumes documented index_partial/import behavior from TASK-6454; Consumes documented PageIndex public API from TASK-6455; Consumes documented Bookstore public API from TASK-6456; Consumes documented LibraryPageIndexToolkit delegates from TASK-6457

## Scope

**Ladder**: R7 · reuses plantilla/wiki existentes; ausencia N6 · est. ~0 código LOC

La estimación es la fila del módulo completo, compartida entre sus tareas; no sumar la fila repetida.

- Crear exactamente la página docs.pages usando sdd/templates/techwiki-page.md y las firmas implementadas; no cambiar índice wiki ni páginas ajenas.
- Documentar página física36/párrafo3 y slice[125:300] relativo a texto canónico en puntos de código, no UTF-16/bytes/PDF binario; diferenciar read_segments.
- Incluir búsqueda opt-in léxica/semántica, recortes/tablas/citas/URLs, presupuestos12000/4000/3, read_max_chars, contadores y cursores de extracción vs respuesta.
- Explicar reindex_required, reimportación legacy/dedup, index_partial autorizado, edición invalidante, ausencia/degradación semántica, errores cerrados y límites de I/O completo.
- Enlazar API con ref:parrot.knowledge.pageindex.partial/toolkit y páginas existentes de segmentos/generación; ejemplos Python y nombres de tools sin credenciales.

**NOT in scope**: otros módulos/archivos, nuevos símbolos públicos fuera de §3, dependencias, UI, endpoints, OCR, migración de bibliotecas reales, benchmarks de un corpus no suministrado.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/knowledge/pageindex-partial-search.md` | CREATE | Guía pública de uso y límites |

## Codebase Contract (Anti-Hallucination)

Base verificada estáticamente: `7911391d7520d44d5bd97c88ee54dd8041b76796`. Se releen firmas y se ejecuta `grep -Fxc` por ancla actual. Las dependencias futuras se identifican como tales, no como código ya existente.

### Verified Imports

No runtime imports: documentation only.

Imports stdlib son de Python; Pydantic/numpy/pytest son dependencias existentes. Los símbolos de repositorio se verifican en las firmas siguientes. Imports de dependencias SDD se permiten solo después de comprobar su entrega.

All documented new symbols are dependency outputs. Verify signatures after their tasks complete; no runtime source imports are added by this documentation task.

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py:1245
async def read_segments(self, tree_name: str, doc_id: Optional[str]=None, start: Optional[int]=None, end: Optional[int]=None, node_id: Optional[str]=None, max_chars: int=12000, cursor: Optional[str]=None) -> dict[str, Any]:
    # Existing implementation, not a new declaration.
```

### Does NOT Exist

- La página docs.pages no existe en base.
- No hay endpoint HTTP nuevo ni búsqueda por numeración impresa.
- La evaluación del corpus real y el SLA siguen pendientes; no afirmar benchmarks inexistentes.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/knowledge/pageindex-partial-search.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py#PageIndexToolkit.read_segments"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Usar la plantilla techwiki y los módulos API declarados en la spec; los ejemplos deben reflejar la implementación terminada.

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

1. Crear exactamente la página docs.pages usando sdd/templates/techwiki-page.md y las firmas implementadas; no cambiar índice wiki ni páginas ajenas. — **why**: garantizar el contrato observable definido por la spec.
2. Documentar página física36/párrafo3 y slice[125:300] relativo a texto canónico en puntos de código, no UTF-16/bytes/PDF binario; diferenciar read_segments. — **why**: mantener procedencia e identidad sin alterar compatibilidad.
3. Incluir búsqueda opt-in léxica/semántica, recortes/tablas/citas/URLs, presupuestos12000/4000/3, read_max_chars, contadores y cursores de extracción vs respuesta. — **why**: hacer explícitos los límites y fallos entre capas.
4. Explicar reindex_required, reimportación legacy/dedup, index_partial autorizado, edición invalidante, ausencia/degradación semántica, errores cerrados y límites de I/O completo. — **why**: evitar estados incoherentes y regresiones de integración.
5. Enlazar API con ref:parrot.knowledge.pageindex.partial/toolkit y páginas existentes de segmentos/generación; ejemplos Python y nombres de tools sin credenciales. — **why**: cerrar exposición pública con la política ya existente.
6. Ejecutar pruebas propias y revisar todos los criterios — **why**: confirmar evidencia antes de cerrar TASK-6458.

### `wiki/knowledge/pageindex-partial-search.md` (CREATE)

```markdown
---
title: PageIndex Partial Search
summary: Extract exact canonical slices and retrieve bounded, citable excerpts from long documents.
---

# PageIndex Partial Search

## Purpose

<!-- FILL IN: page/paragraph/slice and optional partial search; representation guarantees — AC-1. -->

## Public API

- [Partial extraction models and functions](ref:parrot.knowledge.pageindex.partial)
- [PageIndexToolkit](ref:parrot.knowledge.pageindex.toolkit)

## Configuration & Parameters

<!-- FILL IN: strict inputs, 12000/4000/3, server ceiling, output fields/costs — AC-2. -->

## Usage Examples

<!-- FILL IN: complete async-context Python examples and equivalent tools — AC-1–AC-3. -->
<!-- Page36 paragraph3; exact page [125:300]; paragraph-relative [125:300]; partial search. -->
<!-- Show list_documents/outline metadata, expected identities and cursor resume. -->

## Gotchas

<!-- FILL IN: closed error codes, migration, strict budgets, UTF-16 conversion, semantic fallback — AC-3. -->
<!-- Full JSON loads remain; only returned output is reduced. Do not promise token or latency SLA. -->

## Related

- [Addressable segments](pageindex-segment-store.md)
- [Atomic generation publication](pageindex-generation-publication.md)
```

**Why**: Guía pública de uso y límites. El punto de partida contiene el archivo nuevo; completar sus invariantes sin añadir interfaces fuera de la spec. Los casos de Test Specification acotan los FILL IN.

### FILL IN checklist

- [ ] `wiki/knowledge/pageindex-partial-search.md` — completar el bloque, validadores/ramas/tests de Scope y AC-1–AC-4; verificar ancla si depende de un archivo futuro.

## Acceptance Criteria

- [ ] AC-1: ejemplos ejecutables con contexto usan solo firmas finales; se distingue página/párrafo/seq y slice0-based fin exclusivo.
- [ ] AC-2: defaults, techo, recortes/citas/contadores y cursores están completos; se explica metadata sin descarga.
- [ ] AC-3: migración, errores, scopes, semántica opcional y limitaciones están descritos sin prometer evaluación no realizada.
- [ ] AC-4: parrot sdd techwiki check pasa y no quedan placeholders de plantilla; solo una página nueva.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/pageindex-partial-search.spec.md --root .`

## Test Specification

El checker techwiki está registrado como runner parrot-techwiki. Ejecutar su comando exacto después de implementar la página; revisar además todos los ejemplos contra firmas finales y enlaces relativos. No crear un test Python artificial para documentación ni ejecutar ahora el checker contra una página aún no implementada.

Activar `.venv` compartida y ejecutar con `PYTHONPATH=packages/ai-parrot/src` en worktree; no `uv sync`. Guardar logs en `artifacts/logs/FEAT-1028/`. Ejecutar black (120 columnas) y ruff en los archivos Python modificados. Los tests del blueprint son scaffolds de planificación; todos deben implementar aserciones reales y no contener stubs al finalizar.

## Agent Instructions

1. Ejecutar dentro del worktree de FEAT-1028 provisionado por `$sdd-start`; no implementar en dev.
2. Leer `sdd/specs/pageindex-partial-search.spec.md` y comprobar dependencias done en `sdd/tasks/index/pageindex-partial-search.json`.
3. Revalidar imports, firmas y anclas (incluidas las creadas por dependencias); actualizar el contrato antes de editar ante drift, no inventar APIs.
4. Declarar plan breve y completar solo los archivos de esta tarea; conservar cambios ajenos.
5. Implementar los blueprints, resolver cada FILL IN, ejecutar Validation Commands y las comprobaciones de formato/lint aplicables.
6. Commit únicamente de archivos declarados. Cerrar mediante `parrot sdd task finalize` con TaskCompletionEvidence real y HEAD exacto; el finalizador escribe Completion Note y mueve el archivo. No usar close_task.sh ni mover archivos manualmente.

## Completion Note


- Task: TASK-6458
- Feature: pageindex-partial-search
- Implementation SHA: af522a6504c02f4d9e879e3112e2d7daee531557
- Closed at (UTC): 2026-12-15T01:32:48+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: n/a · Tokens: n/a |
