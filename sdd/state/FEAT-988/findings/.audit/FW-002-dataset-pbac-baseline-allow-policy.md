---
id: FW-002
query_id: Q033
type: wiki_query
intent: "Dataset PBAC spec and its default-allow rule."
executed_at: 2026-12-08T01:39:30Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-002 — Dataset PBAC (FEAT-151) is deny-list shaped: a baseline `allow dataset:*` policy plus higher-priority DENY rules

## Summary

The dataset policy set shipped with FEAT-151 (`policies/datasets/sample.yml`, loaded by `setup_pbac()` from the
`policies/datasets/` subdirectory) has three rules: a per-user DENY on one dataset, a per-role DENY on one column,
and a priority-5 `allow` on `dataset:*` for any authenticated group. Access is therefore open unless a DENY names
the dataset. Denied datasets and columns are dropped silently. The actions used are `dataset:read` and
`dataset:column:read`; the handler path (`handlers/dataset_policy.py`, read by the parent) uses `dataset:query`.

## Citations

- wiki: `file:policies/datasets/sample.yml` (Q033 score=32.69), `file:sdd/specs/pbac-datasetmanager-policy.spec.md` (score=40.49), `file:packages/ai-parrot/src/parrot/auth/dataset_guard.py` (score=38.18)

- path: `policies/datasets/sample.yml`
  symbol: `allow-datasets-authenticated`
  excerpt: |
    - name: allow-datasets-authenticated
      effect: allow
      resources:
        - "dataset:*"
      actions:
        - "dataset:read"
        - "dataset:column:read"
      subjects:
        groups:
          - "*"   # wildcard = any authenticated user
      priority: 5
      enforcing: false

- path: `policies/datasets/sample.yml`
  symbol: `deny-financial-data-jleon`
  excerpt: |
    resources:
      - "dataset:financial_data"
    actions:
      - "dataset:read"
    priority: 50
    enforcing: true

- path: `packages/ai-parrot/src/parrot/auth/dataset_guard.py`
  symbol: `DatasetPolicyGuard`
  excerpt: |
    Backwards-compatible opt-in: ``DatasetManager`` instantiated without
    a ``policy_guard`` argument performs no enforcement.  Datasets that
    have no matching YAML policy remain visible to all users.

## Notes

- **Meaning for the data catalog — decision reversed, and one stated fact needs care.** The "dataset without a
  policy is visible" behaviour is produced by the baseline `allow dataset:*` policy (and by the no-guard opt-in),
  not by the evaluator: navigator-auth's own default effect is `deny` (see FW-010). The `DatasetPolicyGuard`
  docstring sentence quoted above does not match an evaluator whose default is deny unless that baseline policy is
  loaded. A catalog with ordered confidentiality (decision 6) needs allow rules per level, and must not rely on a
  `dataset:*` allow.
- **Constraint.** Three dataset action names are in use (`dataset:read`, `dataset:column:read`, `dataset:query`);
  only `dataset:read` is an `ActionType` member in navigator-auth 0.29.0 (FW-010). The catalog should pick one
  action per operation and state it.
- Resource names are flat (`dataset:<name>`, `dataset:<dataset>:<column>`). Decision 3's hierarchical names
  (`dataset:<tenant>/<category>/<name>`) change the name the existing guards pass.
- [cross-lane: type=read, intent=check in auth/pbac.py which policy subdirectories setup_pbac loads and whether a deployment without policies/datasets/ denies every dataset]
