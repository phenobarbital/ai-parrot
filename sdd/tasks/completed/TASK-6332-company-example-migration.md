# TASK-6332: Example — migrate the company agent onto OntologyAgent

**Feature**: FEAT-1007 — OntologyAgent declarativo
**Spec**: `sdd/specs/declarative-ontology-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: XL (8h+)
**Depends-on**: TASK-6329, TASK-6331
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 8 (Goal G5). Expresses the company example with M1–M7 and M10 and deletes what they
replace: the agent becomes a thin `OntologyAgent` subclass (≤110 lines), the operations and their
tool grants move to `company.ontology.yaml`, the seed policies lose their company-only fields, the
unused `CompanyPolicyExecutor` path disappears, and the example keeps only domain code
(configuration, finance datasets, demo identities, toolkit/guard factories from TASK-6331).

This is one switch-over: the YAML, the seed, the agent and the bootstrap change shape together, so
the company tests pass only once all of them are migrated. M8 is **not delegation-eligible** —
each ported test needs judgement (spec §3).

Intended safety corrections to demo parity (spec M8): demo aliases cannot change tenants, inner tool
gates are preserved, resource cleanup finishes before cancellation returns.

---

## Scope

**Ladder**: R2 · M1–M7 and M10 of this spec · est. net −1,850 LOC

- **Agent** `agents/ontology_agent.py`: rewrite as `CompanyOntologyAgent(OntologyAgent)` (spec M8 skeleton).
- **YAML** `agents/ontology_agent/company.ontology.yaml`: add `governance` and the nine `operations`;
  remove `traversal_patterns` (and every `__company_op_*__` trigger) and the `requires_skill` relation.
- **Seed** `agents/ontology_agent/company.seed.json`: bump `revision` to 2; per policy drop `chapter`,
  `skill_names`, `steps`, `dataset_names`, `projects`, add `scope` (`datasets` / `projects`); drop the
  `requires_skill` edges.
- **Models** `agents/ontology_agent_support/models.py`: delete `CompanyArguments`, `CompanySelection`,
  `CompanyPolicy`, `CompanyExecution` (and their helpers/`__all__` entries); keep `CompanyAgentConfig`.
- **Tools** `agents/ontology_agent_support/tools.py`: delete `PolicyGuardedTool`, `OntologyToolBundle`,
  `build_ontology_tools`, `_finance_guard`, `_labor_guard`, `_jira_guard`, `_index_toolkit_tools`;
  keep the TASK-6331 factories and the helpers they use.
- **Bootstrap** `agents/ontology_agent_support/bootstrap.py`: drop the seed models, `_validate_seed`,
  `_validate_step_parameters`, `_validate_policy_authorization`, `_seed_company_graph`; rewrite
  `bootstrap_company_graph` on `GraphSeedLoader`; add `_resolve_demo_principal`.
- **Delete** `agents/ontology_agent_support/policy.py` and
  `packages/ai-parrot/tests/bots/test_ontology_company_policy.py`.
- **Script** `examples/ontology_agent/run_test_script.py` and its doc
  `examples/ontology_agent/TEST_SCRIPT.md`: stop using `CompanySelection` (see Notes).
- **Tests** `packages/ai-parrot/tests/bots/test_ontology_company_agent.py`: port (list below).

**NOT in scope**: the wiki pages (TASK-6333); any core change (if one is needed, stop and record it).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `agents/ontology_agent.py` | MODIFY | thin `OntologyAgent` subclass |
| `agents/ontology_agent/company.ontology.yaml` | MODIFY | governance + operations; no traversal patterns |
| `agents/ontology_agent/company.seed.json` | MODIFY | policy shape, revision 2 |
| `agents/ontology_agent_support/models.py` | MODIFY | delete four models |
| `agents/ontology_agent_support/tools.py` | MODIFY | delete the old builder and guards |
| `agents/ontology_agent_support/bootstrap.py` | MODIFY | loader-based bootstrap; `_resolve_demo_principal` |
| `agents/ontology_agent_support/policy.py` | DELETE | unused executor |
| `examples/ontology_agent/run_test_script.py` | MODIFY | no `CompanySelection` |
| `examples/ontology_agent/TEST_SCRIPT.md` | MODIFY | no `CompanySelection` / `__company_op_` (AC23; not in spec Edit Sites) |
| `packages/ai-parrot/tests/bots/test_ontology_company_agent.py` | MODIFY | port |
| `packages/ai-parrot/tests/bots/test_ontology_company_policy.py` | DELETE | executor-only tests (see Notes) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots.ontology import OntologyAgent                                   # TASK-6328
from parrot.knowledge.ontology.contracts import GraphDocumentStore               # contracts.py:31
from parrot.knowledge.ontology.principal import Principal, PrincipalResolver     # TASK-6320
from parrot.knowledge.ontology.schema import TenantContext                       # schema.py:531
from parrot.knowledge.ontology.seed import GraphSeedLoader, StaleSeedError       # TASK-6326
from parrot.registry import register_agent                                       # agents/ontology_agent.py:26
from ontology_agent_support.models import CompanyAgentConfig                     # agents/ontology_agent.py:42
from ontology_agent_support.tools import company_guard_factories, company_toolkit_factories  # TASK-6331
```

### Existing Signatures to Use
```python
# agents/ontology_agent.py (601 lines today)
class CompanyOntologyAgent(IdentityMixin, IntentRouterMixin, OntologyRAGMixin, BasicAgent):   # :99 — anchor, occurrences 1
    agent_id = "ontology_agent"; enable_identity = True                           # :102-103
    def __init__(self, company_config: CompanyAgentConfig | None = None, **kwargs)  # :105 — env-driven config (:107-113)
_CHAPTER_DESCRIPTIONS (:46) / _OPERATION_DESCRIPTIONS (:52) — move their text into the YAML

# agents/ontology_agent/company.ontology.yaml — `traversal_patterns:` :48 (occurrences 1); relations :43-47
# agents/ontology_agent/company.seed.json — `  "policies": [` :35 (occurrences 1); revision 1;
#   collections chapters/knowledge/policies/sources/skills/employees; relations governed_by/has_knowledge/uses_source/requires_skill
# agents/ontology_agent_support/models.py — `class CompanyArguments(BaseModel):` :76 (occurrences 1);
#   CompanySelection :129, CompanyPolicy :168, CompanyExecution :195, __all__ :211-216
# agents/ontology_agent_support/bootstrap.py — `async def bootstrap_company_graph(` :618 (occurrences 1)
#   keep: _FinanceRow/_FinanceFixture :194/:219, _asset_path :260, _read_text :269, _validate_schema_sql :522,
#         _lock_seed :600, _remove_tenant_database :612, configure_finance_datasets :720
#   delete: _Chapter.._CompanySeed :103-192, _validate_policy_authorization :309, _validate_step_parameters :322,
#           _validate_seed :382, _seed_company_graph :668 (and helpers only they use)
# examples/ontology_agent/run_test_script.py — `from ontology_agent_support.models import CompanyAgentConfig, CompanySelection  # noqa: E402` :39;
#   records selections through agent._select_operation (:315-334) — that method no longer exists on the agent
# packages/ai-parrot/tests/bots/test_ontology_company_agent.py — `import importlib.util` :6 (occurrences 1)

# TASK-6328/6329 OntologyAgent members the subclass uses or overrides:
#   ontology_file, seed_file, seed_graph(store, tenant_ctx), context_extra(), _resolve_principal(projection),
#   _principal_resolver, _ontology_tenant_ctx, _ont_graph_store
```

### Does NOT Exist
- ~~an `invoke()` / `ask()` override in the example~~ — the core mixin owns every public entry point
- ~~core principal aliases~~ — demo identities stay in `_resolve_demo_principal` (example only)
- ~~a drop-tenant method on `GraphDocumentStore`~~ — the example deletes the SQLite file (`_remove_tenant_database`)
- ~~`agent._select_operation`~~ — no selection step exists; the script must observe the envelope instead
- ~~`GraphPolicy.skill_names`~~ — `OperationDef.skill` is the only selector (AC39)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "agents/ontology_agent.py", "action": "MODIFY"},
    {"path": "agents/ontology_agent/company.ontology.yaml", "action": "MODIFY"},
    {"path": "agents/ontology_agent/company.seed.json", "action": "MODIFY"},
    {"path": "agents/ontology_agent_support/models.py", "action": "MODIFY"},
    {"path": "agents/ontology_agent_support/tools.py", "action": "MODIFY"},
    {"path": "agents/ontology_agent_support/bootstrap.py", "action": "MODIFY"},
    {"path": "examples/ontology_agent/run_test_script.py", "action": "MODIFY"},
    {"path": "examples/ontology_agent/TEST_SCRIPT.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_ontology_company_agent.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Grants (identical declarations for shared (toolkit, method) — AC40)
| Operation | group | skill | tools |
|---|---|---|---|
| finance_overview | finance | finance-analysis | — (knowledge only) |
| finance_monthly_summary | finance | finance-analysis | DatasetManager.get_metadata `{allowed_from: {name: datasets}}`; DatasetManager.fetch_dataset `{allowed_from: {name: datasets}, guards: [readonly_sql]}` |
| finance_budget_variance | finance | finance-analysis | same two grants, identical |
| employee_profile | hr | employee-directory | DemoWorkforceToolkit.employee_profile (unguarded today → configure warning) |
| employees_by_department | hr | employee-directory | DemoWorkforceToolkit.employees_by_department (unguarded today) |
| labor_records | labor | labor-management | DemoWorkforceToolkit.labor_records `{principal_argument: employee_id}` |
| jira_search | operations | jira-operations | JiraToolkit.jira_search_issues `{max_rows_argument: max_results, guards: [jql_projects]}` |
| jira_count_by_status | operations | jira-operations | JiraToolkit.jira_count_issues `{guards: [jql_projects]}` |
| jira_search_aggregate | operations | jira-operations | jira_search_issues (identical to above); JiraToolkit.jira_aggregate_data (unguarded today) |

Descriptions come verbatim from `_CHAPTER_DESCRIPTIONS` / `_OPERATION_DESCRIPTIONS`. Governance:
`policy_entity: Policy`, `knowledge_entity: Knowledge`, `group_entity: Chapter`,
`group_title_field: title`, `principal: {entity: Employee, user_field: user_id, display_fields: [name, department]}`.
Keep the three unguarded grants exactly as today's behaviour (each logs one configure warning) and
say so in the Completion Note.

### Demo identity (`_resolve_demo_principal`, AC4)
Only `config.mode == "demo"`, `projection["channel"] == "http"` and a configured alias for
`projection["user_id"]`; check `projection["tenant_id"] == tenant_ctx.tenant_id` first. Resolve the
mapped Employee by key, else by `user_id` (`query_documents(..., limit=2)`), rejecting missing or
ambiguous matches (terminal: raise `ValueError`). Build a demo projection with the employee's
`user_id` and sorted `roles`, the **original** tenant, channel and `login`, then delegate to
`resolver.resolve(demo_projection)`. Log one warning per impersonation (host user → employee).
Anything else → `resolver.resolve(projection)` unchanged.

### Bootstrap
`bootstrap_company_graph(store, ctx, assets_dir, *, recreate_stale=False)` keeps its signature:
validate finance fixture + schema SQL, compute `extra_checksum` = sha256 over the finance fixture,
schema SQL and skill texts, run `GraphSeedLoader(store, ctx).load(assets_dir / "company.seed.json",
extra_checksum=...)`; on `StaleSeedError` with `recreate_stale`, take the seed lock, remove the
SQLite file and load again (current flow :640-665). The agent's `seed_graph` override calls it with
`recreate_stale=self._company_config.mode == "demo"`. Connected-mode databases seeded by revision 1
must be recreated by the operator (state key changes from `company-seed` to `seed`) — write it in
`TEST_SCRIPT.md`.

### Deleted policy test file
`test_ontology_company_policy.py` is not executor-only (spec §3 M8 says it is): `test_finance_modes`
(:255) covers `configure_finance_datasets`, which stays — port it to the company agent tests. Seed
atomicity (`test_seed_atomic_visibility`, :132) is covered by `test_graph_seed.py` (TASK-6326). The
executor denials are covered by TASK-6323 guard tests and TASK-6331 `test_company_named_guards`.

### Test port (test_ontology_company_agent.py)
Keep and adapt: identity files/hot reload (:136, :181), lifecycle (:214), plane by role (:240, keys
`group`/`authorized_groups`), ask/stream tools (:295), guardrails (:372, declarative guards), demo
principal (:476 → `test_demo_alias_requires_demo_http_and_same_tenant` +
`test_demo_alias_missing_or_ambiguous_is_terminal`, spec §4), revision change (:577), terminal
errors (:607), concurrent turns (:627), Jira seed scope (:697, `scope.projects`). Delete
`test_selection_maps_literal_null_words_to_none` (:678). Add the ported `test_finance_modes` and the
M8 half of `test_agent_identity_prompt_stack_and_reload` (tools + capabilities layers kept, no
`knowledge_scope` — :153-156).

---

## Implementation Blueprint

### Steps (in order)
1. YAML: add governance/operations, remove traversal patterns and `requires_skill` — *why*: AC24.
2. Seed: reshape the nine policies, drop `requires_skill` edges, revision 2 — *why*: GraphPolicy rejects extras (AC39).
3. Bootstrap: loader-based `bootstrap_company_graph`, `_resolve_demo_principal`; delete seed models — *why*: AC27-AC30 via core.
4. Agent rewrite (block below) — *why*: AC23, AC25.
5. Tools/models deletions; delete `policy.py` and the policy test file — *why*: AC23.
6. Port the tests; update the script and `TEST_SCRIPT.md` — *why*: AC22, AC23.
7. `git grep -n -e '__company_op_' -e CompanyPolicyExecutor -e CompanySelection -- . ':!sdd'` must only show `wiki/` (fixed by TASK-6333).
8. Run `examples/ontology_agent/run_test_script.py` against a live model if credentials exist; record the result in the Completion Note (spec §7 "Live quality").

### `agents/ontology_agent.py` (MODIFY — full rewrite, ≤110 lines)
```python
"""Company ontology example: governed tools declared in company.ontology.yaml (FEAT-1007)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from parrot.bots.ontology import OntologyAgent
from parrot.knowledge.ontology.contracts import GraphDocumentStore
from parrot.knowledge.ontology.principal import Principal
from parrot.knowledge.ontology.schema import TenantContext
from parrot.registry import register_agent

# agents/ is on sys.path when the example is loaded (as today: agents/ontology_agent.py:41-43)
from ontology_agent_support.bootstrap import _resolve_demo_principal, bootstrap_company_graph
from ontology_agent_support.models import CompanyAgentConfig
from ontology_agent_support.tools import company_guard_factories, company_toolkit_factories

_ASSETS_DIR = Path(__file__).resolve().parent / "ontology_agent"


@register_agent(name="ontology-agent")
class CompanyOntologyAgent(OntologyAgent):
    """Company example: identity in identity/*.md, operations in company.ontology.yaml."""

    agent_id: str = "ontology_agent"
    enable_identity: bool = True
    ontology_file: str = "company.ontology.yaml"
    seed_file: str | None = "company.seed.json"

    def __init__(self, company_config: CompanyAgentConfig | None = None, **kwargs: Any) -> None:
        config = company_config or CompanyAgentConfig(
            graph_root=Path(os.environ.get("COMPANY_ONTOLOGY_ROOT", "artifacts/ontology-agent")),
            tenant_id=os.environ.get("COMPANY_ONTOLOGY_TENANT", "demo-company"),
            mode=os.environ.get("COMPANY_AGENT_MODE", "demo"),
            llm=os.environ.get("COMPANY_AGENT_LLM", "google:gemini-4-hydrogen"),
            demo_principals=os.environ.get("COMPANY_DEMO_PRINCIPALS"),
        )
        kwargs.setdefault("llm", config.llm)
        kwargs.setdefault("name", "Company Ontology Agent")
        super().__init__(
            tenant_id=config.tenant_id,
            graph_options={"root": config.graph_root},
            toolkit_factories=company_toolkit_factories(config, _ASSETS_DIR),
            guard_factories=company_guard_factories(),
            **kwargs,
        )
        self._company_config = config

    async def seed_graph(self, store: GraphDocumentStore, tenant_ctx: TenantContext) -> None:
        """Seed through the loader; a stale demo database is recreated."""
        await bootstrap_company_graph(store, tenant_ctx, self.assets_dir, recreate_stale=self._company_config.mode == "demo")

    def context_extra(self) -> dict[str, Any]:
        return {"mode": self._company_config.mode}

    async def _resolve_principal(self, projection: Mapping[str, Any]) -> Principal | None:
        """Demo HTTP aliases only in demo mode; otherwise the core resolver."""
        if self._principal_resolver is None or self._ontology_tenant_ctx is None:
            return None
        return await _resolve_demo_principal(
            self._company_config, self._principal_resolver, self._ont_graph_store, self._ontology_tenant_ctx, projection
        )
```
**Why**: everything company-specific is either a declaration (YAML) or a factory (TASK-6331); the
class only wires configuration. Check the line count with `wc -l` (AC23 ≤110).

### `agents/ontology_agent_support/bootstrap.py` (MODIFY) — new helper
```python
# AFTER — insert below `def _remove_tenant_database(path: Path) -> None:` and its body (verified: bootstrap.py:612-615)
async def _resolve_demo_principal(
    config: CompanyAgentConfig,
    resolver: PrincipalResolver,
    documents: GraphDocumentStore,
    tenant_ctx: TenantContext,
    projection: Mapping[str, Any],
) -> Principal | None:
    """Explicitly enabled demo impersonation for HTTP callers; never changes tenants."""
    # FILL IN — Implementation Notes (Demo identity); AC4
    raise NotImplementedError
```

### Remaining files
- YAML / seed: data edits per the Grants table — `# FILL IN` by hand; validate by running the company tests (the loader rejects any mismatch).
- `bootstrap_company_graph`: `# FILL IN` per Implementation Notes (Bootstrap).
- `run_test_script.py`: `# FILL IN` replace the `_select_operation` recorder with one that wraps `agent.ontology_process` and records `envelope.state`, `metadata["operations"]` and `metadata["authorized_tools"]`; compare the case's expected operation against `operations`.
- `TEST_SCRIPT.md`: `# FILL IN` describe the new flow (route → governed context → guarded tools) without the obsolete names; add the connected-mode database note.

### FILL IN checklist
- [ ] YAML governance + operations (Grants table); AC24, AC25
- [ ] seed reshape, revision 2; AC39
- [ ] `bootstrap_company_graph` on the loader; `_resolve_demo_principal`; AC4
- [ ] agent rewrite ≤110 lines; AC23
- [ ] deletions (models, tools, policy.py, policy test file)
- [ ] test port + ported `test_finance_modes` + two demo-alias tests; AC22
- [ ] script + TEST_SCRIPT.md; AC23

---

## Acceptance Criteria

- [ ] AC4 (example half): only demo mode + HTTP channel + a configured alias may assume an employee, after the original tenant matches, with a warning and original-login attribution.
- [ ] AC22: applicable company behaviours are ported; obsolete selector assertions replaced by guard/validation coverage; the demo tenant restriction is tested.
- [ ] AC23: `agents/ontology_agent.py` ≤110 lines; `policy.py` gone; `__company_op_`, `CompanyPolicyExecutor`, `CompanySelection` appear nowhere outside `sdd/` and `wiki/` (wiki fixed by TASK-6333).
- [ ] AC24: which tools each operation grants appears only in `company.ontology.yaml`.
- [ ] AC25: no role, goal, capabilities, group or operation description in Python.
- [ ] `ruff check` clean on every touched Python file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_ontology_company_agent.py -q`

---

## Test Specification

Spec §4: `test_demo_alias_requires_demo_http_and_same_tenant`, `test_demo_alias_missing_or_ambiguous_is_terminal`,
the M8 half of `test_agent_identity_prompt_stack_and_reload`, and the ported company tests.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug declarative-ontology-agent --feature-id FEAT-1007`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/declarative-ontology-agent.json`
4. **Verify the Codebase Contract** before writing any code; update it first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:`; never change a fixed signature or path
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src`
8. **Commit the code** — stage only the files this task lists (`git rm` the two deleted files)
9. **Close the task** with `parrot sdd task close TASK-6332 declarative-ontology-agent verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6332
- Feature: declarative-ontology-agent
- Implementation SHA: cd3af170a18dda79c7c452cbb4c201fa982f9030
- Closed at (UTC): 2026-12-11T01:11:45+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: agy · Backend: google_coding · Model: gemini-4-neon-high · Attempts: 1 · Duration: 677s · Tokens: 318657 in / 64510 out |
