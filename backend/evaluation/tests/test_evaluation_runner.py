import pytest

from evaluation.runner import (
    EvaluationInfrastructureError,
    run_evaluation,
)
from evaluation.report import EvaluationReport


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit_output", [False, True])
async def test_real_runner_preserves_existing_report(
    tmp_path,
    monkeypatch,
    explicit_output,
):
    report_path = tmp_path / "real_baseline_report.json"
    original_content = '{"evaluation_mode": "mock"}\n'
    report_path.write_text(original_content, encoding="utf-8")
    monkeypatch.setattr(
        "evaluation.runner.REAL_BASELINE_REPORT_PATH",
        report_path,
    )
    monkeypatch.setattr(
        "evaluation.runner.REAL_EVAL_REPORT_PATH",
        report_path,
    )

    with pytest.raises(EvaluationInfrastructureError, match="Refusing to overwrite"):
        await run_evaluation(
            use_mocks=False,
            output_path=str(report_path) if explicit_output else None,
        )

    assert report_path.read_text(encoding="utf-8") == original_content


@pytest.mark.asyncio
async def test_mock_runner_rejects_real_named_output_before_running(tmp_path):
    output = tmp_path / "real_mock_confusion.json"
    with pytest.raises(EvaluationInfrastructureError, match="must not be labeled as real"):
        await run_evaluation(use_mocks=True, output_path=str(output))
    assert not output.exists()


def test_report_save_uses_exclusive_create(tmp_path):
    target = tmp_path / "report.json"
    target.write_text("existing report", encoding="utf-8")
    report = EvaluationReport(
        dataset_name="dataset",
        dataset_description="",
        total_cases=0,
        passed=0,
        failed=0,
        pass_rate=0.0,
        retrieval_metrics={},
        authorization={},
        citation_metrics={},
        answer_quality={},
        latency_ms={},
        category_breakdown={},
        failed_cases=[],
    )
    with pytest.raises(FileExistsError):
        report.save(str(target))
    assert target.read_text(encoding="utf-8") == "existing report"
