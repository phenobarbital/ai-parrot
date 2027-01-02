"""Plan and apply validated conventions projections."""

from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from parrot.memory.standing import StandingStore, render_index
from parrot.memory.standing.lint import LintFinding, lint_store
from parrot.sdd.config import SddConfigError, load_sdd_config
from .detect import StackProfile, detect_stack, tracked_files
from .packs import USER_PACKS_DIR, RulePack, load_packs, select_packs
from .render import ConventionsTooLarge, render_conventions

RULE_FILENAME: str = "codebase-conventions.md"
AGENT_RULE_TARGET: str = f".agent/rules/{RULE_FILENAME}"
CLAUDE_RULE_TARGET: str = f".claude/rules/{RULE_FILENAME}"
STANDING_DIR: str = "sdd/standing"
INDEX_TARGET: str = "sdd/standing/INDEX.md"
SEED_TARGET: str = "sdd/CONVENTIONS.md"
PACKAGE_HEADING: str = "Package manager and environment"
COMMANDS_HEADING: str = "Format, lint and test commands"


class GeneratedOutcome(BaseModel):
    """One validated projection action."""

    model_config = ConfigDict(extra="forbid")

    target: str
    action: Literal[
        "generate",
        "skip-generated",
        "skip-empty",
        "skip-too-large",
        "retire-generated",
        "refresh-index",
    ]
    note: str = ""


class _Step(BaseModel):
    """One validated mutation, guarded by the file state observed while planning."""

    model_config = ConfigDict(extra="forbid")

    target: str
    kind: Literal["generate", "retire", "clear", "refresh-index", "prefill"]
    #: sha256 of the regular file present at planning time, or None when it was absent.
    expected: str | None
    content: bytes = b""
    #: Hash to store under ``receipt["generated"]`` after a successful write; None forgets it.
    record: str | None = None


class _ProjectionPlan(BaseModel):
    """Validated snapshot for preview and application. Never saved to the receipt."""

    model_config = ConfigDict(extra="forbid")

    outcomes: list[GeneratedOutcome]
    warnings: list[str]
    rendered: str
    packs: list[RulePack]
    rule_targets: list[str]
    oversized: bool = False
    steps: list[_Step] = []


def _hash_bytes(data: bytes) -> str:
    """Return the installer's sha256 digest of ``data``."""
    from parrot.sdd.installer import _sha256

    return _sha256(data)


def _digest(path: Path) -> str | None:
    """Return the sha256 of a regular file, or None when it is absent."""
    if not path.is_file():
        return None
    return _hash_bytes(path.read_bytes())


def _safe_dest(root: Path, target: str) -> Path | None:
    """Return the destination under ``root``, or None when it is a symlink or escapes the root.

    Args:
        root: The repository root.
        target: A repository-relative POSIX path.

    Returns:
        The joined path, or None when any component is a symlink or the resolved path is outside root.
    """
    from parrot.sdd.installer import _under

    current = root
    for part in PurePosixPath(target).parts:
        current = current / part
        if current.is_symlink():
            return None
    if not _under(current.resolve(), root.resolve()):
        return None
    return current


def _recorded(receipt: dict[str, Any]) -> dict[str, Any]:
    """Return the receipt's ``generated`` mapping without mutating the receipt."""
    value = receipt.get("generated")
    return value if isinstance(value, dict) else {}


def _mutable(receipt: dict[str, Any], key: str) -> dict[str, Any]:
    """Return a receipt mapping for update, creating it when missing or malformed."""
    value = receipt.get(key)
    if not isinstance(value, dict):
        value = {}
        receipt[key] = value
    return value


def _finding_text(finding: LintFinding) -> str:
    """Render one lint finding as ``code [note]: message``."""
    if finding.note_id:
        return f"{finding.code} {finding.note_id}: {finding.message}"
    return f"{finding.code}: {finding.message}"


def _packaged_seed() -> bytes:
    """Return the packaged bytes of the team conventions seed."""
    from parrot.sdd.installer import _assets_root

    return (_assets_root() / "sdd" / "CONVENTIONS.md").read_bytes()


def conventions_targets(root: Path, hosts: Sequence[str]) -> list[str]:
    """`.agent/rules/codebase-conventions.md`; `.claude/rules/codebase-conventions.md` when
    "claude" is in `hosts`, then validated `load_sdd_config(root).conventions_extra_targets`.
    Raise SddConfigError before writes for reserved or duplicate destinations.

    Args:
        root: The repository root.
        hosts: The selected SDD hosts.

    Returns:
        The rule targets, built-in first, then the extra targets in configured order.

    Raises:
        SddConfigError: an extra collides with a manifest target, a built-in rule path, the standing
            directory or Git metadata, lexically or after resolution, or resolves to a duplicate.
    """
    from parrot.sdd.installer import _under, load_manifest

    config = load_sdd_config(root)
    rules = [AGENT_RULE_TARGET]
    if "claude" in hosts:
        rules.append(CLAUDE_RULE_TARGET)

    reserved: dict[str, tuple[str, str]] = {}
    for target in [AGENT_RULE_TARGET, CLAUDE_RULE_TARGET, *(entry["target"] for entry in load_manifest())]:
        reserved.setdefault(target.casefold(), (target, "a built-in or manifest target"))
    by_resolved: dict[Path, str] = {(root / target).resolve(): target for target, _ in reserved.values()}
    standing = (root / STANDING_DIR).resolve()
    git_dir = (root / ".git").resolve()

    seen: dict[Path, str] = {}
    for extra in config.conventions_extra_targets:
        if extra.casefold() in reserved:
            raise SddConfigError(
                f"conventions_extra_targets entry {extra!r} collides with {reserved[extra.casefold()][0]}"
            )
        resolved = (root / extra).resolve()
        if resolved in by_resolved:
            raise SddConfigError(f"conventions_extra_targets entry {extra!r} is an alias of {by_resolved[resolved]}")
        if _under(resolved, standing) or _under(resolved, git_dir):
            raise SddConfigError(f"conventions_extra_targets entry {extra!r} is inside sdd/standing or Git metadata")
        if resolved in seen:
            raise SddConfigError(f"conventions_extra_targets entry {extra!r} is an alias of {seen[resolved]!r}")
        seen[resolved] = extra
    return rules + list(config.conventions_extra_targets)


def _classify_rule(
    root: Path, target: str, rendered: str, recorded: dict[str, Any], regenerate: bool
) -> tuple[GeneratedOutcome, _Step | None, str | None]:
    """Classify one rule target into an outcome, an optional mutation and an optional warning."""
    dest = _safe_dest(root, target)
    if dest is None:
        note = "symlinked or outside-root destination; not written"
        return GeneratedOutcome(target=target, action="skip-generated", note=note), None, f"warning: {target} — {note}"
    if dest.exists() and not dest.is_file():
        note = "not a regular file; left unchanged"
        return GeneratedOutcome(target=target, action="skip-generated", note=note), None, f"warning: {target} — {note}"

    state = _digest(dest)
    owned = recorded.get(target)
    if not rendered:
        if state is None:
            step = _Step(target=target, kind="clear", expected=None) if owned is not None else None
            note = "no active rule; target absent"
            return GeneratedOutcome(target=target, action="skip-empty", note=note), step, None
        if owned is not None and state == owned:
            note = "no active rule left; removing the unchanged generated file"
            step = _Step(target=target, kind="retire", expected=state)
            return GeneratedOutcome(target=target, action="retire-generated", note=note), step, None
        note = "edited since generation; left unchanged" if owned is not None else "hand-written; left unchanged"
        return GeneratedOutcome(target=target, action="skip-generated", note=note), None, f"warning: {target} — {note}"

    content = rendered.encode("utf-8")
    if state is None or regenerate or (owned is not None and state == owned):
        step = _Step(target=target, kind="generate", expected=state, content=content, record=_hash_bytes(content))
        return GeneratedOutcome(target=target, action="generate"), step, None
    note = "edited since generation; left unchanged" if owned is not None else "hand-written; left unchanged"
    return GeneratedOutcome(target=target, action="skip-generated", note=note), None, f"warning: {target} — {note}"


def _classify_index(
    root: Path, notes: Sequence[Any], desired: bytes
) -> tuple[GeneratedOutcome | None, _Step | None, str | None]:
    """Plan repair of the standing index from the validated notes."""
    dest = _safe_dest(root, INDEX_TARGET)
    if dest is None or (dest.exists() and not dest.is_file()):
        note = "unsafe index path; not written"
        return (
            GeneratedOutcome(target=INDEX_TARGET, action="skip-generated", note=note),
            None,
            f"warning: {INDEX_TARGET} — {note}",
        )
    state = _digest(dest)
    # Same condition as lint_store's drift check: an existing notes directory needs an index.
    if state is None and not (root / STANDING_DIR / "notes").exists():
        return None, None, None
    if state is not None and state == _hash_bytes(desired):
        return None, None, None
    note = "created from the validated notes" if state is None else "stale; refreshed from the validated notes"
    step = _Step(target=INDEX_TARGET, kind="refresh-index", expected=state, content=desired)
    return GeneratedOutcome(target=INDEX_TARGET, action="refresh-index", note=note), step, None


def prefill_seed(seed_text: str, profile: StackProfile) -> str:
    """Return the seed with one detected line added under "Package manager and environment"
    and "Format, lint and test commands". Returns `seed_text` unchanged when the profile has
    nothing for a heading. Applied only while the file on disk equals the packaged seed or the
    hash recorded for the previous pre-fill.

    Args:
        seed_text: The packaged seed text.
        profile: The detected stack profile.

    Returns:
        The seed with the detected lines inserted under the matching headings.
    """
    additions: dict[str, str] = {}
    if "package_manager" in profile.params:
        additions[PACKAGE_HEADING] = f"- Detected package manager: {profile.params['package_manager']}."
    commands: list[str] = []
    for key, label in (("format_command", "format"), ("lint_command", "lint"), ("test_command", "test")):
        if key in profile.params:
            commands.append(f"{label} `{profile.params[key]}`")
    if commands:
        additions[COMMANDS_HEADING] = "- Detected commands for this repository: " + "; ".join(commands) + "."
    if not additions:
        return seed_text

    lines = seed_text.split("\n")
    for heading, detected in additions.items():
        marker = f"## {heading}"
        for index, line in enumerate(lines):
            if line.strip() == marker:
                lines[index + 1 : index + 1] = [detected, ""]
                break
    return "\n".join(lines)


def _classify_seed(root: Path, profile: StackProfile, recorded: dict[str, Any]) -> _Step | None:
    """Plan a pre-fill only while the seed is unedited or still holds the previous pre-fill."""
    dest = _safe_dest(root, SEED_TARGET)
    if dest is None or (dest.exists() and not dest.is_file()):
        return None
    packaged = _packaged_seed()
    # An absent seed may be written by the same install before apply, so plan against the packaged bytes.
    current = _digest(dest) or _hash_bytes(packaged)
    if current not in (_hash_bytes(packaged), recorded.get(SEED_TARGET)):
        return None
    content = prefill_seed(packaged.decode("utf-8"), profile).encode("utf-8")
    if _hash_bytes(content) == current:
        return None
    record = None if content == packaged else _hash_bytes(content)
    return _Step(target=SEED_TARGET, kind="prefill", expected=current, content=content, record=record)


def _plan_conventions(
    root: Path,
    hosts: Sequence[str],
    receipt: dict[str, Any],
    *,
    regenerate: bool = False,
    user_packs: Path | None = USER_PACKS_DIR,
) -> _ProjectionPlan:
    """Capture validated bytes and expectations for every destination.

    Nothing is written. A blocking lint finding raises before any target is classified.
    """
    from parrot.memory.standing.cli import adr_status_resolver

    targets = conventions_targets(root, hosts)
    warnings: list[str] = []
    census = tracked_files(root)
    if census is None:
        warnings.append("warning: git — not a Git checkout; tracked-file checks are skipped")
    profile = detect_stack(root, files=census)

    packs, pack_warnings = load_packs(user_packs)
    warnings.extend(f"warning: packs — {item}" for item in pack_warnings)
    selected = select_packs(packs, profile, census or [])

    store = StandingStore(root / STANDING_DIR)
    report = lint_store(
        store,
        pack_note_ids={note.id for pack in packs for note in pack.notes},
        adr_status=adr_status_resolver(root),
        tracked_files=census,
    )
    blocking = [item for item in report.findings if item.severity == "error" and item.code != "index-drift"]
    if blocking:
        raise ValueError("standing store failed validation: " + "; ".join(_finding_text(item) for item in blocking))
    warnings.extend(
        f"warning: {STANDING_DIR} — {_finding_text(item)}" for item in report.findings if item.severity == "warning"
    )
    notes, _ = store.load()

    try:
        rendered = render_conventions(notes, selected, profile)
    except ConventionsTooLarge as exc:
        outcomes = [GeneratedOutcome(target=target, action="skip-too-large", note=str(exc)) for target in targets]
        return _ProjectionPlan(
            outcomes=outcomes,
            warnings=warnings,
            rendered="",
            packs=selected,
            rule_targets=targets,
            oversized=True,
        )

    recorded = _recorded(receipt)
    outcomes: list[GeneratedOutcome] = []
    steps: list[_Step] = []
    for target in targets:
        outcome, step, warning = _classify_rule(root, target, rendered, recorded, regenerate)
        outcomes.append(outcome)
        if step is not None:
            steps.append(step)
        if warning is not None:
            warnings.append(warning)

    index_outcome, index_step, index_warning = _classify_index(root, notes, render_index(notes).encode("utf-8"))
    if index_outcome is not None:
        outcomes.append(index_outcome)
    if index_step is not None:
        steps.append(index_step)
    if index_warning is not None:
        warnings.append(index_warning)

    seed_step = _classify_seed(root, profile, recorded)
    if seed_step is not None:
        steps.append(seed_step)

    return _ProjectionPlan(
        outcomes=outcomes,
        warnings=warnings,
        rendered=rendered,
        packs=selected,
        rule_targets=targets,
        steps=steps,
    )


def _apply_step(root: Path, step: _Step, generated: dict[str, Any]) -> str | None:
    """Apply one planned mutation after rechecking its path and expected state.

    Returns:
        None on success, or the reason the step was left unchanged.
    """
    dest = _safe_dest(root, step.target)
    if dest is None:
        return "symlinked or outside-root destination; not touched"
    if dest.exists() and not dest.is_file():
        return "not a regular file; left unchanged"
    if _digest(dest) != step.expected:
        return "changed after planning; left unchanged"
    try:
        if step.kind == "retire":
            dest.unlink()
        elif step.kind in ("generate", "prefill", "refresh-index"):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(step.content)
    except OSError as exc:
        return f"write failed: {exc}"

    if step.kind in ("generate", "prefill"):
        if step.record is not None:
            generated[step.target] = step.record
        else:
            generated.pop(step.target, None)
    elif step.kind in ("retire", "clear"):
        generated.pop(step.target, None)
    return None


def _is_current(root: Path, target: str, expected: bytes) -> bool:
    """True when the target is a regular file whose bytes equal ``expected``."""
    dest = _safe_dest(root, target)
    return dest is not None and dest.is_file() and dest.read_bytes() == expected


def _is_absent(root: Path, target: str) -> bool:
    """True when the target is absent and its path is safe."""
    dest = _safe_dest(root, target)
    return dest is not None and not dest.exists()


def _update_packs(root: Path, projection: _ProjectionPlan, receipt: dict[str, Any]) -> None:
    """Record selected pack metadata only for fully current copies, or clear it after full retirement."""
    if projection.rendered:
        expected = projection.rendered.encode("utf-8")
        if all(_is_current(root, target, expected) for target in projection.rule_targets):
            receipt["packs"] = {
                pack.name: {"version": pack.version, "origin": pack.origin} for pack in projection.packs
            }
    elif all(_is_absent(root, target) for target in projection.rule_targets):
        receipt["packs"] = {}


def _apply_conventions(root: Path, projection: _ProjectionPlan, receipt: dict[str, Any]) -> list[str]:
    """Apply the validated snapshot once, updating only successful entries.

    Returns:
        One line per outcome and warning. Failed steps are reported as ``warning: <target> — <note>``.
    """
    generated = _mutable(receipt, "generated")
    failures: dict[str, str] = {}
    prefilled: list[str] = []
    for step in projection.steps:
        if step.kind == "prefill" and not (root / step.target).exists():
            continue  # nothing seeded the file; only the installer creates it
        failure = _apply_step(root, step, generated)
        if failure is not None:
            failures[step.target] = failure
        elif step.kind == "prefill":
            prefilled.append(step.target)

    if not projection.oversized:
        _update_packs(root, projection, receipt)

    lines: list[str] = []
    for outcome in projection.outcomes:
        if outcome.target in failures:
            lines.append(f"warning: {outcome.target} — {failures[outcome.target]}")
            continue
        line = f"{outcome.action} {outcome.target}"
        lines.append(f"{line} — {outcome.note}" if outcome.note else line)
    for step in projection.steps:
        if step.kind == "prefill" and step.target in failures:
            lines.append(f"warning: {step.target} — {failures[step.target]}")
    lines.extend(f"prefill {target}" for target in prefilled)
    lines.extend(projection.warnings)
    return lines


def plan_conventions(
    root: Path,
    hosts: Sequence[str],
    receipt: dict[str, Any],
    *,
    regenerate: bool = False,
    user_packs: Path | None = USER_PACKS_DIR,
) -> tuple[str, list[RulePack], list[GeneratedOutcome], list[str]]:
    """Detect, select, render and classify every target without writing. Returns the rendered
    text, the selected packs, one outcome per rule target, any refresh-index step and
    the warnings. Raise ValueError on blocking lint findings before classifying targets.

    For a valid non-empty render a target is `generate` when it is missing, when its sha256 equals
    `receipt["generated"][target]`, or when `regenerate` is true; otherwise `skip-generated`
    with a note saying whether it was edited or hand-written. For an empty render, a
    missing target is `skip-empty`, an unchanged owned target is `retire-generated`,
    and an edited or unrecorded target is `skip-generated` with a warning even under
    regeneration. `ConventionsTooLarge` gives `skip-too-large` and no projection writes.
    A symlink or outside-root target is always skipped unless already rejected as a
    collision. Apply the same path safety checks to the index and pre-fill.

    Args:
        root: The repository root.
        hosts: The selected SDD hosts.
        receipt: The installer receipt; read only.
        regenerate: Overwrite safe targets even when they were edited or hand-written.
        user_packs: Directory of user rule packs, or None to use packaged packs only.

    Returns:
        The rendered text (empty when nothing is rendered), the selected packs, the outcomes and the warnings.

    Raises:
        ValueError: blocking standing-store lint findings.
        SddConfigError: invalid conventions destinations.
    """
    projection = _plan_conventions(root, hosts, receipt, regenerate=regenerate, user_packs=user_packs)
    return projection.rendered, projection.packs, projection.outcomes, projection.warnings


def generate_conventions(
    root: Path,
    hosts: Sequence[str],
    receipt: dict[str, Any],
    *,
    regenerate: bool = False,
    user_packs: Path | None = USER_PACKS_DIR,
) -> list[str]:
    """Plan and apply for standalone calls. The installer uses the same private apply
    helper on its existing plan. Record sha256 under `receipt["generated"][target]` only
    after writing the target. For `retire-generated`, remove only the unchanged owned rule
    file and forget its hash after successful removal. Clear a stale hash for an already
    missing `skip-empty` target. Never remove notes, the index, seeds or unselected targets.
    Preserve hashes on edits and failed writes. Refresh the index as planned. Always derive
    the pre-fill from the packaged seed and track its hash separately in `generated`.
    Update `receipt["packs"]` ({name: {"version": int, "origin": "package" | "user"}})
    only after the selected rules are current, clearing it on successful retirement.
    The caller saves the receipt. Return one line per outcome and warning. Report per-target
    failures as `warning: <target> — <note>` without claiming success.

    Args:
        root: The repository root.
        hosts: The selected SDD hosts.
        receipt: The installer receipt, updated in place and saved by the caller.
        regenerate: Overwrite safe targets even when they were edited or hand-written.
        user_packs: Directory of user rule packs, or None to use packaged packs only.

    Returns:
        One line per outcome and warning.
    """
    projection = _plan_conventions(root, hosts, receipt, regenerate=regenerate, user_packs=user_packs)
    return _apply_conventions(root, projection, receipt)
