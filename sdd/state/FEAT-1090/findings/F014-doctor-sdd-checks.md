---
id: F014
query_id: Q034
type: read
intent: "Doctor SDD checks (nine lazy imports)."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-105]
---

# F014 — parrot self doctor: SDD checks, the symbols they import and their fallbacks

## Summary

`self_/doctor.py` reaches SDD through function-local imports only; ten import statements across eight helpers were seen in the lines read. Six sites catch `ImportError` and degrade to an informational check or `None`; two catch every exception. Symbols used: `load_sdd_config`, `legacy_migration_recipe`, `legacy_worktrees` (config); `worktree_test_isolation`, `project_conventions_gaps`, `worktree_root_scope`, `sdd_status` (installer); `resolve_sandbox_mode` (scripts.native_claude_sandbox); `scan_deny_rules` (deny_rules); `missing_tools`, `scan_paths` (audit).

## Citations

- path: `packages/ai-parrot/src/parrot/self_/doctor.py`
  lines: 5
  symbol: `module docstring`
  excerpt: |
    "sdd" (full with SDD readiness forced). Every parrot.sdd.* import is lazy and absence-tolerant.

- path: `packages/ai-parrot/src/parrot/self_/doctor.py`
  lines: 296-307
  symbol: `_sdd_base_branch`
  excerpt: |
        try:
            from parrot.sdd.config import load_sdd_config  # TASK-4299 — lazy on purpose
        except ImportError:
            return "dev", DoctorCheck(name="sdd config", ok=True, informational=True,
                                      detail="parrot.sdd.config unavailable in this build; assuming base branch 'dev'")
        try:
            return load_sdd_config(root).base_branch, None

- path: `packages/ai-parrot/src/parrot/self_/doctor.py`
  lines: 417-424
  symbol: `_native_sandbox_expected`
  excerpt: |
        try:
            from parrot.sdd.scripts.native_claude_sandbox import resolve_sandbox_mode  # lazy on purpose
    
            return resolve_sandbox_mode(root) in ("required", "preferred")
        except Exception:  # noqa: BLE001
            return False

- path: `packages/ai-parrot/src/parrot/self_/doctor.py`
  lines: 427-454
  symbol: `_check_deny_rules`
  excerpt: |
            from parrot.sdd.deny_rules import scan_deny_rules  # lazy on purpose
    
            findings = scan_deny_rules(root)
        except Exception as exc:  # noqa: BLE001 — a diagnostic must never break doctor
            return [DoctorCheck(name=name, ok=True, informational=True, detail=f"could not scan deny rules: {exc}")]

- path: `packages/ai-parrot/src/parrot/self_/doctor.py`
  lines: 457-477
  symbol: `_check_worktree_tests`
  excerpt: |
            from parrot.sdd.installer import worktree_test_isolation  # TASK-5118 — lazy on purpose
        except ImportError:
            return DoctorCheck(name=name, ok=True, informational=True,
                               detail="parrot.sdd.installer unavailable in this build")
        try:
            from parrot.sdd.config import load_sdd_config
    
            test_command = load_sdd_config(root).test_command

- path: `packages/ai-parrot/src/parrot/self_/doctor.py`
  lines: 480-495
  symbol: `_check_project_conventions`
  excerpt: |
            from parrot.sdd.installer import project_conventions_gaps  # FEAT-1042 — lazy, like _check_worktree_tests
        except ImportError:
            return DoctorCheck(
                name=name, ok=True, informational=True, detail="parrot.sdd.installer unavailable in this build"
            )

- path: `packages/ai-parrot/src/parrot/self_/doctor.py`
  lines: 498-530
  symbol: `_check_sdd_git`
  excerpt: |
            from parrot.sdd.config import legacy_migration_recipe, legacy_worktrees  # lazy on purpose
            from parrot.sdd.installer import worktree_root_scope
        except ImportError:
            checks.append(DoctorCheck(name="sdd: worktrees ignored", ok=True, informational=True,
                                      detail="parrot.sdd modules unavailable in this build"))
            return checks

- path: `packages/ai-parrot/src/parrot/self_/doctor.py`
  lines: 595-606
  symbol: `_sdd_status`
  excerpt: |
            from parrot.sdd.installer import sdd_status  # TASK-4091 — lazy on purpose
        except ImportError:
            return None

- path: `packages/ai-parrot/src/parrot/self_/doctor.py`
  lines: 609-622
  symbol: `_check_sdd_assets (status None)`
  excerpt: |
        if status is None:
            checks.append(DoctorCheck(name="sdd: files current", ok=True, informational=True,
                                      detail="SDD flow not installed (parrot.sdd.installer unavailable in this build)"))

- path: `packages/ai-parrot/src/parrot/self_/doctor.py`
  lines: 643-665
  symbol: `_check_sdd_assets (audit)`
  excerpt: |
        try:
            from parrot.sdd.audit import missing_tools, scan_paths  # TASK-4070 — lazy on purpose
        except ImportError:
            pass

- path: `packages/ai-parrot/src/parrot/self_/doctor.py`
  lines: 410-414
  symbol: `check aggregation`
  excerpt: |
        checks.append(_check_guard_hook(status))
        checks.append(_check_worktree_tests(root))
        checks.append(_check_project_conventions(root))
        checks.extend(_check_deny_rules(root))
        return checks

## Notes

- Per check, arguments and fallback text:
  - `sdd config` — `load_sdd_config(root).base_branch`; ImportError -> informational "parrot.sdd.config unavailable in this build; assuming base branch 'dev'"; OSError/ValueError -> failed check "sdd/config.json invalid: ...".
  - native-sandbox severity — `resolve_sandbox_mode(root)`; any exception -> `False` (no text).
  - `sdd: deny rules` — `scan_deny_rules(root)`, then `finding.remedy()`, `.describe()`, `.replacement`, `.settings`, `.hides_code`; any exception -> informational "could not scan deny rules: <exc>".
  - `sdd: worktree tests isolated` — `worktree_test_isolation(root, test_command)`; ImportError -> "parrot.sdd.installer unavailable in this build".
  - `sdd: project conventions` — `project_conventions_gaps(root)`; ImportError -> same text.
  - `sdd: worktrees ignored` — `worktree_root_scope(root)` + `legacy_worktrees` / `legacy_migration_recipe`; ImportError -> "parrot.sdd modules unavailable in this build" and the remaining git checks are skipped.
  - `sdd: files current` — `sdd_status(root)` returning a dict with `hosts`; ImportError -> None -> "SDD flow not installed (parrot.sdd.installer unavailable in this build)".
  - `sdd: <tool>` — `scan_paths(installed)` filtered on `f.kind == "external-tool"`, `missing_tools(findings)`; ImportError -> silently skipped.
- The plan says nine imports; ten statements were seen (lines 299, 420, 436, 461, 466, 484, 517, 518, 598, 645). Lines 313-409 and 531-589 were not read (line 315 holds a docstring mention of `parrot.sdd.scripts.worktree_environment`; `_check_guard_hook` lives in the unread part), so more may exist.
- The check names, fix strings (`parrot sdd install`, `parrot sdd status`, `parrot sdd install --fix-deny-rules`) and `SDD_LEDGER` / `SDD_TOOL_FIXES` constants are core-owned text about SDD even when no import happens.
