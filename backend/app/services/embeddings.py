"""Local embeddings with fastembed (ONNX, no API key, no GPU).

An embedding turns text into a list of numbers (a vector). Texts with similar meaning
end up with vectors that are close together - that is what makes semantic search work.
The model is downloaded once (~130 MB) on first use and cached in storage/models.
"""
from pathlib import Path

from app.config import settings

_model = None


def _get_model():
    global _model
    if _model is None:
        from fastembed import TextEmbedding

        cache = Path(settings.storage_dir) / "models"
        cache.mkdir(parents=True, exist_ok=True)
        _model = TextEmbedding(model_name=settings.embed_model, cache_dir=str(cache))
    return _model


def embed_texts(texts: list[str]) -> list[list[float]]:
    return [vector.tolist() for vector in _get_model().embed(texts)]


def embed_query(text: str) -> list[float]:
    return embed_texts([text])[0]
