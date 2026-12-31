"""Which SDD paths the repository's own .gitignore keeps out of git, and which contracts it must keep in."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from parrot.sdd.e2e_plan import e2e_plan_path
from parrot.sdd.installer import GITIGNORE_BLOCK
from parrot.sdd.scripts.worktree_environment import research_dirs, research_root

ROOT = Path(__file__).resolve().parents[4]


def _ignored(rel: str) -> bool:
    return subprocess.run(["git", "check-ignore", "-q", "--no-index", rel], cwd=ROOT, check=False).returncode == 0


@pytest.mark.parametrize(
    "rel",
    ["sdd/state/FEAT-1/source.md", "sdd/state/FEAT-1/e2e/latest.json", "sdd/state/.intake/x/intake.json"],
)
def test_research_state_is_ignored(rel: str) -> None:
    """Research and generated evidence never reach a commit."""
    assert _ignored(rel)


@pytest.mark.parametrize(
    "rel",
    ["sdd/state/jira-auto/spec/x.json", "sdd/state/jira-auto-deferred/FEAT-1.json", "sdd/tasks/e2e/x.md"],
)
def test_contracts_are_tracked(rel: str) -> None:
    """Jira intents and E2E plans are read back from git, so a plain ``git add`` must accept them."""
    assert not _ignored(rel)


@pytest.mark.parametrize("policy", ["repository", "installer"])
def test_scratch_is_local_and_ignored(tmp_path: Path, policy: str) -> None:
    """Removing a linked checkout loses scratch but leaves a usable shared checkpoint."""
    primary = tmp_path / "primary"
    linked = tmp_path / "linked"
    primary.mkdir()

    def git(checkout: Path, *args: str) -> None:
        """Run Git against the synthetic repository with no user ignore file."""
        subprocess.run(
            ["git", "-c", "core.excludesFile=/dev/null", "-c", "core.hooksPath=/dev/null", *args],
            cwd=checkout,
            capture_output=True,
            check=True,
            timeout=15,
        )

    rules = GITIGNORE_BLOCK if policy == "installer" else (ROOT / ".gitignore").read_text(encoding="utf-8")
    git(primary, "init")
    (primary / ".gitignore").write_text(rules, encoding="utf-8")
    git(primary, "add", ".gitignore")
    git(primary, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-m", "ignore rules")
    git(primary, "worktree", "add", "--detach", str(linked))

    shared = primary / ".parrot" / "research"
    assert research_dirs(linked, primary / ".git") == (shared,)
    assert research_root(primary) == research_root(linked) == shared
    checkpoint = shared / "FEAT-7" / "state.json"
    checkpoint.parent.mkdir()
    checkpoint.write_text("{}", encoding="utf-8")
    scratch = Path("artifacts") / "private" / "run-7" / "draft.txt"
    (linked / scratch).parent.mkdir(parents=True)
    (linked / scratch).write_text("discard", encoding="utf-8")
    for checkout in (primary, linked):
        for relative in (scratch, checkpoint.relative_to(primary), Path(".parrot/private-terms.txt")):
            git(checkout, "check-ignore", "-q", "--", str(relative))
    assert not (primary / scratch).exists()
    git(primary, "worktree", "remove", str(linked))
    assert not linked.exists()
    assert (research_root(primary) / "FEAT-7" / "state.json").read_text(encoding="utf-8") == "{}"


def test_flow_documents_do_not_write_state() -> None:
    """Check public staging and private destinations in all shipped host instructions."""
    assets = ROOT / "packages/ai-parrot/src/parrot/sdd/_assets"
    pairs: list[tuple[Path, Path]] = []
    for command in ("proposal", "spec", "brief"):
        for relative in (
            f".claude/commands/sdd-{command}.md",
            f".agent/workflows/sdd-{command}.md",
            f".agents/skills/sdd-{command}/SKILL.md",
        ):
            pairs.append((ROOT / relative, assets / relative.removeprefix(".")))
    for template in (
        "proposal.md",
        "spec.md",
        "task.md",
        "intake.procedure.md",
        "intake.schema.json",
        "state.schema.json",
    ):
        pairs.append((ROOT / "sdd/templates" / template, assets / "sdd/sdd_templates" / template))

    private = (
        ".parrot/" + "research",
        "artifacts/" + "private",
        "private-terms.txt",
        "$RESEARCH",
        "$STATE_DIR",
        "$SCRATCH",
        "$STAGE",
        "$DR",
        "$PROMOTED",
        "$CONTRIB",
        "$INTAKE",
    )
    for source, packaged in pairs:
        assert source.read_bytes() == packaged.read_bytes(), source
        text = source.read_text(encoding="utf-8")
        assert not _has_unpublished_state_reference(text.replace("sdd/" + "state.schema.json", "")), source
        if source.is_relative_to(ROOT / "sdd/templates"):
            if source.name in ("proposal.md", "spec.md", "task.md"):
                assert "A local research path is optional audit information" in text, source
            else:
                assert ".parrot/" + "research" in text, source
        else:
            assert "--path-format=absolute --git-common-dir" in text, source
            assert "check-ignore" in text and "ls-files" in text, source
        for line in text.replace("\\\n", " ").splitlines():
            lower = line.lower()
            if (
                "git add " in lower
                or ("git -c " in lower and " add " in lower)
                or any(phrase in lower for phrase in ("expected:", "expected staged", "stage only", "- stage `"))
            ):
                assert not any(token in line.replace("${", "$") for token in private), (source, line)


def test_spike_requires_explicit_cases(tmp_path: Path) -> None:
    """Missing input is a usage error and synthetic data needs no backend."""
    argv = [sys.executable, str(ROOT / "scripts/spikes/tool_call_delegate_spike.py")]
    missing = subprocess.run(argv, cwd=tmp_path, capture_output=True, text=True, check=False, timeout=15)
    assert missing.returncode == 2, missing.stderr
    assert "--cases" in missing.stderr
    assert "Traceback" not in missing.stderr

    cases_path = tmp_path / "cases.jsonl"
    cases_path.write_text(
        '{"id":"one","instruction":"Echo hi","tools":[{"name":"echo","parameters":{"type":"object",'
        '"properties":{"text":{"type":"string"}}}}],"expected":{"name":"echo","arguments":{"text":"hi"}}}\n'
        '{"id":"two","instruction":"What time is it?","tools":[],"expected":null}\n',
        encoding="utf-8",
    )
    supplied = subprocess.run(
        [*argv, "--cases", cases_path.name], cwd=tmp_path, capture_output=True, text=True, check=False, timeout=15
    )
    assert supplied.returncode == 0, supplied.stderr
    assert "loaded 2 cases" in supplied.stderr


@pytest.mark.parametrize("spec", ["sdd/specs/my-feature.spec.md", Path("/repo/sdd/specs/my-feature.spec.md")])
def test_e2e_plan_path_uses_the_spec_slug(spec: Path | str) -> None:
    """Relative and absolute specs name the same plan inside the given worktree."""
    assert e2e_plan_path(Path("/wt"), spec) == Path("/wt/sdd/tasks/e2e/my-feature.md")


def test_e2e_plan_path_keeps_dots_in_the_slug() -> None:
    """Only the ``.spec.md`` suffix is dropped."""
    assert e2e_plan_path(Path("/wt"), "sdd/specs/catalog-1.10.spec.md").name == "catalog-1.10.md"


def _has_unpublished_state_reference(text: str) -> bool:
    """Detect old research paths while allowing E2E output and Jira intents."""
    state_root = "sdd/" + "state"
    allowed_state_paths = ("/e2e/", "/jira-auto/", "/jira-auto-deferred/")
    for reference in text.split(state_root)[1:]:
        feature, _, subpath = reference.removeprefix("/").partition("/")
        if reference.startswith(allowed_state_paths) or (
            reference.startswith("/FEAT-") and feature[5:].isdigit() and subpath.startswith("e2e/")
        ):
            continue
        return True
    return False


def test_wiki_references_are_self_contained() -> None:
    """Check the affected wiki paths without reading ignored files."""
    research_root = ".parrot/" + "research"
    scratch_root = "artifacts/" + "private"
    # These code spans document storage locations for the reader's own runs.
    wiki_paths = {
        "wiki/bots/testing/agentic-e2e.md": (),
        "wiki/knowledge/graphindex/core-seams.md": (),
        "wiki/memory/agent-memory.md": (),
        "wiki/migration/feat-201-ai-parrot-embeddings.md": (),
        "wiki/outputs/a2ui-system-a-and-interactions.md": (),
        "wiki/sdd-tooling/dev_loop/antigravity-coder-seats.md": (
            f"{scratch_root}/<run-id>/",
            f"{research_root}/FEAT-966/",
        ),
        "wiki/sdd-tooling/dev_loop/claude-native-sandbox.md": (),
        "wiki/sdd-tooling/sdd/PLATFORM.md": (
            f"{research_root}/<FEAT-ID>/state.json",
            f"{research_root}/FEAT-071/",
        ),
        "wiki/sdd-tooling/sdd/expert-consult.md": (f"{research_root}/",),
        "wiki/stores/lancedb-offline-profile.md": (),
        "wiki/stores/lancedb-vector-store.md": (),
        "wiki/wiki/cheatsheet.md": (),
        "wiki/wiki/sqlite-ledger-concurrency.md": (),
    }
    offenders = []
    for relative_path, output_locations in wiki_paths.items():
        path = ROOT / relative_path
        try:
            if path.resolve() != path:
                offenders.append(relative_path)
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            offenders.append(relative_path)
            continue

        for location in output_locations:
            text = text.replace(f"`{location}`", "")
        if _has_unpublished_state_reference(text) or research_root in text or scratch_root in text:
            offenders.append(relative_path)

    if offenders:
        pytest.fail("\n".join(offenders), pytrace=False)


def test_source_references_are_self_contained() -> None:
    """Check the affected source paths without reading ignored files."""
    source_paths = (
        "packages/ai-parrot/src/parrot/memory/dynamics/fsrs.py",
        "packages/ai-parrot/src/parrot/auth/token_exchange.py",
        "packages/ai-parrot/src/parrot/bots/flows/plan/delegate/needle.py",
        "packages/ai-parrot/src/parrot/observability/examples/grafana-dashboards/parrot-usage-cost.json",
        "packages/ai-parrot-client-google/src/parrot/clients/google/budget.py",
        "packages/ai-parrot-client-google/src/parrot/clients/google/reel/profiles.py",
        "packages/ai-parrot-embeddings/src/parrot/stores/lancedb_concurrency.py",
        "packages/ai-parrot-embeddings/src/parrot/stores/lancedb_models.py",
        "packages/ai-parrot-embeddings/tests/test_lancedb_sdk_contract.py",
        "packages/ai-parrot-integrations/tests/integrations/msteams/test_msteams_auth_lane.py",
        "packages/ai-parrot/tests/memory/dynamics/spikes/s2_storage/__init__.py",
        "packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/REPORT.md",
        "packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/amendment.md",
        "packages/ai-parrot/tests/memory/dynamics/spikes/s3_attribution/test_s3_harness.py",
        "packages/ai-parrot/tests/outputs/a2ui/catalog/test_conformance_filterbar.py",
        "packages/ai-parrot/tests/repl_worker/test_cold_start.py",
        "packages/ai-parrot/tests/unit/bots/conftest.py",
        "packages/ai-parrot/tests/unit/observability/test_dashboard_contract.py",
        "packages/parrot-formdesigner/scripts/calibrate_voice_postprocessors.py",
        "examples/agents/a2ui/flex_synthetic_data.py",
        "examples/agents/a2ui/linked_e2e/README.md",
        "packages/ai-parrot/tests/sdd/test_state_tracking.py",
    )
    state_root = "sdd/" + "state"
    private_roots = (".parrot/" + "research/", "artifacts/" + "private/")
    offenders = []
    for relative_path in source_paths:
        path = ROOT / relative_path
        try:
            if path.resolve() != path:
                offenders.append(relative_path)
                continue
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            offenders.append(relative_path)
            continue

        if path == Path(__file__).resolve():
            for fixture in ("FEAT-1/source.md", ".intake/x/intake.json"):
                source = source.replace(f'"{state_root}/{fixture}"', "")

        if any(root in source for root in private_roots) or _has_unpublished_state_reference(source):
            offenders.append(relative_path)

    if offenders:
        pytest.fail("\n".join(offenders), pytrace=False)


def test_active_tasks_do_not_cite_state() -> None:
    """Active tasks must be readable from a fresh clone."""
    prefix = "sdd/" + "state/FEAT-"
    offenders = [
        path.relative_to(ROOT).as_posix()
        for path in sorted((ROOT / "sdd" / "tasks" / "active").rglob("*.md"))
        if prefix in path.read_text(encoding="utf-8")
    ]
    assert not offenders, offenders
