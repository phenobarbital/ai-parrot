"""Contract tests for generate writes missing targets and records hashes."""

import json
import subprocess
from pathlib import Path

import pytest
from hashlib import sha256
from parrot.flows.conventions import load_project_conventions
from parrot.sdd.installer import RECEIPT_PATH, _assets_root, load_receipt, _save_receipt
from parrot.sdd.conventions.detect import StackProfile
from parrot.sdd.conventions.generate import (
    INDEX_TARGET,
    SEED_TARGET,
    STANDING_DIR,
    _apply_conventions,
    _plan_conventions,
    generate_conventions,
    plan_conventions,
    prefill_seed,
)

AGENT = ".agent/rules/codebase-conventions.md"
CLAUDE = ".claude/rules/codebase-conventions.md"
HOSTS = ("claude",)
RULE = "Run pytest through the project venv."
EDITED = "# Hand edit by a developer\n"


def _digest(data: bytes) -> str:
    """Return the sha256 hex digest the receipt stores."""
    return sha256(data).hexdigest()


def _repo(tmp_path: Path, *, python: bool = False) -> Path:
    """Create an isolated Git checkout; ``python`` adds signals that select the packaged python pack."""
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    if python:
        (root / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
        (root / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    return root


def _note(
    root: Path,
    note_id: str = "use-pytest",
    rule: str = RULE,
    *,
    status: str = "active",
    body: str = "",
) -> None:
    """Write one standing note, replacing any earlier file with the same id."""
    notes = root / STANDING_DIR / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    text = f"---\nid: {note_id}\nrule: '{rule}'\nsection: Testing\nstatus: {status}\n---\n{body}"
    (notes / f"{note_id}.md").write_text(text, encoding="utf-8")


def test_generate_writes_missing_targets_and_records_hashes(tmp_path: Path) -> None:
    """Generate writes missing targets and records hashes."""
    root = _repo(tmp_path, python=True)
    _note(root)
    receipt = load_receipt(root)

    rendered, packs, _, _ = plan_conventions(root, HOSTS, receipt, user_packs=None)
    lines = generate_conventions(root, HOSTS, receipt, user_packs=None)

    expected = rendered.encode("utf-8")
    for target in (AGENT, CLAUDE):
        assert (root / target).read_bytes() == expected
        assert receipt["generated"][target] == _digest(expected)
        assert _outcome(lines, "generate", target)
    assert packs, "the python fixture should select at least one packaged pack"
    assert receipt["packs"] == {pack.name: {"version": pack.version, "origin": pack.origin} for pack in packs}
    assert (root / INDEX_TARGET).is_file()
    assert INDEX_TARGET not in receipt["generated"]


def test_generate_refreshes_unedited_file(tmp_path: Path) -> None:
    """Generate refreshes unedited file."""
    root = _repo(tmp_path)
    _note(root)
    receipt = load_receipt(root)
    generate_conventions(root, HOSTS, receipt, user_packs=None)
    first = receipt["generated"][AGENT]

    _note(root, rule="Run ruff before every commit.")
    lines = generate_conventions(root, HOSTS, receipt, user_packs=None)

    rewritten = (root / AGENT).read_bytes()
    assert b"Run ruff before every commit." in rewritten
    assert receipt["generated"][AGENT] == _digest(rewritten) != first
    assert _outcome(lines, "generate", AGENT)


def test_generate_skips_edited_file_with_warning(tmp_path: Path) -> None:
    """Generate skips edited file with warning."""
    root = _repo(tmp_path)
    _note(root)
    receipt = load_receipt(root)
    generate_conventions(root, HOSTS, receipt, user_packs=None)
    recorded = receipt["generated"][AGENT]
    (root / AGENT).write_bytes(EDITED.encode("utf-8"))

    _note(root, rule="Run ruff before every commit.")
    lines = generate_conventions(root, HOSTS, receipt, user_packs=None)

    assert (root / AGENT).read_bytes() == EDITED.encode("utf-8")
    assert receipt["generated"][AGENT] == recorded
    assert f"warning: {AGENT} — edited since generation; left unchanged" in lines


def test_generate_skips_hand_written_file_with_warning(tmp_path: Path) -> None:
    """Generate skips hand written file with warning."""
    root = _repo(tmp_path)
    _note(root)
    (root / AGENT).parent.mkdir(parents=True)
    (root / AGENT).write_bytes(EDITED.encode("utf-8"))
    receipt = load_receipt(root)

    lines = generate_conventions(root, HOSTS, receipt, user_packs=None)

    assert (root / AGENT).read_bytes() == EDITED.encode("utf-8")
    assert AGENT not in receipt["generated"]
    assert f"warning: {AGENT} — hand-written; left unchanged" in lines


def test_generate_regenerate_flag_overwrites(tmp_path: Path) -> None:
    """Generate regenerate flag overwrites."""
    root = _repo(tmp_path)
    _note(root)
    receipt = load_receipt(root)
    generate_conventions(root, (), receipt, user_packs=None)
    (root / AGENT).write_bytes(EDITED.encode("utf-8"))
    (root / CLAUDE).parent.mkdir(parents=True)
    (root / CLAUDE).write_bytes(EDITED.encode("utf-8"))

    lines = generate_conventions(root, HOSTS, receipt, regenerate=True, user_packs=None)

    rendered = _render_now(root, receipt)
    for target in (AGENT, CLAUDE):
        assert (root / target).read_bytes() == rendered
        assert receipt["generated"][target] == _digest(rendered)
        assert _outcome(lines, "generate", target)
    assert not any(line.startswith("warning: ") and "left unchanged" in line for line in lines)


def test_generate_refuses_symlink_and_outside_root(tmp_path: Path) -> None:
    """Generate refuses symlink and outside root."""
    root = _repo(tmp_path)
    _note(root)
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / ".agent").mkdir()
    (root / ".agent" / "rules").symlink_to(outside, target_is_directory=True)
    (root / ".claude" / "rules").mkdir(parents=True)
    outside_file = tmp_path / "keep.md"
    outside_file.write_text("keep\n", encoding="utf-8")
    (root / CLAUDE).symlink_to(outside_file)
    (root / "docs").symlink_to(outside, target_is_directory=True)
    (root / "sdd").mkdir(exist_ok=True)
    (root / "sdd" / "config.json").write_text(
        json.dumps({"conventions_extra_targets": ["docs/rule.md"]}), encoding="utf-8"
    )
    receipt = load_receipt(root)

    lines = generate_conventions(root, HOSTS, receipt, user_packs=None)

    assert list(outside.iterdir()) == []
    assert outside_file.read_text(encoding="utf-8") == "keep\n"
    assert (root / CLAUDE).is_symlink()
    assert AGENT not in receipt["generated"] and CLAUDE not in receipt["generated"]
    assert f"warning: {AGENT} — symlinked or outside-root destination; not written" in lines
    assert f"warning: {CLAUDE} — symlinked or outside-root destination; not written" in lines
    assert any(line.startswith("warning: docs/rule.md") for line in lines)


def test_generate_nothing_detected_writes_nothing(tmp_path: Path) -> None:
    """Generate nothing detected writes nothing."""
    root = _repo(tmp_path)
    receipt = load_receipt(root)

    lines = generate_conventions(root, HOSTS, receipt, user_packs=None)

    assert _outcome(lines, "skip-empty", AGENT)
    assert _outcome(lines, "skip-empty", CLAUDE)
    assert not (root / AGENT).exists() and not (root / CLAUDE).exists()
    assert not (root / INDEX_TARGET).exists()
    assert receipt["generated"] == {}
    neutral = load_project_conventions(root)
    assert "This repository has no `.agent/rules/codebase-conventions.md`" in neutral


def test_retire_preserves_unowned_and_edited_files(tmp_path: Path) -> None:
    """Retire preserves unowned and edited files."""
    root = _repo(tmp_path)
    _note(root)
    receipt = load_receipt(root)
    generate_conventions(root, HOSTS, receipt, user_packs=None)
    (root / CLAUDE).write_bytes(EDITED.encode("utf-8"))
    edited_record = receipt["generated"][CLAUDE]

    _note(root, status="retired")
    lines = generate_conventions(root, HOSTS, receipt, regenerate=True, user_packs=None)

    assert not (root / AGENT).exists()
    assert AGENT not in receipt["generated"]
    assert _outcome(lines, "retire-generated", AGENT)
    assert (root / CLAUDE).read_bytes() == EDITED.encode("utf-8")
    assert receipt["generated"][CLAUDE] == edited_record
    assert f"warning: {CLAUDE} — edited since generation; left unchanged" in lines

    # Unselected targets are never touched, even when they hold a recorded, unchanged file.
    (root / CLAUDE).unlink()
    _note(root)
    generate_conventions(root, HOSTS, receipt, user_packs=None)
    assert (root / CLAUDE).is_file()
    _note(root, status="retired")
    generate_conventions(root, (), receipt, regenerate=True, user_packs=None)
    assert (root / CLAUDE).is_file()
    assert receipt["generated"][CLAUDE] == _digest((root / CLAUDE).read_bytes())

    # A recorded hash whose file was deleted by hand is forgotten on the next empty render.
    (root / CLAUDE).unlink()
    lines = generate_conventions(root, HOSTS, receipt, user_packs=None)
    assert _outcome(lines, "skip-empty", CLAUDE)
    assert CLAUDE not in receipt["generated"]


def test_invalid_or_oversized_is_not_empty(tmp_path: Path) -> None:
    """Invalid or oversized is not empty."""
    root = _repo(tmp_path)
    _note(root)
    receipt = load_receipt(root)
    generate_conventions(root, HOSTS, receipt, user_packs=None)
    before = {target: (root / target).read_bytes() for target in (AGENT, CLAUDE)}
    recorded = dict(receipt["generated"])

    big_body = "\n".join(f"line {index} " + "x" * 80 for index in range(120))
    _note(root, body=big_body)
    lines = generate_conventions(root, HOSTS, receipt, user_packs=None)

    assert _outcome(lines, "skip-too-large", AGENT)
    assert _outcome(lines, "skip-too-large", CLAUDE)
    assert {target: (root / target).read_bytes() for target in (AGENT, CLAUDE)} == before
    assert receipt["generated"] == recorded

    # A blocking standing-store finding is an invalid input, not an empty one: nothing is retired.
    _note(root, status="retired")
    (root / STANDING_DIR / "notes" / "broken.md").write_text("no frontmatter", encoding="utf-8")
    with pytest.raises(ValueError, match="standing store failed validation"):
        generate_conventions(root, HOSTS, receipt, user_packs=None)
    assert {target: (root / target).read_bytes() for target in (AGENT, CLAUDE)} == before
    assert receipt["generated"] == recorded


def test_generation_rechecks_ownership(tmp_path: Path) -> None:
    """Generation rechecks ownership."""
    root = _repo(tmp_path)
    _note(root)
    receipt = load_receipt(root)
    projection = _plan_conventions(root, HOSTS, receipt, user_packs=None)

    # A file appears at a planned-absent target after planning: the stale plan must not take it over.
    (root / AGENT).parent.mkdir(parents=True)
    (root / AGENT).write_bytes(EDITED.encode("utf-8"))
    lines = _apply_conventions(root, projection, receipt)

    assert (root / AGENT).read_bytes() == EDITED.encode("utf-8")
    assert AGENT not in receipt["generated"]
    assert f"warning: {AGENT} — changed after planning; left unchanged" in lines
    assert receipt["generated"][CLAUDE] == _digest((root / CLAUDE).read_bytes())


def test_generate_failed_write_records_no_hash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed write reports a warning and leaves the target's hash unrecorded."""
    root = _repo(tmp_path)
    _note(root)
    receipt = load_receipt(root)
    original = Path.write_bytes

    def failing_write(self: Path, data: bytes) -> int:
        """Refuse writes to the Claude rule file only."""
        if self.parts[-3:] == (".claude", "rules", "codebase-conventions.md"):
            raise OSError("disk full")
        return original(self, data)

    monkeypatch.setattr(Path, "write_bytes", failing_write)
    lines = generate_conventions(root, HOSTS, receipt, user_packs=None)

    assert f"warning: {CLAUDE} — write failed: disk full" in lines
    assert CLAUDE not in receipt["generated"]
    assert receipt["generated"][AGENT] == _digest((root / AGENT).read_bytes())


def test_load_receipt_keeps_generated_and_packs(tmp_path: Path) -> None:
    """Load receipt keeps generated and packs."""
    root = tmp_path / "repo"
    root.mkdir()
    receipt = load_receipt(root)
    receipt["generated"] = {AGENT: "a" * 64, SEED_TARGET: "b" * 64}
    receipt["packs"] = {"python": {"version": 2, "origin": "package"}}

    _save_receipt(root, receipt)
    loaded = load_receipt(root)

    assert loaded["generated"] == {AGENT: "a" * 64, SEED_TARGET: "b" * 64}
    assert loaded["packs"] == {"python": {"version": 2, "origin": "package"}}

    path = root / RECEIPT_PATH
    data = json.loads(path.read_text(encoding="utf-8"))
    data["generated"] = ["not", "a", "mapping"]
    data["packs"] = "not a mapping"
    path.write_text(json.dumps(data), encoding="utf-8")
    malformed = load_receipt(root)
    assert malformed["generated"] == {}
    assert malformed["packs"] == {}


def test_prefill_seed_only_while_unedited(tmp_path: Path) -> None:
    """Prefill seed only while unedited."""
    root = _repo(tmp_path, python=True)
    _note(root)
    seed = root / SEED_TARGET
    seed.parent.mkdir(parents=True, exist_ok=True)
    packaged = (_assets_root() / "sdd" / "CONVENTIONS.md").read_bytes()
    seed.write_bytes(packaged)
    receipt = load_receipt(root)

    generate_conventions(root, HOSTS, receipt, user_packs=None)
    filled = seed.read_bytes()
    assert filled != packaged
    assert filled == prefill_seed(packaged.decode("utf-8"), _profile(root)).encode("utf-8")
    assert receipt["generated"][SEED_TARGET] == _digest(filled)

    seed.write_bytes(EDITED.encode("utf-8"))
    generate_conventions(root, HOSTS, receipt, user_packs=None)
    assert seed.read_bytes() == EDITED.encode("utf-8")

    # A seed that still holds the previous pre-fill is refreshed from the packaged text.
    seed.write_bytes(filled)
    (root / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    refreshed = prefill_seed(packaged.decode("utf-8"), _profile(root)).encode("utf-8")
    assert refreshed != filled
    generate_conventions(root, HOSTS, receipt, user_packs=None)
    assert seed.read_bytes() == refreshed
    assert receipt["generated"][SEED_TARGET] == _digest(refreshed)


def _outcome(lines: list[str], action: str, target: str) -> bool:
    """True when an outcome line names ``action`` for ``target``, ignoring the optional note."""
    return f"{action} {target}" in [line.split(" — ")[0] for line in lines]


def _render_now(root: Path, receipt: dict) -> bytes:
    """Return the bytes the generator would write for the current notes, without writing."""
    rendered, _, _, _ = plan_conventions(root, HOSTS, receipt, user_packs=None)
    return rendered.encode("utf-8")


def _profile(root: Path) -> StackProfile:
    """Return the stack profile the generator derives for ``root``."""
    from parrot.sdd.conventions.detect import detect_stack, tracked_files

    return detect_stack(root, files=tracked_files(root))


def test_prefill_seed_created_after_planning(tmp_path: Path) -> None:
    """A seed written by the same install, after planning, is pre-filled; without one nothing is created."""
    root = _repo(tmp_path, python=True)
    _note(root)
    seed = root / SEED_TARGET
    receipt = load_receipt(root)

    lines = generate_conventions(root, HOSTS, receipt, user_packs=None)
    assert not seed.exists()
    assert SEED_TARGET not in receipt["generated"]
    assert f"prefill {SEED_TARGET}" not in lines

    projection = _plan_conventions(root, HOSTS, receipt, user_packs=None)
    packaged = (_assets_root() / "sdd" / "CONVENTIONS.md").read_bytes()
    seed.parent.mkdir(parents=True, exist_ok=True)
    seed.write_bytes(packaged)
    lines = _apply_conventions(root, projection, receipt)

    assert seed.read_bytes() != packaged
    assert receipt["generated"][SEED_TARGET] == _digest(seed.read_bytes())
    assert f"prefill {SEED_TARGET}" in lines
