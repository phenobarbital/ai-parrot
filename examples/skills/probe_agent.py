"""Isolated example agent for on-demand skill verification."""

from pathlib import Path
from typing import Any, List

from parrot.bots.agent import BasicAgent
from parrot.skills import SkillRegistryMixin

PROBE_SKILLS_DIR: Path = Path(__file__).parent / "probe_skills"
MARK_RESUMEN: str = "MARCADOR-RESUMEN-7731"
MARK_FACTURA: str = "MARCADOR-FACTURA-9942"


class SkillProbeAgent(SkillRegistryMixin, BasicAgent):
    """Probe agent for skill discovery, activation and routing; not server-registered."""

    skill_paths: List[Path] = [PROBE_SKILLS_DIR]


def build_probe_agent(
    agents_dir: Path,
    *,
    llm: str = "google:gemini-3.8-flash",
    **overrides: Any,
) -> SkillProbeAgent:
    """Construct an unconfigured probe rooted in the supplied directory."""
    agent = SkillProbeAgent(name="skill-probe", llm=llm, **overrides)
    agent._agents_dir = Path(agents_dir)
    for attribute, value in overrides.items():
        setattr(agent, attribute, value)
    return agent
