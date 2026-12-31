"""Citation evaluation for KMS RAG.

Provides detailed citation correctness checking, verifying that citations
in answers correspond to actual retrieved chunks, point to the right
documents and pages, and genuinely support the claims they accompany.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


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
    supports_claim: bool
    details: dict = field(default_factory=dict)


@dataclass
class CitationEvaluationResult:
    """Aggregate citation evaluation results."""

    total_citations: int
    present_citations: int
    correct_document_citations: int
    consistent_page_citations: int
    supporting_citations: int
    precision: float
    results: list[CitationCheckResult] = field(default_factory=list)
    page_consistency_applicable_citations: int = 0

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


class CitationEvaluator:
    """Evaluates citation correctness in RAG answers.

    Checks each [Source N] citation for:
    1. Presence - does the citation exist in the answer?
    2. Document ID correctness - does it point to an expected document?
    3. Page consistency - does it reference a valid page?
    4. Claim support - does the cited source actually support the claim?
    """

    def __init__(self) -> None:
        self._results: list[CitationEvaluationResult] = []

    def evaluate(
        self,
        *,
        answer: str,
        sources: list[dict],
        expected_document_ids: list[str],
        expected_citations: list[int] | None = None,
        retrieved_chunk_ids: list[str] | None = None,
    ) -> CitationEvaluationResult:
        """Evaluate citations in an answer.

        Deterministic citation check: a citation is supporting only when it is
        present, references an expected document, and has lexical overlap with
        the answer (or explicit evidence overlap in source text).
        Page consistency is N/A for non-paginated sources (page_number None).
        """
        total = 0
        present = 0
        correct_doc = 0
        consistent_page = 0
        page_applicable = 0
        supporting = 0
        results: list[CitationCheckResult] = []

        citation_pattern = re.compile(r"\[Source (\d+)\]")
        citation_numbers = [int(m.group(1)) for m in citation_pattern.finditer(answer)]
        all_numbers = set(citation_numbers)
        if expected_citations:
            all_numbers.update(expected_citations)

        source_map = {s["source_number"]: s for s in sources}
        stop_words = {
            "the", "a", "an", "is", "are", "was", "were", "be", "been",
            "being", "have", "has", "had", "do", "does", "did", "will",
            "would", "could", "should", "in", "on", "at", "to", "for",
            "of", "and", "or", "with", "by", "from", "as", "it", "this",
            "that", "these", "those",
        }

        def toks(text: str) -> set[str]:
            vals = set()
            normalized_text = re.sub(
                r"\[\s*source\s+\d+\s*\]",
                " ",
                (text or "").replace("$", ""),
                flags=re.IGNORECASE,
            )
            for raw in re.findall(r"[A-Za-z0-9][A-Za-z0-9$%.,/-]*", normalized_text):
                v = raw.strip(".,;:()[]{}\"'`").lower()
                if any(ch.isdigit() for ch in v):
                    n = re.sub(r"[^0-9]", "", v)
                    if n:
                        vals.add(n)
                    continue
                if len(v) >= 2 and v not in stop_words:
                    vals.add(v)
            return vals

        answer_tokens = toks(answer)

        for num in sorted(all_numbers):
            total += 1
            source = source_map.get(num)
            present_flag = source is not None and num in set(citation_numbers)
            if present_flag:
                present += 1

            doc_id_correct = False
            page_consistent: bool | None = None
            supports = False
            details: dict = {"citation_in_answer": num in set(citation_numbers), "expected": num in set(expected_citations or [])}

            if source:
                doc_id = source.get("document_id", "")
                expected_set = set(expected_document_ids)
                doc_id_correct = doc_id in expected_set
                if doc_id_correct:
                    correct_doc += 1

                page = source.get("page_number")
                if page is not None:
                    page_applicable += 1
                    page_consistent = isinstance(page, int) and page > 0
                    if page_consistent:
                        consistent_page += 1
                else:
                    page_consistent = None

                source_text = source.get("source_text", "") or ""
                overlap = answer_tokens & toks(source_text)
                source_chunk_id = source.get("chunk_id")
                source_matches_context = (
                    retrieved_chunk_ids is None
                    or (
                        source_chunk_id is not None
                        and str(source_chunk_id) in set(retrieved_chunk_ids)
                    )
                )
                supports = bool(source_text) and len(overlap) >= 2
                if present_flag and doc_id_correct and supports and source_matches_context:
                    supporting += 1

                details.update({
                    "source_text_preview": source_text[:100],
                    "word_overlap": len(overlap),
                    "source_matches_context": source_matches_context,
                    "page_consistency_applicable": page_consistent is not None,
                })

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
                details=details,
            ))

        precision = supporting / total if total > 0 else 0.0
        result = CitationEvaluationResult(
            total_citations=total,
            present_citations=present,
            correct_document_citations=correct_doc,
            consistent_page_citations=consistent_page,
            supporting_citations=supporting,
            precision=precision,
            results=results,
            page_consistency_applicable_citations=page_applicable,
        )
        self._results.append(result)
        return result

    def evaluate_batch(
        self,
        evaluations: list[dict],
    ) -> list[CitationEvaluationResult]:
        """Evaluate multiple citation sets at once.

        Each dict in evaluations should have keys matching evaluate() args.
        """
        return [self.evaluate(**ev) for ev in evaluations]

    def get_summary(self) -> dict:
        """Get aggregate citation evaluation summary."""
        if not self._results:
            return {"error": "No citation evaluations"}

        total = sum(r.total_citations for r in self._results)
        present = sum(r.present_citations for r in self._results)
        correct_doc = sum(r.correct_document_citations for r in self._results)
        consistent_page = sum(r.consistent_page_citations for r in self._results)
        page_applicable = sum(
            r.page_consistency_applicable_citations for r in self._results
        )
        supporting = sum(r.supporting_citations for r in self._results)

        return {
            "total_evaluations": len(self._results),
            "total_citations": total,
            "present_citations": present,
            "correct_document_citations": correct_doc,
            "consistent_page_citations": consistent_page,
            "page_consistency_applicable_citations": page_applicable,
            "supporting_citations": supporting,
            "citation_presence_rate": present / total if total > 0 else 0.0,
            "citation_document_accuracy": correct_doc / total if total > 0 else 0.0,
            "citation_page_consistency": (
                consistent_page / page_applicable if page_applicable > 0 else None
            ),
            "citation_support_precision": supporting / total if total > 0 else 0.0,
        }
