"""Tests for evaluation metric calculations.

Tests Recall@K, Precision@K, MRR, NDCG@K, Context Precision,
Context Recall, and F1@K with deterministic inputs and expected outputs.
"""

import pytest

from evaluation.metrics import (
    recall_at_k,
    precision_at_k,
    mean_reciprocal_rank,
    ndcg_at_k,
    context_precision,
    context_recall,
    f1_at_k,
    MetricResult,
)


class TestRecallAtK:
    def test_perfect_recall(self):
        result = recall_at_k(["a", "b", "c"], ["a", "b"], 3)
        assert result.value == 1.0

    def test_partial_recall(self):
        result = recall_at_k(["a", "x", "c"], ["a", "b", "c"], 3)
        assert result.value == 2 / 3

    def test_zero_recall(self):
        result = recall_at_k(["x", "y", "z"], ["a", "b"], 3)
        assert result.value == 0.0

    def test_k_limits_results(self):
        # Only top 2 considered, relevant item at position 3 is missed
        result = recall_at_k(["x", "a", "b"], ["a", "b"], 2)
        assert result.value == 0.5  # Only 'a' is in top 2

    def test_empty_relevant(self):
        result = recall_at_k(["a", "b"], [], 3)
        assert result.value == 0.0


class TestPrecisionAtK:
    def test_perfect_precision(self):
        result = precision_at_k(["a", "b"], ["a", "b", "c"], 2)
        assert result.value == 1.0

    def test_partial_precision(self):
        result = precision_at_k(["a", "x", "c"], ["a", "b"], 3)
        assert result.value == 1 / 3

    def test_zero_retrieved(self):
        result = precision_at_k([], ["a", "b"], 3)
        assert result.value == 0.0

    def test_k_limits(self):
        result = precision_at_k(["a", "b", "c", "d"], ["a"], 2)
        assert result.value == 0.5  # Only 'a' in top 2 out of 2

    def test_denominator_is_k_when_fewer_than_k_results_are_returned(self):
        result = precision_at_k(["a"], ["a", "b"], 5)
        assert result.value == 0.2
        assert result.details["denominator"] == 5

    def test_empty_results_still_use_k_denominator(self):
        result = precision_at_k([], ["a"], 5)
        assert result.value == 0.0
        assert result.details["denominator"] == 5

    def test_non_positive_k_is_rejected(self):
        with pytest.raises(ValueError, match="k must be greater"):
            precision_at_k(["a"], ["a"], 0)


class TestMRR:
    def test_first_result_relevant(self):
        result = mean_reciprocal_rank(["a", "b", "c"], ["a"])
        assert result.value == 1.0

    def test_second_result_relevant(self):
        result = mean_reciprocal_rank(["x", "a", "b"], ["a"])
        assert result.value == 0.5

    def test_third_result_relevant(self):
        result = mean_reciprocal_rank(["x", "y", "a"], ["a"])
        assert result.value == 1 / 3

    def test_no_relevant_retrieved(self):
        result = mean_reciprocal_rank(["x", "y", "z"], ["a"])
        assert result.value == 0.0

    def test_empty_relevant(self):
        result = mean_reciprocal_rank(["a", "b"], [])
        assert result.value == 0.0


class TestNDCGAtK:
    def test_perfect_ndcg(self):
        result = ndcg_at_k(["a", "b", "c"], ["a", "b", "c"], 3)
        assert result.value == 1.0

    def test_partial_ndcg(self):
        result = ndcg_at_k(["a", "x", "b"], ["a", "b"], 3)
        # DCG = 1/log2(2) + 0/log2(3) + 1/log2(4) = 1 + 0 + 0.5 = 1.5
        # IDCG = 1/log2(2) + 1/log2(3) = 1 + 0.631 = 1.631
        # NDCG = 1.5 / 1.631 ≈ 0.919
        assert 0.9 < result.value < 1.0

    def test_zero_ndcg(self):
        result = ndcg_at_k(["x", "y"], ["a"], 2)
        assert result.value == 0.0

    def test_empty_relevant(self):
        result = ndcg_at_k(["a", "b"], [], 3)
        assert result.value == 0.0

    def test_with_relevance_scores(self):
        result = ndcg_at_k(
            ["a", "b", "c"],
            ["a", "b"],
            3,
            relevance_scores={"a": 3.0, "b": 2.0, "c": 1.0},
        )
        assert 0.0 <= result.value <= 1.0


class TestContextPrecision:
    def test_all_relevant(self):
        result = context_precision(["a", "b"], ["a", "b", "c"])
        assert result.value == 1.0

    def test_some_irrelevant(self):
        result = context_precision(["a", "x", "y"], ["a", "b"])
        assert result.value == 1 / 3

    def test_none_relevant(self):
        result = context_precision(["x", "y"], ["a", "b"])
        assert result.value == 0.0

    def test_empty_retrieved(self):
        result = context_precision([], ["a", "b"])
        assert result.value == 0.0


class TestContextRecall:
    def test_perfect_recall(self):
        result = context_recall(["a", "b", "c"], ["a", "b"])
        assert result.value == 1.0

    def test_partial_recall(self):
        result = context_recall(["a", "x"], ["a", "b", "c"])
        assert result.value == 1 / 3

    def test_zero_recall(self):
        result = context_recall(["x", "y"], ["a", "b"])
        assert result.value == 0.0

    def test_empty_relevant(self):
        result = context_recall(["a", "b"], [])
        assert result.value == 0.0


class TestF1AtK:
    def test_perfect_f1(self):
        result = f1_at_k(["a", "b"], ["a", "b"], 2)
        assert result.value == 1.0

    def test_imbalanced(self):
        result = f1_at_k(["a"], ["a", "b", "c"], 1)
        # Precision = 1/1 = 1.0, Recall = 1/3 = 0.333
        # F1 = 2 * 1.0 * 0.333 / (1.0 + 0.333) = 0.5
        assert abs(result.value - 0.5) < 0.01


class TestMetricResult:
    def test_metric_result_creation(self):
        result = MetricResult(value=0.5, details={"key": "val"})
        assert result.value == 0.5
        assert result.details == {"key": "val"}
