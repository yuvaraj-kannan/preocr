from types import SimpleNamespace

import pytest

from preocr import extract_native_data
from preocr._pymupdf import fitz
from preocr.extraction import pdf_extractor as pdf


def test_span_spacing():
    def span(text, x, y):
        return {"text": text, "size": 10, "bbox": (x, y, x + 10, y + 10)}

    lines = [
        {"spans": [span("AI", 0, 0), span("Sys", 11.8, 0), span("tems", 22, 0)]},
        {"spans": [span("Software ", 50, 20), span("Engineer", 64, 20)]},
    ]
    page = SimpleNamespace(get_text=lambda mode: {"blocks": [{"lines": lines}]})
    elements = pdf._extract_page_elements_pymupdf(page, 1, 300, 400, 0, True)
    assert elements[0].text == "AI Systems\nSoftware Engineer"


@pytest.mark.parametrize("fallback", [False, True])
def test_native_word_gaps(tmp_path, monkeypatch, fallback):
    path = tmp_path / "spacing.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        for y, words in [
            (100, ["AI", "Systems", "Engineer"]),
            (125, ["4+", "years", "of", "experience"]),
        ]:
            x = 50
            for word in words:
                page.insert_text((x, y), word, fontsize=10)
                x += fitz.get_text_length(word, fontsize=10) + 2
        doc.save(str(path))

    if fallback:
        monkeypatch.setattr(pdf, "fitz", None)
    result = extract_native_data(path)
    assert result.metadata["extraction_method"] == ("pdfplumber" if fallback else "pymupdf")
    data = extract_native_data(path, output_format="json")
    md = extract_native_data(path, output_format="markdown", markdown_clean=True)
    for text in (
        "\n".join(e.text for e in result.elements),
        "\n".join(e["text"] for e in data["elements"]),
        md["complete"],
        md["pagewise"][1],
    ):
        _, rest = text.split("AI Systems Engineer")
        assert "\n" in rest.split("4+ years of experience")[0]
        assert "4+ years of experience" in rest


@pytest.mark.parametrize("fallback", [False, True])
def test_table_order(tmp_path, monkeypatch, fallback):
    path = tmp_path / "table.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        # Include narrative so duplicate detection does not discard a table-only page.
        page.insert_text(
            (50, 50), "Office supplies ordered by the engineering department last week."
        )
        for i in range(4):
            page.draw_line((50, 100 + i * 30), (350, 100 + i * 30))
            page.draw_line((50 + i * 100, 100), (50 + i * 100, 190))
        for i, row in enumerate(
            [("Name", "Qty", "Price"), ("Red pen", "2", "10"), ("Ink", "3", "15")]
        ):
            for j, value in enumerate(row):
                page.insert_text((60 + j * 100, 120 + i * 30), value)
        doc.save(str(path))
    if fallback:
        monkeypatch.setattr(pdf, "fitz", None)
    result = extract_native_data(path)
    assert result.tables
    md = extract_native_data(path, output_format="markdown", markdown_clean=True)["complete"]
    assert md.index("| Red pen | 2 | 10 |") < md.index("| Ink | 3 | 15 |")


@pytest.mark.parametrize("include_bbox", [True, False])
def test_layout_rows_separate_prose_and_preserve_positions(include_bbox):
    from preocr.extraction.formatters import format_result
    from preocr.extraction.schemas import ExtractionResult

    def line(text, x, y):
        box = [x, y, x + 60, y + 10]
        return {"bbox": box, "spans": [{"text": text, "bbox": box, "size": 10}]}

    lines = [
        line("Earlier text", 20, 80),
        line("2025", 300, 101),
        line("Engineer", 20, 100),
        line("Company", 20, 115),
        line("India", 300, 115),
        line("Next paragraph", 20, 130),
    ]
    page = SimpleNamespace(get_text=lambda mode: {"blocks": [{"lines": lines}]})
    elements = pdf._extract_page_elements_pymupdf(page, 1, 400, 600, 0, include_bbox)
    assert [e.text for e in elements] == [
        "Earlier text",
        "Engineer\t2025\nCompany\tIndia",
        "Next paragraph",
    ]
    result = ExtractionResult(
        file_path="layout.pdf",
        file_type="pdf",
        extraction_method="native",
        overall_confidence=1,
        elements=elements,
    )
    rows = format_result(result, "json")["elements"][1]["metadata"]["layout_rows"]
    assert [[c["text"] for c in row] for row in rows] == [
        ["Engineer", "2025"],
        ["Company", "India"],
    ]
    if include_bbox:
        assert rows[0][1]["bbox"] == [300, 101, 360, 111]
        assert elements[1].bbox.y0 == 100
        assert elements[1].bbox.y1 == 125
    else:
        assert all("bbox" not in c for row in rows for c in row)
    for clean, structured in [(True, False), (True, True), (False, False)]:
        md = format_result(result, "markdown", markdown_clean=clean, markdown_structured=structured)
        for output in [md["complete"], md["pagewise"][1]]:
            assert "Engineer\u2003\u20032025  \nCompany\u2003\u2003India" in output
            assert (
                output.index("Earlier text")
                < output.index("Engineer")
                < output.index("Next paragraph")
            )
