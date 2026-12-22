---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [sdd-install, worktree, sandbox, commit-signing, navconfig, pytest]
---

# Brainstorm: Foreign-repo install friction (worktree env/ and in-sandbox commit signing)

**Date**: 2026-12-21
**Author**: Arturo Martinez (with Claude)
**Status**: accepted
**Recommended Option**: A (commit signing) + the host-only env/ design described in *Feature Description*

---

## Problem Statement

The first repo-only install of parrot SDD in a foreign repository (navigator-dataintegrator-tasks, PR #4657)
was blocked by four major ledger issues. Each one is worked around by hand today. Their state on 2026-12-21:

| Issue | Topic | State | In this brainstorm |
|---|---|---|---|
| `issue:d905ddd4cc1c` | `ai-parrot[flowtask]` does not resolve from PyPI (the workspace overrides do not ship) | open | **No**: the maintainer is handling flowtask himself (PR #2455 moved the flowtask toolkit to flowtask). The `asyncdb` pin conflict that a repo installing flowtask next to ai-parrot still hits is his too. |
| `issue:e6118efc7c50` | merge gate needs ruff, which nothing installs | closed by FEAT-1052 (on `dev`, not in 3.0.2) | **Docs only**: the decision is that ruff stays an operator install, reported by `parrot self doctor`. No new dependency. |
| `issue:1102528122ba` | SDD worktrees have no navconfig `env/` | open | **Yes**: part 1 |
| `issue:debd8a961b52` | workers cannot commit for users who GPG-sign | closed by FEAT-1059 (signing deferred, re-signed on the host at push time; on `dev`, not in 3.0.2) | **Yes**: part 2, comparing the shipped approach with in-sandbox signing |

**Part 1: worktree env/ (1102528122ba).** In a navconfig/flowtask repository each developer keeps a
git-ignored `env/` (`env/.env`, `env/<ENV>/.env`) holding credentials. A worktree created by
`parrot sdd worktree ensure` has no `env/`, so code that reads configuration at import time (`flowtask.conf`,
querysource host resolution) fails there. The user's policy settles who may use those credentials:
- **Workers never use them.** A worker and its coders write code and run tests that need no credentials. Their
  sandbox must not be able to read `env/` at all.
- **Only `/sdd-done`, on the host, runs the tests that need them.** `/sdd-done` never runs inside a sandboxed
  worker session (it needs `github.com`).

Today neither half holds. Workers do run tests in the sandbox (task Validation Commands, the merge-tier
validation and, in the fallback lane, `test_command`), and nothing keeps a credential-dependent test out of
them. The main checkout's `env/` is readable from the sandbox: the bwrap backend `--ro-bind`s `/`, and the
native backend denies `**/.env` only when the repository's own `.claude/settings.local.json` says so. And
`/sdd-done` cannot run those tests in the worktree, because the worktree has no `env/`.

**Part 2: commit signing inside the sandbox (debd8a961b52).** FEAT-1059 gives a working answer: the launcher
defers signing in the worker's worktree, and `push-protection disable` re-signs the unpushed commits on the host
before `/sdd-done` pushes. The question is whether signing should also be possible *inside* the sandbox, without
ever exposing `~/.gnupg` or private key material. In navigator-dataintegrator-tasks 5 of 10 committers sign
their commits; the other 5 do not, so signing must stay optional.

## Constraints & Requirements

- Never mount `~/.gnupg`, a private key or a keyring into either sandbox backend (native Claude sandbox or
  Bubblewrap), read-only or writable. Never widen writable mounts (maintainer policy, PR #1858).
- Missing Bubblewrap or a denied namespace must keep failing closed. No unsandboxed retry may be introduced.
- A worker sandbox (native or Bubblewrap, including in-process coder seats) cannot read the main checkout's
  navconfig `env/`. That protection is parrot's own and does not depend on each repository's
  `.claude/settings.local.json`.
- Credential-dependent tests run only on the host, in `/sdd-done`, against the feature worktree's code.
  Inside a worker they are deselected, never silently passed.
- Nothing parrot creates for `env/` is ever committed or left behind in a worktree.
- **Commit signing is optional.** A user whose effective `commit.gpgsign` is not `true` sees no deferral, no
  re-sign, no SHA rewrite and no signing message. Verified: `defer_signing` returns `None` and writes nothing
  in that case, and `resign_deferred_commits` does nothing without the deferral marker.
- For users who sign: the signed-push guarantee of FEAT-1059 (the PR branch carries only signed commits) holds.
- No new runtime dependency for either part (ruff stays out of the extras; flowtask is out of scope).

---

## Options Explored

The env/ approach was decided in discovery and refined in a second round (transient link on the host,
autodetected `env/`, whole `env/` hidden from workers, a pytest marker). It is described in *Feature
Description*. The three options below are the commit-signing comparison the user asked for.

### Option A: Deferred signing, re-signed on the host (FEAT-1059, hardened)

Keep what shipped. For a user who signs, `launch worker` writes `commit.gpgsign=false` plus the
`parrot-sdd.signingDeferred` marker into the worktree's `config.worktree`. Coder sub-worktrees inherit it. The
worker and coders commit unsigned. `parrot sdd worktree push-protection disable` (`/sdd-done` Step 8) rewrites
the unpushed commits with `git commit-tree -S` on the host and restores the config. For a user who does not
sign, none of this happens. This option only hardens the gaps found while reviewing it:
- Re-signing rewrites SHAs. Evidence recorded before Step 8 (review checkpoint `head_sha`, `finalize_task`'s
  `implementation_sha` / `fix_commits`, the test-report HEAD) points to the pre-rewrite SHAs. The tree is
  identical, so content evidence stays true, but SHA lookups break. **Decided:** recompute those SHAs from the
  old→new map the re-sign already builds.
- The doctor and launch messages should name the re-sign step for users who sign, and the foreign-repo guide
  should say that worktree commits are unsigned until `/sdd-done`.

✅ **Pros:**
- Already merged on `dev` (ships with the next release); the key never comes near the sandbox.
- The signature is created on the host, by the operator's normal gpg-agent and pinentry, at the moment the
  operator chooses to publish. There is no signing oracle at all.
- Works for both sandbox backends and for every coder seat (native, nova, codex, google), since none of them
  needs a key.
- Pushes only ever happen on the host, so "signed at creation" adds no policy value over "signed before push".
- Opt-in by construction: it keys off the user's own `commit.gpgsign`.

❌ **Cons:**
- Local worktree commits are unsigned until Step 8. A worktree inspected mid-run shows unsigned history.
- SHA rewrite at push time, which invalidates SHA references in evidence until they are recomputed.
- `commit-tree -S` refuses `encoding`/`mergetag` headers (documented shortcut). A worker that produced such a
  commit needs a manual re-sign.

📊 **Effort:** Low (hardening only)

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `git` (`commit-tree -S`, `update-ref`) | host-side re-sign | already used by `worktree_signing.py` |
| `gnupg` 2.x on the host | signing | operator's existing agent and pinentry |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py` — `defer_signing` (L82), `resign_deferred_commits` (L115)
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py` — `disable` (L139) calls the re-sign (L157)
- `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` — `_defer_commit_signing` (L1024), called in `_launch` (L1177)

---

### Option B: Forward gpg-agent's restricted "extra" socket into the sandbox

gpg-agent already offers a restricted socket for exactly this use (`extra-socket`, by default
`$(gpgconf --list-dirs agent-extra-socket)`, e.g. `/run/user/<uid>/gnupg/S.gpg-agent.extra`). It is designed
for forwarding to remote machines: it refuses key export, passphrase presetting and key management, but it
signs.
- The launcher builds a throwaway `GNUPGHOME` for the worker. It contains only the operator's *public* key
  (exported on the host) and `S.gpg-agent` pointing at the extra socket.
- The native sandbox gets that one socket in `network.allowUnixSockets`. Today it runs with
  `allowAllUnixSockets: False` and no list. Bubblewrap gets it with a `--bind` of the socket path.
- The command sanitizer stops forcing `commit.gpgSign=false` / `gpg.program=gpg` for in-process seats. Those are
  hardening pins today (`command_sanitizer.py` L1979–1983).

✅ **Pros:**
- Commits are signed when they are created, with the operator's own key. No SHA rewrite, no re-sign step.
- No private key material crosses the boundary; gpg-agent's own restrictions apply.

❌ **Cons:**
- It is a **signing oracle**. While the passphrase is cached (`default-cache-ttl`, 10 min by default) the
  worker, a compromised coder seat, or anything prompt-injected into them can make the operator's key sign
  arbitrary data: tags, commits for other repositories, detached signatures. With no cached passphrase, a
  pinentry pops up on the operator's desktop for every coder commit, which defeats unattended runs.
- It opens a unix-socket hole in both backends and removes two sanitizer pins. That widens the sandbox, which
  the constraints forbid in spirit even though no file is mounted.
- Depends on the operator's gpg-agent setup (systemd socket dir, `no-allow-external-cache`, smartcards). Many
  variants to support and test. The native sandbox's socket allowlist behaviour differs per platform.

📊 **Effort:** Medium

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `gnupg` ≥ 2.1 `extra-socket` | restricted agent access | `gpgconf --list-dirs agent-extra-socket` |
| Claude Code `sandbox.network.allowUnixSockets` | native backend socket allowlist | currently not used by parrot |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py` — `native_sandbox_settings` (L610), sandbox block (L650–656)
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` — `protected_argv` (L439) builds the bwrap argv
- `packages/ai-parrot/src/parrot/security/command_sanitizer.py` — `_SANDBOX_GIT_CONFIG` signing pins (L1979–1983)

---

### Option C: Host-side commit-signing broker (unconventional)

A small parrot process on the host, started by `launch worker` and stopped with the worker session, listens on
one unix socket. The worktree's `config.worktree` sets `gpg.program` to a parrot client, run with `python -I -m`
from the shared venv. The client implements just enough of git's `gpg.program` contract (`--status-fd`,
`-bsau <key>`) to forward the payload over the socket. The broker signs **only** if all of these hold:
- the payload parses as a Git commit object;
- its tree and parents exist in *that* worktree's object store;
- the author and committer are the operator;
- the request rate stays under a budget.

It then calls the host's `gpg --detach-sign` with the operator's agent and returns the signature. Every request
is logged to the coder evidence store. Anything else is refused, and the client exits non-zero, which git turns
into a failed commit.

✅ **Pros:**
- Commits are signed when they are created; no SHA rewrite. The oracle is narrowed to "commit objects of this
  repository", which is what Option A ends up signing anyway, just later.
- No key, keyring or agent socket enters the sandbox. Only parrot's own socket does, and parrot owns its
  protocol.
- Audit trail per signature.

❌ **Cons:**
- A new security-critical component: a parser of attacker-influenced bytes running on the host with signing
  power. It needs its own review, fuzzing and lifecycle handling (orphaned brokers, socket permissions,
  concurrent coders).
- It still needs a unix-socket allowance in the native sandbox, and the sanitizer's `gpg.program` pin relaxed
  to the broker client for in-process seats.
- A cached-passphrase requirement is identical to Option B: unattended runs need the agent unlocked for the
  whole run.
- Same end result as Option A for the PR branch; the only gain is signatures on local, never-pushed commits.

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| stdlib `asyncio` unix server | broker transport | no new dependency |
| `gnupg` on the host | signing | operator's agent |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` — session lifecycle in `_launch` (L1090)
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` — `coder_evidence_dirs` (L253) for the audit log
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py` — marker handling, host-only guard `_require_host` (L22)

---

## Recommendation

**Option A** is recommended for commit signing (decided), with two hardening items:
- recompute the SHA references in the feature's evidence from the re-sign's old→new map;
- make the unsigned-until-`/sdd-done` state visible in doctor, the launch message and the foreign-repo guide,
  for users who sign only.

The deciding fact is that a worker never pushes. Every commit reaches GitHub only through `/sdd-done` on the
host, and Option A signs everything at exactly that point. Users who do not sign are untouched.

Options B and C both buy "signed at creation", and both pay for it:
- Both open a unix-socket path into the sandbox.
- Both relax the sanitizer's signing pins.
- Both need the operator's agent unlocked for the whole unattended run.
- B on top of that turns the sandbox into a general signing oracle for the operator's identity.
- C limits the oracle, but adds a host-side parser with signing power.

None of that improves the guarantee on the PR branch, which is already "every pushed commit is signed by the
operator on the host". What we give up with A is cosmetic: unsigned commits in a local worktree while the
worker runs, plus the SHA rewrite, which the recompute step handles.

Option C stays the documented path if a future requirement needs signatures on commits that leave the host
without `/sdd-done`, for example a worker that pushes. No such flow exists, and the worktree policy forbids it.

For env/ (part 1) the design follows the user's decisions:
- the link exists only while `/sdd-done` runs the credential tests on the host;
- parrot detects `env/` by itself (no `sdd/config.json` key for now);
- the whole `env/` is hidden from every worker sandbox;
- credential tests carry a pytest marker that workers deselect.

Two research findings shaped it:
- Pytest's `-m` option is `action="store"` (pytest 9.2.0, `_pytest/mark/__init__.py:110`), so a `-m` injected
  through `PYTEST_ADDOPTS` is silently replaced by any task command that passes its own `-m`. Deselection
  therefore has to happen in a plugin hook, not in the command line.
- ai-parrot itself tracks `env/.env.observability.example`, so a worktree can already contain a real `env/`
  directory. The link cannot always be a single `env` symlink.

---

## Feature Description

### User-Facing Behavior

**env/ on the host only.**
- Nothing changes when a worktree is created: no link, no config key.
- During a worker run, the main checkout's `env/` is invisible from the sandbox (both backends, every coder
  seat). A test marked `@pytest.mark.requires_env` is deselected there, and pytest's summary shows it as
  deselected with a one-line note that `/sdd-done` runs it on the host.
- `/sdd-done`'s test step (the `test_command` path and the feature-tier re-run) links the main checkout's
  `env/` into the worktree, runs the tests with the worktree's code, and removes what it linked, on success,
  failure or interruption. The report states how many `requires_env` tests ran.
- `parrot self doctor` reports whether a navconfig `env/` was detected and whether the `requires_env` plugin is
  loadable from the repository's test environment.
- Test authors mark credential-dependent tests with `requires_env`. Documented in the task template, the
  sdd-coder instructions and the foreign-repo guide.

**Commit signing.**
- Users who do not sign: nothing changes, and no signing message is printed.
- Users who sign: unchanged flow from FEAT-1059. The launch prints that signing is deferred, and `/sdd-done`
  re-signs before the push.
- New: doctor states the deferred flow, only for users with `commit.gpgsign=true`.
- New: evidence SHAs written before the re-sign are recomputed to the new SHAs, so lookups keep resolving.
- New: the foreign-repo guide (SETUP.md / SETUP.es.md) explains it, says signing is optional, and drops the
  manual rebase recipe.

### Internal Behavior

- **Detection** (one helper, used by every step below): the main checkout has a navconfig `env/` when
  `<main_root>/env` is a real directory (not a symlink) without a `pyvenv.cfg`. The `pyvenv.cfg` check keeps a
  virtualenv named `env/` from being linked or hidden.
- **Hiding from workers**:
  - `native_sandbox_settings` adds a read-deny entry for `<main_root>/env` to the sandbox filesystem block. It
    writes only `allowWrite`/`denyWrite` today. The exact Claude Code key is checked against its settings
    schema in the spec.
  - `protected_argv` (bwrap, also used by in-process coder seats) mounts an empty `--tmpfs` over
    `<main_root>/env` after `--ro-bind / /`. It already does the same for `/tmp` (L483).
  - Applied only when detection finds `env/`; repositories without it see no change.
- **Marker plugin**: a small pytest plugin in ai-parrot, registered as a `pytest11` entry point so it loads
  wherever ai-parrot is installed in the test environment.
  - It always registers the `requires_env` marker, so `--strict-markers` stays happy.
  - When `PARROT_SDD_SANDBOX_BACKEND` is set, it deselects the marked items in `pytest_collection_modifyitems`
    and reports them through `pytest_deselected`. The native launcher exports that variable for the worker
    session (`native_claude_sandbox.py` L1511), and `in_sandbox()` already reads it.
  - On the host the variable is unset, so the plugin is a no-op apart from the marker registration.
- **Transient link** (host only, refuses with `in_sandbox()` like `worktree_signing._require_host`):
  - If the worktree has no `env/`, create one `env` symlink to `<main_root>/env`.
  - If the worktree already has an `env/` directory (tracked files), link each top-level entry of the main
    `env/` that the worktree lacks, and remember exactly which links were created.
  - `/sdd-done`'s test step uses it as a context manager around the test run. Only the recorded links are
    removed afterwards.
  - Removal never follows a link and never touches tracked files.
- **Signing hardening**: `resign_deferred_commits` already builds `rewritten: dict[str, str]` (L159). After a
  re-sign that rewrote commits, rewrite the SHA references of the feature's evidence through that map:
  - the review checkpoint (`head_sha`, and `base_sha` when it was rewritten);
  - `finalize_task` evidence (`implementation_sha`, `fix_commits`);
  - the test-report HEAD.

  The map is kept next to the evidence for audit. With no deferral or no rewrite this step does nothing. Doctor
  reads `commit.gpgsign` and reports the deferred flow only when it is true.

### Edge Cases & Error Handling

- The main checkout has no `env/`, or its `env/` is a virtualenv: no hiding, no link, no message.
- The `/sdd-done` session itself cannot read `env/`: its own Claude sandbox denies `**/.env`, as ai-parrot's
  `settings.local.json` does. The `requires_env` tests then cannot run. The step reports them as "not run"
  (never ✅) and prints the exact command for the operator to run in a terminal or approve as one command
  outside the session sandbox; it never retries without the sandbox on its own (Q6).
- `/sdd-done` interrupted between link and cleanup: the leftover links are recognised as parrot's next time and
  removed. They are also never parked or committed: an `env` symlink is listed in `.git/info/exclude`, because
  a `env/` rule in `.gitignore` does not match a symlink (verified). The leftover-parking step skips symlinks.
- A worker later reuses a worktree with a leftover link: the link resolves into the hidden `<main_root>/env`,
  so the worker still cannot read it.
- The plugin is not loaded in the sandbox: ai-parrot is absent from the test environment, or
  `PYTEST_DISABLE_PLUGIN_AUTOLOAD` is set. Marked tests then run in the sandbox and fail on the hidden `env/`.
  The failure is visible and not a silent pass; doctor warns about it ahead of time.
- Tests that need `env/` but are not marked: they fail in the worker, as they would without this feature.
  Repositories that already skip without `env/`, like dataintegrator, keep working unchanged.
- Secrets added to `env/` while a worker runs: still hidden, because the whole directory is masked, not a
  file list.
- Re-sign refusal (locked agent, `encoding` header): already fails closed with no ref or config change
  (FEAT-1059). The SHA recompute runs only after a successful re-sign.

---

## Capabilities

### New Capabilities
- `host-only-env-link`: `/sdd-done` links the main checkout's navconfig `env/` into the feature worktree for
  its test run only, then removes it. *If not built*: credential-dependent tests can never run against the
  feature's code (issue:1102528122ba), and each repo keeps hand-rolled skips.
- `sandbox-env-hiding`: parrot-owned hiding of the main checkout's `env/` from both sandbox backends. *If not
  built*: worker access to credentials depends on each repo's `settings.local.json` and is open under bwrap,
  which breaks the "workers never use credentials" policy.
- `requires-env-marker`: a pytest plugin with the `requires_env` marker, deselected inside worker sandboxes.
  *If not built*: a credential test in a task's Validation Commands turns every worker run red, or tempts
  authors to drop the test.

### Modified Capabilities
- `commit-signing-deferral` (FEAT-1059): evidence SHAs are recomputed after the host-side re-sign; doctor and
  the launch message describe the deferred flow to users who sign, and stay silent for users who do not.
- `/sdd-done` test step (skill text, Claude + Codex twins): runs credential tests in the worktree inside the
  transient link; reports `requires_env` tests as run or not run; leftover parking skips symlinks.
- Test-authoring guidance (task template, `sdd-coder` instructions, CONVENTIONS): mark credential tests
  `requires_env`.
- Foreign-repo setup guide (dataintegrator `docs/sdd/SETUP.md` / `SETUP.es.md`): ruff as an operator install
  checked by doctor (issue:e6118efc7c50), the `requires_env` marker, optional signing.

### Deferred Capabilities
- Deferred: a `sdd/config.json` key for the env path or extra linked paths. Detection covers navconfig today; a
  key can come later, and would then need an answer for older parrot versions rejecting unknown keys
  (`SddConfig` has `extra="forbid"`).
- Deferred: `in-sandbox-signing-broker` (Option C). Justified only if a flow ever needs signed commits to leave
  the host without `/sdd-done`.
- Deferred: `gpg-agent-extra-socket` (Option B). Rejected as a general signing oracle; no requirement needs it.
- Deferred: `sdd-done-config-error-classification` (reporting a configuration import error apart from a real
  failure, issue:1102528122ba's third bullet). Not needed once the marker separates credential tests.
- Deferred: ruff in an ai-parrot extra. Decided against; doctor and docs only.
- Out of scope: issue:d905ddd4cc1c (flowtask / asyncdb pins), owned by the maintainer.

---

## Impact & Integration

| Component | Impact | Notes |
|---|---|---|
| new env helper (detection + transient link) under `parrot/sdd/scripts/` | new | host-only; shared by `/sdd-done`'s test step and the two sandbox backends |
| `parrot/sdd/scripts/native_claude_sandbox.py` | modified | read-deny of `<main_root>/env` in the sandbox filesystem block |
| `parrot/sdd/scripts/worktree_environment.py` | modified | `--tmpfs` over `<main_root>/env` in `protected_argv` |
| new pytest plugin + `pytest11` entry point (`packages/ai-parrot/pyproject.toml`) | new | `requires_env` marker; deselection when `PARROT_SDD_SANDBOX_BACKEND` is set |
| `/sdd-done` test step (`test_command` path, feature-tier re-run) and leftover parking (Claude + Codex twins) | modified | run inside the transient link; report marked tests; skip symlinks |
| `parrot/sdd/scripts/worktree_signing.py` / `worktree_push_protection.py`, `review_checkpoint.py`, `finalize_task.py` evidence | modified | SHA recompute through the re-sign map |
| `parrot/self_/doctor.py` | modified | env detection, plugin loadability, deferred-signing notice for signers only |
| task template, `sdd-coder` instructions, CONVENTIONS (packaged assets) | docs | `requires_env` authoring rule |
| navigator-dataintegrator-tasks SETUP guides | docs (other repo) | via the handover agent, not this feature |

---

## Code Context

### User-Provided Code
None.

### Verified Codebase References

#### Classes & Signatures
```python
# packages/ai-parrot/src/parrot/sdd/config.py:97
class SddConfig(BaseModel):  # model_config = ConfigDict(extra="forbid")
    base_branch: str = "dev"
    test_command: str | None = None          # L111: "Shell string its consumers run once with cwd = the repo root"
    fix_max_workers: int = Field(default=3, ge=1)

# packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py
BACKEND_ENV = "PARROT_SDD_SANDBOX_BACKEND"                       # L41
def native_sandbox_settings(cwd: Path, *, allowed_domains: Sequence[str] = (),
                            include_sandbox: bool = True) -> dict[str, Any]: ...   # L610
#   L650-656: settings["sandbox"] = {..., "network": {"allowAllUnixSockets": False, "strictAllowlist": True, ...},
#             "filesystem": {"allowWrite": allow_write, "denyWrite": _denied_write_paths(root, git_dir)}}  — no read deny today
def launch_worker(...): ...                                       # L1472; L1511: env[BACKEND_ENV] = launch_backend(mode)

# packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py:130
def in_sandbox() -> bool:  # return bool(os.environ.get(BACKEND_ENV))

# packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:439
def protected_argv(cwd: Path, argv: Sequence[str], *, derive_pythonpath: bool = False) -> list[str]:
#   L476-478: "--ro-bind", "/", "/"  — whole host filesystem readable under bwrap
#   L483-484: "--tmpfs", "/tmp"      — the masking pattern to reuse for <main_root>/env
#   L512-519: "--setenv" entries     — env vars passed into the bwrap child

# packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py
SIGNING_DEFERRED_KEY = "parrot-sdd.signingDeferred"            # L17
def _require_host(action: str) -> None: ...                    # L22, refuses when in_sandbox()
def defer_signing(wt: Path) -> str | None: ...                 # L82; returns None, writes nothing, unless commit.gpgsign is true
def resign_deferred_commits(wt: Path) -> str | None: ...       # L115; no-op without the marker; builds `rewritten: dict[str, str]` (L159)
# packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py:139
def disable(wt: Path) -> str: ...                              # L157: signed = resign_deferred_commits(wt)

# SHA-bearing evidence
# packages/ai-parrot/src/parrot/sdd/scripts/review_checkpoint.py:54  "base_sha": checkpoint.base_sha; L133-142 head_sha
# packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py:153-155 evidence.implementation_sha / evidence.fix_commits

# packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py
def _defer_commit_signing(worktree: Path) -> str | None: ...   # L1024, called from _launch at L1177
#   L1388-1392: worker runs `claude --setting-sources project,local ...` (user settings never load)

# packages/ai-parrot/src/parrot/security/command_sanitizer.py:1979-1983 (_SANDBOX_GIT_CONFIG)
#   ("commit.gpgSign", "false"), ("tag.gpgSign", "false"), ("gpg.program", "gpg"), ...

# .venv/lib/python3.*/site-packages/_pytest/mark/__init__.py:110 (pytest 9.2.0)
#   "-m", action="store", dest="markexpr"  — a later -m replaces an earlier one
```

#### Observed facts (verified this session)
- ai-parrot `.claude/settings.local.json` denies `Read(**/.env)`, `Read(**/.env.*)` etc.; `.claude/settings.json`
  has no deny list. The worker loads `project,local`, so this protection is per-repository and per-machine.
- `.gitignore` rule `env/` does not ignore a symlink named `env`; adding `/env` to `.git/info/exclude` does.
- Workers run tests in the sandbox: `.claude/agents/sdd-coder.md:210` (task Validation Commands),
  `.claude/agents/sdd-worker.md:466` (merge tier), `:697` (`test_command` in the fallback lane).
- ai-parrot tracks `env/.env.observability.example` (`git ls-files env`), and its `env/` has no `pyvenv.cfg`.
  Its worktrees therefore already contain an `env/` directory, and detection would treat its main `env/` as
  navconfig's.
- navigator-dataintegrator-tasks installs ai-parrot in the repository's own `.venv`, the same one pytest uses,
  so a `pytest11` entry point loads there.

### Does NOT Exist (Anti-Hallucination)
- ~~a `requires_env` pytest marker or any `pytest11` entry point in ai-parrot~~ — none. (`requires_env` exists
  only as an unrelated toolkit-template field in `parrot/mcp/toolkit_seed.py`.)
- ~~a read-deny entry in `native_sandbox_settings`~~ — the sandbox block sets only `allowWrite`/`denyWrite`.
- ~~any env/ handling in `ensure_worktree`, `native_artifacts` or `/sdd-done`~~ — none.
- ~~`SddConfig.worktree` / `link_paths`~~ — no such field, and none is planned (detection instead).
- ~~`network.allowUnixSockets` in parrot's sandbox settings~~ — parrot sets only `allowAllUnixSockets: False`.
- ~~`parrot --version`~~ — tracked separately as issue:70dc17f6809c.

---

## Parallelism Assessment

- **Internal parallelism**: three strands.
  - Env: detection + transient link → `/sdd-done` test step; sandbox hiding (native + bwrap) depends only on
    detection.
  - Marker plugin + entry point + authoring docs: independent of the env strand.
  - Signing hardening: SHA recompute (`worktree_signing`, checkpoint/finalize evidence) and doctor message.
  - Shared files: `doctor.py` (all three) and the `/sdd-done` skill twins (env and marker reporting).
- **Cross-feature independence**: `native_claude_sandbox.py`, `worktree_environment.py` and the `/sdd-done`
  skill are hot files. Check in-flight specs touching sandbox settings or `/sdd-done` before tasking.
  `worktree_signing.py` was just merged (FEAT-1059), and nothing else is in flight there.
- **Recommended isolation**: `mixed`. One feature worktree; the three strands run as parallel tasks, with
  `doctor.py` and the skill-twin edits serialized.
- **Rationale**: small, mostly disjoint file sets; the shared files are the doctor and the `/sdd-done` text.

---

## Open Questions

- [x] Q6: When the session running `/sdd-done` cannot read `env/` (its own Claude sandbox denies `**/.env`),
  how do the `requires_env` tests run? — *Owner: Arturo*: the step reports them as "not run" (never ✅) and
  prints the exact command for the operator to run, either in a terminal or as one command they approve outside
  the session sandbox. It never retries without the sandbox on its own.
- [x] Q1: When does the env/ link exist? — *Owner: Arturo*: only while `/sdd-done` runs the tests on the host
  (created, used, removed); the worker never sees it.
- [x] Q1b: Config key or detection? — *Owner: Arturo*: detection for now; a config key is deferred.
- [x] Q2: What is hidden from the worker sandbox? — *Owner: Arturo*: the whole `env/`, not a file pattern.
- [x] Q3: How does a worker avoid credential-dependent tests? — *Owner: Arturo*: a pytest marker
  (`requires_env`) that workers deselect and `/sdd-done` runs.
- [x] Q4: SHA rewrite? — *Owner: Arturo*: keep FEAT-1059's deferred signing and recompute the evidence SHAs.
- [x] Q5: Hide the main checkout's `env/` from bwrap? — *Owner: Arturo*: yes, folded into Q2 (both backends).
- [x] Is signing mandatory? — *Owner: Arturo*: no, optional; not everyone configures Git to sign. Already true
  in FEAT-1059 (keyed off the user's own `commit.gpgsign`); this feature keeps it that way.
- [x] Old Q3 (`extra="forbid"` and a new config key): moot, no key is added.
- [x] Remove flowtask from ai-parrot? — *Owner: Arturo*: cancelled; the maintainer handles
  issue:d905ddd4cc1c himself.
- [x] Where does ruff come from in a foreign repo? — *Owner: Arturo*: doctor and documentation only; no new
  dependency.
- [x] env/ approach? — *Owner: Arturo*: make `env/` available to credential tests on the host only.
- [x] Commit-signing options? — *Owner: Arturo*: compare the three (A/B/C); A chosen.
