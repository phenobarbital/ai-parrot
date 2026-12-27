---
id: FC-113
query_id: Q042
type: read
intent: "Procedure index and operations use of SDD helpers."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
---

# FC-113 — wiki procedure operation: lazy SDD probe imports, ImportError surfaces as an error result

## Summary

`op_procedure_next` in `knowledge/wiki/procedure/operations.py` lazily imports `checkout_root` (scripts.procedure_advice) and `SddProbeRunner`, `scope_for` (scripts.procedure_probes). The surrounding handlers turn any exception into `OperationResult(is_error=True)`; a missing `parrot.sdd` therefore yields the text "ModuleNotFoundError: ..." rather than a crash. The no-plane messages name the SDD command `parrot sdd procedure build`.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/operations.py`
  lines: 90-98
  symbol: `op_procedure_next (entry)`
  excerpt: |
        root = context.get("root")
        if not procedure_plane_available(root):
            return OperationResult(text="No procedure plane. Run: parrot sdd procedure build")

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/operations.py`
  lines: 100-105
  symbol: `lazy imports`
  excerpt: |
        try:
            from parrot.knowledge.wiki.procedure.index import is_stale, read_index
            from parrot.knowledge.wiki.procedure.plane import ProcedurePlane
            from parrot.knowledge.wiki.procedure.resolver import resolve
            from parrot.sdd.scripts.procedure_advice import checkout_root
            from parrot.sdd.scripts.procedure_probes import SddProbeRunner, scope_for

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/operations.py`
  lines: 113-118
  symbol: `resolve_local`
  excerpt: |
            checkout = checkout_root(Path(root)) or Path(root)
    
            def resolve_local() -> Any:
                scope = scope_for(checkout, feature=params.feature, task=params.task)
                return resolve(specs, scope, SddProbeRunner(checkout), allow_remote=False, stale=stale)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/operations.py`
  lines: 123-126
  symbol: `fallback`
  excerpt: |
        except (ValueError, OSError) as exc:
            return OperationResult(text=str(exc), is_error=True)
        except Exception as exc:  # noqa: BLE001 — a tool operation reports failures, it never raises
            return OperationResult(text=f"{type(exc).__name__}: {exc}", is_error=True)

## Notes

- Call shapes: `checkout_root(Path(root))` (may return None); `scope_for(checkout, feature=params.feature, task=params.task)`; `SddProbeRunner(checkout)` passed to core `resolve(...)`.
- Same pairing as the engine (FC-109): core owns plane/index/resolver; SDD owns the probe runner and scope.
- Lines 1-83 (payload/text helpers) were not read; the plan intent also mentions the procedure index, which this lane did not open.
