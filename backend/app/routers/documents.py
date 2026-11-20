import re
import uuid
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.deps import get_current_user
from app.models import Document, User
from app.schemas import DocumentOut
from app.tasks import ingest_document_task

router = APIRouter(prefix="/documents", tags=["documents"])


def _owned_document(db: Session, user: User, document_id: int) -> Document:
    doc = db.get(Document, document_id)
    if doc is None or doc.user_id != user.id:  # 404, not 403: don't reveal that it exists
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return doc


@router.post("", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
def upload_document(file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Upload a .pdf (book/paper) or a .zip (Python project). Processing runs in the background."""
    filename = Path(file.filename or "upload").name
    suffix = Path(filename).suffix.lower()
    if suffix not in {".pdf", ".zip"}:
        raise HTTPException(400, "Only .pdf and .zip files are supported")

    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", filename)
    folder = Path(settings.storage_dir) / "uploads" / str(user.id)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid.uuid4().hex}_{safe_name}"

    limit = settings.max_upload_mb * 1024 * 1024
    written = 0
    with open(path, "wb") as out:
        while block := file.file.read(1024 * 1024):
            written += len(block)
            if written > limit:
                out.close()
                path.unlink(missing_ok=True)
                raise HTTPException(413, f"File is larger than {settings.max_upload_mb} MB")
            out.write(block)

    with open(path, "rb") as check:  # trust the content, not the extension
        header = check.read(4)
    if (suffix == ".pdf" and header != b"%PDF") or (suffix == ".zip" and not zipfile.is_zipfile(path)):
        path.unlink(missing_ok=True)
        raise HTTPException(400, f"This file is not a valid {suffix[1:].upper()}")

    doc = Document(user_id=user.id, filename=filename, kind="pdf" if suffix == ".pdf" else "code", file_path=str(path))
    db.add(doc)
    db.commit()
    db.refresh(doc)

    try:
        ingest_document_task.delay(doc.id)
    except Exception:
        doc.status, doc.stage, doc.error = "failed", "Failed", "Could not start processing. Is Redis running?"
        db.commit()
        raise HTTPException(503, "Could not queue the processing job. Is Redis running?")
    return doc


@router.get("", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return db.scalars(select(Document).where(Document.user_id == user.id).order_by(Document.id.desc())).all()


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(document_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _owned_document(db, user, document_id)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    doc = _owned_document(db, user, document_id)
    Path(doc.file_path).unlink(missing_ok=True)
    db.delete(doc)  # chunks are removed by the database (ON DELETE CASCADE)
    db.commit()
