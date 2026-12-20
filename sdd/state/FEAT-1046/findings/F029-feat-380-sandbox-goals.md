---
id: F029
query_id: Q002
type: wiki_page
intent: "Follow-up: FEAT-380 spec goals and resolved decisions that the pool redesign must respect (session isolation, no in-process fallback, reset semantics)."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FW-008]
parent_id: null
depth: 2
---

# F029 — FEAT-380 sandbox-hardening: goals and resolved decisions behind the pool

## Summary

FEAT-380 fixes the invariants the proposal says it preserves: one long-lived spawned worker per session (G7, isolation between users' namespaces), explicit degradation with never a silent fallback to in-process `exec()` (G8), an unchanged output contract (G5), and the static gate on both sides (G6). Prewarm in v1 and "immediate rejection at the ceiling, no indefinite queue" were resolved in the brainstorm. The protocol's `reset` message is defined as equivalent to `reset_environment()`, and the spec's test plan expects `reset_environment()` to restart the worker; the proposal relies on `reset` for same-session reuse, so its exact semantics need a code check. The sandbox is explicitly not an adversarial boundary (shared kernel, network, filesystem), which backs the proposal's rule that a worker that ran user code never returns to the spare list or to another session.

## Citations

- wiki_page: `file:sdd/specs/sandbox-hardening.spec.md` (follow-up page; content truncated by the wiki)
  path: `sdd/specs/sandbox-hardening.spec.md`
  excerpt: |
    - **G7 (C7)** — Aislamiento por sesión: un worker por sesión; el código de un
      usuario no alcanza el namespace de otro.
    - **G8 (C8)** — Degradación explícita: si el worker no arranca, error claro.
      **Nunca** fallback silencioso a `exec()` in-process.

- path: `sdd/specs/sandbox-hardening.spec.md`
  lines: 134-138 (start line verified, range approximate)
  excerpt: |
    - **Pool de pre-calentado**: incluido en v1, tamaño configurable, default
      pequeño. Primera llamada pasa de 1–3 s a milisegundos.
    - **Techo y TTL**: rechazo inmediato con error claro al alcanzar el techo
      (sin cola indefinida). Defaults: techo `max(4, cpu_count)` con tope ~16;
      TTL de inactividad 30 min. Configurables por despliegue.

- path: `sdd/specs/sandbox-hardening.spec.md`
  lines: 182
  excerpt: |
    | `reset` | host → worker | — (equivale a `reset_environment()`) |

- path: `sdd/specs/sandbox-hardening.spec.md`
  lines: 405
  excerpt: |
    | `test_reset_environment_restarts_worker` | 5 | `reset_environment()` → worker nuevo, namespace limpio |

- path: `sdd/specs/sandbox-hardening.spec.md`
  excerpt: |
    - **Frontera de seguridad completa / contención adversarial.** El worker
      comparte kernel, red y FS con el host. Se compra acotación de recursos y
      radio de explosión, no contención de un atacante dirigido.

## Notes

- Tension to resolve in the proposal: line 182 (reset is an in-worker message) vs line 405 (reset_environment restarts the worker). The proposal's 7.84 ms same-PID turns assume an in-worker reset through the handle.
- The proposal measured prewarm as ineffective for private pools (2.07 s with spares vs 2.01 s without); the FEAT-380 claim "primera llamada pasa a milisegundos" holds only when the spare is ready before the first acquire, which lazy `_ensure_started()` prevents for a one-turn pool.
- "Sin cola indefinida" permits a bounded wait; TASK-1942 and the wiki doc word it more strictly as "no queueing". A bounded wait in stage B should be recorded as a deliberate contract change.
- [cross-lane: type=read, intent=read WorkerHandle.reset and PythonREPLTool.reset_environment to establish whether reset keeps the process and what state survives (modules, files, threads)]
