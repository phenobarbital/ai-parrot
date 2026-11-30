"""Offline probe-agent contracts and request-path integration tests."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from parrot.skills.parsers import parse_skill_file


def _load_probe_module() -> ModuleType:
    """Load the tracked example by path; examples is not a Python package."""
    path = Path(__file__).resolve().parents[4] / "examples/skills/probe_agent.py"
    spec = importlib.util.spec_from_file_location("feat910_probe_agent", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load probe module at {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_probe_factory_isolated_and_unconfigured(tmp_path: Path) -> None:
    """The factory honors the supplied root and attribute overrides."""
    module = _load_probe_module()
    caller_root = tmp_path / "caller-owned"
    framework_root = tmp_path / "framework-default"
    llm_calls: list[tuple[str, dict[str, object]]] = []

    def stub_configure_llm(agent: object, llm: str, **kwargs: object) -> object:
        """Record provider construction without creating a real client."""
        llm_calls.append((llm, kwargs))
        return object()

    def unexpected_configuration(*args: object, **kwargs: object) -> None:
        """Fail if either asynchronous configuration path is invoked."""
        raise AssertionError("the probe factory must not configure the agent")

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr("parrot.conf.AGENTS_DIR", framework_root)
        monkeypatch.setattr(module.SkillProbeAgent, "configure_llm", stub_configure_llm)
        monkeypatch.setattr(module.SkillProbeAgent, "configure", unexpected_configuration)
        monkeypatch.setattr(module.SkillProbeAgent, "_configure_skill_registry", unexpected_configuration)

        agent = module.build_probe_agent(
            caller_root,
            skill_max_tokens=321,
            skill_registry_inject_context=True,
            prompt_caching=True,
            injection_detection=False,
            use_tools=False,
        )

    assert isinstance(agent, module.SkillProbeAgent)
    assert agent.name == "skill-probe"
    assert agent._resolve_agents_dir() == caller_root
    assert agent.skill_max_tokens == 321
    assert agent.skill_registry_inject_context is True
    assert agent._prompt_caching is True
    assert agent._configured is False
    assert agent._skill_registry is None
    assert len(llm_calls) == 1
    assert llm_calls[0][0] == "google:gemini-3.8-flash"
    assert not caller_root.exists()
    assert not framework_root.exists()


def test_probe_skill_markers_are_distinct(tmp_path: Path) -> None:
    """Both tracked skill files parse and carry only their own marker."""
    module = _load_probe_module()
    resumen = parse_skill_file(module.PROBE_SKILLS_DIR / "resumen.md")
    factura = parse_skill_file(module.PROBE_SKILLS_DIR / "factura.md")

    assert resumen.name == "resumen"
    assert resumen.triggers == ["/resumen"]
    assert factura.name == "factura"
    assert factura.triggers == ["/factura"]
    assert 0 < resumen.token_count <= 1500
    assert 0 < factura.token_count <= 1500
    assert module.MARK_RESUMEN in resumen.template_body
    assert module.MARK_RESUMEN not in factura.template_body
    assert module.MARK_FACTURA in factura.template_body
    assert module.MARK_FACTURA not in resumen.template_body
    assert not any(tmp_path.iterdir())
