# TASK-6304: Catalog-backed read-only A2UIAuthoringToolkit

**Feature**: FEAT-1002 — Catalog-driven A2UI authoring skill
**Spec**: `sdd/specs/a2ui-authoring-skill.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6303
**Assigned-to**: unassigned

---

## Context

Implements spec §3 Module 2 (Catalog-backed authoring toolkit) for FEAT-1002.
A skill file alone cannot invoke Python catalog exports, renderer capability lookup, or
strict LLM-origin validators. `A2UIAuthoringToolkit` subclasses `SkillFileToolkit` in
`ai-parrot-tools` to expose a private read-only skill registry alongside live local catalog
inspection and validation under the `a2ui_` tool prefix.

---

## Scope

**Ladder**: R7 · reuses `SkillFileToolkit` `packages/ai-parrot/src/parrot/skills/tools.py:381`; catalog export `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py:254`; validators `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:497,1024`. No agent-callable catalog/validator adapter exists (§6 N2). · est. ~200 Python lines

- Create `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/__init__.py` exporting `A2UIAuthoringToolkit`.
- Subclass `SkillFileToolkit` with `tool_prefix = "a2ui"`, `auto_open = True`, `learned_dir=None`, a private per-instance `SkillFileRegistry` pointing at the bundled package `skills/` directory, and `self.exclude_tools = ("save_learned_skill", "list_skill_commands")` set **after** `super().__init__()` so exactly four prefixed tools are generated: `a2ui_load_skill`, `a2ui_read_skill_asset`, `a2ui_describe_catalog`, and `a2ui_validate_surface`.
- Implement `async def _open(self) -> None` to parse the bundled `parrot-a2ui-authoring` skill via `asyncio.to_thread(parse_skill_directory, ...)` and register it once via `SkillFileRegistry.add`, failing clearly if the bundle is missing, malformed, or exceeds `skill_max_tokens`.
- Implement `async def describe_catalog(...) -> ToolResult` supporting locally registered catalogs (`DEFAULT_CATALOG_ID`, `basic.BASIC_CATALOG_ID`, `viz_core.VIZ_CORE_CATALOG_ID`), `detail="guide"` (default, omitting full schemas) vs `detail="schema"`, live recomputation on every call, `schema_sha256(document)`, component origin restrictions (`tool_only`, `requires_actions`), and optional renderer capabilities via `get_a2ui_renderer` without instantiating or rendering.
- Implement `async def validate_surface(self, envelope: dict[str, Any], inline: bool = False) -> ToolResult` with no `origin` parameter, parsing with `A2UIAgentMessage.model_validate`, requiring `create_surface` (`A2UI_EXPECTED_CREATE`), running `validate_message` (`A2UI_WIRE_INVALID`) and `validate_envelope(create_surface, origin=ProducerOrigin.LLM, props_mode="raise", allow_interactions=not inline)`, and returning normalized `serialize(message)` on success or structured issues (without tracebacks or raw Pydantic input values) on failure.
- Create `packages/ai-parrot-tools/tests/test_a2ui_authoring_toolkit.py` covering exact tool surface, on-demand reads and traversal/SKILL.md rejection, dynamic phase-gate changes, catalog/renderer error codes, strict LLM-origin boundary checks, wire/output types, non-mutation of caller-owned JSON, and missing/malformed/oversize bundle failures.

**NOT in scope**: Packaged skill/recipe authoring (TASK-6303), `BasicAgent` activation/configure wiring (TASK-6305), wiki documentation (TASK-6306), network catalog fetching, catalog caching, persistence, rendering, or modifying `parrot/outputs/a2ui/` or `parrot/skills/`.

**Parallelism**: `parallel: true`. Depends on TASK-6303 (bundled `skills/parrot-a2ui-authoring/` assets and package-data configuration loaded by `A2UIAuthoringToolkit._open`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/__init__.py` | CREATE | `A2UIAuthoringToolkit` implementation with `_open`, `describe_catalog`, and `validate_surface` |
| `packages/ai-parrot-tools/tests/test_a2ui_authoring_toolkit.py` | CREATE | Unit tests covering tool surface, sandboxed reads, dynamic catalog/renderer responses, and LLM-origin validation |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `c7381f0626` on 2026-12-09.

### Verified Imports
```python
from parrot.skills.tools import SkillFileToolkit  # verified: packages/ai-parrot/src/parrot/skills/tools.py:381
from parrot.skills.file_registry import SkillFileRegistry  # verified: packages/ai-parrot/src/parrot/skills/file_registry.py:16
from parrot.skills.parsers import parse_skill_directory  # verified: packages/ai-parrot/src/parrot/skills/parsers.py:176
from parrot.tools.abstract import ToolResult  # verified: packages/ai-parrot/src/parrot/tools/abstract.py:392
from parrot.outputs.a2ui.catalog import (
    basic,
    catalog_header_instructions,
    list_components,
    parrot,
    validate_envelope,
    validate_message,
    viz_core,
)  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py:259,310,497,1024
from parrot.outputs.a2ui.catalog.base import (
    CatalogValidationError,
    ComponentDefinition,
    DEFAULT_CATALOG_ID,
    PARROT_CATALOG_VERSION,
    ProducerOrigin,
)  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py:53,56,171,306,389
from parrot.outputs.a2ui.catalog.export import export_catalog_definition, schema_sha256  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py:254,374
from parrot.outputs.a2ui.models import A2UIAgentMessage  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/models.py:695
from parrot.outputs.a2ui.serialization import serialize  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/serialization.py:104
from parrot.outputs.a2ui.renderers import get_a2ui_renderer  # verified: packages/ai-parrot/src/parrot/outputs/a2ui/renderers/__init__.py:141
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/skills/tools.py:412-430
class SkillFileToolkit(AbstractToolkit):
    def __init__(
        self,
        file_registry: SkillFileRegistry,
        learned_dir: Optional[Path] = None,
        max_asset_bytes: int = 64 * 1024,
        *,
        view_provider: Optional[Callable[[], Any]] = None,
        on_saved: Optional[Callable[[], Awaitable[None]]] = None,
        **kwargs,
    ) -> None:
        ...
        # IMPORTANT: when learned_dir is None, SkillFileToolkit.__init__ assigns:
        #   self.exclude_tools = ("save_learned_skill",)
        # Set self.exclude_tools = ("save_learned_skill", "list_skill_commands") AFTER super().__init__()!

# packages/ai-parrot/src/parrot/skills/file_registry.py:28,179
class SkillFileRegistry:
    def __init__(self, skills_dir: Path, learned_dir: Optional[Path] = None, *, max_tokens: Optional[int] = None) -> None: ...
    def add(self, skill: SkillDefinition) -> None: ...

# packages/ai-parrot/src/parrot/tools/toolkit.py:435,464,544
class AbstractToolkit(ServerManagedToolkit, ABC):
    tool_prefix: str | None = None
    auto_open: bool  # inherited from ServerManagedToolkit
    async def _open(self) -> None: ...
    async def _ensure_open(self) -> None: ...
    def get_tools(self, permission_context=None, resolver=None) -> list[AbstractTool]: ...

# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py:254,374
def export_catalog_definition(*, catalog_id: str = DEFAULT_CATALOG_ID, include_basic: bool = True, executor: FunctionExecutor | None = None) -> dict[str, Any]: ...
def schema_sha256(document: dict[str, Any]) -> str: ...

# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/basic/__init__.py:90,205
BASIC_CATALOG_ID: Final[str]  # "https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json"
def load_spec(name: SpecName) -> dict: ...  # pass "catalog"

# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/viz_core/__init__.py:28
VIZ_CORE_CATALOG_ID: Final[str]  # "https://ai-parrot.dev/a2ui/catalogs/viz-core/1.0/catalog.json"

# packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py:306,389
class ComponentDefinition(BaseModel):
    name: str
    catalog_id: str
    requires_actions: bool
    is_primitive: bool
    tool_only: bool
class CatalogValidationError(CatalogError):
    code: str | None
    issues: list[dict[str, Any]]
```

### Does NOT Exist
- ~~`parrot.outputs.a2ui.toolkit`~~ — does not exist; concrete toolkits belong under `parrot_tools`.
- ~~`parrot.outputs.a2ui.catalog.export_catalog_definition`~~ — lives in `parrot.outputs.a2ui.catalog.export`, NOT re-exported from `parrot.outputs.a2ui.catalog`.
- ~~`parrot.outputs.a2ui.catalog.parrot.PARROT_CATALOG_ID`~~ — does not exist; use `DEFAULT_CATALOG_ID`.
- ~~`origin` parameter on `validate_surface`~~ — forbidden by trust boundary (spec §2, AC6); always pass `origin=ProducerOrigin.LLM`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/__init__.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-tools/tests/test_a2ui_authoring_toolkit.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/tools.py#SkillFileToolkit",
    "sym:packages/ai-parrot/src/parrot/skills/file_registry.py#SkillFileRegistry",
    "sym:packages/ai-parrot/src/parrot/skills/parsers.py#parse_skill_directory",
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#ToolResult",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#catalog_header_instructions",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#list_components",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#validate_message",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/__init__.py#validate_envelope",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py#DEFAULT_CATALOG_ID",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py#PARROT_CATALOG_VERSION",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py#ProducerOrigin",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py#CatalogValidationError",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/base.py#ComponentDefinition",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py#export_catalog_definition",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py#schema_sha256",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/models.py#A2UIAgentMessage",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/serialization.py#serialize",
    "sym:packages/ai-parrot/src/parrot/outputs/a2ui/renderers/__init__.py#get_a2ui_renderer"
  ]
}
```

---

## Implementation Notes

- **Critical gotcha**: `SkillFileToolkit.__init__` sets `self.exclude_tools = ("save_learned_skill",)` when `learned_dir is None` (`packages/ai-parrot/src/parrot/skills/tools.py:429-430`). Override `self.exclude_tools = ("save_learned_skill", "list_skill_commands")` *after* `super().__init__(...)` so `list_skill_commands` is excluded before `get_tools()` runs.
- Keep package skill directory resolution anchored to `Path(__file__).resolve().parent / "skills"` (never CWD, `AGENTS_DIR`, or `.agents/skills`).
- Do NOT cache catalog documents or instructions across calls; every `describe_catalog` call must recompute live so flipping `_interactions.ENABLED_FEATURES` between calls immediately changes `instructions`, `components`, `schema_sha256`, and `catalog_document`.
- For `basic.load_spec("catalog")`, note it is `@functools.cache`'d read-only — return a `copy.deepcopy` when including `catalog_document` so callers cannot mutate the cached dict.
- For Pydantic `ValidationError`, omit input values (`input`) and format `loc` as a JSON-pointer-like path (e.g. `"/createSurface/components/0"`). For `jsonschema.exceptions.ValidationError`, format `absolute_path` similarly.
- Never mutate the caller-supplied `envelope` dict in `validate_surface`.
- Run tests in worktree with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src:packages/ai-parrot-visualizations/src`; format with `black` (120 cols) and lint with `ruff check`.
- No Delegation Contract is signed: error normalization details, component metadata formatting, and comprehensive boundary tests require implementation judgment.

### References in Codebase
- `packages/ai-parrot/src/parrot/skills/tools.py:381-550` — `SkillFileToolkit` implementation and sandboxed `read_skill_asset`
- `packages/ai-parrot/src/parrot/outputs/a2ui/catalog/export.py:254-380` — live catalog export and canonical hashing
- `packages/ai-parrot/src/parrot/outputs/a2ui/renderers/__init__.py:141-188` — lazy renderer lookup and `capabilities`

---

## Implementation Blueprint

### Steps (in order)
1. Create `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/__init__.py` with `A2UIAuthoringToolkit`, `_open`, `describe_catalog`, and `validate_surface` — *why*: expose the exact four prefixed read-only tools backed by the packaged skill and live catalog/validators.
2. Create `packages/ai-parrot-tools/tests/test_a2ui_authoring_toolkit.py` covering tool surface, sandboxed reads, dynamic gate reflection, error codes, and LLM-origin validation — *why*: verify all M2 unit behaviors and trust boundaries deterministically.

### `packages/ai-parrot-tools/src/parrot_tools/a2ui_authoring/__init__.py` (CREATE)
```python
"""Read-only A2UI authoring toolkit backed by the packaged skill and live catalog."""
from __future__ import annotations

import asyncio
import copy
from pathlib import Path
from typing import Any, Literal

import jsonschema
from pydantic import ValidationError

from parrot.outputs.a2ui.catalog import (
    basic,
    catalog_header_instructions,
    list_components,
    parrot,  # noqa: F401
    validate_envelope,
    validate_message,
    viz_core,
)
from parrot.outputs.a2ui.catalog.base import (
    CatalogValidationError,
    DEFAULT_CATALOG_ID,
    PARROT_CATALOG_VERSION,
    ProducerOrigin,
)
from parrot.outputs.a2ui.catalog.export import export_catalog_definition, schema_sha256
from parrot.outputs.a2ui.models import A2UIAgentMessage
from parrot.outputs.a2ui.renderers import get_a2ui_renderer
from parrot.outputs.a2ui.serialization import serialize
from parrot.skills.file_registry import SkillFileRegistry
from parrot.skills.parsers import parse_skill_directory
from parrot.skills.tools import SkillFileToolkit
from parrot.tools.abstract import ToolResult

__all__ = ["A2UIAuthoringToolkit"]

_SKILL_NAME = "parrot-a2ui-authoring"
_SKILLS_DIR = Path(__file__).resolve().parent / "skills"
_KNOWN_CATALOG_IDS = frozenset({DEFAULT_CATALOG_ID, basic.BASIC_CATALOG_ID, viz_core.VIZ_CORE_CATALOG_ID})


class A2UIAuthoringToolkit(SkillFileToolkit):
    """Read-only package skill and live A2UI contract; no publishing or execution."""

    tool_prefix: str = "a2ui"
    auto_open: bool = True

    def __init__(self, *, skill_max_tokens: int | None = None) -> None:
        """Own one package registry; no disk reads, tenant state or learned-skill writes."""
        self._skill_dir: Path = _SKILLS_DIR / _SKILL_NAME
        self._skill_max_tokens: int | None = skill_max_tokens
        registry = SkillFileRegistry(skills_dir=_SKILLS_DIR, learned_dir=None, max_tokens=skill_max_tokens)
        super().__init__(file_registry=registry, learned_dir=None)
        # Must follow super().__init__ because SkillFileToolkit sets exclude_tools when learned_dir is None.
        self.exclude_tools = ("save_learned_skill", "list_skill_commands")

    async def _open(self) -> None:
        """Parse the bundled skill off-loop, add it once; fail for missing/invalid/oversize assets."""
        # FILL IN: parse self._skill_dir via asyncio.to_thread(parse_skill_directory, self._skill_dir,
        # max_tokens=self._skill_max_tokens), verify name == _SKILL_NAME, and add to self._file_registry once
        # (idempotent if already present); raise clear error on missing/malformed/oversize bundle — bounded by AC3, AC10.
        raise NotImplementedError

    async def describe_catalog(
        self,
        catalog_id: str = DEFAULT_CATALOG_ID,
        detail: Literal["guide", "schema"] = "guide",
        renderer: Literal["interactive-html", "ssr_html", "pdf", "adaptive_cards"] | None = None,
    ) -> ToolResult:
        """Return current locally registered guidance/schema and optional declared renderer capabilities.

        Unknown catalog or unavailable renderer returns an error ToolResult; no external URI fetches.
        """
        # FILL IN: reject unknown catalog_id with A2UI_CATALOG_UNKNOWN error ToolResult; compute live document
        # (export_catalog_definition or deepcopy(basic.load_spec("catalog"))) and schema_sha256(document),
        # build guide header + offered component list with tool_only/requires_actions restrictions + protocol_version
        # + catalog_version (PARROT_CATALOG_VERSION for DEFAULT_CATALOG_ID else None); include catalog_document ONLY
        # when detail == "schema"; if renderer given, call get_a2ui_renderer(renderer) and dump capabilities
        # (ImportError -> A2UI_RENDERER_UNAVAILABLE error ToolResult) — bounded by spec §2 Catalog access contract, AC4, AC5, AC7.
        raise NotImplementedError

    async def validate_surface(self, envelope: dict[str, Any], inline: bool = False) -> ToolResult:
        """Validate one create through wire and LLM-origin catalog checks; return normalized success or issues.

        Never accept an origin override, execute actions, fetch linked data, persist or render the input.
        """
        # FILL IN: parse envelope via A2UIAgentMessage.model_validate (ValidationError -> A2UI_WIRE_INVALID without
        # input values, JSON-pointer paths); require message.create_surface (else A2UI_EXPECTED_CREATE); run
        # validate_message(message) (jsonschema.ValidationError -> A2UI_WIRE_INVALID) and
        # validate_envelope(message.create_surface, origin=ProducerOrigin.LLM, props_mode="raise",
        # allow_interactions=not inline) (CatalogValidationError -> preserve issues); return ToolResult(status="done",
        # result={"valid": True, "envelope": serialize(message)}) on success or ToolResult(success=False,
        # status="error", result=None, error=..., metadata={"issues": [...]}) on failure — bounded by spec §2 Validation
        # and trust boundary & AC6.
        raise NotImplementedError
```
**Why this shape**: Follows spec §3 M2's exact class/method signatures and docstrings, isolates the package registry per instance, enforces `exclude_tools` after `super().__init__`, and keeps every catalog/validation path strictly local and LLM-origin.

### `packages/ai-parrot-tools/tests/test_a2ui_authoring_toolkit.py` (CREATE)
```python
"""Unit tests for A2UIAuthoringToolkit."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID
from parrot.outputs.a2ui.catalog.parrot import _interactions
from parrot_tools.a2ui_authoring import A2UIAuthoringToolkit

SKILL_DIR = Path(__file__).resolve().parents[1] / "src" / "parrot_tools" / "a2ui_authoring" / "skills" / "parrot-a2ui-authoring"


class TestA2UIAuthoringToolkit:
    def test_exact_tool_surface_and_schemas(self) -> None:
        """Exposes exactly the four a2ui_* tools with no learned-skill writes or origin parameter."""
        # FILL IN: assert tool names == {"a2ui_load_skill", "a2ui_read_skill_asset", "a2ui_describe_catalog",
        # "a2ui_validate_surface"}; inspect validate_surface schema to confirm no 'origin' arg and describe_catalog
        # schema rejects unknown detail/renderer — bounded by AC2, AC4, AC6.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_on_demand_reads_and_sandbox(self) -> None:
        """Loads bundled skill/assets on demand and blocks traversal and SKILL.md reads."""
        # FILL IN: execute generated tools after _ensure_open(); assert load_skill returns body + 8 assets,
        # read_skill_asset reads widget.md/widget.json, and "../SKILL.md" / "SKILL.md" fail — bounded by AC3.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_dynamic_catalog_and_renderer_errors(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Reflects gate flips between calls without recreation and handles unknown/unavailable targets."""
        # FILL IN: compare describe_catalog(detail="guide") and detail="schema" before and after monkeypatching
        # _interactions.ENABLED_FEATURES; assert guide omits catalog_document; test A2UI_CATALOG_UNKNOWN and
        # A2UI_RENDERER_UNAVAILABLE — bounded by AC4, AC5, AC7.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_validate_surface_strict_llm_boundary(self) -> None:
        """Accepts valid createSurface without mutating input and rejects wire/origin/inline violations."""
        # FILL IN: test valid packaged example (non-mutated), legacy/bare/update (A2UI_WIRE_INVALID /
        # A2UI_EXPECTED_CREATE), unknown component, dangling child, action, linked descriptor, HtmlDocument,
        # invalid cosmetic prop, inline interaction, and absence of input dumps/tracebacks — bounded by AC6.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_open_fails_for_missing_malformed_or_oversize_bundle(self, tmp_path: Path) -> None:
        """Missing, malformed, or oversize skill bundle fails _open cleanly."""
        # FILL IN: point a toolkit instance at missing, malformed frontmatter, and low skill_max_tokens bundles
        # and verify _open raises clearly — bounded by AC10.
        raise NotImplementedError
```
**Why this shape**: Exercises the real generated toolkit tools, live catalog gates, and strict LLM-origin validator using the packaged examples directly with zero duplicated fixtures.

### FILL IN checklist
- [ ] `A2UIAuthoringToolkit._open` — parse bundled skill off-loop and register once; bounded by AC3, AC10.
- [ ] `A2UIAuthoringToolkit.describe_catalog` — live guide/schema response, component origin metadata, `schema_sha256`, and optional renderer capabilities/errors; bounded by spec §2 Catalog access contract, AC4, AC5, AC7.
- [ ] `A2UIAuthoringToolkit.validate_surface` — wire + strict `ProducerOrigin.LLM` catalog validation with normalized error issues and zero input mutation/leakage; bounded by spec §2 Validation and trust boundary & AC6.
- [ ] `test_a2ui_authoring_toolkit.py` — complete all five unit test methods covering every §4 M2 row; bounded by spec §4 & AC2–AC7, AC10.

---

## Acceptance Criteria

- [ ] `A2UIAuthoringToolkit().get_tools()` exposes exactly four tools: `a2ui_load_skill`, `a2ui_read_skill_asset`, `a2ui_describe_catalog`, and `a2ui_validate_surface`, with no `save_learned_skill`, `list_skill_commands`, or `origin` parameter (AC2, AC6).
- [ ] `a2ui_load_skill` and `a2ui_read_skill_asset` load the bundled skill and all eight flat assets while blocking path traversal and `SKILL.md` as an asset (AC3).
- [ ] `a2ui_describe_catalog` recomputes live on every call (reflecting `_interactions.ENABLED_FEATURES` changes without recreating the toolkit), omits `catalog_document` when `detail="guide"`, includes it when `detail="schema"`, rejects unknown catalog IDs with `A2UI_CATALOG_UNKNOWN`, and reports missing renderer backends with `A2UI_RENDERER_UNAVAILABLE` without instantiating/rendering or making network requests (AC4, AC5, AC7).
- [ ] `a2ui_validate_surface` parses with `A2UIAgentMessage.model_validate`, rejects non-create envelopes (`A2UI_EXPECTED_CREATE`) and wire errors (`A2UI_WIRE_INVALID`), enforces `validate_envelope(..., origin=ProducerOrigin.LLM, props_mode="raise", allow_interactions=not inline)`, never mutates caller input, and omits tracebacks/raw input dumps (AC6).
- [ ] Missing, malformed, or oversize skill bundles raise an actionable error during `_open()` (AC10).
- [ ] All tests pass, `ruff check` and `black --check` pass, and public toolkit docstrings clearly document input/output/error contracts (AC11, §10).

---

## Validation Commands

- `pytest packages/ai-parrot-tools/tests/test_a2ui_authoring_toolkit.py -q`

---

## Test Specification

See the scaffold in `packages/ai-parrot-tools/tests/test_a2ui_authoring_toolkit.py` above. Run with:
```bash
PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src:packages/ai-parrot-visualizations/src \
  pytest packages/ai-parrot-tools/tests/test_a2ui_authoring_toolkit.py -v
```
Verify per-test gate monkeypatching restores `_interactions.ENABLED_FEATURES` cleanly.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug a2ui-authoring-skill --feature-id FEAT-1002`)
2. **Read the spec** at `sdd/specs/a2ui-authoring-skill.spec.md` for full context
3. **Check dependencies** — confirm `TASK-6303` is `"done"` in `sdd/tasks/index/a2ui-authoring-skill.json`
4. **Verify the Codebase Contract** — confirm imports and signatures before writing code
5. **Update status** in `sdd/tasks/index/a2ui-authoring-skill.json` → `"in-progress"` and commit only the index
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:` marker, and leave zero placeholders
7. **Verify** — run the Validation Commands plus `black --check` and `ruff check`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6304 a2ui-authoring-skill verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6304
- Feature: a2ui-authoring-skill
- Implementation SHA: 1351759fdf05b3f3d74902ef94a405e66eb0099b
- Closed at (UTC): 2026-12-09T19:35:51+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 2 · Duration: 640s · Tokens: 6.8M in / 24k out. Note: stray debug_action.py removed by orchestrator before merge. |
