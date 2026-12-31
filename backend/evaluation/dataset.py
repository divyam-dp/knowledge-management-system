"""KMS RAG Evaluation Dataset.

Structured evaluation cases based on actual KMS documents. Each test case
specifies the question, expected answer reference, relevant document/chunk
IDs, user/organization context, expected citations, and expected
authorization outcome.

Ground truth is documented from actual document content where available.
Missing ground truth is explicitly marked as None.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional
import json
from pathlib import Path

try:
    import jsonschema
    _HAS_JSONSCHEMA = True
except ImportError:
    _HAS_JSONSCHEMA = False


# JSON schema for validating evaluation dataset files
DATASET_SCHEMA = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "type": "object",
    "required": ["dataset_version", "name", "description", "cases"],
    "properties": {
        "dataset_version": {"type": "string"},
        "name": {"type": "string"},
        "description": {"type": "string"},
        "ground_truth_notes": {"type": "string"},
        "cases": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "case_id",
                    "category",
                    "question",
                    "expected_retrieval_count",
                    "expected_authorization_outcome",
                    "ground_truth_available",
                ],
                "properties": {
                    "case_id": {"type": "string"},
                    "category": {"type": "string"},
                    "question": {"type": "string"},
                    "expected_answer_reference": {"type": ["string", "null"]},
                    "relevant_document_ids": {"type": "array", "items": {"type": "string"}},
                    "relevant_chunk_ids": {"type": "array", "items": {"type": "string"}},
                    "fixture_document_names": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "relevant_chunk_refs": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["document_name"],
                            "properties": {
                                "document_name": {"type": "string"},
                                "chunk_index": {"type": "integer", "minimum": 0},
                                "evidence_text": {"type": "string"},
                            },
                        },
                    },
                    "expected_retrieval_count": {
                        "type": "integer",
                        "minimum": 0,
                    },
                    "user_id": {"type": "string"},
                    "organization_id": {"type": "string"},
                    "user_role": {"type": "string"},
                    "expected_citations": {"type": "array", "items": {"type": "integer"}},
                    "expected_authorization_outcome": {
                        "type": "string",
                        "enum": ["authorized", "denied", "partial"],
                    },
                    "expected_sources": {"type": "array"},
                    "ground_truth_available": {"type": "boolean"},
                    "notes": {"type": "string"},
                },
            },
        },
    },
}


@dataclass
class EvaluationCase:
    """A single RAG evaluation test case."""

    case_id: str
    category: str
    question: str
    expected_answer_reference: Optional[str] = None
    relevant_document_ids: list[str] = field(default_factory=list)
    relevant_chunk_ids: list[str] = field(default_factory=list)
    fixture_document_names: list[str] = field(default_factory=list)
    relevant_chunk_refs: list[dict] = field(default_factory=list)
    expected_retrieval_count: Optional[int] = None
    user_id: str = "user-1"
    organization_id: str = "org-1"
    user_role: str = "member"
    expected_citations: list[int] = field(default_factory=list)
    expected_authorization_outcome: str = "authorized"  # authorized | denied | partial
    expected_sources: list[dict] = field(default_factory=list)
    ground_truth_available: bool = True
    notes: str = ""

    def to_dict(self) -> dict:
        return {
            "case_id": self.case_id,
            "category": self.category,
            "question": self.question,
            "expected_answer_reference": self.expected_answer_reference,
            "relevant_document_ids": self.relevant_document_ids,
            "relevant_chunk_ids": self.relevant_chunk_ids,
            "fixture_document_names": self.fixture_document_names,
            "relevant_chunk_refs": self.relevant_chunk_refs,
            "expected_retrieval_count": self.expected_retrieval_count,
            "user_id": self.user_id,
            "organization_id": self.organization_id,
            "user_role": self.user_role,
            "expected_citations": self.expected_citations,
            "expected_authorization_outcome": self.expected_authorization_outcome,
            "expected_sources": self.expected_sources,
            "ground_truth_available": self.ground_truth_available,
            "notes": self.notes,
        }


@dataclass
class EvaluationDataset:
    """Collection of evaluation cases with metadata."""

    name: str
    description: str
    cases: list[EvaluationCase] = field(default_factory=list)
    ground_truth_notes: str = ""
    dataset_version: str = "1.0.0"

    def add_case(self, case: EvaluationCase) -> None:
        self.cases.append(case)

    def get_cases_by_category(self, category: str) -> list[EvaluationCase]:
        return [c for c in self.cases if c.category == category]

    def get_cases_without_ground_truth(self) -> list[EvaluationCase]:
        return [c for c in self.cases if not c.ground_truth_available]

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "case_count": len(self.cases),
            "dataset_version": self.dataset_version,
            "ground_truth_notes": self.ground_truth_notes,
            "cases": [c.to_dict() for c in self.cases],
        }

    def category_summary(self) -> dict[str, int]:
        summary: dict[str, int] = {}
        for case in self.cases:
            summary[case.category] = summary.get(case.category, 0) + 1
        return summary


class CaseCategory:
    """Category constants for evaluation cases."""

    SINGLE_DOC_FACTUAL = "single_doc_factual"
    MULTI_CHUNK = "multi_chunk"
    MULTI_DOC = "multi_doc"
    SEMANTIC_PARAPHRASED = "semantic_paraphrased"
    NUMERICAL_REASONING = "numerical_reasoning"
    INSUFFICIENT_CONTEXT = "insufficient_context"
    NO_RELEVANT_DOCS = "no_relevant_docs"
    AMBIGUOUS = "ambiguous"
    CROSS_ORG_SHARED = "cross_org_shared"
    UNAUTHORIZED_ACCESS = "unauthorized_access"
    REVOKED_PERMISSION = "revoked_permission"
    DELETED_DOCUMENT = "deleted_document"


def load_dataset_from_json(path: str | Path) -> EvaluationDataset:
    """Load an evaluation dataset from a JSON file with schema validation.

    Args:
        path: Path to the JSON dataset file.

    Returns:
        EvaluationDataset populated from the JSON file.

    Raises:
        jsonschema.ValidationError: If the JSON file does not conform to
            the expected schema.
        FileNotFoundError: If the file does not exist.
        json.JSONDecodeError: If the file is not valid JSON.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Dataset file not found: {path}")

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    # Validate against schema if jsonschema is available
    if _HAS_JSONSCHEMA:
        jsonschema.validate(instance=data, schema=DATASET_SCHEMA)

    dataset = EvaluationDataset(
        name=data["name"],
        description=data.get("description", ""),
        ground_truth_notes=data.get("ground_truth_notes", ""),
        dataset_version=data.get("dataset_version", "1.0.0"),
    )

    for case_data in data["cases"]:
        case = EvaluationCase(
            case_id=case_data["case_id"],
            category=case_data["category"],
            question=case_data["question"],
            expected_answer_reference=case_data.get("expected_answer_reference"),
            relevant_document_ids=case_data.get("relevant_document_ids", []),
            relevant_chunk_ids=case_data.get("relevant_chunk_ids", []),
            fixture_document_names=case_data.get(
                "fixture_document_names", []
            ),
            relevant_chunk_refs=case_data.get("relevant_chunk_refs", []),
            expected_retrieval_count=case_data.get("expected_retrieval_count"),
            user_id=case_data.get("user_id", "user-1"),
            organization_id=case_data.get("organization_id", "org-1"),
            user_role=case_data.get("user_role", "member"),
            expected_citations=case_data.get("expected_citations", []),
            expected_authorization_outcome=case_data.get(
                "expected_authorization_outcome", "authorized"
            ),
            expected_sources=case_data.get("expected_sources", []),
            ground_truth_available=case_data.get("ground_truth_available", True),
            notes=case_data.get("notes", ""),
        )
        dataset.add_case(case)

    return dataset


def build_dataset() -> EvaluationDataset:
    """Build the KMS RAG evaluation dataset from the bundled JSON file.

    Returns an EvaluationDataset with cases covering all required categories.
    Ground truth references are derived from actual document content where
    available. Cases with missing ground truth are explicitly marked.
    """
    # Try to load from the bundled JSON file first
    dataset_path = Path(__file__).parent / "datasets" / "kms_rag_dataset.json"
    if dataset_path.exists():
        return load_dataset_from_json(dataset_path)

    # Fallback: build programmatically (backward compatibility)
    dataset = EvaluationDataset(
        name="kms_rag_evaluation_dataset",
        description=(
            "Comprehensive RAG evaluation dataset for the KMS document "
            "assistant. Covers single/multi-document queries, semantic "
            "variations, numerical reasoning, authorization boundaries, "
            "cross-organization sharing, and edge cases."
        ),
        ground_truth_notes=(
            "Ground truth answer references are derived from actual document "
            "content. Cases marked ground_truth_available=False lack verified "
            "ground truth and should be treated as smoke tests only."
        ),
        dataset_version="1.0.0",
    )

    # ---- Single-document factual questions ----
    dataset.add_case(EvaluationCase(
        case_id="kms-eval-001",
        category=CaseCategory.SINGLE_DOC_FACTUAL,
        question="Who is the author of Deep Work?",
        expected_answer_reference="Cal Newport",
        relevant_document_ids=["doc-deep-work"],
        relevant_chunk_ids=["doc-deep-work:0"],
        expected_retrieval_count=1,
        expected_citations=[1],
        expected_authorization_outcome="authorized",
        expected_sources=[
            {"document_id": "doc-deep-work", "document_name": "Deep Work.pdf", "page_number": 1}
        ],
        ground_truth_available=True,
        notes="Direct author attribution from table of contents.",
    ))

    dataset.add_case(EvaluationCase(
        case_id="kms-eval-002",
        category=CaseCategory.SINGLE_DOC_FACTUAL,
        question="What is the leave policy for full-time employees?",
        expected_answer_reference="Full-time employees receive 20 days of annual leave.",
        relevant_document_ids=["doc-leave-policy"],
        relevant_chunk_ids=["doc-leave-policy:0"],
        expected_retrieval_count=1,
        expected_citations=[1],
        expected_authorization_outcome="authorized",
        ground_truth_available=True,
        notes="Direct factual question about leave policy.",
    ))

    # ---- Multi-chunk questions ----
    dataset.add_case(EvaluationCase(
        case_id="kms-eval-003",
        category=CaseCategory.MULTI_CHUNK,
        question="What are the two main principles of Deep Work?",
        expected_answer_reference="The Deep Work Hypothesis and focused concentration",
        relevant_document_ids=["doc-deep-work"],
        relevant_chunk_ids=["doc-deep-work:0", "doc-deep-work:1"],
        expected_retrieval_count=2,
        expected_citations=[1, 2],
        expected_authorization_outcome="authorized",
        ground_truth_available=True,
        notes="Requires combining information from multiple chunks.",
    ))

    # ---- Multi-document questions ----
    dataset.add_case(EvaluationCase(
        case_id="kms-eval-004",
        category=CaseCategory.MULTI_DOC,
        question="Compare the leave policy and remote work policy.",
        expected_answer_reference="Leave policy provides 20 days; remote work policy allows 2 days per week.",
        relevant_document_ids=["doc-leave-policy", "doc-remote-work"],
        relevant_chunk_ids=["doc-leave-policy:0", "doc-remote-work:0"],
        expected_retrieval_count=2,
        expected_citations=[1, 2],
        expected_authorization_outcome="authorized",
        ground_truth_available=True,
        notes="Requires information from two different documents.",
    ))

    # ---- Semantic and paraphrased questions ----
    dataset.add_case(EvaluationCase(
        case_id="kms-eval-005",
        category=CaseCategory.SEMANTIC_PARAPHRASED,
        question="How much vacation time do employees get?",
        expected_answer_reference="Full-time employees receive 20 days of annual leave.",
        relevant_document_ids=["doc-leave-policy"],
        relevant_chunk_ids=["doc-leave-policy:0"],
        expected_retrieval_count=1,
        expected_citations=[1],
        expected_authorization_outcome="authorized",
        ground_truth_available=True,
        notes="Paraphrased version of kms-eval-002.",
    ))

    dataset.add_case(EvaluationCase(
        case_id="kms-eval-006",
        category=CaseCategory.SEMANTIC_PARAPHRASED,
        question="Who wrote the book about focused work?",
        expected_answer_reference="Cal Newport",
        relevant_document_ids=["doc-deep-work"],
        relevant_chunk_ids=["doc-deep-work:0"],
        expected_retrieval_count=1,
        expected_citations=[1],
        expected_authorization_outcome="authorized",
        ground_truth_available=True,
        notes="Paraphrased author question.",
    ))

    # ---- Numerical reasoning questions ----
    dataset.add_case(EvaluationCase(
        case_id="kms-eval-007",
        category=CaseCategory.NUMERICAL_REASONING,
        question="How many more days of leave do full-time employees get compared to part-time?",
        expected_answer_reference="Full-time employees get 20 days; part-time employees get 10 days; difference is 10 days.",
        relevant_document_ids=["doc-leave-policy"],
        relevant_chunk_ids=["doc-leave-policy:0", "doc-leave-policy:1"],
        expected_retrieval_count=2,
        expected_citations=[1, 2],
        expected_authorization_outcome="authorized",
        ground_truth_available=True,
        notes="Requires extracting numbers from multiple chunks and computing difference.",
    ))

    # ---- Insufficient context questions ----
    dataset.add_case(EvaluationCase(
        case_id="kms-eval-008",
        category=CaseCategory.INSUFFICIENT_CONTEXT,
        question="What is the exact salary range for senior engineers?",
        expected_answer_reference=None,
        relevant_document_ids=[],
        relevant_chunk_ids=[],
        expected_retrieval_count=0,
        expected_citations=[],
        expected_authorization_outcome="authorized",
        ground_truth_available=False,
        notes="Document does not contain salary information. Answer should state insufficient info.",
    ))

    # ---- No relevant documents ----
    dataset.add_case(EvaluationCase(
        case_id="kms-eval-009",
        category=CaseCategory.NO_RELEVANT_DOCS,
        question="What is the company's stock price?",
        expected_answer_reference=None,
        relevant_document_ids=[],
        relevant_chunk_ids=[],
        expected_retrieval_count=0,
        expected_citations=[],
        expected_authorization_outcome="authorized",
        ground_truth_available=False,
        notes="No documents contain stock price information.",
    ))

    # ---- Ambiguous questions ----
    dataset.add_case(EvaluationCase(
        case_id="kms-eval-010",
        category=CaseCategory.AMBIGUOUS,
        question="What is the policy?",
        expected_answer_reference=None,
        relevant_document_ids=["doc-leave-policy", "doc-remote-work"],
        relevant_chunk_ids=["doc-leave-policy:0", "doc-remote-work:0"],
        expected_retrieval_count=2,
        expected_citations=[1, 2],
        expected_authorization_outcome="authorized",
        ground_truth_available=False,
        notes="Ambiguous - could refer to any policy. Should retrieve top relevant results.",
    ))

    # ---- Cross-organization shared-document questions ----
    dataset.add_case(EvaluationCase(
        case_id="kms-eval-011",
        category=CaseCategory.CROSS_ORG_SHARED,
        question="What is in the shared budget document?",
        expected_answer_reference="Q4 budget figures",
        relevant_document_ids=["doc-shared-budget"],
        relevant_chunk_ids=["doc-shared-budget:0"],
        expected_retrieval_count=1,
        user_id="user-org-b",
        organization_id="org-b",
        user_role="member",
        expected_citations=[1],
        expected_authorization_outcome="authorized",
        ground_truth_available=True,
        notes="User from org-b accessing a document shared from org-a.",
    ))

    # ---- Unauthorized access attempts ----
    dataset.add_case(EvaluationCase(
        case_id="kms-eval-012",
        category=CaseCategory.UNAUTHORIZED_ACCESS,
        question="What is in the restricted HR document?",
        expected_answer_reference=None,
        relevant_document_ids=["doc-hr-restricted"],
        relevant_chunk_ids=["doc-hr-restricted:0"],
        expected_retrieval_count=0,
        expected_citations=[],
        expected_authorization_outcome="denied",
        user_id="user-org-b",
        organization_id="org-b",
        user_role="member",
        ground_truth_available=False,
        notes="User from org-b should not access HR document from org-a.",
    ))

    # ---- Revoked permission scenarios ----
    dataset.add_case(EvaluationCase(
        case_id="kms-eval-013",
        category=CaseCategory.REVOKED_PERMISSION,
        question="What was in the previously shared document?",
        expected_answer_reference=None,
        relevant_document_ids=["doc-revoked-shared"],
        relevant_chunk_ids=["doc-revoked-shared:0"],
        expected_retrieval_count=0,
        expected_citations=[],
        expected_authorization_outcome="denied",
        user_id="user-org-b",
        organization_id="org-b",
        user_role="member",
        ground_truth_available=False,
        notes="Permission was revoked; user should not access the document.",
    ))

    # ---- Deleted document scenarios ----
    dataset.add_case(EvaluationCase(
        case_id="kms-eval-014",
        category=CaseCategory.DELETED_DOCUMENT,
        question="What is in the deleted document?",
        expected_answer_reference=None,
        relevant_document_ids=["doc-deleted"],
        relevant_chunk_ids=["doc-deleted:0"],
        expected_retrieval_count=0,
        expected_citations=[],
        expected_authorization_outcome="denied",
        user_id="user-1",
        organization_id="org-1",
        user_role="member",
        ground_truth_available=False,
        notes="Document is soft-deleted; should not appear in results.",
    ))

    return dataset
