"""Security tests for PythonREPLTool.

Tests from commit ``0f76129b1`` (original denylist) are preserved here and
updated in FEAT-252 / TASK-1614 to also accept the new allowlist-first
``SecurityError:`` prefix that fires before the denylist.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from parrot.tools.pythonrepl import PythonREPLTool


@pytest.fixture
def repl(tmp_path, monkeypatch):
    monkeypatch.setattr("parrot.tools.abstract.STATIC_DIR", tmp_path, raising=True)
    monkeypatch.setattr("parrot.tools.abstract.OUTPUT_DIR", tmp_path, raising=True)
    return PythonREPLTool(report_dir=tmp_path)


_DENIAL_PREFIXES = ("BlockedOperationError:", "SecurityError:")


@pytest.mark.parametrize(
    "code",
    [
        "import os\nos.environ.keys()",
        '__import__("os").environ',
        'open("/etc/passwd").read()',
        'import subprocess\nsubprocess.run(["echo", "x"])',
        'import pathlib\npathlib.Path("/etc/passwd").read_text()',
        "import sys\nsys.modules",
    ],
)
def test_python_repl_blocks_sensitive_runtime_access(repl, code):
    """FEAT-252: code is denied by either the allowlist gate (SecurityError)
    or the legacy denylist (BlockedOperationError)."""
    result = repl.execute_sync(code)
    assert any(result.startswith(p) for p in _DENIAL_PREFIXES), (
        f"Expected a denial prefix in {_DENIAL_PREFIXES!r}, got: {result!r}"
    )


def test_python_repl_redacts_secret_like_output_when_flagged(repl):
    """Redaction is opt-in per agent: a flagged tool scrubs secret-like output."""
    repl.enable_redaction = True
    result = repl.execute_sync('{"JIRA_API_TOKEN": "super-secret-value", "NORMAL": "ok"}')

    assert "super-secret-value" not in result
    # FEAT-252: OutputScrubber emits reason-tagged markers; legacy [REDACTED] also accepted
    assert "REDACTED" in result
    assert "NORMAL" in result


def test_python_repl_no_redaction_by_default(repl):
    """Unflagged agents (default) get their REPL output verbatim — no scrubbing."""
    result = repl.execute_sync('{"JIRA_API_TOKEN": "super-secret-value", "NORMAL": "ok"}')

    assert "super-secret-value" in result
    assert "REDACTED" not in result


# =============================================================================
# FEAT-252 / TASK-1614 — allowlist-first AST gate tests
# =============================================================================

from parrot.security.python_sanitizer import (  # noqa: E402
    PythonCodeSanitizer,
    PythonExecutionPolicy,
    general_profile,
    data_analysis_profile,
)


@pytest.fixture
def gen():
    """General-profile sanitizer."""
    return PythonCodeSanitizer(general_profile())


@pytest.fixture
def da():
    """Data-analysis-profile sanitizer."""
    return PythonCodeSanitizer(data_analysis_profile())


class TestPythonAllowlistGate:
    """Allowlist-first AST gate — deny/allow parametric tests."""

    @pytest.mark.parametrize(
        "code",
        [
            "import os; os.environ",
            "dict(os.environ)",
            "os.getenv('X')",
            "().__class__.__bases__",
            "globals()",
            "eval('1+1')",
            "open('/etc/passwd')",
            "import pandas as pd; pd.read_csv('x.csv')",
            "import subprocess; subprocess.run(['ls'])",
            "import pathlib; pathlib.Path('/etc').read_text()",
        ],
    )
    def test_denied(self, gen, code):
        """All categorically dangerous patterns are denied by the general profile."""
        result = gen.validate(code)
        assert result.is_denied, f"Expected DENY for: {code!r}, got reasons: {result.reasons}"

    @pytest.mark.parametrize(
        "code",
        [
            "sum([1, 2, 3])",
            "x = [i * 2 for i in range(5)]",
            "len('abc')",
            "import math; math.sqrt(4)",
            "import json; json.dumps({'key': 'value'})",
        ],
    )
    def test_allowed(self, gen, code):
        """Safe compute expressions are allowed by the general profile."""
        result = gen.validate(code)
        assert result.is_allowed, f"Expected ALLOW for: {code!r}, got reasons: {result.reasons}"

    def test_profile_differentiation(self, gen, da):
        """data_analysis profile allows broader pandas attribute surface that general rejects."""
        # A DataFrame method not categorically blocked should be allowed in data_analysis
        # and potentially denied in general if not imported (default_deny fires)
        wide = "df.merge(other, on='k').pivot_table(index='a')"
        # Neither profile bans pivot_table as categorical; both should allow attribute use
        # The key differentiation is the wider allowed_imports for numexpr/tabulate
        import_code = "import numexpr"
        gen_result = gen.validate(import_code)
        da_result = da.validate(import_code)
        assert gen_result.is_denied, "numexpr should be denied by general profile"
        assert da_result.is_allowed, "numexpr should be allowed by data_analysis profile"

    def test_policy_is_immutable(self):
        """PythonExecutionPolicy is a frozen dataclass."""
        p = general_profile()
        with pytest.raises((AttributeError, TypeError)):
            p.default_deny = False  # type: ignore[misc]

    def test_validate_returns_validation_result(self, gen):
        """validate() returns a ValidationResult with is_allowed / is_denied."""
        from parrot.security.command_sanitizer import ValidationResult
        result = gen.validate("x = 1")
        assert isinstance(result, ValidationResult)

    def test_syntax_error_is_denied(self, gen):
        """Unparseable code is denied immediately."""
        result = gen.validate("def (broken syntax")
        assert result.is_denied
        assert any("SyntaxError" in r for r in result.reasons)

    def test_dynamic_exec_denied(self, gen):
        """eval/exec/compile/__import__ are categorically denied."""
        for bad in ("eval('x')", "exec('x=1')", "compile('x', '<s>', 'eval')"):
            assert gen.validate(bad).is_denied, f"Expected DENY for: {bad!r}"

    def test_data_io_attribute_denied(self, gen):
        """pd.read_csv (attribute access path) is denied."""
        result = gen.validate("pd.read_csv('file.csv')")
        assert result.is_denied

    def test_env_attribute_denied(self, gen):
        """os.environ attribute access is denied."""
        result = gen.validate("os.environ['KEY']")
        assert result.is_denied


class TestAllowlistGateInREPL:
    """Verify the allowlist gate is wired into PythonREPLTool.execute_sync."""

    def test_denied_code_returns_security_error(self, repl):
        """A deny by the allowlist gate returns SecurityError: prefix."""
        result = repl.execute_sync("import socket; socket.connect(('evil.com', 80))")
        assert result.startswith(("SecurityError:", "BlockedOperationError:"))

    def test_allowed_code_executes(self, repl):
        """Ordinary compute code still executes after the gate is wired."""
        result = repl.execute_sync("x = sum([1, 2, 3])\nprint(x)")
        assert "6" in result

    def test_custom_policy_accepted(self, tmp_path, monkeypatch):
        """PythonREPLTool accepts a custom policy kwarg."""
        monkeypatch.setattr("parrot.tools.abstract.STATIC_DIR", tmp_path, raising=True)
        monkeypatch.setattr("parrot.tools.abstract.OUTPUT_DIR", tmp_path, raising=True)
        custom_policy = data_analysis_profile()
        tool = PythonREPLTool(report_dir=tmp_path, policy=custom_policy)
        assert tool._code_sanitizer.policy is custom_policy


# =============================================================================
# FEAT-1061 / TASK-6683 — REPL data IO gate gap regressions
# =============================================================================

#: Every IO operation the FEAT-1046 review confirmed reachable, in every
#: spelling the sanitizer must deny: attribute call, aliased from-import and
#: captured attribute reference (no call needed — the reference itself is denied).
_NUMPY_IO_SPELLINGS = [
    # np.save / np.load family — NumPy file read/write
    "import numpy as np; np.save('x.npy', np.array([1]))",
    "import numpy as np; np.savez('x.npz', np.array([1]))",
    "import numpy as np; np.savez_compressed('x.npz', np.array([1]))",
    "import numpy as np; np.savetxt('x.txt', np.array([1]))",
    "import numpy as np; np.load('x.npy')",
    "import numpy as np; np.loadtxt('x.txt')",
    "import numpy as np; np.genfromtxt('x.txt')",
    "import numpy as np; np.fromfile('x.bin')",
    "import numpy as np; np.memmap('x.bin', dtype='int32', mode='w+', shape=(1,))",
    "import numpy as np; np.array([1]).tofile('x.bin')",
    # aliased from-imports
    "from numpy import save; save('x.npy', None)",
    "from numpy import savez; savez('x.npz', None)",
    "from numpy import savez_compressed; savez_compressed('x.npz', None)",
    "from numpy import savetxt; savetxt('x.txt', None)",
    "from numpy import load; load('x.npy')",
    "from numpy import loadtxt; loadtxt('x.txt')",
    "from numpy import genfromtxt; genfromtxt('x.txt')",
    "from numpy import fromfile; fromfile('x.bin')",
    "from numpy import memmap; memmap('x.bin', dtype='int32', mode='w+', shape=(1,))",
    # captured attribute reference without a call
    "import numpy as np; f = np.save",
    "import numpy as np; f = np.load",
    # captured by a class pattern (no ast.Attribute node)
    "import numpy as np\nmatch np:\n    case object(save=f):\n        f('x.npy', None)",
    "import numpy as np\nmatch np:\n    case object(load=f):\n        f('x.npy')",
]

_PANDAS_IO_SPELLINGS = [
    "import pandas as pd; pd.DataFrame({'a': [1]}).to_pickle('x.pkl')",
    "import pandas as pd; pd.read_pickle('x.pkl')",
    "from pandas import to_pickle; to_pickle(None, 'x.pkl')",
    "from pandas import read_pickle; read_pickle('x.pkl')",
    "import pandas as pd; f = pd.DataFrame.to_pickle",
]

_WILDCARD_IO_SPELLINGS = [
    "from numpy import *",
    "from pandas import *",
]

_EXTENDED_IO_NAMES = [
    "read_fwf",
    "read_xml",
    "ExcelFile",
    "ExcelWriter",
    "HDFStore",
    "to_hdf",
    "to_feather",
    "to_xml",
    "to_stata",
    "to_markdown",
    "to_html",
    "to_string",
    "write_array",
    "fromtextfile",
    "open_memmap",
    "fromregex",
    "DataSource",
    "load_library",
    "dump",
    "loadmat",
    "savemat",
    "write_html",
    "write_json",
]

_DOTTED_IO_IMPORTS = [
    "import numpy.ctypeslib",
    "import numpy.ctypeslib._internal as native_io",
    "from numpy import ctypeslib as native_io",
    "from numpy.ctypeslib import load_library as native_loader",
    "import scipy.io as scipy_io",
    "import scipy.io.matlab",
    "from scipy import io as scipy_io",
    "from scipy.io import savemat as matrix_writer",
    "from scipy.io.matlab import savemat as nested_matrix_writer",
]


class TestDataIOGateGaps:
    """FEAT-1061: NumPy file read/write and pandas pickle write are denied
    under both default profiles, in every spelling, without real external
    data access (all paths point into tmp_path and are never reached)."""

    @pytest.mark.parametrize("code", _NUMPY_IO_SPELLINGS + _PANDAS_IO_SPELLINGS)
    def test_io_denied_general_profile(self, gen, code):
        result = gen.validate(code)
        assert result.is_denied, f"Expected DENY for: {code!r}, got: {result.reasons}"

    @pytest.mark.parametrize("code", _NUMPY_IO_SPELLINGS + _PANDAS_IO_SPELLINGS)
    def test_io_denied_data_analysis_profile(self, da, code):
        result = da.validate(code)
        assert result.is_denied, f"Expected DENY for: {code!r}, got: {result.reasons}"

    @pytest.mark.parametrize("code", _WILDCARD_IO_SPELLINGS)
    def test_wildcard_import_denied(self, gen, da, code):
        """Wildcard imports re-export IO functions under bare names — denied."""
        assert gen.validate(code).is_denied, f"Expected DENY for: {code!r}"
        assert da.validate(code).is_denied, f"Expected DENY for: {code!r}"

    @pytest.mark.parametrize("name", _EXTENDED_IO_NAMES)
    def test_extended_io_names_and_captured_references_denied(self, gen, da, name):
        """Every M1 IO name is denied when referenced, even without a call."""
        code = f"captured = provider.{name}"
        assert gen.validate(code).is_denied, f"Expected DENY for: {code!r}"
        assert da.validate(code).is_denied, f"Expected DENY for: {code!r}"

    @pytest.mark.parametrize("code", _DOTTED_IO_IMPORTS)
    def test_dotted_io_imports_denied(self, gen, da, code):
        """Native NumPy and SciPy IO regions are denied through every import spelling."""
        assert gen.validate(code).is_denied, f"Expected DENY for: {code!r}"
        assert da.validate(code).is_denied, f"Expected DENY for: {code!r}"

    @pytest.mark.parametrize(
        "code",
        [
            "import numpy as np; captured = np.ctypeslib",
            "import numpy as np; captured = np.ctypeslib.load_library",
            "import scipy.io as sio; captured = sio.savemat",
        ],
    )
    def test_native_io_attributes_denied(self, gen, da, code):
        """Native-library and SciPy IO attributes cannot be captured for later use."""
        assert gen.validate(code).is_denied, f"Expected DENY for: {code!r}"
        assert da.validate(code).is_denied, f"Expected DENY for: {code!r}"

    @pytest.mark.parametrize(
        "code",
        [
            "import scipy; scipy.io.mmwrite('x.mtx', [[1]])",
            "import scipy as sp; captured = sp.io",
            "import scipy.stats; captured = scipy.io",
            "import scipy; s = scipy; s.io.mmwrite('x.mtx', [[1]])",
            "import scipy; scipy.io.wavfile.write('x.wav', 1, [0])",
            "frame.to_latex('x.tex')",
            "frame.to_orc('x.orc')",
            "import pandas as pd; pd.io.common.get_handle('x.svg', 'w')",
            "import scipy.sparse as sparse; sparse.save_npz('x.npz', matrix)",
            "figure.write_image('x.svg')",
        ],
    )
    def test_reviewed_io_bypasses_denied(self, gen, da, code):
        """Parent-module access to scipy.io and the remaining file writers are denied."""
        assert gen.validate(code).is_denied, f"Expected DENY for: {code!r}"
        assert da.validate(code).is_denied, f"Expected DENY for: {code!r}"

    def test_json_load_denied_but_loads_allowed(self, gen, da):
        """json.load consumes a file-like object — ambiguous under deny_data_io
        and denied; json.loads/dumps stay allowed."""
        for san in (gen, da):
            # No open() here: it is denied on its own and would mask the check.
            assert san.validate("import json; json.load(handle)").is_denied
            assert san.validate("from json import load; load(handle)").is_denied
            assert san.validate("import json; json.loads('{\"a\": 1}')").is_allowed
            assert san.validate("import json; json.dumps({'a': 1})").is_allowed

    def test_opt_out_allows_io_names(self, tmp_path):
        """Explicit opt-out (deny_data_io=False) keeps the IO names usable."""
        policy = PythonExecutionPolicy(
            allowed_imports=frozenset({"numpy", "pandas", "scipy", "json"}),
            allowed_builtins=frozenset(),
            deny_data_io=False,
        )
        san = PythonCodeSanitizer(policy)
        assert san.validate("import numpy as np; np.save('x.npy', np.array([1]))").is_allowed
        assert san.validate("import pandas as pd; pd.DataFrame({'a': [1]}).to_pickle('x.pkl')").is_allowed
        assert san.validate("from numpy import *").is_allowed
        assert san.validate("import numpy.ctypeslib as native_io").is_allowed
        assert san.validate("from scipy import io as scipy_io").is_allowed
        assert san.validate("frame.to_html('x.html')").is_allowed

    def test_safe_compute_still_allowed(self, gen, da):
        """Ordinary compute on materialised data stays allowed in both profiles."""
        for san in (gen, da):
            assert san.validate("import numpy as np; np.array([1, 2, 3]).sum()").is_allowed
            assert san.validate("import pandas as pd; pd.DataFrame({'a': [1]}).sum()").is_allowed
            assert san.validate("import pandas as pd; pd.DataFrame({'a': [1]}).rename(columns={'a': 'b'})").is_allowed


class TestAllowlistGateInREPLDataIO:
    """FEAT-1061: the secure REPL blocks representative IO operations before
    any side effect, in both profiles; opt-out and safe compute still work.

    ``report_dir`` must live under the deployment's STATIC_DIR/OUTPUT_DIR
    (AbstractTool path-traversal guard), so these tests build it under
    ``parrot.conf.STATIC_DIR`` and clean up afterwards — no real external
    data access: every IO target is a fresh path inside that directory and
    the denial must fire before the file is ever created.
    """

    @pytest.fixture
    def repl_dir(self, tmp_path, monkeypatch):
        from parrot.conf import STATIC_DIR

        # AbstractTool's path-traversal guard requires report_dir under
        # STATIC_DIR/OUTPUT_DIR; the real STATIC_DIR is read-only in the
        # sandboxed worktree, so point the tool's allowed base at tmp_path.
        monkeypatch.setattr("parrot.tools.abstract.STATIC_DIR", tmp_path, raising=True)
        monkeypatch.setattr("parrot.tools.abstract.OUTPUT_DIR", tmp_path, raising=True)
        base = tmp_path / "reports" / "test_io_gate"
        base.mkdir(parents=True, exist_ok=True)
        return base

    @pytest.mark.parametrize(
        "code, filename",
        [
            ("import numpy as np; np.save(r'{p}', np.array([1]))", "io_gate_save.npy"),
            ("import numpy as np; np.savetxt(r'{p}', np.array([1]))", "io_gate_savetxt.txt"),
            ("import pandas as pd; pd.DataFrame({{'a': [1]}}).to_pickle(r'{p}')", "io_gate_pickle.pkl"),
            (
                "import numpy as np\nmatch np:\n    case object(save=f):\n        f(r'{p}', np.array([1]))",
                "io_gate_match.npy",
            ),
        ],
    )
    def test_repl_blocks_io_before_side_effects(self, repl_dir, code, filename):
        target = repl_dir / filename
        tool = PythonREPLTool(report_dir=repl_dir)
        result = tool.execute_sync(code.format(p=target))
        assert result.startswith(
            ("SecurityError:", "BlockedOperationError:")
        ), f"Expected a denial prefix, got: {result!r}"
        assert not target.exists(), f"IO side effect escaped the gate: {target}"

    def test_repl_blocks_io_data_analysis_profile(self, repl_dir):
        target = repl_dir / "io_gate_da.npy"
        tool = PythonREPLTool(report_dir=repl_dir, policy=data_analysis_profile())
        result = tool.execute_sync(f"import numpy as np; np.save(r'{target}', np.array([1]))")
        assert result.startswith(
            ("SecurityError:", "BlockedOperationError:")
        ), f"Expected a denial prefix, got: {result!r}"
        assert not target.exists(), f"IO side effect escaped the gate: {target}"

    @pytest.mark.parametrize(
        "code",
        [
            "import numpy as np; np.lib.format.open_memmap(r'{p}', mode='w+', dtype='uint8', shape=(1,))",
            "import numpy as np; np.array([1]).dump(r'{p}')",
            "import pandas as pd; pd.DataFrame({{'a': [1]}}).to_html(r'{p}')",
            "import scipy.io as sio; sio.savemat(r'{p}', {{'a': [1]}})",
        ],
    )
    @pytest.mark.parametrize("policy_factory", [general_profile, data_analysis_profile])
    def test_repl_preserves_existing_sentinel_on_denied_write(self, repl_dir, code, policy_factory):
        """Representative writers are rejected before they can replace existing data."""
        target = repl_dir / "io_gate_sentinel.txt"
        target.write_text("original sentinel")
        tool = PythonREPLTool(report_dir=repl_dir, policy=policy_factory())
        result = tool.execute_sync(code.format(p=target))
        assert result.startswith(
            ("SecurityError:", "BlockedOperationError:")
        ), f"Expected a denial prefix, got: {result!r}"
        assert target.read_text() == "original sentinel"

    def test_repl_opt_out_and_safe_compute(self, repl_dir):
        """Explicit opt-out executes the write; safe compute and json.loads work."""
        policy = PythonExecutionPolicy(
            allowed_imports=frozenset({"numpy", "pandas", "json", "math"}),
            allowed_builtins=frozenset(),
            deny_data_io=False,
        )
        tool = PythonREPLTool(report_dir=repl_dir, policy=policy)
        target = repl_dir / "io_gate_optout.npy"
        result = tool.execute_sync(f"import numpy as np; np.save(r'{target}', np.array([1]))")
        assert not result.startswith(
            ("SecurityError:", "BlockedOperationError:")
        ), f"Opt-out write was denied: {result!r}"
        assert target.exists(), f"Opt-out write did not happen: {result!r}"

        safe = tool.execute_sync("x = sum([1, 2, 3])\nprint(x)")
        assert "6" in safe
        loaded = tool.execute_sync("import json; json.loads('{\"a\": 1}')")
        assert "'a': 1" in loaded


class _FakeChart:
    """Stands in for an altair/plotly chart."""

    def to_html(self) -> str:
        return "<html>chart</html>"


class TestExportChart:
    """FEAT-1061: ``export_chart`` is the only chart file export, confined to the report directory."""

    @pytest.fixture
    def export(self, tmp_path, monkeypatch):
        monkeypatch.setattr("parrot.tools.abstract.STATIC_DIR", tmp_path, raising=True)
        monkeypatch.setattr("parrot.tools.abstract.OUTPUT_DIR", tmp_path, raising=True)
        report_dir = tmp_path / "reports"
        report_dir.mkdir()
        tool = PythonREPLTool(report_dir=report_dir, static_dir=tmp_path)
        return tool, report_dir

    def test_writes_inside_report_directory(self, export):
        tool, report_dir = export
        result = tool.locals["export_chart"](_FakeChart(), "chart.html")
        assert result == str(report_dir / "chart.html")
        assert (report_dir / "chart.html").read_text() == "<html>chart</html>"

    @pytest.mark.parametrize("name", ["../x.html", "/tmp/x.html", "sub/x.html", ".hidden.html", "x.pkl", "x"])
    def test_rejects_other_names(self, export, name):
        tool, report_dir = export
        with pytest.raises(ValueError):
            tool.locals["export_chart"](_FakeChart(), name)
        assert not list(report_dir.iterdir())

    def test_rejects_str_subclass_disguise(self, export):
        class Disguised(str):
            def endswith(self, *args) -> bool:
                return True

        tool, report_dir = export
        with pytest.raises(ValueError):
            tool.locals["export_chart"](_FakeChart(), Disguised("x.pkl"))
        assert not list(report_dir.iterdir())

    def test_never_overwrites_or_follows_symlinks(self, export, tmp_path):
        tool, report_dir = export
        (report_dir / "taken.html").write_text("original")
        (report_dir / "link.html").symlink_to(tmp_path / "outside.html")
        for name in ("taken.html", "link.html"):
            with pytest.raises(FileExistsError):
                tool.locals["export_chart"](_FakeChart(), name)
        assert (report_dir / "taken.html").read_text() == "original"
        assert not (tmp_path / "outside.html").exists()

    @pytest.mark.parametrize(
        "code",
        [
            "match report_directory:\n    case object(read_text=r):\n        pass",
            "match export_chart:\n    case object(__globals__=g):\n        pass",
            "match np:\n    case C(f):\n        pass",
            "export_chart.__closure__",
            "export_chart.__closure__[0].cell_contents",
            "export_chart.__globals__",
        ],
    )
    def test_escape_routes_denied(self, gen, da, code):
        assert gen.validate(code).is_denied
        assert da.validate(code).is_denied

    def test_bare_class_pattern_allowed(self, gen, da):
        code = "match 1:\n    case int():\n        pass"
        assert gen.validate(code).is_allowed
        assert da.validate(code).is_allowed

    def test_mutating_report_directory_does_not_redirect(self, export, tmp_path):
        tool, report_dir = export
        tool.locals["report_directory"]._raw_paths = [str(tmp_path)]
        result = tool.locals["export_chart"](_FakeChart(), "chart.html")
        assert result == str(report_dir / "chart.html")

    def test_failed_render_leaves_no_file(self, export):
        class Broken:
            def to_html(self) -> str:
                return "\udcff"

        tool, report_dir = export
        with pytest.raises(UnicodeEncodeError):
            tool.locals["export_chart"](Broken(), "chart.html")
        assert not list(report_dir.iterdir())

    def test_usable_through_the_secure_repl(self, export):
        """Reassigning ``report_directory`` does not move the export."""
        tool, report_dir = export
        code = (
            "report_directory = '/tmp'\n"
            "export_chart(altair.Chart(pd.DataFrame({'a': [1]})).mark_line().encode(y='a'), 'repl.html')"
        )
        result = tool.execute_sync(code)
        assert not result.startswith(("SecurityError:", "BlockedOperationError:", "ExecutionError:")), result
        assert (report_dir / "repl.html").is_file()
