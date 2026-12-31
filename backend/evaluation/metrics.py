"""Deterministic RAG retrieval metrics.

All metrics are pure functions that take retrieved results and ground truth
and return a numeric score between 0 and 1 (unless otherwise noted).
No external dependencies or LLM calls are required.
"""

from dataclasses import dataclass
from typing import Iterable
import math


@dataclass
class MetricResult:
    """Result of a single metric computation."""

    value: float
    details: dict


def recall_at_k(
    retrieved: Iterable[str],
    relevant: Iterable[str],
    k: int,
) -> MetricResult:
    """Recall@K: fraction of relevant items retrieved within top K.

    Args:
        retrieved: Ordered list of retrieved item IDs.
        relevant: Set of relevant item IDs (ground truth).
        k: Number of top results to consider.

    Returns:
        MetricResult with recall value and details.
    """
    relevant_set = set(relevant)
    if not relevant_set:
        return MetricResult(value=0.0, details={"reason": "no relevant items"})

    retrieved_k = list(retrieved)[:k]
    retrieved_set = set(retrieved_k)

    relevant_retrieved = relevant_set & retrieved_set
    value = len(relevant_retrieved) / len(relevant_set)

    return MetricResult(
        value=value,
        details={
            "relevant_count": len(relevant_set),
            "retrieved_relevant_count": len(relevant_retrieved),
            "retrieved_k": list(retrieved_k),
            "k": k,
        },
    )


def precision_at_k(
    retrieved: Iterable[str],
    relevant: Iterable[str],
    k: int,
) -> MetricResult:
    """Precision@K: relevant items in top K divided by K.

    Args:
        retrieved: Ordered list of retrieved item IDs.
        relevant: Set of relevant item IDs (ground truth).
        k: Number of top results to consider.

    Returns:
        MetricResult with precision value and details.
    """
    relevant_set = set(relevant)
    if k <= 0:
        raise ValueError("k must be greater than 0")
    retrieved_k = list(retrieved)[:k]

    if not retrieved_k:
        return MetricResult(
            value=0.0,
            details={
                "reason": "no retrieved items",
                "relevant_retrieved_count": 0,
                "denominator": k,
                "k": k,
            },
        )

    retrieved_set = set(retrieved_k)
    relevant_retrieved = relevant_set & retrieved_set
    value = len(relevant_retrieved) / k

    return MetricResult(
        value=value,
        details={
            "retrieved_k_count": len(retrieved_k),
            "relevant_retrieved_count": len(relevant_retrieved),
            "retrieved_k": list(retrieved_k),
            "denominator": k,
            "k": k,
        },
    )


def mean_reciprocal_rank(
    retrieved: Iterable[str],
    relevant: Iterable[str],
) -> MetricResult:
    """Mean Reciprocal Rank (MRR): reciprocal of rank of first relevant item.

    Args:
        retrieved: Ordered list of retrieved item IDs.
        relevant: Set of relevant item IDs (ground truth).

    Returns:
        MetricResult with MRR value and details.
    """
    relevant_set = set(relevant)
    if not relevant_set:
        return MetricResult(value=0.0, details={"reason": "no relevant items"})

    for rank, item_id in enumerate(retrieved, start=1):
        if item_id in relevant_set:
            value = 1.0 / rank
            return MetricResult(
                value=value,
                details={
                    "first_relevant_rank": rank,
                    "first_relevant_id": item_id,
                },
            )

    return MetricResult(
        value=0.0,
        details={
            "reason": "no relevant item retrieved",
            "retrieved_count": len(list(retrieved)),
        },
    )


def ndcg_at_k(
    retrieved: Iterable[str],
    relevant: Iterable[str],
    k: int,
    relevance_scores: dict[str, float] | None = None,
) -> MetricResult:
    """Normalized Discounted Cumulative Gain at K.

    Uses binary relevance (1 if relevant, 0 if not) by default, or
    graded relevance scores if provided.

    Args:
        retrieved: Ordered list of retrieved item IDs.
        relevant: Set of relevant item IDs (ground truth).
        k: Number of top results to consider.
        relevance_scores: Optional mapping from item ID to relevance score.

    Returns:
        MetricResult with NDCG value and details.
    """
    relevant_set = set(relevant)
    if not relevant_set:
        return MetricResult(value=0.0, details={"reason": "no relevant items"})

    retrieved_k = list(retrieved)[:k]

    def dcg(items: list[str]) -> float:
        total = 0.0
        for i, item_id in enumerate(items, start=1):
            if item_id in relevant_set:
                if relevance_scores and item_id in relevance_scores:
                    rel = relevance_scores[item_id]
                else:
                    rel = 1.0
            else:
                rel = 0.0
            total += rel / math.log2(i + 1)
        return total

    # Ideal DCG: sort all relevant items by relevance score descending
    if relevance_scores:
        ideal_items = sorted(
            relevant_set, key=lambda x: relevance_scores.get(x, 0.0), reverse=True
        )
    else:
        ideal_items = list(relevant_set)

    ideal_dcg = dcg(ideal_items[:k])
    actual_dcg = dcg(retrieved_k)

    if ideal_dcg == 0:
        value = 0.0
    else:
        value = actual_dcg / ideal_dcg

    return MetricResult(
        value=value,
        details={
            "actual_dcg": actual_dcg,
            "ideal_dcg": ideal_dcg,
            "k": k,
        },
    )


def context_precision(
    retrieved: Iterable[str],
    relevant: Iterable[str],
) -> MetricResult:
    """Context Precision: proportion of retrieved chunks that are relevant.

    This measures how many of the retrieved chunks actually contain relevant
    information, penalizing retrieval of irrelevant chunks.

    Args:
        retrieved: Ordered list of retrieved chunk IDs.
        relevant: Set of relevant chunk IDs (ground truth).

    Returns:
        MetricResult with context precision value and details.
    """
    retrieved_list = list(retrieved)
    relevant_set = set(relevant)

    if not retrieved_list:
        return MetricResult(value=0.0, details={"reason": "no retrieved items"})

    relevant_retrieved = sum(1 for item in retrieved_list if item in relevant_set)
    value = relevant_retrieved / len(retrieved_list)

    return MetricResult(
        value=value,
        details={
            "retrieved_count": len(retrieved_list),
            "relevant_retrieved_count": relevant_retrieved,
        },
    )


def context_recall(
    retrieved: Iterable[str],
    relevant: Iterable[str],
) -> MetricResult:
    """Context Recall: proportion of relevant chunks that were retrieved.

    Args:
        retrieved: Ordered list of retrieved chunk IDs.
        relevant: Set of relevant chunk IDs (ground truth).

    Returns:
        MetricResult with context recall value and details.
    """
    relevant_set = set(relevant)
    if not relevant_set:
        return MetricResult(value=0.0, details={"reason": "no relevant items"})

    retrieved_set = set(retrieved)
    relevant_retrieved = relevant_set & retrieved_set
    value = len(relevant_retrieved) / len(relevant_set)

    return MetricResult(
        value=value,
        details={
            "relevant_count": len(relevant_set),
            "retrieved_relevant_count": len(relevant_retrieved),
            "missing_relevant_ids": list(relevant_set - retrieved_set),
        },
    )


def f1_at_k(
    retrieved: Iterable[str],
    relevant: Iterable[str],
    k: int,
) -> MetricResult:
    """F1@K: harmonic mean of precision and recall at K.

    Args:
        retrieved: Ordered list of retrieved item IDs.
        relevant: Set of relevant item IDs (ground truth).
        k: Number of top results to consider.

    Returns:
        MetricResult with F1 value and details.
    """
    precision_result = precision_at_k(retrieved, relevant, k)
    recall_result = recall_at_k(retrieved, relevant, k)

    p = precision_result.value
    r = recall_result.value

    if p + r == 0:
        value = 0.0
    else:
        value = 2 * p * r / (p + r)

    return MetricResult(
        value=value,
        details={
            "precision": p,
            "recall": r,
            "k": k,
        },
    )
