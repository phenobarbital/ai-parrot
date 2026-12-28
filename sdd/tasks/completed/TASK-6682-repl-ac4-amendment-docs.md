# TASK-6682: Amend FEAT-1046 AC4 and document Landlock isolation

**Feature**: FEAT-1060 — REPL worker closed-loop lifecycle and stage B filesystem isolation
**Spec**: `sdd/specs/repl-worker-registry-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6681
**Assigned-to**: unassigned
**Discovered-from**: `issue:3c894c96d7d1`

---

## Context

This task implements spec module M4 ("Amend FEAT-1046 AC4 and document the isolation").

FEAT-1046 AC4 expects a shared REPL worker to be reused warm across same-identity turns. The code
retires a worker that ran user code at turn end (`_RegistryHandle.ran_user_code` makes the lease
non-reusable). The reviewer showed that a reset cannot prove a process is clean: a patched `DataFrame`
method survives it. The owner decided on 2026-12-20 (FEAT-1060 §1) to keep this behaviour and amend AC4,
with no reuse code (issue:3c894c96d7d1).

TASK-6681 (M3) adds Landlock filesystem isolation for agent-scope workers (issue:4195069b6453). The wiki
page still says that separation between sessions "is not enforced by the operating system". This task
brings the wiki and the FEAT-1046 spec in line with both decisions and adds a content test that guards them.

---

## Scope

- Amend AC4 in `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md` (§5, line 463): a PID is reused
  only for a same-identity turn that ran no user code; a turn that ran code retires its worker and the next
  turn takes the prewarmed spare. Cite issue:3c894c96d7d1 and the owner decision of 2026-12-20 (FEAT-1060).
  Keep the rest of AC4: authorization sums, no interleaving, cross-identity isolation, revocation.
- Add Revision History row 0.3 (2026-12-20, `agent:sdd-fix:ad801468`) to that spec, after row 0.2.
- In `wiki/tools/repl-worker-sandbox.md` §7.4, state that retiring a worker after it ran code is by
  design, and take over the warm-reuse statement from §7.10.
- In §7.10 "Before enabling stage B", replace both bullets with the Landlock behaviour: an agent-scope worker
  reads and writes only its own directory and reads the Python install, `/usr`, `/lib*` and `/etc`;
  agent scope is refused where Landlock is unavailable and the agent stays on turn scope; a Landlock failure
  fails the worker's bootstrap; the code gate still lets some file calls through, tracked as
  issue:ebb0fe50bccb. Add one sentence: confined workers can open, but not list, files beneath `/dev/shm`
  for Arrow DataFrame injection, and the host names those blocks with 96 random bits. Add one clause: a Python
  thread other than the main thread at restriction time also fails the bootstrap.
- Rewrite the "What this is not" note (line 21): agent-scope workers are confined by Landlock to their own
  directory, while turn-scope workers still run with the host's file permissions.
- Create `packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py`: a content test that imports no
  `parrot` code.

**NOT in scope**:
- Any Python source change (Landlock itself is TASK-6681; closed-loop fixes are TASK-6679 and TASK-6680).
- Warm reuse of a worker that ran code, by reset or fork server (owner decision, spec §2 non-goals).
- Other wiki sections: §6 History, "See also", §7.1–§7.3, §7.5–§7.9,
  §7.11.
- Other parts of the FEAT-1046 spec (frontmatter, other ACs, §6 contract).
- The code-gate deny list (`python_sanitizer.py`, issue:ebb0fe50bccb, claimed by another session).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md` | MODIFY | Amend AC4 (line 463); add Revision History row 0.3 |
| `wiki/tools/repl-worker-sandbox.md` | MODIFY | "What this is not" note: agent scope confined by Landlock, turn scope keeps host permissions; §7.4: retirement after code is by design; §7.10: Landlock bullets replace the two old ones |
| `packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py` | CREATE | Content test for the "What this is not" note, §7.4, §7.10 and AC4; no `parrot` import |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

Verified on origin/dev `4cf7b98908` (the `wiki/` and `sdd/specs/` files are identical in the planning clone).

### Verified Imports
```python
from pathlib import Path  # stdlib
import pytest  # test dependency; same import in packages/ai-parrot/tests/repl_worker/conftest.py:6
# The test module imports nothing from parrot. Note: the directory's conftest.py:8 already imports
# parrot.tools.abstract at collection time, so run the test with PYTHONPATH set (see Implementation Notes).
```

### Existing Signatures to Use
```text
# sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md (746 lines; ends with a newline)
:1-9     frontmatter (docs.policy: required, pages: [wiki/tools/repl-worker-sandbox.md]) — unchanged
:463     "- [ ] AC4. Six changing-data turns reuse a PID only for a safe same-identity session. ..."
:741     "## Revision History"   (rows in ascending order: 0.1 at :745, 0.2 at :746 = last line)

# wiki/tools/repl-worker-sandbox.md (904 lines)
:1-3     frontmatter "title: ..." — techwiki check needs it (parrot/sdd/techwiki/check.py:89 _has_title)
:21-27   the "What this is not" blockquote (:22-23 say it "shares the kernel, network, and filesystem")
:793     "### 7.4 Identity requirements (stage B)"
:807-808 the two-line paragraph "A worker that ran code is replaced at the end of the turn: ..."
:810     "### 7.5 Invalidation limitations"
:865     "### 7.10 Before enabling stage B"
:867-872 the two bullets to replace ("- Separation between sessions ..." and "- A turn that ran code ...")
:874     "### 7.11 Staging procedure and rollback"
```

Behaviour the new text describes (read only; do not edit):
```python
# packages/ai-parrot/src/parrot/tools/repl_worker/registry.py:83
class _RegistryHandle(WorkerHandle):
    self.ran_user_code = False  # line 88
    async def execute(self, code: str, debug: bool = False) -> str | dict:  # line 92, sets ran_user_code = True
# registry.py:362-368 — reusable = (clean and not graceful_retirement and handle.is_alive
#                                   and not handle.ran_user_code and ...)
# registry.py:466
    async def _finish(self, key, assignment, generation: str, reusable: bool, graceful: bool) -> None:
# registry.py:198 class ReplPoolRegistry; registry.py:231
    async def register(self, agent: str, config: WorkerConfig, repl_kwargs: Optional[dict[str, Any]] = None) -> None:

# packages/ai-parrot/src/parrot/tools/repl_worker/pool.py:1047 — live worker, else a ready spare, else None (spawn)
def _bind_available(self, session_id: str) -> Optional[WorkerHandle]:

# packages/ai-parrot-server/src/parrot/manager/manager.py:1617
async def _register_repl_agent(self, agent: AbstractBot) -> None:  # :1628-1629 catches (RuntimeError, ValueError),
                                                                   # logs, keeps the agent on turn scope

# packages/ai-parrot/src/parrot/sdd/scripts/techwiki_check.py:28-30 — options --spec, --root, --json;
#   prints "Docs: <policy> — <status>"; :52 returns 2 only when the status is "invalid", else 0.
```

Created by TASK-6681 (verify after it merges; names fixed by spec M3):
```python
# packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py (new in TASK-6681)
class FilesystemIsolationError(RuntimeError): ...
def landlock_abi() -> int: ...
def worker_read_paths(own_dir: Path) -> list[Path]: ...   # the readable roots §7.10 lists
def restrict_filesystem(own_dir: Path, readable: Sequence[Path]) -> None: ...
# packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py — WorkerConfig.fs_isolation: bool = False
# Also from TASK-6681 (coordinator decision): file-only access beneath /dev/shm (no listing) for Arrow DataFrame
# injection; the host names those blocks with 96 random bits; isolation is refused when a Python thread other
# than the main thread exists at restriction time.
```

### Does NOT Exist
- ~~`Landlock`, `landlock`, `/dev/shm`, `96 random`, `FEAT-1060` or any `issue:` citation in `wiki/tools/repl-worker-sandbox.md`~~ — 0 matches today
- ~~Revision row `0.3` or the phrase "ran no user code" in the FEAT-1046 spec~~ — 0 matches today
- ~~`packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py`~~ — this task creates it
- ~~`packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py`, `WorkerConfig.fs_isolation`~~ — absent on
  origin/dev; TASK-6681 creates them (no "landlock" anywhere under `packages/ai-parrot/src/parrot/` source)
- ~~`parrot sdd techwiki check --page`~~ — the command only takes `--spec`, `--root`, `--json`
- ~~A `§7.12` section~~ — §7 ends at 7.11; do not add one

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/tools/repl-worker-sandbox.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Pattern to Follow
```python
# packages/ai-parrot/tests/docs/test_session_store_docs.py — a doc drift guard that reads a wiki page by path.
# Difference here: find the root by walking parents (no fixed parents[N]) and import no parrot module.
DOC = Path(__file__).resolve().parents[4] / "wiki" / "server" / "files" / "session-file-store.md"
```

### Key Constraints
- Text edits only. Replace exactly the anchored lines; leave every other line of both files byte-identical.
- Keep the wiki page's style: prose wrapped at 80 columns, `- ` bullets with two-space continuation lines,
  inline code in backticks, plain short sentences. Keep its frontmatter `title:` (techwiki check needs it).
- §7.10 must describe what TASK-6681 actually merged. Read `fs_isolation.worker_read_paths()` and the
  `serve()` change in `worker.py` before editing, plus the `/dev/shm` rule, the shm block naming and the
  main-thread check; the blueprint text follows spec M3 and those TASK-6681 decisions.
- The test must not import `parrot`. It runs from a worktree with
  `PYTHONPATH=packages/ai-parrot/src`, because `tests/repl_worker/conftest.py:8` imports `parrot.tools.abstract`.
- The test must not hard-code line numbers; it finds sections by heading and AC4 by its `- [ ] AC4.` prefix.
- Google-style docstrings, type hints, 120 columns, no `print`, no new dependency.

### References in Codebase
- `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py:362-368` — the reuse rule §7.4 describes
- `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py:1047` — next turn takes a ready spare or spawns
- `packages/ai-parrot-server/src/parrot/manager/manager.py:1628-1629` — refusal keeps turn scope
- `packages/ai-parrot/src/parrot/sdd/techwiki/check.py:103` — what `techwiki check` evaluates

---

## Implementation Blueprint

### Steps (in order)
1. Confirm TASK-6681 is `done`, then read its `fs_isolation.worker_read_paths()`, the `/dev/shm` rule, the shm
   block naming, the main-thread check and the `worker.py` environment changes — *why*: §7.10 must describe the
   merged code.
2. Replace the AC4 line of the FEAT-1046 spec — *why*: the owner accepted retirement after code (issue:3c894c96d7d1).
3. Append Revision History row 0.3 after row 0.2 — *why*: every spec change is recorded there.
4. Replace the "What this is not" note (lines 21-27) — *why*: turn scope keeps the host's file permissions, agent
   scope does not.
5. Replace the two-line paragraph at the end of wiki §7.4 — *why*: retirement after code is by design, and the
   warm-reuse statement belongs here, not in a pre-enable checklist.
6. Replace both bullets of wiki §7.10 — *why*: Landlock now enforces separation between agent-scope sessions.
7. Create `test_sandbox_docs.py` and complete its FILL IN markers — *why*: guards the amended text (spec M4 tests).
8. Run the Validation Command and `parrot sdd techwiki check` — *why*: AC-6 and AC-7.

### `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -cF -- '- [ ] AC4. Six changing-data turns reuse a PID only for a safe same-identity session.' sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md) -->
<!-- REPLACE the whole line 463: -->
- [ ] AC4. Six changing-data turns reuse a PID only for a safe same-identity session. Sums match current authorization. Two concurrent turns never interleave. Different tenants, principals and logins cannot see variables, files or frames. Revocation kills the child and blocks queued operations.
<!-- WITH: -->
- [ ] AC4. Six changing-data turns reuse a PID only for a same-identity turn that ran no user code. A turn that ran code retires its worker, and the next turn takes the prewarmed spare (issue:3c894c96d7d1; owner decision of 2026-12-20, FEAT-1060). Sums match current authorization. Two concurrent turns never interleave. Different tenants, principals and logins cannot see variables, files or frames. Revocation kills the child and blocks queued operations.
```
**Why**: spec M4 amends only the reuse clause; the four other AC4 clauses stay word for word.

```markdown
<!-- occurrences: 1 (verified: grep -cF -- '| 0.2 | 2026-12-19 | Jesus Lara with Codex | Promote graceful retirement and add AC8–9 |' sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md) -->
<!-- AFTER — insert below line 746 (the last line of the file): -->
| 0.2 | 2026-12-19 | Jesus Lara with Codex | Promote graceful retirement and add AC8–9 |
<!-- NEW LINE: -->
| 0.3 | 2026-12-20 | agent:sdd-fix:ad801468 | Amend AC4: a turn that ran user code retires its worker; only a turn that ran no code reuses it (issue:3c894c96d7d1; owner decision of 2026-12-20, FEAT-1060) |
```
**Why**: the table is in ascending order, so 0.3 goes last. The file keeps its final newline.

### `wiki/tools/repl-worker-sandbox.md` (MODIFY) — "What this is not" note
```markdown
<!-- occurrences: 1 (verified: grep -cF -- '> adversarial security boundary. It shares the kernel, network, and' wiki/tools/repl-worker-sandbox.md) -->
<!-- occurrences: 1 (verified: grep -cF -- '> filesystem with the host process. It buys bounded resource consumption and' wiki/tools/repl-worker-sandbox.md) -->
<!-- REPLACE lines 21-27 (the whole blockquote, which starts with "> **What this is not.**"): -->
> **What this is not.** The worker is a resource-bounding sandbox, not an
> adversarial security boundary. It shares the kernel, network, and
> filesystem with the host process. It buys bounded resource consumption and
> blast-radius reduction (a runaway loop or a memory bomb kills the worker,
> never the server) — it does **not** buy containment against a
> deliberately malicious actor. Full container isolation (one container per
> session) is a documented future evolution, not implemented here.
<!-- WITH: -->
> **What this is not.** The worker is a resource-bounding sandbox, not an
> adversarial security boundary. It shares the kernel and network with the
> host process. A turn-scope (stage A) worker also runs with the host's file
> permissions; an agent-scope (stage B) worker is confined by Landlock to its
> own directory plus read-only system paths (§7.10). It buys bounded resource
> consumption and blast-radius reduction (a runaway loop or a memory bomb kills
> the worker, never the server) — it does **not** buy containment against a
> deliberately malicious actor. Full container isolation (one container per
> session) is a documented future evolution, not implemented here.
```
**Why**: the note claimed every worker shares the host filesystem. After TASK-6681 that holds only for turn-scope
workers; agent-scope workers are confined by Landlock. The blank line and `---` after the note stay.

### `wiki/tools/repl-worker-sandbox.md` (MODIFY) — §7.4
```markdown
<!-- occurrences: 1 (verified: grep -cF -- 'A worker that ran code is replaced at the end of the turn: a reset cannot prove' wiki/tools/repl-worker-sandbox.md) -->
<!-- occurrences: 1 (verified: grep -cF -- 'the process is clean. Only a worker the host read from or wrote to is reused.' wiki/tools/repl-worker-sandbox.md) -->
<!-- REPLACE lines 807-808: -->
A worker that ran code is replaced at the end of the turn: a reset cannot prove
the process is clean. Only a worker the host read from or wrote to is reused.
<!-- WITH: -->
A worker that ran code is retired at the end of the turn, by design: a reset
cannot prove the process is clean (a patched `DataFrame` method survives it).
Only a worker the host read from or wrote to is reused. The next turn takes the
prewarmed spare, or starts a worker when none is ready, so a turn that ran code
gets no warm reuse (FEAT-1060, issue:3c894c96d7d1).
```
**Why**: §7.4 already states the rule; it now says the rule is by design and absorbs the warm-reuse bullet that
leaves §7.10. The blank line before `### 7.5` stays.

### `wiki/tools/repl-worker-sandbox.md` (MODIFY) — §7.10
```markdown
<!-- occurrences: 1 (verified: grep -cF -- '- Separation between sessions is not enforced by the operating system. A shared' wiki/tools/repl-worker-sandbox.md) -->
<!-- occurrences: 1 (verified: grep -cF -- '- A turn that ran code does not hand its worker to a later turn, so warm reuse' wiki/tools/repl-worker-sandbox.md) -->
<!-- REPLACE lines 867-872 (both bullets, below "### 7.10 Before enabling stage B" and its blank line): -->
- Separation between sessions is not enforced by the operating system. A shared
  worker runs inside its own output directory, so relative writes stay there,
  but every worker has the host process's file permissions, and the code gate
  lets some file calls through (`np.save`, `np.load`, `to_pickle`).
- A turn that ran code does not hand its worker to a later turn, so warm reuse
  is limited.
<!-- WITH: -->
- Separation between agent-scope sessions is enforced by Linux Landlock. A
  shared worker can read and write only its own output directory. It can also
  read the Python install (`sys.prefix`, `sys.base_prefix`, `sys.exec_prefix`
  and the `sys.path` directories), `/usr`, `/lib`, `/lib64`, `/etc`,
  `/dev/null` and `/dev/urandom`. For Arrow DataFrame injection it can open
  files beneath `/dev/shm` but cannot list that directory, and the host names
  each block with 96 random bits. Nothing else is reachable. `TMPDIR` and
  `MPLCONFIGDIR` point at its own directory. A path that contains a worker's
  directory is never readable, so a lazy import from such a path fails after
  the restriction; that is fail-closed by design. Turn-scope (A) workers are
  not restricted.
- Agent scope needs Landlock. Where it is unavailable (not Linux, a kernel
  older than 5.13, or a seccomp profile that blocks the syscalls),
  `ReplPoolRegistry.register()` refuses the agent and `BotManager` keeps it
  on turn scope (A).
- A Landlock failure inside a worker, or a Python thread other than the main
  thread when the restriction is applied, fails its bootstrap with
  `WorkerBootstrapError`; the worker never serves without the restriction.
- The code gate still lets some file calls through (`np.save`, `np.load`,
  `to_pickle`). Landlock limits them to the paths above; the gate gap is
  tracked as issue:ebb0fe50bccb.
```
**Why**: spec M4 replaces the "not enforced by the operating system" bullet with the Landlock behaviour from M3
(read/write scope, the `/dev/shm` exception, refusal without Landlock, fail-closed bootstrap) and keeps the code-gate gap visible as
issue:ebb0fe50bccb. The heading, the blank lines around the list and §7.11 are unchanged.

### `packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py` (CREATE)
```python
"""Content checks for the REPL worker sandbox docs amended by FEAT-1060 (TASK-6682).

``wiki/tools/repl-worker-sandbox.md`` (the "What this is not" note, §7.4, §7.10) and AC4 of the FEAT-1046
spec must describe the shipped behaviour: Landlock isolation of agent-scope workers, and retirement of a
worker that ran user code (issue:3c894c96d7d1). Pure text checks: this module imports no ``parrot`` code.
"""

from __future__ import annotations

from pathlib import Path

import pytest

WIKI_PAGE = Path("wiki") / "tools" / "repl-worker-sandbox.md"
FEAT_1046_SPEC = Path("sdd") / "specs" / "repl-worker-pool-lifecycle-redesign.spec.md"
SECTION_7_4 = "### 7.4 Identity requirements (stage B)"
SECTION_7_10 = "### 7.10 Before enabling stage B"
NOTE_START = "> **What this is not.**"


def _repo_root() -> Path:
    """Return the first parent of this file that holds a ``wiki`` directory with the sandbox page.

    Returns:
        The repository root (the main checkout or a worktree).
    """
    for parent in Path(__file__).resolve().parents:
        if (parent / "wiki").is_dir() and (parent / WIKI_PAGE).is_file():
            return parent
    pytest.fail(f"no parent of {__file__} contains {WIKI_PAGE}")


def _section(text: str, heading: str) -> str:
    """Return the body of one section, up to the next level 1-3 heading.

    Args:
        text: The whole markdown page.
        heading: The exact heading line, e.g. ``SECTION_7_10``.

    Returns:
        The lines between ``heading`` and the next ``#``, ``##`` or ``###`` heading.
    """
    lines = text.splitlines()
    assert heading in lines, f"heading not found in {WIKI_PAGE}: {heading!r}"
    body: list[str] = []
    for line in lines[lines.index(heading) + 1 :]:
        if line.startswith(("# ", "## ", "### ")):
            break
        body.append(line)
    return "\n".join(body)


@pytest.fixture(scope="module")
def wiki_text() -> str:
    """Return the sandbox wiki page."""
    return (_repo_root() / WIKI_PAGE).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def ac4_line() -> str:
    """Return the single AC4 line of the FEAT-1046 spec."""
    text = (_repo_root() / FEAT_1046_SPEC).read_text(encoding="utf-8")
    matches = [line for line in text.splitlines() if line.startswith("- [ ] AC4.")]
    assert len(matches) == 1, f"expected one AC4 line in {FEAT_1046_SPEC}, found {len(matches)}"
    return matches[0]
```
**Why**: the helpers and fixtures are mechanical and complete. The root walk works in the main checkout and in
any worktree without a `parrot` import.

Append the note helper and the five tests below the fixtures, in the same file:

```python
def _note(text: str) -> str:
    """Return the "What this is not" blockquote as one line, without its ``>`` prefixes.

    Args:
        text: The whole markdown page.

    Returns:
        The quoted lines from ``NOTE_START`` to the first unquoted line, joined by spaces.
    """
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith(NOTE_START)]
    assert len(starts) == 1, f"expected one 'What this is not' note in {WIKI_PAGE}, found {len(starts)}"
    quoted: list[str] = []
    for line in lines[starts[0] :]:
        if not line.startswith(">"):
            break
        quoted.append(line.lstrip(">").strip())
    return " ".join(quoted)


def test_note_separates_agent_and_turn_scope(wiki_text: str) -> None:
    """The "What this is not" note says agent scope is confined by Landlock and turn scope is not."""
    # FILL IN: assert "Landlock", "agent-scope", "turn-scope" and "host's file permissions" are in _note(wiki_text),
    #          and "network, and filesystem" is not — bounded by AC-9


def test_section_7_10_names_landlock(wiki_text: str) -> None:
    """§7.10 describes Landlock isolation and cites the code-gate issue."""
    # FILL IN: assert "Landlock", "issue:ebb0fe50bccb", "/dev/shm" and "96 random bits" are in
    #          _section(wiki_text, SECTION_7_10) — bounded by AC-4


def test_section_7_10_drops_the_old_bullets(wiki_text: str) -> None:
    """§7.10 no longer says separation is unenforced, and the warm-reuse bullet left it."""
    # FILL IN: assert "not enforced by the operating system" and "warm reuse" are NOT in the §7.10 body — bounded by AC-3


def test_section_7_4_retires_after_code_by_design(wiki_text: str) -> None:
    """§7.4 says a worker that ran code is retired, by design, and holds the warm-reuse statement."""
    # FILL IN: assert "ran code", "by design" and "warm reuse" are in _section(wiki_text, SECTION_7_4) — bounded by AC-3


def test_ac4_retires_a_worker_that_ran_code(ac4_line: str) -> None:
    """FEAT-1046 AC4 limits PID reuse to turns that ran no user code and keeps its other clauses."""
    # FILL IN: assert "ran no user code", "retires its worker" and "issue:3c894c96d7d1" are in ac4_line, "safe
    #          same-identity session" is not, and "Sums match current authorization", "never interleave",
    #          "cannot see variables, files or frames" and "Revocation kills the child" remain — bounded by AC-1
```
**Why this shape**: sections are found by their exact heading lines, so a renamed heading fails loudly instead of passing on an
empty body. Do not change the constants, helper signatures or test names.

### FILL IN checklist
- [ ] Wiki §7.10 path list — match TASK-6681's merged `worker_read_paths()` and `serve()` env changes; change only
      the path/variable names in the first bullet if they differ; keep the `/dev/shm` sentence and the
      main-thread clause true to the merged code — bounded by spec M3 and AC-4
- [ ] `test_note_separates_agent_and_turn_scope` — assertions as in its FILL IN line — bounded by AC-9
- [ ] `test_section_7_10_names_landlock` — assertions as in its FILL IN line — bounded by AC-4
- [ ] `test_section_7_10_drops_the_old_bullets` — assertions as in its FILL IN line — bounded by AC-3
- [ ] `test_section_7_4_retires_after_code_by_design` — assertions as in its FILL IN line — bounded by AC-3
- [ ] `test_ac4_retires_a_worker_that_ran_code` — assertions as in its FILL IN line — bounded by AC-1

---

## Acceptance Criteria

- [ ] AC-1. The AC4 line of `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md` reads as in the blueprint: a PID
  is reused only for a same-identity turn that ran no user code; a turn that ran code retires its worker and the
  next turn takes the prewarmed spare; it cites issue:3c894c96d7d1 and the 2026-12-20 owner decision (FEAT-1060);
  the authorization-sum, no-interleaving, cross-identity and revocation clauses are unchanged.
- [ ] AC-2. That spec's Revision History ends with row `0.3 | 2026-12-20 | agent:sdd-fix:ad801468`; no other line of
  the spec changed.
- [ ] AC-3. Wiki §7.4 says that retiring a worker after it ran code is by design and holds the warm-reuse
  statement; §7.10 no longer contains "not enforced by the operating system" or the warm-reuse bullet.
- [ ] AC-4. Wiki §7.10 states that an agent-scope worker reads and writes only its own directory and reads the
  Python install, `/usr`, `/lib*` and `/etc`; that agent scope is refused where Landlock is unavailable and the
  agent stays on turn scope; that a confined worker can open, but not list, files beneath `/dev/shm` for Arrow
  DataFrame injection and the host names those blocks with 96 random bits; that a Landlock failure, or a Python
  thread other than the main thread at restriction time, fails the worker's bootstrap; and that the code-gate gap
  is tracked as issue:ebb0fe50bccb. The listed paths match TASK-6681's merged code.
- [ ] AC-5. No wiki line outside the "What this is not" note, §7.4 and §7.10 changed; no Python source file changed.
- [ ] AC-6. `parrot sdd techwiki check --spec sdd/specs/repl-worker-registry-tech-debt.spec.md --root .` passes: it
  prints `Docs: required — ok` and exits 0.
- [ ] AC-7. All tests pass: `pytest packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py -q`.
- [ ] AC-8. `test_sandbox_docs.py` imports no `parrot` module, and `ruff check packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py`
  reports nothing.
- [ ] AC-9. The wiki "What this is not" note says that agent-scope workers are confined by Landlock to their own
  directory, while turn-scope workers still run with the host's file permissions; it no longer says that every
  worker shares the host's filesystem.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py -q`

---

## Test Specification

All five tests live in the blueprint file above; complete their FILL IN lines.

| Test | Checks |
|---|---|
| `test_note_separates_agent_and_turn_scope` | the note contains `Landlock`, `agent-scope`, `turn-scope` and `host's file permissions`; not `network, and filesystem` |
| `test_section_7_10_names_landlock` | §7.10 body contains `Landlock`, `issue:ebb0fe50bccb`, `/dev/shm` and `96 random bits` |
| `test_section_7_10_drops_the_old_bullets` | §7.10 body has neither `not enforced by the operating system` nor `warm reuse` |
| `test_section_7_4_retires_after_code_by_design` | §7.4 body contains `ran code`, `by design` and `warm reuse` |
| `test_ac4_retires_a_worker_that_ran_code` | AC4 line contains `ran no user code`, `retires its worker`, `issue:3c894c96d7d1` and the four kept clauses; not `safe same-identity session` |

Before the doc edits all five tests fail; after them all five pass.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug repl-worker-registry-tech-debt --feature-id FEAT-1060`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/repl-worker-registry-tech-debt.json`
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/repl-worker-registry-tech-debt.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6682 repl-worker-registry-tech-debt verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6682
- Feature: repl-worker-registry-tech-debt
- Implementation SHA: 35c868bae8991c427329b97be065d53eb6fe4fe6
- Closed at (UTC): 2026-12-20T02:51:59+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 61.3s · Tokens: 96085 total |
