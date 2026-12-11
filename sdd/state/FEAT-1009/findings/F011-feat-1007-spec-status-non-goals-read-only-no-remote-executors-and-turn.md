---
id: F011
query_id: Q001
type: wiki_page
intent: "Orient: read the FEAT-1007 spec page (ToolGrant / operations / guards / read-only rule)."
executed_at: 2026-12-11T01:20:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FW-001]
---

# F011 — FEAT-1007 spec: status, non-goals (read-only, no remote executors) and turn cycle

## Summary

Wiki page `file:sdd/specs/declarative-ontology-agent.spec.md` (score 0.68 on the orientation query; page
truncated, line detail read from the file, 1727 lines). The spec is `Status: approved`, revision 0.7, dated
2026-12-10. It says **nothing** about delegation to other agents, Roost or A2A — not as a goal, non-goal,
deferred item or open question (a grep for `Roost|A2A|otros agentes` over the spec returns no line; every
`deleg*` hit is about `super()` delegation). Two non-goals constrain a Roost toolkit directly: every guarded
tool is read-only, and remote executors for guarded tools are rejected. All 13 open questions are resolved.

## Citations

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 23-28
  symbol: spec header
  wiki_page_id: `file:sdd/specs/declarative-ontology-agent.spec.md` (score=0.68)
  excerpt: |
    **Feature ID**: FEAT-1007
    **Date**: 2026-12-10
    **Status**: approved
    **Specification revision**: 0.7 — code-review corrections and reuse contracts

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 93-97
  symbol: Non-Goals
  excerpt: |
    - Herramientas de escritura: toda herramienta guardada es de solo lectura.
    - Impersonación en core: los aliases de identidad quedan exclusivamente en el ejemplo y solo
      en modo demo. El resolver de core nunca sustituye tenant, usuario ni roles de la sesión.
    - Ejecutores remotos para herramientas guardadas: las guardas y los recursos pertenecen al
      proceso y al turno; un executor que evite la guarda local se rechaza.

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 104-105
  symbol: Non-Goals (Deferred: guard language)
  excerpt: |
    - Deferred: lenguaje de guardas general — entran tres guardas declarativas y un punto de extensión
      con nombre; lo justificaría una cuarta guarda repetida en dos agentes.

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 139-149
  symbol: §2 Overview — turn cycle steps 2-7
  excerpt: |
    3. `PolicyCatalog.authorized()` lee las policies y devuelve las que el llamante puede usar.
    4. `OntologyToolBuilder.build()` construye, solo para esas policies, las herramientas declaradas,
       cada una envuelta en `PolicyGuardedTool`. El resultado es un `OntologyToolBundle`, que queda
       en el ámbito de turno.
    6. Los hooks del mixin entregan al cliente LLM exactamente las herramientas del bundle. [...]
    7. Al salir del ámbito, el bundle se libera, también si el turno falla o se cancela.

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 158-163
  symbol: §2 Reparto de confianza
  excerpt: |
    | Herramientas de cada operación y sus guardas, grupo, descripción, skill | YAML `operations` | Revisión de código |
    | Estado de la policy (`enabled`, `revision`, reglas de autorización, `scope`, `max_rows`) | Nodo Policy del grafo | Operación del grafo |
    | Identidad, tenant, roles | Sesión autenticada (`ambient_permission_context`) | Host |

- path: `sdd/specs/declarative-ontology-agent.spec.md`
  lines: 1634-1648
  symbol: §8 Open Questions
  excerpt: |
    - [x] Q7: Unguarded grants — *Resolved by Jesus Lara, 2026-12-10*: allowed, with a warning at `configure()`.
    (Q1–Q13 all `[x]`; none mentions other agents.)

## Notes

- The spec's api_modules (frontmatter lines 10-17): `parrot.bots.ontology`, `parrot.bots.mixins.ontology_tools`,
  `parrot.knowledge.ontology.policy`, `.guarded_tools`, `.governed`, `.principal`, `.seed`.
- The wiki shows the FEAT-1007 tasks (TASK-6319, TASK-6323, TASK-6333) under `sdd/tasks/active/` with
  `Status: pending` — the agent is specified, not built.
- [cross-lane: type=grep, intent=confirm no `class OntologyAgent` / `guarded_tools.py` exists yet under packages/ (plan Q021)]
- [cross-lane: type=git_log, intent=check whether a feat-FEAT-1007 branch on origin already implements these modules (plan Q032)]
