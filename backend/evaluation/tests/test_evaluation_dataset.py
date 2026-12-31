"""Tests for evaluation dataset validation."""

import pytest

from evaluation.dataset import (
    EvaluationDataset,
    EvaluationCase,
    CaseCategory,
    build_dataset,
)


class TestEvaluationCase:
    def test_case_creation(self):
        case = EvaluationCase(
            case_id="test-001",
            category=CaseCategory.SINGLE_DOC_FACTUAL,
            question="What is X?",
            expected_answer_reference="Y",
            relevant_document_ids=["doc-1"],
            relevant_chunk_ids=["doc-1:0"],
        )
        assert case.case_id == "test-001"
        assert case.category == CaseCategory.SINGLE_DOC_FACTUAL
        assert case.question == "What is X?"
        assert case.expected_answer_reference == "Y"
        assert case.ground_truth_available is True

    def test_case_to_dict(self):
        case = EvaluationCase(
            case_id="test-002",
            category=CaseCategory.MULTI_DOC,
            question="Compare X and Y",
            relevant_document_ids=["doc-1", "doc-2"],
        )
        d = case.to_dict()
        assert d["case_id"] == "test-002"
        assert d["category"] == CaseCategory.MULTI_DOC
        assert d["relevant_document_ids"] == ["doc-1", "doc-2"]

    def test_case_defaults(self):
        case = EvaluationCase(
            case_id="test-003",
            category=CaseCategory.UNAUTHORIZED_ACCESS,
            question="Secret?",
        )
        assert case.expected_citations == []
        assert case.expected_authorization_outcome == "authorized"
        assert case.expected_sources == []
        assert case.ground_truth_available is True


class TestDatasetSchemaValidation:
    def test_invalid_case_missing_required_fields_raises(self, tmp_path):
        from evaluation.dataset import load_dataset_from_json, _HAS_JSONSCHEMA
        if not _HAS_JSONSCHEMA:
            pytest.skip("jsonschema not installed")
        bad = tmp_path / "bad.json"
        bad.write_text('{"dataset_version":"1.0.0","name":"x","description":"y","cases":[{"case_id":"c1"}]}', encoding="utf-8")
        import jsonschema
        with pytest.raises(jsonschema.ValidationError):
            load_dataset_from_json(bad)

    def test_duplicate_case_ids_detectable(self):
        ds = build_dataset()
        ids = [c.case_id for c in ds.cases]
        assert len(ids) == len(set(ids))


class TestEvaluationDataset:
    def test_dataset_creation(self):
        ds = EvaluationDataset(
            name="test-ds",
            description="Test dataset",
        )
        assert ds.name == "test-ds"
        assert len(ds.cases) == 0

    def test_add_case(self):
        ds = EvaluationDataset(name="test", description="desc")
        case = EvaluationCase(
            case_id="c1",
            category=CaseCategory.SINGLE_DOC_FACTUAL,
            question="Q?",
        )
        ds.add_case(case)
        assert len(ds.cases) == 1

    def test_get_cases_by_category(self):
        ds = EvaluationDataset(name="test", description="desc")
        ds.add_case(EvaluationCase(
            case_id="c1", category=CaseCategory.SINGLE_DOC_FACTUAL, question="Q1?"
        ))
        ds.add_case(EvaluationCase(
            case_id="c2", category=CaseCategory.MULTI_DOC, question="Q2?"
        ))
        factual = ds.get_cases_by_category(CaseCategory.SINGLE_DOC_FACTUAL)
        assert len(factual) == 1
        assert factual[0].case_id == "c1"

    def test_category_summary(self):
        ds = EvaluationDataset(name="test", description="desc")
        ds.add_case(EvaluationCase(
            case_id="c1", category=CaseCategory.SINGLE_DOC_FACTUAL, question="Q1?"
        ))
        ds.add_case(EvaluationCase(
            case_id="c2", category=CaseCategory.MULTI_DOC, question="Q2?"
        ))
        ds.add_case(EvaluationCase(
            case_id="c3", category=CaseCategory.SINGLE_DOC_FACTUAL, question="Q3?"
        ))
        summary = ds.category_summary()
        assert summary[CaseCategory.SINGLE_DOC_FACTUAL] == 2
        assert summary[CaseCategory.MULTI_DOC] == 1

    def test_to_dict(self):
        ds = EvaluationDataset(name="test-ds", description="desc")
        case = EvaluationCase(
            case_id="c1",
            category=CaseCategory.SINGLE_DOC_FACTUAL,
            question="Q?",
            relevant_document_ids=["doc-1"],
        )
        ds.add_case(case)
        d = ds.to_dict()
        assert d["name"] == "test-ds"
        assert d["case_count"] == 1
        assert len(d["cases"]) == 1


class TestBuildDataset:
    def test_schema_validation_runs_when_jsonschema_available(self, monkeypatch):
        import evaluation.dataset as dsmod
        if not dsmod._HAS_JSONSCHEMA:
            pytest.skip("jsonschema not installed in this environment")
        # should not raise for bundled dataset
        ds = dsmod.build_dataset()
        assert len(ds.cases) == 14

    def test_build_dataset_returns_dataset(self):
        ds = build_dataset()
        assert isinstance(ds, EvaluationDataset)
        assert ds.name == "kms_rag_evaluation_dataset"
        assert len(ds.cases) > 0

    def test_dataset_has_all_categories(self):
        ds = build_dataset()
        categories = ds.category_summary()
        expected_categories = {
            CaseCategory.SINGLE_DOC_FACTUAL,
            CaseCategory.MULTI_CHUNK,
            CaseCategory.MULTI_DOC,
            CaseCategory.SEMANTIC_PARAPHRASED,
            CaseCategory.NUMERICAL_REASONING,
            CaseCategory.INSUFFICIENT_CONTEXT,
            CaseCategory.NO_RELEVANT_DOCS,
            CaseCategory.AMBIGUOUS,
            CaseCategory.CROSS_ORG_SHARED,
            CaseCategory.UNAUTHORIZED_ACCESS,
            CaseCategory.REVOKED_PERMISSION,
            CaseCategory.DELETED_DOCUMENT,
        }
        for cat in expected_categories:
            assert cat in categories, f"Missing category: {cat}"

    def test_dataset_has_minimum_cases(self):
        ds = build_dataset()
        assert len(ds.cases) >= 10
        assert len(ds.cases) == 14

    def test_corpus_fixtures_use_evidence_not_guessed_chunk_ids(self):
        ds = build_dataset()
        multi_chunk_case = next(
            case for case in ds.cases if case.case_id == "kms-eval-003"
        )
        assert multi_chunk_case.fixture_document_names == [
            "focus-practices.txt"
        ]
        assert len(multi_chunk_case.relevant_chunk_refs) == 2
        assert all(
            ref.get("evidence_text")
            for ref in multi_chunk_case.relevant_chunk_refs
        )

    def test_ground_truth_notes_exist(self):
        ds = build_dataset()
        assert ds.ground_truth_notes
        assert len(ds.ground_truth_notes) > 0

    def test_cases_have_required_fields(self):
        ds = build_dataset()
        for case in ds.cases:
            assert case.case_id
            assert case.category
            assert case.question
            assert case.user_id
            assert case.organization_id
            assert case.user_role

    def test_all_cases_have_consistent_retrieval_metadata(self):
        ds = build_dataset()
        assert len({case.case_id for case in ds.cases}) == 14
        for case in ds.cases:
            assert case.expected_retrieval_count is not None, case.case_id
            if case.expected_authorization_outcome == "denied":
                assert case.expected_retrieval_count == 0, case.case_id
            elif case.relevant_chunk_ids:
                assert case.expected_retrieval_count <= len(case.relevant_chunk_ids)
            else:
                assert case.expected_retrieval_count == 0
