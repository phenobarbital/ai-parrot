"""Validate and select rule packs."""

from collections.abc import Sequence
from importlib.resources import files
from pathlib import Path
from string import Template
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from parrot.flows.conventions import _glob_match
from parrot.memory.standing import StandingNote
from .detect import StackProfile

USER_PACKS_DIR: Path = Path.home() / ".parrot" / "rules" / "packs"


class PackDetect(BaseModel):
    """Required signals and optional tracked-file filters."""

    model_config = ConfigDict(extra="forbid")
    signals: list[str] = []
    any_files: list[str] = []


class RulePack(BaseModel):
    """A validated pack of standing notes and their template defaults."""

    model_config = ConfigDict(extra="forbid")
    name: str
    version: int
    title: str
    detect: PackDetect
    applies_to: list[str] = []
    params: dict[str, str] = {}
    notes: list[StandingNote]
    origin: Literal["package", "user"] = "package"

    @model_validator(mode="after")
    def validate_notes(self) -> "RulePack":
        """Check templates and stamp each note with its pack's provenance and scope."""
        stamped = []
        for note in self.notes:
            for value in (note.rule, note.body):
                template = Template(value)
                if not template.is_valid():
                    raise ValueError(f"invalid template in note {note.id}")
                missing = set(template.get_identifiers()) - self.params.keys()
                if missing:
                    raise ValueError(f"missing defaults for note {note.id}: {', '.join(sorted(missing))}")
            data = note.model_dump()
            data["source"] = f"pack:{self.name}@{self.version}"
            if not note.applies_to:
                data["applies_to"] = self.applies_to
            stamped.append(StandingNote.model_validate(data))
        self.notes = stamped
        return self


def load_packs(user_dir: Path | None = USER_PACKS_DIR) -> tuple[list[RulePack], list[str]]:
    """Load validated packaged and user packs, preserving originals on invalid overrides."""
    loaded: dict[str, RulePack] = {}
    warnings: list[str] = []
    try:
        package_dir = files("parrot.sdd.conventions") / "packs"
        package_files = sorted(
            (item for item in package_dir.iterdir() if item.name.endswith(".yaml")), key=lambda p: p.name
        )
    except (OSError, ImportError, ModuleNotFoundError) as exc:
        package_files = []
        warnings.append(f"Cannot load packaged packs: {exc}")

    directories = [(package_files, "package")]
    if user_dir is not None:
        try:
            user_files = sorted(user_dir.glob("*.yaml"))
        except OSError as exc:
            user_files = []
            warnings.append(f"Cannot load user packs from {user_dir}: {exc}")
        directories.append((user_files, "user"))

    for candidates, origin in directories:
        for candidate in candidates:
            try:
                data = yaml.safe_load(candidate.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("pack must be a YAML mapping")
                pack = RulePack.model_validate({**data, "origin": origin})
            except Exception as exc:  # a malformed user pack must never stop an install
                warnings.append(f"Skipping pack {candidate.name}: {exc}")
                continue
            if origin == "user" and pack.name in loaded:
                warnings.append(f"User pack {pack.name} replaces the existing pack")
            loaded[pack.name] = pack
    return sorted(loaded.values(), key=lambda pack: pack.name), warnings


def select_packs(packs: Sequence[RulePack], profile: StackProfile, tracked_files: Sequence[str]) -> list[RulePack]:
    """Select packs matching all signals and at least one optional file pattern."""
    return sorted(
        (
            pack
            for pack in packs
            if all(signal in profile.signals for signal in pack.detect.signals)
            and (
                not pack.detect.any_files
                or any(_glob_match(path, pattern) for path in tracked_files for pattern in pack.detect.any_files)
            )
        ),
        key=lambda pack: pack.name,
    )
