import numpy as np

from src.phase_3_search import cosine_similarity, top_k


def test_cosine_similarity_identical_vector_scores_highest():
    query = np.array([1.0, 0.0, 0.0], dtype=np.float32)
    matrix = np.array([
        [1.0, 0.0, 0.0],
        [0.0, 1.0, 0.0],
    ], dtype=np.float32)

    sims = cosine_similarity(query, matrix)

    assert sims[0] > sims[1]
    assert abs(sims[0] - 1.0) < 1e-6


def test_cosine_similarity_orthogonal_vectors_score_zero():
    query = np.array([1.0, 0.0], dtype=np.float32)
    matrix = np.array([[0.0, 1.0]], dtype=np.float32)

    sims = cosine_similarity(query, matrix)

    assert abs(sims[0]) < 1e-6


def test_top_k_ranks_most_similar_first():
    query = np.array([1.0, 0.0], dtype=np.float32)
    matrix = np.array([
        [0.0, 1.0],
        [0.99, 0.14],
        [-1.0, 0.0],
    ], dtype=np.float32)
    metadata = [
        {"id": "orthogonal"},
        {"id": "near-match"},
        {"id": "opposite"},
    ]

    results = top_k(query, matrix, metadata, k=2)

    assert results[0]["id"] == "near-match"
    assert results[1]["id"] == "orthogonal"
