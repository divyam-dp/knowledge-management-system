"""KMS RAG Evaluation Framework.

Provides deterministic retrieval metrics, LLM-assisted answer evaluation,
citation correctness checks, and permission-aware RAG evaluation against
the actual KMS retrieval and answer-generation pipeline.
"""

from .metrics import (
    recall_at_k,
    precision_at_k,
    mean_reciprocal_rank,
    ndcg_at_k,
    context_precision,
    context_recall,
    MetricResult,
)

from .dataset import EvaluationDataset, EvaluationCase, CaseCategory
from .evaluator import RAGEvaluator, EvaluationResult
from .citation_evaluator import CitationEvaluator, CitationEvaluationResult
from .permission_evaluator import PermissionEvaluator, PermissionResult
from .report import EvaluationReport
from .runner import run_evaluation, main

__all__ = [
    "recall_at_k",
    "precision_at_k",
    "mean_reciprocal_rank",
    "ndcg_at_k",
    "context_precision",
    "context_recall",
    "MetricResult",
    "EvaluationDataset",
    "EvaluationCase",
    "CaseCategory",
    "RAGEvaluator",
    "EvaluationResult",
    "CitationEvaluator",
    "CitationEvaluationResult",
    "PermissionEvaluator",
    "PermissionResult",
    "EvaluationReport",
    "run_evaluation",
    "main",
]
