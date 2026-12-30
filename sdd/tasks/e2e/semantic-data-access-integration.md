---
schema_version: 1
feature_id: FEAT-1049
spec_path: sdd/specs/semantic-data-access-integration.spec.md
policy: required
targets: {}
scenarios:
  - id: semantic-catalog-access
    tier: deterministic
    target_ids: []
    required: true
    node_ids:
      - packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py::test_semantic_catalog_access
    timeout_s: 120
    prerequisites: []
    assertions:
      - Only the authorized subset is returned, with masking, audit ID and truncation.
      - A denied join or shared-table aggregate makes zero driver calls.
  - id: semantic-catalog-revocation
    tier: deterministic
    target_ids: []
    required: true
    node_ids:
      - packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py::test_semantic_catalog_revocation
    timeout_s: 120
    prerequisites: []
    assertions:
      - After revocation during refresh, neither worker variable yields output.
      - The second subject keeps unchanged access.
run_timeout_s: 600
---

# FEAT-1049 semantic data access: deterministic E2E plan

Temporary DuckDB files and in-memory catalog rows. No live credentials, LLM or network.
