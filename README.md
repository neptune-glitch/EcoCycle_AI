# ♻️ EcoCycle AI

EcoCycle AI identifies an item from a photo and offers practical recycling, reuse, and composting guidance based on a curated knowledge base.

## Features

- Waste item identification with Gemini 2.5 Flash.
- Recycling guidance retrieved from a local ChromaDB knowledge base.
- Recommendations generated through a Google ADK agent pipeline.
- Optional prompt-injection classification with DeBERTa, plus credential pattern checks. If PyTorch or the classifier model is unavailable, the app still starts but prompt-injection classification is disabled.

## Requirements

- Python 3.11 or 3.12 recommended.
- Gemini API key with access to Gemini and Gemini Embeddings.
- Packages in `requirements.txt`.

## Setup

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

Keep `.env` private. It is excluded by `.gitignore`.

## Build the knowledge base

Run from the project root after setting the API key:

```powershell
python build_db.py
```

This reads `data/waste_knowledge.csv` and creates or updates the local ChromaDB collection.

## Run the app

```powershell
python -m streamlit run streamlit_app.py
```

Open the local URL Streamlit prints, upload a JPG, JPEG, or PNG, and optionally describe the item's condition.

## Try the sample images

Use these images from the `images/` folder to try a few different items:

| Sample | Image |
| --- | --- |
| Banana (organic waste) | ![Banana sample](images/banana.jpg) |
| Plastic bottle | ![Bottle sample](images/bottle.jpg) |
| Plastic item | ![Plastic sample](images/plastic.png) |

Upload an image in the app and compare the recommendation for each item. The results depend on the knowledge base and local recycling rules.

## How it works

1. Security checks screen the user note and agent inputs.
2. Gemini identifies the main item in the image.
3. ChromaDB retrieves matching recycling information. Items without a close match receive a safe fallback response.
4. The reasoning agent prepares guidance grounded in the retrieved information.

## Troubleshooting

- **Missing API key:** set `GEMINI_API_KEY` in `.env` or Streamlit secrets.
- **Knowledge base missing:** run `python build_db.py` from the project root.
- **PyTorch unavailable:** use Python 3.11 or 3.12 and install a compatible PyTorch package. The app can start without it, but prompt-injection classification is disabled.
- **Gemini errors:** check API key access, network connectivity, and quota.


## Try it on 
https://eccmsxsjdw8any4nekytyi.streamlit.app/