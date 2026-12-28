# F001 — Two validators and the recovery path reject a literal `[param]` path

- `sdd_coder/engine.py:259` `_CONTRACT_GLOB_CHARS = frozenset("*?[]{}")`, used at `:291` in `_contract_problems` (`invalid_task_contract`).
- `sdd_coder/complexity.py:62` `_normalize_path`: `".." in path or "*" in path or "?" in path or "[" in path` (`complexity_contract_invalid`).
- `".." in path` is a substring test, so a rest route `[...rest]` is refused by that clause too, even without the bracket check.
  `_contract_problems` tests `".." in path.split("/")` and does not have this problem.
- `sdd_coder/recovery.py:1440` `_unsafe_reason` refuses `*?[]\`; a reused path then raises `recovery_scope_mismatch` (`:1387`) and is not seeded (`:1662`).
- `complexity_collectors.py:284` already refuses a `MODIFY` target that does not exist, whatever its name.
- `tests/flows/dev_loop/sdd_coder/test_complexity.py:67` pins the rejection of `packages/file[0-9].py`.
- Reproduced on 3.1.3 with `repro/bracket_paths.py`, part A. `(app)` groups are accepted; `[tenant]`, `[[lang]]`, `[...rest]` and `[id=integer]` are refused by both.
