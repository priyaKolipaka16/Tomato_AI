import hashlib
import math
import os
import re
import threading
import httpx

_MODEL = None
_MODEL_LOCK = threading.Lock()


def embed_text(text: str) -> list[float]:
    backend = os.getenv("TOMATO_EMBEDDING_BACKEND", "local-hash").lower()
    if backend == "gemini" and os.getenv("GEMINI_API_KEY"):
        model = os.getenv("TOMATO_GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:embedContent"
        try:
            response = httpx.post(url, params={"key": os.environ["GEMINI_API_KEY"]},
                                  json={"content": {"parts": [{"text": text}]},
                                        "outputDimensionality": 768}, timeout=20)
            response.raise_for_status()
            return response.json()["embedding"]["values"]
        except (httpx.HTTPError, KeyError, ValueError):
            pass
    if backend == "sentence-transformers":
        global _MODEL
        with _MODEL_LOCK:
            if _MODEL is None:
                from sentence_transformers import SentenceTransformer
                _MODEL = SentenceTransformer(os.getenv(
                    "TOMATO_EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"))
        return _MODEL.encode(text, normalize_embeddings=True).tolist()

    tokens = re.findall(r"[a-z0-9]+", text.lower())
    features = []
    features.extend(tokens)
    padded = f"  {text.lower()}  "
    features.extend(padded[i:i + 3] for i in range(max(0, len(padded) - 2)))
    vector = [0.0] * 384
    for token in features:
        digest = hashlib.blake2b(token.encode(), digest_size=8).digest()
        index = int.from_bytes(digest[:4], "big") % len(vector)
        sign = 1.0 if digest[4] & 1 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return [x / norm for x in vector]


def cosine(a, b):
    if len(a) != len(b) or not a:
        return 0.0
    return sum(x * y for x, y in zip(a, b))
