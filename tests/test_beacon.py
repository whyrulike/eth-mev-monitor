"""Tests for the BeaconClient."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio

from src.beacon import BeaconClient


@pytest.fixture
def client() -> BeaconClient:
    return BeaconClient(base_url="http://beacon:5052", reconnect_delay=1)


class TestGetBlock:
    @pytest.mark.asyncio
    async def test_returns_block_data(self, client: BeaconClient) -> None:
        mock_resp = AsyncMock()
        mock_resp.status = 200
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json = AsyncMock(return_value={"data": {"message": {"slot": "1"}}})
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)

        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.get = MagicMock(return_value=mock_resp)
        client._session = mock_session
        client._owns_session = False

        result = await client.get_block(1)
        assert result == {"data": {"message": {"slot": "1"}}}

    @pytest.mark.asyncio
    async def test_returns_none_on_404(self, client: BeaconClient) -> None:
        mock_resp = AsyncMock()
        mock_resp.status = 404
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)

        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.get = MagicMock(return_value=mock_resp)
        client._session = mock_session
        client._owns_session = False

        result = await client.get_block(999)
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_on_network_error(self, client: BeaconClient) -> None:
        import aiohttp

        mock_session = MagicMock()
        mock_session.closed = False
        mock_resp = AsyncMock()
        mock_resp.__aenter__ = AsyncMock(side_effect=aiohttp.ClientConnectionError("fail"))
        mock_resp.__aexit__ = AsyncMock(return_value=False)
        mock_session.get = MagicMock(return_value=mock_resp)
        client._session = mock_session
        client._owns_session = False

        result = await client.get_block(1)
        assert result is None


class TestGetProposerDuties:
    @pytest.mark.asyncio
    async def test_returns_duties(self, client: BeaconClient) -> None:
        duties = [{"slot": "100", "validator_index": "42"}]
        mock_resp = AsyncMock()
        mock_resp.status = 200
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json = AsyncMock(return_value={"data": duties})
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)

        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.get = MagicMock(return_value=mock_resp)
        client._session = mock_session
        client._owns_session = False

        result = await client.get_proposer_duties(3)
        assert result == duties

    @pytest.mark.asyncio
    async def test_returns_none_on_404(self, client: BeaconClient) -> None:
        mock_resp = AsyncMock()
        mock_resp.status = 404
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock(return_value=False)

        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.get = MagicMock(return_value=mock_resp)
        client._session = mock_session
        client._owns_session = False

        result = await client.get_proposer_duties(999)
        assert result is None
