"""C3 (FEAT-633 rev 0.2/0.3): prove the SDD flow from the BUILT WHEEL in a clean foreign repo.

Merge tier only (builds a wheel). Nothing here imports parrot: every assertion goes through
subprocesses whose PATH holds only $PARROT_HOME/bin and an allowlisted tools dir, with every
Python/venv/parrot override variable unset. Helpers are never mocked.

``PARROT_WHEEL_PATH`` (TASK-4094): when set, that wheel is installed instead of building one.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import pytest

from parrot.sdd.cli import VERBS, sdd

pytestmark = pytest.mark.integration  # FEAT-563 auto-mark covers only integration/ dirs — mark explicitly

REPO_ROOT = Path(__file__).resolve().parents[4]
INVOCATION_RE = re.compile(r"parrot sdd ([a-z]+) ([a-z0-9-]+)((?: [^\n`]*)?)")  # C30: `parrot sdd <noun> <verb> [argv]`
#: Top-level `parrot sdd` commands with no VERBS row: the installer verbs and the re-mounted `ledger`, `launch` and
#: (lazy) `experts` groups. They are not helper passthroughs and have no C3 scenario. Derived from the CLI so a newly
#: mounted group is skipped too; reading `sdd.commands` never resolves a lazy group (issue:1cd256d1b85c).
NON_HELPER_NOUNS = frozenset(sdd.commands) - frozenset(VERBS)
#: A `\`-continued shell line is one command: join before matching, or the flags on the next lines are lost.
CONTINUATION_RE = re.compile(r"\\\n[ \t]*")
#: The argv ends at the first shell control operator — e.g. the C16 frontmatter hook
#: `parrot sdd worktree guard --hook || exit 2'` runs as `worktree guard --hook`.
SHELL_CUT_RE = re.compile(r"\s+(?:\|\||&&|\|)\s+|;")
#: Shell-only tails that are not helper arguments.
REDIRECT_RE = re.compile(r'\s+(?:2>(?:/dev/null|&1)|[<>]\s+"[^"]*")')
COMMENT_RE = re.compile(r"\s+#.*$")
#: An optional `[--flag value]` group (also an unterminated one cut by the line end).
OPTIONAL_RE = re.compile(r"\[[^\]]*(?:\]|$)")
#: Every host's install tree is scanned (AC: "all three hosts").
INSTALLED_DIRS = (".claude", ".agents", ".agent", ".codex", "sdd")
#: ``CLAUDE_PROJECT_DIR`` is a launcher project pin too: inside a Claude Code session it would point the managed
#: launcher at the outer checkout's ``.venv`` instead of the wheel under test.
SCRUBBED_ENV = (
    "PYTHONPATH",
    "PYTHONHOME",
    "VIRTUAL_ENV",
    "PARROT_VENV",
    "PARROT_PROJECT",
    "CLAUDE_PROJECT_DIR",
    "CONDA_PREFIX",
)
#: System tools the fixture PATH may expose; anything else must come from the wheel.
TOOL_ALLOWLIST = ("git", "bash", "sh", "jq")
GUARD_LINE = "parrot sdd worktree guard --hook || exit 2"
FEAT = "FEAT-001"
SLUG = "demo-feature"

if shutil.which("uv") is None:  # pragma: no cover — this module must never import parrot itself
    pytest.skip("uv not on PATH", allow_module_level=True)


# --------------------------------------------------------------------------
# fixture state helpers (plain git + files; no parrot import)
# --------------------------------------------------------------------------


def _git(repo: Path, *args: str) -> str:
    """Run git in ``repo`` with a fixed identity; return stdout."""
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@x", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _commit_push(repo: Path, message: str = "fixture") -> None:
    """Commit everything under sdd/ plus the managed gitignore/gitattributes and push to origin main and dev."""
    paths = [p for p in ("sdd", ".gitignore", ".gitattributes") if (repo / p).exists()]
    _git(repo, "add", "-f", *paths)
    if _git(repo, "status", "--porcelain", "--untracked-files=no"):
        _git(repo, "commit", "-qm", message)
    _git(repo, "push", "-q", "origin", "HEAD:main")
    _git(repo, "push", "-q", "origin", "HEAD:dev")


SPEC_MD = f"""---
type: feature
base_branch: dev
projects: []
tags: []
---

# Feature Specification: Demo Feature

**Feature ID**: {FEAT}
**Status**: approved

## 4. Test Specification

### Validation Contract

none — fallback
"""
SPEC_NO_SECTION_MD = SPEC_MD.split("### Validation Contract")[0]


def _task_entry() -> dict[str, object]:
    return {
        "id": "TASK-001",
        "slug": "demo-task",
        "title": "Demo task",
        "feature_id": FEAT,
        "feature": SLUG,
        "spec": f"sdd/specs/{SLUG}.spec.md",
        "status": "pending",
        "priority": "high",
        "effort": "S",
        "depends_on": [],
        "parallel": True,
        "parallelism_notes": "",
        "assigned_to": None,
        "started_at": None,
        "completed_at": None,
        "file": "sdd/tasks/active/TASK-001-demo-task.md",
    }


def _seed_feature(clone: Path) -> None:
    """Spec + per-spec index + one active task, committed and pushed to origin (main and dev)."""
    (clone / "sdd/specs").mkdir(parents=True, exist_ok=True)
    (clone / "sdd/tasks/active").mkdir(parents=True, exist_ok=True)
    (clone / "sdd/tasks/index").mkdir(parents=True, exist_ok=True)
    (clone / f"sdd/specs/{SLUG}.spec.md").write_text(SPEC_MD, encoding="utf-8")
    (clone / f"sdd/specs/{SLUG}-nosection.spec.md").write_text(SPEC_NO_SECTION_MD, encoding="utf-8")
    (clone / "sdd/tasks/active/TASK-001-demo-task.md").write_text(
        "# TASK-001: Demo task\n\n**Feature**: FEAT-001\n**Status**: pending\n\n## Validation Commands\n\n"
        "- `pytest tests/test_demo.py -q`\n",
        encoding="utf-8",
    )
    index = {
        "feature": SLUG,
        "feature_id": FEAT,
        "spec": f"sdd/specs/{SLUG}.spec.md",
        "type": "feature",
        "base_branch": "dev",
        "created_at": "2026-01-01T00:00:00+00:00",
        "completed_at": None,
        "parallel_semantics": "exclusive",
        "validation_contract": "required",
        "tasks": [_task_entry()],
    }
    (clone / f"sdd/tasks/index/{SLUG}.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    _commit_push(clone, "fixture: demo feature")


def _seed_worktree(clone: Path) -> None:
    """``_seed_feature`` plus the feature worktree (a plain `git worktree add`, as ensure_worktree would make)."""
    _seed_feature(clone)
    _git(clone, "fetch", "-q", "origin")
    _git(
        clone,
        "worktree",
        "add",
        "-q",
        f".parrot/worktrees/feat-{FEAT}-{SLUG}",
        "-b",
        f"feat-{FEAT}-{SLUG}",
        "origin/dev",
    )


def _seed_worktree_brief_index(clone: Path) -> None:
    """``_seed_worktree`` plus the per-brief index ``/sdd-done`` passes to ``close_resolved_issues`` for a brief."""
    _seed_worktree(clone)
    index = {
        "feature": SLUG,
        "feature_id": "BRIEF-KEY-1",
        "spec": f"sdd/briefs/{SLUG}.brief.md",
        "type": "brief",
        "base_branch": "dev",
        "created_at": "2026-01-01T00:00:00+00:00",
        "completed_at": None,
        "tasks": [],  # no task links a ledger issue: the helper reports nothing to close
    }
    path = clone / f".parrot/worktrees/feat-{FEAT}-{SLUG}/sdd/briefs/{SLUG}.index.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")


_INLINE_RUN = "79a31435-ff81-4129-8501-f11dee04f203"
_ISSUE = "issue:aaaaaaaaaaaa"
_EVENT = "bbbbbbbbbbbb"
_OPERATION = "0" * 64
_ACTOR = "agent:sdd-fix:deadbeef"


def _start_token(pid: int) -> str:
    """The kernel start token of a live process, as a claim binding records it."""
    stat = Path(f"/proc/{pid}/stat").read_text(encoding="ascii")
    return stat[stat.rfind(")") + 2 :].split()[19]


def _binding_payload(issue: str, expectation: dict[str, object], execution_key: str) -> dict[str, object]:
    """A binding supervised by this pytest process, which is an ancestor of every CLI subprocess."""
    return {
        "issue_id": issue,
        "expectation": expectation,
        "execution_key": execution_key,
        "phase": "running",
        "host_id": socket.gethostname(),
        "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip(),
        "pid": os.getpid(),
        "process_start": _start_token(os.getpid()),
        "tmux_session": None,
        "tmux_pane": None,
    }


def _docs_validation(worktree: Path, head: str, checked: dict[str, str | None]) -> dict[str, object]:
    """Documentation-only validation: a review bound to ``head`` and no selector verdict."""
    review = worktree / "sdd/state/review.json"
    review.parent.mkdir(parents=True, exist_ok=True)
    review.write_text(json.dumps({"head_sha": head, "summary": "Reviewed the documentation fix."}), encoding="utf-8")
    data = review.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    return {
        "head_sha": head,
        "checked_files": checked,
        "verdict": None,
        "documentation_only": True,
        "artifacts": [],
        "review": {
            "artifact_id": digest,
            "sha256": digest,
            "relative_path": "sdd/state/review.json",
            "size_bytes": len(data),
            "media_type": "application/json",
        },
    }


def _inline_header(worktree: Path, actor: str, issues: list[str]) -> str:
    """Create the ignored inline closure index as a host does; return its worktree-relative path."""
    relative = f"sdd/state/.brief/{_INLINE_RUN}/closure.index.json"
    path = worktree / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "type": "inline",
                "feature_id": f"inline:{_INLINE_RUN}",
                "base_branch": "dev",
                "claim_actor": actor,
                "ledger_issues": issues,
                "tasks": [],
                "issue_resolutions": {},
            }
        ),
        encoding="utf-8",
    )
    return relative


def _seed_closure_inputs(clone: Path) -> None:
    """Indexes of the three lanes plus well-formed input files that name an issue the ledger does not hold."""
    _seed_worktree_brief_index(clone)
    worktree = clone / f".parrot/worktrees/feat-{FEAT}-{SLUG}"
    _inline_header(worktree, _ACTOR, [_ISSUE])
    inputs = clone / "inputs"
    inputs.mkdir()
    expectation = {"status": "claimed", "lifecycle_event_id": _EVENT, "claimed_by": _ACTOR}
    files = {
        "binding.json": _binding_payload(_ISSUE, expectation, "BRIEF-KEY-1"),
        "resolution.json": {"issue_id": _ISSUE, "outcome": "deferred", "reason": "Not in this change."},
        "validation.json": _docs_validation(worktree, _git(worktree, "rev-parse", "HEAD"), {}),
    }
    for name, payload in files.items():
        (inputs / name).write_text(json.dumps(payload), encoding="utf-8")


def _seed_base_fix(clone: Path) -> None:
    """``_seed_worktree`` plus a later fix on origin/dev (the clone's HEAD) that the worktree does not have yet."""
    _seed_worktree(clone)
    (clone / "sdd/base-fix.md").write_text("a fix that landed on dev after the worktree was cut\n", encoding="utf-8")
    _commit_push(clone, "fixture: base fix")


def _seed_hook_context(clone: Path) -> None:
    """``_seed_worktree`` plus the closeout-hook context JSON that ``/sdd-done`` writes (FEAT-764)."""
    _seed_worktree(clone)
    hooks = clone / "hooks"
    hooks.mkdir()
    (hooks / "context.json").write_text(
        json.dumps(
            {
                "feat_id": FEAT,
                "spec_path": f"sdd/specs/{SLUG}.spec.md",
                "branch": f"feat-{FEAT}-{SLUG}",
                "base_branch": "dev",
                "worktree": str(clone / f".parrot/worktrees/feat-{FEAT}-{SLUG}"),
            }
        )
    )


def _seed_on_dev(clone: Path) -> None:
    """``_seed_feature`` with ``dev`` checked out (tracking origin/dev), as /sdd-spec and /sdd-task run."""
    _seed_feature(clone)
    _git(clone, "fetch", "-q", "origin")
    _git(clone, "checkout", "-q", "-B", "dev", "origin/dev")


def _seed_brief(clone: Path) -> None:
    """A brief rendered from the installed sdd/templates/brief.md, its task list, and a worktree directory."""
    template = (clone / "sdd/templates/brief.md").read_text(encoding="utf-8")
    brief = (
        template.replace("<slug>", "demo")
        .replace("<key>", "KEY-1")
        .replace("<base_branch>", "main")
        .replace("<source_type>", "jira")
        .replace("<source_ref>", "KEY-1")
        .replace("<source_url>", "https://example.invalid/KEY-1")
        .replace("<created>", "'2026-01-01T00:00:00+00:00'")
        .replace("<Title>", "Demo")
    )
    (clone / "brief.md").write_text(brief, encoding="utf-8")
    task = {
        "id": "HOTFIX-KEY-1-1",
        "slug": "demo-task",
        "title": "Demo",
        "file": "sdd/briefs/demo/tasks/HOTFIX-KEY-1-1-demo-task.md",
    }
    (clone / "tasks.json").write_text(json.dumps([task]), encoding="utf-8")
    (clone / "wt").mkdir()


def _seed_brief_index(clone: Path) -> None:
    """A per-brief index under ``<wt>/sdd/briefs/demo.index.json`` (as ``brief_meta write-index`` writes it)."""
    _seed_brief(clone)
    index = {
        "feature": "demo",
        "feature_id": "BRIEF-KEY-1",
        "spec": "sdd/briefs/demo.brief.md",
        "type": "brief",
        "base_branch": "main",
        "created_at": "2026-01-01T00:00:00+00:00",
        "completed_at": None,
        "parallel_semantics": "exclusive",
        "validation_contract": "required",
        "tasks": [{**_task_entry(), "id": "HOTFIX-KEY-1-1", "feature_id": "BRIEF-KEY-1", "feature": "demo"}],
    }
    path = clone / "wt/sdd/briefs/demo.index.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")


def _seed_spec_tools(clone: Path) -> None:
    """``$DR`` with the six brief inputs + a sample ``suggestions.json``, and ``$STAGE/intake.json``."""
    dr = clone / "dr"
    dr.mkdir()
    for name in (
        "problem_statement",
        "constraints_and_goals",
        "recommended_option_or_scope",
        "code_context_paths",
        "open_questions",
        "question",
    ):
        (dr / f"{name}.txt").write_text(f"sample {name}\n", encoding="utf-8")
    suggestions = {
        "summary": "Looks fine.",
        "suggestions": [
            {
                "id": "S1",
                "kind": "testing",
                "title": "Add a test",
                "rationale": "README.md has no checks.",
                "affected_paths": ["README.md"],
                "risk": "low",
                "confidence": "high",
            }
        ],
    }
    (dr / "suggestions.json").write_text(json.dumps(suggestions), encoding="utf-8")
    (dr / "run.json").write_text("{}", encoding="utf-8")
    (dr / "probe.txt").write_text("codex 0.0\n", encoding="utf-8")
    (clone / "stage").mkdir()
    (clone / "stage/intake.json").write_text("{}", encoding="utf-8")


def _seed_proposal(clone: Path) -> None:
    """A brainstorm document for ``sdd_meta resolve-flow --doc``."""
    _seed_feature(clone)
    (clone / "sdd/proposals").mkdir(parents=True, exist_ok=True)
    (clone / "sdd/proposals/demo.brainstorm.md").write_text(
        "---\ntype: feature\nbase_branch: dev\nprojects: []\ntags: []\n---\n\n# Brainstorm: demo\n", encoding="utf-8"
    )


def _seed_evidence(clone: Path) -> None:
    """A worktree plus a (deliberately minimal) completion-evidence file for ``finalize_task``."""
    _seed_worktree(clone)
    (clone / "evidence.json").write_text(json.dumps({"task_id": "TASK-001"}), encoding="utf-8")


def _seed_venv_marker(clone: Path) -> None:
    """``<clone>/.venv/pyvenv.cfg`` — a project environment the guard hook must protect (C16)."""
    (clone / ".venv").mkdir()
    (clone / ".venv/pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8")


def _hook_stdin(clone: Path) -> str:
    payload = {"cwd": str(clone), "tool_name": "Write", "tool_input": {"file_path": str(clone / ".venv/x.py")}}
    return json.dumps(payload)


# --------------------------------------------------------------------------
# scenarios — one per helper name found in installed markdown
# --------------------------------------------------------------------------

#: Placeholders every documented invocation may carry; a scenario adds or overrides its own. ``<repo>`` is the
#: scenario clone, ``<head>`` its HEAD sha. Keys are replaced longest first.
COMMON: dict[str, str] = {
    "<FEAT-ID>": FEAT,
    "FEAT-<NNN>": FEAT,
    "FEAT-<ID>": FEAT,
    "$FEAT_ID": FEAT,
    "TASK-<NNN>": "TASK-001",
    "<TASK-ID>": "TASK-001",
    "$TASK_ID": "TASK-001",
    "<feature-slug>": SLUG,
    "<feature-name>": SLUG,
    "<slug>": SLUG,
    "$FEATURE_SLUG": SLUG,
    "<verification>": "verified",
    "$VERIFICATION": "verified",
    "<base_branch>": "dev",
    "$BASE_BRANCH": "dev",
    "$BASE": "dev",
    "<base>": "main",
    "<branch>": "main",
    "<KEY>": "KEY-1",
    "<issue-short-id>": "ab12cd34",
    "<suggested_slug>": "demo-fix",
    "<JIRA-KEY>": "KEY-1",
    "<N>": "2",
    "<spec-path>": f"sdd/specs/{SLUG}.spec.md",
    "<spec>": f"sdd/specs/{SLUG}.spec.md",
    "<idx>": f"sdd/tasks/index/{SLUG}.json",
    "<index>": f"sdd/tasks/index/{SLUG}.json",
    "$IDX": f"sdd/tasks/index/{SLUG}.json",
    "$INDEX": f"sdd/tasks/index/{SLUG}.json",
    "<wt>": f"<repo>/.parrot/worktrees/feat-{FEAT}-{SLUG}",
    "<worktree>": f"<repo>/.parrot/worktrees/feat-{FEAT}-{SLUG}",
    "<this worktree>": f"<repo>/.parrot/worktrees/feat-{FEAT}-{SLUG}",
    "$WORKTREE_PATH": f"<repo>/.parrot/worktrees/feat-{FEAT}-{SLUG}",
    "$WT": f"<repo>/.parrot/worktrees/feat-{FEAT}-{SLUG}",
    "$TEST_REPORT_MD": "<repo>/test-report.md",
    "<full HEAD SHA>": "<head>",
    "<post-merge HEAD>": "<head>",
    "<uuid>": "11111111-1111-4111-8111-111111111111",
    "--evidence <path>": "--evidence <repo>/evidence.json",
    "--worktree <path>": f"--worktree <repo>/.parrot/worktrees/feat-{FEAT}-{SLUG}",
    "<p>": "demo",
    "<t>": "demo",
    "$(printf -- '--task-file %s ' <every task file of the index>)": "--task-file sdd/tasks/active/TASK-001-demo-task.md",
    "$(printf -- '--task-file %s ' $TASK_FILES)": "--task-file sdd/tasks/active/TASK-001-demo-task.md",
}


@dataclass
class Scenario:
    """How to run one documented helper invocation: placeholder values + required state."""

    placeholders: dict[str, str] = field(default_factory=dict)
    prepare: Callable[[Path], None] = lambda repo: None  # creates ledger/task/index/evidence in a fresh clone
    #: Accepted exit codes. A non-zero code is only accepted for helpers whose success needs state a foreign
    #: fixture cannot reasonably fake; a ``Traceback`` on stderr is never accepted.
    expect_exit: tuple[int, ...] = (0,)
    tools: tuple[str, ...] = ("git",)
    stdin: Callable[[Path], str] | None = None  # e.g. the worktree_environment hook's PreToolUse payload
    expect_stdout: str = ""  # substring the helper's stdout must contain (e.g. '"permissionDecision": "deny"')
    expect_silent: bool = False  # non-help invocations must not write to stdout
    #: Documented argv texts that are prose fragments (an abbreviated flag list, a sentence), not full command
    #: lines: they are exercised as ``--help`` so the helper is still dispatched and loaded.
    prose: tuple[str, ...] = ()
    #: Substrings that no non-help invocation may print: they separate a controlled refusal (also exit 2) from a
    #: documented flag the helper does not know or does not take (FEAT-1031).
    forbidden: tuple[str, ...] = ()
    #: Documented flags not passed to the helper (see the owning scenario for why).
    drop_flags: tuple[str, ...] = ()
    #: Extra environment for helpers that take their input from variables the documented line sets inline
    #: (e.g. ``FEAT_ID=… parrot sdd closeout context <out>``); the collector sees only the argv after the verb.
    env: dict[str, str] = field(default_factory=dict)


_FEATURE = Scenario(prepare=_seed_feature)
_WORKTREE = Scenario(prepare=_seed_worktree)
_ANY_CLEAN = (0, 1, 2)  # a controlled refusal is fine; a traceback is not


def _experience_hook_post(repo: Path) -> str:
    """Return a bounded successful Claude post-hook payload for a foreign checkout."""
    return json.dumps(
        {
            "session_id": "wheel-smoke",
            "cwd": str(repo),
            "tool_name": "Bash",
            "tool_input": {"command": "gh api --version"},
            "tool_use_id": "wheel-smoke-command",
        }
    )


def _coder_gate_stdin(repo: Path) -> str:
    """Return a PreToolUse Edit payload; without PARROT_SDD_CODER_PREFLIGHT both gate and mark answer ``{}``."""
    return json.dumps(
        {
            "session_id": "wheel-smoke",
            "cwd": str(repo),
            "tool_name": "Edit",
            "tool_input": {"file_path": str(repo / "README.md")},
        }
    )


def _seed_numbered_feature(clone: Path) -> None:
    """``_seed_feature`` plus a numbered §5 in the spec, committed and pushed to the private origin."""
    _seed_feature(clone)
    spec = clone / f"sdd/specs/{SLUG}.spec.md"
    section = "\n## 5. Acceptance Criteria\n\n- [ ] **AC1** The demo feature answers.\n"
    spec.write_text(SPEC_MD + section, encoding="utf-8")
    _commit_push(clone, "fixture: numbered acceptance criteria")


SCENARIOS: dict[str, Scenario] = {
    "supervision": Scenario(
        env={"PARROT_SDD_SANDBOX_MODE": "required", "XDG_STATE_HOME": ""},
        expect_exit=_ANY_CLEAN,
    ),
    "backfill_taxonomy": Scenario(prepare=_seed_feature),
    "brief_meta": Scenario(
        prepare=_seed_brief,
        placeholders={
            "<brief.md>": "<repo>/brief.md",
            "<tasks.json>": "<repo>/tasks.json",
            "<wt>": "<repo>/wt",
            "<severity>": "minor",  # a ledger-sourced brief's `--max-severity <severity> --kind <kind>`
            "<kind>": "tech_debt",
        },
        prose=("write-index",),  # sdd-fix: "one `--kind <kind>` per issue kind to `parrot sdd brief write-index`"
    ),
    "cache_test_contract": Scenario(prepare=_seed_feature),
    "check_e2e_closeout": Scenario(
        prepare=_seed_worktree,
        expect_exit=_ANY_CLEAN,
        prose=("--spec <spec-path>",),
    ),
    "check_sdd_privacy": Scenario(placeholders={"<ref>": "HEAD"}, env={"SDD_PRIVATE_TERMS": ""}),
    # FEAT-784 decision-audit gate: an unconfigured decision plane is a controlled skip/refusal (exit 0-3), never a traceback
    "check_spec_consequences": Scenario(
        prepare=_seed_feature,
        expect_exit=(0, 1, 2, 3),
        placeholders={"<feature-name>": SLUG, "<spec-path>": f"sdd/specs/{SLUG}.spec.md"},
    ),
    "check_spec_ladder": Scenario(prepare=_seed_feature, placeholders={"<feature-name>": SLUG}),
    "check_spec_criteria": Scenario(
        prepare=_seed_numbered_feature,
        placeholders={"<spec>": f"sdd/specs/{SLUG}.spec.md", "<feature-name>": SLUG},
    ),
    # one stdin per module: `{}` is a controlled refusal (exit 2) for both `check` and `apply`
    "converge": Scenario(
        prepare=_seed_feature,
        stdin=lambda clone: "{}",
        expect_exit=(2,),
        placeholders={
            "<FEAT>": FEAT,
            "<digest>": "0" * 64,
            "<worktree>": "<repo>",
            "<base-checkout>": "<repo>",
            "$MAIN_ROOT": "<repo>",
            "$REPORT_ID": "0" * 64,
        },
    ),
    "check_task_graph": Scenario(
        prepare=lambda c: (_seed_feature(c), _seed_brief_index(c)),
        placeholders={"<wt>": "<repo>/wt", "<slug>": "demo"},  # the brief index is `<wt>/sdd/briefs/demo.index.json`
    ),
    "close_resolved_issues": Scenario(
        prepare=_seed_closure_inputs,  # feature, brief and inline indexes, plus the input files of every action
        expect_exit=(0, 2, 3, 4),  # success, refusal, conflict, pending: unknown identities are never a crash
        placeholders={
            "<claim_actor>": "agent:sdd-brief",  # the brief's `claim_actor`, passed as `--actor`
            "<root>": "<repo>",
            "<MAIN_ROOT>": "<repo>",
            "$MAIN_ROOT": "<repo>",
            "$PWD": f"<repo>/.parrot/worktrees/feat-{FEAT}-{SLUG}",
            "$BASE_BRANCH": "dev",
            "<run_id>": _INLINE_RUN,
            "<binding.json>": "<repo>/inputs/binding.json",
            "$DIR/binding.json": "<repo>/inputs/binding.json",
            "<resolution.json>": "<repo>/inputs/resolution.json",
            "<validation.json>": "<repo>/inputs/validation.json",
            "$EVIDENCE/validation.json": "<repo>/inputs/validation.json",
            "<operation>": _OPERATION,
            "<number>": "1",
            "<issue>": _ISSUE,
            "<issue-id>": _ISSUE,
            "<id>": _ISSUE,
            "<lifecycle_event_id>": _EVENT,
            "<event>": _EVENT,
            "<why>": "cancelled",
            "<reason>": "cancelled",
            "<ACTOR>": _ACTOR,  # `--action claim` (FEAT-1101)
            "<execution-key>": f"inline:{_INLINE_RUN}",
            "<supervisor-pid>": "1",
            "<session>": "sdd-demo",  # `--action adopt-worker`
            "<new file>": "<repo>/inputs/binding.json",  # the edited binding passed to `bind-claim`
        },
        prose=("--worktree <worktree>", "--action plan", "--action retry"),  # action names in a sentence
        forbidden=("unrecognized arguments", "does not accept", "requires --", "unsupported action"),
    ),
    "close_task": Scenario(prepare=_seed_feature, expect_exit=_ANY_CLEAN, prose=('always writes status "done"',)),
    "doc_taxonomy": Scenario(prepare=_seed_feature, prose=("--kind spec --paths-only ...",)),
    "ensure_worktree": Scenario(prepare=_seed_feature),
    "finalize_task": Scenario(
        prepare=_seed_evidence,
        expect_exit=_ANY_CLEAN,  # a minimal evidence file is rejected cleanly by the schema check
        prose=("--evidence <path> --worktree <path>",),
    ),
    "heal_orphans": Scenario(prepare=_seed_feature, expect_exit=_ANY_CLEAN),
    "install_hooks": Scenario(prepare=_seed_feature),
    "prune_branches": Scenario(prepare=_seed_worktree),
    "reserve_ids": Scenario(
        prepare=_seed_on_dev,  # reserve_ids must run with the base branch checked out
        # a new slug: the fixture feature already owns FEAT-001 and the allocator refuses a second reservation
        placeholders={
            "<feature-slug>": "new-feature",
            "<suggested_slug>": "new-feature",
            "<feature-name>": "new-feature",
        },
    ),
    # a minimal fixture has no per-feature settlement index: exit 3 is the helper's controlled refusal
    "review_checkpoint": Scenario(
        prepare=_seed_worktree,
        expect_exit=(0, 1, 2, 3),
        placeholders={"<id>": "TASK-001", "<review>": "demo review"},  # sdd-start's `task review record` line
    ),
    # no `.parrot/sdd_hooks.toml` in the fixture: every event runs zero hooks; --record/--finalize need prior state
    "run_closeout_hooks": Scenario(
        prepare=_seed_hook_context,
        expect_exit=_ANY_CLEAN,
        placeholders={
            "<ctx>": "<repo>/hooks/context.json",
            "$HOOKS_DIR": "<repo>/hooks",
            "<name>": "demo-hook",
            "${DRY_RUN:+--dry-run}": "",  # the documented optional flag, expanded as when --dry-run is not given
            "pass|fail": "fail",
            "<one line>": "demo summary",
        },
    ),
    "hook_context": Scenario(
        prepare=_seed_hook_context,
        placeholders={"$HOOKS_DIR": "<repo>/hooks"},
        env={
            "FEAT_ID": FEAT,
            "SPEC_PATH": f"sdd/specs/{SLUG}.spec.md",
            "BRANCH": f"feat-{FEAT}-{SLUG}",
            "BASE_BRANCH": "dev",
            "WORKTREE_PATH": ".",
            "TEST_REPORT_MD": "",
            "GATE_JSON": "",
            "PR_URL": "",
            "MERGE_SHA": "",
            "HOOK_ABORT_REASON": "",
            "DRY_RUN": "",
        },
    ),
    "task_started": Scenario(prepare=_seed_feature, placeholders={"<TASK-NNN>": "TASK-001"}, expect_exit=(0,)),
    "sdd_meta": Scenario(
        prepare=_seed_proposal,
        placeholders={
            "<brainstorm-or-proposal-path>": "<repo>/sdd/proposals/demo.brainstorm.md",
            "<--type value>": "feature",
            "<--base-branch value>": "dev",
        },
    ),
    # `--run` executes the planned runner, which a foreign repo may not have: a missing runner is a one-line
    # refusal (exit 1), never a traceback (rev 0.5 D2 / C21).
    "select_tests": Scenario(prepare=_seed_worktree, expect_exit=_ANY_CLEAN),
    "spec_tools": Scenario(
        prepare=_seed_spec_tools,
        placeholders={
            "$DR": "<repo>/dr",
            "$MODEL": "gpt",
            "$CODEX_VERSION": "0.0",
            "$STARTED_AT": "2026-01-01T00:00:00Z",
            "$ENDED_AT": "2026-01-01T00:00:01Z",
            "$rc": "0",
            "$STAGE": "<repo>/stage",
            "$REPO_ROOT": "<repo>",
            "<path>": "<repo>/README.md",
        },
    ),
    "task_complexity": Scenario(prepare=_seed_feature),
    "test_report": Scenario(prepare=_seed_worktree),
    "worktree_environment": Scenario(
        prepare=_seed_venv_marker,
        stdin=_hook_stdin,
        expect_stdout='"permissionDecision": "deny"',
    ),
    "worktree_status": Scenario(prepare=_seed_worktree),
    # FEAT-802: `worktree root` prints the resolved root for the main checkout handed in as --root
    "worktree_root": Scenario(prepare=_seed_feature, placeholders={"$MAIN_ROOT": "<repo>", "<MAIN_ROOT>": "<repo>"}),
    # `worktree list|remove`: removing the seeded feature worktree (or refusing it) is fine, a traceback is not
    "remove_worktree": Scenario(
        prepare=_seed_worktree, expect_exit=_ANY_CLEAN, placeholders={"<target>": f"feat-{FEAT}-{SLUG}"}
    ),
    # the foreign repo has no techwiki pages: a controlled skip/refusal is the expected outcome
    "techwiki_check": Scenario(
        prepare=_seed_worktree, expect_exit=_ANY_CLEAN, placeholders={"$SPEC_PATH": f"sdd/specs/{SLUG}.spec.md"}
    ),
    "worktree_baseline": Scenario(
        prepare=_seed_feature, expect_exit=_ANY_CLEAN, placeholders={"<path>": "<repo>/.parrot/worktrees/baseline-demo"}
    ),
    "worktree_push_protection": Scenario(
        prepare=_seed_worktree,
        expect_exit=_ANY_CLEAN,
        placeholders={"<worktree-path>": f"<repo>/.parrot/worktrees/feat-{FEAT}-{SLUG}"},
    ),
    # <head> is the base fix on origin/dev that the seeded worktree lacks: a clean cherry-pick must succeed
    "worktree_sync": Scenario(
        prepare=_seed_base_fix, placeholders={"<FEAT-ID|KEY|name|path>": FEAT, "<sha>": "<head>"}
    ),
    # FEAT-1025: the shared diff-scoped lint helper; a foreign repo has no roster, so it uses LintConfig defaults
    "lint_scope": Scenario(
        prepare=_seed_worktree,
        expect_exit=_ANY_CLEAN,
        placeholders={
            "<task-base-sha>": "<head>",
            "<each-task-owned-python-path>": "sdd/tasks/active/TASK-001-demo-task.md",
        },
    ),
    # automatic Jira publication: a foreign repo configures no Jira, so nothing is written or sent
    "jira_auto": Scenario(
        prepare=_seed_feature,
        expect_exit=_ANY_CLEAN,
        placeholders={
            "$spec": f"sdd/specs/{SLUG}.spec.md",
            "$brief": f"sdd/specs/{SLUG}.spec.md",
            '"$work_kind")"': "feature",  # tail of the documented `intent="$(… )"` capture
            'hotfix)"': "hotfix",
            '\\"$published_branch\\""': "main",  # the retry hint inside `echo "…"`
            "$work_kind": "feature",
            "$published_branch": "main",
        },
    ),
    # present in the packaged scripts; markdown does not (yet) invoke them, so they are exercised only if it does
    "check_id_collisions": Scenario(prepare=_seed_feature, expect_exit=_ANY_CLEAN),
    "check_task_state": Scenario(prepare=_seed_feature, expect_exit=_ANY_CLEAN),
    "id_ledger": Scenario(prepare=_seed_feature, expect_exit=_ANY_CLEAN),
    "migrate_index": Scenario(prepare=_seed_feature, expect_exit=_ANY_CLEAN),
    "experience_cli": Scenario(
        prepare=_seed_feature,
        placeholders={"<task-file>": "sdd/tasks/active/TASK-001-demo-task.md"},
        expect_silent=True,
        # the assets mention `parrot sdd experience record` as prose (its flags are authored per lesson), so it
        # is exercised as `--help`: the verb is still dispatched and loaded.
        prose=("record",),
    ),
    "experience_hook": Scenario(prepare=_seed_feature, stdin=_experience_hook_post),
    # brief worker-coder-fallback-gate: the scenario clone is a primary checkout, not a linked worker worktree, so a
    # clean refusal (exit 2) is expected; an unreachable verdict (3) is fine too, a traceback never is
    "coder_preflight": Scenario(prepare=_seed_feature, expect_exit=(0, 2, 3)),
    # the sdd-worker's coder-gate (PreToolUse) / coder-mark (PostToolUse) hooks; inactive outside a launched worker
    "coder_fallback_gate": Scenario(prepare=_seed_feature, stdin=_coder_gate_stdin, expect_stdout="{}"),
    # FEAT-891: the procedure graph; `check` may refuse cleanly, a traceback is never accepted.
    "procedure": Scenario(
        prepare=_seed_feature,
        expect_exit=_ANY_CLEAN,
        placeholders={
            "<task.md>": "sdd/tasks/active/TASK-001-demo-task.md",
            "<task-file>": "sdd/tasks/active/TASK-001-demo-task.md",
        },
    ),
}


# --------------------------------------------------------------------------
# wheel + managed install
# --------------------------------------------------------------------------


def _python_for(wheel: Path) -> str:
    """The interpreter the wheel was built for (``cp311`` → 3.11); pure-Python wheels get 3.12."""
    match = re.search(r"-cp(\d)(\d+)-", wheel.name)
    return f"{match.group(1)}.{match.group(2)}" if match else "3.12"


@pytest.fixture(scope="module")
def wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    prebuilt = os.environ.get("PARROT_WHEEL_PATH")
    if prebuilt:
        return Path(prebuilt)
    out = tmp_path_factory.mktemp("dist")
    subprocess.run(["uv", "build", "--wheel", "--out-dir", str(out), str(REPO_ROOT / "packages/ai-parrot")], check=True)
    return next(out.glob("ai_parrot-*.whl"))


@pytest.fixture(scope="module")
def managed_home(wheel: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """~/.parrot-like tree whose venv has ONLY the wheel + its declared runtime deps (non-editable)."""
    home = tmp_path_factory.mktemp("parrot-home")
    subprocess.run(["uv", "venv", str(home / "venv"), "--python", _python_for(wheel)], check=True)
    subprocess.run(["uv", "pip", "install", "--python", str(home / "venv/bin/python"), str(wheel)], check=True)
    (home / "bin").mkdir()
    for name in ("parrot", "wikitoolkit", "bookstore"):
        os.symlink(home / "venv/bin" / name, home / "bin" / name)
    return home


@pytest.fixture(scope="module")
def tools_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tools = tmp_path_factory.mktemp("tools")
    for name in TOOL_ALLOWLIST:
        if (found := shutil.which(name)) is not None:
            os.symlink(found, tools / name)
    assert (tools / "git").exists(), "git is a hard prerequisite of every scenario"
    return tools


def _env(home: Path, tools: Path, *, with_launcher: bool = True) -> dict[str, str]:
    """Scrubbed environment: PATH = ``$PARROT_HOME/bin`` (unless ``with_launcher`` is False) + allowlisted tools."""
    env = {k: v for k, v in os.environ.items() if k not in SCRUBBED_ENV and not k.startswith("GIT_")}
    env["PATH"] = f"{home / 'bin'}{os.pathsep}{tools}" if with_launcher else str(tools)
    env["PARROT_HOME"] = str(home)
    env["HOME"] = str(home / "user-home")
    (home / "user-home").mkdir(exist_ok=True)
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@x", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@x")
    return env


@pytest.fixture
def foreign_repo(tmp_path: Path) -> tuple[Path, Path]:
    """(working clone, bare origin) of an unrelated non-Python repo with one commit on main and dev."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", "-q", str(origin), str(repo)], check=True, capture_output=True)
    (repo / "README.md").write_text("# not a python project\n")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-qm", "init")
    _git(repo, "push", "-q", "-u", "origin", "main")
    _git(repo, "push", "-q", "origin", "main:dev")
    return repo, origin


def test_parrot_resolves_to_managed_install(
    managed_home: Path, tools_dir: Path, foreign_repo: tuple[Path, Path]
) -> None:
    repo, _ = foreign_repo
    env = _env(managed_home, tools_dir)
    which = subprocess.run(
        ["bash", "-c", "command -v parrot"], cwd=repo, env=env, capture_output=True, text=True, check=True
    )
    assert Path(which.stdout.strip()).resolve() == (managed_home / "venv/bin/parrot").resolve()
    env_out = subprocess.run(
        ["parrot", "self", "env"], cwd=repo, env=env, capture_output=True, text=True, check=True
    ).stdout
    assert str(managed_home / "venv") in env_out and "rule: managed" in env_out  # TASK-4080 `self env` format


# --------------------------------------------------------------------------
# every documented helper invocation
# --------------------------------------------------------------------------


def _sdd_argv(module: str, *argv: str) -> list[str]:
    """``parrot sdd <noun> <verb> *argv`` for the (prefix-free) VERBS row of ``module``."""
    for noun, verbs in VERBS.items():
        for verb, (mod, prefix, _) in verbs.items():
            if mod == module and not prefix:
                return ["parrot", "sdd", noun, verb, *argv]
    raise KeyError(module)


def _collect_invocations(repo: Path) -> set[tuple[str, str, str]]:
    """``(noun, verb, argv text)`` for every ``parrot sdd <noun> <verb>`` helper form in every host's installed text."""
    texts = "\n".join(
        p.read_text(encoding="utf-8")
        for d in INSTALLED_DIRS
        if (repo / d).is_dir()
        for p in sorted((repo / d).rglob("*"))
        if p.is_file() and p.suffix in {".md", ".toml"}
    )
    texts = CONTINUATION_RE.sub(" ", texts)
    assert "python -m parrot.sdd.scripts" not in texts, "Q1: shipped markdown must use `parrot sdd <noun> <verb>`"
    return {
        (m.group(1), m.group(2), SHELL_CUT_RE.split(m.group(3), maxsplit=1)[0].rstrip(")").strip())
        for m in INVOCATION_RE.finditer(texts)
        if m.group(1) not in NON_HELPER_NOUNS
    }


def _argv_for(name: str, argv: str, scenario: Scenario, clone: Path) -> list[str]:
    """Substitute placeholders and shell variables, drop optional groups/comments; ``--help`` for prose."""
    if not argv or argv in scenario.prose:
        return ["--help"]
    argv = REDIRECT_RE.sub("", argv)
    argv = COMMENT_RE.sub("", argv)
    argv = OPTIONAL_RE.sub("", argv)
    head = _git(clone, "rev-parse", "HEAD")
    values = {**COMMON, **scenario.placeholders}
    for key in sorted(values, key=len, reverse=True):
        argv = argv.replace(key, values[key].replace("<repo>", str(clone)).replace("<head>", head))
    argv = argv.replace(" ...", "").strip()
    tokens = [t for t in shlex.split(argv) if t not in scenario.drop_flags]
    unresolved = [t for t in tokens if re.search(r"[<$]|\.\.\.", t)]
    assert not unresolved, f"{name}: unresolved placeholder(s) {unresolved} in documented argv {argv!r}"
    return tokens


def _install_all_hosts(repo: Path, env: dict[str, str]) -> str:
    """Install every host into ``repo`` and commit; return the installer's stdout (its action lines)."""
    result = subprocess.run(
        ["parrot", "sdd", "install", "--host", "claude", "--host", "codex", "--host", "google"],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    _commit_push(repo, "sdd: install")
    return result.stdout


def test_non_helper_nouns_are_the_commands_without_a_verbs_row() -> None:
    """The skipped nouns cover the installer verbs and every re-mounted group, lazy ones included (issue:1cd256d1b85c).

    No wheel is built: this reads the `parrot sdd` command registry only.
    """
    assert {"install", "uninstall", "status", "ledger", "launch", "experts"} <= NON_HELPER_NOUNS
    assert NON_HELPER_NOUNS.isdisjoint(VERBS)


def test_install_then_every_documented_helper_invocation(
    managed_home: Path, tools_dir: Path, foreign_repo: tuple[Path, Path], tmp_path: Path
) -> None:
    repo, origin = foreign_repo
    env = _env(managed_home, tools_dir)
    _install_all_hosts(repo, env)
    invocations = _collect_invocations(repo)
    assert invocations, "no `parrot sdd <noun> <verb>` invocations found - rewrite missing?"
    # Cover both privacy modes independently of the commands found in the packaged docs.
    invocations.update({("closeout", "check-privacy", "--staged"), ("closeout", "check-privacy", "--base <ref>")})
    unknown = sorted({(n, v) for n, v, _ in invocations if v not in VERBS.get(n, {})})
    assert not unknown, f"documented (noun, verb) pairs that are not in parrot.sdd.cli.VERBS: {unknown}"
    helpers = {VERBS[n][v][0] for n, v, _ in invocations}
    missing = sorted(helpers - set(SCENARIOS))
    assert not missing, f"helpers documented but without a C3 scenario: {missing}"
    failures: list[str] = []
    for i, (noun, verb, rest) in enumerate(sorted(invocations)):
        name, prefix, _help = VERBS[noun][verb]
        documented = " ".join([*prefix, rest]).strip()  # scenarios are keyed on the helper's own argv (prefix included)
        scenario = SCENARIOS[name]
        clone = tmp_path / f"scenario-{i}-{name}"
        # isolated state: a private bare copy of the origin per invocation (reserve_ids pushes to it)
        private_origin = tmp_path / f"origin-{i}.git"
        subprocess.run(
            ["git", "clone", "-q", "--bare", str(origin), str(private_origin)], check=True, capture_output=True
        )
        subprocess.run(["git", "clone", "-q", str(private_origin), str(clone)], check=True, capture_output=True)
        for d in INSTALLED_DIRS:
            if (repo / d).is_dir():
                shutil.copytree(repo / d, clone / d, dirs_exist_ok=True)
        scenario.prepare(clone)
        try:
            argv = _argv_for(name, documented, scenario, clone)
        except AssertionError as exc:
            failures.append(str(exc))
            continue
        stdin = scenario.stdin(clone) if scenario.stdin else None
        verb_argv = argv if argv == ["--help"] else argv[len(prefix) :]  # the verb injects its own prefix
        result = subprocess.run(
            ["parrot", "sdd", noun, verb, *verb_argv],
            cwd=clone,
            env={**env, **scenario.env},
            input=stdin,
            capture_output=True,
            text=True,
        )
        expected = (
            scenario.expect_exit if argv != ["--help"] else (0, 1, 2)
        )  # prose forms: dispatch + load only (some helpers hand-parse argv and print usage with 1)
        problems = []
        if result.returncode not in expected:
            problems.append(f"exit {result.returncode} not in {expected}")
        if "Traceback" in result.stderr:
            problems.append("traceback on stderr")
        if scenario.expect_stdout and argv != ["--help"] and scenario.expect_stdout not in result.stdout:
            problems.append(f"stdout lacks {scenario.expect_stdout!r}")
        output = result.stdout + result.stderr
        if argv != ["--help"] and (refused := [text for text in scenario.forbidden if text in output]):
            problems.append(f"invalid invocation: {refused}")
        if scenario.expect_silent and argv != ["--help"] and result.stdout:
            problems.append(f"stdout is not silent: {result.stdout[-400:]}")
        if problems:
            failures.append(
                f"{name} {documented!r} -> {argv}: {'; '.join(problems)}\n  stdout: {result.stdout[-400:]}\n"
                f"  stderr: {result.stderr[-600:]}"
            )
    assert not failures, f"{len(failures)}/{len(invocations)} documented invocation(s) failed:\n" + "\n".join(failures)


def test_installed_wheel_runs_every_closure_action(
    managed_home: Path, tools_dir: Path, foreign_repo: tuple[Path, Path]
) -> None:
    """Exercise closure actions against a real ledger and local remote through the installed CLI."""
    repo, _ = foreign_repo
    env = _env(managed_home, tools_dir)
    env.pop("PARROT_SDD_SANDBOX_BACKEND", None)  # binding, preparation and release are host actions
    _install_all_hosts(repo, env)
    _git(repo, "checkout", "-q", "-B", "dev")
    _git(repo, "push", "-q", "-f", "origin", "dev")
    worktree = repo.parent / "fix-worktree"
    _git(repo, "worktree", "add", "-q", str(worktree), "-b", "fix")
    (worktree / "NOTES.md").write_text("fixed\n", encoding="utf-8")
    _git(worktree, "add", "NOTES.md")
    _git(worktree, "commit", "-qm", "fix")
    head = _git(worktree, "rev-parse", "HEAD")
    inputs = repo.parent / "inputs"
    inputs.mkdir()

    def write(name: str, payload: dict[str, object]) -> str:
        (inputs / name).write_text(json.dumps(payload), encoding="utf-8")
        return str(inputs / name)

    def run(*argv: str) -> subprocess.CompletedProcess:
        return subprocess.run(list(argv), cwd=repo, env=env, capture_output=True, text=True, timeout=180)

    def closure(expected: tuple[int, ...], action: str, *argv: str) -> dict:
        result = run("parrot", "sdd", "closeout", "resolve-issues", "--action", action, *argv)
        assert result.returncode in expected, (action, result.stdout[-600:], result.stderr[-600:])
        assert "Traceback" not in result.stderr, (action, result.stderr[-600:])
        return json.loads(result.stdout[result.stdout.index("{") :])

    opened = run(
        "wikitoolkit", "ledger", "open", "--kind", "bug", "--severity", "low",
        "--discovered-from", "session:wheel", "--title", "synthetic", "--body", "synthetic",
    )  # fmt: skip
    found = re.search(r"issue:[0-9a-f]{12}", opened.stdout)
    assert found, (opened.stdout, opened.stderr)
    issue = found.group(0)

    def claim() -> dict:
        """Claim the issue under this process and verify the installed CLI's recorded binding."""
        path = inputs / "binding.json"
        path.unlink(missing_ok=True)
        result = closure(
            (0,), "claim", "--root", str(repo), "--issue", issue, "--actor", _ACTOR,
            "--execution-key", f"inline:{_INLINE_RUN}", "--supervisor-pid", str(os.getpid()),
            "--binding-file", str(path),
        )  # fmt: skip
        binding = result["binding"]
        assert json.loads(path.read_text(encoding="utf-8")) == binding
        audit = closure((0, 4), "audit-claims", "--root", str(repo))
        row = next(a for a in audit["audits"] if a["issue_id"] == issue)
        assert row["expectation"] == binding["expectation"]
        assert row["binding"] == binding
        return binding["expectation"]

    def release(expected: tuple[int, ...], expectation: dict, *extra: str) -> dict:
        return closure(
            expected, "release-claim", "--root", str(repo), "--issue", issue,
            "--expected-revision", expectation["lifecycle_event_id"], "--reason", "cancelled", *extra,
        )  # fmt: skip

    expectation = claim()
    refused = release((2,), expectation, "--owner-binding", str(inputs / "binding.json"), "--reviewed-orphan")
    assert "mutually exclusive" in refused["error"]
    release((0,), expectation, "--owner-binding", str(inputs / "binding.json"))

    expectation = claim()
    index = _inline_header(worktree, _ACTOR, [issue])
    where = ("--worktree", str(worktree), "--index", index)
    closure((0,), "plan", *where, "--base", "origin/dev")
    resolution = {
        "issue_id": issue,
        "outcome": "resolved",
        "reason": "Fixed in NOTES.md.",
        "task_ids": [],
        "commit_shas": [head],
        "resolution_files": ["NOTES.md"],
    }
    closure((0,), "record-resolution", *where, "--resolution-file", write("resolution.json", resolution))
    blob = _git(worktree, "rev-parse", f"{head}:NOTES.md")
    validation = write("validation.json", _docs_validation(worktree, head, {"NOTES.md": blob}))
    prepare = (*where, "--base", "origin/dev", "--validation-file", validation)

    operation = closure((0,), "prepare", *prepare)["operation_id"]
    closure((4,), "confirm", "--root", str(repo), "--operation", operation)
    closure((4,), "retry", "--root", str(repo))
    closure((4,), "status", "--root", str(repo))
    assert release((3,), expectation, "--owner-binding", str(inputs / "binding.json"))["detail"] == "closure_pending"
    closure((0,), "supersede", "--root", str(repo), "--operation", operation, "--reason", "abandoned")
    release((0,), expectation, "--owner-binding", str(inputs / "binding.json"))

    # A fresh claim goes all the way: prepared, integrated, then closed exactly once.
    claim()
    operation = closure((0,), "prepare", *prepare)["operation_id"]
    _git(repo, "merge", "-q", "--ff-only", "fix")
    _git(repo, "push", "-q", "origin", "dev")
    confirmed = closure((0, 4), "confirm", "--root", str(repo), "--operation", operation)
    assert confirmed["integration_sha"] == head and confirmed["issue_results"][issue] == "applied", confirmed
    again = closure((0, 4), "confirm", "--root", str(repo), "--operation", operation)
    assert again["event_ids"] == confirmed["event_ids"]


def test_installed_privacy_propagates_exit_codes(
    managed_home: Path, tools_dir: Path, foreign_repo: tuple[Path, Path]
) -> None:
    """The installed guard propagates staged findings, published findings and Git inspection failures."""
    repo, _ = foreign_repo
    env = {**_env(managed_home, tools_dir), **SCENARIOS["check_sdd_privacy"].env}
    path = repo / "artifacts/private/synthetic.txt"
    path.parent.mkdir(parents=True)
    path.write_text("synthetic fixture\n", encoding="utf-8")
    _git(repo, "add", "-f", str(path.relative_to(repo)))

    def run(*argv: str) -> subprocess.CompletedProcess[str]:
        """Run the wheel's privacy verb and verify it exits without a traceback."""
        result = subprocess.run(
            ["parrot", "sdd", "closeout", "check-privacy", *argv], cwd=repo, env=env, capture_output=True, text=True
        )
        assert "Traceback" not in result.stderr, result.stderr
        return result

    staged = run("--staged")
    assert staged.returncode == 1 and "kind=private-path" in staged.stderr, staged.stderr
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "commit", "-qm", "add synthetic fixture")
    published = run("--base", base)
    assert published.returncode == 1 and "kind=private-path" in published.stderr, published.stderr
    invalid = run("--base", "refs/heads/nonexistent")
    assert invalid.returncode == 2, invalid.stderr


def test_installed_hook_denies_shared_environment_write(
    managed_home: Path, tools_dir: Path, foreign_repo: tuple[Path, Path]
) -> None:
    """C16 (proposal step 6): the hook command as installed in the sdd-coder / sdd-worker frontmatter still
    denies a shared-environment write in a foreign repo, with only $PARROT_HOME/bin + allowlisted tools on PATH."""
    repo, _ = foreign_repo
    env = _env(managed_home, tools_dir)
    subprocess.run(["parrot", "sdd", "install", "--host", "claude"], cwd=repo, env=env, check=True, capture_output=True)
    for agent in ("sdd-coder", "sdd-worker"):
        front = (repo / ".claude/agents" / f"{agent}.md").read_text(encoding="utf-8").split("---", 2)[1]
        line = next(ln for ln in front.splitlines() if "worktree guard --hook" in ln)
        command = line.split("command:", 1)[1].strip().strip("'")
        assert command == GUARD_LINE, command  # managed launcher on PATH → the bare form
        denied = {
            "cwd": str(repo),
            "tool_name": "Write",
            "tool_input": {"file_path": str(managed_home / "venv" / "x.py")},
        }
        result = subprocess.run(
            ["bash", "-c", command], cwd=repo, env=env, input=json.dumps(denied), capture_output=True, text=True
        )
        decision = json.loads(result.stdout)["hookSpecificOutput"].get("permissionDecision")
        assert decision == "deny", f"{agent}: {result.stdout}\n{result.stderr}"
        allowed = {"cwd": str(repo), "tool_name": "Write", "tool_input": {"file_path": str(repo / "README.md")}}
        result = subprocess.run(
            ["bash", "-c", command], cwd=repo, env=env, input=json.dumps(allowed), capture_output=True, text=True
        )
        assert json.loads(result.stdout)["hookSpecificOutput"].get("permissionDecision") is None, result.stdout


def test_installed_hook_project_venv_only(
    wheel: Path, tools_dir: Path, foreign_repo: tuple[Path, Path], tmp_path: Path
) -> None:
    """C25: ai-parrot lives ONLY in ``<repo>/.venv`` (no managed launcher on PATH). Since FEAT-1043 (AC2) the install
    writes the bare, portable guard hook there, and with that venv active the installed command still denies a
    shared-environment write."""
    repo, _ = foreign_repo
    venv = repo / ".venv"
    subprocess.run(["uv", "venv", str(venv), "--python", _python_for(wheel)], check=True, capture_output=True)
    subprocess.run(
        ["uv", "pip", "install", "--python", str(venv / "bin/python"), str(wheel)], check=True, capture_output=True
    )
    home = tmp_path / "no-managed-home"
    home.mkdir()
    env = _env(home, tools_dir, with_launcher=False)
    subprocess.run(
        [str(venv / "bin/parrot"), "sdd", "install", "--host", "claude"],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
    )
    front = (repo / ".claude/agents/sdd-worker.md").read_text(encoding="utf-8").split("---", 2)[1]
    line = next(ln for ln in front.splitlines() if "worktree guard --hook" in ln)
    command = line.split("command:", 1)[1].strip()
    command = command[1:-1].replace("''", "'") if command.startswith("'") else command
    assert command == GUARD_LINE, command
    active = {**env, "PATH": f"{venv / 'bin'}{os.pathsep}{env['PATH']}", "VIRTUAL_ENV": str(venv)}
    denied = {"cwd": str(repo), "tool_name": "Write", "tool_input": {"file_path": str(venv / "x.py")}}
    result = subprocess.run(
        ["sh", "-c", command], cwd=repo, env=active, input=json.dumps(denied), capture_output=True, text=True
    )
    decision = json.loads(result.stdout)["hookSpecificOutput"].get("permissionDecision")
    assert decision == "deny", f"{result.stdout}\n{result.stderr}"


def test_c21_test_step_outcomes(managed_home: Path, tools_dir: Path, foreign_repo: tuple[Path, Path]) -> None:
    """rev 0.5 C21 ("C3 pins each step's outcome"): the FEAT-699 helpers behave as pinned in a foreign repo."""
    repo, _ = foreign_repo
    env = _env(managed_home, tools_dir)
    subprocess.run(["parrot", "sdd", "install", "--host", "claude"], cwd=repo, env=env, check=True, capture_output=True)
    _seed_feature(repo)
    index = f"sdd/tasks/index/{SLUG}.json"

    def run(*argv: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(_sdd_argv(*argv), cwd=repo, env=env, capture_output=True, text=True)

    fallback = run("cache_test_contract", "--spec", f"sdd/specs/{SLUG}.spec.md", "--index", index)
    assert (fallback.returncode, fallback.stdout.strip()) == (0, "fallback"), fallback.stderr
    no_section = run("cache_test_contract", "--spec", f"sdd/specs/{SLUG}-nosection.spec.md", "--index", index)
    assert no_section.returncode == 2 and "Traceback" not in no_section.stderr
    decide = run("test_report", "decide-rerun", "--index", index)
    assert (decide.returncode, decide.stdout.strip()) == (0, "rerun"), decide.stderr
    assert run("test_report", "render", "--index", index).returncode == 0
    nothing = run("select_tests", "--tier", "task", "--worktree", str(repo))
    assert nothing.returncode == 2 and "Traceback" not in nothing.stderr, nothing.stderr
    # D2: `--run` with the declared `pytest` absent from the foreign repo's PATH is a one-line refusal.
    no_runner = run(
        "select_tests",
        "--tier",
        "merge",
        "--base",
        "origin/dev",
        "--worktree",
        str(repo),
        "--task-file",
        "sdd/tasks/active/TASK-001-demo-task.md",
        "--run",
    )
    assert no_runner.returncode == 1 and "Traceback" not in no_runner.stderr, no_runner.stderr
    assert "not run" in no_runner.stderr and "test_command" in no_runner.stderr, no_runner.stderr


def test_c23_codex_install_writes_ledger_gitattributes_and_hooks(
    managed_home: Path, tools_dir: Path, foreign_repo: tuple[Path, Path]
) -> None:
    """rev 0.5 C23 done-when: after `parrot sdd install --host codex` the foreign repo has the block and the hooks."""
    repo, _ = foreign_repo
    env = _env(managed_home, tools_dir)
    subprocess.run(["parrot", "sdd", "install", "--host", "codex"], cwd=repo, env=env, check=True, capture_output=True)
    attributes = (repo / ".gitattributes").read_text(encoding="utf-8")
    assert "sdd/ledger/events.jsonl merge=union" in attributes
    assert "sdd/ledger/archive/*.jsonl merge=union" in attributes
    for event in ("pre-commit", "post-merge", "post-checkout", "post-rewrite"):
        assert "# >>> parrot-ledger >>>" in (repo / ".git/hooks" / event).read_text(encoding="utf-8")


def test_wheel_only_procedure(managed_home: Path, tools_dir: Path, foreign_repo: tuple[Path, Path]) -> None:
    """FEAT-891: the wheel installs and runs the procedure graph in a foreign repository."""
    repo, _ = foreign_repo
    env = _env(managed_home, tools_dir)
    installed = _install_all_hosts(repo, env)
    assert (repo / "sdd/procedures/sdd-workflow.yaml").is_file()
    # The installer never fails on the derived plane; it reports `procedure index: skipped (<reason>)` instead.
    reason = next(
        (line.strip() for line in installed.splitlines() if "procedure index" in line), "no procedure-index line"
    )
    assert (repo / ".parrot/procedure/procedures.json").is_file(), reason
    for argv, expected in ((["check"], 0), (["next", "--no-remote"], 0), (["list"], 0)):
        result = subprocess.run(
            ["parrot", "sdd", "procedure", *argv], cwd=repo, env=env, capture_output=True, text=True
        )
        assert result.returncode == expected, f"{argv}: {result.stdout[-400:]}\n{result.stderr[-600:]}"
        assert "Traceback" not in result.stderr, result.stderr[-600:]
