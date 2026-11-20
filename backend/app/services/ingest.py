"""The ingestion pipeline. Runs inside a Celery worker (see tasks.py).

PDF:  extract text -> structure-aware chunks -> embeddings -> pgvector -> summaries
Code: read zip -> AST analysis -> chunks         -> embeddings -> pgvector -> summaries
Progress (0-100) and the current stage are written to the documents table after every step,
and the UI simply polls GET /documents/{id}.
"""
import logging

from sqlalchemy import delete

from app.config import settings
from app.database import SessionLocal
from app.models import Chunk, Document
from app.services import code_analyzer, summarize
from app.services.chunking import chunk_pages
from app.services.embeddings import embed_texts
from app.services.extract import extract_pdf_pages

log = logging.getLogger(__name__)
BATCH_SIZE = 32


def _update(db, doc, **fields):
    for key, value in fields.items():
        setattr(doc, key, value)
    db.commit()


def run_ingestion(document_id: int) -> None:
    db = SessionLocal()
    doc = None
    try:
        doc = db.get(Document, document_id)
        if doc is None:
            return

        db.execute(delete(Chunk).where(Chunk.document_id == doc.id))  # makes retries safe
        _update(db, doc, status="processing", stage="Reading file", progress=5, error=None)

        if doc.kind == "pdf":
            pages, total_pages = extract_pdf_pages(doc.file_path)
            doc.page_count = total_pages
            _update(db, doc, stage="Splitting into sections", progress=12)
            pieces = chunk_pages(pages, settings.chunk_size, settings.chunk_overlap)
        else:
            _update(db, doc, stage="Analyzing code", progress=12)
            pieces = code_analyzer.analyze_zip(doc.file_path)

        if not pieces:
            raise ValueError("No content could be extracted from this file.")

        rows: list[Chunk] = []
        for start in range(0, len(pieces), BATCH_SIZE):
            batch = pieces[start : start + BATCH_SIZE]
            vectors = embed_texts([p.content for p in batch])
            for piece, vector in zip(batch, vectors):
                row = Chunk(
                    document_id=doc.id,
                    user_id=doc.user_id,
                    kind="chunk",
                    content=piece.content,
                    page=piece.page,
                    section=piece.section,
                    embedding=vector,
                )
                db.add(row)
                rows.append(row)
            db.commit()
            done = min(start + BATCH_SIZE, len(pieces))
            _update(db, doc, stage=f"Embedding {done} of {len(pieces)} sections", progress=20 + int(60 * done / len(pieces)))

        _update(db, doc, stage="Summarizing", progress=82)
        try:
            summarize.build_summaries(
                db, doc, rows,
                on_progress=lambda i, n: _update(db, doc, progress=82 + int(16 * i / n)),
            )
        except Exception as exc:  # summaries are optional: the document is still searchable
            log.warning("Summaries failed for document %s: %s", document_id, exc)
            db.rollback()
            doc.error = f"Ready, but summaries could not be created: {str(exc)[:200]}"

        _update(db, doc, status="ready", stage="Ready", progress=100)

    except Exception as exc:
        log.exception("Ingestion failed for document %s", document_id)
        db.rollback()
        if doc is not None:
            doc.status, doc.stage, doc.error = "failed", "Failed", str(exc)[:500]
            db.commit()
    finally:
        db.close()
