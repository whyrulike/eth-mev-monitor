"""Beacon Chain API client: SSE subscription and REST queries."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import AsyncIterator, Callable, Optional

import aiohttp

logger = logging.getLogger(__name__)


class BeaconClient:
    """Async client for the Beacon Chain REST and SSE API.

    Args:
        base_url: Base URL of the Beacon Node (e.g. ``http://localhost:5052``).
        reconnect_delay: Seconds to wait before reconnecting on SSE failure.
        session: Optional shared :class:`aiohttp.ClientSession` to reuse.
    """

    def __init__(
        self,
        base_url: str,
        reconnect_delay: int = 5,
        session: Optional[aiohttp.ClientSession] = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._reconnect_delay = reconnect_delay
        self._session = session
        self._owns_session = session is None

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------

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
    # SSE head subscription
    # ------------------------------------------------------------------

    async def subscribe_head_events(
        self, callback: Callable[[int], None]
    ) -> None:
        """Subscribe to Beacon Chain head events and call *callback* on each slot.

        Reconnects automatically on connection errors with an exponential-like
        delay bounded by *reconnect_delay*.

        Args:
            callback: Async or sync callable accepting a single ``slot`` int.
        """
        url = f"{self._base_url}/eth/v1/events?topics=head"
        while True:
            try:
                await self._sse_loop(url, callback)
            except asyncio.CancelledError:
                logger.info("SSE subscription cancelled")
                raise
            except Exception as exc:
                logger.warning(
                    "SSE connection lost (%s). Reconnecting in %ds…",
                    exc,
                    self._reconnect_delay,
                )
                await asyncio.sleep(self._reconnect_delay)

    async def _sse_loop(
        self, url: str, callback: Callable[[int], None]
    ) -> None:
        session = await self._get_session()
        logger.info("Connecting to SSE endpoint: %s", url)
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=None)) as resp:
            resp.raise_for_status()
            logger.info("SSE stream connected (status %d)", resp.status)
            async for raw_line in resp.content:
                line = raw_line.decode("utf-8").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[len("data:"):].strip()
                try:
                    data = json.loads(payload)
                    slot = int(data["slot"])
                except (json.JSONDecodeError, KeyError, ValueError) as exc:
                    logger.debug("Skipping malformed SSE payload: %s (%s)", payload, exc)
                    continue

                try:
                    result = callback(slot)
                    if asyncio.iscoroutine(result):
                        await result
                except Exception as exc:  # noqa: BLE001
                    logger.exception("Callback error for slot %d: %s", slot, exc)

    # ------------------------------------------------------------------
    # REST queries
    # ------------------------------------------------------------------

    async def get_block(self, slot: int) -> Optional[dict]:
        """Fetch a full beacon block for *slot*.

        Returns ``None`` if the slot is empty (404) or the block is missing.

        Args:
            slot: The slot number to query.
        """
        url = f"{self._base_url}/eth/v2/beacon/blocks/{slot}"
        session = await self._get_session()
        try:
            async with session.get(url) as resp:
                if resp.status == 404:
                    return None
                resp.raise_for_status()
                return await resp.json()
        except aiohttp.ClientError as exc:
            logger.error("Failed to fetch beacon block for slot %d: %s", slot, exc)
            return None

    async def get_proposer_duties(self, epoch: int) -> Optional[list[dict]]:
        """Return proposer duties for a given epoch.

        Args:
            epoch: The epoch to query.
        """
        url = f"{self._base_url}/eth/v1/validator/duties/proposer/{epoch}"
        session = await self._get_session()
        try:
            async with session.get(url) as resp:
                if resp.status == 404:
                    return None
                resp.raise_for_status()
                body = await resp.json()
                return body.get("data")
        except aiohttp.ClientError as exc:
            logger.error("Failed to fetch proposer duties for epoch %d: %s", epoch, exc)
            return None
