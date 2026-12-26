"""Expose PyMuPDF under the existing internal alias."""

try:
    import pymupdf as fitz
except ModuleNotFoundError as exc:
    if exc.name != "pymupdf":
        raise
    # Older PyMuPDF releases only provide the legacy module.
    import fitz

__all__ = ["fitz"]
