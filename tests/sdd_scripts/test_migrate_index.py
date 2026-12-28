"""Unit tests for ``scripts.sdd.migrate_index`` — FEAT-145 / TASK-995."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.sdd.migrate_index import main, migrate


@pytest.fixture
def monolith(tmp_path: Path) -> Path:
    """Synthetic monolith: current feature, two prior, FEAT-142 collision, one orphan."""
    src = tmp_path / "src.json"
    src.write_text(
        json.dumps(
            {
                "feature": "current-feature",
                "feature_id": "FEAT-100",
                "spec": "sdd/specs/current-feature.spec.md",
                "created_at": "2026-05-01T00:00:00+00:00",
                "previous_features": [
                    {
                        "feature": "prior-a",
                        "feature_id": "FEAT-099",
                        "spec": "sdd/specs/prior-a.spec.md",
                        "created_at": "2026-04-01T00:00:00+00:00",
                    },
                    {
                        "feature": "prior-b",
                        "feature_id": "FEAT-098",
                        "spec": "sdd/specs/prior-b.spec.md",
                        "created_at": "2026-03-01T00:00:00+00:00",
                    },
                    # Two distinct specs sharing FEAT-142 — must NOT collide on file name.
                    {
                        "feature": "feat142-alpha",
                        "feature_id": "FEAT-142",
                        "spec": "sdd/specs/feat142-alpha.spec.md",
                        "created_at": "2026-02-01T00:00:00+00:00",
                    },
                    {
                        "feature": "feat142-beta",
                        "feature_id": "FEAT-142",
                        "spec": "sdd/specs/feat142-beta.spec.md",
                        "created_at": "2026-02-15T00:00:00+00:00",
                    },
                ],
                "tasks": [
                    {"id": "TASK-001", "feature": "current-feature", "feature_id": "FEAT-100", "status": "pending"},
                    {"id": "TASK-002", "feature": "prior-a", "feature_id": "FEAT-099", "status": "done", "completed_at": "2026-04-15T00:00:00+00:00"},
                    {"id": "TASK-003", "feature": "prior-a", "feature_id": "FEAT-099", "status": "done", "completed_at": "2026-04-20T00:00:00+00:00"},
                    {"id": "TASK-004", "feature": "prior-b", "feature_id": "FEAT-098", "status": "done", "completed_at": "2026-03-15T00:00:00+00:00"},
                    {"id": "TASK-010", "feature": "feat142-alpha", "feature_id": "FEAT-142", "status": "done", "completed_at": "2026-02-10T00:00:00+00:00"},
                    {"id": "TASK-011", "feature": "feat142-beta", "feature_id": "FEAT-142", "status": "done", "completed_at": "2026-02-20T00:00:00+00:00"},
                    {"id": "TASK-099", "status": "pending"},  # orphan — no feature
                ],
            },
            indent=2,
        )
    )
    return src


def test_groups_by_feature_slug(monolith: Path, tmp_path: Path) -> None:
    """Each unique ``feature`` slug becomes its own per-spec file."""
    dest = tmp_path / "out"
    migrate(monolith, dest)
    assert (dest / "current-feature.json").exists()
    assert (dest / "prior-a.json").exists()
    assert (dest / "prior-b.json").exists()


def test_feat142_collision_split_by_slug(monolith: Path, tmp_path: Path) -> None:
    """Two specs sharing ``feature_id`` but with different slugs must NOT overwrite."""
    dest = tmp_path / "out"
    migrate(monolith, dest)
    assert (dest / "feat142-alpha.json").exists()
    assert (dest / "feat142-beta.json").exists()
    alpha = json.loads((dest / "feat142-alpha.json").read_text())
    beta = json.loads((dest / "feat142-beta.json").read_text())
    assert alpha["feature_id"] == "FEAT-142"
    assert beta["feature_id"] == "FEAT-142"
    assert alpha["spec"] != beta["spec"]


def test_orphans_routed_with_warning(monolith: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Tasks with no feature land in ``_orphans.json`` and emit stderr warnings."""
    dest = tmp_path / "out"
    migrate(monolith, dest)
    orph = json.loads((dest / "_orphans.json").read_text())
    assert orph["feature"] == "_orphans"
    assert orph["feature_id"] is None
    assert len(orph["tasks"]) == 1
    assert orph["tasks"][0]["id"] == "TASK-099"
    captured = capsys.readouterr()
    assert "TASK-099" in captured.err
    assert "_orphans.json" in captured.err


def test_idempotent(monolith: Path, tmp_path: Path) -> None:
    """Re-running on the same input must produce byte-identical output."""
    dest = tmp_path / "out"
    migrate(monolith, dest)
    first = {p.name: p.read_bytes() for p in dest.iterdir()}
    migrate(monolith, dest)
    second = {p.name: p.read_bytes() for p in dest.iterdir()}
    assert first == second


def test_does_not_modify_source(monolith: Path, tmp_path: Path) -> None:
    """Source monolith must be preserved byte-for-byte."""
    original = monolith.read_bytes()
    migrate(monolith, tmp_path / "out")
    assert monolith.read_bytes() == original


def test_completed_at_set_when_all_done(monolith: Path, tmp_path: Path) -> None:
    """``completed_at`` is the max of task timestamps when every task is done; else None."""
    dest = tmp_path / "out"
    migrate(monolith, dest)

    prior_a = json.loads((dest / "prior-a.json").read_text())
    # All prior-a tasks done; max completed_at is TASK-003's 2026-04-20
    assert prior_a["completed_at"] == "2026-04-20T00:00:00+00:00"

    current = json.loads((dest / "current-feature.json").read_text())
    # current-feature has a pending task — completed_at must be None
    assert current["completed_at"] is None


def test_dry_run_writes_nothing(monolith: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """``--dry-run`` keeps stderr warnings but writes no files."""
    dest = tmp_path / "out"
    migrate(monolith, dest, dry_run=True)
    assert not dest.exists()
    captured = capsys.readouterr()
    assert "TASK-099" in captured.err  # orphan warning still emitted


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _spec(root: Path, name: str, base: str | None) -> None:
    """Write sdd/specs/<name> with a frontmatter that declares ``base`` (or no base_branch at all)."""
    front = "---\ntype: feature\n" + (f"base_branch: {base}\n" if base else "") + "---\n# Spec\n"
    _write(root / "sdd" / "specs" / name, front)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Git-marked repo: .git/, sdd/config.json (base master), monolith with features alpha/beta and one orphan."""
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    _write(root / "sdd" / "config.json", json.dumps({"base_branch": "master", "hotfix_base": "main"}))
    _write(
        root / "sdd" / "tasks" / ".index.json",
        json.dumps(
            {
                "tasks": [
                    {"id": "TASK-001", "feature": "alpha", "feature_id": "FEAT-001", "status": "pending"},
                    {"id": "TASK-002", "feature": "beta", "feature_id": "FEAT-002", "status": "pending"},
                    {"id": "TASK-003", "status": "pending"},
                ]
            }
        ),
    )
    return root


def _header(root: Path, name: str) -> dict:
    return json.loads((root / "sdd" / "tasks" / "index" / name).read_text())


def _run(repo_root: Path, **kwargs: object) -> int:
    return migrate(repo_root / "sdd" / "tasks" / ".index.json", repo_root / "sdd" / "tasks" / "index", **kwargs)


def test_base_falls_back_to_config(repo: Path) -> None:
    """No spec file: header base is the configured `master`, spec null."""
    assert _run(repo) == 0
    alpha = _header(repo, "alpha.json")
    assert alpha["base_branch"] == "master"
    assert alpha["spec"] is None


def test_frontmatter_base_wins_over_config(repo: Path) -> None:
    """A spec declaring `base_branch: release` beats the configured `master`."""
    _spec(repo, "alpha.spec.md", "release")
    _run(repo)
    alpha = _header(repo, "alpha.json")
    assert alpha["base_branch"] == "release"
    assert alpha["spec"] == "sdd/specs/alpha.spec.md"


def test_exact_spec_match(repo: Path) -> None:
    """`sdd/specs/<slug>.spec.md` is linked; a frontmatter without base falls back to the config."""
    _spec(repo, "alpha.spec.md", None)
    _run(repo)
    alpha = _header(repo, "alpha.json")
    assert alpha["spec"] == "sdd/specs/alpha.spec.md"
    assert alpha["base_branch"] == "master"


def test_ticket_prefixed_spec_match(repo: Path) -> None:
    """A single ticket-prefixed spec is linked and its declared base is used."""
    _spec(repo, "NAV-10061-alpha.spec.md", "release")
    _run(repo)
    alpha = _header(repo, "alpha.json")
    assert alpha["spec"] == "sdd/specs/NAV-10061-alpha.spec.md"
    assert alpha["base_branch"] == "release"


def test_exact_match_preferred_over_ticket_prefix(repo: Path) -> None:
    """When both the exact and a ticket-prefixed spec exist, the exact one wins."""
    _spec(repo, "alpha.spec.md", "exact-base")
    _spec(repo, "NAV-10061-alpha.spec.md", "ticket-base")
    _run(repo)
    alpha = _header(repo, "alpha.json")
    assert alpha["spec"] == "sdd/specs/alpha.spec.md"
    assert alpha["base_branch"] == "exact-base"


def test_ambiguous_ticket_matches_stay_null(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Two ticket-prefixed matches leave spec null and the WARN names both files."""
    _spec(repo, "NAV-1-alpha.spec.md", "release")
    _spec(repo, "NAV-2-alpha.spec.md", "release")
    _run(repo)
    alpha = _header(repo, "alpha.json")
    assert alpha["spec"] is None
    assert alpha["base_branch"] == "master"
    err = capsys.readouterr().err
    assert "WARN: alpha: several specs match" in err
    assert "NAV-1-alpha.spec.md" in err
    assert "NAV-2-alpha.spec.md" in err


def test_bare_suffix_not_matched(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A bare `customer-<slug>.spec.md` never matches, and no WARN is printed."""
    _spec(repo, "customer-alpha.spec.md", "release")
    _run(repo)
    alpha = _header(repo, "alpha.json")
    assert alpha["spec"] is None
    assert alpha["base_branch"] == "master"
    assert "several specs match" not in capsys.readouterr().err


def test_declared_spec_kept(repo: Path) -> None:
    """A registry spec is kept even when another file would match; its frontmatter base is used."""
    source = repo / "sdd" / "tasks" / ".index.json"
    raw = json.loads(source.read_text())
    raw["previous_features"] = [
        {"feature": "alpha", "feature_id": "FEAT-001", "spec": "sdd/specs/legacy-alpha.spec.md", "created_at": None}
    ]
    source.write_text(json.dumps(raw))
    _spec(repo, "legacy-alpha.spec.md", "legacy-base")
    _spec(repo, "alpha.spec.md", "exact-base")
    _run(repo)
    alpha = _header(repo, "alpha.json")
    assert alpha["spec"] == "sdd/specs/legacy-alpha.spec.md"
    assert alpha["base_branch"] == "legacy-base"


def test_orphans_use_config_base(repo: Path) -> None:
    """`_orphans.json` carries the configured base."""
    _spec(repo, "alpha.spec.md", "release")
    _run(repo)
    orph = _header(repo, "_orphans.json")
    assert orph["base_branch"] == "master"
    assert orph["spec"] is None


def test_dry_run_prints_plan_lines(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """One PLAN line per planned file on stdout, orphans included; nothing written; WARNs on stderr."""
    _spec(repo, "NAV-7-beta.spec.md", "release")
    _run(repo, dry_run=True)
    assert not (repo / "sdd" / "tasks" / "index").exists()
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        "PLAN alpha.json: feature_id=FEAT-001 base_branch=master spec=null tasks=1",
        "PLAN beta.json: feature_id=FEAT-002 base_branch=release spec=sdd/specs/NAV-7-beta.spec.md tasks=1",
        "PLAN _orphans.json: feature_id=null base_branch=master spec=null tasks=1",
    ]
    assert "PLAN" not in captured.err
    assert "TASK-003" in captured.err
    assert "WARN" not in captured.out


def test_idempotent_with_root(repo: Path) -> None:
    """Two runs with an explicit root produce byte-identical files."""
    _spec(repo, "alpha.spec.md", "release")
    dest = repo / "sdd" / "tasks" / "index"
    _run(repo, root=repo)
    first = {p.name: p.read_bytes() for p in dest.iterdir()}
    _run(repo, root=repo)
    second = {p.name: p.read_bytes() for p in dest.iterdir()}
    assert first == second
    assert set(first) == {"alpha.json", "beta.json", "_orphans.json"}


def test_outside_repo_ignores_cwd_repo(
    repo: Path, monolith: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Source outside any repository, cwd in a repo configured `master`: header base stays `dev`."""
    monkeypatch.chdir(repo)
    dest = tmp_path / "out"
    migrate(monolith, dest)
    assert json.loads((dest / "prior-a.json").read_text())["base_branch"] == "dev"
    assert json.loads((dest / "_orphans.json").read_text())["base_branch"] == "dev"


def test_invalid_config_aborts_before_writing(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """An invalid config raises SddConfigError before writing; main() prints ERROR and returns 2."""
    from parrot.sdd.config import SddConfigError

    _write(repo / "sdd" / "config.json", json.dumps({"base_branch": "master", "unknown_key": 1}))
    dest = repo / "sdd" / "tasks" / "index"
    with pytest.raises(SddConfigError):
        _run(repo)
    assert not dest.exists()
    capsys.readouterr()
    code = main(["--source", str(repo / "sdd" / "tasks" / ".index.json"), "--dest", str(dest)])
    assert code == 2
    assert "ERROR:" in capsys.readouterr().err
    assert not dest.exists()


def test_main_root_flag(repo: Path, tmp_path: Path) -> None:
    """`--root` overrides discovery: a source outside the repo still gets the repo's base."""
    outside = tmp_path / "elsewhere" / "index.json"
    _write(outside, (repo / "sdd" / "tasks" / ".index.json").read_text())
    dest = tmp_path / "elsewhere" / "out"
    assert main(["--source", str(outside), "--dest", str(dest), "--root", str(repo)]) == 0
    assert json.loads((dest / "alpha.json").read_text())["base_branch"] == "master"
    assert json.loads((dest / "_orphans.json").read_text())["base_branch"] == "master"
