import pytest

from evaluation.validation import _document_fixture_state_error


def test_completed_job_is_accepted_for_intentionally_deleted_fixture():
    error = _document_fixture_state_error(
        "deleted-document.txt",
        {
            "is_deleted": True,
            "processing_status": "cancelled",
        },
        expected_deleted=True,
        processing_job_status="completed",
    )

    assert error is None


@pytest.mark.parametrize(
    ("document", "job_status", "expected_deleted", "expected_error"),
    [
        (
            {"is_deleted": False, "processing_status": "completed"},
            "completed",
            True,
            "is not soft-deleted",
        ),
        (
            {"is_deleted": True, "processing_status": "cancelled"},
            "failed",
            True,
            "processing job",
        ),
        (
            {"is_deleted": False, "processing_status": "cancelled"},
            "completed",
            False,
            "processing for normal-document.txt",
        ),
    ],
)
def test_document_fixture_validation_rejects_incomplete_states(
    document,
    job_status,
    expected_deleted,
    expected_error,
):
    error = _document_fixture_state_error(
        "normal-document.txt",
        document,
        expected_deleted=expected_deleted,
        processing_job_status=job_status,
    )

    assert error is not None
    assert expected_error in error
