"""
Singleton wrapper around SentenceTransformer.
Loaded ONCE at startup — never re-loaded per request.
"""
import logging
import numpy as np
from sentence_transformers import SentenceTransformer
from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

_model: SentenceTransformer | None = None


def load_model() -> SentenceTransformer:
    global _model
    if _model is None:
        logger.info(f"Loading embedding model: {settings.embedding_model}")
        _model = SentenceTransformer(settings.embedding_model)
        logger.info("Embedding model loaded ✓")
    return _model


def encode(text: str) -> list[float]:
    """Encode a single string → list[float] (384 dims for MiniLM)."""
    model = load_model()
    vec: np.ndarray = model.encode(text, normalize_embeddings=True)
    return vec.tolist()


def encode_batch(texts: list[str]) -> list[list[float]]:
    """Batch encode — much faster than calling encode() in a loop."""
    model = load_model()
    vecs: np.ndarray = model.encode(texts, normalize_embeddings=True, batch_size=64)
    return vecs.tolist()


def is_loaded() -> bool:
    return _model is not None
