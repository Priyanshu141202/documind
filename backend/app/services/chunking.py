"""Structure-aware chunking.

Plain fixed-size splitting cuts through chapters and sentences. Here we:
  1. detect headings and start a new chunk at each one (so a chunk never mixes sections)
  2. fill chunks up to `size` characters, carrying `overlap` characters into the next chunk
  3. remember the page where each chunk starts, for page-level citations
"""
import re
from dataclasses import dataclass

MIN_CHARS = 40

_HEADING_WORDS = re.compile(r"^(chapter|section|part|appendix|unit|lesson)\b.{0,70}$", re.I)
_NUMBERED = re.compile(r"^\d+(\.\d+){0,3}[.)]?\s+[A-Z][^.!?]{2,80}$")


@dataclass
class ChunkData:
    content: str
    page: int | None = None
    section: str | None = None


def looks_like_heading(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 80 or len(s.split()) > 10:
        return False
    if s.endswith((".", ",", ";")):
        return False
    if _HEADING_WORDS.match(s) or _NUMBERED.match(s):
        return True
    letters = [c for c in s if c.isalpha()]
    return len(letters) >= 4 and s.isupper()


def chunk_pages(pages: list[tuple[int, str]], size: int = 1000, overlap: int = 150) -> list[ChunkData]:
    chunks: list[ChunkData] = []
    section: str | None = None
    buf, buf_page, fresh = "", None, 0  # fresh = characters added since the last emitted chunk

    for page_no, text in pages:
        for raw in text.split("\n"):
            line = raw.strip()
            if not line or line.isdigit():  # skip blanks and bare page numbers
                continue

            if looks_like_heading(line):
                if fresh >= MIN_CHARS:
                    chunks.append(ChunkData(buf.strip(), buf_page, section))
                section = line
                buf, buf_page, fresh = line + "\n", page_no, 0
                continue

            if not buf:
                buf_page = page_no
            buf += line + " "
            fresh += len(line) + 1

            if len(buf) >= size:
                chunks.append(ChunkData(buf.strip(), buf_page, section))
                tail = buf[-overlap:] if overlap else ""
                if " " in tail:
                    tail = tail[tail.index(" ") + 1:]  # start the overlap on a word boundary
                buf, buf_page, fresh = tail, page_no, 0

    if fresh >= MIN_CHARS:
        chunks.append(ChunkData(buf.strip(), buf_page, section))
    return chunks
