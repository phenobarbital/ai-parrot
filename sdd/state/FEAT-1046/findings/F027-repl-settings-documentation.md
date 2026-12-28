---
id: F027
query_id: Q006
type: wiki_query
intent: "Find documentation of REPL startup-memory settings / prewarm configuration."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FW-006]
parent_id: null
depth: 0
---

# F027 — REPL settings: three conf keys exist, operator doc still shows WorkerConfig defaults only

## Summary

The only wiki hit for `PYTHON_REPL_PREWARM_WORKERS` is a unit test: `PythonREPLTool()` builds its `WorkerConfig` from `conf.PYTHON_REPL_MAX_WORKERS`, `conf.PYTHON_REPL_PREWARM_WORKERS` and `conf.PYTHON_REPL_IDLE_TTL_SECONDS`, and an explicit `worker_config=` argument wins. `wiki/tools/repl-worker-sandbox.md` documents `WorkerConfig` fields (defaults: prewarm 2, TTL 1800 s, max_workers 0 -> max(4, cpus) cap 16) and names only one env var, `PYTHON_REPL_EXECUTION_MODE`; the three conf keys and the idle-pool spare eviction (ccbd738fda) are not in the doc. The doc states the ownership model the proposal changes: one worker (and one pool) per tool instance, never an automatic in-process fallback.

## Citations

- wiki_page: `sym:packages/ai-parrot/tests/unit/test_startup_memory_settings.py#test_repl_tool_uses_the_worker_settings` (score 1.00)
  path: `packages/ai-parrot/tests/unit/test_startup_memory_settings.py`
  symbol: `test_repl_tool_uses_the_worker_settings` (L145-155 per wiki outline)
  excerpt: |
    monkeypatch.setattr(conf, "PYTHON_REPL_MAX_WORKERS", 3)
    monkeypatch.setattr(conf, "PYTHON_REPL_PREWARM_WORKERS", 0)
    monkeypatch.setattr(conf, "PYTHON_REPL_IDLE_TTL_SECONDS", 60)

    tool = PythonREPLTool()

    assert tool._worker_config == WorkerConfig(max_workers=3, prewarm_pool_size=0, idle_ttl_seconds=60)
    assert tool._repl_executor._max_workers == 3
    explicit = WorkerConfig(max_workers=1)
    assert PythonREPLTool(worker_config=explicit)._worker_config is explicit

- wiki_page: `file:wiki/tools/repl-worker-sandbox.md` (follow-up page)
  path: `wiki/tools/repl-worker-sandbox.md`
  lines: 60-71
  excerpt: |
    - **One worker per tool instance.** There is no broader "session" concept
      in `PythonREPLTool` — the tool instance itself is the isolation unit
      (matching its pre-existing per-instance `.locals`, never shared across
      instances). Lazy start: the worker is spawned on the first `_execute()`
      (or namespace-API) call, never in `__init__`.
    - **No automatic in-process fallback.** If the worker cannot start,
      `_execute()` returns an explicit error (see §2) — the tool never silently
      downgrades. The only way to run in-process is the explicit, logged
      `execution_mode="inprocess"` escape hatch (see §3b), chosen at
      construction time.

- path: `wiki/tools/repl-worker-sandbox.md`
  lines: 271-273
  excerpt: |
    | `max_workers` | `0` (→ `max(4, cpu_count())`, capped at 16) | Concurrency ceiling across the pool. Reaching it makes `acquire()` raise immediately — no queueing. |
    | `idle_ttl_seconds` | `1800` (30 min) | A session's worker idle past this is killed and unmapped by the pool's background sweep. |

- path: `wiki/tools/repl-worker-sandbox.md`
  lines: 301-302
  excerpt: |
    - `prewarm_pool_size` workers count against `max_workers` too (the pool
      caps `sessions + prewarmed spares` together).

- path: `wiki/tools/repl-worker-sandbox.md`
  lines: 133-134
  excerpt: |
    | Worker idle past `idle_ttl_seconds` | Killed and unmapped by the pool's background sweep; next use spawns fresh | *(not an error — the session's next call just gets a fresh, empty namespace)* | — |

## Notes

- The test also shows `max_workers` sizing the tool's `_repl_executor` (thread pool). The doc (around lines 562-575) describes an advisory warning when the shared executor is smaller than `max_workers + prewarm_pool_size`; a per-agent pool with `PYTHON_REPL_MAX_WORKERS=6` must size or decouple that executor, and the proposal says clones borrow it.
- The three keys are process-global `parrot.conf` values; the proposal's "permitir ajustes por agente" and `PYTHON_REPL_POOL_SCOPE` have no existing per-agent mechanism other than passing `worker_config=` to the tool.
- Proposal default TTL 600 s vs documented 1800 s; proposal counts the spare inside max 6, consistent with the existing ceiling rule.
- The wiki doc must be updated by the feature (ownership model, env keys, scope selector); it is the page that currently states "one worker per tool instance".
- [cross-lane: type=git_log, intent=confirm 0df3794ff5 introduced the three conf keys and whether it touched wiki/tools/repl-worker-sandbox.md]
- [cross-lane: type=grep, intent=find where conf.PYTHON_REPL_* are defined in parrot/conf.py and their fallbacks]
[citation-check: stale] wiki/tools/repl-worker-sandbox.md:301-302 — excerpt only partially matches the cited range (excerpt not found (1/2)); treat the quote as paraphrase, path and range exist
