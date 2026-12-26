"""Table geometry must stay local to the page and independent of output options."""

import pytest

from preocr import extract_native_data
from preocr._pymupdf import fitz
from preocr.extraction import pdf_extractor as pdf


@pytest.mark.parametrize("fallback", [False, True])
@pytest.mark.parametrize("include_bbox", [True, False])
@pytest.mark.parametrize("include_tables", [True, False])
def test_table_isolation(tmp_path, monkeypatch, fallback, include_bbox, include_tables):
    path = tmp_path / "table.pdf"
    with fitz.open() as doc:
        first = doc.new_page(width=400, height=500)
        first.insert_text((50, 212), "OtherPageMarker")
        page = doc.new_page(width=400, height=500)
        page.insert_text((50, 80), "Body text outside the grid must be preserved.")
        for i in range(4):
            page.draw_line((40, 200 + i * 16), (340, 200 + i * 16))
            page.draw_line((40 + i * 100, 200), (40 + i * 100, 248))
        for i in range(3):
            for j in range(3):
                page.insert_text((50 + j * 100, 212 + i * 16), f"Cell{i}{j}", fontsize=9)
        page.insert_text((50, 420), "BelowTableMarker")
        doc.save(str(path))

    if fallback:
        monkeypatch.setattr(pdf, "fitz", None)
    result = extract_native_data(path, include_tables=include_tables, include_bbox=include_bbox)
    assert not result.errors
    text = " ".join(e.text or "" for e in result.elements)
    assert "OtherPageMarker" in text
    assert "BelowTableMarker" in text
    assert "Body text" in text
    if not include_bbox:
        assert all(e.bbox.x0 == e.bbox.y0 == 0 for e in result.elements)
    if not include_tables:
        assert not result.tables
        assert "Cell00" in text
        return
    (table,) = result.tables
    assert table.page_number == 2
    assert (table.rows, table.columns) == (3, 3)
    assert {c.text for c in table.cells} == {f"Cell{i}{j}" for i in range(3) for j in range(3)}
    if include_bbox:
        for cell in table.cells:
            assert table.bbox.x0 <= cell.bbox.x0 < cell.bbox.x1 <= table.bbox.x1
            assert table.bbox.y0 <= cell.bbox.y0 < cell.bbox.y1 <= table.bbox.y1
    else:
        assert all(c.bbox == table.bbox for c in table.cells)
