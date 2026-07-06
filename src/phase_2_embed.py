"""Generate Gemini embeddings for the parsed corpus and persist them."""
import json
import os
import time
from pathlib import Path

import numpy as np
from dotenv import load_dotenv
from google import genai
from google.genai.errors import ClientError

from src.phase_1_parser import Chunk, chunk_to_dict, parse_corpus

REPO_ROOT = Path(__file__).resolve().parent.parent
EMBEDDING_MODEL = "gemini-embedding-001"

# The free tier for gemini-embedding-001 rejects requests with 429 after
# roughly ~28-30 calls in quick succession (discovered during Task 4
# implementation, unrelated to chunk size). This is the only retry logic in
# the codebase — a narrow exception to survive the free-tier burst limit,
# not general-purpose resilience. See spec's Config & Error Handling section.
MAX_429_RETRIES = 5
BASE_BACKOFF_SECONDS = 5


def _embed_with_retry(client, chunk: Chunk) -> list[float]:
    for attempt in range(MAX_429_RETRIES + 1):
        try:
            response = client.models.embed_content(model=EMBEDDING_MODEL, contents=chunk.text)
            return response.embeddings[0].values
        except ClientError as e:
            if getattr(e, "code", None) != 429 or attempt == MAX_429_RETRIES:
                raise RuntimeError(f"Embedding failed for chunk {chunk.id!r}: {e}") from e
            time.sleep(BASE_BACKOFF_SECONDS * (2 ** attempt))
    raise AssertionError("unreachable")


def embed_chunks(chunks: list[Chunk], client) -> np.ndarray:
    vectors = []
    for chunk in chunks:
        vectors.append(_embed_with_retry(client, chunk))
    return np.array(vectors, dtype=np.float32)


def save_vectors(vectors: np.ndarray, data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    np.save(data_dir / "vectors.npy", vectors)


def save_metadata(chunks: list[Chunk], data_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    with open(data_dir / "metadata.jsonl", "w") as f:
        for chunk in chunks:
            f.write(json.dumps(chunk_to_dict(chunk)) + "\n")


def main() -> None:
    load_dotenv()
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is not set.")

    corpus_dir = REPO_ROOT / "corpus"
    chunks = parse_corpus(corpus_dir)
    if not chunks:
        raise RuntimeError(f"No chunks found under {corpus_dir}.")

    client = genai.Client(api_key=api_key)
    vectors = embed_chunks(chunks, client)

    data_dir = REPO_ROOT / "data"
    save_vectors(vectors, data_dir)
    save_metadata(chunks, data_dir)
    print(f"Embedded {len(chunks)} chunks -> {data_dir}/vectors.npy, {data_dir}/metadata.jsonl")


if __name__ == "__main__":
    main()
