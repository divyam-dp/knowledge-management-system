"""KMS RAG Evaluation Report Generator.

Produces structured evaluation reports containing retrieval metrics,
answer quality metrics, citation metrics, ACL/security results,
latency measurements, failed cases, and recommendations.

Reports distinguish between mock and real evaluation results.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
import json


@dataclass
class EvaluationReport:
    """Complete evaluation report."""

    dataset_name: str
    dataset_description: str
    total_cases: int
    passed: int
    failed: int
    pass_rate: float
    retrieval_metrics: dict
    authorization: dict
    citation_metrics: dict
    answer_quality: dict
    latency_ms: dict
    category_breakdown: dict
    failed_cases: list[dict]
    weaknesses: list[str] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    # Evaluation metadata
    dataset_version: str = "1.0.0"
    model_name: str | None = None
    evaluation_timestamp: str | None = None
    evaluation_mode: str = "mock"  # mock | real
    corpus_metadata: dict = field(default_factory=dict)
    case_results: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "dataset_name": self.dataset_name,
            "dataset_description": self.dataset_description,
            "total_cases": self.total_cases,
            "passed": self.passed,
            "failed": self.failed,
            "pass_rate": self.pass_rate,
            "retrieval_metrics": self.retrieval_metrics,
            "authorization": self.authorization,
            "citation_metrics": self.citation_metrics,
            "answer_quality": self.answer_quality,
            "latency_ms": self.latency_ms,
            "category_breakdown": self.category_breakdown,
            "failed_cases": self.failed_cases,
            "weaknesses": self.weaknesses,
            "recommendations": self.recommendations,
            # Evaluation metadata
            "dataset_version": self.dataset_version,
            "model_name": self.model_name,
            "evaluation_timestamp": self.evaluation_timestamp,
            "evaluation_mode": self.evaluation_mode,
            "corpus_metadata": self.corpus_metadata,
            "case_results": self.case_results,
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    def save(self, path: str) -> None:
        """Create a JSON report without overwriting an existing artifact."""
        import os
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        # Exclusive creation closes the check-then-write race in the runner.
        with open(path, "x", encoding="utf-8") as f:
            f.write(self.to_json())

    @classmethod
    def from_evaluator_summary(
        cls,
        dataset_name: str,
        dataset_description: str,
        summary: dict,
    ) -> "EvaluationReport":
        """Build a report from an evaluator summary dict."""
        # Generate weaknesses based on results
        weaknesses: list[str] = []
        recommendations: list[str] = []

        retrieval = summary.get("retrieval_metrics", {})
        auth = summary.get("authorization", {})
        citations = summary.get("citation_metrics", {})
        answer = summary.get("answer_quality", {})

        if retrieval.get("avg_recall_at_5", 1.0) < 0.7:
            weaknesses.append(
                f"Low average recall@5: {retrieval.get('avg_recall_at_5', 0):.2f}"
            )
            recommendations.append(
                "Improve retrieval by increasing candidate limit or "
                "adjusting embedding model"
            )

        if auth.get("unauthorized_in_context_count", 0) > 0:
            weaknesses.append(
                f"{auth['unauthorized_in_context_count']} cases had "
                "unauthorized chunks in context"
            )
            recommendations.append(
                "Review permission filtering in vector search pipeline"
            )

        if citations.get("citation_precision", 1.0) < 0.8:
            weaknesses.append(
                f"Low citation precision: {citations.get('citation_precision', 0):.2f}"
            )
            recommendations.append(
                "Improve citation-to-chunk mapping and source attribution"
            )

        if answer.get("hallucination_count", 0) > 0:
            weaknesses.append(
                f"{answer['hallucination_count']} cases with detected hallucination"
            )
            recommendations.append(
                "Strengthen answer grounding instructions in system prompt"
            )

        if summary.get("failed_cases"):
            weaknesses.append(
                f"{len(summary['failed_cases'])} test cases failed"
            )

        if not weaknesses:
            weaknesses.append("No significant weaknesses detected")

        if not recommendations:
            recommendations.append(
                "Continue monitoring evaluation metrics for regressions"
            )

        return cls(
            dataset_name=dataset_name,
            dataset_description=dataset_description,
            total_cases=summary.get("total_cases", 0),
            passed=summary.get("passed", 0),
            failed=summary.get("failed", 0),
            pass_rate=summary.get("pass_rate", 0.0),
            retrieval_metrics=retrieval,
            authorization=auth,
            citation_metrics=citations,
            answer_quality=answer,
            latency_ms=summary.get("latency_ms", {}),
            category_breakdown=summary.get("category_breakdown", {}),
            failed_cases=summary.get("failed_cases", []),
            weaknesses=weaknesses,
            recommendations=recommendations,
            # Evaluation metadata
            dataset_version=summary.get("dataset_version", "1.0.0"),
            model_name=summary.get("model_name"),
            evaluation_timestamp=summary.get("evaluation_timestamp"),
            evaluation_mode=summary.get("evaluation_mode", "mock"),
            case_results=summary.get("case_results", []),
        )
