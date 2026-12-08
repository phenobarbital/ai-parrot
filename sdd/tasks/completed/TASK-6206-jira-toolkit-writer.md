# TASK-6206: `JiraToolkitWriter` and `build_writer` — the JiraToolkit-backed writer

**Feature**: FEAT-986 — Ledger → Jira sync (Epic per feature, Task per ledger issue)
**Spec**: `sdd/specs/wikitoolkit-ledger-sync-jira.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6205
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3, third task on `ledger/jira_export.py`. Core has no Jira writer (`JiraInterface` is read-only);
`JiraToolkit` in ai-parrot-tools has one. This task adds the production `JiraWriter`: a thin adapter over
`JiraToolkit`, built by a factory that imports `parrot_tools` lazily so core never depends on it at import time.

---

## Scope

**Ladder**: R7 · reuses `JiraToolkit.jira_create_issue` / `jira_search_issues` / `jira_add_comment` / `jira_transition_to` (`parrot_tools/jiratoolkit.py:2690`, `:3720`, `:3028`, `:2371`) · est. 60 of the module's 280 LOC

- Add `JiraToolkitWriter` and `build_writer` to `jira_export.py`.
- Add the writer tests (stub toolkit — no real Jira, no network) to `test_ledger_jira_export.py`.

**NOT in scope**: any change to `parrot_tools/jiratoolkit.py`, per-user OAuth, the CLI (TASK-6207).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py` | MODIFY | `JiraToolkitWriter`, `build_writer` |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py` | MODIFY | writer tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# LAZY, inside functions only — never at module level:
from parrot_tools.jiratoolkit import JiraToolkit, JiraAuthenticationError
#   verified: packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py:775, :118
```

### Existing Signatures to Use
```python
# packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py
class JiraAuthenticationError(RuntimeError):                                  # line 118
class JiraToolkit(AbstractToolkit):                                           # line 775
    def __init__(self, server_url=None, auth_type=None, username=None, password=None, token=None, ...,
                 default_project: Optional[str] = None, ..., verify_credentials: bool = True, **kwargs):  # line 878
        # reads JIRA_INSTANCE / JIRA_USERNAME / JIRA_PASSWORD or JIRA_API_TOKEN from the environment (lines 938-945).
        # With missing/partial credentials it does NOT raise: it sets `self.jira = None` and
        #   `self._auth_error = "<message>"` (lines 1085-1090). Otherwise it verifies the credentials (line 1092)
        #   and may raise JiraAuthenticationError.
    async def jira_transition_to(self, issue: str, target_status: str, fields=None, assignee=None,
                                 resolution=None) -> Dict[str, Any]:          # line 2371
        # raises ValueError when the status cannot be reached
    async def jira_create_issue(self, project=None, summary: str = "", issuetype=None, description=None,
                                assignee=None, priority=None, labels=None, components=None, due_date=None,
                                parent: Optional[str] = None, original_estimate=None,
                                fields: Optional[Dict[str, Any]] = None, template=None,
                                template_params=None) -> Dict[str, Any]:      # line 2690
        # returns {"ok": True, "id": ..., "key": "<KEY>", "issue": {...}}      (line 2877)
    async def jira_add_comment(self, issue: str, body: Optional[str] = None, is_internal: bool = False,
                               file_ids=None, template=None, template_params=None) -> Dict[str, Any]:  # line 3028
    async def jira_search_issues(self, jql: str, start_at: int = 0, max_results: Optional[int] = 100,
                                 fields: Optional[str] = None, ...) -> JiraToolEnvelope:   # line 3720
        # envelope: {"status": "ok"|"empty"|"not_found"|"error", "data": {"total": int, "issues": [{"key": ...}, ...]},
        #            "message": str, "query": str}; "empty" has no issues; authentication errors are re-raised.
# `@requires_permission` only tags the method (parrot/tools/decorators.py:31-33): a direct call is not gated.

# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py  (TASK-6204 / TASK-6205)
class JiraSyncUnavailable(RuntimeError)
class JiraWriter(Protocol): find_by_label(label) -> list[str]; create(*, issue_type, summary, description, labels, parent_key) -> str;
                            finish(key, statuses, comment) -> str | None
JiraSyncSettings: project, parent_field ("parent" or a custom field id)      # TYPE_CHECKING import already in the module
```

### Does NOT Exist
- ~~`JiraToolkit.jira_find_by_label`~~, ~~`JiraToolkit.jira_close_issue`~~ — use `jira_search_issues` with JQL and `jira_transition_to`.
- ~~`JiraToolkit.connect()` / `open()` you must call first~~ — the constructor builds the client.
- ~~`JIRA_SERVER_URL`~~ as the setting read by the code — it is `JIRA_INSTANCE` (line 938); the class docstring is stale.
- ~~`JiraInterface.create_issue`~~ (`parrot.interfaces.jira`) — the core client is read-only.
- ~~a module-level `import parrot_tools`~~ in `jira_export.py` — forbidden (AC13).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py#JiraToolkit",
    "sym:packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py#JiraAuthenticationError",
    "sym:packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py#JiraToolkit.jira_create_issue",
    "sym:packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py#JiraToolkit.jira_search_issues",
    "sym:packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py#JiraToolkit.jira_add_comment",
    "sym:packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py#JiraToolkit.jira_transition_to"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Lazy import only. `python -c "import parrot.knowledge.wiki.ledger.jira_export, sys; assert 'parrot_tools' not in sys.modules"` must hold.
- The writer never swallows an error into a wrong result: an `error` search envelope raises `RuntimeError`
  (returning `[]` would create a duplicate).
- A `JiraAuthenticationError` from any toolkit call is re-raised as `JiraSyncUnavailable` so `push` stops the run.
- Tests use a stub toolkit object with `AsyncMock` methods. No test builds a real `JiraToolkit` or reaches the network.

---

## Implementation Blueprint

### Steps (in order)
1. Add `_auth_errors` — *why*: the writer must catch `JiraAuthenticationError` without a module-level import of `parrot_tools`.
2. Add `JiraToolkitWriter` — *why*: it is the only place that knows JQL, the `parent` / custom-field choice and the status fallback.
3. Add `build_writer` — *why*: one factory turns every setup failure into `JiraSyncUnavailable` with an actionable message.
4. Add the tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py` (MODIFY)
```python
# occurrences: 1 (verified after TASK-6205: grep -c '^async def push(' jira_export.py)
# AFTER — append below the END of the `push` function (the last definition in the file at this point)
def _auth_errors() -> tuple[type[BaseException], ...]:
    """Return JiraToolkit's authentication error type, or an empty tuple when ai-parrot-tools is absent."""
    try:
        from parrot_tools.jiratoolkit import JiraAuthenticationError
    except ImportError:
        return ()
    return (JiraAuthenticationError,)


class JiraToolkitWriter:
    """``JiraWriter`` backed by ``parrot_tools.jiratoolkit.JiraToolkit`` (service-account JIRA_* settings)."""

    def __init__(self, toolkit: Any, settings: JiraSyncSettings) -> None:
        self._toolkit = toolkit
        self._settings = settings

    async def find_by_label(self, label: str) -> list[str]:
        """Return the keys of the project's issues carrying ``label``.

        Raises:
            JiraSyncUnavailable: Jira rejected the credentials.
            RuntimeError: The search itself failed (never treated as "no match").
        """
        jql = f'project = "{self._settings.project}" AND labels = "{label}"'
        try:
            envelope = await self._toolkit.jira_search_issues(jql=jql, fields="key", max_results=5)
        except _auth_errors() as exc:
            raise JiraSyncUnavailable(str(exc)) from exc
        # FILL IN: status "error" -> RuntimeError(envelope message); otherwise return
        #   [item["key"] for item in (envelope.get("data") or {}).get("issues", [])]. Bounded by AC6.

    async def create(
        self, *, issue_type: str, summary: str, description: str, labels: list[str], parent_key: str | None
    ) -> str:
        """Create an issue and return its key; the parent goes in ``parent`` or in ``settings.parent_field``."""
        # FILL IN: kwargs = project, summary, issuetype=issue_type, description, labels.
        #   parent_key and parent_field == "parent" -> parent=parent_key;
        #   parent_key and another field           -> fields={parent_field: parent_key};
        #   result = await self._toolkit.jira_create_issue(**kwargs) (auth errors -> JiraSyncUnavailable, as above);
        #   return result["key"]; a result without a key -> RuntimeError. Bounded by spec §2 settings table.

    async def finish(self, key: str, statuses: Sequence[str], comment: str) -> str | None:
        """Comment the issue, then try each status in order; return the one reached, or ``None``."""
        # FILL IN: await jira_add_comment(key, comment) first; then for each status
        #   await jira_transition_to(key, status) — ValueError means "try the next one";
        #   return the first status that did not raise, None when all did. Auth errors -> JiraSyncUnavailable.
        #   Bounded by AC7, AC8.


def build_writer(settings: JiraSyncSettings) -> JiraWriter:
    """Import ``JiraToolkit`` lazily and build the writer for ``settings.project``.

    Raises:
        JiraSyncUnavailable: ai-parrot-tools or the ``jira`` package is missing, the JIRA_* credentials
            are missing, or Jira rejected them. The message names the cause.
    """
    try:
        from parrot_tools.jiratoolkit import JiraAuthenticationError, JiraToolkit
    except ImportError as exc:
        raise JiraSyncUnavailable(
            f"Jira support is not installed ({exc}); run: pip install 'ai-parrot-tools[jira]'"
        ) from exc
    try:
        toolkit = JiraToolkit(default_project=settings.project)
    except JiraAuthenticationError as exc:
        raise JiraSyncUnavailable(f"Jira rejected the JIRA_* credentials: {exc}") from exc
    if getattr(toolkit, "jira", None) is None:
        detail = getattr(toolkit, "_auth_error", None) or "JIRA_INSTANCE / JIRA_USERNAME / JIRA_API_TOKEN are not set"
        raise JiraSyncUnavailable(f"Jira credentials are not configured: {detail}")
    return JiraToolkitWriter(toolkit, settings)
```
**Why this shape**: `JiraToolkit` keeps running with `jira = None` when credentials are missing (it is built for
agents), so the factory checks that attribute and fails once, before any create. Do not pass credentials
explicitly — the toolkit reads the `JIRA_*` settings itself (spec §8 U5).

### `packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py` (MODIFY)
```python
# occurrences: 1 (verified after TASK-6205: grep -c '^async def test_second_clone_does_not_duplicate' test_ledger_jira_export.py)
# AFTER — append below the END of `test_second_clone_does_not_duplicate`
# Add to the imports: AsyncMock, MagicMock (unittest.mock), and JiraToolkitWriter, build_writer from jira_export.
def _stub_toolkit() -> MagicMock:
    toolkit = MagicMock()
    toolkit.jira_search_issues = AsyncMock(return_value={"status": "empty", "data": {"total": 0, "issues": []}})
    toolkit.jira_create_issue = AsyncMock(return_value={"ok": True, "key": "PROJ-7"})
    toolkit.jira_add_comment = AsyncMock(return_value={})
    toolkit.jira_transition_to = AsyncMock(return_value={})
    return toolkit


async def test_toolkit_writer_calls(settings: JiraSyncSettings) -> None:
    toolkit = _stub_toolkit()
    writer = JiraToolkitWriter(toolkit, settings)
    assert await writer.find_by_label("ledger-issue-abc") == []
    assert toolkit.jira_search_issues.await_args.kwargs["jql"] == 'project = "PROJ" AND labels = "ledger-issue-abc"'
    key = await writer.create(issue_type="Task", summary="s", description="d", labels=["l"], parent_key="PROJ-1")
    assert key == "PROJ-7" and toolkit.jira_create_issue.await_args.kwargs["parent"] == "PROJ-1"
    # FILL IN: status fallback — jira_transition_to side_effect [ValueError("x"), {}] with statuses ["Done", "Resolved"]
    #   returns "Resolved"; all ValueError returns None; the comment is added before the first transition.
    # FILL IN: an "error" envelope makes find_by_label raise RuntimeError.
    # FILL IN: JiraAuthenticationError (import it from parrot_tools.jiratoolkit) raised by the stub -> JiraSyncUnavailable.


async def test_push_parent_field_custom() -> None: ...   # FILL IN: JiraSyncSettings(project="PROJ", parent_field="customfield_10014")
                                                         #   -> create passes fields={"customfield_10014": "PROJ-1"} and no `parent`


def test_build_writer_missing_tools(monkeypatch: pytest.MonkeyPatch, settings: JiraSyncSettings) -> None:
    monkeypatch.setitem(sys.modules, "parrot_tools.jiratoolkit", None)   # makes the lazy import raise ImportError
    with pytest.raises(jira_export.JiraSyncUnavailable, match="ai-parrot-tools"):
        build_writer(settings)


def test_build_writer_missing_credentials(monkeypatch: pytest.MonkeyPatch, settings: JiraSyncSettings) -> None: ...
    # FILL IN: monkeypatch `parrot_tools.jiratoolkit.JiraToolkit` with a class whose instance has jira=None and
    #   _auth_error="no token" -> JiraSyncUnavailable mentioning "no token".
```

### FILL IN checklist
- [ ] `jira_export.py::JiraToolkitWriter.find_by_label` — envelope handling; bounded by AC6
- [ ] `jira_export.py::JiraToolkitWriter.create` — `parent` vs custom field; bounded by spec §2 settings table
- [ ] `jira_export.py::JiraToolkitWriter.finish` — comment then status fallback; bounded by AC7, AC8
- [ ] `test_ledger_jira_export.py` — the marked test bodies

---

## Acceptance Criteria

- [ ] `find_by_label` issues the JQL `project = "<P>" AND labels = "<label>"` and never returns `[]` on a failed search (AC6)
- [ ] `create` uses `parent`, or `fields={parent_field: key}` for a custom field
- [ ] `finish` comments first, then tries statuses in order; `None` when none applies (AC7, AC8)
- [ ] Missing ai-parrot-tools, missing credentials and rejected credentials each raise `JiraSyncUnavailable` naming the cause (AC13)
- [ ] Importing `jira_export` does not import `parrot_tools` (AC13)
- [ ] `ruff check` clean; validation command passes

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_jira_export.py -q`

---

## Test Specification

The scaffold is the test block in the blueprint above. In a worktree run it with
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src`.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug wikitoolkit-ledger-sync-jira --feature-id FEAT-986`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/wikitoolkit-ledger-sync-jira.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/wikitoolkit-ledger-sync-jira.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
   (in a worktree prefix them with `PYTHONPATH=packages/ai-parrot/src`)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6206 wikitoolkit-ledger-sync-jira verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6206
- Feature: wikitoolkit-ledger-sync-jira
- Implementation SHA: 685425b60103549c6f0d9f5e5aa90194e16464fc
- Closed at (UTC): 2026-12-08T02:03:41+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 2 (1 = kimi-k3, nova 404 model not found) · Duration: 362.0s · Tokens: n/a |
