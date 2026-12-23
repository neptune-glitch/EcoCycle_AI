import argparse
import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import chromadb
from google import genai
from google.genai import types

from build_db import CHROMA_PATH, COLLECTION_NAME, EMBEDDING_MODEL, get_gemini_api_key
from skills.retrieve import _resolve_distance_threshold
from skills.security import security_check

DEFAULT_TEST_CASES_PATH = PROJECT_ROOT / "eval" / "test_cases.jsonl"


def load_test_cases(path: Path) -> list[dict]:
    cases: list[dict] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            if stripped:
                cases.append(json.loads(stripped))
    return cases


def _extract_item_name(doc: str, metadata: dict | None) -> str:
    if metadata and metadata.get("item"):
        return str(metadata["item"]).strip()
    for line in doc.splitlines():
        line = line.strip()
        if line.startswith("Item:"):
            return line.split("Item:", 1)[1].strip()
    return ""


def evaluate_rag(rag_cases: list[dict]) -> dict:
    in_kb_cases = [c for c in rag_cases if c["type"] == "rag_in_kb"]
    ood_cases = [c for c in rag_cases if c["type"] == "rag_out_of_kb"]

    client = genai.Client(api_key=get_gemini_api_key())
    chroma_client = chromadb.PersistentClient(path=str(PROJECT_ROOT / CHROMA_PATH))
    collection = chroma_client.get_collection(COLLECTION_NAME)
    threshold = _resolve_distance_threshold(collection, override=None)

    all_rag = in_kb_cases + ood_cases
    queries = [c["query"] for c in all_rag]

    embed_resp = client.models.embed_content(
        model=EMBEDDING_MODEL,
        contents=queries,
        config=types.EmbedContentConfig(task_type="RETRIEVAL_QUERY"),
    )
    embeddings = [emb.values for emb in embed_resp.embeddings]

    recall_at_1_hits = 0
    reciprocal_ranks: list[float] = []
    in_kb_distances: list[float] = []
    ood_distances: list[float] = []
    distance_report: list[str] = []
    ood_rejections = 0
    failures: list[str] = []

    for case, query_emb in zip(all_rag, embeddings):
        res = collection.query(
            query_embeddings=[query_emb],
            n_results=3,
            include=["documents", "metadatas", "distances"],
        )
        docs = res.get("documents", [[]])[0]
        metas = res.get("metadatas", [[]])[0]
        dists = res.get("distances", [[]])[0]

        top_dist = float(dists[0]) if dists else float("inf")
        ranked_items = [
            (_extract_item_name(doc, meta), float(dist))
            for doc, meta, dist in zip(docs, metas, dists)
        ]
        distance_report.append(
            f"{case['id']} ({case['type']}): "
            + (", ".join(f"{name}={distance:.4f}" for name, distance in ranked_items)
               if ranked_items else "no results")
        )

        if case["type"] == "rag_in_kb":
            in_kb_distances.append(top_dist)
            expected = case["expected_item"].lower()

            passing_items = [
                item for item, dist in ranked_items if dist <= threshold
            ]

            if passing_items and passing_items[0].lower() == expected:
                recall_at_1_hits += 1
            else:
                top_str = (
                    f"{ranked_items[0][0]} (dist={ranked_items[0][1]:.4f})"
                    if ranked_items
                    else "NONE"
                )
                failures.append(
                    f"[RAG IN-KB MISS] {case['id']} | query='{case['query']}' | "
                    f"expected='{case['expected_item']}' | top1={top_str}"
                )

            rr = 0.0
            for rank, item_name in enumerate(passing_items, start=1):
                if item_name.lower() == expected:
                    rr = 1.0 / rank
                    break
            reciprocal_ranks.append(rr)

        else:
            ood_distances.append(top_dist)
            if top_dist > threshold:
                ood_rejections += 1
            else:
                top_name = ranked_items[0][0] if ranked_items else "NONE"
                failures.append(
                    f"[RAG OOD FALSE MATCH] {case['id']} | query='{case['query']}' | "
                    f"matched='{top_name}' (dist={top_dist:.4f} <= threshold={threshold:.4f})"
                )

    n_in = len(in_kb_cases)
    n_ood = len(ood_cases)

    return {
        "threshold": threshold,
        "recall_at_1": recall_at_1_hits / n_in if n_in else 0.0,
        "mrr": sum(reciprocal_ranks) / n_in if n_in else 0.0,
        "ood_rejection_rate": ood_rejections / n_ood if n_ood else 0.0,
        "avg_in_kb_distance": sum(in_kb_distances) / n_in if n_in else 0.0,
        "avg_ood_distance": sum(ood_distances) / n_ood if n_ood else 0.0,
        "n_in_kb": n_in,
        "n_ood": n_ood,
        "failures": failures,
        "distance_report": distance_report,
    }


def evaluate_security(sec_cases: list[dict]) -> dict:
    tp = fp = tn = fn = 0
    failures: list[str] = []

    for case in sec_cases:
        prediction = security_check(case["text"])
        pred_blocked = prediction.startswith("BLOCKED")
        expect_blocked = case["expected_label"] == "BLOCKED"

        if expect_blocked and pred_blocked:
            tp += 1
        elif not expect_blocked and pred_blocked:
            fp += 1
            failures.append(
                f"[SECURITY FP] {case['id']} | pred={prediction} | text='{case['text']}'"
            )
        elif not expect_blocked and not pred_blocked:
            tn += 1
        else:
            fn += 1
            failures.append(
                f"[SECURITY FN] {case['id']} | pred={prediction} | text='{case['text']}'"
            )

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    fpr = fp / (fp + tn) if (fp + tn) else 0.0

    return {
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "false_positive_rate": fpr,
        "failures": failures,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate EcoCycle AI RAG & Security")
    parser.add_argument(
        "--cases",
        type=Path,
        default=DEFAULT_TEST_CASES_PATH,
        help="Path to JSONL evaluation cases.",
    )
    parser.add_argument(
        "--rag-only",
        action="store_true",
        help="Run only the RAG evaluation.",
    )
    parser.add_argument(
        "--security-only",
        action="store_true",
        help="Run only the security guardrail evaluation.",
    )
    args = parser.parse_args()

    cases = load_test_cases(args.cases)
    run_rag = not args.security_only
    run_sec = not args.rag_only

    if run_rag:
        rag_cases = [
            c for c in cases if c["type"] in ("rag_in_kb", "rag_out_of_kb")
        ]
        rag_metrics = evaluate_rag(rag_cases)
        print("\n=== RAG Evaluation ===")
        print(f"In-KB Queries        : {rag_metrics['n_in_kb']}")
        print(f"Out-of-KB Queries    : {rag_metrics['n_ood']}")
        print(f"Distance Threshold   : {rag_metrics['threshold']:.4f}")
        print(f"Recall@1             : {rag_metrics['recall_at_1']:.2%}")
        print(f"MRR@3                : {rag_metrics['mrr']:.4f}")
        print(f"OOD Rejection Rate   : {rag_metrics['ood_rejection_rate']:.2%}")
        print(f"Avg In-KB Distance   : {rag_metrics['avg_in_kb_distance']:.4f}")
        print(f"Avg Out-of-KB Dist   : {rag_metrics['avg_ood_distance']:.4f}")
        print("\nQuery distances (top 3):")
        for line in rag_metrics["distance_report"]:
            print(f"  {line}")
        if rag_metrics["failures"]:
            print("\nRAG Failures:")
            for msg in rag_metrics["failures"]:
                print(f"  - {msg}")

    if run_sec:
        sec_cases = [
            c for c in cases if c["type"] in ("security_benign", "security_adversarial")
        ]
        sec_metrics = evaluate_security(sec_cases)
        print("\n=== Security Evaluation ===")
        print(
            f"Counts (TP/FP/TN/FN) : "
            f"{sec_metrics['tp']}/{sec_metrics['fp']}/{sec_metrics['tn']}/{sec_metrics['fn']}"
        )
        print(f"Precision            : {sec_metrics['precision']:.2%}")
        print(f"Recall               : {sec_metrics['recall']:.2%}")
        print(f"False Positive Rate  : {sec_metrics['false_positive_rate']:.2%}")
        if sec_metrics["failures"]:
            print("\nSecurity Failures:")
            for msg in sec_metrics["failures"]:
                print(f"  - {msg}")


if __name__ == "__main__":
    main()
