# TASK-6621: Documentation — wiki/tools/semantic-layer.md and wiki/tools/data-catalog.md

**Feature**: FEAT-1049 - Semantic data access integration
**Spec**: `sdd/specs/semantic-data-access-integration.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6603, TASK-6604, TASK-6605, TASK-6606, TASK-6607, TASK-6608, TASK-6609, TASK-6610, TASK-6611, TASK-6612, TASK-6613, TASK-6614, TASK-6615, TASK-6616, TASK-6617, TASK-6618, TASK-6619, TASK-6620
**Assigned-to**: unassigned

## Context

Operators must publish resources and configure agents without granting unintended data access. Extend existing tests and both wiki pages. Keep the public test nodes below stable for the required E2E plan.

## Scope

**Ladder**: M6 Verification and docs | R7 | DuckDB fixture test, verified: `packages/ai-parrot-semantic/tests/test_e2e_dataset_source.py:83`. Gap N6, search `test_semantic_catalog_access` | Goal 5, AC6–7 | Integrated regressions and two page updates | 0

Follow the page template. Reuse the two configuration fragments from §2 and distinguish trusted publication from the agent-facing alias. Show a denied dependency and the existing curated slug workflow without credentials. Verify the guide against both deterministic scenarios.

**NOT in scope**: Code changes, new pages or alternative publication paths. Module estimates apply across its packets.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/tools/data-catalog.md` | MODIFY | Follow the technical wiki template and preserve existing content. Document physical grants, exact table mapping, tenant scope, slug separation, reader-first deployment, removal and rollback on the catalog page. |
| `wiki/tools/semantic-layer.md` | MODIFY | On the semantic page show the approved agent example, host setup, visible discovery fields, replacement defaults, SQL shape limits, audit behavior and safe error codes. Use the deterministic tests as examples and cross-link the pages. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Markdown only. Use defining-module reference links from the techwiki template.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:4646` — DatasetManager.fetch_dataset — `async def fetch_dataset( self, name: str, sql: Optional[str] = None, conditions: Optional[Dict[str, Any]] = None, force_refresh: bool = False, ) -> Dict[str, Any]:`
- `packages/ai-parrot/src/parrot/datacatalog/catalog.py:450` — DataCatalog.resolve — `async def resolve(self, caller: CallerScope) -> CatalogView:`

### Does NOT Exist

N6 | `rg -n 'test_semantic_catalog_access' packages -g '*.py'` and `rg -n 'test_semantic_catalog_revocation' packages -g '*.py'` | Combined deterministic scenarios (baseline before dependency changes). Verify prerequisite outputs before using new names.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/tools/data-catalog.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/tools/semantic-layer.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.fetch_dataset",
    "sym:packages/ai-parrot/src/parrot/datacatalog/catalog.py#DataCatalog.resolve"
  ]
}
```

## Implementation Notes

**Parallelism**: Consumes validated requirement and publication types from TASK-6603 (config.py). Consumes fresh resolution branch from TASK-6604 (catalog.py). Consumes resolve_semantic_binding from TASK-6605 (catalog.py). Consumes publication-free datasources from TASK-6606 (catalog.py). Consumes host setter and requirement state from TASK-6607 (tool.py). Consumes file and inline intake from TASK-6608 (tools.py). Consumes SemanticBinding and publication validator from TASK-6609 (dataset_source.py). Consumes checked run_with_columns from TASK-6610 (execution.py). Consumes bound _run_governed from TASK-6611 (toolkit.py). Consumes private alias binding and discovery from TASK-6612 (tool.py). Consumes frame validation and invalidation helpers from TASK-6613 (tool.py). Consumes generation-aware _finish_fetch from TASK-6614 (tool.py). Consumes guarded fetch_dataset from TASK-6615 (tool.py). Consumes server session reconciliation from TASK-6616 (user_objects.py). Consumes direct mirror scope from TASK-6617 (data.py). Consumes worker reset behavior from TASK-6618 (pythonpandas.py). Consumes core compatibility examples from TASK-6619 (test_dataset_manager_catalog.py). Consumes deterministic access and revocation nodes from TASK-6620 (test_e2e_dataset_source.py).

### Key Constraints

Follow §3 M6 and AC7. Preserve caller isolation and avoid exposing credentials or hidden identifiers. Use sdd/templates/techwiki-page.md. Preserve existing links and unrelated examples.

## Implementation Blueprint

### Steps (in order)

1. Follow the technical wiki template and preserve existing content. Document physical grants, exact table mapping, tenant scope, slug separation, reader-first deployment, removal and rollback on the catalog page.
2. On the semantic page show the approved agent example, host setup, visible discovery fields, replacement defaults, SQL shape limits, audit behavior and safe error codes. Use the deterministic tests as examples and cross-link the pages.
3. Run the spec-scoped techwiki check. Verify every example uses implemented names, no secrets and no undeclared automatic discovery.

### `wiki/tools/data-catalog.md` (MODIFY)

```markdown
# occurrences: 1 (verified: grep -Fc '# Data Catalog' wiki/tools/data-catalog.md)
# Attachment context: `# Data Catalog` (verified: wiki/tools/data-catalog.md:6)
# Update existing headings in place.
## Configuration & Parameters
## Usage Examples
## Deployment and rollback
# FILL IN: Follow the technical wiki template and preserve existing content. Document physical grants, exact table mapping, tenant scope, slug separation, reader-first deployment, removal and rollback on the catalog page. [AC7]
```

**Why**: The deployment order matters because older readers can reject a new publication kind.

### `wiki/tools/semantic-layer.md` (MODIFY)

```markdown
# occurrences: 1 (verified: grep -Fc '# Governed semantic layer' wiki/tools/semantic-layer.md)
# Attachment context: `# Governed semantic layer` (verified: wiki/tools/semantic-layer.md:1)
# Update existing headings in place.
## Configuration & Parameters
## Usage Examples
## Discovery and revocation
# FILL IN: On the semantic page show the approved agent example, host setup, visible discovery fields, replacement defaults, SQL shape limits, audit behavior and safe error codes. Use the deterministic tests as examples and cross-link the pages. [AC7]
```

**Why**: The deployment order matters because older readers can reject a new publication kind.

### FILL IN checklist

- [ ] Complete the marked edits without widening file or API scope.
- [ ] The deployment order matters because older readers can reject a new publication kind.
- [ ] Verify the failure case and remove all planning markers.

## Acceptance Criteria

**Feature trace**: AC7. Both deterministic scenarios pass, the validation contract is green and both wiki pages document publication, denial and rollback.

- [ ] The deployment order matters because older readers can reject a new publication kind.
- [ ] Run the spec-scoped techwiki check. Verify every example uses implemented names, no secrets and no undeclared automatic discovery.
- [ ] Validation passes and declared file boundaries are respected.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/semantic-data-access-integration.spec.md --root .`

## Test Specification

Operators must publish resources and configure agents without granting unintended data access. Verify each page links to the other and renders its example.

## Agent Instructions

Use the feature worktree. Check dependencies in `sdd/tasks/index/semantic-data-access-integration.json`, confirm anchors before editing, complete every blueprint gap and run the validation command. Record completion evidence through the SDD task finalizer.

## Completion Note


- Task: TASK-6621
- Feature: semantic-data-access-integration
- Implementation SHA: 607da42866f828aec600656dd1aca6b72052ccd5
- Closed at (UTC): 2026-12-19T09:32:06+00:00
- Fix commits: 607da42866f828aec600656dd1aca6b72052ccd5

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:a17b798bc9f9533dd3a66343 |
| review | Docs corrected against spec and code; techwiki check ok. The older curl example on the data-catalog page still sends string confidentiality values (pre-existing, left as is). |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 162.21s · Tokens: 1016879 in / 7273 out |
