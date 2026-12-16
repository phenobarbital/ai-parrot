"""Baseline-aware verdict: classify branch failures against origin/<base_branch> (FEAT-699, spec §3 M5).

Only failed node ids are re-run, inside a temporary private checkout of the base ref (no Git metadata written) with the compiled
extensions copied from the main checkout. Anything that cannot be proven is ``unknown`` — a failure.
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import ModuleType

from .datatypes import BaselineVerdict
from .layout import PythonLayout
from .mirror import distribution_of
from .report import parse_junit

logger = logging.getLogger(__name__)

#: ``native_artifacts.py`` sits next to the kernel package, in ``dev_loop/``.
_NATIVE_ARTIFACTS_PATH = Path(__file__).resolve().parents[1] / "native_artifacts.py"
#: Module name the by-path load registers — the same one ``scripts/sdd/ensure_worktree.py``
#: uses, so a process doing both loads the module once.
_NATIVE_ARTIFACTS_MODULE = "_parrot_native_artifacts"


class BaselineUnavailable(RuntimeError):
    """The base ref cannot be checked out into a runnable tree."""


def _native_artifacts() -> ModuleType:
    """Import the sibling ``native_artifacts`` module under either import layout.

    The kernel is imported both as ``parrot.flows.dev_loop.test_scope`` and, by path, as the
    top-level package ``test_scope`` (FEAT-563). In the latter layout there is no parent
    package, so ``from ..native_artifacts import ...`` is an import beyond top-level and the
    module has to be loaded from its file instead.

    Returns:
        The ``native_artifacts`` module.

    Raises:
        BaselineUnavailable: The module cannot be imported under either layout.
    """
    parent = __package__.rpartition(".")[0] if __package__ else ""
    try:
        if parent:
            return importlib.import_module(f"{parent}.native_artifacts")
        cached = sys.modules.get(_NATIVE_ARTIFACTS_MODULE)
        if cached is not None:
            return cached
        spec = importlib.util.spec_from_file_location(_NATIVE_ARTIFACTS_MODULE, _NATIVE_ARTIFACTS_PATH)
        if spec is None or spec.loader is None:
            raise BaselineUnavailable(f"no native-artifact module at {_NATIVE_ARTIFACTS_PATH}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[_NATIVE_ARTIFACTS_MODULE] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            del sys.modules[_NATIVE_ARTIFACTS_MODULE]
            raise
    except ImportError as exc:
        raise BaselineUnavailable(f"cannot import native_artifacts: {exc}") from exc
    return module


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run git in ``cwd`` capturing text output."""
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, check=False)


#: Marker written into every baseline checkout: the exact commit it holds. ``remove_baseline_checkout``
#: refuses a directory without it, so cleanup can never ``rmtree`` something it did not create.
BASELINE_MARKER = ".baseline-commit"

_DENIAL_MARKERS = ("permission denied", "operation not permitted", "read-only file system", "solo lectura")


def _git_failure_detail(step: str, stderr: str) -> str:
    """Actionable ``BaselineUnavailable`` text for a failed git step, naming a sandbox denial when seen."""
    detail = stderr.strip() or "no git output"
    if any(marker in detail.lower() for marker in _DENIAL_MARKERS):
        return (
            f"{step} denied by the sandbox: {detail}. The baseline checkout writes only under its scratch "
            "directory and never into the Git metadata; make sure the scratch directory is writable for this "
            "session (default: the worktree root). Report the denied path to the operator; never retry unsandboxed."
        )
    return f"{step} failed: {detail}"


def _materialize_commit(worktree: Path, sha: str, target: Path, scratch: Path) -> None:
    """Write the tree of ``sha`` into ``target`` WITHOUT writing anything inside the Git directory.

    ``git worktree add`` must create ``<common-git-dir>/worktrees/<name>``, which a worker sandbox
    rightly denies (sibling worktree metadata is protected). A private index file plus
    ``checkout-index --prefix`` only *reads* the object database and writes the scratch directory.
    Unlike ``git worktree add`` it does not populate submodules.
    """
    index_dir = Path(tempfile.mkdtemp(prefix=".baseline-index-", dir=scratch))
    env = dict(os.environ)
    env["GIT_INDEX_FILE"] = str(index_dir / "index")
    try:
        for step, argv in (
            ("git read-tree", ["read-tree", sha]),
            ("git checkout-index", ["checkout-index", "--all", "--force", f"--prefix={target}{os.sep}"]),
        ):
            proc = subprocess.run(
                ["git", *argv], cwd=str(worktree), env=env, capture_output=True, text=True, check=False
            )
            if proc.returncode != 0:
                raise BaselineUnavailable(_git_failure_detail(step, proc.stderr))
    finally:
        shutil.rmtree(index_dir, ignore_errors=True)


def prepare_baseline_checkout(*, worktree: Path, base_ref: str, scratch: Path) -> Path:
    """Runnable copy of ``base_ref`` + compiled ``.so`` copies. Raises BaselineUnavailable.

    The directory is unique per call (``baseline-<sha12>-<random>``), so concurrent runs never share or
    delete each other's checkout, and it records the resolved commit in ``BASELINE_MARKER``. No Git
    administration data is written (see ``_materialize_commit``), so it works under both the native and
    the legacy sandbox, and an interrupted run leaves no registration behind to prune.
    """
    try:
        sha_proc = _git(worktree, "rev-parse", "--verify", f"{base_ref}^{{commit}}")
    except OSError as exc:
        raise BaselineUnavailable(f"git unavailable: {exc}") from exc
    if sha_proc.returncode != 0:
        raise BaselineUnavailable(f"cannot resolve base ref {base_ref!r}: {sha_proc.stderr.strip()}")
    sha = sha_proc.stdout.strip()
    try:
        scratch = Path(scratch).resolve()
        scratch.mkdir(parents=True, exist_ok=True)
        target = Path(tempfile.mkdtemp(prefix=f"baseline-{sha[:12]}-", dir=scratch)).resolve()
    except OSError as exc:
        raise BaselineUnavailable(_git_failure_detail("creating the baseline scratch directory", str(exc))) from exc

    try:
        # Marker first: a partial or interrupted materialization is then still recognised (and removed).
        (target / BASELINE_MARKER).write_text(sha + "\n", encoding="utf-8")
        _materialize_commit(worktree, sha, target, scratch)
        native_artifacts = _native_artifacts()
        main_root = native_artifacts.main_checkout_root(worktree)
        if main_root is not None:
            # One shared implementation (FEAT-722). `autobuild=False`: a verdict run must never trigger
            # a compile, so an unbuilt extension stays fatal here.
            report = native_artifacts.sync_native_artifacts(main_root=main_root, target=target, autobuild=False)
            # Only an UNPAIRED SOURCE is fatal, which is exactly what the pre-FEAT-722
            # loop checked: a `.pyx` with no sibling `.so`. `no_match` (a declared group
            # whose artifacts are absent, e.g. navrules on a checkout that never built
            # it) and `abi_mismatch` (artifacts built for another interpreter) were
            # invisible to the old check and must not turn every baseline verdict into
            # `unknown` here.
            fatal = [entry for entry in report.missing if entry.reason == "unpaired_source"]
            for entry in report.missing:
                if entry not in fatal:
                    logger.warning(
                        "baseline: native artifact %s missing from the main checkout (%s), continuing",
                        entry.detail,
                        entry.reason,
                    )
            if fatal:
                raise BaselineUnavailable(f"no compiled extension for {fatal[0].detail} in main checkout")
    except BaselineUnavailable:
        remove_baseline_checkout(worktree, target)
        raise
    except OSError as exc:
        remove_baseline_checkout(worktree, target)
        raise BaselineUnavailable(f"preparing the baseline checkout failed: {exc}") from exc
    except BaseException:  # noqa: BLE001 - interruption must not leak the scratch tree
        remove_baseline_checkout(worktree, target)
        raise
    return target


def remove_baseline_checkout(worktree: Path, path: Path) -> None:
    """Best-effort removal of a checkout created by ``prepare_baseline_checkout``; never raises.

    Only a directory carrying ``BASELINE_MARKER`` (or a legacy registered ``baseline-*`` worktree) is
    removed, so a wrong path can never delete unrelated data.
    """
    try:
        target = Path(path)
        if (target / BASELINE_MARKER).is_file():
            shutil.rmtree(target, ignore_errors=True)
            if target.exists():
                logger.warning("could not fully remove baseline checkout %s", target)
            return
        if target.name.startswith("baseline-") and (target / ".git").is_file():
            proc = _git(worktree, "worktree", "remove", "--force", str(target))
            if proc.returncode != 0:
                logger.warning("could not remove baseline checkout %s: %s", target, proc.stderr.strip())
            return
        logger.warning("refusing to remove %s: not a baseline checkout", target)
    except Exception:  # noqa: BLE001 - cleanup must never raise
        logger.warning("baseline checkout cleanup failed for %s", path, exc_info=True)


def _file_part(nodeid: str) -> str:
    return nodeid.split("::", 1)[0]


def _baseline_pythonpath(checkout: Path, src_dist: str) -> str:
    """Return a PYTHONPATH that imports the checkout's own sources (FEAT-830, FEAT-916).

    Args:
        checkout: Root of the baseline checkout.
        src_dist: Distribution whose tests run (its ``src`` goes first).

    Returns:
        The existing import roots of the checkout's detected layout, joined with ``os.pathsep``:
        ``checkout/packages/<src_dist>/src``, every other ``checkout/packages/*/src`` (sorted), then
        ``checkout/src`` for a src layout and ``checkout`` itself for a flat layout.
    """
    return os.pathsep.join(PythonLayout.detect(checkout).pythonpath(checkout, first=src_dist))


def _classify_group(
    checkout: Path, dist: str, nodeids: list[str], timeout_s: int, tmp_dir: Path
) -> dict[str, BaselineVerdict]:
    """Run one pytest over ``nodeids`` inside ``checkout`` and map each to a verdict."""
    src_dist = "ai-parrot" if dist == "root" else dist
    junit = tmp_dir / f"{dist}.xml"
    argv = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "-o",
        "junit_family=xunit1",
        f"--junitxml={junit}",
        "--confcutdir",
        str(checkout),
        "--rootdir",
        str(checkout),
        "-m",
        "not real_llm",
        *nodeids,
    ]
    env = dict(os.environ)
    env["PYTHONPATH"] = _baseline_pythonpath(checkout, src_dist)
    timed_out = False
    exit_code = -1
    try:
        proc = subprocess.run(
            argv, cwd=str(checkout), env=env, capture_output=True, text=True, timeout=timeout_s, check=False
        )
        exit_code = proc.returncode
    except subprocess.TimeoutExpired:
        timed_out = True
    except OSError as exc:
        return {n: BaselineVerdict(n, "unknown", f"baseline run failed: {exc}") for n in nodeids}

    if timed_out:
        return {n: BaselineVerdict(n, "unknown", "baseline run timed out") for n in nodeids}

    result = parse_junit(junit, suite=dist, argv=tuple(argv), exit_code=exit_code, duration_s=0.0)
    by_node = dict(result.nodes)
    verdicts: dict[str, BaselineVerdict] = {}
    for nodeid in nodeids:
        status = by_node.get(nodeid)
        if status == "passed":
            verdicts[nodeid] = BaselineVerdict(nodeid, "new_red", "passes on baseline")
        elif status in ("failed", "error"):
            verdicts[nodeid] = BaselineVerdict(nodeid, "baseline_red", f"{status} on baseline")
        elif status == "skipped":
            verdicts[nodeid] = BaselineVerdict(nodeid, "unknown", "skipped on baseline")
        else:
            detail = "node missing from baseline report"
            if result.unmapped:
                detail += f" ({result.unmapped} unmapped testcases)"
            verdicts[nodeid] = BaselineVerdict(nodeid, "unknown", detail)
    return verdicts


def classify_failures(
    *,
    worktree: Path,
    base_ref: str,
    failed_nodeids: Sequence[str],
    timeout_s: int,
    scratch: Path | None = None,
    runner_of: Mapping[str, str] | None = None,
) -> tuple[BaselineVerdict, ...]:
    """Run ONLY ``failed_nodeids`` on the baseline; one verdict per input node id, input order kept."""
    nodeids = list(failed_nodeids)
    if not nodeids:
        return ()

    non_pytest = {nodeid for nodeid in nodeids if runner_of is not None and runner_of.get(nodeid) != "pytest"}
    pytest_nodeids = [nodeid for nodeid in nodeids if nodeid not in non_pytest]
    if not pytest_nodeids:
        return tuple(BaselineVerdict(nodeid, "unknown", "baseline only supports pytest") for nodeid in nodeids)

    owns_scratch = scratch is None
    scratch_dir = Path(tempfile.mkdtemp(prefix="parrot-baseline-")) if scratch is None else Path(scratch)
    tmp_dir = Path(tempfile.mkdtemp(prefix="parrot-baseline-junit-"))
    checkout: Path | None = None
    try:
        try:
            checkout = prepare_baseline_checkout(worktree=worktree, base_ref=base_ref, scratch=scratch_dir)
        except BaselineUnavailable as exc:
            return tuple(
                (
                    BaselineVerdict(nodeid, "unknown", "baseline only supports pytest")
                    if nodeid in non_pytest
                    else BaselineVerdict(nodeid, "unknown", str(exc))
                )
                for nodeid in nodeids
            )

        verdicts: dict[str, BaselineVerdict] = {}
        groups: dict[str, list[str]] = {}
        for nodeid in pytest_nodeids:
            file_part = _file_part(nodeid)
            if not (checkout / file_part).exists():
                verdicts[nodeid] = BaselineVerdict(nodeid, "new_red", "test only on branch")
                continue
            try:
                dist = distribution_of(file_part)
            except ValueError:
                verdicts[nodeid] = BaselineVerdict(nodeid, "unknown", "cannot map node id to a distribution")
                continue
            groups.setdefault(dist, []).append(nodeid)

        for dist, group in groups.items():
            verdicts.update(_classify_group(checkout, dist, group, timeout_s, tmp_dir))
        for nodeid in non_pytest:
            verdicts[nodeid] = BaselineVerdict(nodeid, "unknown", "baseline only supports pytest")
        return tuple(verdicts[nodeid] for nodeid in nodeids)
    finally:
        if checkout is not None:
            remove_baseline_checkout(worktree, checkout)
        shutil.rmtree(tmp_dir, ignore_errors=True)
        if owns_scratch:
            shutil.rmtree(scratch_dir, ignore_errors=True)


def gate_failed(verdicts: Sequence[BaselineVerdict]) -> bool:
    """True when any verdict is ``new_red`` or ``unknown``."""
    return any(v.status in ("new_red", "unknown") for v in verdicts)


def summarize(verdicts: Sequence[BaselineVerdict]) -> dict[str, int]:
    """Count verdicts per status (only statuses that occur)."""
    counts: dict[str, int] = {}
    for verdict in verdicts:
        counts[verdict.status] = counts.get(verdict.status, 0) + 1
    return counts
