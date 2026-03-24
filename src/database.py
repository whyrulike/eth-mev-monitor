"""SQLite3 database operations for the MEV monitor."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Optional

from .models import BlockRecord, MissedSlotRecord

logger = logging.getLogger(__name__)

_CREATE_BLOCKS = """
CREATE TABLE IF NOT EXISTS blocks (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    slot                 INTEGER UNIQUE,
    block_number         INTEGER,
    proposer_index       INTEGER,
    fee_recipient        TEXT,
    builder_payment_wei  TEXT,
    builder_payment_eth  REAL,
    balance_diff_wei     TEXT,
    balance_diff_eth     REAL,
    mev_boost            BOOLEAN,
    relay_name           TEXT,
    builder_pubkey       TEXT,
    relay_bid_value_wei  TEXT,
    relay_bid_value_eth  REAL,
    block_hash           TEXT,
    parent_hash          TEXT,
    timestamp            INTEGER,
    created_at           TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
"""

_CREATE_MISSED = """
CREATE TABLE IF NOT EXISTS missed_slots (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    slot           INTEGER UNIQUE,
    proposer_index INTEGER,
    created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
"""

_INSERT_BLOCK = """
INSERT OR IGNORE INTO blocks (
    slot, block_number, proposer_index, fee_recipient,
    builder_payment_wei, builder_payment_eth,
    balance_diff_wei, balance_diff_eth,
    mev_boost, relay_name, builder_pubkey,
    relay_bid_value_wei, relay_bid_value_eth,
    block_hash, parent_hash, timestamp
) VALUES (
    :slot, :block_number, :proposer_index, :fee_recipient,
    :builder_payment_wei, :builder_payment_eth,
    :balance_diff_wei, :balance_diff_eth,
    :mev_boost, :relay_name, :builder_pubkey,
    :relay_bid_value_wei, :relay_bid_value_eth,
    :block_hash, :parent_hash, :timestamp
)
"""

_INSERT_MISSED = """
INSERT OR IGNORE INTO missed_slots (slot, proposer_index)
VALUES (:slot, :proposer_index)
"""


class Database:
    """Thin wrapper around SQLite3 for storing block and missed-slot records.

    Args:
        db_path: Path to the SQLite3 database file.
    """

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = str(db_path)
        self._conn: Optional[sqlite3.Connection] = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        """Open the database connection and ensure schema exists."""
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._create_tables()
        logger.info("Database opened: %s", self._db_path)

    def close(self) -> None:
        """Close the database connection."""
        if self._conn:
            self._conn.close()
            self._conn = None
            logger.info("Database closed")

    def __enter__(self) -> "Database":
        self.connect()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _create_tables(self) -> None:
        assert self._conn is not None
        self._conn.execute(_CREATE_BLOCKS)
        self._conn.execute(_CREATE_MISSED)
        self._conn.commit()

    @property
    def conn(self) -> sqlite3.Connection:
        """Return the active connection, raising if not connected."""
        if self._conn is None:
            raise RuntimeError("Database is not connected. Call connect() first.")
        return self._conn

    # ------------------------------------------------------------------
    # Public write operations
    # ------------------------------------------------------------------

    def insert_block(self, record: BlockRecord) -> None:
        """Persist a :class:`BlockRecord` to the ``blocks`` table.

        Duplicate slots are silently ignored (``INSERT OR IGNORE``).

        Args:
            record: The block record to store.
        """
        relay = record.relay_info
        params = {
            "slot": record.slot,
            "block_number": record.block_number,
            "proposer_index": record.proposer_index,
            "fee_recipient": record.fee_recipient,
            "builder_payment_wei": str(record.builder_payment_wei),
            "builder_payment_eth": record.builder_payment_eth,
            "balance_diff_wei": str(record.balance_diff_wei),
            "balance_diff_eth": record.balance_diff_eth,
            "mev_boost": record.mev_boost,
            "relay_name": relay.relay_name if relay else None,
            "builder_pubkey": relay.builder_pubkey if relay else None,
            "relay_bid_value_wei": str(relay.bid_value_wei) if relay else None,
            "relay_bid_value_eth": relay.bid_value_eth if relay else None,
            "block_hash": record.block_hash,
            "parent_hash": record.parent_hash,
            "timestamp": record.timestamp,
        }
        self.conn.execute(_INSERT_BLOCK, params)
        self.conn.commit()
        logger.debug("Inserted block record for slot %d", record.slot)

    def insert_missed_slot(self, record: MissedSlotRecord) -> None:
        """Persist a :class:`MissedSlotRecord` to the ``missed_slots`` table.

        Duplicate slots are silently ignored (``INSERT OR IGNORE``).

        Args:
            record: The missed-slot record to store.
        """
        self.conn.execute(
            _INSERT_MISSED,
            {"slot": record.slot, "proposer_index": record.proposer_index},
        )
        self.conn.commit()
        logger.debug("Inserted missed slot %d", record.slot)
