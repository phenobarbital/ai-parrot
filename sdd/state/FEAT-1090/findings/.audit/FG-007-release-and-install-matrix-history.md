---
id: FG-007
query_id: Q076
type: git_log
intent: "History of the smoke-sdd-foreign job and install matrix."
executed_at: 2026-12-27T13:53:06Z
duration_ms: 2168
parent_id: null
depth: 0
---

# FG-007 — History of release.yml / install-matrix.yml and the smoke-sdd-foreign job

## Summary

In the last 60 days the two workflow files were touched by two commits, the newest on 2026-11-02; neither file has changed in the eight weeks since. The string `smoke-sdd-foreign` appears in the history of `.github/workflows/` through exactly one commit: the FEAT-633 installer squash of 2026-11-02, which touched both `release.yml` and `install-matrix.yml`. The other commit in the window (2026-10-29) added the build and publish of another satellite, `ai-parrot-semantic`, to `release.yml`.

## Citations

- 3850087e56 | 2026-11-02 | Juanfran | feat(parrot-installer): FEAT-633 — parrot sdd installer + C30 noun-grouped CLI (TASK-5095..5099) (#1823) | `.github/workflows/install-matrix.yml`, `.github/workflows/release.yml` (only commit that changes the count of `smoke-sdd-foreign` under `.github/workflows`)
- 27c86d1f53 | 2026-10-29 | Jesus Lara | ci(release): build and publish ai-parrot-semantic | `.github/workflows/release.yml`

## Notes

- Older `release.yml` commits that add a package build are listed in FG-004 (formdesigner, 2026-04-09 and 2026-08-13).
- Whether `install-matrix.yml` was created by 3850087e56 or only modified was not checked (the search was limited to 60 days).
- The pickaxe search covered `.github/workflows` only; scenario definitions that the job runs (outside the workflow files) and their history were not searched.
- [cross-lane: type=read, intent=read the smoke-sdd-foreign job in .github/workflows/release.yml and .github/workflows/install-matrix.yml for the wheels they install and the SCENARIOS list they depend on]
