"""Core monitoring logic: ties together beacon, execution, relay, and database."""

from __future__ import annotations

import logging
from typing import Optional

from .beacon import BeaconClient
from .config import Config
from .database import Database
from .execution import ExecutionClient
from .models import BlockRecord, MissedSlotRecord, RelayInfo
from .relay import RelayClient

logger = logging.getLogger(__name__)

# Slots per epoch (mainnet constant)
SLOTS_PER_EPOCH = 32


class Monitor:
    """Orchestrates block monitoring for a set of target validators.

    For each new beacon head event the monitor:

    1. Fetches the beacon block for that slot.
    2. Checks if the proposer is in the configured validator set.
    3. Analyses the builder payment (last-tx convention + balance diff).
    4. Queries MEV-Boost relays to determine if the block was relay-delivered.
    5. Persists the result to the database.

    Args:
        config: Loaded application configuration.
        beacon: Beacon Chain client.
        execution: Execution Layer client.
        relay: MEV-Boost relay client.
        database: Persistent storage.
    """

    def __init__(
        self,
        config: Config,
        beacon: BeaconClient,
        execution: ExecutionClient,
        relay: RelayClient,
        database: Database,
    ) -> None:
        self._config = config
        self._beacon = beacon
        self._execution = execution
        self._relay = relay
        self._db = database
        self._validator_set = config.validator_set

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    async def run(self) -> None:
        """Start the monitoring loop (runs until cancelled)."""
        logger.info(
            "Starting monitor for validators: %s",
            sorted(self._validator_set),
        )
        await self._beacon.subscribe_head_events(self.handle_slot)

    # ------------------------------------------------------------------
    # Slot handler
    # ------------------------------------------------------------------

    async def handle_slot(self, slot: int) -> None:
        """Process a single beacon slot.

        Called for every new head event.  Silently skips slots where the
        proposer is not in the configured validator set.

        Args:
            slot: The beacon slot number to process.
        """
        logger.debug("Received head event: slot=%d", slot)

        block_data = await self._beacon.get_block(slot)

        if block_data is None:
            # Slot might be empty – check if a target validator should have
            # proposed at this slot and record it as missed.
            await self._handle_possible_missed_slot(slot)
            return

        try:
            message = block_data["data"]["message"]
        except (KeyError, TypeError):
            logger.warning("Unexpected block structure at slot %d", slot)
            return

        proposer_index = int(message["proposer_index"])

        if proposer_index not in self._validator_set:
            logger.debug(
                "Slot %d proposed by validator %d (not in target set)",
                slot,
                proposer_index,
            )
            return

        logger.info(
            "🎯 Target validator %d proposed slot %d – analysing…",
            proposer_index,
            slot,
        )
        await self._process_block(slot, proposer_index, message)

    # ------------------------------------------------------------------
    # Block analysis
    # ------------------------------------------------------------------

    async def _process_block(
        self, slot: int, proposer_index: int, message: dict
    ) -> None:
        """Analyse a block proposed by a target validator and store it.

        Args:
            slot: Beacon slot.
            proposer_index: Validator index of the proposer.
            message: The ``message`` field from the beacon block data.
        """
        try:
            body = message["body"]
            execution_payload = body["execution_payload"]
            fee_recipient: str = execution_payload["fee_recipient"]
            block_number: int = int(execution_payload["block_number"])
            block_hash: str = execution_payload["block_hash"]
            parent_hash: str = execution_payload["parent_hash"]
            timestamp: int = int(execution_payload["timestamp"])
        except (KeyError, TypeError, ValueError) as exc:
            logger.error(
                "Failed to parse execution payload for slot %d: %s", slot, exc
            )
            return

        # Execution layer analysis
        builder_payment = self._execution.get_builder_payment(block_number, fee_recipient)
        balance_diff = self._execution.get_balance_diff(fee_recipient, block_number)

        # MEV-Boost relay check
        relay_info: Optional[RelayInfo] = await self._relay.check_mev_boost(slot)
        mev_boost = relay_info is not None

        record = BlockRecord(
            slot=slot,
            block_number=block_number,
            proposer_index=proposer_index,
            fee_recipient=fee_recipient,
            builder_payment_wei=builder_payment,
            balance_diff_wei=balance_diff,
            mev_boost=mev_boost,
            block_hash=block_hash,
            parent_hash=parent_hash,
            timestamp=timestamp,
            relay_info=relay_info,
        )

        self._db.insert_block(record)

        if mev_boost and relay_info:
            logger.info(
                "✅ Slot %d | validator=%d | block=%d | MEV-Boost via %s "
                "| builder=%s | relay_bid=%.6f ETH | balance_diff=%.6f ETH",
                slot,
                proposer_index,
                block_number,
                relay_info.relay_name,
                relay_info.builder_pubkey[:12] + "…",
                relay_info.bid_value_eth,
                record.balance_diff_eth,
            )
        else:
            logger.info(
                "✅ Slot %d | validator=%d | block=%d | vanilla "
                "| payment=%.6f ETH | balance_diff=%.6f ETH",
                slot,
                proposer_index,
                block_number,
                record.builder_payment_eth,
                record.balance_diff_eth,
            )

    # ------------------------------------------------------------------
    # Missed slot detection
    # ------------------------------------------------------------------

    async def _handle_possible_missed_slot(self, slot: int) -> None:
        """Check proposer duties and record missed slot if applicable.

        Args:
            slot: The empty beacon slot.
        """
        epoch = slot // SLOTS_PER_EPOCH
        duties = await self._beacon.get_proposer_duties(epoch)
        if duties is None:
            return

        for duty in duties:
            try:
                duty_slot = int(duty["slot"])
                duty_validator = int(duty["validator_index"])
            except (KeyError, ValueError):
                continue

            if duty_slot == slot and duty_validator in self._validator_set:
                logger.warning(
                    "⚠️  Missed slot %d by target validator %d",
                    slot,
                    duty_validator,
                )
                self._db.insert_missed_slot(
                    MissedSlotRecord(slot=slot, proposer_index=duty_validator)
                )
                return
