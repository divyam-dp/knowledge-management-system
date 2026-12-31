# KMS RAG Evaluation

## Metrics and pass/fail policy

Retrieval quality metrics are aggregated only for cases that have authorized
access, valid ground truth, and at least one labeled relevant chunk. Relevance
is **chunk-level**: a retrieved chunk is relevant only when its persisted chunk
ID is in that case's `relevant_chunk_ids`. Document-level authorization and
leakage are reported separately.

`Precision@K` is the number of relevant chunks in the first K positions divided
by K, including when fewer than K results were returned. `expected_retrieval_count`
is required by the dataset schema. For authorized cases it is the minimum
number of labeled relevant chunks expected in retrieval; for denied cases it is
the number of target-document chunks allowed through and must be zero.

Real-mode cases with answer ground truth use deterministic lexical metrics and
the following default thresholds. They can be overridden with `RAGEvaluator`
constructor arguments; values must be in `[0, 1]`.

| Gate | Default |
|---|---:|
| Minimum correctness | 0.35 |
| Minimum faithfulness | 0.55 |
| Minimum question relevancy | 0.20 |
| Maximum unsupported-token ratio before hallucination flag | 0.30 |

These are deterministic lexical proxies, not semantic entailment or an
independent LLM judge. A score passing a threshold is not proof of factual
correctness. Mock mode is plumbing-only and does not enforce answer-quality
thresholds.

Citation precision counts a citation as supporting only when it is present in
the answer, references an expected document, maps to a retrieved chunk, and
passes the deterministic support/evidence check. Page consistency is `null`
(N/A) for sources without page numbers.

## Report output safety

Mock and real runs use distinct defaults (`mock_eval_report.json` and
`real_eval_report.json`). The runner refuses to overwrite any existing output;
use a new explicit `--output` path for each run. Mock output paths containing
`real` and real output paths containing `mock` are rejected.

The bundled dataset schema is validated by `jsonschema` when evaluation
dependencies are installed with
`python -m pip install -r evaluation/requirements-evaluation.txt` from
`backend/`. Evaluation tests using this optional validator skip only when
`jsonschema` is absent in the current environment.
