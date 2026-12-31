"""KMS RAG Evaluation Runner.

Provides a repeatable evaluation command that runs the full evaluation
suite against the KMS RAG pipeline and generates a structured report.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Optional

from app.core.config import settings
from app.db.mongodb import connect_to_mongodb, get_database
from evaluation.dataset import (
    build_dataset,
    load_dataset_from_json,
    EvaluationDataset,
)
from evaluation.evaluator import RAGEvaluator
from evaluation.report import EvaluationReport
from evaluation.validation import (
    MissingEvaluationFixtures,
    validate_dataset_fixtures,
)

EVALUATION_DIR = Path(__file__).resolve().parent
REAL_BASELINE_REPORT_PATH = (
    EVALUATION_DIR / "reports" / "real_baseline_report.json"
)
MOCK_EVAL_REPORT_PATH = (
    EVALUATION_DIR / "reports" / "mock_eval_report.json"
)
REAL_EVAL_REPORT_PATH = (
    EVALUATION_DIR / "reports" / "real_eval_report.json"
)


class EvaluationInfrastructureError(RuntimeError):
    """Raised when an external dependency prevents real evaluation."""


async def run_evaluation(
    *,
    dataset: Optional[EvaluationDataset] = None,
    use_mocks: bool = True,
    output_path: Optional[str] = None,
    dataset_path: Optional[str] = None,
) -> EvaluationReport:
    """Run the full evaluation suite.

    Args:
        dataset: Evaluation dataset to use. If None, builds the default.
        use_mocks: If True, mock external dependencies.
        output_path: If provided, save report to this path.

    Returns:
        EvaluationReport with full results.
    """
    if dataset is None:
        dataset = (
            load_dataset_from_json(dataset_path)
            if dataset_path and dataset_path != "default"
            else build_dataset()
        )

    corpus_metadata: dict[str, int | str | dict] = {}
    report_target = None
    if output_path:
        report_target = Path(output_path).resolve()
    elif use_mocks:
        report_target = MOCK_EVAL_REPORT_PATH.resolve()
    else:
        report_target = REAL_EVAL_REPORT_PATH.resolve()

    # Never overwrite existing reports by default. This protects historical
    # baseline artifacts (including legacy mock-containing real_baseline_report.json).
    if report_target.exists():
        mode_label = "mock" if use_mocks else "real"
        raise EvaluationInfrastructureError(
            f"Refusing to overwrite a pre-existing {mode_label} evaluation report. "
            f"Choose a new output path instead: {report_target}"
        )

    # Guard against accidental mock runs targeting real-named legacy reports.
    if use_mocks and "real" in report_target.name.lower():
        raise EvaluationInfrastructureError(
            "Mock evaluation output filename must not be labeled as real. "
            f"Choose a mock-named output path instead: {report_target}"
        )
    if (not use_mocks) and "mock" in report_target.name.lower():
        raise EvaluationInfrastructureError(
            "Real evaluation output filename must not be labeled as mock. "
            f"Choose a real-named output path instead: {report_target}"
        )

    if not use_mocks:
        if not settings.GROQ_API_KEY:
            raise EvaluationInfrastructureError(
                "GROQ_API_KEY is not configured in application settings."
            )
        try:
            await connect_to_mongodb()
        except Exception as exc:
            raise EvaluationInfrastructureError(
                "MongoDB connection or initialization failed before "
                "evaluation."
            ) from exc
        corpus_metadata = await validate_dataset_fixtures(dataset)
        ingestion_metadata_path = (
            EVALUATION_DIR / "datasets" / "phase4_ingestion_metadata.json"
        )
        if ingestion_metadata_path.is_file():
            ingestion_metadata = json.loads(
                ingestion_metadata_path.read_text(encoding="utf-8")
            )
            if ingestion_metadata.get("metadata_version") == 1:
                ingested_documents = ingestion_metadata.get("documents", {})
                corpus_metadata["document_count"] = len(ingested_documents)
                corpus_metadata["chunk_count"] = sum(
                    record.get("chunk_count", 0)
                    for record in ingested_documents.values()
                )
                corpus_metadata["embedding_count"] = sum(
                    record.get("embedding_count", 0)
                    for record in ingested_documents.values()
                )
                corpus_metadata["infrastructure_status"] = "ok"
                corpus_metadata.update({
                    "organization_id": ingestion_metadata.get("organization_id"),
                    "organization_name": ingestion_metadata.get(
                        "organization_name"
                    ),
                    "recipient_organization_id": ingestion_metadata.get(
                        "recipient_organization_id"
                    ),
                    "identity_roles": {
                        name: {
                            "user_id": identity.get("user_id"),
                            "role": identity.get("role"),
                        }
                        for name, identity in ingestion_metadata.get(
                            "identities", {}
                        ).items()
                    },
                    "permission_verification": ingestion_metadata.get(
                        "permission_verification", {}
                    ),
                    "documents": {
                        name: {
                            "document_id": record.get("document_id"),
                            "processing_status": record.get("processing_status"),
                            "chunk_count": record.get("chunk_count"),
                            "embedding_count": record.get("embedding_count"),
                        }
                        for name, record in ingestion_metadata.get(
                            "documents", {}
                        ).items()
                    },
                })

    evaluator = RAGEvaluator(
        use_mocks=use_mocks,
        dataset_version=dataset.dataset_version,
    )

    try:
        results = await evaluator.evaluate_dataset(dataset)
    except Exception as exc:
        if use_mocks:
            raise
        raise EvaluationInfrastructureError(
            "The real retrieval or answer-generation pipeline failed before "
            "a complete evaluation report could be produced."
        ) from exc
    summary = evaluator.get_summary()

    report = EvaluationReport.from_evaluator_summary(
        dataset_name=dataset.name,
        dataset_description=dataset.description,
        summary=summary,
    )

    report.corpus_metadata = corpus_metadata
    # Always save to the resolved, mode-safe, non-colliding target.
    report.save(str(report_target))

    return report


def main() -> None:
    """CLI entry point for RAG evaluation."""
    parser = argparse.ArgumentParser(
        description="Run KMS RAG evaluation suite"
    )
    parser.add_argument(
        "--use-mocks",
        action="store_true",
        default=True,
        help="Use mocked dependencies (default: True)",
    )
    parser.add_argument(
        "--no-mocks",
        action="store_true",
        help="Run against actual pipeline (requires MongoDB and Groq)",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Save report to JSON file",
    )
    parser.add_argument(
        "--dataset",
        type=str,
        default="default",
        help="Dataset JSON path (default: bundled evaluation dataset)",
    )

    args = parser.parse_args()

    use_mocks = args.use_mocks and not args.no_mocks

    report = asyncio.run(run_evaluation(
        use_mocks=use_mocks,
        output_path=args.output,
        dataset_path=args.dataset,
    ))

    # Print summary to stdout
    print(f"\n{'='*60}")
    print(f"KMS RAG Evaluation Report")
    print(f"{'='*60}")
    print(f"Dataset: {report.dataset_name}")
    print(f"Dataset version: {report.dataset_version}")
    print(f"Evaluation mode: {report.evaluation_mode}")
    print(f"Model name: {report.model_name or 'N/A (mock)'}")
    print(f"Evaluation timestamp: {report.evaluation_timestamp or 'N/A'}")
    print(f"Total cases: {report.total_cases}")
    print(f"Passed: {report.passed}")
    print(f"Failed: {report.failed}")
    print(f"Pass rate: {report.pass_rate:.2%}")
    print(f"\nRetrieval Metrics:")
    for key, val in report.retrieval_metrics.items():
        if val is not None:
            print(f"  {key}: {val:.3f}")
    print(f"\nAuthorization:")
    for key, val in report.authorization.items():
        print(f"  {key}: {val}")
    print(f"\nCitation Metrics:")
    for key, val in report.citation_metrics.items():
        if isinstance(val, float):
            print(f"  {key}: {val:.3f}")
        else:
            print(f"  {key}: {val}")
    print(f"\nAnswer Quality:")
    for key, val in report.answer_quality.items():
        if isinstance(val, float):
            print(f"  {key}: {val:.3f}")
        else:
            print(f"  {key}: {val}")
    print(f"\nLatency (ms):")
    for key, val in report.latency_ms.items():
        if isinstance(val, float):
            print(f"  {key}: {val:.1f}")
        else:
            print(f"  {key}: {val}")
    print(f"\nWeaknesses:")
    for w in report.weaknesses:
        print(f"  - {w}")
    print(f"\nRecommendations:")
    for r in report.recommendations:
        print(f"  - {r}")
    print(f"\nFailed Cases ({len(report.failed_cases)}):")
    for fc in report.failed_cases:
        print(f"  - {fc['case_id']} ({fc['category']}): {fc['reasons']}")
    print(f"{'='*60}\n")

    if args.output:
        print(f"Report saved to: {args.output}")

    # Exit with error code if any failures
    if report.failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except MissingEvaluationFixtures as exc:
        print(f"\nEVALUATION FIXTURE FAILURE\n{exc}", file=sys.stderr)
        sys.exit(2)
    except EvaluationInfrastructureError as exc:
        print(f"\nEVALUATION INFRASTRUCTURE FAILURE\n{exc}", file=sys.stderr)
        sys.exit(3)
