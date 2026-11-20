"""Hierarchical summarization (map-reduce).

Level 0: the chunks.
Level 1: every group of consecutive chunks gets an LLM summary (stored as kind="summary").
Level 2: all level-1 summaries are combined into one document-level summary.

Broad questions ("what is this book about?") are answered from levels 1-2, which is
far cheaper and more accurate than stuffing hundreds of raw chunks into the prompt.
"""
import math

from sqlalchemy.orm import Session

from app.config import settings
from app.models import Chunk, Document
from app.services import llm
from app.services.embeddings import embed_texts
from app.services.usage import log_usage

MIN_GROUP = 8              # at least this many chunks per summary

SECTION_SYSTEM = (
    "You summarize one part of a larger document. Write 3-5 sentences covering the main ideas, "
    "key names, terms and (for code) files, routes and models. Plain text, no preamble."
)
DOC_SYSTEM = (
    "You are given summaries of consecutive parts of one document. Write a summary of the whole "
    "document in 6-10 sentences: what it is, its main topics or components, and how they fit together. "
    "Plain text, no preamble."
)


def _join_capped(texts: list[str]) -> str:
    cap = settings.summary_group_chars
    joined = "\n\n".join(texts)
    if len(joined) > cap:
        stride = math.ceil(len(joined) / cap)
        joined = "\n\n".join(texts[::stride])
    return joined[:cap]


def _label(group: list[Chunk], index: int, total: int) -> str:
    pages = [c.page for c in group if c.page]
    if pages:
        return f"Pages {min(pages)}-{max(pages)}"
    sections = list(dict.fromkeys(c.section for c in group if c.section))
    if sections:
        return "Sections: " + "; ".join(s[:60] for s in sections[:3])
    return f"Part {index} of {total}"


def build_summaries(db: Session, doc: Document, rows: list[Chunk], on_progress=None) -> None:
    if not llm.is_configured() or not rows:
        return

    group_size = max(MIN_GROUP, math.ceil(len(rows) / settings.max_summary_sections))
    groups = [rows[i : i + group_size] for i in range(0, len(rows), group_size)]

    contents, summary_rows = [], []
    for index, group in enumerate(groups, start=1):
        result = llm.complete(SECTION_SYSTEM, _join_capped([c.content for c in group]), max_tokens=300)
        log_usage(db, doc.user_id, doc.id, "ingest", result.input_tokens, result.output_tokens)
        label = _label(group, index, len(groups))
        contents.append(f"{label}: {result.text.strip()}")
        pages = [c.page for c in group if c.page]
        summary_rows.append((label, min(pages) if pages else None))
        if on_progress:
            on_progress(index, len(groups))

    # Level 2: one summary for the whole document
    overall = llm.complete(DOC_SYSTEM, _join_capped(contents), max_tokens=500)
    log_usage(db, doc.user_id, doc.id, "ingest", overall.input_tokens, overall.output_tokens)
    doc.summary = overall.text.strip()
    contents.append(f"Document overview: {doc.summary}")
    summary_rows.append(("Document overview", None))

    vectors = embed_texts(contents)
    for content, (label, page), vector in zip(contents, summary_rows, vectors):
        db.add(
            Chunk(
                document_id=doc.id,
                user_id=doc.user_id,
                kind="summary",
                content=content,
                page=page,
                section=label,
                embedding=vector,
            )
        )
    db.commit()
