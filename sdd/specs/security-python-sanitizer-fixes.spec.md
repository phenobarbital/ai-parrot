---
type: feature
status: approved
base_branch: dev
projects: [ai-parrot]
tags: [security, repl]
docs:
  policy: none
---

# Feature Specification — REPL data IO gate hardening

**Feature ID**: FEAT-1061
**Status**: approved
**Date**: 2026-12-20
**Author**: agent:sdd-fix:37cdea1f

## 1. Motivation

Ledger issue:ebb0fe50bccb (major vulnerability, discovered in FEAT-1046) reports that the REPL accepts NumPy file IO and pandas pickle writes despite enforce_security=True. Shared pool identities can access another tenant's file when its path is known. The existing categorical gate must cover these operations in both profiles.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:4aba9cf2cee07e8a4033e4eb2950f8c47ebd61258b5714ac8c9d9f74df261579 evaluation_digest=sha256:8a951f52783cb8acc6fccd622051a201d4da5f35c11c59c8ed8470ccf49ceb1a rules_version=1 status=pass -->

## 2. Architecture

Extend the existing AST categorical data-IO checks for imports and attribute references. The reported names are save, load, savetxt, genfromtxt, tofile, fromfile and to_pickle. Include directly related NumPy file APIs (savez, savez_compressed, loadtxt, memmap) and prevent wildcard imports from exposing blocked names. Treat load as categorical under deny_data_io: persistent aliases and arbitrary receivers make a spelling-based json.load exception unsafe. json.loads and json.dumps remain available for in-memory data. Preserve policy opt-out behavior and existing validation result shape. This is a targeted defense-in-depth fix within the current AST gate.

## 3. Module Breakdown

One module: extend the existing sanitizer and its security regression suite. No new public interfaces or dependencies.

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: REPL data IO gate | R6 | Existing _PANDAS_IO_NAMES and PythonCodeSanitizer._walk/_check_attribute verified at 195, 393, 491 | AC1–AC5 | Extend deny set and import check | ~15 |

Totals: 1 module — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 0 · deferred 0 · est. new LOC 15

### Module 1: REPL data IO gate

- **Path**: `packages/ai-parrot/src/parrot/security/python_sanitizer.py` (existing)
- **Path**: `packages/ai-parrot/tests/test_pythonrepl_security.py` (existing)

### Interface skeletons

`PythonCodeSanitizer.validate(self, code: str) -> ValidationResult` remains unchanged. Maintain `_walk(self, tree: ast.AST) -> List[str]` and `_check_attribute(self, node: ast.Attribute) -> Optional[str]`. Extend existing categorical set and import branch. Use `TestPythonAllowlistGate` and `TestAllowlistGateInREPL` for regression coverage.

## 4. Test specification

Parameterize both profiles with direct module attributes, aliased imports, from-import aliases, wildcard import and ndarray/pandas method access. Assert denial before side effects using tmp_path at the normal REPL entry. Assert ordinary numpy/pandas computation and in-memory JSON conversion remain allowed. Verify deny_data_io=False preserves opt-out.

### Validation Contract

tests:
- packages/ai-parrot/tests/test_pythonrepl_security.py
markers: none

## 5. Acceptance criteria

- [ ] Listed file IO operations denied across both profiles, including imported aliases and attributes captured for later use.
- [ ] Wildcard imports cannot expose blocked IO names.
- [ ] Secure REPL rejects representative file reads/writes before filesystem effects.
- [ ] Existing compute and in-memory JSON operations still permitted; explicit data IO opt-out preserved.
- [ ] Existing security tests pass.

## 6. Codebase Contract

Verified in `packages/ai-parrot/src/parrot/security/python_sanitizer.py`: `_PANDAS_IO_NAMES` at line 195, `_walk` at 393, `_check_attribute` at 491. ImportFrom checks the same set at 415 and attribute access at 501. No receiver provenance mechanism exists in this walker. Existing test fixtures gen and da and REPL fixture in `packages/ai-parrot/tests/test_pythonrepl_security.py` exercise the public gate. Use the existing `PythonExecutionPolicy` and `ValidationResult` contracts.

### Edit Sites (Blueprint Anchors)

Verified against: 4cf7b98908

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/security/python_sanitizer.py` | MODIFY | `_PANDAS_IO_NAMES: FrozenSet[str] = frozenset(` | `:195` | 1 |
| `packages/ai-parrot/src/parrot/security/python_sanitizer.py` | MODIFY | `if alias.name in _PANDAS_IO_NAMES:` | `:415` | 1 |
| `packages/ai-parrot/tests/test_pythonrepl_security.py` | MODIFY | `class TestAllowlistGateInREPL:` | `:186` | 1 |

## 7. External dependencies

None.

## Consequences

<!-- decision-audit: input_digest=sha256:4aba9cf2cee07e8a4033e4eb2950f8c47ebd61258b5714ac8c9d9f74df261579 evaluation_digest=sha256:8a951f52783cb8acc6fccd622051a201d4da5f35c11c59c8ed8470ccf49ceb1a rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/security-python-sanitizer-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: repl, security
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
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "repl",
      "security"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/security-python-sanitizer-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:8a951f52783cb8acc6fccd622051a201d4da5f35c11c59c8ed8470ccf49ceb1a",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:4aba9cf2cee07e8a4033e4eb2950f8c47ebd61258b5714ac8c9d9f74df261579",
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
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Worktree strategy

One feature worktree off origin/dev, one task, one worker. Issue closure requires validated implementation evidence through sdd-done.

## 9. Design research cross-check

Direct ledger reproduction, source and wiki inspection; optional independent design review deferred to worker review.

## 10. Documentation

No public API or documentation changes. The implementation documents the categorical load policy.

## 11. Amendment (2026-12-20): chart export helper

Approved by the feature owner after review found that categorical `.save` denial removed altair chart
export (issue:6f0b8c5c2afd). Supersedes the "no new public interfaces" statement in section 3.

- The REPL namespace gains `export_chart(chart, filename) -> str` in `PythonREPLTool._setup_environment`.
- It accepts a bare `.html` file name, writes only inside the tool's `output_dir`, never overwrites an
  existing file, and writes the rendered HTML itself instead of calling the chart's `save`.
- The tool description and the pandas plotting hint point to it; `.save` stays denied.
- Also changed: `pythonrepl.py`, `pythonpandas.py`, `tests/repl_worker/test_e2e.py`.
