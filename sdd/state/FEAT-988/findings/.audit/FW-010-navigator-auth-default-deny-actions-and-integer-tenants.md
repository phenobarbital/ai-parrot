---
id: FW-010
query_id: Q042, Q043
type: wiki_query
intent: "navigator-auth: evaluator default effect when no policy matches; policy sources (YAML/DB). ResourceType DATASOURCE / SLUG semantics and tenant (org_id/client_id) scoping."
executed_at: 2026-12-08T01:39:30Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-010 — navigator-auth 0.29.0: the default effect is `deny`; policies load from YAML or DB storage; its tenant is an integer `(org_id, client_id)` pair, not a program slug

## Summary

Confirmed against the installed package. `PolicyEvaluator` takes its default from `ABAC_DEFAULT_EFFECT`
(fallback `"deny"`) and passes it to the Rust engine on every evaluation; a YAML file may set its own
`defaults.effect`, also `deny` when absent. `PDP` raises HTTP 428 "No Matching Policies were found" when nothing
matched. Policies load through `PolicyLoader` (file or directory) and through storages `yaml_storage`, `db` and
`pg`; the PDP skips its startup storage load when the evaluator was already populated externally (as
`setup_pbac` does). Per-tenant scoping (FEAT-092) is an integer pair `org_id` / `client_id` on each policy and in
the cache key, resolved kwarg → trusted headers → `userinfo` → `1` (global). The Rust engine matches the string
`"<resource_type>:<resource_name>"`.

## Citations

- wiki: `navigator-auth::file:sdd/state/FEAT-109/findings/.audit/FC-004-pdp-authorize-evaluator-only-no-match-428.md` (Q042 score=0.93), `navigator-auth::file:navigator_auth/abac/storages/yaml_storage.py` (score=0.47), `navigator-auth::file:tests/test_resource_types.py` (Q043 score=1.00), `navigator-auth::file:sdd/tasks/completed/TASK-019-evalcontext-pdp-tenant-resolution.md` (score=0.07), `navigator-auth::file:sdd/specs/per-tenant-policy-scoping.spec.md` (score=0.05)

- path: `navigator_auth/conf.py`
  lines: 710
  symbol: `ABAC_DEFAULT_EFFECT`
  excerpt: |
    ABAC_DEFAULT_EFFECT = config.get("ABAC_DEFAULT_EFFECT", fallback="deny")

- path: `navigator_auth/abac/policies/evaluator.py`
  lines: 229
  symbol: `PolicyEvaluator.__init__`
  excerpt: |
    self._default_effect = _coerce_default_effect(ABAC_DEFAULT_EFFECT)

- path: `navigator_auth/abac/policies/evaluator.py`
  lines: 150
  symbol: `PolicyLoader.load_from_dict`
  excerpt: |
    default_effect = data.get('defaults', {}).get('effect', 'deny')

- path: `navigator_auth/abac/policies/evaluator.py`
  lines: 476-490
  symbol: `PolicyEvaluator.check_access`
  excerpt: |
    user_ctx["org_id"] = org_id
    user_ctx["client_id"] = client_id
    result_dict = evaluate_single(
        self._policies_json,
        f"{resource_type.value if hasattr(resource_type, 'value') else resource_type}:{resource_name}",
        action, user_ctx, env_dict,
        owner_reports_to=owner_reports_to,
        default_effect=_coerce_default_effect(self._default_effect),

- path: `navigator_auth/abac/pdp.py`
  lines: 110-121
  symbol: `PDP._load_policies`
  excerpt: |
    if self._evaluator._index.all():
        self.logger.info("Evaluator already has %d policies loaded externally; "
                         "skipping on-startup storage load to prevent duplicates.",
    (from the navigator-auth FEAT-109 finding; not re-read here)

- path: `navigator_auth/abac/policies/resources.py`
  symbol: `ActionType`
  excerpt: |
    installed values: agent:chat, agent:configure, agent:query, card:edit, card:view, dataset:delete,
    dataset:read, dataset:write, datasource:list, datasource:use, driver:list, driver:use, kb:admin, kb:query,
    kb:write, raw_query:execute, slug:execute, slug:list, tool:configure, tool:execute, tool:list,
    vector:delete, vector:insert, vector:search, widget:edit, widget:view

## Notes

- Verified with the installed package in the shared venv (version 0.29.0, as the parent printed):
  `navigator_auth.conf.ABAC_DEFAULT_EFFECT == 'deny'` in this checkout's settings; storages module list is
  `abstract, db, pg, yaml_storage`. `pdp.py` line numbers come from the navigator-auth FEAT-109 finding.
- **Meaning for the data catalog.**
  - **Default-deny is native.** Decisions 1 and 6 do not need a new deny mechanism in PBAC: with no matching
    policy the evaluator denies. What made datasets visible by default is a baseline allow policy and the no-guard
    path (FW-002). Each confidentiality level needs an explicit allow rule for the groups that hold that clearance.
  - **Constraint — action names.** ai-parrot's guards use `driver:connect`, `table:read`, `source:read`,
    `dataset:query` and `dataset:column:read`, and resource types `"driver"`, `"table"`, `"source"` passed as plain
    strings. None of those actions is an `ActionType` member, and `table` / `source` are not `ResourceType` members
    (members: TOOL, KB, VECTOR, AGENT, MCP, URI, DATASET, WIDGET, CARD, SLUG, DATASOURCE, DRIVER, RAW_QUERY). They
    work because policies carry free-form action strings and the engine matches a `type:name` string. The catalog
    should either reuse the names already in use or adopt the enum members (`datasource:use`, `datasource:list`,
    `raw_query:execute`) — and say which; `DATASOURCE` / `datasource:list` is the closest existing vocabulary for
    "may see this catalog entry".
  - **Constraint — tenant mismatch.** navigator-auth scopes policies by integer `org_id` / `client_id`; owner
    decision 4 defines the tenant as Navigator's `program_slug` (a string). A policy cannot say "tenant = epson" by
    tenant attribute. Tenant has to travel in the resource name (`<type>:epson/finance/<name>`) or be filtered by
    the catalog before PBAC, which is what decision 3 already prescribes. Do not plan on `org_id` scoping for
    program tenants without a mapping.
  - **Resource name composition.** `DatasetPolicyGuard` passes `resource_name="dataset:<name>"` with
    `ResourceType.DATASET`; the engine receives `"<type>:<name>"`. Whether that yields `dataset:dataset:<name>` or
    the prefix is normalised was not determined here.
  - **Policy storage.** A DB/PG policy storage exists in navigator-auth, but `setup_pbac` pre-populates the
    evaluator from YAML, which makes the PDP skip its storage load. Clearance rules edited at runtime through an
    admin UI would not reach the evaluator on that path; keep clearance → group mapping in YAML policies, or in
    catalog columns, for the first delivery.
- [cross-lane: type=read, intent=in ai-parrot auth/pbac.py confirm how setup_pbac loads policies (YAML directory only?) and how DatasetPolicyGuard's "dataset:<name>" resource_name combines with ResourceType.DATASET in the engine's "<type>:<name>" string]
