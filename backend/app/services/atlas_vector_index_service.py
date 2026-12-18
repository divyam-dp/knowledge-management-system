
import os
import time
import logging

import requests
from dotenv import load_dotenv
from requests.auth import HTTPDigestAuth


load_dotenv()

logger = logging.getLogger(__name__)

ATLAS_API_BASE = "https://cloud.mongodb.com/api/atlas/v2"

INDEX_NAME = "document_chunks_vector_index"
COLLECTION_NAME = "document_chunks"
EMBEDDING_DIMENSION = 384
SIMILARITY = "cosine"

POLL_INTERVAL_SECONDS = 10
MAX_WAIT_SECONDS = 600


def _get_config() -> dict:
    """Load and validate Atlas configuration."""

    required = {
        "ATLAS_PUBLIC_KEY": os.getenv("ATLAS_PUBLIC_KEY"),
        "ATLAS_PRIVATE_KEY": os.getenv("ATLAS_PRIVATE_KEY"),
        "ATLAS_PROJECT_ID": os.getenv("ATLAS_PROJECT_ID"),
        "ATLAS_CLUSTER_NAME": os.getenv("ATLAS_CLUSTER_NAME"),
        "MONGODB_DATABASE": os.getenv("MONGODB_DATABASE"),
    }

    missing = [
        key for key, value in required.items()
        if not value
    ]

    if missing:
        raise RuntimeError(
            f"Missing environment variables: {', '.join(missing)}"
        )

    return required


def _get_session(config: dict) -> requests.Session:
    """Create an authenticated Atlas API session."""

    session = requests.Session()

    session.auth = HTTPDigestAuth(
        config["ATLAS_PUBLIC_KEY"],
        config["ATLAS_PRIVATE_KEY"],
    )

    session.headers.update({
        "Accept": "application/vnd.atlas.2026-12-09+json",
        "Content-Type": "application/json",
    })

    return session


def _get_indexes_url(config: dict) -> str:
    """Return the Atlas Search index endpoint."""

    return (
        f"{ATLAS_API_BASE}/groups/{config['ATLAS_PROJECT_ID']}"
        f"/clusters/{config['ATLAS_CLUSTER_NAME']}"
        f"/search/indexes/{config['MONGODB_DATABASE']}"
        f"/{COLLECTION_NAME}"
    )


def _get_create_url(config: dict) -> str:
    return (
        f"{ATLAS_API_BASE}/groups/{config['ATLAS_PROJECT_ID']}"
        f"/clusters/{config['ATLAS_CLUSTER_NAME']}"
        "/search/indexes"
    )


def _get_index_definition() -> dict:
    """Return the vector index definition."""

    return {
        "fields": [
            {
                "type": "vector",
                "path": "embedding",
                "numDimensions": EMBEDDING_DIMENSION,
                "similarity": SIMILARITY,
            },
            {
                "type": "filter",
                "path": "organization_id",
            },
        ]
    }


def _find_existing_index(
    session: requests.Session,
    config: dict,
) -> dict | None:
    """Find the configured vector index."""

    response = session.get(
        _get_indexes_url(config),
        timeout=30,
    )

    response.raise_for_status()

    indexes = response.json()

    if not isinstance(indexes, list):
        raise RuntimeError(
            f"Unexpected Atlas index response: {indexes}"
        )

    for index in indexes:
        if index.get("name") == INDEX_NAME:
            return index

    return None


def _validate_index_definition(index: dict) -> None:
    """Ensure the existing index matches our expected configuration."""

    if index.get("type") != "vectorSearch":
        raise RuntimeError(
            f"{INDEX_NAME} exists but is not a vectorSearch index."
        )

    definition = (
        index.get("latestDefinition")
        or index.get("definition")
        or {}
    )

    fields = definition.get("fields", [])

    vector_field = next(
        (
            field for field in fields
            if field.get("path") == "embedding"
            and field.get("type") == "vector"
        ),
        None,
    )

    if not vector_field:
        raise RuntimeError(
            f"{INDEX_NAME} does not index the embedding field."
        )

    if vector_field.get("numDimensions") != EMBEDDING_DIMENSION:
        raise RuntimeError("Vector index dimension mismatch.")

    if vector_field.get("similarity") != SIMILARITY:
        raise RuntimeError("Vector index similarity mismatch.")

    organization_filter = next(
        (
            field for field in fields
            if field.get("path") == "organization_id"
            and field.get("type") == "filter"
        ),
        None,
    )

    if not organization_filter:
        raise RuntimeError(
            f"{INDEX_NAME} does not index organization_id "
            "as a filter field."
        )

def create_vector_search_index() -> dict:
    """Create the Atlas vector index if it does not already exist."""

    config = _get_config()
    session = _get_session(config)

    existing = _find_existing_index(session, config)

    if existing:
        logger.info("Vector index already exists: %s", INDEX_NAME)
        _validate_index_definition(existing)
        return existing

    payload = {
        "collectionName": COLLECTION_NAME,
        "database": config["MONGODB_DATABASE"],
        "name": INDEX_NAME,
        "type": "vectorSearch",
        "definition": _get_index_definition(),
    }

    response = session.post(
        _get_create_url(config),
        json=payload,
        timeout=30,
    )

    response.raise_for_status()

    result = response.json()

    logger.info(
        "Vector index creation requested: %s",
        INDEX_NAME,
    )

    return result


def wait_for_vector_index() -> dict:
    """Wait until Atlas reports the vector index as READY."""

    config = _get_config()
    session = _get_session(config)

    start_time = time.monotonic()

    while time.monotonic() - start_time < MAX_WAIT_SECONDS:

        index = _find_existing_index(session, config)

        if not index:
            logger.info("Waiting for index to appear...")
            time.sleep(POLL_INTERVAL_SECONDS)
            continue

        status = index.get("status")

        logger.info("Vector index status: %s", status)

        if status == "READY":
            _validate_index_definition(index)
            return index

        if status == "FAILED":
            raise RuntimeError(
                f"Atlas failed to build index: {index}"
            )

        time.sleep(POLL_INTERVAL_SECONDS)

    raise TimeoutError(
        f"Vector index did not become READY within "
        f"{MAX_WAIT_SECONDS} seconds."
    )


def ensure_vector_search_index() -> dict:
    """Create, wait for, and verify the vector index."""

    logger.info("Checking Atlas vector search index...")

    create_vector_search_index()

    index = wait_for_vector_index()

    logger.info(
        "VECTOR INDEX READY | NAME: %s | DIMENSIONS: %s | "
        "SIMILARITY: %s",
        INDEX_NAME,
        EMBEDDING_DIMENSION,
        SIMILARITY,
    )

    return index


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    try:
        result = ensure_vector_search_index()

        print("\nVECTOR INDEX VERIFIED")
        print(f"Name: {result.get('name')}")
        print(f"Type: {result.get('type')}")
        print(f"Status: {result.get('status')}")

    except Exception as exc:
        logger.exception("Vector index setup failed: %s", exc)
        raise
