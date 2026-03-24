"""Data models for the MEV monitor."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class RelayInfo:
    """Information returned by a MEV-Boost relay for a delivered payload."""

    relay_name: str
    builder_pubkey: str
    bid_value_wei: int

    @property
    def bid_value_eth(self) -> float:
        """Return bid value in ETH."""
        return self.bid_value_wei / 1e18


@dataclass
class BlockRecord:
    """Complete record of a monitored block."""

    slot: int
    block_number: int
    proposer_index: int
    fee_recipient: str
    builder_payment_wei: int
    balance_diff_wei: int
    mev_boost: bool
    block_hash: str
    parent_hash: str
    timestamp: int
    relay_info: Optional[RelayInfo] = field(default=None)

    @property
    def builder_payment_eth(self) -> float:
        """Return builder payment in ETH."""
        return self.builder_payment_wei / 1e18

    @property
    def balance_diff_eth(self) -> float:
        """Return balance diff in ETH."""
        return self.balance_diff_wei / 1e18


@dataclass
class MissedSlotRecord:
    """Record for a slot that was missed by a target validator."""

    slot: int
    proposer_index: int
