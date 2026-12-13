---
type: feature
base_branch: dev
feature_id: FEAT-913
projects: [ai-parrot]
tags: [dev-loop, test-scope, pytest, ledger-fix]
discovered_from: issue:8ed3f0d117f7
docs:
  policy: none
  pages: []
  api_modules: []
---

# Feature Specification: strict-markers fixture for the nested-config planner test (pytest 9)

**Feature ID**: FEAT-913
**Date**: 2026-11-30
**Author**: Jesus Lara
**Status**: approved
**Target version**: next patch

---

## 1. Motivation & Business Requirements

### Problem Statement

Ledger `issue:8ed3f0d117f7` (minor bug, filed by `/sdd-fix` during FEAT-912):
`test_planner.py::test_nested_config_preserves_repository_relative_junit_nodes` fails on dev
(`8ca5f80348`, pytest 9.2.0) with exit 4:
`ERROR: Unknown marker(s) in '-m' expression: e2e, integration, real_llm.`

Verified for this spec on 2026-11-30:

- The test builds a synthetic package `packages/a` whose `pytest.ini` holds only `addopts = --strict-markers`.
  The `--strict-markers` is a probe: the test asserts it shows up in `getini('addopts')`, which proves the nested
  config was loaded. It then runs the planner's argv in a subprocess with `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`.
- The planner's argv carries `-m "not e2e and not real_llm and not integration"`
  (`AGENT_MARKER_EXPRESSION`, `test_scope/policy.py:7`).
- pytest 9 added `_validate_marker_names` (`_pytest/mark/__init__.py:296`). When `strict_markers` (or `strict`) is on,
  every identifier in the `-m` expression must be a registered marker, else `UsageError`. The synthetic ini
  registers none of them, so the run fails before collecting.
- No pytest configuration in this repository turns strict markers on. `git grep` finds no `--strict-markers`,
  `strict_markers` or `strict =` in any `*.ini`, `*.cfg` or `*.toml`. The planner's real invocations are not
  affected today.

The planner is therefore correct for this repository. The test fixture is not a valid strict-markers package
under pytest 9. The issue's second option (make the planner emit no expression a strict package would reject)
needs per-package marker discovery for a configuration nobody uses. It is not taken (Non-Goals).

### Goals
- The synthetic package registers every marker named in the `-m` expression the planner actually emitted (read
  from the generated argv), so the probe stays `--strict-markers` and the test exercises pytest 9's validation.
- The test passes on pytest 9.2.0 and stays valid when `AGENT_MARKER_EXPRESSION` changes.

### Non-Goals (explicitly out of scope)
- Changing `planner.py` / `policy.py` marker expressions, or making the planner discover a package's registered
  markers. A package that enables strict markers must register `e2e`, `integration` and `real_llm`. The test
  docstring records this constraint.
- The stale comment in `packages/ai-parrot-integrations/pyproject.toml:150` ("The workspace root runs pytest with
  --strict-markers"). The root `pytest.ini` does not.
- Any other test in `test_planner.py`.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:f38504580bbea759e18654f3cc2091c28e47f91156aa62f55c6729ce19060f14 evaluation_digest=sha256:914c1e14352d594a4f06a57b47561299da788a8a8d1ac92391b63be1e7e909a5 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Test-only change in `test_nested_config_preserves_repository_relative_junit_nodes`:

1. Build the plan and the `with_report` argv first, as today.
2. Read `expression = argv[argv.index("-m") + 1]` and derive the marker names:
   `sorted(set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", expression)) - {"not", "and", "or"})`. Assert the result is
   non-empty, so the strict path is really exercised.
3. Write `packages/a/pytest.ini` with `addopts = --strict-markers` plus a `markers =` block that registers each
   name. The tests file and `pytestconfig.getini('addopts') == ['--strict-markers']` are unchanged.
4. Run the subprocess and assert the repository-relative node id exactly as today.

The ini is written after `build_plan`. The planner never reads the package ini, and the old order was incidental.

### Component Diagram
```
build_plan → Invocation.argv (-m "<expr>") → with_report → argv
        └─ marker names from <expr> → packages/a/pytest.ini (addopts=--strict-markers, markers=…)
subprocess pytest (pytest 9: _validate_marker_names passes) → junit → parse_junit → repo-relative node id
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `test_planner.py::test_nested_config_preserves_repository_relative_junit_nodes` | modifies | fixture ini + marker derivation (`test_planner.py:19-44`) |
| `planner.build_plan` / `report.with_report` | uses, unchanged | source of the argv and its `-m` expression |

### Data Models
None.

### New Public Interfaces
None.

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: strict-markers fixture | yes | derivation regex, ini shape and order fixed in §2 | — |

### Module 1: strict-markers fixture
- **Path**: `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_planner.py`
- **Responsibility**: make the synthetic package a valid strict-markers package under pytest 9.
- **Depends on**: nothing new (`re` from the stdlib).

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_nested_config_preserves_repository_relative_junit_nodes` | M1 | passes on pytest 9.2.0; registers the derived markers; node id stays `packages/a/tests/test_example.py::test_example` |
| other `test_planner.py` tests | M1 | unchanged, still pass |

### Integration Tests
| Test | Description |
|---|---|
| — | the subprocess run inside the test is the integration check |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/test_scope/test_planner.py
markers: none

### Test Data / Fixtures

The synthetic `packages/a/pytest.ini` after the change, for today's expression:

```ini
[pytest]
addopts = --strict-markers
markers =
    e2e: registered by the fixture (named in the planner's -m expression)
    integration: registered by the fixture (named in the planner's -m expression)
    real_llm: registered by the fixture (named in the planner's -m expression)
```

---

## 5. Acceptance Criteria

- [ ] `pytest packages/ai-parrot/tests/flows/dev_loop/test_scope/test_planner.py` passes from the worktree with
      `PYTHONPATH=packages/ai-parrot/src` on pytest 9.2.0.
- [ ] The synthetic ini still carries `addopts = --strict-markers`, and the test still asserts it.
- [ ] No change outside `test_planner.py`.
- [ ] `ruff check` and `black --check` (line length 120) pass on the changed file.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.flows.dev_loop.test_scope.planner import OVERRIDE_MARKER_EXPRESSION, build_plan, marker_expression_for  # verified: test_planner.py:12
from parrot.flows.dev_loop.test_scope.policy import AGENT_FLAGS, AGENT_MARKER_EXPRESSION, ScopePolicy  # verified: test_planner.py:13
from parrot.flows.dev_loop.test_scope.report import parse_junit, with_report  # verified: test_planner.py:16
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/policy.py
AGENT_MARKER_EXPRESSION: str = "not e2e and not real_llm and not integration"  # line 7

# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/planner.py
OVERRIDE_MARKER_EXPRESSION: str = "not real_llm"  # line 25
# _invocation: argv = ("pytest", *AGENT_FLAGS, "-m", expression, *xdist, *extra, *kept_paths)

# packages/ai-parrot/tests/flows/dev_loop/test_scope/test_planner.py
def test_nested_config_preserves_repository_relative_junit_nodes(tmp_path: Path) -> None:  # line 19
    # :24 (package / "pytest.ini").write_text("[pytest]\naddopts = --strict-markers\n", encoding="utf-8")
    # :30 plan = build_plan(...); :32 argv = with_report(plan.invocations[0], junit)
    # :33-41 subprocess.run([sys.executable, "-m", "pytest", *argv[1:]], cwd=tmp_path,
    #        env={**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}, ...)
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| marker derivation | the planner argv | `argv[argv.index("-m") + 1]` | `test_planner.py:32` |

### Does NOT Exist (Anti-Hallucination)
- ~~a `--strict-markers` / `strict_markers` / `strict =` setting in any pytest config of this repository~~ — `git grep`
  finds none.
- ~~`import re` in `test_planner.py`~~ — added by this feature.

### Edit Sites (Blueprint Anchors)

Verified against: `3eb905c560`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_planner.py` | MODIFY | `import os` | `test_planner.py:4` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_planner.py` | MODIFY | `    (package / "pytest.ini").write_text("[pytest]\naddopts = --strict-markers\n", encoding="utf-8")` | `test_planner.py:24` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/test_scope/test_planner.py` | MODIFY | `    argv = with_report(plan.invocations[0], junit)` | `test_planner.py:32` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Keep the test self-contained (no new fixtures or helpers outside the test function).
- `black` line length 120; strict type hints.

### Known Risks / Gotchas
- In a worktree the shared venv imports the main checkout: run pytest with `PYTHONPATH=packages/ai-parrot/src`.
- The subprocess runs with `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`. Nothing else may register the markers, so the fixture
  must.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:f38504580bbea759e18654f3cc2091c28e47f91156aa62f55c6729ce19060f14 evaluation_digest=sha256:914c1e14352d594a4f06a57b47561299da788a8a8d1ac92391b63be1e7e909a5 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/9dfd3817-98e3-415d-86a6-112a85102c82/scratchpad/dev-clone/sdd/specs/test-scope-planner-fixes-2.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: ledger-fix, pytest, test-scope
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "dev-loop",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "ledger-fix",
      "pytest",
      "test-scope"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/9dfd3817-98e3-415d-86a6-112a85102c82/scratchpad/dev-clone/sdd/specs/test-scope-planner-fixes-2.spec.md"
    }
  ],
  "evaluation_digest": "sha256:914c1e14352d594a4f06a57b47561299da788a8a8d1ac92391b63be1e7e909a5",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:f38504580bbea759e18654f3cc2091c28e47f91156aa62f55c6729ce19060f14",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Q1. Fix the planner or the test? — *Resolved (/sdd-fix research)*: the test. Nothing in the repository enables
  strict markers. The fixture's `--strict-markers` is only a nested-config probe, and pytest 9 made that probe
  invalid without registered markers.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document; spec authored by /sdd-fix from a ledger issue)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `none` — test-fixture fix.
- **Pages**: none.
- **API modules**: none.

---

## Worktree Strategy

One feature worktree `feat-FEAT-913-test-scope-planner-fixes-2` off `origin/dev`, one task, one file.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-11-30 | Jesus Lara | Created by /sdd-fix from `issue:8ed3f0d117f7` (fixgroup:8a9fb8e1b493) |
