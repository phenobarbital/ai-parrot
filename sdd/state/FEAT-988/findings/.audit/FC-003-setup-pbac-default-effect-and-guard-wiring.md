---
id: FC-003
query_id: Q004
type: read
intent: "setup_pbac wiring of DatasetPolicyGuard / DataPlanePolicyGuard, policy directories and default effect."
executed_at: 2026-12-08T00:45:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_id: FC-003
---

# FC-003 — `setup_pbac` loads YAML policies from a directory and sets the evaluator default to DENY; the data-plane guard is built by `setup_dataplane_guard`

## Summary

`setup_pbac(app, policy_dir="policies", default_effect=None)` loads `*.yaml` policies from a directory (plus
`policies/datasets/`), and when `default_effect` is not given it sets `PolicyEffect.DENY` on the evaluator through
the private `_default_effect` attribute (guarded by `hasattr`). `setup_dataplane_guard` calls `setup_pbac` again
and registers `DataPlanePolicyGuard(evaluator, RlsRegistry())` as `app["dataplane_guard"]`. Policies are files on
disk: there is no database-backed policy source in this module.

## Citations

- path: `packages/ai-parrot/src/parrot/auth/pbac.py`
  lines: 69-73
  symbol: `setup_pbac`
  excerpt: |
    def setup_pbac(
        app,
        policy_dir: str = "policies",
        ...
        default_effect: Optional[object] = None,

- path: `packages/ai-parrot/src/parrot/auth/pbac.py`
  lines: 155-175
  symbol: `setup_pbac`
  excerpt: |
    if default_effect is None:
        default_effect = PolicyEffect.DENY
    ...
    if hasattr(evaluator, "_default_effect"):
        evaluator._default_effect = default_effect  # noqa: SLF001

- path: `packages/ai-parrot/src/parrot/auth/pbac.py`
  lines: 219-223
  symbol: `setup_pbac`
  excerpt: |
    # Load per-dataset YAML policies from policies/datasets/ subdirectory (if present)
    datasets_subdir = policy_path / "datasets"
    if datasets_subdir.exists() and datasets_subdir.is_dir():
        ...
            dataset_policies = PolicyLoader.load_from_directory(datasets_subdir)

- path: `packages/ai-parrot/src/parrot/auth/pbac.py`
  lines: 301-355
  symbol: `setup_dataplane_guard`
  excerpt: |
    _pdp, evaluator, _guardian = setup_pbac(app, policy_dir=policy_dir, cache_ttl=cache_ttl)
    ...
    guard = DataPlanePolicyGuard(evaluator=evaluator, rls_registry=RlsRegistry())

## Notes

- Data-catalog meaning: **constraint**. Clearance-by-level policies (decision 6) would be YAML files loaded at
  startup; adding a catalog entry through REST cannot add a policy, so per-entry policies are not a workable
  authoring model. The level rule must be a small fixed policy set (one resource name per level) or structural.
- Apparent contradiction to resolve: the `DatasetPolicyGuard` docstring says "Datasets that have no matching
  YAML policy remain visible to all users", while `setup_pbac` sets the evaluator default to DENY. Which one
  holds depends on how `filter_resources` treats resources no policy covers.
  [cross-lane: type=wiki_query, intent=navigator-auth PolicyEvaluator.filter_resources behaviour for a resource no policy covers, and whether _default_effect applies there]
- `_fail_open_or_closed` (line 42) decides what happens when the policy directory is missing; not read.
