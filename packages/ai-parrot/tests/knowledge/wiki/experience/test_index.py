"""Deterministic experience-memory index regression tests."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest

from parrot.knowledge.wiki.experience import index as experience_index
from parrot.knowledge.wiki.experience.index import ExperienceIndex, published_generation_dir
from parrot.knowledge.wiki.experience.models import ExperienceConfig, validate_event
from parrot.knowledge.wiki.experience.reducer import reduce_events
from parrot.knowledge.wiki.project import WikiProjectConfig


def _record(event_id: str = "record") -> dict[str, object]:
    """Return a validated persisted recording event."""
    event = validate_event(
        {
            "schema_version": 1,
            "event_id": event_id,
            "kind": "lesson.recorded",
            "lesson_id": "pit-index",
            "session": "recording-session",
            "actor": "codex",
            "ts": "2026-11-13T12:00:00Z",
            "payload": {
                "draft": {
                    "trigger": {
                        "executable": "gh",
                        "subcommand": "pr edit",
                        "error_signature": "permission denied token",
                    },
                    "symptom": "Cannot edit a pull request.",
                    "solution": "Use the repository token.",
                    "fix_example": "gh pr edit 12 --base dev",
                },
                "solution_rev": "revision",
                "tier": "repo",
                "source": "authored",
            },
        }
    )
    assert event is not None
    return event.model_dump(mode="json")


def _confirmation() -> dict[str, object]:
    """Return a validated lifecycle attestation for the fixture lesson."""
    event = validate_event(
        {
            "schema_version": 1,
            "event_id": "confirmed",
            "kind": "lesson.confirmed",
            "lesson_id": "pit-index",
            "session": "review-session",
            "actor": "maintainer",
            "ts": "2026-11-13T12:01:00Z",
            "payload": {"solution_rev": "revision"},
        }
    )
    assert event is not None
    return event.model_dump(mode="json")


def _append(path: Path, *events: dict[str, object]) -> None:
    """Append fixture events as JSONL without introducing test-only parsers."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(event, separators=(",", ":")) + "\n" for event in events), encoding="utf-8")


@pytest.fixture
def plane(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create an isolated primary checkout plane and global home."""
    primary = tmp_path / "primary"
    (primary / ".git").mkdir(parents=True)
    monkeypatch.setenv("PARROT_HOME", str(tmp_path / "home"))
    return primary / ".parrot" / "experience"


@pytest.mark.asyncio
async def test_index_rebuild_generation_publish(plane: Path) -> None:
    """Publish one complete generation and keep readers on the marked one."""
    _append(plane / "events.jsonl", _record())
    index = ExperienceIndex(plane)

    results = await asyncio.gather(index.rebuild(), index.rebuild())

    assert sorted(results) == [0, 1]
    marker = json.loads((plane / "index.json").read_text(encoding="utf-8"))
    assert (plane / "generations" / marker["generation"] / "wiki.db").is_file()
    assert "gh" in json.loads((plane / "triggers.json").read_text(encoding="utf-8"))
    fastpath = json.loads((plane / "fastpath.json").read_text(encoding="utf-8"))
    assert fastpath["inject_min_score"] == pytest.approx(0.35)
    assert (plane / "generations" / "interrupted").mkdir() is None
    assert [hit["concept_id"] for hit in await index.search("repository token")] == ["pit-index"]


@pytest.mark.asyncio
async def test_index_sources_union_dedup(plane: Path) -> None:
    """Deduplicate event identities while preserving trusted shared provenance."""
    primary = plane.parents[1]
    global_log = Path(os.environ["PARROT_HOME"]) / "experience" / "events.jsonl"
    shared_log = primary / "sdd" / "experience" / "lessons" / "definition.jsonl"
    record = _record()
    confirmation = _confirmation()
    _append(plane / "events.jsonl", record, confirmation)
    _append(global_log, record)
    _append(shared_log, record, confirmation)

    index = ExperienceIndex(plane)
    assert await index.rebuild() == 1

    triggers = json.loads((plane / "triggers.json").read_text(encoding="utf-8"))
    stub = triggers["gh"][0]
    assert stub["state"] == "confirmed"
    assert set(stub) == {
        "lesson_id",
        "state",
        "solution_rev",
        "executable",
        "subcommand",
        "error_tokens",
        "fix_executable",
        "fix_subcommand",
        "advice",
        "recording_session",
        "tier",
    }
    assert stub["recording_session"] == "recording-session"
    assert stub["tier"] == "repo"
    assert "metadata" not in triggers


@pytest.mark.asyncio
async def test_index_shared_provenance(plane: Path) -> None:
    """Mark only validated shared-directory lines as trusted attestations."""
    primary = plane.parents[1]
    _append(plane / "events.jsonl", _record(), _confirmation())
    _append(primary / "sdd" / "experience" / "lessons" / "confirmed.jsonl", _confirmation())

    index = ExperienceIndex(plane)
    assert await index.rebuild() == 1
    stub = json.loads((plane / "triggers.json").read_text(encoding="utf-8"))["gh"][0]
    assert stub["state"] == "confirmed"
    assert "&lt;" not in stub["advice"]
    assert WikiProjectConfig().experience.enabled is True


@pytest.mark.asyncio
async def test_index_source_removal_staleness(plane: Path) -> None:
    """Treat source deletion and source changes as stale-index conditions."""
    repo_log = plane / "events.jsonl"
    _append(repo_log, _record())
    index = ExperienceIndex(plane)
    assert await index.rebuild() == 1
    assert not index.is_stale()

    repo_log.unlink()
    assert index.is_stale()


@pytest.mark.asyncio
async def test_rebuild_fails_closed_on_oversize_source(plane: Path) -> None:
    """Keep the published generation when one configured source exceeds its cap."""
    events = plane / "events.jsonl"
    _append(events, _record())
    index = ExperienceIndex(plane)
    assert await index.rebuild() == 1
    marker = (plane / "index.json").read_bytes()
    triggers = (plane / "triggers.json").read_bytes()

    events.write_bytes(b"x" * (experience_index._MAX_SOURCE_BYTES + 1))

    assert await index.rebuild() == -1
    assert (plane / "index.json").read_bytes() == marker
    assert (plane / "triggers.json").read_bytes() == triggers


@pytest.mark.asyncio
async def test_rebuild_prunes_superseded_generations(plane: Path) -> None:
    """Retain only the current and immediately preceding published generations."""
    events = plane / "events.jsonl"
    _append(events, _record())
    index = ExperienceIndex(plane)
    assert await index.rebuild() == 1
    first = json.loads((plane / "index.json").read_text(encoding="utf-8"))["generation"]

    events.write_bytes(events.read_bytes() + b"\n")
    assert await index.rebuild() == 1
    second = json.loads((plane / "index.json").read_text(encoding="utf-8"))["generation"]

    events.write_bytes(events.read_bytes() + b"\n")
    assert await index.rebuild() == 1
    third = json.loads((plane / "index.json").read_text(encoding="utf-8"))["generation"]

    generations = {path.name for path in (plane / "generations").iterdir() if path.name.startswith("generation-")}
    assert generations == {second, third}
    assert first not in generations


def _recorded(lesson_id: str, *, ts: str, executable: str = "gh", tier: str = "repo") -> dict[str, object]:
    """Return a validated recording event parameterised by identity, time, family and tier."""
    event = validate_event(
        {
            "schema_version": 1,
            "event_id": f"record-{lesson_id}",
            "kind": "lesson.recorded",
            "lesson_id": lesson_id,
            "session": f"session-{lesson_id}",
            "actor": "codex",
            "ts": ts,
            "payload": {
                "draft": {
                    "trigger": {
                        "executable": executable,
                        "subcommand": "run",
                        "error_signature": f"boom {lesson_id}",
                    },
                    "symptom": f"Symptom for {lesson_id}.",
                    "solution": f"Solution for {lesson_id}.",
                    "fix_example": f"{executable} run --fix",
                },
                "solution_rev": f"rev-{lesson_id}",
                "tier": tier,
                "source": "authored",
            },
        }
    )
    assert event is not None
    return event.model_dump(mode="json")


def _retired(lesson_id: str, *, ts: str) -> dict[str, object]:
    """Return a validated retirement event for one lesson."""
    event = validate_event(
        {
            "schema_version": 1,
            "event_id": f"retired-{lesson_id}",
            "kind": "lesson.retired",
            "lesson_id": lesson_id,
            "session": "review-session",
            "actor": "maintainer",
            "ts": ts,
            "payload": {"reason": "obsolete"},
        }
    )
    assert event is not None
    return event.model_dump(mode="json")


def _trigger_lesson_ids(triggers: dict[str, list[dict[str, object]]]) -> list[str]:
    """Return the published lesson ids in trigger-map order."""
    return [stub["lesson_id"] for stubs in triggers.values() for stub in stubs]


@pytest.mark.asyncio
async def test_rebuild_trims_oversize_triggers(plane: Path) -> None:
    """Publish a bounded trigger map whose kept lessons are the newest recorded."""
    cap = 2_000
    events = [
        _recorded(f"pit-{number:02d}", ts=f"2026-11-{number + 1:02d}T12:00:00Z", executable=f"tool{number:02d}")
        for number in range(40)
    ]
    _append(plane / "events.jsonl", *events)
    index = ExperienceIndex(plane, config=ExperienceConfig(max_triggers_bytes=cap))

    assert await index.rebuild() == 40

    payload = (plane / "triggers.json").read_bytes()
    assert len(payload) <= cap
    marker = json.loads((plane / "index.json").read_text(encoding="utf-8"))
    stats = marker["triggers"]
    assert stats["published"] + stats["dropped"] + stats["excluded"] == 40
    assert stats["dropped"] > 0
    kept = _trigger_lesson_ids(json.loads(payload.decode("utf-8")))
    assert len(kept) == stats["published"]
    expected = sorted((f"pit-{number:02d}" for number in range(40)), reverse=True)[: len(kept)]
    assert sorted(kept) == sorted(expected)


def _bounded_input(
    index: ExperienceIndex,
) -> tuple[dict[str, object], dict[tuple[str, str], str]]:
    """Reduce the plane's current event logs into the input of ``_bounded_triggers``."""
    snapshot = index._snapshot()
    assert snapshot is not None
    events, _ = snapshot
    lessons = reduce_events(events, index.config)
    return lessons, index._recording_sessions(events, lessons)


def test_bounded_triggers_is_deterministic_and_prefers_confirmed(plane: Path) -> None:
    """Repeat builds are byte-identical and a confirmed lesson beats newer candidates."""
    record = _record()
    newer = _recorded("pit-newer", ts="2026-11-20T12:00:00Z", executable="rg")
    _append(plane / "events.jsonl", record, newer)
    # Only a revision-matching attestation from a shared log confirms a lesson.
    shared_log = plane.parents[1] / "sdd" / "experience" / "lessons" / "definition.jsonl"
    _append(shared_log, record, _confirmation())
    index = ExperienceIndex(plane)
    lessons, recording_sessions = _bounded_input(index)
    assert lessons["pit-index"].state == "confirmed"
    assert lessons["pit-newer"].state == "candidate"
    full_size = len(index._json_bytes(index._triggers(lessons, recording_sessions)))

    first_triggers, first_stats = index._bounded_triggers(lessons, recording_sessions, full_size - 1)
    second_triggers, second_stats = index._bounded_triggers(lessons, recording_sessions, full_size - 1)

    assert index._json_bytes(first_triggers) == index._json_bytes(second_triggers)
    assert first_stats == second_stats == {"published": 1, "dropped": 1, "excluded": 0}
    assert _trigger_lesson_ids(first_triggers) == ["pit-index"]


@pytest.mark.parametrize(
    ("first", "second", "kept"),
    [
        # A repo lesson beats a newer global one.
        (("pit-b", "2026-11-13T12:00:00Z", "repo"), ("pit-a", "2026-11-20T12:00:00Z", "global"), "pit-b"),
        # With equal state, tier and time, the lowest lesson id wins.
        (("pit-b", "2026-11-13T12:00:00Z", "repo"), ("pit-a", "2026-11-13T12:00:00Z", "repo"), "pit-a"),
    ],
)
def test_bounded_triggers_orders_by_tier_then_lesson_id(
    plane: Path, first: tuple[str, str, str], second: tuple[str, str, str], kept: str
) -> None:
    """The single stub that fits is the highest-priority one."""
    events = [
        _recorded(lesson_id, ts=ts, tier=tier, executable=executable)
        for (lesson_id, ts, tier), executable in ((first, "gh"), (second, "rg"))
    ]
    _append(plane / "events.jsonl", *events)
    index = ExperienceIndex(plane)
    lessons, recording_sessions = _bounded_input(index)
    full_size = len(index._json_bytes(index._triggers(lessons, recording_sessions)))

    triggers, stats = index._bounded_triggers(lessons, recording_sessions, full_size - 1)

    assert stats["published"] == 1
    assert _trigger_lesson_ids(triggers) == [kept]


@pytest.mark.asyncio
async def test_triggers_exclude_non_hook_states(plane: Path) -> None:
    """Keep retired lessons out of the trigger map and count them as excluded."""
    _append(
        plane / "events.jsonl",
        _recorded("pit-index", ts="2026-11-13T12:00:00Z"),
        _retired("pit-index", ts="2026-11-14T12:00:00Z"),
        _recorded("pit-live", ts="2026-11-15T12:00:00Z", executable="rg"),
    )
    index = ExperienceIndex(plane)

    assert await index.rebuild() == 2

    triggers = json.loads((plane / "triggers.json").read_text(encoding="utf-8"))
    assert _trigger_lesson_ids(triggers) == ["pit-live"]
    marker = json.loads((plane / "index.json").read_text(encoding="utf-8"))
    assert marker["triggers"] == {"published": 1, "dropped": 0, "excluded": 1}


@pytest.mark.asyncio
async def test_failed_rebuild_removes_its_generation(plane: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove the new generation on caught and propagated write failures alike."""
    events = plane / "events.jsonl"
    _append(events, _record())
    index = ExperienceIndex(plane)
    assert await index.rebuild() == 1
    marker = (plane / "index.json").read_bytes()
    published = json.loads(marker.decode("utf-8"))["generation"]

    async def fail_store(self: ExperienceIndex, *args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(ExperienceIndex, "_write_store", fail_store)
    events.write_bytes(events.read_bytes() + b"\n")
    assert await index.rebuild() == -1

    async def crash_store(self: ExperienceIndex, *args: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(ExperienceIndex, "_write_store", crash_store)
    with pytest.raises(RuntimeError):
        await index.rebuild()

    assert (plane / "index.json").read_bytes() == marker
    assert [path.name for path in (plane / "generations").iterdir()] == [published]


@pytest.mark.asyncio
async def test_rebuild_reclaims_orphaned_generations(plane: Path) -> None:
    """Reclaim pre-existing orphan generations while leaving other entries alone."""
    generations = plane / "generations"
    for suffix in ("a" * 32, "b" * 32, "c" * 32):
        orphan = generations / f"generation-{suffix}"
        orphan.mkdir(parents=True)
        (orphan / "wiki.db").write_bytes(b"orphan")
    (generations / "interrupted").mkdir()
    _append(plane / "events.jsonl", _record())
    index = ExperienceIndex(plane)

    assert await index.rebuild() == 1

    marker = json.loads((plane / "index.json").read_text(encoding="utf-8"))
    names = {path.name for path in generations.iterdir()}
    assert names == {marker["generation"], "interrupted"}


@pytest.mark.parametrize("case", ["no-marker", "not-dict", "traversal", "not-hex", "symlink", "no-db"])
def test_published_generation_dir_rejects_untrusted_markers(plane: Path, case: str) -> None:
    """Reject every marker shape that does not name a real published generation."""
    plane.mkdir(parents=True, exist_ok=True)
    generations = plane / "generations"
    generations.mkdir(exist_ok=True)
    name = f"generation-{'d' * 32}"
    if case == "no-marker":
        pass
    elif case == "not-dict":
        (plane / "index.json").write_text(json.dumps(["not", "a", "dict"]), encoding="utf-8")
    elif case == "traversal":
        (plane / "index.json").write_text(json.dumps({"generation": "generation-../x"}), encoding="utf-8")
    elif case == "not-hex":
        (plane / "index.json").write_text(json.dumps({"generation": f"generation-{'g' * 32}"}), encoding="utf-8")
    elif case == "symlink":
        target = plane / "elsewhere"
        target.mkdir()
        (target / "wiki.db").write_bytes(b"db")
        (generations / name).symlink_to(target, target_is_directory=True)
        (plane / "index.json").write_text(json.dumps({"generation": name}), encoding="utf-8")
    elif case == "no-db":
        (generations / name).mkdir()
        (plane / "index.json").write_text(json.dumps({"generation": name}), encoding="utf-8")

    assert published_generation_dir(plane) is None


@pytest.mark.asyncio
async def test_fastpath_publishes_clamped_trigger_cap(plane: Path) -> None:
    """Publish the hook-visible cap clamped to the hook's own maximum."""
    _append(plane / "events.jsonl", _record())
    index = ExperienceIndex(plane, config=ExperienceConfig(max_triggers_bytes=2_000_000))

    assert await index.rebuild() == 1

    fastpath = json.loads((plane / "fastpath.json").read_text(encoding="utf-8"))
    assert fastpath["max_triggers_bytes"] == 1_048_576
