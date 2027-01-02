from unittest.mock import AsyncMock, MagicMock

import pytest
from pymongo.errors import ConnectionFailure

from app.db import mongodb


@pytest.mark.asyncio
async def test_mongodb_connection_uses_bounded_timeouts_and_closes_on_failure(
    monkeypatch,
):
    fake_client = MagicMock()
    fake_client.admin.command = AsyncMock(
        side_effect=ConnectionFailure("mocked connection failure")
    )
    fake_client.close = AsyncMock()
    constructor = MagicMock(return_value=fake_client)
    monkeypatch.setattr(mongodb, "AsyncMongoClient", constructor)
    monkeypatch.setattr(mongodb, "client", None)
    monkeypatch.setattr(mongodb, "database", None)

    with pytest.raises(ConnectionFailure):
        await mongodb.connect_to_mongodb()

    constructor.assert_called_once_with(
        mongodb.settings.MONGODB_URI,
        serverSelectionTimeoutMS=10000,
        connectTimeoutMS=10000,
        socketTimeoutMS=30000,
    )
    fake_client.close.assert_awaited_once()
    assert mongodb.client is None
    assert mongodb.database is None
