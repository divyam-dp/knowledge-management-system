from __future__ import annotations


import logging
import os

# Reduce Hugging Face and Transformers logging noise.
os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
os.environ["TRANSFORMERS_VERBOSITY"] = "error"

logging.getLogger("huggingface_hub").setLevel(logging.ERROR)
logging.getLogger("sentence_transformers").setLevel(logging.ERROR)
logging.getLogger("transformers").setLevel(logging.ERROR)
logging.getLogger("httpx").setLevel(logging.WARNING)
# Suppress Hugging Face and model-loading log noise.
os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
os.environ["HF_HUB_VERBOSITY"] = "error"
os.environ["TRANSFORMERS_VERBOSITY"] = "error"

for logger_name in (
    "httpx",
    "httpx2",
    "httpcore",
    "huggingface_hub",
    "huggingface_hub.utils._http",
    "sentence_transformers",
    "transformers",
):
    logging.getLogger(logger_name).setLevel(logging.ERROR)

from functools import lru_cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

MODEL_NAME = "BAAI/bge-small-en-v1.5"
EMBEDDING_DIMENSION = 384

@lru_cache(maxsize=1)
def get_embedding_model() -> SentenceTransformer:
    """Load the embedding model once and reuse it."""
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(MODEL_NAME)

def encode_documents(texts: list[str]) -> list[list[float]]:
    """Generate normalized embeddings for document chunks."""
    if not texts:
        return []

    model = get_embedding_model()

    embeddings = model.encode(
        texts,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )

    return embeddings.tolist()


def encode_query(query: str) -> list[float]:
    """Generate an embedding for a semantic search query."""
    if not query or not query.strip():
        raise ValueError("Search query cannot be empty.")

    model = get_embedding_model()

    query_text = (
        "Represent this sentence for searching relevant passages: "
        + query.strip()
    )

    embedding = model.encode(
        query_text,
        normalize_embeddings=True,
        convert_to_numpy=True,
        show_progress_bar=False,
    )

    return embedding.tolist()
