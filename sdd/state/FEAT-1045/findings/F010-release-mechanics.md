# F010 — Release mechanics: dynamic version, lockstep workspace releases
## Summary
pyproject reads `version = {attr = "parrot_formdesigner.version.__version__"}` (pyproject.toml:80-81). origin/dev carries a newer __version__ than origin/main; main's version.py history is only `chore: release vX` commits (32d735c199, 504ee4414c, 8541220e53), but `.claude/commands/release.md:26-30` documents 28 distributions with independent versions (the command supports `--only`).
## Citations
- packages/parrot-formdesigner/pyproject.toml:80-81
- packages/parrot-formdesigner/src/parrot_formdesigner/version.py
- .claude/commands/release.md:26-30
- git log origin/main -- packages/parrot-formdesigner/src/parrot_formdesigner/version.py
## Notes
Corrected after codex review (finding 9): versions are independent, not lockstep. Publication is owned by the repository owner and is an external completion dependency of P1.
