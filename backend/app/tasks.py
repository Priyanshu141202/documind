from celery import Celery

from app.config import settings
from app.services.ingest import run_ingestion

celery_app = Celery("documind", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(task_track_started=True, worker_prefetch_multiplier=1)


@celery_app.task(name="ingest_document")
def ingest_document_task(document_id: int) -> None:
    run_ingestion(document_id)
