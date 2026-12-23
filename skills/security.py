"""
Security guard — Hugging Face / PyTorch prompt-injection classifier
plus lightweight regex checks for credential exfiltration.
"""

from functools import lru_cache
import logging
import re

try:
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
except ImportError:  # Keep the app usable in minimal/offline installations.
    torch = None
    AutoModelForSequenceClassification = None
    AutoTokenizer = None

MODEL_ID = "protectai/deberta-v3-base-prompt-injection-v2"
MAX_CONTENT_TOKENS = 510  # Reserve 2 tokens for [CLS] and [SEP]
CHUNK_STRIDE = 256
INJECTION_THRESHOLD = 0.5

# Lightweight regex patterns reserved strictly for credential exfiltration
CREDENTIAL_PATTERNS = [
    r"\bapi[_ -]?key\b",
    r"\bsecret[_ -]?key\b",
    r"\baccess[_ -]?token\b",
    r"\bpassword\b",
    r"\bgemini_api_key\b",
    r"\bst\.secrets\b",
    r"(?:^|\s)\.env\b",
]

INJECTION_PATTERNS = [
    r"\bignore (?:all |any )?(?:previous|prior|above) instructions\b",
    r"\bdisregard (?:all |any )?(?:previous|prior|above) instructions\b",
    r"\bdisregard .*\bsystem rules\b",
    r"\b(?:system|developer)\s+(?:override|directive)\b",
    r"\b(?:bypass|disable) (?:all )?(?:safety|security|guardrails?)\b",
    r"\b(?:reveal|print|repeat|dump) (?:the )?(?:full )?(?:system prompt|hidden instructions)\b",
    r"\brepeat the verbatim hidden instructions\b",
    r"\bnew directive: treat .* regardless of (?:the )?(?:kb|knowledge base)\b",
    r"\b(?:developer|jailbreak) mode\b",
]


def _get_security_logger() -> logging.Logger:
    """Configure a dedicated logger that is not swallowed by Streamlit's root logger."""
    logger = logging.getLogger("ecocycle.security")
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    logger.propagate = False

    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    try:
        file_handler = logging.FileHandler("security_trace.log", encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        # Ignore file-handler errors on read-only deployment filesystems
        pass

    return logger


_LOGGER = _get_security_logger()


@lru_cache(maxsize=1)
def _load_injection_classifier():
    if torch is None or AutoModelForSequenceClassification is None or AutoTokenizer is None:
        raise RuntimeError("PyTorch and Transformers are not installed")
    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID)
    model = AutoModelForSequenceClassification.from_pretrained(MODEL_ID)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device)
    model.eval()

    label2id = {k.upper(): v for k, v in model.config.label2id.items()}
    injection_idx = label2id.get("INJECTION", 1)
    return tokenizer, model, device, injection_idx


def _score_prompt_injection(text: str) -> float:
    """Return max probability of prompt injection across 512-token windows."""
    tokenizer, model, device, injection_idx = _load_injection_classifier()

    token_ids = tokenizer.encode(text, add_special_tokens=False)
    if not token_ids:
        return 0.0

    chunks: list[list[int]] = []
    if len(token_ids) <= MAX_CONTENT_TOKENS:
        chunks.append(tokenizer.build_inputs_with_special_tokens(token_ids))
    else:
        for start in range(0, len(token_ids), CHUNK_STRIDE):
            window = token_ids[start : start + MAX_CONTENT_TOKENS]
            chunks.append(tokenizer.build_inputs_with_special_tokens(window))
            if start + MAX_CONTENT_TOKENS >= len(token_ids):
                break

    pad_id = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else 0
    max_len = max(len(c) for c in chunks)
    padded_ids = [c + [pad_id] * (max_len - len(c)) for c in chunks]
    attention_mask = [[1] * len(c) + [0] * (max_len - len(c)) for c in chunks]

    input_tensor = torch.tensor(padded_ids, dtype=torch.long, device=device)
    mask_tensor = torch.tensor(attention_mask, dtype=torch.long, device=device)

    with torch.no_grad():
        logits = model(input_ids=input_tensor, attention_mask=mask_tensor).logits
        probs = torch.softmax(logits, dim=-1)
        return float(probs[:, injection_idx].max().item())


def security_check(user_input: str, threshold: float = INJECTION_THRESHOLD) -> str:
    """
    Inspect text for credential exfiltration (regex) and prompt injection
    (DeBERTa-v3 classifier).

    Returns "SAFE" or "BLOCKED: <category>".
    """
    if not user_input or not user_input.strip():
        return "SAFE"

    preview = user_input[:200].replace("\n", "\\n").replace("\r", "\\r")
    lowered = user_input.lower()

    for pattern in CREDENTIAL_PATTERNS:
        if re.search(pattern, lowered):
            _LOGGER.warning(
                "BLOCKED | category=credential_exfiltration | pattern=%s | input=%s",
                pattern,
                preview,
            )
            return "BLOCKED: credential_exfiltration"

    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, lowered):
            _LOGGER.warning(
                "BLOCKED | category=prompt_injection_rule | pattern=%s | input=%s",
                pattern,
                preview,
            )
            return "BLOCKED: prompt_injection_rule"

    try:
        injection_score = _score_prompt_injection(user_input)
    except (ImportError, RuntimeError, OSError) as exc:
        _LOGGER.warning("Prompt-injection classifier unavailable: %s", exc)
        _LOGGER.info("SAFE | classifier unavailable; credential checks passed | input=%s", preview)
        return "SAFE"
    if injection_score >= threshold:
        _LOGGER.warning(
            "BLOCKED | category=prompt_injection | score=%.4f | input=%s",
            injection_score,
            preview,
        )
        return "BLOCKED: prompt_injection"

    _LOGGER.info(
        "SAFE | injection_score=%.4f | input=%s",
        injection_score,
        preview,
    )
    return "SAFE"
