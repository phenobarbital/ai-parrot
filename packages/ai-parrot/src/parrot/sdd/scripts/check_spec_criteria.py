"""Read the acceptance criteria section (section 5) of an SDD specification.

Exit matrix: 0 valid · 1 content findings · 2 unreadable input.
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from parrot.sdd.scripts.check_spec_ladder import _mask_fences

EXIT_VALID = 0
EXIT_FINDINGS = 1
EXIT_UNREADABLE = 2

_SECTION_HEADING = re.compile(r"^## 5\. Acceptance Criteria[ \t]*$", re.M)
_BOUNDARY = re.compile(r"^#{1,2}(?=\s)", re.M)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_EXOTIC_BREAKS = re.compile("[\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]")
_CHECKBOX = re.compile(r"^- \[([ xX])\](?:[ \t]+(.*))?$")
_LIST_MARKER = re.compile(r"(?:[-*+]|[0-9]+[.)])(?:[ \t]|$)")
_CODE_SPAN = re.compile(r"`[^`]*`")
_ID_FULL = re.compile(r"AC-?([0-9]+)")
_PLACEHOLDER = re.compile(r"Criterion N(?![A-Za-z0-9])|<[^<>\n]+>")


class CriterionRow(BaseModel):
    """One valid criterion in display order."""

    model_config = ConfigDict(extra="forbid", strict=True)

    id: str
    text: str
    checked: bool
    line: int


class CriterionFinding(BaseModel):
    """One content finding with its stable code and source line (0 when no line applies)."""

    model_config = ConfigDict(extra="forbid", strict=True)

    code: str
    line: int
    message: str
    id: str | None = None


class CriteriaReport(BaseModel):
    """Report section 5 rows and findings, omitting the digest on any error."""

    model_config = ConfigDict(extra="forbid", strict=True)

    criteria: list[CriterionRow] = Field(default_factory=list)
    findings: list[CriterionFinding] = Field(default_factory=list)
    digest: str | None = None


class _Item:
    """A top-level checkbox bullet with its joined continuation text."""

    def __init__(self, line: int, checked: bool, first: str) -> None:
        self.line = line
        self.checked = checked
        self.parts = [first]


def canonical_id(raw: str) -> str:
    """Return a positive canonical AC identifier or raise ValueError on malformed input.

    Args:
        raw: Identifier token such as ``AC1``, ``AC-1`` or ``AC01``.

    Returns:
        The canonical form ``AC<n>`` without padding or hyphen.

    Raises:
        ValueError: When the token is not ASCII ``AC`` with optional hyphen and digits, or is zero.
    """
    match = _ID_FULL.fullmatch(raw)
    if match is None:
        raise ValueError("malformed criterion identifier")
    number = int(match.group(1))
    if number == 0:
        raise ValueError("criterion identifier must be positive")
    return f"AC{number}"


def _mask(spec_md: str) -> str:
    """Blank fenced examples and HTML comments while keeping every physical line number."""
    normalized = _EXOTIC_BREAKS.sub(" ", spec_md.replace("\r\n", "\n").replace("\r", "\n"))
    fenced = _mask_fences(normalized)
    return _COMMENT.sub(lambda match: "\n" * match.group(0).count("\n"), fenced)


def _split_token(text: str) -> tuple[str, str, bool]:
    """Split the leading identifier token from one normalized criterion text.

    Returns:
        The token, the remaining statement text and whether the token was bold.
    """
    if text.startswith("**"):
        end = text.find("**", 2)
        if end == -1:
            token, rest, bold = text[2:], "", True
        else:
            token, rest, bold = text[2:end], text[end + 2 :], True
        if token.endswith(":"):
            token = token[:-1]
    else:
        token = re.match(r"[^\s:*]*", text).group(0)  # type: ignore[union-attr]
        rest, bold = text[len(token) :], False
    if rest.startswith(":"):
        rest = rest[1:]
    return token, rest.strip(), bold


def _is_attempted_id(token: str, bold: bool) -> bool:
    """Whether the token was written as an identifier (and so must be valid)."""
    return token.startswith("AC") and (bold or re.match(r"AC[-0-9]", token) is not None)


def _section_items(heading_line: int, body: str) -> list[_Item]:
    """Collect top-level list items; any item that is not a checkbox is kept empty so it is reported."""
    items: list[_Item] = []
    current: _Item | None = None
    for offset, raw in enumerate(body.split("\n")):
        line = raw.rstrip()
        if not line:
            continue
        match = _CHECKBOX.match(line)
        if match:
            current = _Item(heading_line + offset, match.group(1) in "xX", match.group(2) or "")
            items.append(current)
        elif _LIST_MARKER.match(line):
            # Never drop a mistyped criterion: it would lose its coverage check.
            items.append(_Item(heading_line + offset, False, ""))
            current = None
        elif line[0] in " \t":
            if current is not None:
                current.parts.append(line.strip())
        else:
            current = None
    return items


def _digest(rows: list[CriterionRow]) -> str:
    """SHA-256 of compact UTF-8 JSON with numerically sorted canonical ID and text pairs."""
    pairs = sorted(
        ({"id": row.id, "text": row.text} for row in rows),
        key=lambda pair: int(pair["id"][2:]),
    )
    payload = json.dumps(pairs, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def parse_criteria(spec_md: str) -> CriteriaReport:
    """Parse only section 5 and retain source lines, normalized collisions and placeholder diagnostics.

    Args:
        spec_md: Full text of the specification. It is never executed.

    Returns:
        The ordered criteria, findings and a digest that is present only when there are no findings.
    """
    masked = _mask(spec_md)
    headings = list(_SECTION_HEADING.finditer(masked))
    if not headings:
        finding = CriterionFinding(code="section-missing", line=0, message="no level-two section 5 heading")
        return CriteriaReport(findings=[finding])
    if len(headings) > 1:
        line = masked.count("\n", 0, headings[1].start()) + 1
        finding = CriterionFinding(code="section-repeated", line=line, message="section 5 heading appears twice")
        return CriteriaReport(findings=[finding])

    heading = headings[0]
    heading_line = masked.count("\n", 0, heading.start()) + 1
    boundary = _BOUNDARY.search(masked, heading.end())
    end = boundary.start() if boundary else len(masked)
    items = _section_items(heading_line, masked[heading.end() : end])

    findings: list[CriterionFinding] = []
    rows: list[CriterionRow] = []
    seen: dict[str, int] = {}
    if not items:
        findings.append(CriterionFinding(code="criteria-empty", line=heading_line, message="section 5 has no criteria"))

    for item in items:
        text = " ".join(" ".join(item.parts).split())
        token, rest, bold = _split_token(text)
        if not _is_attempted_id(token, bold):
            findings.append(
                CriterionFinding(code="criterion-unnumbered", line=item.line, message="criterion has no AC identifier")
            )
            continue
        try:
            criterion_id = canonical_id(token)
        except ValueError as exc:
            findings.append(CriterionFinding(code="criterion-invalid-id", line=item.line, message=str(exc)))
            continue
        if not rest:
            findings.append(
                CriterionFinding(
                    code="criterion-empty-text", line=item.line, message="criterion text is empty", id=criterion_id
                )
            )
            continue
        if _PLACEHOLDER.search(_CODE_SPAN.sub("", rest)):
            findings.append(
                CriterionFinding(
                    code="criterion-placeholder",
                    line=item.line,
                    message="template placeholder left in criterion",
                    id=criterion_id,
                )
            )
            continue
        if criterion_id in seen:
            findings.append(
                CriterionFinding(
                    code="criterion-duplicate-id",
                    line=item.line,
                    message=f"identifier already used on line {seen[criterion_id]}",
                    id=criterion_id,
                )
            )
            continue
        seen[criterion_id] = item.line
        rows.append(CriterionRow(id=criterion_id, text=rest, checked=item.checked, line=item.line))

    digest = None if findings else _digest(rows)
    return CriteriaReport(criteria=rows, findings=findings, digest=digest)


def _render_text(report: CriteriaReport) -> str:
    """Plain-text rendering: one line per criterion, then findings and the digest."""
    lines = [f"{row.id} [{'x' if row.checked else ' '}] line {row.line}: {row.text}" for row in report.criteria]
    lines.extend(f"finding {item.code} line {item.line}: {item.message}" for item in report.findings)
    lines.append(f"digest: {report.digest}" if report.digest else "digest: omitted")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Read one UTF-8 spec without executing its contents. Emit text or JSON and return 0, 1 or 2.

    Args:
        argv: Optional argument vector; defaults to ``sys.argv[1:]``.

    Returns:
        0 when valid, 1 for content findings, 2 when the spec cannot be read as UTF-8 text.
    """
    parser = argparse.ArgumentParser(description="Read the acceptance criteria (section 5) of an SDD spec.")
    parser.add_argument("spec", type=Path)
    parser.add_argument("--json", action="store_true", help="Emit the CriteriaReport as JSON.")
    args = parser.parse_args(argv)
    try:
        spec_md = args.spec.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        print("error: spec is not valid UTF-8", file=sys.stderr)  # noqa: T201 - CLI output
        return EXIT_UNREADABLE
    except OSError as exc:
        print(f"error: cannot read spec: {exc.strerror or 'unreadable'}", file=sys.stderr)  # noqa: T201 - CLI output
        return EXIT_UNREADABLE
    report = parse_criteria(spec_md)
    if args.json:
        print(report.model_dump_json(indent=2))  # noqa: T201 - CLI output
    else:
        print(_render_text(report))  # noqa: T201 - CLI output
    return EXIT_FINDINGS if report.findings else EXIT_VALID


if __name__ == "__main__":
    raise SystemExit(main())
