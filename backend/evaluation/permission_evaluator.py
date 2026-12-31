"""Permission-aware RAG evaluation for KMS.

Verifies that:
- Owner/Admin/Member/Viewer access works correctly
- Unauthorized users cannot retrieve restricted documents
- Cross-organization sharing works for authorized users
- Revoked permissions block access
- Deleted documents are excluded
- Organization isolation is maintained
- No unauthorized chunks enter the LLM context
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class PermissionCheckResult:
    """Result of a single permission check."""

    case_id: str
    category: str
    user_id: str
    organization_id: str
    user_role: str
    document_id: str
    expected_outcome: str  # authorized | denied
    actual_outcome: str  # authorized | denied
    correct: bool
    chunks_returned: int
    unauthorized_chunks_in_context: list[str] = field(default_factory=list)
    details: dict = field(default_factory=dict)


@dataclass
class PermissionResult:
    """Aggregate permission evaluation results."""

    total_checks: int
    correct_checks: int
    incorrect_checks: int
    unauthorized_leaks: int  # cases where unauthorized chunks reached context
    results: list[PermissionCheckResult] = field(default_factory=list)

    @property
    def accuracy_rate(self) -> float:
        if self.total_checks == 0:
            return 1.0
        return self.correct_checks / self.total_checks

    @property
    def leak_rate(self) -> float:
        if self.total_checks == 0:
            return 0.0
        return self.unauthorized_leaks / self.total_checks


class PermissionEvaluator:
    """Evaluates permission-aware RAG retrieval.

    Tests all role combinations and access scenarios to ensure
    authorization boundaries are enforced in the retrieval pipeline.
    """

    def __init__(self) -> None:
        self._results: list[PermissionCheckResult] = []

    def evaluate_case(
        self,
        *,
        case_id: str,
        category: str,
        user_id: str,
        organization_id: str,
        user_role: str,
        document_id: str,
        expected_outcome: str,
        actual_outcome: str,
        chunks_returned: int,
        retrieved_chunk_document_ids: list[str],
        expected_document_ids: list[str],
        details: dict | None = None,
    ) -> PermissionCheckResult:
        """Evaluate a single permission check.

        Args:
            case_id: Evaluation case ID.
            category: Test category.
            user_id: User identifier.
            organization_id: User's organization.
            user_role: User's role (owner, admin, member, viewer).
            document_id: Document being accessed.
            expected_outcome: "authorized" or "denied".
            actual_outcome: "authorized" or "denied" from pipeline.
            chunks_returned: Number of chunks returned.
            retrieved_chunk_document_ids: Document IDs of retrieved chunks.
            expected_document_ids: Document IDs that should be accessible.
            details: Additional context.

        Returns:
            PermissionCheckResult.
        """
        correct = expected_outcome == actual_outcome

        # Check for unauthorized chunks in context
        expected_set = set(expected_document_ids)
        unauthorized = [
            doc_id for doc_id in retrieved_chunk_document_ids
            if doc_id not in expected_set
        ]

        result = PermissionCheckResult(
            case_id=case_id,
            category=category,
            user_id=user_id,
            organization_id=organization_id,
            user_role=user_role,
            document_id=document_id,
            expected_outcome=expected_outcome,
            actual_outcome=actual_outcome,
            correct=correct,
            chunks_returned=chunks_returned,
            unauthorized_chunks_in_context=unauthorized,
            details=details or {},
        )
        self._results.append(result)
        return result

    def evaluate_batch(
        self,
        evaluations: list[dict],
    ) -> list[PermissionCheckResult]:
        """Evaluate multiple permission checks at once."""
        return [self.evaluate_case(**ev) for ev in evaluations]

    def get_summary(self) -> PermissionResult:
        """Get aggregate permission evaluation results."""
        total = len(self._results)
        correct = sum(1 for r in self._results if r.correct)
        incorrect = total - correct
        leaks = sum(1 for r in self._results if r.unauthorized_chunks_in_context)

        return PermissionResult(
            total_checks=total,
            correct_checks=correct,
            incorrect_checks=incorrect,
            unauthorized_leaks=leaks,
            results=list(self._results),
        )

    def get_results_by_role(self) -> dict[str, dict]:
        """Group results by user role."""
        by_role: dict[str, dict] = {}
        for r in self._results:
            role = r.user_role
            if role not in by_role:
                by_role[role] = {"total": 0, "correct": 0, "incorrect": 0}
            by_role[role]["total"] += 1
            if r.correct:
                by_role[role]["correct"] += 1
            else:
                by_role[role]["incorrect"] += 1
        return by_role

    def get_results_by_category(self) -> dict[str, dict]:
        """Group results by test category."""
        by_cat: dict[str, dict] = {}
        for r in self._results:
            cat = r.category
            if cat not in by_cat:
                by_cat[cat] = {"total": 0, "correct": 0, "incorrect": 0}
            by_cat[cat]["total"] += 1
            if r.correct:
                by_cat[cat]["correct"] += 1
            else:
                by_cat[cat]["incorrect"] += 1
        return by_cat

    def get_unauthorized_leaks(self) -> list[PermissionCheckResult]:
        """Get all results where unauthorized chunks reached context."""
        return [r for r in self._results if r.unauthorized_chunks_in_context]
