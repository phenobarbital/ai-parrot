# TASK-6283: Documentation — SQLite instance store y ontology agent

**Feature**: FEAT-998 — Ontology Agent empresarial
**Spec**: `sdd/specs/ontology-agent.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6276, TASK-6277, TASK-6279, TASK-6280, TASK-6281, TASK-6282
**Assigned-to**: unassigned

## Context

Implementar M6 de la especificación aprobada: Documentation — SQLite instance store y ontology agent. Esta tarea produce únicamente los archivos declarados y respeta los contratos de §2/§3/§6.

## Scope

**Ladder**: R7 · reuses formato wiki existente (sdd/templates/techwiki-page.md), DNE-6 · est. 0 código

- Crear exactamente las dos páginas docs.pages, con frontmatter y secciones de la plantilla techwiki.
- Backend: factory, ambos ABCs, layout por tenant, esquema/vistas, SQL admitido/rechazado, transacciones, límites y errores; diferencia con vocabulario y GraphIndex.
- Agente: extras existentes, arranque Python configure/ask/shutdown, identidad autenticada, demo/connected, DSN env, SQL administrativo explícito, Jira, cuatro skills y una consulta por capítulo.
- Mostrar respuesta denied y falta de fuente, trazas/procedencia/synthetic, monedas y revisión inmutable. Laboral es ficticio sin asesoría legal ni aprobación.
- Referencias API usan ref:parrot.knowledge.ontology.sqlite_store y ref:parrot_tools.demo_workforce; links de repositorio externos a wiki con commit fijo. No crear CLI o símbolos.

**NOT in scope**: funcionalidades fuera de §6, nuevos drivers/dependencias, backend PostgreSQL del grafo, escrituras empresariales, administración de políticas en caliente, Workday real y orquestación multicapítulo automática.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/knowledge/ontology-sqlite-instance-store.md` | CREATE | M6: entrega declarada |
| `wiki/bots/agents/ontology-agent.md` | CREATE | M6: entrega declarada |

## Codebase Contract (Anti-Hallucination)

Revalidado al planificar contra `5df2c0673f26fff58b9394bb8c8c6679fc332c2f` mediante lectura/AST de fuentes y conteo de anchors. Los contratos futuros se distinguen expresamente de símbolos existentes.

### Verified Imports

Sin imports Python: entrega documental basada en la plantilla verificada.

### Existing Signatures to Use

Sin símbolos Python existentes consumidos; plantilla documental `sdd/templates/techwiki-page.md` leída y respetada.

### Planned dependency contracts

Contratos documentados nacen en las dependencias; sus firmas están en §2/§3 y sus task files. Plantilla existente leída: sdd/templates/techwiki-page.md.

### Does NOT Exist

- Ambas páginas wiki no existen. No hay CLI nueva del ejemplo ni backend PostgreSQL ontológico en esta feature.
- No se permite añadir un símbolo público fuera de los skeletons aprobados para resolver un hueco; informar el gap.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/knowledge/ontology-sqlite-instance-store.md",
      "action": "CREATE"
    },
    {
      "path": "wiki/bots/agents/ontology-agent.md",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Async-first, Pydantic v2, logging, tipos/docstrings y helpers privados. No conexiones al importar ni secretos en logs/fixtures. El blueprint es un punto de partida documental: completar todos los FILL IN y no dejar stubs en el código final. Usar Black/ruff para Python tocado.

**Parallel**: true. Documenta símbolos creados por TASK-6276 (UpsertResult/validador), TASK-6277 (SQLiteOntologyGraphStore), TASK-6279 (modelos/bootstrap), TASK-6280 (DemoWorkforceToolkit), TASK-6281 (CompanyPolicyExecutor), TASK-6282 (CompanyOntologyAgent).

## Implementation Blueprint

### Steps (in order)

1. Leer APIs implementadas de dependencias — porque la documentación describe comportamiento final comprobado.
2. Completar ambas páginas desde la plantilla — porque docs.policy=required exige exactamente esta entrega.
3. Ejecutar techwiki check y verificar ejemplos contra los tests existentes — porque los links y módulos deben resolver.

### `wiki/knowledge/ontology-sqlite-instance-store.md` (CREATE)

```markdown
---
title: SQLite ontology instance store
summary: Backend de instancias SQLite, factory y contratos; distinto de snapshots RDF y GraphIndex.
---

# SQLite ontology instance store

## Purpose

Backend de instancias SQLite, factory y contratos; distinto de snapshots RDF y GraphIndex.

## Public API

- [API](ref:parrot.knowledge.ontology.sqlite_store)

## Configuration & Parameters

<!-- FILL IN: constructor/env/defaults/readonly and tenant constraints from implemented code. -->

## Usage Examples

<!-- FILL IN: runnable Python lifecycle with authenticated ambient context, no provider secret. -->

## Gotchas

<!-- FILL IN: failure states, cancellation, limits, isolated SQLite, no live-to-demo fallback. -->

## Related

<!-- FILL IN: valid relative wiki links; commit-pinned GitHub URLs for repository paths. -->
```

**Why**: Partir de sdd/templates/techwiki-page.md y contrastar APIs finales. Sustituir todos los FILL IN por contenido verificable; no afirmar código inexistente.

### `wiki/bots/agents/ontology-agent.md` (CREATE)

```markdown
---
title: Ontology company agent
summary: Agente de cuatro capítulos gobernado por políticas, skills y permisos; modos demo y conectado.
---

# Ontology company agent

## Purpose

Agente de cuatro capítulos gobernado por políticas, skills y permisos; modos demo y conectado.

## Public API

- [API](ref:parrot_tools.demo_workforce)

## Configuration & Parameters

<!-- FILL IN: constructor/env/defaults/readonly and tenant constraints from implemented code. -->

## Usage Examples

<!-- FILL IN: runnable Python lifecycle with authenticated ambient context, no provider secret. -->

## Gotchas

<!-- FILL IN: failure states, cancellation, limits, isolated SQLite, no live-to-demo fallback. -->

## Related

<!-- FILL IN: valid relative wiki links; commit-pinned GitHub URLs for repository paths. -->
```

**Why**: Partir de sdd/templates/techwiki-page.md y contrastar APIs finales. Sustituir todos los FILL IN por contenido verificable; no afirmar código inexistente.

### FILL IN checklist

- [ ] `wiki/knowledge/ontology-sqlite-instance-store.md` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.
- [ ] `wiki/bots/agents/ontology-agent.md` — completar decisiones/bodies/datos del bloque y verificar las restricciones de Scope; no dejar marcadores en la entrega.

## Acceptance Criteria

- [ ] AC14: ambas páginas completas y parrot sdd techwiki check pasa.
- [ ] Ejemplos reproducibles y coherentes con políticas/métodos/errores implementados; cero secretos.
- [ ] AC15: solo las dos páginas, sin código/config ni API adicional.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/ontology-agent.spec.md --root .`

## Test Specification

Validar páginas, enlaces ref y módulos con techwiki check. No ejecutar Jira/Postgres reales como parte del gate. Contrastar ejemplos con test_ontology_company_agent.py ya implementado.

En worktree, activar el venv compartido y usar `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src` para las pruebas declaradas; no ejecutar `uv sync`. Guardar logs bajo `artifacts/logs/FEAT-998/`. Los nuevos tests se crean con esta tarea o proceden de una dependencia explícita; no interpretar su ausencia actual como un skip.

## Agent Instructions

1. Trabajar en el worktree de FEAT-998 con el flujo sdd-start; leer spec y verificar dependencias done en `sdd/tasks/index/ontology-agent.json`.
2. Revalidar contratos y anchors antes de editar. Para archivo creado por dependencia, comprobar el anchor planificado tras su aterrizaje. Informar drift, no inventar APIs.
3. Implementar solo archivos declarados; completar blueprint y Acceptance Criteria. No revertir cambios de otros agentes; adaptar las ediciones al estado de dependencias.
4. Ejecutar Validation Commands, Black/ruff aplicables y registrar evidencia. Commit solo archivos de tarea y estado SDD propio.
5. Cerrar mediante `parrot sdd task close TASK-6283 ontology-agent verified`; no mover task files manualmente.

## Completion Note


- Task: TASK-6283
- Feature: ontology-agent
- Implementation SHA: de32b32a32d89d7378588b9855ff1cc426980b48
- Closed at (UTC): 2026-12-09T16:06:40+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: ergo · Backend: nova · Model: us.amazon.ergo-1.0 · Attempts: 1 · Duration: 306s · Tokens: 6980976/54254 |
