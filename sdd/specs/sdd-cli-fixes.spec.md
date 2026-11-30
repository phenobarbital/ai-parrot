---
type: feature
base_branch: dev
feature_id: FEAT-915
projects: [ai-parrot]
tags: [sdd, cli, wheel, ledger-fix]
discovered_from: issue:1cd256d1b85c
docs:
  policy: none
  pages: []
  api_modules: []
---

# Feature Specification: wheel smoke test skips every `parrot sdd` group without a VERBS row

**Feature ID**: FEAT-915
**Date**: 2026-11-30
**Author**: Jesus Lara
**Status**: approved
**Target version**: next patch

---

## 1. Motivation & Business Requirements

### Problem Statement

Ledger `issue:1cd256d1b85c` (minor bug, filed from FEAT-914): on dev,
`test_wheel_only_foreign_repo.py::test_install_then_every_documented_helper_invocation` fails at `:703` with
`documented (noun, verb) pairs that are not in parrot.sdd.cli.VERBS: [(experts, consult), (experts, promote), (experts, triage)]`.

Verified for this spec on 2026-11-30 against `origin/dev` `afff80ff4f` (baseline tree, `-m ''`):

- The test collects every documented `parrot sdd <noun> <verb>` from the installed skills. It drops the nouns in
  `NON_HELPER_NOUNS = {"install", "uninstall", "status", "ledger", "launch"}` (`:31`), "the re-mounted groups that
  are not helper passthroughs (no VERBS row / no C3 scenario)". It then requires every remaining pair to be a
  `VERBS` row (`:702-703`).
- `experts` is mounted the same way as `ledger`: a `_LazyProxyGroup` onto `parrot.sdd.experts_cli:experts`
  (`cli.py:421`). It has no VERBS row and no C3 scenario. The sdd-proposal/sdd-spec twins document
  `experts consult|promote|triage`, so the assertion fires.
- A probe of `parrot.sdd.cli.sdd.commands` lists the top-level commands without a VERBS row:
  `experts, install, launch, ledger, status, uninstall`. That is exactly today's list plus `experts`. Reading
  `sdd.commands` does not resolve the lazy groups (`_real` stays `None`, and `parrot.sdd.experts_cli` is not
  imported).

With `experts` accepted, the same test reaches its per-invocation loop and reports 9/115 failures. These are
NavConfig bootstrap crashes in `procedure brief`, `finalize_task` and `review_checkpoint`, a different bug filed as
`issue:f82571ff889e`. The issue body also says `test_wheel_only_procedure` fails at `:703`. It does not: it fails at
`:874` (`.parrot/procedure/procedures.json` missing), filed as `issue:0f0861c130bc`. The same `/sdd-fix` group's
`issue:bdc696964162` was already fixed on dev by `99b2592d14` and closed by evidence.

### Goals
- `NON_HELPER_NOUNS` is derived from the CLI: every top-level `parrot sdd` command with no VERBS row
  (`frozenset(sdd.commands) - frozenset(VERBS)`). `experts` is skipped now, and any future lazily mounted group will be
  too.
- A fast test, with no wheel build, pins that the known non-helper nouns (`experts` and `ledger` included) are in the
  set and that none of them has a VERBS row.

### Non-Goals (explicitly out of scope)
- Adding `experts` verbs to `VERBS` (they are not `parrot.sdd.scripts` passthroughs) or smoke-running them.
- `issue:f82571ff889e` (the NavConfig crashes), `issue:0f0861c130bc` (procedure plane not built), `issue:223ed66c9482`.
  `test_install_then_every_documented_helper_invocation` stays red until `issue:f82571ff889e` is fixed.
- Any change to `packages/ai-parrot/src/parrot/sdd/cli.py`.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:43ba3597d2a135bbc475addcd23c64ca2692370840271bb9037fe4313b0c1b3d evaluation_digest=sha256:027b2fed0ef051f5ae98a841ae4da3c8ad2c2210d615d2873750d18de05dcafd rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Test-only change in `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py`:

1. Import `sdd` beside `VERBS`: `from parrot.sdd.cli import VERBS, sdd`. `cli.py` is import-light by design, and the
   lazy groups resolve only on use.
2. Replace the literal at `:31` with
   `NON_HELPER_NOUNS = frozenset(sdd.commands) - frozenset(VERBS)`. Keep a comment that names the members (installer
   commands; the re-mounted `ledger`, `launch`, `experts` groups) and the reason (no VERBS row, no C3 scenario).
3. Add `test_non_helper_nouns_are_the_commands_without_a_verbs_row()`, with no fixtures:
   `{"install", "uninstall", "status", "ledger", "launch", "experts"} <= NON_HELPER_NOUNS` and
   `NON_HELPER_NOUNS.isdisjoint(VERBS)`.

`_collect_invocations` and the `:702-703` check are unchanged. A documented noun that is not a `parrot sdd` command at
all is still reported as unknown.

### Component Diagram
```
parrot.sdd.cli.sdd.commands ─┐
parrot.sdd.cli.VERBS ────────┴─> NON_HELPER_NOUNS (derived) ─> _collect_invocations skips them ─> :703 VERBS check
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `test_wheel_only_foreign_repo.py` `NON_HELPER_NOUNS` | modifies | literal → derived (`:31`) |
| `parrot.sdd.cli.sdd` / `VERBS` | uses, unchanged | `cli.py:71`, `cli.py:247` |

### Data Models
None.

### New Public Interfaces
None.

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: derived non-helper nouns | yes | expression, import and test fixed in §2 | — |

### Module 1: derived non-helper nouns
- **Path**: `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py`
- **Responsibility**: skip every `parrot sdd` command that has no VERBS row.
- **Depends on**: nothing new.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_non_helper_nouns_are_the_commands_without_a_verbs_row` | M1 | known nouns ⊆ derived set; derived set disjoint from VERBS; no wheel build |
| `test_install_then_every_documented_helper_invocation` | M1 | passes `:703` (no experts pair). Still red on the 9 invocations of `issue:f82571ff889e` (baseline red) |

### Integration Tests
| Test | Description |
|---|---|
| — | the wheel test above is the integration evidence |

### Validation Contract

tests:
- packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_non_helper_nouns_are_the_commands_without_a_verbs_row
markers: none

### Test Data / Fixtures

None. The new test reads the CLI registry only.

---

## 5. Acceptance Criteria

- [ ] `pytest -m '' packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_non_helper_nouns_are_the_commands_without_a_verbs_row`
      passes from the worktree with `PYTHONPATH=packages/ai-parrot/src`.
- [ ] `test_install_then_every_documented_helper_invocation` no longer fails at the VERBS assertion. Its remaining
      failures are only the 9 NavConfig invocations of `issue:f82571ff889e`.
- [ ] No change outside `test_wheel_only_foreign_repo.py`.
- [ ] `ruff check` and `black --check` (line length 120) pass on the changed file.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.sdd.cli import VERBS  # verified: test_wheel_only_foreign_repo.py:24
from parrot.sdd.cli import sdd  # verified: cli.py:71-72 (@click.group(name="sdd") def sdd)
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/sdd/cli.py
@click.group(name="sdd")
def sdd() -> None: ...  # line 71
VERBS: dict[str, dict[str, tuple[str, tuple[str, ...], str]]] = {...}  # line 247
class _LazyProxyGroup(click.Group):  # line 379 — resolves only in list_commands/get_command
# :406-411 ledger lazy group; :421 experts lazy group; :424-427 VERBS groups mounted

# packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py
NON_HELPER_NOUNS = frozenset({"install", "uninstall", "status", "ledger", "launch"})  # line 31
def _collect_invocations(repo: Path) -> set[tuple[str, str, str]]:  # line 647; filters by NON_HELPER_NOUNS at :661
def test_install_then_every_documented_helper_invocation(...)  # line 694; VERBS check at :702-703
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| derived `NON_HELPER_NOUNS` | `_collect_invocations` | module constant | `test_wheel_only_foreign_repo.py:661` |

### Does NOT Exist (Anti-Hallucination)
- ~~an `experts` row in `VERBS`~~: it is a `_LazyProxyGroup` (`cli.py:421`).
- ~~a C3 scenario for `experts_cli`~~: none, and none is added.

### Edit Sites (Blueprint Anchors)

Verified against: `4ea4be04a7`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | `from parrot.sdd.cli import VERBS` | `:24` | 1 |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | `NON_HELPER_NOUNS = frozenset({"install", "uninstall", "status", "ledger", "launch"})` | `:31` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Keep the module import-light: only `parrot.sdd.cli` (already imported). Never resolve a lazy group.
- `black` line length 120.

### Known Risks / Gotchas
- The module is `integration`-marked and skips without `uv`. Run with `-m ''`. The contract operand is the fast test
  node, which needs no wheel.
- In a worktree, run pytest with `PYTHONPATH=packages/ai-parrot/src`.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:43ba3597d2a135bbc475addcd23c64ca2692370840271bb9037fe4313b0c1b3d evaluation_digest=sha256:027b2fed0ef051f5ae98a841ae4da3c8ad2c2210d615d2873750d18de05dcafd rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/9dfd3817-98e3-415d-86a6-112a85102c82/scratchpad/dev-clone/sdd/specs/sdd-cli-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, sdd-tooling, skills, tools
- Unmapped tags: cli, ledger-fix, wheel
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
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "sdd-tooling",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "cli",
      "ledger-fix",
      "wheel"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/9dfd3817-98e3-415d-86a6-112a85102c82/scratchpad/dev-clone/sdd/specs/sdd-cli-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:027b2fed0ef051f5ae98a841ae4da3c8ad2c2210d615d2873750d18de05dcafd",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:43ba3597d2a135bbc475addcd23c64ca2692370840271bb9037fe4313b0c1b3d",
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

- [x] Q1. Reuse the open parent FEAT-914? — *Resolved (/sdd-fix research)*: no. FEAT-914
  (`test-scope-report-fixes-3`) owns the zero-test gate in `test_scope/report.py`, not `parrot/sdd/`, and its only
  task had just completed on its branch (its `/sdd-done` was imminent).
- [x] Q2. VERBS rows for `experts`, or accept the group in the test? — *Resolved*: accept, derived from the CLI.
  `experts` verbs are not `parrot.sdd.scripts` passthroughs.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document; spec authored by /sdd-fix from a ledger issue)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `none` — test-only change.
- **Pages**: none.
- **API modules**: none.

---

## Worktree Strategy

One feature worktree `feat-FEAT-915-sdd-cli-fixes` off `origin/dev`, one task, one file.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-11-30 | Jesus Lara | Created by /sdd-fix from `issue:1cd256d1b85c` (fixgroup:b04a57d5abb5) |
