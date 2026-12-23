import chromadb
from google import genai
from google.genai import types

from build_db import CHROMA_PATH, COLLECTION_NAME, EMBEDDING_MODEL, get_gemini_api_key

DEFAULT_COSINE_DISTANCE_THRESHOLD = 0.38
# Calibration on eval/test_cases.jsonl: max in-KB top-1 distance was 0.6146,
# and min out-of-KB top-1 distance was 0.7241. The midpoint rounds to 0.67.
DEFAULT_L2_DISTANCE_THRESHOLD = 0.67


def _get_collection():
    chroma_client = chromadb.PersistentClient(path=CHROMA_PATH)
    try:
        return chroma_client.get_collection(COLLECTION_NAME)
    except Exception as exc:
        raise RuntimeError(
            f"ChromaDB collection '{COLLECTION_NAME}' not found at '{CHROMA_PATH}'. "
            "Run `python build_db.py` first."
        ) from exc


def _resolve_distance_threshold(collection, override: float | None) -> float:
    if override is not None:
        return override

    space = "l2"
    if getattr(collection, "metadata", None):
        space = collection.metadata.get("hnsw:space", "l2")

    if space == "cosine":
        return DEFAULT_COSINE_DISTANCE_THRESHOLD
    return DEFAULT_L2_DISTANCE_THRESHOLD


def retrieve(item: str, distance_threshold: float | None = None) -> str:
    """
    Retrieve recycling knowledge for a waste item.
    Returns "NO_MATCH" when no vector match passes the distance threshold.
    """
    if not item or not item.strip():
        return "NO_MATCH"

    client = genai.Client(api_key=get_gemini_api_key())
    collection = _get_collection()
    threshold = _resolve_distance_threshold(collection, distance_threshold)

    response = client.models.embed_content(
        model=EMBEDDING_MODEL,
        contents=item.strip(),
        config=types.EmbedContentConfig(task_type="RETRIEVAL_QUERY"),
    )
    query_embedding = response.embeddings[0].values

    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=1,
        include=["documents", "distances"],
    )

    docs = results.get("documents", [[]])[0]
    distances = results.get("distances", [[]])[0]

    if not docs or not distances:
        return "NO_MATCH"

    if distances[0] > threshold:
        return "NO_MATCH"

    return docs[0]
