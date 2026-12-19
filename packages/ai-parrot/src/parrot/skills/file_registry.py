"""
Filesystem-based skill registry with eager loading.

Scans AGENTS_DIR/{agent_id}/skills/ (authored) and skills/learned/ (LLM-generated)
at configure time, discovers both single-file (``{name}.md``) and composite
(``{name}/SKILL.md``) skill layouts, validates, and indexes by trigger name.
"""
import asyncio
import logging
from pathlib import Path
from typing import Dict, Iterable, List, Optional

from .models import SkillDefinition, SkillLoadReject, SkillSource, SkillTokenLimitError, SkillTriggerConflict
from .parsers import discover_skills_in_dir, resolve_skill_max_tokens

class SkillFileRegistry:
    """Filesystem-based skill registry with eager loading.

    Loads .md skill files from a skills directory and an optional learned
    subdirectory, validates them, and indexes by trigger name in a dict.

    Args:
        skills_dir: Path to the authored skills directory.
        learned_dir: Path to the learned skills directory. Defaults to
            ``skills_dir / "learned"``.
    """

    def __init__(
        self,
        skills_dir: Path,
        learned_dir: Optional[Path] = None,
        *,
        max_tokens: Optional[int] = None,
    ) -> None:
        self.skills_dir = skills_dir
        self.learned_dir = learned_dir or skills_dir / "learned"
        self._skills: Dict[str, SkillDefinition] = {}  # trigger -> skill
        self._by_name: Dict[str, SkillDefinition] = {}  # name -> skill
        self._max_tokens = resolve_skill_max_tokens(max_tokens)
        self._rejects: List[SkillLoadReject] = []
        self._trigger_conflicts: List[SkillTriggerConflict] = []
        self._lock = asyncio.Lock()
        self.logger = logging.getLogger(__name__)

    @property
    def max_tokens(self) -> int:
        """Return the effective parser limit."""
        return self._max_tokens

    @property
    def rejects(self) -> List[SkillLoadReject]:
        """Return a defensive list copy of current rejects."""
        return list(self._rejects)

    @property
    def trigger_conflicts(self) -> List[SkillTriggerConflict]:
        """Defensive copy of the partial trigger collisions of the last load and hot-adds."""
        return list(self._trigger_conflicts)

    def record_rejects(self, rejects: Iterable[SkillLoadReject]) -> None:
        """Append records already logged by an external discovery operation."""
        self._rejects.extend(rejects)

    async def load(self) -> None:
        """Eagerly load all .md skill files from both directories."""
        self._skills.clear()
        self._by_name.clear()
        self._rejects.clear()
        self._trigger_conflicts.clear()
        authored = self._scan_dir(self.skills_dir, exclude_subdir="learned")
        learned = self._scan_dir(self.learned_dir)

        # Detect name collisions between authored and learned
        authored_names = {s.name for s in authored}
        learned_names = {s.name for s in learned}
        collisions = authored_names & learned_names

        if collisions:
            for name in sorted(collisions):
                detail = f"Skill name collision between authored and learned: '{name}' — both skipped"
                for skill in authored + learned:
                    if skill.name == name:
                        self._record_reject(skill, detail)

        # Register non-colliding skills
        for skill in authored + learned:
            if skill.name in collisions:
                continue
            self._register(skill)

    def _scan_dir(
        self,
        directory: Path,
        exclude_subdir: Optional[str] = None,
    ) -> List[SkillDefinition]:
        """Discover single-file and composite skills in ``directory``.

        Delegates to :func:`~parrot.skills.parsers.discover_skills_in_dir` so
        the per-agent registry honours the same per-directory contract as
        :class:`~parrot.skills.loader.SkillsDirectoryLoader`: both
        ``{name}.md`` and ``{name}/SKILL.md`` layouts are recognised. The
        ``exclude_subdir`` (typically ``"learned"``) is skipped so the learned
        subdirectory is not double-scanned as a composite skill.
        """
        exclude_names = {exclude_subdir} if exclude_subdir else set()
        return discover_skills_in_dir(
            directory,
            logger=self.logger,
            exclude_names=exclude_names,
            max_tokens=self._max_tokens,
            rejects=self._rejects,
        )

    def reject_file(self, path: Path, name: str, error: Exception) -> SkillLoadReject:
        """Record a hot-added skill file the parser refused; the caller logs the one warning."""
        if isinstance(error, SkillTokenLimitError):
            reject = SkillLoadReject(
                path=path,
                name=error.name,
                reason="token_limit",
                detail=str(error),
                token_count=error.token_count,
                max_tokens=error.max_tokens,
            )
        else:
            reject = SkillLoadReject(path=path, name=name, reason="invalid", detail=str(error))
        self._rejects.append(reject)
        return reject

    def _record_reject(self, skill: SkillDefinition, detail: str) -> None:
        """Record and warn about one registration rejection."""
        reject = SkillLoadReject(
            path=skill.file_path,
            name=skill.name,
            reason="invalid",
            detail=detail,
        )
        self._rejects.append(reject)
        self.logger.warning(
            "Skill rejected: %s: %s (%s)",
            reject.name,
            reject.reason,
            reject.detail,
        )

    def _register(self, skill: SkillDefinition) -> None:
        """Register a skill by name and all its triggers."""
        # Files under learned_dir are agent-authored whatever their frontmatter claims.
        if skill.file_path.resolve().is_relative_to(self.learned_dir.resolve()):
            skill = skill.model_copy(update={"source": SkillSource.LEARNED})
        if skill.name in self._by_name:
            detail = f"Duplicate skill name '{skill.name}' — skipping duplicate"
            self._record_reject(skill, detail)
            return

        self._by_name[skill.name] = skill
        skipped: List[str] = []
        owners: Dict[str, str] = {}
        for trigger in skill.triggers:
            if trigger in self._skills:
                skipped.append(trigger)
                owners[trigger] = self._skills[trigger].name
                continue
            self._skills[trigger] = skill
        if skipped:
            self._trigger_conflicts.append(
                SkillTriggerConflict(
                    path=skill.file_path,
                    name=skill.name,
                    skipped_triggers=skipped,
                    owners=owners,
                )
            )
            self.logger.warning(
                "Skill '%s' loaded with %d trigger collision(s): %s already registered by %s",
                skill.name,
                len(skipped),
                ", ".join(f"'{trigger}'" for trigger in skipped),
                ", ".join(f"'{trigger}' -> '{owners[trigger]}'" for trigger in skipped),
            )

    def get(self, trigger: str) -> Optional[SkillDefinition]:
        """Look up a skill by its trigger name.

        Args:
            trigger: The trigger string, e.g. ``"/resumen"``.

        Returns:
            The matching SkillDefinition or None.
        """
        return self._skills.get(trigger)

    def get_by_name(self, name: str) -> Optional[SkillDefinition]:
        """Look up a skill by its name.

        Args:
            name: The skill name as declared in the frontmatter ``name:`` field.

        Returns:
            The matching SkillDefinition or None if not found.
        """
        return self._by_name.get(name)

    def add(self, skill: SkillDefinition) -> None:
        """Hot-add a skill. Used for learned skills saved during session.

        Args:
            skill: The validated SkillDefinition to add.
        """
        self._register(skill)

    def list_skills(self) -> List[SkillDefinition]:
        """Return all loaded skills."""
        return list(self._by_name.values())

    def has_trigger(self, trigger: str) -> bool:
        """Check if a trigger is registered.

        Args:
            trigger: The trigger string to check.
        """
        return trigger in self._skills
