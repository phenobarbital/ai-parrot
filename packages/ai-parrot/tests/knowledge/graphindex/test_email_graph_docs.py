"""The Python example of wiki/knowledge/graphindex/email-graph.md runs as written."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

PAGE = Path(__file__).resolve().parents[5] / "wiki/knowledge/graphindex/email-graph.md"


@pytest.mark.asyncio
async def test_example_runs(tmp_path: Path) -> None:
    code = re.search(r"`{3}python\n(.*?)`{3}", PAGE.read_text(encoding="utf-8"), re.S)
    assert code, "the page has no Python example"
    namespace: dict = {}
    exec(compile(code.group(1), str(PAGE), "exec"), namespace)  # noqa: S102 — our own documentation
    page = await namespace["main"](tmp_path)
    assert page.total == 1
    assert [hit.node.node_id for hit in page.hits] == ["email:m1@x.com"]
