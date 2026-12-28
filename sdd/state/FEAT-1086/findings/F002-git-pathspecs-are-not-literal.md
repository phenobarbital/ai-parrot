# F002 — The engine hands declared paths to git as patterns

- `sdd_coder/engine.py:357` `_git` sets no `GIT_LITERAL_PATHSPECS`. Declared paths reach `ls-files` (`:387`), `add --force` (`:4966`) and `reset` (`:4968`, `:4987`).
- Git reads `[id]` in a pathspec as a character class as well as a literal. `git add -- 'src/[id]/page.ts'` also stages `src/i/page.ts`
  (`repro/bracket_paths.py`, part B). With `--literal-pathspecs` only the declared file is staged.
- `sdd_coder/recovery.py:54` (`_LITERAL_PATHSPECS`) and `sdd_coder/lint.py` already use literal pathspecs.
- Consequence: relaxing F001 alone could commit an undeclared sibling on the attempt branch. `check_fidelity` (`engine.py:5371`) compares names exactly,
  so it would not be merged: a correct delivery would fail with `fidelity_violation`. Read, not reproduced through the engine.
