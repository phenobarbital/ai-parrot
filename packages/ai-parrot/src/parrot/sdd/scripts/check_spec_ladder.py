"""``check_spec_ladder.py`` — deterministic check of a spec's Necessity Ladder (FEAT-909).

Exit matrix: 0 pass|skipped · 1 fail (at least one error finding) · 2 invalid (unparseable table or spec).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

from pydantic import BaseModel, Field

LADDER_HEADING: str = "#### Necessity Ladder"
RUNGS: tuple[str, ...] = ("R2", "R3", "R4", "R5", "R6", "R7")
MANIFEST_GLOBS: tuple[str, ...] = ("*pyproject.toml", "*package.json", "*Cargo.toml", "*requirements*.txt", "*go.mod")
EXIT_BY_STATUS: dict[str, int] = {"pass": 0, "skipped": 0, "fail": 1, "invalid": 2}

_LADDER_LINE = re.compile(rf"^{re.escape(LADDER_HEADING)}[ \t]*$", re.M)
_SECTION_END = re.compile(r"^#{1,3} ", re.M)
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_COMMENT = re.compile(r"^[ \t]*<!--.*?-->(?:[ \t]*\n)?", re.M | re.S)
_SEPARATOR_ROW = re.compile(r"^\|?[\s|:\-]+\|?$")
_MODULE_HEADING = re.compile(r"^### Module (\d+)\b[^:\n]*(?::[ \t]*(.*))?$", re.M)
_PATH_BULLET = re.compile(r"^([ \t]*)-[ \t]*\*\*Path\*\*:(.*(?:\n\1[ \t]+\S.*)*)", re.M)
_BACKTICK = re.compile(r"`([^`]+)`")
_CITATION = re.compile(r"([A-Za-z0-9_./\-]*):(\d{1,9})")
_DEFERRED = re.compile(r"^\s*-\s*Deferred:", re.M)
_TOTALS = re.compile(
    r"^Totals:\s*(\d+)\s*modules?\s*—\s*reuse\s+(\d+)\s*·\s*stdlib/platform\s+(\d+)\s*·\s*dependency\s+(\d+)\s*·\s*single change\s+(\d+)\s*·\s*new\s+(\d+)\s*·\s*deferred\s+(\d+)\s*·\s*est\. new LOC\s+~?(\d{1,9})(?![\d,])",
    re.M,
)


class LadderRow(BaseModel):
    """One row of a spec's `#### Necessity Ladder` table."""

    module: str  # normalized id, "M1"
    name: str
    rung: str  # "R2" … "R7" (validated by the check, not by the model)
    reuses: str  # raw cell text
    serves: str
    new_code: str
    est_loc: int | None  # None when the cell holds no number


class LadderFinding(BaseModel):
    """One problem found in a ladder table."""

    level: str  # "error" | "warning"
    code: str
    modules: list[str] = Field(default_factory=list)
    message: str


class LadderReport(BaseModel):
    """Result of checking one spec."""

    spec: str
    status: str  # "pass" | "fail" | "skipped" | "invalid"
    rows: list[LadderRow] = Field(default_factory=list)
    deferred: int = 0
    ladder_line: str = ""
    findings: list[LadderFinding] = Field(default_factory=list)

    @property
    def errors(self) -> list[LadderFinding]:
        """Findings that fail the check."""
        return [f for f in self.findings if f.level == "error"]


def _split_row(line: str) -> list[str]:
    """Split a Markdown table row on unescaped pipes outside backtick spans."""
    cells: list[str] = []
    current: list[str] = []
    in_backticks = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line) and line[i + 1] == "|":
            current.append("|")
            i += 2
            continue
        if ch == "`":
            in_backticks = not in_backticks
            current.append(ch)
            i += 1
            continue
        if ch == "|" and not in_backticks:
            cells.append("".join(current).strip())
            current = []
            i += 1
            continue
        current.append(ch)
        i += 1
    cells.append("".join(current).strip())
    if line.startswith("|"):
        cells = cells[1:]
    if cells and not cells[-1] and line.endswith("|"):
        cells = cells[:-1]
    return cells


def _mask_fences(spec_md: str) -> str:
    """Blank fenced code blocks, keeping the line count so offsets by line still match."""
    fence = ""
    out: list[str] = []
    for line in spec_md.splitlines():
        match = _FENCE.match(line)
        if fence:
            if match and match.group(1).startswith(fence) and not match.group(2).strip():
                fence = ""
            out.append("")
        elif match and not (match.group(1).startswith("`") and "`" in match.group(2)):
            fence = match.group(1)
            out.append("")
        else:
            out.append(line)
    return "\n".join(out)


def _prose(spec_md: str) -> str:
    """The spec without fenced examples and HTML comments."""
    return _COMMENT.sub("", _mask_fences(spec_md))


def _section(prose: str, heading: str) -> str:
    """Body under the ``### <heading>`` line, up to the next heading of level 1 to 3."""
    match = re.search(rf"^### {re.escape(heading)}", prose, re.M)
    if not match:
        return ""
    body = prose[match.end() :]
    end = _SECTION_END.search(body)
    return body[: end.start()] if end else body


def _table_rows(body: str) -> list[list[str]]:
    """Cells of every table line in ``body``, without separator rows."""
    lines = (raw.strip() for raw in body.splitlines())
    return [_split_row(line) for line in lines if line.startswith("|") and not _SEPARATOR_ROW.match(line)]


def _contract_text(spec_md: str) -> str:
    """The §6 Codebase Contract, fenced signatures included."""
    masked = _mask_fences(spec_md).split("\n")
    start = next((i for i, line in enumerate(masked) if re.match(r"## .*Codebase Contract", line)), None)
    if start is None:
        return ""
    end = next((i for i in range(start + 1, len(masked)) if masked[i].startswith("## ")), len(masked))
    return "\n".join(spec_md.splitlines()[start:end])


def _normalize_module_id(text: str) -> str:
    """Normalize a module reference to ``M<N>``."""
    m = re.match(r"^\s*M?(\d+)\b", text)
    return f"M{m.group(1)}" if m else text.strip()


def _est_loc(cell: str) -> int | None:
    """Extract the integer from an Est. LOC cell (``~80`` → 80)."""
    m = re.search(r"(\d+)", cell)
    return int(m.group(1)) if m else None


def parse_ladder(spec_md: str) -> list[LadderRow] | None:
    """Rows of the `#### Necessity Ladder` table, in order.

    Returns None when the spec has no such heading. The table is the first run of `|` lines after the
    heading; HTML comments, the header row and the separator row are skipped.

    Raises:
        ValueError: The heading exists but a row does not have six cells, or there are no rows.
    """
    prose = _prose(spec_md)
    heading = _LADDER_LINE.search(prose)
    if not heading:
        return None
    table: list[str] = []
    for raw in prose[heading.end() :].splitlines():
        line = raw.strip()
        if line.startswith("|"):
            table.append(line)
        elif table or line.startswith("#"):
            break
    data = [line for line in table if not _SEPARATOR_ROW.match(line)][1:]  # [0] is the header
    rows: list[LadderRow] = []
    for line in data:
        cells = _split_row(line)
        if len(cells) != 6:
            raise ValueError(f"ladder row has {len(cells)} cells, expected 6: {line[:80]}")
        name = cells[0].split(":", 1)[1].strip() if ":" in cells[0] else cells[0]
        rows.append(
            LadderRow(
                module=_normalize_module_id(cells[0]),
                name=name,
                rung=cells[1],
                reuses=cells[2],
                serves=cells[3],
                new_code=cells[4],
                est_loc=_est_loc(cells[5]),
            )
        )
    if not rows:
        raise ValueError("ladder table has no rows")
    return rows


def _read_modules(prose: str) -> dict[str, list[str]]:
    """Map ``M<N>`` to the paths in its ``**Path**`` bullet."""
    modules: dict[str, list[str]] = {}
    for match in _MODULE_HEADING.finditer(prose):
        block = prose[match.end() :]
        end = _SECTION_END.search(block)
        path_match = _PATH_BULLET.search(block[: end.start()] if end else block)
        raw = path_match.group(2).strip() if path_match else ""
        paths = _BACKTICK.findall(raw) or [p.strip() for p in raw.split(",")]
        modules[f"M{match.group(1)}"] = [p for p in paths if p]
    return modules


def _read_edit_sites(prose: str) -> dict[str, str]:
    """Map each path under ``### Edit Sites`` to ``CREATE`` or ``MODIFY``."""
    edit_sites: dict[str, str] = {}
    for cells in _table_rows(_section(prose, "Edit Sites")):
        if len(cells) < 2 or cells[0].lower() == "file":
            continue
        for path in _BACKTICK.findall(cells[0]) or [cells[0]]:
            action = re.search(r"\b(CREATE|MODIFY)\b", cells[1].upper())
            edit_sites[path] = action.group(1) if action else cells[1].upper()
    return edit_sites


def _read_packages(prose: str) -> list[str]:
    """Backticked first cells of the table under ``### External Dependencies``."""
    rows = _table_rows(_section(prose, "External Dependencies"))
    return [name for cells in rows if cells for name in _BACKTICK.findall(cells[0])]


def _read_tested_modules(prose: str) -> list[str]:
    """Normalized Module cells of the table under ``### Unit Tests``."""
    rows = _table_rows(_section(prose, "Unit Tests"))
    return [_normalize_module_id(cells[1]) for cells in rows if len(cells) > 1 and cells[1].lower() != "module"]


def _read_deferred(prose: str) -> int:
    """Number of ``- Deferred:`` lines under ``### Non-Goals``."""
    return len(_DEFERRED.findall(_section(prose, "Non-Goals")))


def _citations(cell: str) -> list[tuple[str, int]]:
    """Every ``path:NN`` inside backticks in the cell, with continuations."""
    citations: list[tuple[str, int]] = []
    last_path: str | None = None
    for bt in _BACKTICK.finditer(cell):
        for m in _CITATION.finditer(bt.group(1)):
            path, line = m.group(1), int(m.group(2))
            if "/" in path or "." in path:
                last_path = path
                citations.append((path, line))
            elif not path and last_path is not None:
                citations.append((last_path, line))
    return citations


def _is_file_under(target: Path, root: Path) -> bool:
    """True when ``target`` is a readable file inside ``root``; unusable paths are simply absent."""
    try:
        return target.resolve().is_relative_to(root.resolve()) and target.is_file()
    except (OSError, RuntimeError):
        return False


def _tracked_manifests(root: Path) -> list[str] | None:
    """Tracked files matching MANIFEST_GLOBS, or None when git fails."""
    try:
        result = subprocess.run(
            ["git", "ls-files"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        )
    except (subprocess.CalledProcessError, OSError):
        return None
    files = result.stdout.splitlines()
    manifests: list[str] = []
    for pattern in MANIFEST_GLOBS:
        manifests.extend(f for f in files if Path(f).match(pattern))
    return manifests


def _check_coverage(rows: list[LadderRow], modules: dict[str, list[str]]) -> list[LadderFinding]:
    """Return findings for L1."""
    findings: list[LadderFinding] = []
    row_modules = [r.module for r in rows]
    seen: set[str] = set()
    for module_id in row_modules:
        if module_id in seen:
            findings.append(
                LadderFinding(
                    level="error",
                    code="duplicate-row",
                    modules=[module_id],
                    message=f"{module_id} has more than one ladder row",
                )
            )
        seen.add(module_id)
    for module_id in modules:
        if module_id not in seen:
            findings.append(
                LadderFinding(
                    level="error",
                    code="module-without-row",
                    modules=[module_id],
                    message=f"{module_id} has no ladder row",
                )
            )
    for row in rows:
        if row.module not in modules:
            findings.append(
                LadderFinding(
                    level="error",
                    code="row-without-module",
                    modules=[row.module],
                    message=f"ladder row names {row.module} but no ### Module {row.module[1:]} heading exists",
                )
            )
        if row.rung not in RUNGS:
            findings.append(
                LadderFinding(
                    level="error",
                    code="unknown-rung",
                    modules=[row.module],
                    message=f"{row.module} rung {row.rung!r} is not one of R2–R7",
                )
            )
    return findings


def _check_reuse_evidence(
    rows: list[LadderRow], spec_md: str, edit_sites: dict[str, str], modules: dict[str, list[str]], root: Path
) -> list[LadderFinding]:
    """Return findings for L2."""
    findings: list[LadderFinding] = []
    contract = _contract_text(spec_md)
    for row in rows:
        if row.rung in ("R2", "R4", "R5"):
            citations = _citations(row.reuses)
            if not citations:
                findings.append(
                    LadderFinding(
                        level="error",
                        code="evidence-missing",
                        modules=[row.module],
                        message=f"{row.module} is {row.rung} but cites no `path:NN`",
                    )
                )
            for path, line in citations:
                target = root / path
                if not _is_file_under(target, root):
                    findings.append(
                        LadderFinding(
                            level="error",
                            code="evidence-path-missing",
                            modules=[row.module],
                            message=f"{row.module} cites `{path}:{line}` but {path} does not exist under --root",
                        )
                    )
                    continue
                try:
                    line_count = len(target.read_text(encoding="utf-8").splitlines())
                except (OSError, UnicodeDecodeError):
                    line_count = 0
                if line_count < line:
                    findings.append(
                        LadderFinding(
                            level="error",
                            code="evidence-line-out-of-range",
                            modules=[row.module],
                            message=f"{row.module} cites `{path}:{line}` but {path} has only {line_count} lines",
                        )
                    )
            if row.rung == "R2":
                for path, _line in citations:
                    if not re.search(rf"(?<![\w./-])(?:\./)?{re.escape(path)}(?![\w/-]|\.\w)", contract):
                        findings.append(
                            LadderFinding(
                                level="error",
                                code="evidence-not-in-contract",
                                modules=[row.module],
                                message=f"{row.module} is R2 but cited path {path} does not appear in §6",
                            )
                        )
        if row.rung == "R6":
            module_paths = modules.get(row.module, [])
            has_modify = any(edit_sites.get(p) == "MODIFY" for p in module_paths)
            if not has_modify:
                findings.append(
                    LadderFinding(
                        level="error",
                        code="single-change-without-edit-site",
                        modules=[row.module],
                        message=f"{row.module} is R6 but has no MODIFY row in §6 Edit Sites",
                    )
                )
    return findings


def _check_new_code_proof(rows: list[LadderRow]) -> list[LadderFinding]:
    """Return findings for L3."""
    findings: list[LadderFinding] = []
    for row in rows:
        if row.rung == "R7":
            if "Does NOT Exist" not in row.reuses or "query:" not in row.reuses:
                findings.append(
                    LadderFinding(
                        level="error",
                        code="new-code-without-proof",
                        modules=[row.module],
                        message=f"{row.module} is R7 but does not contain both `Does NOT Exist` and `query:`",
                    )
                )
    return findings


def _check_create_rows(
    rows: list[LadderRow], edit_sites: dict[str, str], modules: dict[str, list[str]]
) -> list[LadderFinding]:
    """Return findings for L4."""
    findings: list[LadderFinding] = []
    r7_paths: set[str] = set()
    for row in rows:
        if row.rung == "R7":
            r7_paths.update(modules.get(row.module, []))
    for path, action in edit_sites.items():
        if action == "CREATE" and path not in r7_paths:
            owners = [row for row in rows if path in modules.get(row.module, [])]
            findings.append(
                LadderFinding(
                    level="error",
                    code="create-outside-new-module",
                    modules=[row.module for row in owners],
                    message=f"`{path}` is CREATE but belongs to no R7 module's **Path** list",
                )
            )
    return findings


def _check_dependencies(rows: list[LadderRow], packages: list[str], root: Path) -> list[LadderFinding]:
    """Return findings for L5."""
    findings: list[LadderFinding] = []
    manifests = _tracked_manifests(root)
    if manifests is None:
        findings.append(
            LadderFinding(
                level="warning", code="manifests-unreadable", message="`git ls-files` failed, so L5 was not run"
            )
        )
        return findings
    r7_text = " ".join(f"{r.name} {r.reuses} {r.new_code}" for r in rows if r.rung == "R7")
    texts: list[str] = []
    for manifest in manifests:
        try:
            texts.append((root / manifest).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
    declared = "\n".join([*texts, r7_text]).lower().replace("_", "-")
    for package in packages:
        name = re.escape(package.lower().replace("_", "-"))
        if not re.search(rf"(?<![\w.-]){name}(?![\w-])", declared):
            findings.append(
                LadderFinding(
                    level="error",
                    code="undeclared-dependency",
                    message=f"§7 External Dependencies package `{package}` is in no tracked manifest and no R7 row names it",
                )
            )
    return findings


def _check_tests(rows: list[LadderRow], tested_modules: list[str]) -> list[LadderFinding]:
    """Return findings for L9."""
    findings: list[LadderFinding] = []
    tested_set = set(tested_modules)
    for row in rows:
        if row.rung == "R7" and row.module not in tested_set:
            findings.append(
                LadderFinding(
                    level="warning",
                    code="new-code-without-test",
                    modules=[row.module],
                    message=f"{row.module} is R7 with no §4 Unit Tests row",
                )
            )
        if row.rung in ("R2", "R3", "R4", "R5", "R6") and row.module in tested_set:
            findings.append(
                LadderFinding(
                    level="warning",
                    code="test-for-reused-code",
                    modules=[row.module],
                    message=f"§4 Unit Tests row targets {row.module} which is {row.rung}",
                )
            )
    return findings


def _check_totals(rows: list[LadderRow], deferred: int, spec_md: str) -> tuple[str, list[LadderFinding]]:
    """Return the computed Ladder line and any totals mismatch."""
    findings: list[LadderFinding] = []
    counts = {"R2": 0, "R3": 0, "R4": 0, "R5": 0, "R6": 0, "R7": 0}
    loc_sum = 0
    for row in rows:
        if row.rung in counts:
            counts[row.rung] += 1
        if row.est_loc is not None:
            loc_sum += row.est_loc
    ladder_line = (
        f"Ladder: reuse {counts['R2']} · stdlib/platform {counts['R3'] + counts['R4']} · "
        f"dependency {counts['R5']} · single change {counts['R6']} · new {counts['R7']} · "
        f"deferred {deferred} · est. new LOC {loc_sum}"
    )
    prose = _prose(spec_md)
    heading = _LADDER_LINE.search(prose)
    m = _TOTALS.search(prose, heading.end() if heading else 0)
    if not m:
        findings.append(LadderFinding(level="error", code="totals-mismatch", message="the `Totals` line is missing"))
        return ladder_line, findings
    t_modules, t_r2, t_r34, t_r5, t_r6, t_r7, t_deferred, t_loc = (int(g) for g in m.groups())
    expected = (
        len(rows),
        counts["R2"],
        counts["R3"] + counts["R4"],
        counts["R5"],
        counts["R6"],
        counts["R7"],
        deferred,
        loc_sum,
    )
    actual = (t_modules, t_r2, t_r34, t_r5, t_r6, t_r7, t_deferred, t_loc)
    if actual != expected:
        findings.append(
            LadderFinding(
                level="error",
                code="totals-mismatch",
                message=(
                    f"Totals says modules {t_modules}, reuse {t_r2}, stdlib/platform {t_r34}, dependency {t_r5}, "
                    f"single change {t_r6}, new {t_r7}, deferred {t_deferred}, est. new LOC {t_loc}; "
                    f"rows say modules {expected[0]}, reuse {expected[1]}, stdlib/platform {expected[2]}, dependency {expected[3]}, "
                    f"single change {expected[4]}, new {expected[5]}, deferred {expected[6]}, est. new LOC {expected[7]}"
                ),
            )
        )
    return ladder_line, findings


def check_ladder(spec_path: Path, root: Path) -> LadderReport:
    """Run L1–L5, L9 and the Totals check over one spec.

    Never raises for a bad spec: an unreadable file or a ValueError from `parse_ladder` yields
    status "invalid" with one error finding (`unreadable-spec` / `malformed-table`).
    Module ids are normalized ("### Module 3: X" and "M3: X" both → "M3").
    Evidence citations are every `path:NN` inside backticks in the "Reuses" cell.
    Manifests are the tracked files matching MANIFEST_GLOBS (`git ls-files` with cwd=root);
    when git fails, L5 is skipped with the `manifests-unreadable` warning.
    """
    try:
        spec_md = spec_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return LadderReport(
            spec=str(spec_path),
            status="invalid",
            findings=[LadderFinding(level="error", code="unreadable-spec", message=str(exc))],
        )
    try:
        rows = parse_ladder(spec_md)
    except ValueError as exc:
        return LadderReport(
            spec=str(spec_path),
            status="invalid",
            findings=[LadderFinding(level="error", code="malformed-table", message=str(exc))],
        )
    if rows is None:
        return LadderReport(spec=str(spec_path), status="skipped")
    prose = _prose(spec_md)
    modules = _read_modules(prose)
    edit_sites = _read_edit_sites(prose)
    packages = _read_packages(prose)
    tested_modules = _read_tested_modules(prose)
    deferred = _read_deferred(prose)
    findings: list[LadderFinding] = []
    findings.extend(_check_coverage(rows, modules))
    findings.extend(_check_reuse_evidence(rows, spec_md, edit_sites, modules, root))
    findings.extend(_check_new_code_proof(rows))
    findings.extend(_check_create_rows(rows, edit_sites, modules))
    findings.extend(_check_dependencies(rows, packages, root))
    findings.extend(_check_tests(rows, tested_modules))
    ladder_line, totals_findings = _check_totals(rows, deferred, spec_md)
    findings.extend(totals_findings)
    status = "fail" if any(f.level == "error" for f in findings) else "pass"
    return LadderReport(
        spec=str(spec_path),
        status=status,
        rows=rows,
        deferred=deferred,
        ladder_line=ladder_line,
        findings=findings,
    )


def format_report(report: LadderReport) -> str:
    """Render status, findings in error-first order and the computed Ladder line."""
    error_count = len(report.errors)
    warning_count = len(report.findings) - error_count
    lines = [
        f"{report.spec}: {report.status} — {len(report.rows)} modules, {error_count} error(s), {warning_count} warning(s)"
    ]
    for finding in sorted(report.findings, key=lambda f: (f.level != "error", f.code)):
        modules = f"{', '.join(finding.modules)} — " if finding.modules else ""
        lines.append(f"  {finding.level.upper():7} {finding.code}: {modules}{finding.message}")
    if report.ladder_line:
        lines.append(report.ladder_line)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: `<spec> [--root .] [--json]`; returns EXIT_BY_STATUS[report.status]."""
    parser = argparse.ArgumentParser(description="Check a spec's Necessity Ladder (FEAT-909).")
    parser.add_argument("spec", type=Path)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--json", action="store_true", help="Emit the LadderReport as JSON.")
    args = parser.parse_args(argv)
    spec_path = args.spec.resolve()
    root = args.root.resolve()
    if not root.is_dir():
        parser.error(f"--root is not a directory: {args.root}")
    report = check_ladder(spec_path, root)
    if args.json:
        print(json.dumps(report.model_dump(), indent=2))  # noqa: T201 - CLI output
    else:
        print(format_report(report))  # noqa: T201 - CLI output
    return EXIT_BY_STATUS[report.status]


if __name__ == "__main__":
    raise SystemExit(main())
