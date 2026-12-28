<!--
  sdd/templates/design_research.prompt.md — neutral design-research brief (FEAT-545).
  Rendered by /sdd-spec section 3b and piped to `codex exec ... --output-schema
  design_research.schema.json`.
  FORBIDDEN INPUTS: never paste the spec draft, the spec author's reasoning, a preferred
  conclusion, or any text written by the model that will author the spec. The brief carries
  ONLY the accepted exploration document (brainstorm/proposal) and verified code anchors.
  Placeholders (double-curly-brace tokens, deliberately NOT written with literal braces in
  this comment — a renderer that does a naive whole-document string replace must not also
  rewrite this sentence): problem_statement, constraints_and_goals,
  recommended_option_or_scope, code_context_paths, open_questions, question.
-->
# Independent design review — read-only

You are an independent design reviewer for **ai-parrot**, an async-first Python
framework for AI agents (aiohttp, Pydantic v2).
You have read-only access to the repository in your working directory.

## Rules
1. Read the code you cite. Every `affected_paths` entry must be a repo-relative
   path you actually opened; suggestions with unverifiable paths are discarded.
2. Judge the design intent below against what exists in the repository: what is
   missing, what is risky, what would be simpler, what the codebase already
   provides that the intent re-invents.
3. Do not restate the intent, do not praise it, do not write code. Propose at
   most 12 concrete, falsifiable suggestions, each tagged with a kind
   (`architecture` | `api` | `testing` | `risk` | `alternative`), a risk level and
   your confidence.
4. Output exactly ONE JSON object conforming to the schema you were given — no
   markdown fences, no prose before or after.

## Accepted design intent (verbatim from the exploration document)

### Problem statement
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

### Constraints and goals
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

### Recommended option / probable scope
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

### Verified code anchors (paths only — open them yourself)
.claude/agents/sdd-coder.md
.claude/agents/sdd-worker.md
.claude/settings.json
packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py
packages/ai-parrot/src/parrot/sdd/config.py
packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py
packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py
packages/ai-parrot/src/parrot/sdd/scripts/review_checkpoint.py
packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py
packages/ai-parrot/src/parrot/sdd/scripts/worktree_push_protection.py
packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py
packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py
packages/ai-parrot/src/parrot/security/command_sanitizer.py

### Questions still open in the exploration document
none

## Question
Given this accepted design intent and these verified code anchors, how would you build it? What is missing, risky, or better done another way?
