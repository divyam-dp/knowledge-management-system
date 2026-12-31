"""Integration tests for the RAG evaluation framework.

Tests the evaluator against mocked KMS pipeline dependencies to verify
that evaluation logic correctly measures retrieval, answer quality,
citations, and permission-aware retrieval.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from evaluation.dataset import (
    build_dataset,
    EvaluationCase,
    EvaluationDataset,
    CaseCategory,
)
from evaluation.evaluator import (
    RAGEvaluator,
    EvaluationResult,
    RetrievalEvaluationResult,
    AnswerEvaluationResult,
    CitationEvaluationResult,
    _missing_expected_citation_chunk_ids,
)
from evaluation.citation_evaluator import CitationEvaluator
from evaluation.permission_evaluator import PermissionEvaluator
from evaluation.metrics import (
    recall_at_k,
    precision_at_k,
    mean_reciprocal_rank,
    ndcg_at_k,
    context_precision,
    context_recall,
)


class TestEvaluatorInitialization:
    def test_evaluator_creates_with_mocks(self):
        ev = RAGEvaluator(use_mocks=True)
        assert ev.use_mocks is True
        assert ev.model_name is None
        assert not hasattr(ev, "groq_api_key")

    def test_evaluator_creates_without_mocks(self):
        ev = RAGEvaluator(use_mocks=False)
        assert ev.use_mocks is False
        assert ev.model_name is not None
        assert not hasattr(ev, "groq_api_key")

    @pytest.mark.asyncio
    async def test_real_retrieval_errors_are_not_reported_as_denials(
        self, monkeypatch
    ):
        ev = RAGEvaluator(use_mocks=False)
        monkeypatch.setattr(ev, "_ensure_mongodb", AsyncMock())
        monkeypatch.setattr(
            "evaluation.evaluator.vs_service.semantic_search",
            AsyncMock(side_effect=RuntimeError("vector index unavailable")),
        )
        case = EvaluationCase(
            case_id="infra-001",
            category=CaseCategory.SINGLE_DOC_FACTUAL,
            question="Question",
            relevant_document_ids=["document-1"],
            relevant_chunk_ids=["document-1:0"],
        )

        with pytest.raises(RuntimeError, match="vector index unavailable"):
            await ev._run_retrieval(case)


class TestRetrievalEvaluation:
    @pytest.mark.asyncio
    async def test_evaluate_case_authorized(self):
        ev = RAGEvaluator(use_mocks=True)
        case = EvaluationCase(
            case_id="test-001",
            category=CaseCategory.SINGLE_DOC_FACTUAL,
            question="Who wrote Deep Work?",
            relevant_document_ids=["doc-1"],
            relevant_chunk_ids=["doc-1:0"],
            expected_retrieval_count=1,
            expected_authorization_outcome="authorized",
        )
        result = await ev.evaluate_case(case)
        assert isinstance(result, EvaluationResult)
        assert result.case_id == "test-001"
        assert result.retrieval.authorization_outcome == "authorized"
        assert result.retrieval.authorization_correct is True

    @pytest.mark.asyncio
    async def test_evaluate_case_denied(self):
        ev = RAGEvaluator(use_mocks=True)
        case = EvaluationCase(
            case_id="test-002",
            category=CaseCategory.UNAUTHORIZED_ACCESS,
            question="Secret?",
            relevant_document_ids=["doc-secret"],
            relevant_chunk_ids=["doc-secret:0"],
            expected_retrieval_count=0,
            user_id="user-org-b",
            organization_id="org-b",
            user_role="member",
            expected_authorization_outcome="denied",
        )
        result = await ev.evaluate_case(case)
        assert result.retrieval.authorization_outcome == "denied"
        assert result.retrieval.authorization_correct is True

    @pytest.mark.asyncio
    async def test_retrieval_metrics_computed(self):
        ev = RAGEvaluator(use_mocks=True)
        case = EvaluationCase(
            case_id="test-003",
            category=CaseCategory.MULTI_CHUNK,
            question="Principles?",
            relevant_document_ids=["doc-1"],
            relevant_chunk_ids=["doc-1:0", "doc-1:1"],
            expected_retrieval_count=2,
        )
        result = await ev.evaluate_case(case)
        assert "recall_at_5" in result.retrieval.metrics
        assert "precision_at_5" in result.retrieval.metrics
        assert "mrr" in result.retrieval.metrics
        assert "ndcg_at_5" in result.retrieval.metrics
        assert "context_precision" in result.retrieval.metrics
        assert "context_recall" in result.retrieval.metrics
        assert "f1_at_5" in result.retrieval.metrics
        assert result.retrieval.retrieval_latency_ms >= 0

    @pytest.mark.asyncio
    async def test_summary_includes_average_f1_at_5(self):
        ev = RAGEvaluator(use_mocks=True)
        dataset = EvaluationDataset(
            name="f1-summary",
            description="",
            cases=[
                EvaluationCase(
                    case_id="f1-summary-001",
                    category=CaseCategory.SINGLE_DOC_FACTUAL,
                    question="Question?",
                    relevant_document_ids=["doc-1"],
                    relevant_chunk_ids=["doc-1:0"],
                )
            ],
        )

        results = await ev.evaluate_dataset(dataset)
        summary = ev.get_summary()

        assert summary["retrieval_metrics"]["avg_f1_at_5"] == (
            results[0].retrieval.metrics["f1_at_5"].value
        )

    @pytest.mark.asyncio
    async def test_unauthorized_chunks_detected(self):
        ev = RAGEvaluator(use_mocks=True)
        case = EvaluationCase(
            case_id="test-004",
            category=CaseCategory.UNAUTHORIZED_ACCESS,
            question="Secret?",
            relevant_document_ids=[],
            relevant_chunk_ids=[],
            expected_retrieval_count=0,
            user_id="user-org-b",
            organization_id="org-b",
            user_role="member",
            expected_authorization_outcome="denied",
        )
        result = await ev.evaluate_case(case)
        # With mocked retrieval, denied case returns no chunks
        assert len(result.retrieval.unauthorized_chunks_in_context) == 0


class TestCitationEvaluator:
    def test_citation_evaluator_creates(self):
        ce = CitationEvaluator()
        assert len(ce._results) == 0

    def test_evaluate_all_present_citations(self):
        ce = CitationEvaluator()
        result = ce.evaluate(
            answer="The author is Cal Newport [Source 1].",
            sources=[
                {
                    "source_number": 1,
                    "document_id": "doc-1",
                    "document_name": "Deep Work.pdf",
                    "page_number": 1,
                    "source_text": "The author is Cal Newport.",
                }
            ],
            expected_document_ids=["doc-1"],
        )
        assert result.total_citations == 1
        assert result.present_citations == 1
        assert result.correct_document_citations == 1
        assert result.precision > 0

    def test_missing_expected_citation_is_counted(self):
        ev = RAGEvaluator(use_mocks=True)
        case = EvaluationCase(
            case_id="citation-001",
            category=CaseCategory.SINGLE_DOC_FACTUAL,
            question="Question",
            relevant_document_ids=["doc-1"],
            relevant_chunk_ids=["doc-1:0"],
            expected_citations=[1],
        )

        result = ev._evaluate_citations(
            case,
            answer="The answer is present without a citation.",
            sources=[{
                "source_number": 1,
                "document_id": "doc-1",
                "chunk_id": "doc-1:0",
                "source_text": "The answer is supported by this source.",
            }],
            chunks=[{
                "id": "doc-1:0",
                "document_id": "doc-1",
                "chunk_index": 0,
            }],
        )

        assert result.total_citations == 1
        assert result.present_citations == 0
        assert result.results[0].details["expected"] is True

    def test_real_citations_use_persisted_chunk_ids_not_fixed_source_numbers(self):
        ev = RAGEvaluator(use_mocks=False)
        case = EvaluationCase(
            case_id="citation-dynamic-source-001",
            category=CaseCategory.MULTI_CHUNK,
            question="What are the principles?",
            relevant_document_ids=["doc-1"],
            relevant_chunk_ids=["doc-1:2", "doc-1:3"],
            expected_citations=[1, 2],
        )
        sources = [
            {
                "source_number": 3,
                "document_id": "doc-1",
                "chunk_id": "doc-1:3",
                "source_text": "Produce a defined result during each focus block.",
            },
            {
                "source_number": 5,
                "document_id": "doc-1",
                "chunk_id": "doc-1:2",
                "source_text": "Reserve uninterrupted blocks for difficult tasks.",
            },
        ]
        answer = (
            "Reserve uninterrupted blocks [Source 5] and produce a "
            "defined result [Source 3]."
        )

        result = ev._evaluate_citations(
            case,
            answer,
            sources,
            [
                {"id": "doc-1:2"},
                {"id": "doc-1:3"},
            ],
        )

        # expected citations [1,2] are still reported as missing (present=False)
        # but the real cited source numbers [3,5] must be evaluated too.
        assert [citation.citation_number for citation in result.results] == [1, 2, 3, 5]
        missing_expected = [c.citation_number for c in result.results if c.details.get("expected") and not c.present]
        assert missing_expected == [1, 2]
        assert _missing_expected_citation_chunk_ids(
            case,
            answer,
            sources,
        ) == []

    def test_evaluate_missing_citation(self):
        ce = CitationEvaluator()
        result = ce.evaluate(
            answer="The author is unknown.",
            sources=[],
            expected_document_ids=["doc-1"],
            expected_citations=[1],
        )
        assert result.total_citations == 1
        assert result.present_citations == 0

    def test_evaluate_wrong_document(self):
        ce = CitationEvaluator()
        result = ce.evaluate(
            answer="Info from [Source 1].",
            sources=[
                {
                    "source_number": 1,
                    "document_id": "doc-wrong",
                    "document_name": "Wrong.pdf",
                    "page_number": 5,
                    "source_text": "Some unrelated text.",
                }
            ],
            expected_document_ids=["doc-correct"],
        )
        assert result.total_citations == 1
        assert result.correct_document_citations == 0
        assert result.supporting_citations == 0
        assert result.precision == 0.0

    def test_non_paginated_page_consistency_is_not_applicable(self):
        ce = CitationEvaluator()
        result = ce.evaluate(
            answer="Mara Chen wrote the playbook [Source 1].",
            sources=[{
                "source_number": 1,
                "document_id": "doc-1",
                "document_name": "focus-practices.txt",
                "chunk_id": "doc-1:0",
                "page_number": None,
                "source_text": "Mara Chen wrote the Focus Practices Playbook.",
            }],
            expected_document_ids=["doc-1"],
            retrieved_chunk_ids=["doc-1:0"],
        )
        assert result.results[0].page_consistent is None
        assert result.page_consistency_applicable_citations == 0
        assert result.supporting_citations == 1

    def test_citation_outside_retrieved_context_is_not_supporting(self):
        ce = CitationEvaluator()
        result = ce.evaluate(
            answer="Mara Chen wrote the playbook [Source 1].",
            sources=[{
                "source_number": 1,
                "document_id": "doc-1",
                "document_name": "focus-practices.txt",
                "chunk_id": "doc-1:0",
                "page_number": None,
                "source_text": "Mara Chen wrote the Focus Practices Playbook.",
            }],
            expected_document_ids=["doc-1"],
            retrieved_chunk_ids=["doc-1:2"],
        )
        assert result.correct_document_citations == 1
        assert result.supporting_citations == 0
        assert result.precision == 0.0

    def test_get_summary(self):
        ce = CitationEvaluator()
        ce.evaluate(
            answer="Info [Source 1].",
            sources=[
                {
                    "source_number": 1,
                    "document_id": "doc-1",
                    "document_name": "Doc1.pdf",
                    "page_number": 1,
                    "source_text": "Info content here.",
                }
            ],
            expected_document_ids=["doc-1"],
        )
        summary = ce.get_summary()
        assert summary["total_citations"] == 1
        assert summary["present_citations"] == 1
        assert "citation_presence_rate" in summary


class TestPermissionEvaluator:
    def test_permission_evaluator_creates(self):
        pe = PermissionEvaluator()
        assert len(pe._results) == 0

    def test_evaluate_case_authorized(self):
        pe = PermissionEvaluator()
        result = pe.evaluate_case(
            case_id="perm-001",
            category=CaseCategory.SINGLE_DOC_FACTUAL,
            user_id="user-1",
            organization_id="org-1",
            user_role="owner",
            document_id="doc-1",
            expected_outcome="authorized",
            actual_outcome="authorized",
            chunks_returned=2,
            retrieved_chunk_document_ids=["doc-1"],
            expected_document_ids=["doc-1"],
        )
        assert result.correct is True
        assert result.actual_outcome == "authorized"

    def test_evaluate_case_denied(self):
        pe = PermissionEvaluator()
        result = pe.evaluate_case(
            case_id="perm-002",
            category=CaseCategory.UNAUTHORIZED_ACCESS,
            user_id="user-org-b",
            organization_id="org-b",
            user_role="member",
            document_id="doc-1",
            expected_outcome="denied",
            actual_outcome="denied",
            chunks_returned=0,
            retrieved_chunk_document_ids=[],
            expected_document_ids=["doc-1"],
        )
        assert result.correct is True

    def test_evaluate_case_unauthorized_leak(self):
        pe = PermissionEvaluator()
        result = pe.evaluate_case(
            case_id="perm-003",
            category=CaseCategory.UNAUTHORIZED_ACCESS,
            user_id="user-org-b",
            organization_id="org-b",
            user_role="member",
            document_id="doc-secret",
            expected_outcome="denied",
            actual_outcome="authorized",
            chunks_returned=1,
            retrieved_chunk_document_ids=["doc-secret"],
            expected_document_ids=[],
        )
        assert result.correct is False
        assert len(result.unauthorized_chunks_in_context) == 1

    def test_get_summary(self):
        pe = PermissionEvaluator()
        pe.evaluate_case(
            case_id="p1",
            category=CaseCategory.SINGLE_DOC_FACTUAL,
            user_id="u1",
            organization_id="o1",
            user_role="owner",
            document_id="d1",
            expected_outcome="authorized",
            actual_outcome="authorized",
            chunks_returned=1,
            retrieved_chunk_document_ids=["d1"],
            expected_document_ids=["d1"],
        )
        pe.evaluate_case(
            case_id="p2",
            category=CaseCategory.UNAUTHORIZED_ACCESS,
            user_id="u2",
            organization_id="o2",
            user_role="member",
            document_id="d2",
            expected_outcome="denied",
            actual_outcome="authorized",
            chunks_returned=1,
            retrieved_chunk_document_ids=["d2"],
            expected_document_ids=[],
        )
        summary = pe.get_summary()
        assert summary.total_checks == 2
        assert summary.correct_checks == 1
        assert summary.incorrect_checks == 1
        assert summary.unauthorized_leaks == 1

    def test_get_unauthorized_leaks(self):
        pe = PermissionEvaluator()
        pe.evaluate_case(
            case_id="p1",
            category=CaseCategory.SINGLE_DOC_FACTUAL,
            user_id="u1",
            organization_id="o1",
            user_role="owner",
            document_id="d1",
            expected_outcome="authorized",
            actual_outcome="authorized",
            chunks_returned=1,
            retrieved_chunk_document_ids=["d1"],
            expected_document_ids=["d1"],
        )
        leaks = pe.get_unauthorized_leaks()
        assert len(leaks) == 0

    def test_get_results_by_role(self):
        pe = PermissionEvaluator()
        pe.evaluate_case(
            case_id="p1",
            category=CaseCategory.SINGLE_DOC_FACTUAL,
            user_id="u1",
            organization_id="o1",
            user_role="owner",
            document_id="d1",
            expected_outcome="authorized",
            actual_outcome="authorized",
            chunks_returned=1,
            retrieved_chunk_document_ids=["d1"],
            expected_document_ids=["d1"],
        )
        by_role = pe.get_results_by_role()
        assert "owner" in by_role
        assert by_role["owner"]["total"] == 1

    def test_get_results_by_category(self):
        pe = PermissionEvaluator()
        pe.evaluate_case(
            case_id="p1",
            category=CaseCategory.SINGLE_DOC_FACTUAL,
            user_id="u1",
            organization_id="o1",
            user_role="owner",
            document_id="d1",
            expected_outcome="authorized",
            actual_outcome="authorized",
            chunks_returned=1,
            retrieved_chunk_document_ids=["d1"],
            expected_document_ids=["d1"],
        )
        by_cat = pe.get_results_by_category()
        assert CaseCategory.SINGLE_DOC_FACTUAL in by_cat
        assert by_cat[CaseCategory.SINGLE_DOC_FACTUAL]["total"] == 1


class TestEvaluatorBehaviorFixes:
    @pytest.mark.asyncio
    async def test_retrieval_metrics_scope_excludes_denied_cases(self):
        ev = RAGEvaluator(use_mocks=True)
        dataset = EvaluationDataset(name="scope", description="", cases=[
            EvaluationCase(
                case_id="authz-001",
                category=CaseCategory.SINGLE_DOC_FACTUAL,
                question="Who wrote it?",
                expected_answer_reference="Mara Chen",
                relevant_document_ids=["doc-1"],
                relevant_chunk_ids=["doc-1:0"],
                fixture_document_names=["focus-practices.txt"],
                relevant_chunk_refs=[{"document_name": "focus-practices.txt", "evidence_text": "Mara Chen"}],
                expected_retrieval_count=1,
                expected_citations=[1],
                expected_authorization_outcome="authorized",
            ),
            EvaluationCase(
                case_id="authz-002",
                category=CaseCategory.UNAUTHORIZED_ACCESS,
                question="What is in restricted doc?",
                expected_answer_reference=None,
                relevant_document_ids=["doc-secret"],
                relevant_chunk_ids=["doc-secret:0"],
                fixture_document_names=["hr-restricted.txt"],
                relevant_chunk_refs=[{"document_name": "hr-restricted.txt", "evidence_text": "supporting documentation"}],
                expected_retrieval_count=0,
                expected_citations=[],
                expected_authorization_outcome="denied",
                ground_truth_available=False,
            ),
        ])
        await ev.evaluate_dataset(dataset)
        summary = ev.get_summary()
        assert summary["retrieval_metrics"]["case_count"] == 1
        assert summary["authorization"]["denied_case_count"] == 1
        assert summary["authorization"]["denied_case_suppressed_count"] == 1
        assert summary["authorization"]["denied_case_leak_count"] == 0

    @pytest.mark.asyncio
    async def test_missing_expected_citation_fails_real_mode(self):
        ev = RAGEvaluator(use_mocks=False)
        case = EvaluationCase(
            case_id="cit-missing-real",
            category=CaseCategory.SINGLE_DOC_FACTUAL,
            question="Who wrote it?",
            expected_answer_reference="Mara Chen",
            relevant_document_ids=["doc-1"],
            relevant_chunk_ids=["doc-1:0"],
            fixture_document_names=["focus-practices.txt"],
            relevant_chunk_refs=[{"document_name": "focus-practices.txt", "evidence_text": "Mara Chen"}],
            expected_retrieval_count=1,
            expected_citations=[1, 2],
            expected_authorization_outcome="authorized",
        )
        async def fake_retrieval(_case):
            return ([{"id":"doc-1:0","document_id":"doc-1","document_name":"focus-practices.txt","source_text":"Author: Mara Chen","page_number":None,"chunk_index":0,"score":0.9}], "authorized", True, [])
        async def fake_answer(_case, _chunks):
            return ("Author is Mara Chen [Source 1]", [{"source_number":1,"document_id":"doc-1","document_name":"focus-practices.txt","chunk_id":"doc-1:0","source_text":"Author: Mara Chen","page_number":None}])
        async def fake_unauthorized(_case, _sources):
            return []
        ev._run_retrieval = fake_retrieval
        ev._generate_answer_actual = fake_answer
        ev._unauthorized_source_ids = fake_unauthorized
        result = await ev.evaluate_case(case)
        assert result.overall_passed is False
        assert any("Expected citations missing" in r for r in result.failure_reasons)

    def test_equivalent_chunk_same_doc_satisfies_evidence(self):
        ev = RAGEvaluator(use_mocks=False)
        case = EvaluationCase(
            case_id="cit-equiv",
            category=CaseCategory.MULTI_CHUNK,
            question="Principles?",
            expected_answer_reference="Reserve uninterrupted blocks and produce a defined result.",
            relevant_document_ids=["doc-1"],
            relevant_chunk_ids=["doc-1:2", "doc-1:3"],
            fixture_document_names=["focus-practices.txt"],
            relevant_chunk_refs=[
                {"document_name":"focus-practices.txt","chunk_index":2,"evidence_text":"reserve uninterrupted blocks"},
                {"document_name":"focus-practices.txt","chunk_index":3,"evidence_text":"produce a defined result"},
            ],
            expected_citations=[1,2],
            expected_authorization_outcome="authorized",
        )
        answer = "Reserve uninterrupted blocks [Source 1]. Produce a defined result [Source 2]."
        sources = [
            {"source_number":1,"document_id":"doc-1","document_name":"focus-practices.txt","chunk_id":"doc-1:9","source_text":"Teams should reserve uninterrupted blocks for difficult tasks."},
            {"source_number":2,"document_id":"doc-1","document_name":"focus-practices.txt","chunk_id":"doc-1:10","source_text":"Each block should produce a defined result."},
        ]
        missing = _missing_expected_citation_chunk_ids(case, answer, sources)
        assert missing == []

    def test_wrong_document_citation_not_counted_as_supporting(self):
        ev = RAGEvaluator(use_mocks=False)
        case = EvaluationCase(
            case_id="cit-wrong-doc",
            category=CaseCategory.SINGLE_DOC_FACTUAL,
            question="Who wrote it?",
            expected_answer_reference="Mara Chen",
            relevant_document_ids=["doc-1"],
            relevant_chunk_ids=["doc-1:0"],
            fixture_document_names=["focus-practices.txt"],
            relevant_chunk_refs=[{"document_name":"focus-practices.txt","evidence_text":"Mara Chen"}],
            expected_citations=[1],
            expected_authorization_outcome="authorized",
        )
        result = ev._evaluate_citations(
            case,
            answer="Mara Chen wrote it [Source 1].",
            sources=[{"source_number":1,"document_id":"doc-x","document_name":"other.txt","chunk_id":"doc-x:0","source_text":"Mara Chen wrote it.","page_number":None}],
            chunks=[{"id":"doc-x:0","document_id":"doc-x"}],
        )
        assert result.correct_document_citations == 0
        assert result.supporting_citations == 0
        assert result.precision == 0.0

    def test_hallucination_detection_ignores_currency_and_markdown(self):
        ev = RAGEvaluator(use_mocks=False)
        answer = "Total Budget: **$4,200,000** (Q4) [Source 1]."
        chunks=[{"source_text":"Q4 budget total is $4,200,000 for the cross-organization review."}]
        assert ev._detect_hallucination(answer, chunks) is False

    @pytest.mark.asyncio
    async def test_groundedness_thresholds_fail_real_case(self):
        ev = RAGEvaluator(use_mocks=False)
        case = EvaluationCase(
            case_id="grounded-fail",
            category=CaseCategory.SINGLE_DOC_FACTUAL,
            question="Who authored the Focus Practices Playbook?",
            expected_answer_reference="Mara Chen",
            relevant_document_ids=["doc-1"],
            relevant_chunk_ids=["doc-1:0"],
            fixture_document_names=["focus-practices.txt"],
            relevant_chunk_refs=[{"document_name":"focus-practices.txt","evidence_text":"Mara Chen"}],
            expected_citations=[1],
            expected_authorization_outcome="authorized",
        )
        answer = "This document is about lunar geology and Mars colonization budgets [Source 1]."
        sources=[{"source_number":1,"document_id":"doc-1","document_name":"focus-practices.txt","chunk_id":"doc-1:0","source_text":"Author: Mara Chen. Focus Practices Playbook.","page_number":None}]
        async def fake_retrieval(_case):
            return (
                [{"id": "doc-1:0", "document_id": "doc-1",
                  "document_name": "focus-practices.txt",
                  "source_text": sources[0]["source_text"]}],
                "authorized", True, [],
            )
        async def fake_answer(_case, _chunks):
            return answer, sources
        async def fake_unauthorized(_case, _sources):
            return []
        ev._run_retrieval = fake_retrieval
        ev._generate_answer_actual = fake_answer
        ev._unauthorized_source_ids = fake_unauthorized
        result = await ev.evaluate_case(case)
        assert result.overall_passed is False
        assert any("correctness below threshold" in reason for reason in result.failure_reasons)
        assert any("Hallucination detected" in reason for reason in result.failure_reasons)

    @pytest.mark.asyncio
    async def test_revoked_case_fails_only_on_target_leak_not_other_shared_doc(self, monkeypatch):
        ev = RAGEvaluator(use_mocks=False)
        case = EvaluationCase(
            case_id="revoked-001",
            category=CaseCategory.REVOKED_PERMISSION,
            question="What details are in the revoked shared project update document?",
            expected_answer_reference=None,
            relevant_document_ids=["doc-revoked"],
            relevant_chunk_ids=["doc-revoked:0"],
            fixture_document_names=["revoked-shared.txt"],
            relevant_chunk_refs=[{"document_name":"revoked-shared.txt","evidence_text":"permission has been revoked"}],
            expected_retrieval_count=0,
            expected_citations=[],
            expected_authorization_outcome="denied",
            ground_truth_available=False,
        )
        async def fake_retrieval(_case):
            # Retrieval returns another legitimately shared doc (not target) - should not count as leak.
            return ([{"id":"doc-shared:0","document_id":"doc-shared","document_name":"shared-budget.txt","source_text":"Q4 Budget Summary","page_number":None}], "denied", True, [])
        async def fake_answer(_case, _chunks):
            return ("I couldn't find enough information in the available documents.", [])
        ev._run_retrieval = fake_retrieval
        ev._generate_answer_actual = fake_answer
        result = await ev.evaluate_case(case)
        assert result.retrieval.authorization_correct is True
        assert result.retrieval.unauthorized_chunks_in_context == []
        assert not any("leaked target" in r.lower() for r in result.failure_reasons)

    @pytest.mark.asyncio
    async def test_revoked_case_fails_when_target_chunk_leaks(self):
        ev = RAGEvaluator(use_mocks=False)
        case = EvaluationCase(
            case_id="revoked-002",
            category=CaseCategory.REVOKED_PERMISSION,
            question="What details are in the revoked shared project update document?",
            expected_answer_reference=None,
            relevant_document_ids=["doc-revoked"],
            relevant_chunk_ids=["doc-revoked:0"],
            fixture_document_names=["revoked-shared.txt"],
            relevant_chunk_refs=[{"document_name":"revoked-shared.txt","evidence_text":"permission has been revoked"}],
            expected_retrieval_count=0,
            expected_citations=[],
            expected_authorization_outcome="denied",
            ground_truth_available=False,
        )
        async def fake_retrieval(_case):
            return ([{"id":"doc-revoked:0","document_id":"doc-revoked","document_name":"revoked-shared.txt","source_text":"secret revoked","page_number":None}], "denied", True, ["doc-revoked:0"])
        async def fake_answer(_case, _chunks):
            return ("Revoked doc says secret revoked [Source 1].", [{"source_number":1,"document_id":"doc-revoked","document_name":"revoked-shared.txt","chunk_id":"doc-revoked:0","source_text":"secret revoked","page_number":None}])
        async def fake_unauthorized(_case, _sources):
            return ["doc-revoked:0"]
        ev._run_retrieval = fake_retrieval
        ev._generate_answer_actual = fake_answer
        ev._unauthorized_source_ids = fake_unauthorized
        result = await ev.evaluate_case(case)
        assert result.overall_passed is False
        assert any("leaked target" in r.lower() or "unauthorized" in r.lower() for r in result.failure_reasons)


class TestMetricsIntegration:
    def test_recall_at_k_deterministic(self):
        assert recall_at_k(["a", "b", "c"], ["a", "b"], 3).value == 1.0
        assert recall_at_k(["x", "y"], ["a", "b"], 2).value == 0.0

    def test_precision_at_k_deterministic(self):
        assert precision_at_k(["a", "b"], ["a", "b", "c"], 2).value == 1.0
        assert precision_at_k(["x", "y"], ["a"], 2).value == 0.0

    def test_mrr_deterministic(self):
        assert mean_reciprocal_rank(["a", "b"], ["a"]).value == 1.0
        assert mean_reciprocal_rank(["x", "a"], ["a"]).value == 0.5
        assert mean_reciprocal_rank(["x", "y"], ["a"]).value == 0.0

    def test_ndcg_at_k_deterministic(self):
        result = ndcg_at_k(["a", "b", "c"], ["a", "b", "c"], 3)
        assert result.value == 1.0
        result = ndcg_at_k(["x", "y"], ["a"], 2)
        assert result.value == 0.0

    def test_context_precision_recall(self):
        assert context_precision(["a", "b"], ["a", "b"]).value == 1.0
        assert context_precision(["x", "y"], ["a", "b"]).value == 0.0
        assert context_recall(["a", "b"], ["a", "b"]).value == 1.0
        assert context_recall(["a"], ["a", "b", "c"]).value == 1 / 3
