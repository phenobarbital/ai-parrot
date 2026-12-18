---
id: F018
query_id: Q040
type: git_log
intent: "Recent history of the repl_worker package."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FG-001]
parent_id: null
depth: 0
---

# F018 — repl_worker history on origin/dev, last 120 days

## Summary

22 commits touch `packages/ai-parrot/src/parrot/tools/repl_worker/` since 2026-09-02 (author Jesus Lara / "Jesus"). Four waves: `bug-workerpool-repl` (2026-09-02, readiness-gated spares, kill path, cancelled top-up), `repl-worker-idle-detection-memory-guardrails` (2026-09-03, ProcessObserver, SIGINT interruption, host memory reserve + pressure eviction in WorkerPool), Arrow transport / protocol fixes (2026-09-08 to 2026-10-27, FEAT-751), and one lifecycle fix on 2026-12-17 (`ccbd738fda`). `pool.py` was untouched between 2026-09-03 (`8ac4b79e33`) and `ccbd738fda`. Only FEAT-751 is named in a subject line; code comments cite FEAT-380 (see FG-003).

## Citations

- sha: `ccbd738fda` | 2026-12-17 | Jesus Lara | fix(repl-worker): evict the prewarmed spares of an idle pool
  files: `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py`

- sha: `f514b78af6` | 2026-10-27 | Jesus | fix(repl-worker): carry pandas-3 Arrow values and widen the unpickle allowlist
  files: `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`, `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py`

- sha: `d7ffdd19aa` | 2026-10-27 | Jesus Lara | style(repl-worker-protocol-fixes): FEAT-751 — full lint pass
  files: `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py`

- sha: `4e25c242f9` | 2026-10-27 | Jesus Lara | feat(repl-worker-protocol-fixes): TASK-4752 — per-variable snapshot decode
  files: `handle.py`, `protocol.py` (repl_worker)

- sha: `b0106db533` | 2026-10-26 | Jesus Lara | feat(bots-data-fixes): TASK-4751 — Arrow value codec for repl_worker + tolerant data-variable inference
  files: `protocol.py`

- sha: `7f2c4ab1a5` | 2026-09-08 | Jesus Lara | feat(workingmemory-toolkit): TASK-2992 — Add strict Arrow and safe JSON worker transport
  files: `handle.py`, `inprocess.py`, `protocol.py`, `packages/ai-parrot/src/parrot/tools/repl_worker/transport.py`, `worker.py`

- sha: `860137d80f` | 2026-09-03 | Jesus Lara | fix(repl-worker-idle-detection-memory-guardrails): code review fixes — WorkerConfig validator regression, redundant verdict() call
  files: `handle.py`

- sha: `8ac4b79e33` | 2026-09-03 | Jesus Lara | feat(repl-worker-idle-detection-memory-guardrails): TASK-2779 — Enforce host memory reserve and pressure eviction in WorkerPool
  files: `pool.py`

- sha: `106613f96a` | 2026-09-03 | Jesus Lara | feat(...guardrails): TASK-2778 — Add two-stage deadline interruption and in-process verdict
  files: `handle.py`, `inprocess.py`

- sha: `10f6531536` | 2026-09-03 | Jesus Lara | feat(...guardrails): TASK-2777 — Wire observer lifecycle and diagnostics into WorkerHandle
  files: `handle.py`

- sha: `f484a4cb1b` | 2026-09-03 | Jesus Lara | feat(...guardrails): TASK-2776 — Make worker execution safely interruptible with SIGINT
  files: `worker.py`

- sha: `a9ed0d4042` | 2026-09-03 | Jesus Lara | feat(...guardrails): TASK-2775 — Implement ProcessObserver sampling and verdicts
  files: `__init__.py`, `handle.py`, `packages/ai-parrot/src/parrot/tools/repl_worker/observer.py`

- sha: `90c826a89d` | 2026-09-03 | Jesus Lara | feat(...guardrails): TASK-2774 — Add observation, interrupt, and memory configuration models
  files: `__init__.py`, `protocol.py`

- sha: `6036f275e6` | 2026-09-03 | Jesus Lara | feat(pythonrepl): execution_mode='inprocess' escape hatch + worker bootstrap diagnostics
  files: `__init__.py`, `handle.py`, `inprocess.py`, `worker.py`

- sha: `e964ed2f7a` | 2026-09-02 | Jesus | fix(bug-workerpool-repl): remaining review findings — kill lock, death_summary(), executor-sizing warning, docs accuracy
  files: `handle.py`, `pool.py`

- sha: `e0a2e07af2` | 2026-09-02 | Jesus | fix(bug-workerpool-repl): second-review criticals — kill path off the request executor, ceiling re-checked after readiness
  files: `handle.py`, `pool.py`

- sha: `e1fca304fa` | 2026-09-02 | Jesus | style: apply black formatting (post sdd-worker)
  files: `handle.py`, `protocol.py`

- sha: `2125d20baa` | 2026-09-02 | Jesus | fix(bug-workerpool-repl): code-review findings — cancelled _send parks its reply, cancelled top-up kills its worker, drain timeout is not reported as namespace loss
  files: `handle.py`, `pool.py`

- sha: `a857496158` | 2026-09-02 | Jesus | feat(bug-workerpool-repl): TASK-2760 — readiness-gated spares + restart-loop visibility
  files: `pool.py`

- sha: `c339695af9` | 2026-09-02 | Jesus | feat(bug-workerpool-repl): TASK-2759 — WorkerHandle readiness future, non-lethal namespace timeouts, messaged errors
  files: `__init__.py`, `handle.py`

- sha: `e23f8be573` | 2026-09-02 | Jesus | feat(bug-workerpool-repl): TASK-2758 — worker emits the ReadyResponse frame after bootstrap
  files: `worker.py`

- sha: `b4914bc966` | 2026-09-02 | Jesus | feat(bug-workerpool-repl): TASK-2757 — ReadyResponse frame + WorkerConfig timeout fields
  files: `__init__.py`, `protocol.py`

## Notes

- The package itself is older than the 120-day window (its creation commit, FEAT-380 per code comments, was not queried).
- Prior cancellation/kill-path fixes (`2125d20baa`, `e0a2e07af2`, `e964ed2f7a`) are the precedents for the proposal's handle/transport cleanup checks.
- [cross-lane: type=read, intent=map the FEAT ids of slugs bug-workerpool-repl and repl-worker-idle-detection-memory-guardrails from sdd/specs or sdd/tasks/index]
