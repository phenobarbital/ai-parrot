# TASK-6217: Documentation — wiki/server/handlers-and-manager.md

**Feature**: FEAT-989 - RequestScope.tenants — additive tenant set for multi-program callers
**Spec**: `sdd/specs/request-scope-tenants.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6216
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: Depends on TASK-6216 because the page documents RequestScope.tenants and scope_grants_read created in packages/ai-parrot-server/src/parrot/handlers/scope.py. Owns only the existing wiki page and needs no exclusive resource.

## Context

Implement spec M2 and its required documentation policy: explain opt-in multi-tenant reads while retaining
the existing single write target. This is the one documentation task for the feature and follows its sole
symbol-producing task, TASK-6216.

**Owner clarification (2026-12-08)**: the user approved excluding empty strings from `tenants`; the
containment invariant applies only to non-empty string tenants. Preserve `tenant` itself unchanged.
This clarification supersedes the unqualified invariant in spec AC 2 and its repeated prose.

## Scope

**Ladder**: R6 · reuses `wiki/server/handlers-and-manager.md:42` already lists `parrot.handlers.scope` · est. 0 LOC

- Update the existing scope API entry and add the decided paragraph below the tenant/session list.
- Document normalization, host-resolver compatibility, membership-first read permissions, the limited
  administration bypass, unchanged write routing, and the relationship to the planned FEAT-442 context.
- Preserve the existing page structure from `sdd/templates/techwiki-page.md`: frontmatter, Purpose,
  Public API, Configuration & Parameters, Usage Examples, Gotchas and Related.

**NOT in scope**: source or test changes, new pages, generated API files, spec edits, or new public APIs.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/server/handlers-and-manager.md` | MODIFY | Scope API entry and tenant-membership explanation |

## Codebase Contract (Anti-Hallucination)

Verified against `346e693942`; page SHA-256 is recorded in the Delegation Contract.

### Verified Imports

No executable imports are needed: this task edits prose. The existing API reference
`ref:parrot.handlers.scope` is verified at `wiki/server/handlers-and-manager.md:42`.

### Existing Signatures to Use

- `RequestScope` at `packages/ai-parrot-server/src/parrot/handlers/scope.py:40` is the frozen scope
  dataclass; its final current field is `studio_enabled` at line 62. TASK-6216 appends `tenants` and
  `__post_init__`; verify those after the dependency lands.
- `SessionScopeResolver.resolve(self, request: web.Request) -> RequestScope` is async, at `scope.py:87`.
- `scope_grants(*, tenant: str | None, visibility: str, allowed_groups: Iterable[str], scope: RequestScope)
  -> bool` at `scope.py:184` remains the single-tenant rule.
- The new dependency-provided signature is `scope_grants_read(*, tenant: str | None, visibility: str,
  allowed_groups: Iterable[str], scope: RequestScope) -> bool`.
- The existing tenant/session heading is at page line 166. Its final bullet at line 171 is the insertion
  anchor below. The next section starts at line 173.

### Does NOT Exist

- `resolve_request_tenants` is deferred; do not document it as available.
- A new active-tenant parameter and the FEAT-442 request `TenantContext` are not delivered by this feature.
- Existing consumers do not gain multi-tenant read behavior automatically; only new opt-in readers use
  the membership helper.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/server/handlers-and-manager.md", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#RequestScope",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#SessionScopeResolver.resolve",
    "sym:packages/ai-parrot-server/src/parrot/handlers/scope.py#scope_grants"
  ]
}
```

## Delegation Contract

```json
{
  "schema_version": 1,
  "task_id": "TASK-6217",
  "spec_path": "sdd/specs/request-scope-tenants.spec.md",
  "design_complete": true,
  "targets": [
    {
      "path": "wiki/server/handlers-and-manager.md",
      "action": "modify",
      "expected_sha256": "7529dba8afd8a23e1f231197772e43e7ea726a6f5745382cd4a96959684ced56",
      "planned_changes": "Replace the scope API bullet with the first line of impl-scope-docs; insert the remaining paragraph after the tenant/session list, using the verified anchors in the blueprint. Preserve the rest of the page.",
      "blocks": ["impl-scope-docs"]
    }
  ],
  "references": [
    {
      "path": "wiki/server/handlers-and-manager.md",
      "sha256": "7529dba8afd8a23e1f231197772e43e7ea726a6f5745382cd4a96959684ced56",
      "start_line": 166,
      "end_line": 173,
      "purpose": "Tenant/session list and following section bound the insertion site"
    }
  ],
  "implementation_blocks": ["impl-scope-docs"],
  "acceptance_criteria": [
    "Only the existing wiki page changes",
    "Document non-empty membership normalization, opt-in read grants and unchanged write routing",
    "parrot sdd techwiki check --spec sdd/specs/request-scope-tenants.spec.md --root . succeeds"
  ],
  "validation_commands": [
    ["parrot", "sdd", "techwiki", "check", "--spec", "sdd/specs/request-scope-tenants.spec.md", "--root", "."]
  ]
}
```

Revalidate the target hash after TASK-6216 lands. If it differs, refresh this packet in the task file
against the current page before running writer_generate; never apply a stale packet.

## Implementation Notes

Use the existing page rather than creating a second topic. Describe FEAT-442 as planned, and do not imply
that FEAT-988's data catalog or existing UI/Studio/metrics consumers already use the new read helper.

## Implementation Blueprint

### Steps (in order)

1. Verify TASK-6216 is done and inspect its new symbols — because documentation must describe landed code.
2. Recheck the page hash and both anchors — because other features also document this server page.
3. Replace the API bullet with the first line of the block, then insert the remaining paragraph after the
   tenant/session list — because API discovery and operational semantics belong in the established sections.
4. Run the declared documentation check and inspect the diff — because the check reports page presence
   while a content review must establish the actual contract is documented.

### `wiki/server/handlers-and-manager.md` (MODIFY)

REPLACE the line beginning ``- [`parrot.handlers.scope`](ref:parrot.handlers.scope)`` at line 42.
Occurrences: **1**, verified with `grep -Fc` against this exact prefix (the spec's edit-site row).

INSERT the paragraph after this exact line at 171:
``- `BotManager` itself keys crews as `"{tenant}:{name}"` with `"global"` as the default tenant.``
Occurrences: **1**, verified with `grep -Fc`; preserve a blank line before the next heading.

```markdown id=impl-scope-docs path=wiki/server/handlers-and-manager.md
- [`parrot.handlers.scope`](ref:parrot.handlers.scope) — `RequestScope`, `ScopeResolver`, `SessionScopeResolver`, `get_scope_resolver`, `resolve_request_tenant`, `scope_grants`, `scope_grants_read`.

`RequestScope.tenants` is the immutable set of non-empty tenant memberships for
read filters that explicitly opt in through `scope_grants_read`. Membership
input is normalized to a `frozenset`; empty strings are dropped, while a
string/bytes collection or a non-string member raises `TypeError`. Every
non-empty `scope.tenant` belongs to this set; `tenant=None` and `tenant=""`
add nothing and remain unchanged. A host resolver supplying only a non-empty
`tenant` therefore gets a singleton set. The default `SessionScopeResolver`
populates memberships from every non-empty string program while preserving
its exactly-one-program rule for `tenant`. `scope_grants_read` first denies
missing or non-member record tenants, even for superusers. Within the set,
superusers bypass visibility; `may_administer` bypasses it only for
`scope.tenant`. Otherwise tenant visibility grants, groups visibility requires
an intersection, and private or unknown visibility denies; ownership is
handled separately by callers. Writes and partition keys continue to use
the single `tenant`, never an arbitrary member of `tenants`; existing
`scope_grants`, UI surfaces, Studio and metrics keep their behavior. The
membership set can feed the planned FEAT-442 active `TenantContext` by
validating a selected tenant; it does not replace that context or introduce
an active-tenant parameter.
```

**Why**: the prose records the owner-approved empty-string rule and distinguishes the membership set from
the single write target. Both placements preserve the template's current organization and scope.

### FILL IN checklist

- [ ] No prose design gaps remain; verify the decided text against TASK-6216's implementation.
- [ ] Revalidate the page hash and anchors; refresh the packet before execution if the page changed.

## Acceptance Criteria

- [ ] AC 9: the page documents the field, normalization, non-empty-tenant invariant and opt-in read rule.
- [ ] G5: it states how membership feeds the planned FEAT-442 active context without implementing it.
- [ ] Membership gates superusers; administration bypass remains restricted to the single tenant.
- [ ] Writes, partition keys and existing consumers retain single-tenant behavior.
- [ ] AC 8, 10: only the declared existing wiki page changes; no new public APIs or dependencies are added.
- [ ] The documentation check succeeds and the page retains its frontmatter and template sections.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/request-scope-tenants.spec.md --root .`

## Test Specification

This task creates no test file. Run the registered `parrot-techwiki` validation command and inspect its
report for the declared page. Review the rendered paragraph and API entry against TASK-6216, since the
documentation check is advisory and does not prove semantic accuracy.

## Agent Instructions

1. Work in the FEAT-989 feature worktree and require TASK-6216 to be done in the per-spec index.
2. Recheck the code contracts, owner clarification and delegation hash before editing the page.
3. Mark this task in progress in `sdd/tasks/index/request-scope-tenants.json` with `started_at`.
4. Modify only the declared page; use the shared environment and save validation logs under the main
   checkout's `artifacts/logs/FEAT-989/`.
5. Commit the scoped documentation change, then use `parrot sdd task finalize` with real
   TaskCompletionEvidence and the implementation HEAD. Let it own the Completion Note and task move;
   commit the resulting scoped SDD state.

## Completion Note

- Task: TASK-6217
- Feature: request-scope-tenants
- Implementation SHA: a1ad4ea89564f0140c5ed11f875fd5c74bc0ae11
- Closed at (UTC): 2026-12-08T02:00:20+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 2 (kimi-k3 attempt 1 failed: model 404) · Duration: 155s · Tokens: n/a |
