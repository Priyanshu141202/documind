import re

from pypdf import PdfReader


def _clean(text: str) -> str:
    text = text.replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # re-join words hyphenated across lines
    text = re.sub(r"[ \t]+", " ", text)
    return text


def extract_pdf_pages(path: str) -> tuple[list[tuple[int, str]], int]:
    """Return ([(page_number, text), ...], total_pages). Pages are 1-based."""
    reader = PdfReader(path)
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            raise ValueError("This PDF is password protected.")

    pages: list[tuple[int, str]] = []
    for number, page in enumerate(reader.pages, start=1):
        text = _clean(page.extract_text() or "")
        if text.strip():
            pages.append((number, text))

    if not pages:
        raise ValueError("No text found in this PDF (it may be a scanned image).")
    return pages, len(reader.pages)
