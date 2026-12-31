import json

import httpx
import pytest

from evaluation.datasets import ingest_corpus


@pytest.mark.asyncio
async def test_ensure_organization_uses_created_organization_response(
    monkeypatch,
):
    async def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json=[])
        return httpx.Response(
            201,
            json={
                "organization": {
                    "id": "created-org-id",
                    "name": "Evaluation Organization",
                }
            },
        )

    async def login(client, email, password):
        return {
            "access_token": "test-token",
            "user": {
                "id": "owner-id",
                "organization_id": "created-org-id",
            },
        }

    monkeypatch.setattr(ingest_corpus, "_login", login)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="http://kms-evaluation.test",
    ) as client:
        organization = await ingest_corpus._ensure_organization(
            client,
            name="Evaluation Organization",
            owner_email="owner@eval.test",
            password="local-test-password",
        )

    assert organization == {
        "id": "created-org-id",
        "owner_id": "owner-id",
        "token": "test-token",
    }


def _write_dataset(path, fixture_names):
    path.write_text(
        json.dumps(
            {
                "cases": [
                    {"fixture_document_names": fixture_names},
                ],
            }
        ),
        encoding="utf-8",
    )


def test_ingestion_uses_only_dataset_referenced_documents(tmp_path, monkeypatch):
    documents_dir = tmp_path / "documents"
    documents_dir.mkdir()
    referenced = documents_dir / "referenced.txt"
    referenced.write_text("evaluation content", encoding="utf-8")
    (documents_dir / "unreferenced.txt").write_text(
        "unused content",
        encoding="utf-8",
    )
    dataset_path = tmp_path / "dataset.json"
    _write_dataset(dataset_path, [referenced.name])
    monkeypatch.setattr(ingest_corpus, "DOCUMENTS_DIR", documents_dir)
    monkeypatch.setattr(ingest_corpus, "DATASET_PATH", dataset_path)

    assert ingest_corpus._dataset_fixture_paths() == [referenced.resolve()]


def test_ingestion_rejects_missing_dataset_fixture(tmp_path, monkeypatch):
    documents_dir = tmp_path / "documents"
    documents_dir.mkdir()
    dataset_path = tmp_path / "dataset.json"
    _write_dataset(dataset_path, ["missing.txt"])
    monkeypatch.setattr(ingest_corpus, "DOCUMENTS_DIR", documents_dir)
    monkeypatch.setattr(ingest_corpus, "DATASET_PATH", dataset_path)

    with pytest.raises(RuntimeError, match="references missing"):
        ingest_corpus._dataset_fixture_paths()
