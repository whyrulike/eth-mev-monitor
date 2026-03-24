"""MEV-Boost relay API client."""

from __future__ import annotations

import asyncio
import logging
from typing import List, Optional

import aiohttp

from .config import RelayConfig
from .models import RelayInfo

logger = logging.getLogger(__name__)

_RELAY_TIMEOUT = aiohttp.ClientTimeout(total=10)


class RelayClient:
    """Queries MEV-Boost relay Data APIs to detect relay-delivered payloads.

    Args:
        relays: List of relay configurations (name + URL).
        session: Optional shared :class:`aiohttp.ClientSession`.
    """

    def __init__(
        self,
        relays: List[RelayConfig],
        session: Optional[aiohttp.ClientSession] = None,
    ) -> None:
        self._relays = relays
        self._session = session
        self._owns_session = session is None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
            self._owns_session = True
        return self._session

    async def close(self) -> None:
        """Close the underlying HTTP session if owned by this client."""
        if self._owns_session and self._session and not self._session.closed:
            await self._session.close()

    # ------------------------------------------------------------------
    # Query helpers
    # ------------------------------------------------------------------

    async def _query_relay(
        self, session: aiohttp.ClientSession, relay: RelayConfig, slot: int
    ) -> Optional[RelayInfo]:
        """Query a single relay for payload delivery data for *slot*.

        Args:
            session: The aiohttp session to use.
            relay: Relay configuration (name + URL).
            slot: The beacon slot to check.

        Returns:
            A :class:`RelayInfo` if the relay delivered the payload, else ``None``.
        """
        url = (
            f"{relay.url.rstrip('/')}"
            f"/relay/v1/data/bidtraces/proposer_payload_delivered"
            f"?slot={slot}"
        )
        try:
            async with session.get(url, timeout=_RELAY_TIMEOUT) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json(content_type=None)
                if not data or not isinstance(data, list) or len(data) == 0:
                    return None
                entry = data[0]
                bid_value_wei = int(entry.get("value", 0))
                builder_pubkey = entry.get("builder_pubkey", "")
                return RelayInfo(
                    relay_name=relay.name,
                    builder_pubkey=builder_pubkey,
                    bid_value_wei=bid_value_wei,
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("Relay %s query failed for slot %d: %s", relay.name, slot, exc)
            return None

    async def check_mev_boost(self, slot: int) -> Optional[RelayInfo]:
        """Check all configured relays concurrently for *slot*.

        Returns the first :class:`RelayInfo` found, or ``None`` if no relay
        delivered the payload.

        Args:
            slot: The beacon slot to check.
        """
        session = await self._get_session()
        tasks = [
            asyncio.create_task(self._query_relay(session, relay, slot))
            for relay in self._relays
        ]
        try:
            results = await asyncio.gather(*tasks, return_exceptions=True)
        except asyncio.CancelledError:
            for t in tasks:
                t.cancel()
            raise

        for result in results:
            if isinstance(result, RelayInfo):
                return result

        return None
