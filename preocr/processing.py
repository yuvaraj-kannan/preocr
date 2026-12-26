"""Page-level routing for native extraction and optional OCR."""

from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any, Optional, Union, cast

from pydantic import BaseModel, Field

from .constants import Config
from .core.detector import needs_ocr
from .core.extractor import extract_native_data
from .extraction.formatters import format_as_markdown_with_pagewise
from .extraction.schemas import ExtractionResult
from .ocr import ENGINES, Engine, load_engine
from .preprocess import prepare_for_ocr


class DocumentResult(BaseModel):
    file_path: str
    total_pages: int
    pages_needing_ocr: list[int]
    pagewise: dict[int, Optional[str]]
    native_pages: list[int] = Field(default_factory=list)
    skipped_pages: list[int] = Field(default_factory=list)
    ocr_pages: list[int] = Field(default_factory=list)
    failed_pages: list[int] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    complete: str = ""
    native: Optional[ExtractionResult] = None


def _validate(engine, output_format):
    if engine is not None and not callable(engine) and engine not in ENGINES:
        raise ValueError(f"ocr_engine must be one of {ENGINES}, a callable or None")
    if output_format not in ("markdown", "json", "pydantic"):
        raise ValueError("output_format must be markdown, json or pydantic")


def _format(result: DocumentResult, output_format: str):
    if output_format == "pydantic":
        return result
    if output_format == "json":
        return result.model_dump(mode="json")
    return result.model_dump(exclude={"native"})


def process_document(
    file_path: Union[str, Path],
    *,
    ocr_engine: Optional[Engine] = None,
    output_format: str = "markdown",
    dpi: int = 300,
    config: Optional[Config] = None,
    markdown_clean: Optional[bool] = None,
    **native_options: Any,
):
    """Route a PDF or image. Page numbers are one-based. OCR is opt-in."""
    _validate(ocr_engine, output_format)
    if "pages" in native_options:
        raise ValueError(
            "process_document routes all pages. Use extract_native_data for a page selection."
        )
    path = str(file_path)
    decision = needs_ocr(path, page_level=True, config=config)
    pages = decision.get("pages") or []
    count = decision.get("page_count") or len(pages) or 1
    flags = {p["page_number"]: p["needs_ocr"] for p in pages}
    pagewise: dict[int, Optional[str]] = dict.fromkeys(range(1, count + 1))
    scans = [n for n in pagewise if flags.get(n, decision["needs_ocr"])]
    result = DocumentResult(
        file_path=path, total_pages=count, pagewise=pagewise, pages_needing_ocr=scans
    )
    native = [n for n in pagewise if not flags.get(n, decision["needs_ocr"])]
    if native:
        structured = native_options.pop("markdown_structured", False)
        try:
            extracted = cast(
                ExtractionResult,
                extract_native_data(path, pages=native, output_format="pydantic", **native_options),
            )
            result.native = extracted
            result.errors.extend(extracted.errors)
            rendered = cast(
                dict[int, str],
                format_as_markdown_with_pagewise(extracted, clean=True, structured=structured)[
                    "pagewise"
                ],
            )
            for n in native:
                if n not in rendered and extracted.errors:
                    result.failed_pages.append(n)
                else:
                    result.pagewise[n] = rendered.get(n, "")
                    result.native_pages.append(n)
        except Exception as exc:
            result.failed_pages.extend(native)
            result.errors.append(f"Native extraction: {exc}")

    if ocr_engine is None:
        result.skipped_pages = scans
    elif scans:
        recognize = load_engine(ocr_engine)
        for n in scans:
            try:
                images = prepare_for_ocr(path, pages=[n], dpi=dpi)
                if isinstance(images, tuple):
                    images = images[0]
                text = recognize(images[0] if isinstance(images, list) else images)
                if not isinstance(text, str):
                    raise TypeError("OCR engine must return a string")
                result.pagewise[n] = text.strip()
                result.ocr_pages.append(n)
            except Exception as exc:
                result.failed_pages.append(n)
                result.errors.append(f"Page {n}: {exc}")

    result.failed_pages.sort()
    result.complete = "\n\n".join(text for text in result.pagewise.values() if text)
    if markdown_clean is False:
        # Keep the merged page sequence intact, including OCR-only pages.
        lines = [f"# Document: {path}", "", f"**Pages:** {count}"]
        if (
            result.native
            and result.native.metadata
            and native_options.get("include_metadata", True)
        ):
            lines.extend(["", "## Metadata"])
            lines.extend(f"- **{key}:** {value}" for key, value in result.native.metadata.items())
        if result.complete:
            lines.extend(["", "## Content", "", result.complete])
        result.complete = "\n".join(lines)
    return _format(result, output_format)


def _process_file(path, options):
    try:
        return process_document(path, **options)
    except Exception as exc:
        failure = DocumentResult(
            file_path=str(path), total_pages=0, pagewise={}, pages_needing_ocr=[], errors=[str(exc)]
        )
        return _format(failure, options.get("output_format", "markdown"))


def process_documents(files, *, max_workers: int = 1, **options):
    """Return results in input order. Parallel workers require picklable callbacks."""
    _validate(options.get("ocr_engine"), options.get("output_format", "markdown"))
    worker = partial(_process_file, options=options)
    if max_workers == 1:
        return list(map(worker, files))
    with ProcessPoolExecutor(max_workers=max_workers) as pool:
        return list(pool.map(worker, files))
