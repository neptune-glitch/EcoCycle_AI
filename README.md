# EcoCycle AI

EcoCycle AI analyzes a photo of a waste item and gives recycling, reuse, and composting guidance based on a local ChromaDB collection built from `data/waste_knowledge.csv`.

## What it does

- Accepts JPG, JPEG, and PNG uploads and an optional condition note.
- Uses Gemini 2.5 Flash through a Google ADK sequence: image identification, knowledge retrieval, then recommendation generation.
- Includes material in the identified item when it can be determined from the photo or explicitly from the user's note; asks for clarification when it cannot.
- Extracts visible image text and screens it, user notes, tool inputs, and tool responses for prompt injection and credential requests.
- Saves the identified item, retrieved knowledge, final recommendation, and security status in ADK session state for Streamlit to display.
- Returns a fixed fallback when retrieval finds no close knowledge match.
- Uses a DeBERTa prompt-injection classifier when its model is available, with local text rules retained when PyTorch, Transformers, or the model is unavailable.

## Requirements

- Python 3.11 or 3.12 is recommended.
- A Gemini API key with access to Gemini 2.5 Flash and Gemini Embeddings.
- Dependencies listed in `requirements.txt`.

## Setup

From the project root, create and activate a virtual environment, then install the dependencies:

```powershell
py -3.12 -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Create a `.env` file in the project root:

```text
GEMINI_API_KEY=your_gemini_api_key
```

The app also accepts `GEMINI_API_KEY` or `GOOGLE_API_KEY` from Streamlit secrets. Keep API keys private; `.env` is ignored by Git.

## Build or refresh the knowledge base

Run this command after adding, changing, or removing rows in `data/waste_knowledge.csv`:

```powershell
python build_db.py
```

The script embeds the CSV rows with Gemini Embeddings, upserts current rows, and removes collection rows that no longer exist in the CSV. It stores the collection under `chroma_db/`.

## Run the app

```powershell
python -m streamlit run streamlit_app.py
```

Open the local URL printed by Streamlit, upload a photo, and optionally enter a condition note such as remaining liquid or food residue.

## Sample images

The `images/` folder contains these sample uploads:

| Image | Example |
| --- | --- |
| `images/bottle.jpg` | Bottle |
| `images/banana.jpg` | Banana |
| `images/plastic.png` | Plastic item |

## Retrieval behavior

Retrieval embeds the detected item and compares it with the local ChromaDB collection. It returns only the single closest CSV entry, or `NO_MATCH` if that result is beyond the configured distance cutoff. Recommendations copy fields from that one entry and do not add tips or ideas absent from it. A fresh collection created by `build_db.py` uses cosine distance and a cutoff of `0.335`. For an existing collection, retrieval uses its `hnsw:space` metadata; collections without that metadata use ChromaDB's default L2 metric and the L2 cutoff of `0.67`.

### Current retrieval results

`python eval/evaluate.py --rag-only` evaluated 12 known and 8 unknown text queries with the cosine cutoff of `0.335`: Recall@1 was 100%, MRR@3 was 1.0000, and unknown rejection was 100%. These are the same text queries used to choose the cutoff, so this is not a held-out test and does not measure image-identification accuracy.

## Evaluation

The evaluation script checks retrieval and security cases. Run all cases, or select one group:

```powershell
python eval/evaluate.py
python eval/evaluate.py --rag-only
python eval/evaluate.py --security-only
```

RAG evaluation calls Gemini Embeddings and prints the top three distances for each known and unknown query. Security evaluation uses the local rules and the DeBERTa classifier when its model is available.

## Troubleshooting

- **Missing API key:** set `GEMINI_API_KEY` in `.env` or Streamlit secrets.
- **Missing knowledge collection:** run `python build_db.py` from the project root.
- **Gemini `503 UNAVAILABLE` / high demand:** this indicates temporary model overload; retry later. A `429 RESOURCE_EXHAUSTED` response indicates a quota or rate limit issue.
- **Proxy connection to `127.0.0.1:9` refused:** the app is using a proxy endpoint that is not accepting connections. Check `HTTP_PROXY`, `HTTPS_PROXY`, and `ALL_PROXY`; correct them or unset them if the machine does not use a proxy, then restart Streamlit.
- **Prompt-injection classifier unavailable:** install PyTorch and Transformers and allow the DeBERTa model to download. The app can still start with local rule checks when the classifier is unavailable.
