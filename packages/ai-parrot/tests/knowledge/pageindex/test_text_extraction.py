"""Dense PDF imports retain their text and pages without entering layout analysis."""

import asyncio
from pathlib import Path
from unittest.mock import Mock

import pymupdf
import pytest

from parrot.knowledge.pageindex import builder


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["text", "auto"])
async def test_dense_pdf_avoids_layout_and_preserves_every_page(tmp_path: Path, monkeypatch, mode: str) -> None:
    """Use a real dense text-layer PDF; a layout call would fail immediately."""
    path = tmp_path / "dense.pdf"
    with pymupdf.open() as pdf:
        for index in range(2):
            page = pdf.new_page(width=2000, height=2000)
            for line in range(200):
                page.insert_text((10, 10 + line * 8), f"PAGE{index + 1} ROW{line} " + "12345 " * 50, fontsize=4)
        pdf.save(path)
    layout = Mock(side_effect=AssertionError("dense text must bypass geometric extraction"))
    monkeypatch.setattr(builder, "analyze_layout", layout)
    monkeypatch.setattr("parrot.knowledge.pageindex.utils.count_tokens", lambda text, **kw: len(text) // 4)
    result = await asyncio.wait_for(builder.build_page_index(str(path), options={"extraction_mode": mode}), 10)
    assert result["extraction_method"] == "text"
    assert len(result["_pages"]) == 2
    assert all(len(text) >= 50000 for _, text in result["_pages"])
    assert {segment.page for segment in result["_segments"]} == {1, 2}
    assert all(f"PAGE{index}" in text for index, text in result["_pages"])
    layout.assert_not_called()


@pytest.mark.asyncio
async def test_unknown_extraction_mode_is_rejected() -> None:
    """Reject misspelled modes before opening a file."""
    with pytest.raises(ValueError, match="extraction_mode"):
        await builder.build_page_index("missing.pdf", options={"extraction_mode": "typo"})


@pytest.mark.asyncio
async def test_auto_retains_text_layer_after_layout_failure(tmp_path: Path, monkeypatch) -> None:
    """Auto can recover an empty layout extraction; explicit layout keeps its error contract."""
    path = tmp_path / "guide.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((20, 20), "Keep the complete procedure and its page.")
        pdf.save(path)
    monkeypatch.setattr(builder, "analyze_layout", Mock(side_effect=builder.PDFStructureError("layout failed")))
    monkeypatch.setattr("parrot.knowledge.pageindex.utils.count_tokens", lambda text, **kw: len(text) // 4)
    result = await builder.build_page_index(str(path), options={"extraction_mode": "auto"})
    assert result["extraction_method"] == "text"
    assert "complete procedure" in result["_pages"][0][1]
    with pytest.raises(builder.PDFStructureError, match="layout failed"):
        await builder.build_page_index(str(path), options={"extraction_mode": "layout"})
