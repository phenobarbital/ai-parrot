---
kind: brief
slug: agent-catalog-trusted-internal-site
key: "41f54fd68299"
base_branch: dev
source:
  type: ledger
  ref: "issue:41f54fd68299"
  url: null
jira_issue_key: null
ledger_issue: "issue:41f54fd68299"
ledger_issues: ["issue:41f54fd68299"]
claim_actor: "agent:sdd-brief:d4a13ed7"
created: "2027-01-01T01:45:00+00:00"
---

# Brief: Remove the sixth TRUSTED_INTERNAL site from the agent catalog handler

<!-- FEAT-698. One brief = one fix. Task files live in sdd/briefs/<slug>/tasks/. -->

## Problem

The ledger holds a critical bug found while reviewing FEAT-1082 (`issue:41f54fd68299`, fix group
`fixgroup:339a41255e9a`):

> handlers/agent_catalog.py _load_source constructs SlugCatalog with data_catalog=TRUSTED_INTERNAL.
> packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py::test_trusted_internal_exemption_sites_and_no_config_deserialization
> allows five sites and now finds a sixth, so it fails. Either load definitions without the sentinel or add the
> site to the allowlist as a reviewed security decision. Blocks merge (red test).

The code exists only on the unmerged FEAT-1082 branch (`feat-FEAT-1082-agenttalk-catalog-query-slugs`, PR #2484).
On `dev` the handler has no `_load_source`, so the test is green there and red on the PR.

## Root cause

`_load_source` passes the catalog-bypass sentinel to a call that never consults it.
`packages/ai-parrot-server/src/parrot/handlers/agent_catalog.py:172` builds
`SlugCatalog(_qs.default_dsn(), TenantGuard(None), data_catalog=TRUSTED_INTERNAL)` and then calls only
`source_catalog.get(...)`. `SlugCatalog.get`
(`packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py:207`) is a plain definition read: it does not
look at `_trusted_internal` or `_data_catalog`. Only `get_allowed`, `list` and `forced_tenant_conditions` do. The
sentinel is therefore dead weight here, and the AST scan at
`packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py:1514` counts the handler as a sixth exemption site.

All anchors were verified at the FEAT-1082 tip `6d5e86f2b1`.

## Research findings

- `SlugCatalog.__init__` (`catalog.py:178`) defaults `data_catalog` to `None`, and
  `DataCatalog.from_config(None)` returns `None` (`packages/ai-parrot/src/parrot/datacatalog/catalog.py:350`).
  Constructing the catalog without the argument needs no database and no grant.
- `_load_source` has two callers: `agent_catalog.py:314` (admission of a `PATCH` batch) and
  `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:781` (association check). Both authorize the
  source separately through `source_allowed(...)`; neither relies on the sentinel for authorization.
- Existing tests replace `_load_source` as a whole
  (`packages/ai-parrot-server/tests/handlers/test_agent_catalog_query_slugs.py:244` and `:530`), so nothing pins
  how it builds the catalog.
- The gate test's allowlist names five production files; it must stay at five.
- Where this lands: the brief branch `fix-41f54fd68299-agent-catalog-trusted-internal-site` was provisioned from
  `dev` and then re-pointed to the FEAT-1082 tip. The fix PR targets
  `feat-FEAT-1082-agenttalk-catalog-query-slugs`, not `dev`: a PR against `dev` would carry all 53 FEAT-1082
  commits. The FEAT-1082 branch is 1260 commits behind `dev`; bringing it up to date is outside this brief.

## Decisions

- The fix lands on the PR #2484 branch so that PR goes green before it merges (owner, 2027-01-01).
- Remove the sentinel; do not add the handler to the allowlist (owner, 2027-01-01). If a sentinel-free read turns
  out not to work, stop and report it. Do not widen the allowlist as a fallback.

## Fix plan

- HOTFIX-41f54fd68299-1 — Load agent catalog source definitions without `TRUSTED_INTERNAL`.

## Validation commands

Run from the worktree with `PYTHONPATH` listing the worktree's `packages/ai-parrot/src`,
`packages/ai-parrot-server/src` and `packages/ai-parrot-tools/src`.

- `pytest packages/ai-parrot/tests/datacatalog/test_sql_toolkit_gate.py -q`
- `pytest packages/ai-parrot-server/tests/handlers/test_agent_catalog_query_slugs.py -q`
