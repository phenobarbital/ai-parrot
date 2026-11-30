# TASK-5766: Add an isolated probe agent and two marker skills

**Feature**: FEAT-910 — Skill token limit, /trigger caching and question-routed skill loading
**Spec**: `sdd/specs/skill-token-limit-and-trigger-caching.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5762
**Assigned-to**: unassigned

## Context

Implements spec §3 M9 — example foundation, its §4 tests and the matching §5 acceptance criteria.
Preserve the existing skill discovery, tenant isolation and provider abstractions.

## Scope

- Create SkillProbeAgent and build_probe_agent with caller-owned agents_dir and unconfigured construction.
- Add resumen and factura file skills with distinct marker strings and valid triggers frontmatter.
- Create the initial offline test file with path-based example loading and factory/fixture contract tests.
- Never register the probe with the application or write to the real agents directory.

**NOT in scope**: unrelated refactors, dependency changes, client base changes, prompt-layer reordering, sticky activation or per-skill/per-tenant caps.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `examples/skills/probe_agent.py` | CREATE | Unconfigured construction lets offline tests replace IO/model dependencies before either configure path runs. |
| `examples/skills/probe_skills/resumen.md` | CREATE | A distinctive marker makes accidental skill-body injection observable. |
| `examples/skills/probe_skills/factura.md` | CREATE | A second unrelated skill distinguishes selection from unconditional injection. |
| `packages/ai-parrot/tests/integration/test_skill_on_demand.py` | CREATE | This task owns the reusable path loader; the next task adds real request-path tests to the same file. |

## Codebase Contract (Anti-Hallucination)

Existing references and anchors verified against `cdb673ce12` on dev. Dependency-produced APIs are explicitly marked;
re-read them after dependencies land. Never treat a planned symbol as already present.

### Verified Imports

```python
from __future__ import annotations
import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any, List
from parrot.bots.agent import BasicAgent
from parrot.skills import SkillRegistryMixin
from parrot.skills.parsers import parse_skill_file
import pytest
```

Standard-library imports are runtime-provided. Pydantic, numpy, pytest, frontmatter and tiktoken are already declared
in workspace/package pyproject.toml; do not introduce dependencies. Relative imports above resolve within the declared module.
New sibling symbols belong to this task or its named dependencies, as distinguished below.

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/bots/agent.py:41 — BasicAgent
class BasicAgent(AgentMemoryMixin, Chatbot, NotificationMixin):
# packages/ai-parrot/src/parrot/skills/mixin.py:47 — SkillRegistryMixin
class SkillRegistryMixin:
# packages/ai-parrot/src/parrot/skills/mixin.py:290 — SkillRegistryMixin._resolve_agents_dir
def _resolve_agents_dir(self) -> Optional[Path]:
# packages/ai-parrot/src/parrot/skills/mixin.py:313 — SkillRegistryMixin._configure_skill_registry
async def _configure_skill_registry(self) -> None:
# packages/ai-parrot/src/parrot/skills/parsers.py:69 — parse_skill_file
def parse_skill_file(file_path: Path) -> SkillDefinition:
```

### Does NOT Exist

- examples/skills/probe_agent.py and both marker fixtures are new; examples is not an importable package.
- No server registration for SkillProbeAgent is wanted.
- The default model comes from the approved spec, not a new provider integration.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "examples/skills/probe_agent.py",
      "action": "CREATE"
    },
    {
      "path": "examples/skills/probe_skills/resumen.md",
      "action": "CREATE"
    },
    {
      "path": "examples/skills/probe_skills/factura.md",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/integration/test_skill_on_demand.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/agent.py#BasicAgent",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._resolve_agents_dir",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._configure_skill_registry",
    "sym:packages/ai-parrot/src/parrot/skills/parsers.py#parse_skill_file"
  ]
}
```

## Implementation Notes

**Parallel**: true

**Parallelism notes**: Consumes new SkillRegistryMixin settings/report interfaces from TASK-5762; creates the probe module, fixture skills and initial offline suite for later integration tasks.

Keep diffs within the declared files. Use typed, documented interfaces, async IO and existing logging.
The blueprint gaps below are planning scaffolds only: completed source/test/data files must contain no unfinished placeholders.

## Implementation Blueprint

### Steps (in order)

1. Create isolated factory and valid fixtures because both offline and live suites must use the same real agent.
2. Load by path because examples has no package contract.
3. Force-add only the new example Python path because .gitignore ignores examples/**/*.py.

### `examples/skills/probe_agent.py` (CREATE)

```python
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

def build_probe_agent(agents_dir: Path, *, llm: str = "google:gemini-3.8-flash",
                      **overrides: Any) -> SkillProbeAgent:
    """Construct an unconfigured probe rooted in the supplied directory."""
    # FILL IN: construct with a stable name and llm; apply supported
    # constructor options and agent attribute overrides before configuration.
    # Set _agents_dir to Path(agents_dir); no default real-agent directory.
    # Callers await configure() and _configure_skill_registry(); do not run them here.
    raise NotImplementedError
```

**Why**: Unconfigured construction lets offline tests replace IO/model dependencies before either configure path runs.

### `examples/skills/probe_skills/resumen.md` (CREATE)

```markdown
---
name: resumen
description: Resume textos y documentos en puntos breves con sus ideas principales.
triggers:
  - /resumen
---

Resume el texto solicitado en un máximo de siete puntos claros.
Conserva los hechos del texto y no inventes información.
Incluye MARCADOR-RESUMEN-7731 en tu respuesta cuando uses estas instrucciones.
```

**Why**: A distinctive marker makes accidental skill-body injection observable.

### `examples/skills/probe_skills/factura.md` (CREATE)

```markdown
---
name: factura
description: Revisa facturas, sus importes, impuestos y totales e identifica datos faltantes.
triggers:
  - /factura
---

Revisa los datos de la factura proporcionada: conceptos, importes, impuestos y total.
Señala inconsistencias o información faltante sin inventar valores.
Incluye MARCADOR-FACTURA-9942 en tu respuesta cuando uses estas instrucciones.
```

**Why**: A second unrelated skill distinguishes selection from unconditional injection.

### `packages/ai-parrot/tests/integration/test_skill_on_demand.py` (CREATE)

```python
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
    # FILL IN: stub constructor-side external resources; inspect root/settings;
    # assert no configuration/model/HTTP calls and no real AGENTS_DIR writes.
    raise NotImplementedError

def test_probe_skill_markers_are_distinct(tmp_path: Path) -> None:
    """Both tracked skill files parse and carry only their own marker."""
    # FILL IN: load module, parse both fixtures and check names/triggers/body caps.
    raise NotImplementedError
```

**Why**: This task owns the reusable path loader; the next task adds real request-path tests to the same file.

### FILL IN checklist

- [ ] `examples/skills/probe_agent.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `examples/skills/probe_skills/resumen.md` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `examples/skills/probe_skills/factura.md` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] `packages/ai-parrot/tests/integration/test_skill_on_demand.py` — complete its stated edits/scaffold; satisfy the corresponding scope, test matrix and acceptance criteria.
- [ ] Recheck imports/anchors after dependencies; preserve their changes; remove every planning placeholder from implementation files.

## Acceptance Criteria

- [ ] Factory returns an unconfigured SkillProbeAgent rooted at the supplied Path and honors overrides before configuration.
- [ ] Both skills parse under the default cap, expose their expected triggers and contain distinct markers.
- [ ] The example is not server-registered; offline tests create no real AGENTS_DIR trees or network/model downloads.
- [ ] All three example files are tracked, including the git-ignored Python module.
- [ ] Focused validation passes; format touched Python with black (120 columns) and run ruff check on touched Python files.

## Validation Commands

- `pytest packages/ai-parrot/tests/integration/test_skill_on_demand.py -q`

## Test Specification

- test_probe_factory_isolated_and_unconfigured: root isolation, overrides, no configure side effects.
- test_probe_skill_markers_are_distinct: real parsing, names, trigger lists, body limits and marker isolation.


### Tracking the example

During implementation use `git add -f -- examples/skills/probe_agent.py` for that
specific ignored path, and explicit path staging for the two Markdown fixtures.
This planning run creates only task artifacts, not those example files.


## Agent Instructions

1. Use `$sdd-start TASK-5766`; implementation belongs in the feature worktree, never on dev.
2. Read `sdd/specs/skill-token-limit-and-trigger-caching.spec.md` and `sdd/tasks/index/skill-token-limit-and-trigger-caching.json`; all dependencies must be done.
3. Verify these contracts and dependency-produced anchors before editing. Change only declared files.
4. Use the shared activated environment; set PYTHONPATH to the changed distribution source roots in a worktree.
5. Run the Validation Commands and additional checks above; store logs under artifacts/logs/.
6. Commit only declared implementation files. Preserve unrelated staging.
7. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD;
   use CLI help for the current arguments. The finalizer owns the Completion Note and active-to-completed move.
8. Commit the resulting task/index state. Do not hand-close the task or fabricate verification evidence.

## Completion Note

Closed with `scripts/sdd/close_task.sh`, not `task finalize`: the finalizer only accepts the task at HEAD.

- Implementation merge: c042e58185. Fix commits: none.
- Validation: merge tier (wave 4), 25 passed.
- Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 379s · Tokens: n/a
