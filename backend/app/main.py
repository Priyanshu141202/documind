from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import models  # noqa: F401  (registers the tables on Base)
from app.config import settings
from app.database import Base, engine, get_db
from app.routers import auth, chat, documents


@asynccontextmanager
async def lifespan(app: FastAPI):
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(engine)
    (Path(settings.storage_dir) / "uploads").mkdir(parents=True, exist_ok=True)
    yield


app = FastAPI(title="DocuMind", description="RAG Q&A over PDFs and codebases", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(documents.router)
app.include_router(chat.router)


@app.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    ext = db.execute(text("SELECT extname FROM pg_extension WHERE extname = 'vector'")).scalar()
    return {"status": "ok", "database": "connected", "pgvector": ext == "vector"}
