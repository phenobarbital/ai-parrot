"""Reproduce: a sub-worktree made by the real SubWorktreeManager has no node_modules, so a seat cannot run vitest."""
import asyncio, subprocess, tempfile
from importlib.metadata import version
from pathlib import Path
from parrot.flows.dev_loop.worktree_manager import SubWorktreeManager

print("ai-parrot", version("ai-parrot"))
with tempfile.TemporaryDirectory() as tmp:
    main, pool = Path(tmp, "main"), Path(tmp, "worktrees")
    main.mkdir(); pool.mkdir()
    def git(*args): subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=main, check=True, capture_output=True)
    git("init", "-q")
    Path(main, "package.json").write_text("{}"); Path(main, "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n"); Path(main, ".gitignore").write_text("node_modules\n")
    git("add", "."); git("commit", "-qm", "x"); git("worktree", "add", "-q", "-b", "feat-x", str(pool / "feat-x"))
    vitest = pool / "feat-x/node_modules/.bin/vitest"; vitest.parent.mkdir(parents=True); vitest.write_text("")
    path = asyncio.run(SubWorktreeManager(base_worktree=str(pool / "feat-x"), feature_branch="feat-x", worktree_base_path=str(pool)).create("TASK-1-a1"))
    print("feature worktree has vitest:", vitest.exists())
    print("sub-worktree has node_modules:", Path(path, "node_modules").exists())
