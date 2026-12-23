import os
import pandas as pd
import chromadb
from dotenv import load_dotenv
from google import genai
from google.genai import types

CHROMA_PATH = "chroma_db"
COLLECTION_NAME = "waste_items"
CSV_PATH = "data/waste_knowledge.csv"
EMBEDDING_MODEL = "gemini-embedding-001"
BATCH_SIZE = 20


def get_gemini_api_key() -> str:
    """Read GEMINI_API_KEY from environment variables or Streamlit secrets."""
    load_dotenv()
    api_key = os.getenv("GEMINI_API_KEY")
    if api_key:
        return api_key

    try:
        import streamlit as st

        api_key = st.secrets.get("GEMINI_API_KEY")
        if api_key:
            return str(api_key)
    except Exception:
        pass

    raise ValueError(
        "GEMINI_API_KEY not found in environment variables or Streamlit secrets."
    )


def get_or_create_waste_collection(
    chroma_path: str = CHROMA_PATH,
    collection_name: str = COLLECTION_NAME,
):
    chroma_client = chromadb.PersistentClient(path=chroma_path)
    try:
        return chroma_client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )
    except Exception:
        # Fallback if an existing collection on disk was created with default L2 space
        return chroma_client.get_or_create_collection(name=collection_name)


def build_knowledge_base(
    csv_path: str = CSV_PATH,
    chroma_path: str = CHROMA_PATH,
    collection_name: str = COLLECTION_NAME,
) -> int:
    """Embed waste knowledge rows and idempotently upsert them into ChromaDB."""
    client = genai.Client(api_key=get_gemini_api_key())
    collection = get_or_create_waste_collection(
        chroma_path=chroma_path,
        collection_name=collection_name,
    )

    df = pd.read_csv(csv_path)

    ids: list[str] = []
    documents: list[str] = []
    metadatas: list[dict[str, str]] = []

    for i, row in df.iterrows():
        document = (
            f"Item: {row['Item']}\n"
            f"Material: {row['Material']}\n"
            f"Recyclable: {row['Recyclable']}\n"
            f"Reuse Ideas: {row['Reuse Ideas']}\n"
            f"Compostable: {row['Compostable']}"
        )
        ids.append(str(i))
        documents.append(document)
        metadatas.append(
            {
                "item": str(row["Item"]),
                "material": str(row["Material"]),
                "recyclable": str(row["Recyclable"]),
                "compostable": str(row["Compostable"]),
            }
        )

    # Upsert first so a failed embedding request leaves the existing collection intact.
    for start in range(0, len(documents), BATCH_SIZE):
        end = start + BATCH_SIZE
        batch_docs = documents[start:end]
        response = client.models.embed_content(
            model=EMBEDDING_MODEL,
            contents=batch_docs,
            config=types.EmbedContentConfig(task_type="RETRIEVAL_DOCUMENT"),
        )
        batch_embeddings = [emb.values for emb in response.embeddings]

        collection.upsert(
            ids=ids[start:end],
            documents=batch_docs,
            metadatas=metadatas[start:end],
            embeddings=batch_embeddings,
        )

    # Remove rows deleted from the source CSV after all current rows were written.
    current_ids = set(ids)
    existing_ids = collection.get(include=[]).get("ids", [])
    obsolete_ids = [record_id for record_id in existing_ids if record_id not in current_ids]
    if obsolete_ids:
        collection.delete(ids=obsolete_ids)

    return len(documents)


if __name__ == "__main__":
    count = build_knowledge_base()
    print(f"Knowledge Base Upserted Successfully ({count} items)!")
