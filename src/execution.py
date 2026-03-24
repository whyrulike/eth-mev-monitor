"""Execution Layer client using web3.py for balance and transaction queries."""

from __future__ import annotations

import logging
from typing import Optional

from web3 import Web3
from web3.types import BlockData, TxData

logger = logging.getLogger(__name__)


class ExecutionClient:
    """Thin wrapper around web3.py for Execution Layer queries.

    Args:
        rpc_url: JSON-RPC URL of the Execution Node
                 (e.g. ``http://localhost:8545``).
    """

    def __init__(self, rpc_url: str) -> None:
        self._rpc_url = rpc_url
        self._w3 = Web3(Web3.HTTPProvider(rpc_url))

    @property
    def w3(self) -> Web3:
        """Return the underlying :class:`web3.Web3` instance."""
        return self._w3

    def is_connected(self) -> bool:
        """Return ``True`` if the Execution Node is reachable."""
        return self._w3.is_connected()

    # ------------------------------------------------------------------
    # Block / transaction helpers
    # ------------------------------------------------------------------

    def get_block(self, block_number: int, full_transactions: bool = True) -> Optional[BlockData]:
        """Fetch an execution block by number.

        Args:
            block_number: The block number to retrieve.
            full_transactions: Whether to include full transaction objects.

        Returns:
            The block data dict, or ``None`` on failure.
        """
        try:
            return self._w3.eth.get_block(block_number, full_transactions=full_transactions)
        except Exception as exc:
            logger.error("Failed to get block %d: %s", block_number, exc)
            return None

    def get_last_transaction(self, block_number: int) -> Optional[TxData]:
        """Return the last transaction in a block, or ``None`` if empty.

        Args:
            block_number: The execution block number.
        """
        block = self.get_block(block_number, full_transactions=True)
        if block is None or not block["transactions"]:
            return None
        return block["transactions"][-1]  # type: ignore[index]

    def get_builder_payment(self, block_number: int, fee_recipient: str) -> int:
        """Return the ETH value (in wei) of the last transaction if it targets
        *fee_recipient*, otherwise return 0.

        This implements the MEV-Boost convention where the builder places a
        direct ETH transfer to the proposer's fee recipient as the final
        transaction of the block.

        Args:
            block_number: The execution block number.
            fee_recipient: Checksummed or lowercase fee recipient address.
        """
        last_tx = self.get_last_transaction(block_number)
        if last_tx is None:
            return 0
        to_addr = last_tx.get("to")
        if to_addr and to_addr.lower() == fee_recipient.lower():
            return int(last_tx.get("value", 0))
        return 0

    # ------------------------------------------------------------------
    # Balance helpers
    # ------------------------------------------------------------------

    def get_balance(self, address: str, block_number: int) -> int:
        """Return the ETH balance (in wei) of *address* at *block_number*.

        Args:
            address: Ethereum address.
            block_number: Block number to query at.
        """
        try:
            return self._w3.eth.get_balance(
                Web3.to_checksum_address(address), block_identifier=block_number
            )
        except Exception as exc:
            logger.error(
                "Failed to get balance of %s at block %d: %s", address, block_number, exc
            )
            return 0

    def get_balance_diff(self, address: str, block_number: int) -> int:
        """Compute the balance change of *address* caused by *block_number*.

        Returns ``balance_after - balance_before``.

        Args:
            address: Ethereum address.
            block_number: The block number to compute the diff for.
        """
        before = self.get_balance(address, block_number - 1)
        after = self.get_balance(address, block_number)
        return after - before
