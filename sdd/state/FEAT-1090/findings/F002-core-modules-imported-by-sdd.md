---
id: F002
query_id: Q011
type: grep
intent: "Core modules that parrot.sdd imports (the SDD -> core contract to declare)."
executed_at: 2026-12-27T13:52:41Z
duration_ms: 1119
parent_id: null
depth: 0
lane_ids: [FC-002, FC-011]
---

# F002 — Core modules imported by parrot.sdd

## Summary

An AST pass over `packages/ai-parrot/src/parrot/sdd/**/*.py` finds 94 import statements of non-SDD `parrot.*` modules (41 module-level, 53 lazy inside functions) across 20 SDD files, naming 60 distinct core modules, 34 of them imported at module level somewhere. They cluster in `parrot.knowledge.wiki` (ledger, experience, procedure, decisions, claude_code, project), `parrot.flows.dev_loop` (mostly `sdd_coder`), `parrot.mcp`, `parrot.experts` and `parrot.launcher`; `parrot.conf`, `parrot.registry`, `parrot.bots.flows` and `parrot.e2e` (which ships in ai-parrot-server) are lazy-only. The raw rg pattern returns 99 lines; the 5 extra lines are placeholder examples inside packaged Markdown templates, not code (sdd/_assets/sdd/sdd_templates/brainstorm.md:196, sdd/_assets/sdd/sdd_templates/task.md:61, sdd/_assets/sdd/sdd_templates/task.md:246, sdd/_assets/sdd/sdd_templates/task.md:303, sdd/_assets/sdd/sdd_templates/spec.md:296). In addition, SDD scripts import the core `test_scope` kernel by filesystem path as a bare top-level module (not visible to this pattern) and reference two core modules as strings.

| Top-level area | Modules imported at module level | Modules imported lazily only |
|---|---|---|
| `parrot.bots` | — | `parrot.bots.flows.core.context`, `parrot.bots.flows.flow.flow` |
| `parrot.conf` | — | `parrot.conf` |
| `parrot.e2e` | — | `parrot.e2e.errors`, `parrot.e2e.evidence` |
| `parrot.experts` | `parrot.experts.contributions`, `parrot.experts.grid.loader`, `parrot.experts.grid.models` | `parrot.experts.bootstrap`, `parrot.experts.grid.compiler`, `parrot.experts.promotion`, `parrot.experts.stages.node` |
| `parrot.flows` | `parrot.flows.dev_loop.procs`, `parrot.flows.dev_loop.protected_paths`, `parrot.flows.dev_loop.sdd_coder.checkpoint`, `parrot.flows.dev_loop.sdd_coder.evidence`, `parrot.flows.dev_loop.sdd_coder.fidelity`, `parrot.flows.dev_loop.sdd_coder.optimization_models`, `parrot.flows.dev_loop.sdd_coder.telemetry`, `parrot.flows.dev_loop.task_scheduler` | `parrot.flows.dev_loop`, `parrot.flows.dev_loop.sdd_coder.complexity`, `parrot.flows.dev_loop.sdd_coder.complexity_collectors`, `parrot.flows.dev_loop.sdd_coder.complexity_models`, `parrot.flows.dev_loop.sdd_coder.lint`, `parrot.flows.dev_loop.sdd_coder.models`, `parrot.flows.dev_loop.sdd_coder.roster` |
| `parrot.knowledge` | `parrot.knowledge.wiki.decisions.consequences_render`, `parrot.knowledge.wiki.decisions.models`, `parrot.knowledge.wiki.decisions.render`, `parrot.knowledge.wiki.decisions.spec_audit`, `parrot.knowledge.wiki.decisions.spec_entries`, `parrot.knowledge.wiki.experience.fastpath`, `parrot.knowledge.wiki.experience.graduation`, `parrot.knowledge.wiki.experience.models`, `parrot.knowledge.wiki.experience.service`, `parrot.knowledge.wiki.experience.sync`, `parrot.knowledge.wiki.experience.transitions`, `parrot.knowledge.wiki.ledger.jira_export`, `parrot.knowledge.wiki.ledger.sdd_meta`, `parrot.knowledge.wiki.ledger.service`, `parrot.knowledge.wiki.procedure.index`, `parrot.knowledge.wiki.procedure.models`, `parrot.knowledge.wiki.procedure.plane`, `parrot.knowledge.wiki.procedure.producers`, `parrot.knowledge.wiki.procedure.resolver`, `parrot.knowledge.wiki.procedure.validate`, `parrot.knowledge.wiki.project` | `parrot.knowledge.wiki.claude_code`, `parrot.knowledge.wiki.claude_code.installer`, `parrot.knowledge.wiki.ledger.events`, `parrot.knowledge.wiki.ledger.log` |
| `parrot.launcher` | `parrot.launcher` | — |
| `parrot.mcp` | `parrot.mcp.portability` | `parrot.mcp.hosts`, `parrot.mcp.local_cli`, `parrot.mcp.toolkit_config`, `parrot.mcp.toolkit_install`, `parrot.mcp.toolkit_stale` |
| `parrot.registry` | — | `parrot.registry` |

15 lines match `packages/ai-parrot|tests/sdd` across `packages/ai-parrot/src/parrot/sdd/scripts`, `scripts/sdd` and the root `pyproject.toml`. Inside the packaged SDD scripts the only hit is a docstring; the hard-coded `packages/ai-parrot` paths are in the root shims: `heal_orphans.sh`, `close_task.sh` and `agy_hook.sh` compute `packages/ai-parrot/src` as the import root, `launch_worker.sh` executes the `flows/dev_loop/native_claude_sandbox.py` shim by file path, `check_asset_sync.py` pins `ASSETS_DIR`, and `regen_core_paths.py` pins the test-scope policy file. The root `pyproject.toml` hits are a `[tool.parrot.sdd]` section and native-artifact globs (their section header was not among the matched lines), not SDD source paths. A depth-1 follow-up on `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope` shows the selection kernel lives in core and names `scripts/sdd/select_tests.py` in its guard argv.

## Citations

- path: `packages/ai-parrot/src/parrot/sdd/cli.py`
  lines: 13, 250
  symbol: 1 module-level (13); 1 lazy (250)
  excerpt: |
    from parrot.launcher import InstallTargetError, install_root, require_primary_checkout
    from parrot.mcp.toolkit_stale import remove_stale_mcp_entries

- path: `packages/ai-parrot/src/parrot/sdd/experts_cli.py`
  lines: 20, 27, 28, 94, 95, 154, 155, 156, 157, 286, 338, 339
  symbol: 3 module-level (20, 27, 28); 9 lazy (94, 95, 154, 155, 156, 157, 286, 338, 339)
  excerpt: |
    from parrot.experts.contributions import (
    from parrot.experts.grid.loader import load_scopes
    from parrot.experts.grid.models import ScopeGrid
    from parrot.experts.bootstrap import load_experts
    from parrot.registry import agent_registry
    from parrot.bots.flows.core.context import FlowContext
    from parrot.bots.flows.flow.flow import AgentsFlow
    from parrot.experts.grid.compiler import compile_scope
    from parrot.experts.stages.node import EXPERT_REGISTRY_KEY
    from parrot.conf import AGENTS_DIR

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 33, 34, 429, 506, 585, 632, 669, 1316, 1317, 1325, 1562, 1563, 1587, 1984, 1997, 1998, 1999, 2042, 2065, 2087, 2232, 2327, 2340, 2362
  symbol: 2 module-level (33, 34); 22 lazy (429, 506, 585, 632, 669, 1316, 1317, 1325, 1562, 1563, 1587, 1984, 1997, 1998, 1999, 2042, 2065, 2087, 2232, 2327, 2340, 2362)
  excerpt: |
    from parrot.launcher import managed_launcher_on_path, script_path
    from parrot.mcp.portability import project_venv_active
    from parrot.knowledge.wiki.claude_code.installer import _load_settings, _write_settings  # lazy, as for ledger hooks
    from parrot.knowledge.wiki.claude_code.installer import _load_settings, _write_settings
    from parrot.knowledge.wiki.claude_code.installer import _load_settings, _write_settings
    from parrot.knowledge.wiki.claude_code.installer import _load_settings, _write_settings
    from parrot.knowledge.wiki.claude_code.installer import _load_settings
    from parrot.knowledge.wiki.claude_code import assets as claude_assets
    from parrot.knowledge.wiki.claude_code.installer import _git_hook_path
    from parrot.knowledge.wiki.claude_code.installer import _git_hook_path

- path: `packages/ai-parrot/src/parrot/sdd/jira_auto.py`
  lines: 20, 220
  symbol: 1 module-level (20); 1 lazy (220)
  excerpt: |
    from parrot.knowledge.wiki.ledger.jira_export import JiraSyncUnavailable, JiraWriter, build_writer
    from parrot.knowledge.wiki.ledger.service import LedgerService

- path: `packages/ai-parrot/src/parrot/sdd/launch_cli.py`
  lines: 69, 95, 129
  symbol: 0 module-level (-); 3 lazy (69, 95, 129)
  excerpt: |
    from parrot.flows.dev_loop import feature_launcher  # noqa: PLC0415
    from parrot.flows.dev_loop import feature_launcher  # noqa: PLC0415
    from parrot.flows.dev_loop import feature_launcher  # noqa: PLC0415

- path: `packages/ai-parrot/src/parrot/sdd/scripts/check_e2e_closeout.py`
  lines: 106, 107
  symbol: 0 module-level (-); 2 lazy (106, 107)
  excerpt: |
    from parrot.e2e.errors import E2EConfigError, E2EEvidenceError
    from parrot.e2e.evidence import verify_evidence

- path: `packages/ai-parrot/src/parrot/sdd/scripts/check_spec_consequences.py`
  lines: 17, 18, 19, 20, 21
  symbol: 5 module-level (17, 18, 19, 20, 21); 0 lazy (-)
  excerpt: |
    from parrot.knowledge.wiki.decisions.consequences_render import check_spec, render_spec
    from parrot.knowledge.wiki.decisions.models import AUDIT_NOT_CONFIGURED
    from parrot.knowledge.wiki.decisions.render import DEFAULT_BUDGET_TOKENS
    from parrot.knowledge.wiki.decisions.spec_audit import is_configured, open_consequence_service
    from parrot.knowledge.wiki.decisions.spec_entries import DECISIONS_HEADING, extract_block

- path: `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py`
  lines: 79, 80
  symbol: 2 module-level (79, 80); 0 lazy (-)
  excerpt: |
    from parrot.flows.dev_loop.protected_paths import is_protected_agent_config
    from parrot.flows.dev_loop.sdd_coder.fidelity import has_path_placeholder, is_declared_path, validate_path_placeholder

- path: `packages/ai-parrot/src/parrot/sdd/scripts/close_task.py`
  lines: 139, 140, 141
  symbol: 0 module-level (-); 3 lazy (139, 140, 141)
  excerpt: |
    from parrot.knowledge.wiki.ledger.events import LedgerEvent  # lazy: navconfig chdirs on import
    from parrot.knowledge.wiki.ledger.log import LedgerLog
    from parrot.knowledge.wiki.project import find_shared_root

- path: `packages/ai-parrot/src/parrot/sdd/scripts/experience_cli.py`
  lines: 13, 14, 15, 16, 17, 18
  symbol: 6 module-level (13, 14, 15, 16, 17, 18); 0 lazy (-)
  excerpt: |
    from parrot.knowledge.wiki.experience.graduation import graduate
    from parrot.knowledge.wiki.experience.models import Lesson, LessonDraft, LessonTrigger
    from parrot.knowledge.wiki.experience.service import ExperienceService
    from parrot.knowledge.wiki.experience.sync import export_shared, register_namespace, sync_global
    from parrot.knowledge.wiki.ledger.service import LedgerService
    from parrot.knowledge.wiki.project import find_shared_root

- path: `packages/ai-parrot/src/parrot/sdd/scripts/experience_hook.py`
  lines: 13, 24
  symbol: 2 module-level (13, 24); 0 lazy (-)
  excerpt: |
    from parrot.knowledge.wiki.experience.fastpath import (
    from parrot.knowledge.wiki.experience.transitions import on_outcome

- path: `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py`
  lines: 49, 50, 51
  symbol: 3 module-level (49, 50, 51); 0 lazy (-)
  excerpt: |
    from parrot.flows.dev_loop.sdd_coder.fidelity import check_fidelity, parse_task_files
    from parrot.flows.dev_loop.sdd_coder.optimization_models import EvidenceRef, ReviewArtifact, TaskCompletionEvidence
    from parrot.flows.dev_loop.sdd_coder.telemetry import resolve_durable_root

- path: `packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py`
  lines: 45, 46, 47, 48, 49, 50
  symbol: 0 module-level (-); 6 lazy (45, 46, 47, 48, 49, 50)
  excerpt: |
    from parrot.flows.dev_loop.procs import run_bounded
    from parrot.flows.dev_loop.sdd_coder.fidelity import has_path_placeholder
    from parrot.flows.dev_loop.sdd_coder.lint import _lint_deadline, run_lint_pass
    from parrot.flows.dev_loop.sdd_coder.models import LintConfig, LintReport, RosterConfig
    from parrot.mcp.local_cli import _resolve_root_and_config
    from parrot.mcp.toolkit_config import load_toolkits_config

- path: `packages/ai-parrot/src/parrot/sdd/scripts/migrate_index.py`
  lines: 28
  symbol: 1 module-level (28); 0 lazy (-)
  excerpt: |
    from parrot.knowledge.wiki.ledger.sdd_meta import read_declared_base_branch

- path: `packages/ai-parrot/src/parrot/sdd/scripts/procedure.py`
  lines: 12, 13, 14, 15, 16, 17, 18
  symbol: 7 module-level (12, 13, 14, 15, 16, 17, 18); 0 lazy (-)
  excerpt: |
    from parrot.knowledge.wiki.procedure.index import is_stale, read_index
    from parrot.knowledge.wiki.procedure.models import PLANE_DIR, ProcedureSpec, Resolution
    from parrot.knowledge.wiki.procedure.plane import ProcedurePlane
    from parrot.knowledge.wiki.procedure.producers import load_manifest, manifest_specs, skill_specs
    from parrot.knowledge.wiki.procedure.resolver import resolve
    from parrot.knowledge.wiki.procedure.validate import validate_graph
    from parrot.knowledge.wiki.project import find_shared_root

- path: `packages/ai-parrot/src/parrot/sdd/scripts/procedure_probes.py`
  lines: 14
  symbol: 1 module-level (14); 0 lazy (-)
  excerpt: |
    from parrot.knowledge.wiki.procedure.models import ProbeCheck, ProbeCost

- path: `packages/ai-parrot/src/parrot/sdd/scripts/review_checkpoint.py`
  lines: 24, 25, 35, 36, 37, 38
  symbol: 6 module-level (24, 25, 35, 36, 37, 38); 0 lazy (-)
  excerpt: |
    from parrot.flows.dev_loop.procs import git_env, run_bounded
    from parrot.flows.dev_loop.sdd_coder.checkpoint import (
    from parrot.flows.dev_loop.sdd_coder.evidence import EvidenceCorruptionError, ExecutionEvidenceStore
    from parrot.flows.dev_loop.sdd_coder.optimization_models import ReviewArtifact, ReviewCheckpoint
    from parrot.flows.dev_loop.sdd_coder.telemetry import resolve_durable_root
    from parrot.flows.dev_loop.task_scheduler import resolve_index_path

- path: `packages/ai-parrot/src/parrot/sdd/scripts/sdd_meta.py`
  lines: 15
  symbol: 1 module-level (15); 0 lazy (-)
  excerpt: |
    from parrot.knowledge.wiki.ledger.sdd_meta import (  # noqa: F401

- path: `packages/ai-parrot/src/parrot/sdd/scripts/task_complexity.py`
  lines: 34, 35, 36
  symbol: 0 module-level (-); 3 lazy (34, 35, 36)
  excerpt: |
    from parrot.flows.dev_loop.sdd_coder.complexity import evaluate_complexity
    from parrot.flows.dev_loop.sdd_coder.complexity_collectors import collect_complexity
    from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityPolicy

- path: `packages/ai-parrot/src/parrot/sdd/scripts/task_started.py`
  lines: 18, 19, 20
  symbol: 0 module-level (-); 3 lazy (18, 19, 20)
  excerpt: |
    from parrot.knowledge.wiki.ledger.events import LedgerEvent
    from parrot.knowledge.wiki.ledger.log import LedgerLog
    from parrot.knowledge.wiki.project import find_shared_root

- path: `packages/ai-parrot/src/parrot/sdd/cli.py`
  lines: 491-497
  symbol: `_LazyProxyGroup` string reference to core
  excerpt: |
    sdd.add_command(
        _LazyProxyGroup(
            "ledger",
            "parrot.knowledge.wiki.cli:ledger",
            help="Work ledger (same commands as `wikitoolkit ledger`; both spellings are valid).",
        ),
    )

- path: `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py`
  lines: 26-29, 176, 220, 260, 302-305, 514
  symbol: path-based import of the core `test_scope` kernel
  excerpt: |
        """Import the stdlib kernel by path as top-level `test_scope` (never `import parrot`)."""
        if str(_KERNEL_PARENT) not in sys.path:
            sys.path.insert(0, str(_KERNEL_PARENT))
        import test_scope  # noqa: PLC0415 — path-dependent import
        import test_scope.verdict as verdict_mod  # noqa: PLC0415 — path-dependent import
        import test_scope.layout as layout_mod  # noqa: PLC0415 — path-dependent import

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/guard.py`
  lines: 21
  symbol: `VERDICT_ARGV`
  excerpt: |
    VERDICT_ARGV: tuple[str, ...] = ("python", "scripts/sdd/select_tests.py", "--tier", "task", "--run", "--verdict")

- path: `scripts/sdd/heal_orphans.sh`
  lines: 10
  symbol: `_src`
  excerpt: |
    _src="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../packages/ai-parrot/src" 2>/dev/null && pwd || true)"

- path: `scripts/sdd/close_task.sh`
  lines: 11
  symbol: `_src`
  excerpt: |
    _src="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../packages/ai-parrot/src" 2>/dev/null && pwd || true)"

- path: `scripts/sdd/agy_hook.sh`
  lines: 19
  symbol: `src`
  excerpt: |
    src="$top/packages/ai-parrot/src"

- path: `scripts/sdd/launch_worker.sh`
  lines: 34
  symbol: exec of the dev_loop shim
  excerpt: |
    exec "$python_bin" "$repo_root/packages/ai-parrot/src/parrot/flows/dev_loop/native_claude_sandbox.py" \

- path: `scripts/sdd/check_asset_sync.py`
  lines: 27, 95-96
  symbol: `ASSETS_DIR`, `MONOREPO_TEXT_RE`
  excerpt: |
    ASSETS_DIR = Path("packages/ai-parrot/src/parrot/sdd/_assets")
    #: makes the four `tests/sdd_scripts/…` references count as monorepo paths.
    MONOREPO_TEXT_RE = re.compile(r"tests/sdd_scripts/|\bfrom navconfig\b|PYTHONPATH=|reference/sdd-insight/")

- path: `scripts/sdd/regen_core_paths.py`
  lines: 22-28
  symbol: `POLICY_PATH` and path pairs
  excerpt: |
    POLICY_PATH = Path("packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/policy.py")
        ("packages/ai-parrot/src/parrot/tools/", "packages/ai-parrot-tools/src/parrot_tools/"),
        ("packages/ai-parrot-tools/src/parrot_tools/", "packages/ai-parrot/src/parrot/tools/"),

- path: `packages/ai-parrot/src/parrot/sdd/scripts/check_e2e_closeout.py`
  lines: 7
  symbol: docstring reference
  excerpt: |
    ``tests/sdd_scripts/test_e2e_closeout_contract.py`` against the real

- path: `pyproject.toml`
  lines: 304-307, 319, 326-333
  symbol: `[tool.parrot.sdd]` and native-artifact settings
  excerpt: |
    [tool.parrot.sdd]
    # sdd-worker native sandbox: GitHub only through `gh` (api.github.com), never git/SSH to github.com.
    copy_globs = ["packages/ai-parrot/src/parrot/**/*.so"]
    pair_sources = ["packages/ai-parrot/src/parrot/**/*.pyx"]
    build_cwd = "packages/ai-parrot"
    manual_hint = "cd packages/ai-parrot && python setup.py build_ext --inplace"

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/policy.py`
  lines: 16
  symbol: `CORE_PATHS`
  excerpt: |
    CORE_PATHS: tuple[str, ...] = (  # FEAT-620: regenerated by scripts/sdd/regen_core_paths.py

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/baseline.py`
  lines: 30
  symbol: comment naming the root shim
  excerpt: |
    #: Module name the by-path load registers — the same one ``scripts/sdd/ensure_worktree.py``

- path: `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py`
  lines: 26-29
  symbol: kernel loader
  excerpt: |
        """Import the stdlib kernel by path as top-level `test_scope` (never `import parrot`)."""
        if str(_KERNEL_PARENT) not in sys.path:
            sys.path.insert(0, str(_KERNEL_PARENT))
        import test_scope  # noqa: PLC0415 — path-dependent import

## Notes

- Module-level core imports (hard at import time of the SDD module that carries them): `scripts/procedure.py` (7), `scripts/experience_cli.py` (6), `scripts/review_checkpoint.py` (6), `scripts/check_spec_consequences.py` (5), `experts_cli.py` (3), `scripts/finalize_task.py` (3), `installer.py` (2), `scripts/check_task_graph.py` (2), `scripts/experience_hook.py` (2), and one each in `cli.py`, `jira_auto.py`, `scripts/sdd_meta.py`, `scripts/migrate_index.py`, `scripts/procedure_probes.py`.
- Bare `test_scope` imports (the kernel lives at `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/`) occur in `sdd/scripts/select_tests.py` (15 statements), `cache_test_contract.py` (27, 39), `test_report.py` (25), `worktree_baseline.py` (41) and `worktree_environment.py` (554); how `_KERNEL_PARENT` is computed was not read — if it is derived from `__file__` relative to the SDD package, it breaks when SDD moves to another `src/` tree.
- A string constant `parrot.exe` at `sdd/installer.py:2288` matched the string scan but is a filename, not a module.
- Circularity: core modules that SDD imports (`knowledge/wiki/ledger/sdd_meta.py`, `ledger/service.py`, `ledger/jira_export.py`, `procedure/index.py`, `flows/dev_loop/sdd_coder/*`) themselves import `parrot.sdd` (FC-001).
- `parrot.e2e` is contributed by ai-parrot-server per the dispatch-table comment at `packages/ai-parrot/src/parrot/cli/__init__.py:199-200`, so `scripts/check_e2e_closeout.py` already has a lazy cross-distribution import.

- No per-package path→test mapping table was found inside `sdd/scripts` by this pattern; the mapping data (`CORE_PATHS`, layout, policy) is in core's `flows/dev_loop/test_scope/`, which SDD scripts load by path (`_KERNEL_PARENT`, definition not read). The contents of `CORE_PATHS` and `test_scope/layout.py` — i.e. whether a file under `packages/parrot-sdd/src/parrot/sdd/` would map to `packages/parrot-sdd/tests` or still to `packages/ai-parrot/tests/sdd` — were not read.
- `pytest.ini` and `ruff.toml` at the repo root mention `sdd` only in comments/marker descriptions (pytest.ini:14, 16; ruff.toml:14, 40); no path configuration there names the SDD package.
- The three shell shims set an import root of `packages/ai-parrot/src` only; after the move `parrot.sdd` would not be importable from that single root in a no-venv invocation.
- [cross-lane: type=wiki, intent=How test_scope layout/policy maps a changed source file to its distribution's tests directory (FEAT-699/FEAT-620)]
