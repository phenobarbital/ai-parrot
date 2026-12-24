# TASK-6756: Define destination-bound editor and source reader rules

**Feature**: FEAT-1082 - Agent-scoped QuerySource catalog associations
**Spec**: `sdd/specs/agenttalk-catalog-query-slugs.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Separate the agent-write, source-read and destination-specific source-attach rules using the existing navigator-auth policy format.

## Scope

**Ladder**: M1: HTTP and source admission · R7 · `SlugCatalog.get`, verified: `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:207`. Does NOT Exist: destination-bound attach action (query: `rg -n 'source:catalog:attach' packages policies`). · AC1–4 · Strict request models, view, scoped policy rules and shared authorization check · ~185

The policy file declares the action vocabulary used by the endpoint and reader tests.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `policies/agent_catalog.yaml` | CREATE | version: "1.0" |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use the existing module imports. No new import is required by this blueprint.

### Existing Signatures to Use

- `policies/agents.yaml:23` — `policies:`
- `examples/agents/a2ui/linked_e2e/policies/source-epson.yaml:11` — `resources: ["source:query_slug:public:epson_*"]`

### Does NOT Exist

destination-bound source:catalog:attach rule is absent on the verified base (3488383616).

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "policies/agent_catalog.yaml",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Blueprint

### Steps (in order)

1. Use version 1.0, policies, resources, actions, subjects and priorities as in the repository policy YAML. Restrict each allow to one enumerated source/destination and a dedicated editor group. Make the read permission separately assignable.
2. For the example public source bind agent:catalog:write to agent:verizon_analyst, source:read to source:query_slug:public:verizon_visits_analysis_html, and source:catalog:attach to the same resource suffixed :to:verizon:verizon_analyst. Keep deployment activation conditional on verified identities; do not extend wildcard policies or existing chat roles.
3. Check the actual policy loader with positive and negative group, origin, tenant and agent fixtures in the feature integration suite.

### `policies/agent_catalog.yaml` (CREATE)

Create the file at the declared path.

```text
version: "1.0"
policies:
  - name: verizon_agent_catalog_write
    effect: allow
    resources: ["agent:verizon_analyst"]
    actions: ["agent:catalog:write"]
    subjects:
      groups: [verizon_catalog_editors]
  - name: verizon_agent_catalog_read
    effect: allow
    resources: ["source:query_slug:public:verizon_visits_analysis_html"]
    actions: ["source:read"]
    subjects:
      groups: [verizon_catalog_readers, verizon_catalog_editors]
  - name: verizon_agent_catalog_attach
    effect: allow
    resources: ["source:query_slug:public:verizon_visits_analysis_html:to:verizon:verizon_analyst"]
    actions: ["source:catalog:attach"]
    subjects:
      groups: [verizon_catalog_editors]
```

### FILL IN checklist

- [ ] Complete the file blocks and verify the specified boundary cases.
- [ ] Run the task validation and record its outcome.

## Acceptance Criteria

- [ ] The loader accepts the policy file.
- [ ] Only the scoped editor matches both write decisions.
- [ ] A reader can match source:read independently.
- [ ] Neighboring agent, tenant, origin and group combinations receive no attach allow.

## Validation Commands

- `pytest packages/ai-parrot-server/tests/handlers/test_datacatalog_handler.py::test_datacatalog_handler_read_uses_view`

## Test Specification

Separate the agent-write, source-read and destination-specific source-attach rules using the existing navigator-auth policy format. Verify the behavior at the entry points and boundaries named above.

## Completion Note


- Task: TASK-6756
- Feature: agenttalk-catalog-query-slugs
- Implementation SHA: 2e96bc2aa9a1ede0f4976abb3f8837b241725ca4
- Closed at (UTC): 2026-12-23T00:55:33+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 119s · Tokens: n/a |
