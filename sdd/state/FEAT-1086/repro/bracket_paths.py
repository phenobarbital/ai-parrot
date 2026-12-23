"""Reproduce: literal SvelteKit route folders are rejected as globs. Run with an ai-parrot >= 3.1.3 interpreter.

Part A calls the two real validators and the recovery check. Part B checks how git treats the same path as a pathspec.
"""
import subprocess, tempfile
from importlib.metadata import version
from pathlib import Path
from parrot.flows.dev_loop.sdd_coder.complexity import ComplexityContractError, _normalize_path
from parrot.flows.dev_loop.sdd_coder.engine import _contract_problems
from parrot.flows.dev_loop.sdd_coder import recovery

UNSAFE = next(vars(c)["_unsafe_reason"].__func__ for c in vars(recovery).values() if isinstance(c, type) and "_unsafe_reason" in vars(c))

print("ai-parrot", version("ai-parrot"))
CASES = ["src/routes/(app)/[tenant]/admin/+page.svelte", "src/routes/[[lang]]/+page.ts", "src/routes/[...rest]/+page.ts",
         "src/routes/[id=integer]/+page.ts", "src/routes/(app)/admin/+page.svelte", "src/*.ts", "src/[ab].ts", "src/{a,b}.ts"]
print("A. validators")
for path in CASES:
    first = _contract_problems(f"## Files to Create / Modify\n\n| File | Action |\n|---|---|\n| `{path}` | MODIFY |\n\n## Next\n")
    try: _normalize_path(path); second = "ok"
    except ComplexityContractError as exc: second = exc.code
    print(f"  {path:50} engine={'ok' if not first else 'REJECTED'}  complexity={second}  recovery={UNSAFE(path) or 'ok'}")

print("B. git pathspec")
with tempfile.TemporaryDirectory() as tmp:
    def git(*args): return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=tmp, text=True, capture_output=True)
    git("init", "-q")
    for name in ("src/[id]/page.ts", "src/i/page.ts"):
        file = Path(tmp, name); file.parent.mkdir(parents=True, exist_ok=True); file.write_text("x\n")
    print("  add -- 'src/[id]/page.ts'          stages:", git("add", "--", "src/[id]/page.ts") and git("diff", "--cached", "--name-only").stdout.split())
    git("rm", "-rq", "--cached", ".")
    print("  --literal-pathspecs add, same path stages:", git("--literal-pathspecs", "add", "--", "src/[id]/page.ts") and git("diff", "--cached", "--name-only").stdout.split())
