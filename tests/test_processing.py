"""Exercise optional OCR routing without loading third-party models."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from preocr import extract_native_data, process_document, process_documents
from preocr._pymupdf import fitz
from preocr.ocr import load_engine


@pytest.fixture
def mixed(tmp_path):
    path = tmp_path / "mixed.pdf"
    with fitz.open() as doc:
        for number in (1, 2, 3):
            page = doc.new_page(width=400, height=400)
            if number == 2:
                pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20), False)
                pix.clear_with(40)
                page.insert_image(page.rect, pixmap=pix)
            else:
                page.insert_textbox(
                    page.rect, f"Digital page {number} with sufficient text. " * 32, fontsize=9
                )
        doc.save(str(path))
    return path


def test_skip_without_engine(mixed, monkeypatch):
    render = Mock(side_effect=AssertionError)
    monkeypatch.setattr("preocr.processing.prepare_for_ocr", render)
    monkeypatch.setattr("preocr.processing.load_engine", render)
    result = process_document(mixed)
    render.assert_not_called()
    assert result["native_pages"] == [1, 3]
    assert result["pages_needing_ocr"] == result["skipped_pages"] == [2]
    assert result["pagewise"][2] is None
    assert result["errors"] == []
    assert "Digital page 3" in result["complete"]


def test_callback_and_placement(mixed):
    callback = Mock(return_value="Scanned text")
    result = process_document(mixed, ocr_engine=callback, output_format="pydantic", dpi=72)
    assert callback.call_count == 1
    assert callback.call_args.args[0].shape == (400, 400)
    assert result.ocr_pages == result.pages_needing_ocr == [2]
    assert result.skipped_pages == []
    assert (
        result.complete.index("Digital page 1")
        < result.complete.index("Scanned text")
        < result.complete.index("Digital page 3")
    )
    extracted = extract_native_data(mixed)
    assert not extracted.errors
    assert len(extracted.images) == 1
    assert extracted.images[0].bbox.page_number == 2
    assert extracted.images[0].metadata["width"] == 20


def test_failed_page_and_batch_order(mixed):
    results = process_documents(
        [mixed.with_name("missing.pdf"), mixed],
        output_format="json",
        ocr_engine=Mock(side_effect=RuntimeError("unavailable")),
        dpi=72,
    )
    assert results[0]["errors"]
    assert results[1]["failed_pages"] == [2]
    assert "unavailable" in results[1]["errors"][0]
    assert results[1]["pagewise"]["2"] is None
    assert results[1]["native_pages"] == [1, 3]


def test_optional_adapters(monkeypatch):
    pixels = np.zeros((10, 20), dtype=np.uint8)
    monkeypatch.setitem(
        sys.modules, "pytesseract", SimpleNamespace(image_to_string=lambda a: "hello")
    )
    assert load_engine("tesseract")(pixels) == "hello"
    monkeypatch.setitem(
        sys.modules,
        "rapidocr",
        SimpleNamespace(RapidOCR=lambda: lambda a: SimpleNamespace(txts=("a", "b"))),
    )
    assert load_engine("rapidocr")(pixels) == "a\nb"
    paddle = Mock()
    paddle.return_value.predict.return_value = [{"rec_texts": ["one", "two"]}]
    monkeypatch.setitem(sys.modules, "paddleocr", SimpleNamespace(PaddleOCR=paddle))
    assert load_engine("paddleocr")(pixels) == "one\ntwo"
    assert paddle.call_args.kwargs["device"] == "cpu"
    assert paddle.return_value.predict.call_args.args[0].shape == (10, 20, 3)


def test_missing_extra(monkeypatch):
    monkeypatch.setitem(sys.modules, "rapidocr", None)
    with pytest.raises(ImportError, match=r"preocr\[rapidocr\]"):
        load_engine("rapidocr")
