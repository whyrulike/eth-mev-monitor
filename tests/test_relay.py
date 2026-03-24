"""Tests for the RelayClient."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from src.config import RelayConfig
from src.models import RelayInfo
from src.relay import RelayClient


def _make_relays() -> list[RelayConfig]:
    return [
        RelayConfig(name="Flashbots", url="https://boost-relay.flashbots.net"),
        RelayConfig(name="Ultrasound", url="https://relay.ultrasound.money"),
    ]


@pytest.fixture
def client() -> RelayClient:
    return RelayClient(relays=_make_relays())


def _mock_session_with_response(status: int, json_data: object) -> MagicMock:
    """Build a mock aiohttp session that returns *json_data* for every GET."""
    mock_resp = AsyncMock()
    mock_resp.status = status
    mock_resp.json = AsyncMock(return_value=json_data)
    mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
    mock_resp.__aexit__ = AsyncMock(return_value=False)

    mock_session = MagicMock()
    mock_session.closed = False
    mock_session.get = MagicMock(return_value=mock_resp)
    return mock_session


class TestCheckMevBoost:
    @pytest.mark.asyncio
    async def test_returns_relay_info_when_found(self, client: RelayClient) -> None:
        payload = [
            {
                "slot": "100",
                "builder_pubkey": "0x" + "bb" * 48,
                "value": "1000000000000000000",
            }
        ]
        mock_session = _mock_session_with_response(200, payload)
        client._session = mock_session
        client._owns_session = False

        result = await client.check_mev_boost(100)
        assert result is not None
        assert isinstance(result, RelayInfo)
        assert result.bid_value_wei == 1_000_000_000_000_000_000
        assert result.bid_value_eth == pytest.approx(1.0)

    @pytest.mark.asyncio
    async def test_returns_none_when_no_relay(self, client: RelayClient) -> None:
        mock_session = _mock_session_with_response(200, [])
        client._session = mock_session
        client._owns_session = False

        result = await client.check_mev_boost(200)
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_on_all_errors(self, client: RelayClient) -> None:
        mock_resp = AsyncMock()
        mock_resp.__aenter__ = AsyncMock(side_effect=Exception("network error"))
        mock_resp.__aexit__ = AsyncMock(return_value=False)
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.get = MagicMock(return_value=mock_resp)
        client._session = mock_session
        client._owns_session = False

        result = await client.check_mev_boost(300)
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_on_404(self, client: RelayClient) -> None:
        mock_session = _mock_session_with_response(404, None)
        client._session = mock_session
        client._owns_session = False

        result = await client.check_mev_boost(400)
        assert result is None
