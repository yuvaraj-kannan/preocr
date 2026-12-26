"""Optional CPU OCR adapters. Import a backend only when a page needs it."""

from typing import Callable, Union

import numpy as np

Recognizer = Callable[[np.ndarray], str]
Engine = Union[str, Recognizer]
ENGINES = ("tesseract", "rapidocr", "paddleocr")


def load_engine(engine: Engine) -> Recognizer:
    if callable(engine):
        return engine
    try:
        if engine == "tesseract":
            import pytesseract

            def tesseract(image):
                try:
                    return pytesseract.image_to_string(image)
                except pytesseract.TesseractNotFoundError as exc:
                    raise RuntimeError(
                        "Install the Tesseract executable and add it to PATH."
                    ) from exc

            return tesseract
        if engine == "rapidocr":
            from rapidocr import RapidOCR

            rapid = RapidOCR()

            def rapidocr(image):
                return "\n".join(rapid(image).txts or ())

            return rapidocr
        if engine == "paddleocr":
            from paddleocr import PaddleOCR

            paddle = PaddleOCR(
                device="cpu",
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
            )

            def paddleocr(image):
                # Paddle expects three channels, even for a grayscale page.
                pixels = np.repeat(image[:, :, None], 3, axis=2)
                return "\n".join(
                    line for page in paddle.predict(pixels) for line in page["rec_texts"]
                )

            return paddleocr
    except ImportError as exc:
        raise ImportError(f"Install preocr[{engine}] to use {engine}. {exc}") from exc
    raise ValueError(f"Unknown OCR engine: {engine}")
