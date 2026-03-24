"""Tests for the Database class."""

from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

import pytest

from src.database import Database
from src.models import BlockRecord, MissedSlotRecord, RelayInfo


@pytest.fixture
def db(tmp_path: Path) -> Database:
    """Return a connected in-memory-like Database backed by a temp file."""
    database = Database(tmp_path / "test.db")
    database.connect()
    yield database
    database.close()


def _make_block(slot: int = 1, mev_boost: bool = False, relay: RelayInfo | None = None) -> BlockRecord:
    return BlockRecord(
        slot=slot,
        block_number=100 + slot,
        proposer_index=42,
        fee_recipient="0xdeadbeef" + "0" * 32,
        builder_payment_wei=1_000_000_000_000_000_000,
        balance_diff_wei=1_000_000_000_000_000_000,
        mev_boost=mev_boost,
        block_hash="0xabcd",
        parent_hash="0x1234",
        timestamp=1700000000 + slot,
        relay_info=relay,
    )


class TestDatabaseSchema:
    def test_tables_created(self, db: Database) -> None:
        cursor = db.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
        tables = {row[0] for row in cursor.fetchall()}
        assert "blocks" in tables
        assert "missed_slots" in tables


class TestInsertBlock:
    def test_insert_basic_block(self, db: Database) -> None:
        record = _make_block(slot=10)
        db.insert_block(record)

        row = db.conn.execute("SELECT * FROM blocks WHERE slot=10").fetchone()
        assert row is not None
        assert row["slot"] == 10
        assert row["proposer_index"] == 42
        assert row["mev_boost"] == 0  # SQLite stores bool as 0/1
        assert row["relay_name"] is None

    def test_insert_mev_block(self, db: Database) -> None:
        relay = RelayInfo(
            relay_name="Flashbots",
            builder_pubkey="0x" + "aa" * 48,
            bid_value_wei=2_000_000_000_000_000_000,
        )
        record = _make_block(slot=20, mev_boost=True, relay=relay)
        db.insert_block(record)

        row = db.conn.execute("SELECT * FROM blocks WHERE slot=20").fetchone()
        assert row["mev_boost"] == 1
        assert row["relay_name"] == "Flashbots"
        assert row["relay_bid_value_eth"] == pytest.approx(2.0)

    def test_duplicate_slot_ignored(self, db: Database) -> None:
        db.insert_block(_make_block(slot=5))
        db.insert_block(_make_block(slot=5))  # should not raise

        count = db.conn.execute("SELECT COUNT(*) FROM blocks WHERE slot=5").fetchone()[0]
        assert count == 1

    def test_builder_payment_stored_as_text(self, db: Database) -> None:
        record = _make_block(slot=30)
        db.insert_block(record)

        row = db.conn.execute("SELECT builder_payment_wei FROM blocks WHERE slot=30").fetchone()
        assert isinstance(row[0], str)


class TestInsertMissedSlot:
    def test_insert_missed_slot(self, db: Database) -> None:
        record = MissedSlotRecord(slot=99, proposer_index=7)
        db.insert_missed_slot(record)

        row = db.conn.execute("SELECT * FROM missed_slots WHERE slot=99").fetchone()
        assert row is not None
        assert row["proposer_index"] == 7

    def test_duplicate_missed_slot_ignored(self, db: Database) -> None:
        db.insert_missed_slot(MissedSlotRecord(slot=100, proposer_index=8))
        db.insert_missed_slot(MissedSlotRecord(slot=100, proposer_index=8))

        count = db.conn.execute(
            "SELECT COUNT(*) FROM missed_slots WHERE slot=100"
        ).fetchone()[0]
        assert count == 1


class TestDatabaseContextManager:
    def test_context_manager(self, tmp_path: Path) -> None:
        with Database(tmp_path / "cm.db") as db:
            db.insert_block(_make_block(slot=1))
        # connection should be closed; accessing conn should raise
        with pytest.raises(RuntimeError):
            _ = db.conn
