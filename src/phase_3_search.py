"""Cosine similarity search over stored embeddings."""
import json
import os
import sys
from pathlib import Path

import numpy as np
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
EMBEDDING_MODEL = "gemini-embedding-001"


def cosine_similarity(query_vec: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    query_norm = query_vec / np.linalg.norm(query_vec)
    matrix_norms = matrix / np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix_norms @ query_norm


def top_k(query_vec: np.ndarray, matrix: np.ndarray, metadata: list[dict], k: int = 5) -> list[dict]:
    sims = cosine_similarity(query_vec, matrix)
    ranked = np.argsort(-sims)[:k]
    return [metadata[i] for i in ranked]


def load_vectors(data_dir: Path) -> np.ndarray:
    path = data_dir / "vectors.npy"
    if not path.exists():
        raise RuntimeError(f"{path} not found — run phase_2_embed.py first.")
    return np.load(path)


def load_metadata(data_dir: Path) -> list[dict]:
    path = data_dir / "metadata.jsonl"
    if not path.exists():
        raise RuntimeError(f"{path} not found — run phase_2_embed.py first.")
    with open(path) as f:
        return [json.loads(line) for line in f]


def search(query: str, client, data_dir: Path, k: int = 5) -> list[dict]:
    matrix = load_vectors(data_dir)
    metadata = load_metadata(data_dir)
    response = client.models.embed_content(model=EMBEDDING_MODEL, contents=query)
    query_vec = np.array(response.embeddings[0].values, dtype=np.float32)
    return top_k(query_vec, matrix, metadata, k)


def main() -> None:
    load_dotenv()
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set.")
    if len(sys.argv) < 2:
        raise RuntimeError('Usage: python -m src.phase_3_search "<query>"')

    from google import genai

    client = genai.Client(api_key=api_key)
    data_dir = REPO_ROOT / "data"
    results = search(sys.argv[1], client, data_dir)
    for r in results:
        print(f"[{r['id']}]\n{r['text']}\n")


if __name__ == "__main__":
    main()
