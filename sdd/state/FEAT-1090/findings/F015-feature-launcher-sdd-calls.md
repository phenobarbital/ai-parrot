---
id: F015
query_id: Q035
type: read
intent: "Dev-loop calls into SDD scripts (worktree, preflight, push protection, signing, stale base, agy)."
executed_at: 2026-12-27T13:53:48Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FC-106]
---

# F015 — feature_launcher: eight SDD call sites, two by subprocess, plus the whole sandbox module through a shim

## Summary

`flows/dev_loop/feature_launcher.py` uses SDD in three ways: (1) `python -m parrot.sdd.scripts.<x>` subprocesses for `worktree_root` and `ensure_worktree`; (2) function-local imports of `ensure_worktree._clear_sandbox_config_lock`, `coder_preflight`, `worktree_push_protection`, `worktree_signing`, `worktree_sync.stale_base_summary` and `installer._agy_permissions_report`; (3) a module-level import of `native_claude_sandbox` and `worktree_environment` from its own package, which are shims re-exporting `parrot.sdd.scripts.*` (FC-114). None of the local imports is guarded against ImportError; the comments say they are local because the tmux child runs this file under `python -S`.

## Citations

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
  lines: 28-32
  symbol: `module-level sibling imports`
  excerpt: |
    if __package__:
        from . import native_claude_sandbox, worktree_environment
    else:  # run as a script (the tmux child): this file's directory is sys.path[0]
        import native_claude_sandbox
        import worktree_environment

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
  lines: 642-645
  symbol: `brief re-attach (worktree_root subprocess)`
  excerpt: |
        root = _require(
            _run([sys.executable, "-m", "parrot.sdd.scripts.worktree_root", "--root", str(primary)], cwd=primary)
        ).stdout.strip()
        destination = Path(root) / branch

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
  lines: 657-682
  symbol: `ensure_feature_worktree`
  excerpt: |
        # Packaged runner (FEAT-633): works in consumer repositories that have no `scripts/` tree.
        result = _run(
            [
                sys.executable,
                "-m",
                "parrot.sdd.scripts.ensure_worktree",
                "--slug",
                ref.slug,

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
  lines: 717-721
  symbol: `_set_upstream`
  excerpt: |
            # Host-only; imported here because the tmux child runs under python -S.
            from parrot.sdd.scripts.ensure_worktree import _clear_sandbox_config_lock
    
            if not _clear_sandbox_config_lock(worktree):
                time.sleep(delay)

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
  lines: 1017-1030
  symbol: `_coder_preflight`
  excerpt: |
        from parrot.sdd.scripts import coder_preflight
    
        try:
            result = coder_preflight.run_coder_preflight(worktree, environ=env)
        except Exception as exc:  # noqa: BLE001 — a broken preflight must not crash the launch
            env[coder_preflight.PREFLIGHT_ENV] = f"unreachable:preflight_error:{type(exc).__name__}"

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
  lines: 1042-1053
  symbol: `_enable_push_protection`
  excerpt: |
        from parrot.sdd.scripts import worktree_push_protection
    
        try:
            return f"launch-worker: {worktree_push_protection.enable(worktree)}"
        except (worktree_push_protection.SyncError, OSError, subprocess.SubprocessError) as exc:
            return f"launch-worker: push protection skipped: {exc}"

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
  lines: 1056-1077
  symbol: `_defer_commit_signing`
  excerpt: |
        from parrot.sdd.scripts import worktree_signing
    
        try:
            summary = worktree_signing.defer_signing(worktree)
        except (worktree_signing.SyncError, OSError, subprocess.SubprocessError) as exc:
            raise LaunchError(2, f"commit.gpgsign=true but signing could not be deferred: {exc}") from exc

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
  lines: 1196-1209
  symbol: `launch sequence`
  excerpt: |
        if host == "google":
            google_worker_sandbox(sandbox or os.environ.get(native_claude_sandbox.MODE_ENV), effective_domains)
            _require_agy_hooks(worktree)
        else:
            _preflight_sandbox(worktree, effective_domains)
        print(_coder_preflight(worktree, env), file=sys.stderr)

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
  lines: 1204-1207
  symbol: `stale-base advisory`
  excerpt: |
            # Host-only advisory; imported here because the tmux child runs under python -S.
            from parrot.sdd.scripts.worktree_sync import stale_base_summary
    
            print(stale_base_summary(worktree), file=sys.stderr)

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
  lines: 1353-1369
  symbol: `_require_agy_hooks`
  excerpt: |
        from parrot.sdd.installer import _agy_permissions_report
    
        report = _agy_permissions_report(checkout)
        hint = "run `parrot sdd install --host google` in this repository"
        if report.get("command") is None:

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
  lines: 439-475
  symbol: `google_worker_sandbox`
  excerpt: |
    def google_worker_sandbox(sandbox: str | None, allowed_domains: Sequence[str]) -> str:

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
  lines: 1190-1192
  symbol: `launch config`
  excerpt: |
            config_domains, _config_gh_token = native_claude_sandbox.load_launch_config(primary)
            effective_domains = native_claude_sandbox.merge_domains(
                config_domains, native_claude_sandbox.validate_allowed_domains(allowed_domains)

## Notes

- Symbols and arguments: `worktree_root --root <primary>` (stdout = root path); `ensure_worktree --slug --feature-id --spec --index --json` (stdout JSON with `path`); `_clear_sandbox_config_lock(worktree)` (private); `coder_preflight.run_coder_preflight(worktree, environ=env)`, `.PREFLIGHT_ENV`, result `.env_value()`, `.reachable`, `.tools`, `.elapsed_s`, `.reason`; `worktree_push_protection.enable(worktree)`, `.SyncError`; `worktree_signing.defer_signing(worktree)`, `.SyncError`; `stale_base_summary(worktree)`; `_agy_permissions_report(checkout)` (private) returning a dict with `command`, `stale`, `matcher`, `form`.
- `native_claude_sandbox` attributes used here (grep of this file): `plan_native_launch`, `SANDBOX_MODES`, `sandbox_platform`, `bwrap_probe`, `BACKEND_BUBBLEWRAP`, `MODE_ENV`, `load_launch_config`, `merge_domains`, `validate_allowed_domains`, `launch_worker` (lines 1224, 1463), `CACHE_DIR_ENV`, `ROOTS_ENV`, `DEGRADED_ENV`, `BACKEND_ENV`, `_DEFAULT_MODEL` (line 1425, private). Lines 360, 456-475, 1156-1159, 1224-1230, 1309-1318, 1425, 1463 were seen only as grep hits.
- When SDD is missing: nothing in these sites catches ImportError; `_coder_preflight` catches exceptions from the call, not from the import above it.
- This file is also executed as a plain script by a tmux child under `python -S` (line 30 comment), where `parrot` is not importable; the sibling shims then load the SDD file by filesystem path (FC-114).
- The direction is circular at the package level: `parrot/sdd/cli.py` line 499 imports `parrot.sdd.launch_cli`, whose comment says "parrot.flows loads inside" (FC-117).
