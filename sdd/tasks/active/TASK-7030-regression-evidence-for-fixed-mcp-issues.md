# TASK-7030: Regression evidence for the MCP activation issues already fixed on dev

**Feature**: FEAT-1106 — Handlers and MCP activation fixes (group 5)
**Spec**: `sdd/specs/handlers-agent-fixes-5.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:88b3fc8b7599`
**Discovered-from**: `issue:04ec405a2fa4`
**Discovered-from**: `issue:1812e7081f0b`
**Discovered-from**: `issue:3d6a5f91d4a0`
**Discovered-from**: `issue:411681b74a55`
**Discovered-from**: `issue:43a50dd8292c`
**Discovered-from**: `issue:a4fd282621cb`

---

## Context

Seven ledger issues of this group were fixed on `dev` by the `mcp-redis-session-persistence` brief
(HOTFIX-b49f3bc27d06 tasks 3 to 7) and by `d2e08ba8c6`, after the issues were filed. Each already
has a passing regression test in
`packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py`, but no test names
the issue it pins, so the issues cannot be closed with evidence. This task adds that link and
changes no behaviour. Implements spec §3 Module 1.

| Issue | What was wrong | Fixed by | Regression test(s) (line on dev `24c1eed180`) |
|---|---|---|---|
| `issue:88b3fc8b7599` | chat `method_name` could call `add_*_mcp_server` / `setup_mcp_servers` | `d2e08ba8c6` (`is_mcp_server_mutation`, `handlers/client_input.py:26`, used by `AgentTalk._check_methods`, `handlers/agent.py:1073`) | `test_chat_dispatch_blocks_mcp_mutations` (222), `test_agent_post_blocks_mcp_method` (232) |
| `issue:43a50dd8292c` | POST/DELETE answered 401 because `_session` was read | `6d2e4e0d03` (`handler.session`, `handlers/mcp_helper.py:74`) | `test_helper_post_delete_use_authenticated_identity` (1153) |
| `issue:1812e7081f0b` | POST skipped the PBAC MCP filter and the agent access check | `ee5e3542ed` (`authorize_protected_action` at `mcp_helper.py:181`, `_is_mcp_server_permitted` at `mcp_helper.py:122`) | `test_post_without_agent_access_reads_nothing` (1428), `test_post_denied_mcp_server_has_no_effects` (1445) |
| `issue:04ec405a2fa4` | a session-owned server stayed usable after a tenant switch | `77ee9dc947` (`bind_activator_tenant`, `handlers/session_mcp.py:348`; checked at `handlers/agent.py:1762`) | `test_post_server_is_bound_to_its_tenant` (1211), `test_other_tenant_is_not_listed_by_patch_or_active` (1333) |
| `issue:a4fd282621cb` | POST accepted stdio servers for tenants | `77ee9dc947` (`resolve_preference` before any effect, `mcp_helper.py:278`) | `test_post_refuses_stdio_for_tenants_without_side_effects` (1248) |
| `issue:3d6a5f91d4a0` | PATCH accepted internal HTTPS destinations | `ff8958f828` (`guard_session_destinations`, `session_mcp.py:155`) | `test_patch_refuses_nonpublic_destination` (500) |
| `issue:411681b74a55` | AgentTalk dropped and leaked session-owned MCP clients | `4c9ca379e1` and `448adec0c0` (`adopt_clients` `session_mcp.py:399`, `_is_caller_proxy` `session_mcp.py:426`) | `test_session_owned_server_serves_turns` (949), `test_committed_patch_hands_over_session_clients` (965) |

---

## Scope

**Ladder**: R6 · reuses the existing tests of `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` (verified: lines in the table above) · est. 0 LOC (docstrings only)

- Append one sentence to the docstring of each test named in the table:
  `Regression for issue:<12-hex> (fixed by <sha>).`
- Run the file and confirm every named test passes.

**NOT in scope**: any change to a test body, a parametrize list, a helper or production code. If a
named test fails on the feature branch, do not fix it here: write the failure in the Completion
Note and close the task `partial`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` | MODIFY | One sentence appended to eleven test docstrings |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
None — docstring edits only.

### Existing Signatures to Use
```python
# packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py  (dev 24c1eed180)
async def test_chat_dispatch_blocks_mcp_mutations(harness: Harness, session: SessionData, method_name: str) -> None:  # line 222
async def test_agent_post_blocks_mcp_method(harness: Harness, session: SessionData, source: str) -> None:  # line 232
async def test_patch_refuses_nonpublic_destination(harness: Harness, session: SessionData, host: str) -> None:  # line 500
async def test_session_owned_server_serves_turns(harness: Harness, session: SessionData, descriptor: bool) -> None:  # line 949
async def test_committed_patch_hands_over_session_clients(harness: Harness, session: SessionData) -> None:  # line 965
async def test_helper_post_delete_use_authenticated_identity(  # line 1153
async def test_post_server_is_bound_to_its_tenant(  # line 1211
async def test_post_refuses_stdio_for_tenants_without_side_effects(  # line 1248
async def test_other_tenant_is_not_listed_by_patch_or_active(  # line 1333
async def test_post_without_agent_access_reads_nothing(  # line 1428
async def test_post_denied_mcp_server_has_no_effects(  # line 1445
```
Every one of these has a one-line docstring in triple quotes directly below its signature.

### Does NOT Exist
- ~~a `pytest.mark.issue(...)` / `@regression(...)` marker~~ — no such marker is registered; use the docstring
- ~~`packages/ai-parrot-server/tests/integration/test_mcp_activation_regressions.py`~~ — do not create a new test file
- ~~`test_get_mcp_servers_lists_session_servers`~~ — not a test; `GET .../mcp_servers` lists PATCH descriptors only

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py#test_chat_dispatch_blocks_mcp_mutations",
    "sym:packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py#test_helper_post_delete_use_authenticated_identity",
    "sym:packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py#test_post_server_is_bound_to_its_tenant"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Keep every docstring a valid string: a one-line docstring becomes a two-paragraph docstring
  (summary line, blank line, the regression sentence), closing quotes on their own line.
- Lines stay within 120 columns.
- Line numbers above are from dev `24c1eed180`; locate each test by name, not by number.

---

## Implementation Blueprint

### Steps (in order)
1. For each row of the Context table, open the named test(s) and extend the docstring — *why*: the docstring is the only place closeout and a reader can see which issue a test pins.
2. Run the Validation Command — *why*: the evidence is that the named tests pass on the feature branch.
3. Copy the pytest summary line into the Completion Note — *why*: closeout quotes it when closing the seven issues.

### `packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'async def test_post_server_is_bound_to_its_tenant(' packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py)
# Example for one test (verified: test_agent_mcp_redis_session.py:1211-1214). BEFORE:
#     """The same policy for both tenants: another tenant neither lists nor executes, and nothing is closed."""
# AFTER:
    """The same policy for both tenants: another tenant neither lists nor executes, and nothing is closed.

    Regression for issue:04ec405a2fa4 (fixed by 77ee9dc947).
    """
```
Apply the same shape to the other ten tests with these sentences:

| Test | Sentence to append |
|---|---|
| `test_chat_dispatch_blocks_mcp_mutations` | `Regression for issue:88b3fc8b7599 (fixed by d2e08ba8c6).` |
| `test_agent_post_blocks_mcp_method` | `Regression for issue:88b3fc8b7599 (fixed by d2e08ba8c6).` |
| `test_helper_post_delete_use_authenticated_identity` | `Regression for issue:43a50dd8292c (fixed by 6d2e4e0d03).` |
| `test_post_without_agent_access_reads_nothing` | `Regression for issue:1812e7081f0b (fixed by ee5e3542ed).` |
| `test_post_denied_mcp_server_has_no_effects` | `Regression for issue:1812e7081f0b (fixed by ee5e3542ed).` |
| `test_other_tenant_is_not_listed_by_patch_or_active` | `Regression for issue:04ec405a2fa4 (fixed by 77ee9dc947).` |
| `test_post_refuses_stdio_for_tenants_without_side_effects` | `Regression for issue:a4fd282621cb (fixed by 77ee9dc947).` |
| `test_patch_refuses_nonpublic_destination` | `Regression for issue:3d6a5f91d4a0 (fixed by ff8958f828).` |
| `test_session_owned_server_serves_turns` | `Regression for issue:411681b74a55 (fixed by 4c9ca379e1 and 448adec0c0).` |
| `test_committed_patch_hands_over_session_clients` | `Regression for issue:411681b74a55 (fixed by 4c9ca379e1 and 448adec0c0).` |

**Why**: nothing is wrong in the code any more; the deliverable is traceable evidence.

### FILL IN checklist
- [ ] none — every edit is fixed by the table above

---

## Acceptance Criteria

Covers: AC1

- [ ] Each of the seven issue ids appears in at least one test docstring of the file
- [ ] `git diff` of the file shows docstring lines only
- [ ] The Completion Note carries the pytest summary line of the Validation Command

---

## Validation Commands

- `pytest packages/ai-parrot-server/tests/integration/test_agent_mcp_redis_session.py -q`

---

## Test Specification

No new test. The named tests are the regression evidence and must pass unchanged.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug handlers-agent-fixes-5 --feature-id FEAT-1106`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** — confirm every import and signature above before writing code;
   if anything has changed, update the contract FIRST, then implement. Never reference an import,
   attribute or method that is not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/handlers-agent-fixes-5.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:`
   marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7030 handlers-agent-fixes-5 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered. Paste the pytest summary line of the Validation Command; it is the closing evidence for the seven issues.

**Deviations from spec**: none | describe if any
