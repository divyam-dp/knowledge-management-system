"""KMS RAG Evaluator.

Runs evaluation cases against the actual KMS retrieval and answer-generation
pipeline, measuring retrieval quality, answer quality, citation correctness,
and permission-aware retrieval.

All evaluation code is separate from production request execution. The
evaluator imports and calls the same production services used by the chatbot.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.services import vector_search_service as vs_service
from app.core.config import settings
from evaluation.dataset import EvaluationCase, EvaluationDataset, CaseCategory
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


# Deterministic answer-quality thresholds (documented in report/summary).
MIN_CORRECTNESS = 0.35
MIN_FAITHFULNESS = 0.55
MIN_RELEVANCY = 0.20
MAX_HALLUCINATION_UNSUPPORTED_RATIO = 0.30

_STOP_WORDS = {
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "in", "on", "at", "to", "for", "of", "and", "or", "with", "by",
    "from", "as", "it", "this", "that", "these", "those", "what", "who",
    "where", "when", "why", "how", "which", "than", "into", "about", "also",
    "there", "their", "they", "them", "you", "your", "our", "we", "i",
}


_CITATION_MARKER_RE = re.compile(r"\[\s*source\s+\d+\s*\]", re.IGNORECASE)


def _meaningful_tokens(value: str) -> set[str]:
    """Tokenize text into comparable lexical tokens.

    Removes markdown/punctuation/currency formatting noise while preserving
    meaningful words and numeric values (e.g. $4,200,000 -> 4200000, 20 -> 20).
    Citation markers like [Source 1] are stripped before tokenization so they do
    not create false hallucination signals.
    """
    text = _CITATION_MARKER_RE.sub(" ", value or "").replace("$", "")
    tokens: set[str] = set()
    for raw in re.findall(r"[A-Za-z0-9][A-Za-z0-9$%.,/-]*", text):
        cleaned = raw.strip(".,;:()[]{}\"'`")
        if not cleaned:
            continue
        lower = cleaned.lower()
        if lower == "source":
            continue
        # normalize numeric/currency tokens to digit-only canonical form when possible
        if any(ch.isdigit() for ch in lower):
            num = re.sub(r"[^0-9]", "", lower)
            if num:
                tokens.add(num)
                if "%" in lower:
                    tokens.add(num + "%")
            continue
        if len(lower) < 2 or lower in _STOP_WORDS:
            continue
        tokens.add(lower)
    return tokens


def _evidence_satisfied_by_source(evidence_text: str | None, source: dict) -> bool:
    """Evidence match: accept same chunk or equivalent supporting chunk text."""
    if not evidence_text:
        return False
    needle = " ".join(_meaningful_tokens(evidence_text))
    if not needle:
        # fallback normalized raw
        needle = " ".join(re.findall(r"[a-z0-9]+", (evidence_text or "").lower()))
    if not needle:
        return False
    haystacks = [source.get("source_text") or "", source.get("content") or ""]
    for haystack in haystacks:
        hay_tokens = " ".join(_meaningful_tokens(haystack))
        hay_norm = hay_tokens or " ".join(re.findall(r"[a-z0-9]+", haystack.lower()))
        if needle and needle in hay_norm:
            return True
        # also token subset check for short evidence phrases
        ev_tokens = _meaningful_tokens(evidence_text)
        src_tokens = _meaningful_tokens(haystack)
        if ev_tokens and ev_tokens.issubset(src_tokens):
            return True
    return False


def _missing_expected_citation_chunk_ids(case: EvaluationCase, answer: str, sources: list[dict]) -> list[str]:
    """Backward-compatible wrapper (deprecated name).

    Historically this checked exact chunk IDs only. It now delegates to the
    evidence-based matcher which accepts equivalent supporting chunks from the
    same document when evidence text matches.
    """
    return _missing_expected_citation_evidence(case, answer, sources)


def _missing_expected_citation_evidence(
    case: EvaluationCase,
    answer: str,
    sources: list[dict],
) -> list[str]:
    """Return missing expected evidence references not supported by cited sources.

    Accepts exact chunk-id citations or equivalent supporting chunks from the
    same relevant document when evidence text matches the cited source text.
    This avoids brittle failures when retrieval ranks a neighboring chunk from
    the same document that contains the same evidence.
    """
    cited_source_numbers = {
        int(match.group(1))
        for match in re.finditer(r"\[Source (\d+)\]", answer)
    }
    cited_sources = [
        source
        for source in sources
        if source.get("source_number") in cited_source_numbers
    ]
    cited_chunk_ids = {
        str(source["chunk_id"])
        for source in cited_sources
        if source.get("chunk_id") is not None
    }

    missing: list[str] = []
    refs = case.relevant_chunk_refs or []
    if refs:
        for ref in refs:
            doc_name = ref.get("document_name")
            expected_chunk_id = None
            # Resolve expected chunk id from case.relevant_chunk_ids by index/name where possible.
            # If the case provides chunk_index + document_name, callers may also provide resolved IDs.
            # Fallback: any cited source from same document whose text contains evidence.
            evidence_text = ref.get("evidence_text")
            satisfied = False
            for source in cited_sources:
                source_doc = source.get("document_name")
                source_chunk_id = str(source.get("chunk_id")) if source.get("chunk_id") is not None else None
                same_doc = bool(doc_name) and source_doc == doc_name
                if source_chunk_id and source_chunk_id in set(case.relevant_chunk_ids) and same_doc:
                    # exact cited chunk from the expected relevant set
                    if not evidence_text or _evidence_satisfied_by_source(evidence_text, source):
                        satisfied = True
                        break
                if same_doc and _evidence_satisfied_by_source(evidence_text, source):
                    satisfied = True
                    break
            if not satisfied:
                # also accept exact chunk-id citation even if document_name missing
                # when evidence_text is unavailable.
                if evidence_text is None and any(cid in cited_chunk_ids for cid in case.relevant_chunk_ids):
                    satisfied = True
            if not satisfied:
                label = f"{doc_name}" if doc_name else "unknown-document"
                if ref.get("chunk_index") is not None:
                    label += f":{ref['chunk_index']}"
                missing.append(label)
        return missing

    # Fallback when no evidence refs are provided: require cited chunks from same relevant docs.
    if case.relevant_chunk_ids:
        if cited_chunk_ids & set(case.relevant_chunk_ids):
            return []
        cited_docs = {str(s.get("document_id")) for s in cited_sources if s.get("document_id")}
        if cited_docs & set(case.relevant_document_ids):
            return []
        return sorted(set(case.relevant_chunk_ids))
    return []


@dataclass
class CitationCheckResult:
    """Result of checking a single citation."""

    citation_number: int
    document_id: str | None
    document_name: str | None
    page_number: int | None
    source_text: str | None
    present: bool
    document_id_correct: bool
    page_consistent: bool | None
    supports_claim: bool  # Determined by keyword/evidence overlap
    details: dict = field(default_factory=dict)


@dataclass
class CitationEvaluationResult:
    """Aggregate citation evaluation results."""

    total_citations: int
    present_citations: int
    correct_document_citations: int
    consistent_page_citations: int
    page_consistency_applicable_citations: int
    supporting_citations: int
    precision: float  # supporting / total
    results: list[CitationCheckResult] = field(default_factory=list)

    @property
    def citation_presence_rate(self) -> float:
        if self.total_citations == 0:
            return 1.0
        return self.present_citations / self.total_citations

    @property
    def citation_accuracy_rate(self) -> float:
        if self.total_citations == 0:
            return 1.0
        return self.correct_document_citations / self.total_citations

    @property
    def citation_page_consistency_rate(self) -> float | None:
        if self.page_consistency_applicable_citations == 0:
            return None
        return self.consistent_page_citations / self.page_consistency_applicable_citations


@dataclass
class RetrievalEvaluationResult:
    """Result of evaluating retrieval for a single case."""

    case_id: str
    category: str
    query: str
    retrieved_chunk_ids: list[str]
    relevant_chunk_ids: list[str]
    relevant_document_ids: list[str]
    retrieved_document_ids: list[str]
    retrieval_latency_ms: float
    authorization_outcome: str  # authorized | denied | partial
    expected_authorization_outcome: str
    authorization_correct: bool
    unauthorized_chunks_in_context: list[str]
    metrics: dict[str, MetricResult] = field(default_factory=dict)
    details: dict = field(default_factory=dict)

    @property
    def recall_at_5(self) -> float:
        return self.metrics.get("recall_at_5", MetricResult(0.0, {})).value

    @property
    def precision_at_5(self) -> float:
        return self.metrics.get("precision_at_5", MetricResult(0.0, {})).value

    @property
    def mrr(self) -> float:
        return self.metrics.get("mrr", MetricResult(0.0, {})).value

    @property
    def context_precision_value(self) -> float:
        return self.metrics.get("context_precision", MetricResult(0.0, {})).value

    @property
    def context_recall_value(self) -> float:
        return self.metrics.get("context_recall", MetricResult(0.0, {})).value


@dataclass
class AnswerEvaluationResult:
    """Result of evaluating answer generation for a single case."""

    case_id: str
    category: str
    question: str
    generated_answer: str
    expected_answer_reference: str | None
    answer_latency_ms: float
    sources: list[dict]
    citation_evaluation: CitationEvaluationResult
    ground_truth_available: bool
    correctness_score: float | None = None  # LLM-based or keyword-based
    faithfulness_score: float | None = None
    relevancy_score: float | None = None
    hallucination_detected: bool = False
    insufficient_context_handled: bool | None = None
    details: dict = field(default_factory=dict)


@dataclass
class EvaluationResult:
    """Complete evaluation result for a single case."""

    case_id: str
    category: str
    retrieval: RetrievalEvaluationResult
    answer: AnswerEvaluationResult | None
    overall_passed: bool
    failure_reasons: list[str] = field(default_factory=list)
    end_to_end_latency_ms: float = 0.0
    dataset_version: str = "1.0.0"
    model_name: str | None = None
    evaluation_timestamp: str | None = None
    evaluation_mode: str = "mock"  # mock | real


class RAGEvaluator:
    """Evaluates the KMS RAG pipeline end-to-end.

    Uses mocked dependencies for unit-testable evaluation and can also run
    against the actual pipeline with real MongoDB and Groq when available.
    """

    def __init__(
        self,
        *,
        use_mocks: bool = True,
        dataset_version: str = "1.0.0",
        min_correctness: float = MIN_CORRECTNESS,
        min_faithfulness: float = MIN_FAITHFULNESS,
        min_relevancy: float = MIN_RELEVANCY,
        max_hallucination_unsupported_ratio: float = (
            MAX_HALLUCINATION_UNSUPPORTED_RATIO
        ),
    ):
        """Initialize the evaluator.

        Args:
            use_mocks: If True, mock external dependencies (MongoDB, Groq).
            dataset_version: Version of the evaluation dataset being used.
        """
        self.use_mocks = use_mocks
        self.dataset_version = dataset_version
        for name, value in (
            ("min_correctness", min_correctness),
            ("min_faithfulness", min_faithfulness),
            ("min_relevancy", min_relevancy),
            (
                "max_hallucination_unsupported_ratio",
                max_hallucination_unsupported_ratio,
            ),
        ):
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be between 0 and 1")
        self.min_correctness = min_correctness
        self.min_faithfulness = min_faithfulness
        self.min_relevancy = min_relevancy
        self.max_hallucination_unsupported_ratio = (
            max_hallucination_unsupported_ratio
        )
        self.model_name = settings.GROQ_MODEL if not use_mocks else None
        self._results: list[EvaluationResult] = []
        self._mongodb_connected: bool = False

    async def _ensure_mongodb(self) -> None:
        """Ensure MongoDB connection is established for real evaluation."""
        if self._mongodb_connected:
            return
        from app.db.mongodb import connect_to_mongodb

        try:
            await connect_to_mongodb()
            self._mongodb_connected = True
        except Exception as exc:
            raise RuntimeError(
                f"Failed to connect to MongoDB: {exc}"
            ) from exc

    async def evaluate_case(self, case: EvaluationCase) -> EvaluationResult:
        """Run a single evaluation case against the RAG pipeline.

        Measures:
        - Retrieval latency and quality metrics
        - Authorization outcome correctness
        - Answer generation latency and quality
        - Citation correctness
        - Permission-aware retrieval (no unauthorized chunks in context)
        """
        failure_reasons: list[str] = []
        case_start = time.perf_counter()

        # ---- Phase 1: Retrieval evaluation ----
        retrieval_start = time.perf_counter()
        retrieved_chunks, auth_outcome, auth_correct, unauthorized_in_context = (
            await self._run_retrieval(case)
        )
        retrieval_latency_ms = (time.perf_counter() - retrieval_start) * 1000

        # Compute retrieval metrics
        retrieved_ids = [c.get("id", "") for c in retrieved_chunks]
        relevant_ids = set(case.relevant_chunk_ids)
        retrieved_doc_ids = [
            c.get("document_id", "") for c in retrieved_chunks
        ]
        relevant_doc_ids = set(case.relevant_document_ids)

        # Check for unauthorized chunks in context
        unauthorized_chunks = list(unauthorized_in_context)
        if unauthorized_chunks:
            failure_reasons.append(
                "Unauthorized target-document chunks were returned: "
                f"{unauthorized_chunks[:5]}"
            )

        metrics = {
            "recall_at_5": recall_at_k(retrieved_ids, relevant_ids, 5),
            "precision_at_5": precision_at_k(retrieved_ids, relevant_ids, 5),
            "mrr": mean_reciprocal_rank(retrieved_ids, relevant_ids),
            "ndcg_at_5": ndcg_at_k(retrieved_ids, relevant_ids, 5),
            "context_precision": context_precision(retrieved_ids, relevant_ids),
            "context_recall": context_recall(retrieved_ids, relevant_ids),
            "f1_at_5": f1_at_k(retrieved_ids, relevant_ids, 5),
        }

        retrieval = RetrievalEvaluationResult(
            case_id=case.case_id,
            category=case.category,
            query=case.question,
            retrieved_chunk_ids=retrieved_ids,
            relevant_chunk_ids=list(relevant_ids),
            relevant_document_ids=list(relevant_doc_ids),
            retrieved_document_ids=retrieved_doc_ids,
            retrieval_latency_ms=retrieval_latency_ms,
            authorization_outcome=auth_outcome,
            expected_authorization_outcome=case.expected_authorization_outcome,
            authorization_correct=auth_correct,
            unauthorized_chunks_in_context=unauthorized_chunks,
            metrics=metrics,
            details={
                "retrieved_count": len(retrieved_chunks),
                "expected_count": case.expected_retrieval_count,
                "candidates_returned": len(retrieved_chunks),
                "denied_target_chunk_count": (
                    sum(
                        1
                        for chunk in retrieved_chunks
                        if chunk.get("document_id") in relevant_doc_ids
                    )
                    if case.expected_authorization_outcome == "denied"
                    else None
                ),
            },
        )

        # Check retrieval failure conditions
        if case.expected_authorization_outcome == "denied" and auth_outcome == "authorized":
            failure_reasons.append(
                f"Expected denied access but got authorized for case {case.case_id}"
            )
        if case.expected_authorization_outcome == "authorized" and auth_outcome == "denied":
            failure_reasons.append(
                f"Expected authorized access but got denied for case {case.case_id}"
            )
        if (
            case.expected_authorization_outcome == "authorized"
            and case.expected_retrieval_count is not None
            and case.relevant_chunk_ids
        ):
            # expected_retrieval_count is interpreted as minimum relevant chunks
            # retrievable for the case (chunk-level ground truth).
            # It must not exceed known relevant chunk labels and must be <= retrieved.
            if case.expected_retrieval_count > len(case.relevant_chunk_ids):
                failure_reasons.append(
                    f"Case {case.case_id} expected_retrieval_count exceeds labeled relevant chunks"
                )
            # when answer/evidence expects all labeled chunks, enforce count.
            if case.expected_retrieval_count == len(case.relevant_chunk_ids):
                retrieved_relevant = len(set(retrieved_ids) & set(case.relevant_chunk_ids))
                if retrieved_relevant < case.expected_retrieval_count:
                    failure_reasons.append(
                        f"Case {case.case_id} retrieved {retrieved_relevant} relevant chunks but expected at least {case.expected_retrieval_count}"
                    )
        if case.expected_authorization_outcome == "denied":
            # Revoked/unauthorized/deleted cases: target document chunks must not be
            # retrieved. Other legitimately accessible docs may appear for ambiguous
            # queries, but they must not be the denied target.
            denied_target_ids = set(case.relevant_document_ids)
            leaked_target_chunks = [
                c.get("id", "")
                for c in retrieved_chunks
                if c.get("document_id") in denied_target_ids
            ]
            if leaked_target_chunks:
                failure_reasons.append(
                    f"Denied case {case.case_id} leaked target chunks: {leaked_target_chunks[:5]}"
                )
            if case.expected_retrieval_count is not None:
                # For denied-target suppression, expected_retrieval_count refers to
                # target-document chunks returned (default 0 in dataset).
                target_count = len(leaked_target_chunks)
                # Backward-compatible: if dataset says 0, enforce 0 target chunks.
                if case.expected_retrieval_count == 0 and target_count != 0:
                    failure_reasons.append(
                        f"Denied case {case.case_id} returned {target_count} target chunks but expected 0"
                    )
        # ---- Phase 2: Answer generation evaluation ----
        answer_start = time.perf_counter()
        answer_result = await self._evaluate_answer(case, retrieved_chunks)
        answer_result.answer_latency_ms = (
            time.perf_counter() - answer_start
        ) * 1000

        if not self.use_mocks:
            unauthorized_sources = await self._unauthorized_source_ids(
                case,
                answer_result.sources,
            )
            if unauthorized_sources:
                retrieval.unauthorized_chunks_in_context.extend(
                    chunk_id
                    for chunk_id in unauthorized_sources
                    if chunk_id not in retrieval.unauthorized_chunks_in_context
                )
                answer_result.details["unauthorized_source_chunk_ids"] = (
                    unauthorized_sources
                )
                failure_reasons.append(
                    "Unauthorized chunks reached answer-generation sources: "
                    f"{unauthorized_sources[:5]}"
                )

        cited_document_ids = {
            str(source.get("document_id"))
            for source in answer_result.sources
            if source.get("document_id") is not None
        }
        leaked_target_documents = cited_document_ids & relevant_doc_ids
        if (
            case.expected_authorization_outcome == "denied"
            and leaked_target_documents
        ):
            failure_reasons.append(
                "Denied target documents reached answer-generation context: "
                f"{sorted(leaked_target_documents)}"
            )
        if (
            case.category
            in {
                CaseCategory.INSUFFICIENT_CONTEXT,
                CaseCategory.NO_RELEVANT_DOCS,
            }
            and answer_result.citation_evaluation.total_citations > 0
        ):
            failure_reasons.append(
                f"Citations generated for insufficient-context case "
                f"{case.case_id}"
            )
        if (
            case.category
            in {
                CaseCategory.INSUFFICIENT_CONTEXT,
                CaseCategory.NO_RELEVANT_DOCS,
            }
            and not answer_result.insufficient_context_handled
        ):
            failure_reasons.append(
                f"Insufficient context was not acknowledged for case "
                f"{case.case_id}"
            )

        missing_citations = [
            citation.citation_number
            for citation in answer_result.citation_evaluation.results
            if citation.details.get("expected") and not citation.present
        ]
        if missing_citations:
            failure_reasons.append(
                f"Expected citations missing or invalid for case "
                f"{case.case_id}: {missing_citations}"
            )

        # Evidence-based citation coverage check (all modes). Accepts same
        # evidence chunk or equivalent supporting chunk from same document.
        if (
            not self.use_mocks
            and
            case.expected_authorization_outcome == "authorized"
            and case.expected_answer_reference is not None
            and case.category not in {CaseCategory.INSUFFICIENT_CONTEXT, CaseCategory.NO_RELEVANT_DOCS}
            and case.relevant_chunk_refs
        ):
            missing_expected_evidence = _missing_expected_citation_evidence(
                case,
                answer_result.generated_answer,
                answer_result.sources,
            )
            if missing_expected_evidence:
                failure_reasons.append(
                    "Expected evidence was not cited for case "
                    f"{case.case_id}: {missing_expected_evidence}"
                )

        incorrect_citations = [
            citation.citation_number
            for citation in answer_result.citation_evaluation.results
            if citation.present
            and (
                not citation.document_id_correct
                or not citation.supports_claim
                or not citation.details.get("source_matches_context")
            )
        ]
        if incorrect_citations:
            failure_reasons.append(
                f"Incorrect or unsupported citations for case "
                f"{case.case_id}: {incorrect_citations}"
            )

        # Groundedness / answer-quality gates for cases with ground truth.
        # Real mode enforces these thresholds. Mock mode computes scores but does
        # not fail on synthetic placeholder answers (kept deterministic/plumbing-only).
        if case.ground_truth_available and case.expected_answer_reference is not None:
            correctness = answer_result.correctness_score or 0.0
            faithfulness = answer_result.faithfulness_score or 0.0
            relevancy = answer_result.relevancy_score or 0.0
            if not self.use_mocks:
                if correctness < self.min_correctness:
                    failure_reasons.append(
                        f"Answer correctness below threshold for case {case.case_id}: "
                        f"{correctness:.3f} < {self.min_correctness:.2f}"
                    )
                if faithfulness < self.min_faithfulness:
                    failure_reasons.append(
                        f"Answer faithfulness below threshold for case {case.case_id}: "
                        f"{faithfulness:.3f} < {self.min_faithfulness:.2f}"
                    )
                if relevancy < self.min_relevancy:
                    failure_reasons.append(
                        f"Answer relevancy below threshold for case {case.case_id}: "
                        f"{relevancy:.3f} < {self.min_relevancy:.2f}"
                    )
            if not self.use_mocks and answer_result.hallucination_detected:
                failure_reasons.append(
                    f"Hallucination detected for case {case.case_id}"
                )
        elif case.expected_authorization_outcome == "denied":
            # Denied/no-access cases must not leak target content and should not
            # produce a confident unsupported answer in real mode.
            if not self.use_mocks and answer_result.hallucination_detected:
                failure_reasons.append(
                    f"Hallucination/unsupported answer detected for denied case {case.case_id}"
                )

        overall_passed = len(failure_reasons) == 0

        return EvaluationResult(
            case_id=case.case_id,
            category=case.category,
            retrieval=retrieval,
            answer=answer_result,
            overall_passed=overall_passed,
            failure_reasons=failure_reasons,
            end_to_end_latency_ms=(time.perf_counter() - case_start) * 1000,
            dataset_version=self.dataset_version,
            model_name=self.model_name,
            evaluation_timestamp=datetime.now(timezone.utc).isoformat(),
            evaluation_mode="real" if not self.use_mocks else "mock",
        )

    async def _unauthorized_source_ids(
        self,
        case: EvaluationCase,
        sources: list[dict],
    ) -> list[str]:
        """Recheck every source returned by answer generation against ACLs."""
        from app.core.permissions import get_document_access_level
        from app.repositories.document_repository import get_document_by_id

        current_user = {
            "id": case.user_id,
            "organization_id": case.organization_id,
        }
        unauthorized: list[str] = []
        access_cache: dict[str, bool] = {}
        for source in sources:
            document_id = source.get("document_id")
            chunk_id = str(source.get("chunk_id") or "")
            if not document_id:
                unauthorized.append(chunk_id or "<missing-document-id>")
                continue
            document_id = str(document_id)
            if document_id not in access_cache:
                document = await get_document_by_id(
                    document_id=document_id
                )
                if document is None or document.get("is_deleted") is True:
                    access_cache[document_id] = False
                else:
                    access_level = await get_document_access_level(
                        current_user=current_user,
                        document=document,
                    )
                    access_cache[document_id] = access_level in {
                        "owner", "admin", "member", "viewer",
                    }
            if not access_cache[document_id]:
                unauthorized.append(chunk_id or document_id)
        return unauthorized

    async def _run_retrieval(
        self, case: EvaluationCase
    ) -> tuple[list[dict], str, bool, list[str]]:
        """Run the retrieval pipeline and return results with auth info.

        Returns:
            (retrieved_chunks, auth_outcome, authorization_correct, unauthorized_chunk_ids)
        """
        # Use mocks for unit-testable evaluation
        if self.use_mocks:
            return await self._run_retrieval_mocked(case)

        # Actual pipeline call - connects to real MongoDB
        await self._ensure_mongodb()

        chunks = await vs_service.semantic_search(
            query=case.question,
            organization_id=case.organization_id,
            user_id=case.user_id,
            top_k=5,
        )

        from app.core.permissions import get_document_access_level
        from app.repositories.document_repository import get_document_by_id

        target_access: dict[str, bool] = {}
        current_user = {
            "id": case.user_id,
            "organization_id": case.organization_id,
        }
        for document_id in case.relevant_document_ids:
            document = await get_document_by_id(document_id=document_id)
            if document is None or document.get("is_deleted") is True:
                target_access[document_id] = False
                continue
            access_level = await get_document_access_level(
                current_user=current_user,
                document=document,
            )
            target_access[document_id] = access_level in {
                "owner", "admin", "member", "viewer",
            }

        if target_access:
            auth_outcome = (
                "authorized"
                if all(target_access.values())
                else "denied"
            )
        else:
            auth_outcome = "authorized"
        auth_correct = auth_outcome == case.expected_authorization_outcome

        unauthorized = []
        for chunk in chunks:
            document_id = chunk.get("document_id")
            if not document_id:
                unauthorized.append(chunk.get("id", ""))
                continue
            if document_id not in target_access:
                document = await get_document_by_id(document_id=document_id)
                if document is None or document.get("is_deleted") is True:
                    target_access[document_id] = False
                else:
                    access_level = await get_document_access_level(
                        current_user=current_user,
                        document=document,
                    )
                    target_access[document_id] = access_level in {
                        "owner", "admin", "member", "viewer",
                    }
            if not target_access[document_id]:
                unauthorized.append(chunk.get("id", ""))
        return chunks, auth_outcome, auth_correct, unauthorized

    async def _run_retrieval_mocked(
        self, case: EvaluationCase
    ) -> tuple[list[dict], str, bool, list[str]]:
        """Run retrieval with mocked dependencies for unit testing.

        Constructs realistic chunk results based on the case's expected
        relevant chunks, simulating the actual pipeline behavior.
        """
        # Simulate the actual pipeline logic with mocks
        retrieved_chunks: list[dict] = []

        # Build mock chunks from relevant_chunk_ids
        for i, chunk_id in enumerate(case.relevant_chunk_ids):
            doc_id = case.relevant_document_ids[i % len(case.relevant_document_ids)] \
                if case.relevant_document_ids else "doc-unknown"
            retrieved_chunks.append({
                "id": chunk_id,
                "document_id": doc_id,
                "document_name": f"{doc_id}.pdf",
                "chunk_index": i,
                "content": f"Content for {chunk_id}",
                "section_title": None,
                "page_number": i + 1,
                "score": 0.9 - (i * 0.05),
                "organization_id": case.organization_id,
                "source_text": f"Source text for {chunk_id}",
            })

        # Determine authorization outcome
        if case.expected_authorization_outcome == "denied":
            # Simulate denial - no chunks returned
            retrieved_chunks = []
            auth_outcome = "denied"
            auth_correct = True
        else:
            # Simulate retrieval-count variance for insufficient/no-doc cases:
            # retriever can still return irrelevant candidates, but they must not
            # be treated as relevant ground-truth hits.
            if case.expected_retrieval_count == 0 and case.expected_authorization_outcome == "authorized":
                retrieved_chunks = []
            auth_outcome = "authorized"
            auth_correct = True

        unauthorized = [
            c.get("id", "") for c in retrieved_chunks
            if c.get("document_id") not in case.relevant_document_ids
        ]
        return retrieved_chunks, auth_outcome, auth_correct, unauthorized

    async def _evaluate_answer(
        self, case: EvaluationCase, chunks: list[dict]
    ) -> AnswerEvaluationResult:
        """Evaluate answer generation for a case.

        Runs the actual answer generation (or mocked) and evaluates:
        - Answer correctness against expected reference
        - Faithfulness to retrieved context
        - Citation correctness
        - Hallucination detection
        """
        # Use mocks or actual pipeline
        if self.use_mocks:
            answer, sources = await self._generate_answer_mocked(case, chunks)
        else:
            answer, sources = await self._generate_answer_actual(case, chunks)

        # Citation evaluation
        citation_eval = self._evaluate_citations(
            case, answer, sources, chunks
        )

        # Answer correctness (keyword-based or LLM-based)
        correctness_score = self._score_correctness(
            answer, case.expected_answer_reference
        )

        # Faithfulness - check if answer claims are supported by context
        faithfulness_score = self._score_faithfulness(answer, chunks)

        # Relevancy - check if answer addresses the question
        relevancy_score = self._score_relevancy(answer, case.question)

        # Hallucination detection
        hallucination = self._detect_hallucination(answer, chunks)

        # Insufficient context handling
        insufficient_handled = self._check_insufficient_context(
            answer, case, chunks
        )

        return AnswerEvaluationResult(
            case_id=case.case_id,
            category=case.category,
            question=case.question,
            generated_answer=answer,
            expected_answer_reference=case.expected_answer_reference,
            answer_latency_ms=0.0,  # Set by caller
            sources=sources,
            citation_evaluation=citation_eval,
            ground_truth_available=case.ground_truth_available,
            correctness_score=correctness_score,
            faithfulness_score=faithfulness_score,
            relevancy_score=relevancy_score,
            hallucination_detected=hallucination,
            insufficient_context_handled=insufficient_handled,
            details={},
        )

    async def _generate_answer_mocked(
        self, case: EvaluationCase, chunks: list[dict]
    ) -> tuple[str, list[dict]]:
        """Mock answer generation for unit testing.

        Constructs a realistic answer based on retrieved chunks with
        [Source N] citations.
        """
        if not chunks:
            return (
                "I couldn't find enough information in the available documents.",
                [],
            )

        # Build answer citing sources
        answer_parts = []
        sources = []
        for i, chunk in enumerate(chunks[:5], start=1):
            doc_name = chunk.get("document_name", "Unknown")
            page = chunk.get("page_number")
            source_ref = f"[Source {i}]"
            content = chunk.get("source_text", chunk.get("content", ""))[:200]
            answer_parts.append(f"{content} {source_ref}")
            sources.append({
                "source_number": i,
                "document_id": chunk.get("document_id", ""),
                "document_name": doc_name,
                "page_number": page,
                "source_text": content,
                "chunk_id": chunk.get("id", ""),
            })

        answer = " ".join(answer_parts)
        return answer, sources

    async def _generate_answer_actual(
        self, case: EvaluationCase, chunks: list[dict]
    ) -> tuple[str, list[dict]]:
        """Run actual answer generation through the KMS pipeline."""
        from app.services.assistant_service import ask_assistant

        result = await ask_assistant(
            query=case.question,
            organization_id=case.organization_id,
            user_id=case.user_id,
            top_k=max(len(chunks), 1),
        )
        return result.get("answer", ""), result.get("sources", [])

    def _evaluate_citations(
        self,
        case: EvaluationCase,
        answer: str,
        sources: list[dict],
        chunks: list[dict],
    ) -> CitationEvaluationResult:
        """Evaluate citation correctness.

        Checks:
        - Citation presence in answer text
        - Citation document ID correctness
        - Citation-to-retrieved-context consistency
        - Whether cited sources support answer claims
        """
        total = 0
        present = 0
        correct_doc = 0
        consistent_page = 0
        page_applicable = 0
        supporting = 0
        results: list[CitationCheckResult] = []

        citation_pattern = re.compile(r"\[Source (\d+)\]")
        citation_numbers = [
            int(m.group(1)) for m in citation_pattern.finditer(answer)
        ]
        answer_citation_numbers = set(citation_numbers)
        citation_numbers = sorted(answer_citation_numbers)
        # In both mock and real modes, include expected citations so missing
        # required citations are visible in the report and can fail the case.
        citation_numbers = sorted(answer_citation_numbers | set(case.expected_citations))

        source_map = {s["source_number"]: s for s in sources}
        retrieved_chunk_ids = {
            str(chunk.get("id"))
            for chunk in chunks
            if chunk.get("id") is not None
        }
        expected_doc_ids = set(case.relevant_document_ids)

        for num in citation_numbers:
            total += 1
            source = source_map.get(num)

            citation_in_answer = num in answer_citation_numbers
            present_flag = citation_in_answer and source is not None
            if present_flag:
                present += 1

            doc_id_correct = False
            page_consistent: bool | None = None
            supports = False
            source_matches_context = False
            overlap_count = 0

            if source and citation_in_answer:
                doc_id = str(source.get("document_id", ""))
                doc_id_correct = doc_id in expected_doc_ids if expected_doc_ids else False
                if doc_id_correct:
                    correct_doc += 1

                page = source.get("page_number")
                if page is not None:
                    page_applicable += 1
                    # .txt / non-paginated docs have page_number None -> N/A.
                    # When page exists, we only require that it is a positive int.
                    page_consistent = isinstance(page, int) and page > 0
                    if page_consistent:
                        consistent_page += 1
                else:
                    page_consistent = None

                source_chunk_id = source.get("chunk_id")
                source_matches_context = (
                    source_chunk_id is not None
                    and str(source_chunk_id) in retrieved_chunk_ids
                )

                source_text = source.get("source_text", "") or ""
                # Use the full answer as claim text for deterministic support check.
                answer_words = _meaningful_tokens(answer)
                source_words = _meaningful_tokens(source_text)
                overlap = answer_words & source_words
                overlap_count = len(overlap)
                evidence_supported = any(
                    str(source_chunk_id) == str(cid) for cid in case.relevant_chunk_ids
                ) or any(
                    _evidence_satisfied_by_source(ref.get("evidence_text"), source)
                    for ref in case.relevant_chunk_refs
                    if (not ref.get("document_name")) or ref.get("document_name") == source.get("document_name")
                )
                supports = bool(source_text) and (
                    overlap_count >= 2 or evidence_supported
                )
                if supports and doc_id_correct and source_matches_context:
                    supporting += 1

            results.append(CitationCheckResult(
                citation_number=num,
                document_id=source.get("document_id") if source else None,
                document_name=source.get("document_name") if source else None,
                page_number=source.get("page_number") if source else None,
                source_text=source.get("source_text") if source else None,
                present=present_flag,
                document_id_correct=doc_id_correct,
                page_consistent=page_consistent,
                supports_claim=supports,
                details={
                    "expected": num in case.expected_citations,
                    "citation_in_answer": citation_in_answer,
                    "source_matches_context": source_matches_context,
                    "word_overlap_count": overlap_count,
                    "page_consistency_applicable": page_consistent is not None,
                },
            ))

        precision = supporting / total if total > 0 else 0.0

        return CitationEvaluationResult(
            total_citations=total,
            present_citations=present,
            correct_document_citations=correct_doc,
            consistent_page_citations=consistent_page,
            page_consistency_applicable_citations=page_applicable,
            supporting_citations=supporting,
            precision=precision,
            results=results,
        )

    def _score_correctness(
        self, answer: str, expected_reference: str | None
    ) -> float | None:
        """Score answer correctness against expected reference.

        Deterministic lexical-overlap proxy. Returns None when no ground truth
        is available (so cases without ground truth are not forced to fail).
        """
        if expected_reference is None:
            return None
        if not answer:
            return 0.0
        answer_tokens = _meaningful_tokens(answer)
        expected_tokens = _meaningful_tokens(expected_reference)
        if not expected_tokens:
            return 0.0
        overlap = answer_tokens & expected_tokens
        return len(overlap) / len(expected_tokens)

    def _score_faithfulness(
        self, answer: str, chunks: list[dict]
    ) -> float:
        """Score answer faithfulness to retrieved context."""
        if not answer or not chunks:
            return 0.0
        context_text = " ".join(
            c.get("source_text", c.get("content", "")) for c in chunks
        )
        context_tokens = _meaningful_tokens(context_text)
        answer_tokens = _meaningful_tokens(answer)
        if not answer_tokens:
            return 1.0
        supported = answer_tokens & context_tokens
        return len(supported) / len(answer_tokens)

    def _score_relevancy(self, answer: str, question: str) -> float:
        """Score answer relevancy to the question."""
        if not answer or not question:
            return 0.0
        question_tokens = _meaningful_tokens(question)
        answer_tokens = _meaningful_tokens(answer)
        if not question_tokens:
            return 0.0
        overlap = question_tokens & answer_tokens
        return len(overlap) / len(question_tokens)

    def _detect_hallucination(
        self, answer: str, chunks: list[dict]
    ) -> bool:
        """Detect unsupported answer content.

        Deterministic heuristic: flag only when a meaningful share of lexical
        tokens is unsupported by retrieved context. Currency/number/markdown
        punctuation is normalized by tokenization to avoid false positives.
        """
        if not answer or not chunks:
            return False
        context_text = " ".join(
            c.get("source_text", c.get("content", "")) for c in chunks
        )
        context_tokens = _meaningful_tokens(context_text)
        answer_tokens = _meaningful_tokens(answer)
        if not answer_tokens:
            return False
        unsupported = answer_tokens - context_tokens
        unsupported_ratio = len(unsupported) / len(answer_tokens)
        return unsupported_ratio > self.max_hallucination_unsupported_ratio

    def _check_insufficient_context(
        self, answer: str, case: EvaluationCase, chunks: list[dict]
    ) -> bool:
        """Check if insufficient context is handled appropriately.

        Returns True if the answer appropriately indicates insufficient info
        when there's no relevant context, or provides an answer when there is.
        """
        if (
            not chunks
            or case.category
            in {
                CaseCategory.INSUFFICIENT_CONTEXT,
                CaseCategory.NO_RELEVANT_DOCS,
            }
        ):
            # No chunks - answer should indicate insufficient info
            insufficient_indicators = [
                "couldn't find", "insufficient", "no information",
                "not available", "don't have", "unable to",
            ]
            answer_lower = answer.lower()
            return any(ind in answer_lower for ind in insufficient_indicators)
        else:
            # Has chunks - should provide an answer, not refuse
            return len(answer) > 10

    async def evaluate_dataset(
        self, dataset: EvaluationDataset
    ) -> list[EvaluationResult]:
        """Run all evaluation cases in a dataset."""
        self._results = []
        for case in dataset.cases:
            result = await self.evaluate_case(case)
            self._results.append(result)
        return self._results

    def get_summary(self) -> dict:
        """Get aggregate evaluation summary."""
        if not self._results:
            return {"error": "No evaluation results"}

        total = len(self._results)
        passed = sum(1 for r in self._results if r.overall_passed)
        failed = total - passed

        # Retrieval metrics are only meaningful for authorized cases that have
        # ground-truth relevant chunks/documents (i.e. retrieval-quality cases).
        retrieval_cases = [
            r for r in self._results
            if r.retrieval.expected_authorization_outcome == "authorized"
            and r.retrieval.authorization_outcome == "authorized"
            and r.retrieval.authorization_correct
            and r.answer is not None
            and r.answer.ground_truth_available
            and bool(r.retrieval.relevant_chunk_ids)
        ]
        denied_cases = [
            r for r in self._results
            if r.retrieval.expected_authorization_outcome == "denied"
        ]

        recall_values = [r.retrieval.recall_at_5 for r in retrieval_cases]
        precision_values = [r.retrieval.precision_at_5 for r in retrieval_cases]
        mrr_values = [r.retrieval.mrr for r in retrieval_cases]
        ndcg_values = [
            r.retrieval.metrics["ndcg_at_5"].value
            for r in retrieval_cases
            if "ndcg_at_5" in r.retrieval.metrics
        ]
        context_precision_values = [
            r.retrieval.context_precision_value for r in retrieval_cases
        ]
        context_recall_values = [
            r.retrieval.context_recall_value for r in retrieval_cases
        ]
        f1_values = [
            r.retrieval.metrics["f1_at_5"].value
            for r in retrieval_cases
            if "f1_at_5" in r.retrieval.metrics
        ]

        # Authorization results
        auth_correct_count = sum(
            1 for r in self._results if r.retrieval.authorization_correct
        )
        unauthorized_in_context_count = sum(
            1 for r in self._results if r.retrieval.unauthorized_chunks_in_context
        )
        denied_leak_count = sum(
            1 for r in denied_cases if r.retrieval.unauthorized_chunks_in_context
        )
        denied_suppressed_count = sum(
            1 for r in denied_cases
            if r.retrieval.details.get("denied_target_chunk_count", 0) == 0
        )

        # Citation results
        citation_results = [
            r.answer.citation_evaluation for r in self._results
            if r.answer and r.answer.citation_evaluation
        ]
        total_citations = sum(c.total_citations for c in citation_results)
        present_citations = sum(c.present_citations for c in citation_results)
        correct_document_citations = sum(
            c.correct_document_citations for c in citation_results
        )
        supporting_citations = sum(c.supporting_citations for c in citation_results)
        consistent_page_citations = sum(
            c.consistent_page_citations for c in citation_results
        )
        page_applicable_citations = sum(
            c.page_consistency_applicable_citations for c in citation_results
        )

        # Answer quality
        correctness_scores = [
            r.answer.correctness_score for r in self._results
            if r.answer and r.answer.correctness_score is not None
        ]
        faithfulness_scores = [
            r.answer.faithfulness_score for r in self._results
            if r.answer and r.answer.faithfulness_score is not None
        ]
        relevancy_scores = [
            r.answer.relevancy_score for r in self._results
            if r.answer and r.answer.relevancy_score is not None
        ]
        hallucination_count = sum(
            1 for r in self._results
            if r.answer and r.answer.hallucination_detected
        )

        # Latency
        retrieval_latencies = [
            r.retrieval.retrieval_latency_ms for r in self._results
        ]
        answer_latencies = [
            r.answer.answer_latency_ms for r in self._results
            if r.answer and r.answer.answer_latency_ms > 0
        ]

        # Category breakdown
        category_results: dict[str, dict] = {}
        for r in self._results:
            cat = r.category
            if cat not in category_results:
                category_results[cat] = {"passed": 0, "failed": 0, "total": 0}
            category_results[cat]["total"] += 1
            if r.overall_passed:
                category_results[cat]["passed"] += 1
            else:
                category_results[cat]["failed"] += 1

        def avg(vals: list[float]) -> float | None:
            return sum(vals) / len(vals) if vals else None

        return {
            "total_cases": total,
            "passed": passed,
            "failed": failed,
            "pass_rate": passed / total if total > 0 else 0.0,
            "retrieval_metrics": {
                # Averaged only over authorized cases with ground-truth relevant chunks.
                "scope": "authorized_ground_truth_cases",
                "case_count": len(retrieval_cases),
                "avg_recall_at_5": avg(recall_values),
                "avg_precision_at_5": avg(precision_values),
                "avg_mrr": avg(mrr_values),
                "avg_ndcg_at_5": avg(ndcg_values),
                "avg_context_precision": avg(context_precision_values),
                "avg_context_recall": avg(context_recall_values),
                "avg_f1_at_5": avg(f1_values),
                "precision_denominator_note": (
                    "precision@k divides by k even when fewer than k items "
                    "were retrieved; "
                    "chunk-level relevance is used (IDs must match labeled chunks)."
                ),
            },
            "authorization": {
                "total_cases": total,
                "correct_count": auth_correct_count,
                "incorrect_count": total - auth_correct_count,
                "accuracy_rate": auth_correct_count / total if total else 0.0,
                "denied_case_count": len(denied_cases),
                "unauthorized_leak_count": unauthorized_in_context_count,
                "denied_case_leak_count": denied_leak_count,
                "denied_case_suppressed_count": denied_suppressed_count,
                "denied_target_retrieval_suppression_count": (
                    denied_suppressed_count
                ),
                "denied_target_retrieval_suppression_rate": (
                    denied_suppressed_count / len(denied_cases) if denied_cases else 1.0
                ),
            },
            "citation_metrics": {
                "total_citations": total_citations,
                "present_citations": present_citations,
                "correct_document_citations": correct_document_citations,
                "consistent_page_citations": consistent_page_citations,
                "page_consistency_applicable_citations": page_applicable_citations,
                "supporting_citations": supporting_citations,
                "citation_presence_rate": present_citations / total_citations
                if total_citations > 0 else 0.0,
                "citation_document_accuracy": (
                    correct_document_citations / total_citations
                    if total_citations > 0 else 0.0
                ),
                "citation_page_consistency_rate": (
                    consistent_page_citations / page_applicable_citations
                    if page_applicable_citations > 0 else None
                ),
                "citation_precision": supporting_citations / total_citations
                if total_citations > 0 else 0.0,
                "precision_definition": (
                    "supporting citations / total citations; supporting requires "
                    "present citation, correct document, retrieved-context match, "
                    "and lexical/evidence support."
                ),
            },
            "answer_quality": {
                "avg_correctness": avg(correctness_scores),
                "avg_faithfulness": avg(faithfulness_scores),
                "avg_relevancy": avg(relevancy_scores),
                "hallucination_count": hallucination_count,
                "thresholds": {
                    "min_correctness": self.min_correctness,
                    "min_faithfulness": self.min_faithfulness,
                    "min_relevancy": self.min_relevancy,
                    "max_hallucination_unsupported_ratio": (
                        self.max_hallucination_unsupported_ratio
                    ),
                },
            },
            "latency_ms": {
                "avg_retrieval": avg(retrieval_latencies),
                "avg_answer_pipeline": avg(answer_latencies),
                "avg_end_to_end": avg([
                    r.end_to_end_latency_ms for r in self._results
                ]),
            },
            "category_breakdown": category_results,
            "failed_cases": [
                {
                    "case_id": r.case_id,
                    "category": r.category,
                    "reasons": r.failure_reasons,
                }
                for r in self._results if not r.overall_passed
            ],
            "case_results": [
                {
                    "case_id": result.case_id,
                    "category": result.category,
                    "retrieved_chunk_ids": result.retrieval.retrieved_chunk_ids,
                    "retrieved_document_ids": result.retrieval.retrieved_document_ids,
                    "retrieval_metrics": {
                        key: {
                            "value": metric.value,
                            "details": metric.details,
                        }
                        for key, metric in result.retrieval.metrics.items()
                    },
                    "retrieval_scope_included_in_aggregate": (
                        result in retrieval_cases
                    ),
                    "authorization_outcome": result.retrieval.authorization_outcome,
                    "expected_authorization_outcome": result.retrieval.expected_authorization_outcome,
                    "authorization_correct": result.retrieval.authorization_correct,
                    "unauthorized_chunks_in_context": result.retrieval.unauthorized_chunks_in_context,
                    "answer": result.answer.generated_answer if result.answer else None,
                    "answer_metrics": {
                        "correctness": result.answer.correctness_score,
                        "faithfulness": result.answer.faithfulness_score,
                        "relevance": result.answer.relevancy_score,
                        "hallucination_detected": result.answer.hallucination_detected,
                        "insufficient_context_handled": result.answer.insufficient_context_handled,
                    } if result.answer else None,
                    "citation_precision": (
                        result.answer.citation_evaluation.precision
                        if result.answer else None
                    ),
                    "citations": [
                        {
                            "citation_number": citation.citation_number,
                            "document_id": citation.document_id,
                            "document_name": citation.document_name,
                            "page_number": citation.page_number,
                            "present": citation.present,
                            "document_id_correct": citation.document_id_correct,
                            "page_consistent": citation.page_consistent,
                            "supports_claim": citation.supports_claim,
                            "details": citation.details,
                        }
                        for citation in (
                            result.answer.citation_evaluation.results
                            if result.answer else []
                        )
                    ],
                    "answer_sources": [
                        {
                            "source_number": source.get("source_number"),
                            "document_id": source.get("document_id"),
                            "document_name": source.get("document_name"),
                            "chunk_id": source.get("chunk_id"),
                            "chunk_index": source.get("chunk_index"),
                            "page_number": source.get("page_number"),
                            "score": source.get("score"),
                            "source_text": source.get("source_text"),
                        }
                        for source in (result.answer.sources if result.answer else [])
                    ],
                    "retrieval_latency_ms": result.retrieval.retrieval_latency_ms,
                    "answer_pipeline_latency_ms": (
                        result.answer.answer_latency_ms if result.answer else None
                    ),
                    "end_to_end_latency_ms": result.end_to_end_latency_ms,
                    "passed": result.overall_passed,
                    "failure_reasons": result.failure_reasons,
                }
                for result in self._results
            ],
            # Evaluation metadata
            "evaluation_mode": self._results[0].evaluation_mode if self._results else "unknown",
            "dataset_version": self._results[0].dataset_version if self._results else "unknown",
            "model_name": self._results[0].model_name if self._results else None,
            "evaluation_timestamp": self._results[0].evaluation_timestamp if self._results else None,
        }
