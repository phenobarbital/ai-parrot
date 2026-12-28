---
id: F018
query_id: Q038
type: read
intent: "Procedure brief and probes inside the sdd-coder engine."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-109]
---

# F018 — sdd_coder engine: procedure briefing imports five SDD symbols inside a catch-all

## Summary

`_procedure_briefing_for` in `flows/dev_loop/sdd_coder/engine.py` lazily imports `ProcedureSettings`, `load_sdd_config` (config), `render_brief` (scripts.procedure), and `SddProbeRunner`, `scope_for` (scripts.procedure_probes), alongside three core `parrot.knowledge.wiki.procedure` imports. All of it sits inside `try/except Exception`, so a missing `parrot.sdd` logs at debug level and returns an empty string — the briefing is silently dropped.

## Citations

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
  lines: 7120-7128
  symbol: `_procedure_briefing_for (imports)`
  excerpt: |
                from parrot.knowledge.wiki.procedure.index import is_stale, read_index
                from parrot.knowledge.wiki.procedure.plane import ProcedurePlane
                from parrot.knowledge.wiki.procedure.resolver import resolve
                from parrot.sdd.config import ProcedureSettings, load_sdd_config
                from parrot.sdd.scripts.procedure import render_brief
                from parrot.sdd.scripts.procedure_probes import SddProbeRunner, scope_for

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
  lines: 7130-7134
  symbol: `config use`
  excerpt: |
                root = Path(ctx.worktree)
                config = await asyncio.to_thread(load_sdd_config, root)
                settings = config.procedure or ProcedureSettings()
                if not settings.enabled:
                    return ""

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
  lines: 7144-7153
  symbol: `local_brief and fallback`
  excerpt: |
                    scope = scope_for(root, feature=ctx.feature, task=task.task_id)
                    resolution = resolve(specs, scope, SddProbeRunner(root), allow_remote=False)
                    return render_brief(resolution, max_lines=settings.brief_max_lines)
    
                return await asyncio.to_thread(local_brief)
            except Exception:  # noqa: BLE001 — advisory context must never break dispatch
                self.logger.debug("procedure briefing skipped for %s", task.task_id, exc_info=True)
                return ""

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
  lines: 7101-7118
  symbol: `_experience_briefing_for`
  excerpt: |
                service = await asyncio.to_thread(ExperienceService.from_root, root)

## Notes

- Call shapes: `load_sdd_config(root)`; `ProcedureSettings()` default; `scope_for(root, feature=ctx.feature, task=task.task_id)`; `SddProbeRunner(root)` passed as the probe-runner argument of core's `resolve(specs, scope, runner, allow_remote=False)`; `render_brief(resolution, max_lines=settings.brief_max_lines)`.
- The split is: the procedure plane, index and resolver are core (`parrot.knowledge.wiki.procedure.*`); the probe runner, scope builder and brief renderer are SDD.
- This was the only `parrot.sdd` reference the lane's grep found in the 8,354-line engine file; the neighbouring `_experience_briefing_for` uses no SDD import.
- The same `SddProbeRunner` / `scope_for` pair is used by the wiki procedure operation (FC-113).
