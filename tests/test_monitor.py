"""Tests for the Monitor class."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.config import Config, RelayConfig
from src.database import Database
from src.models import RelayInfo
from src.monitor import Monitor


def _make_config() -> Config:
    return Config(
        beacon_url="http://beacon:5052",
        execution_url="http://execution:8545",
        validator_indices=[42, 99],
        db_path=":memory:",
        relays=[RelayConfig(name="Flashbots", url="https://boost-relay.flashbots.net")],
    )


def _beacon_block(slot: int, proposer_index: int) -> dict:
    """Build a minimal mock beacon block response."""
    return {
        "data": {
            "message": {
                "slot": str(slot),
                "proposer_index": str(proposer_index),
                "body": {
                    "execution_payload": {
                        "fee_recipient": "0xdeadbeef" + "0" * 32,
                        "block_number": str(1000 + slot),
                        "block_hash": "0xabcdef",
                        "parent_hash": "0x123456",
                        "timestamp": str(1700000000 + slot),
                    }
                },
            }
        }
    }


@pytest.fixture
def db(tmp_path: Path) -> Database:
    database = Database(tmp_path / "test_monitor.db")
    database.connect()
    yield database
    database.close()


@pytest.fixture
def monitor(db: Database) -> Monitor:
    config = _make_config()
    beacon = AsyncMock()
    execution = MagicMock()
    execution.get_builder_payment.return_value = 500_000_000_000_000_000
    execution.get_balance_diff.return_value = 500_000_000_000_000_000
    relay = AsyncMock()
    relay.check_mev_boost.return_value = None  # no relay by default

    return Monitor(
        config=config,
        beacon=beacon,
        execution=execution,
        relay=relay,
        database=db,
    )


class TestHandleSlot:
    @pytest.mark.asyncio
    async def test_skips_non_target_validator(self, monitor: Monitor, db: Database) -> None:
        monitor._beacon.get_block = AsyncMock(return_value=_beacon_block(10, proposer_index=999))
        await monitor.handle_slot(10)

        count = db.conn.execute("SELECT COUNT(*) FROM blocks").fetchone()[0]
        assert count == 0

    @pytest.mark.asyncio
    async def test_stores_block_for_target_validator(self, monitor: Monitor, db: Database) -> None:
        monitor._beacon.get_block = AsyncMock(return_value=_beacon_block(20, proposer_index=42))
        await monitor.handle_slot(20)

        row = db.conn.execute("SELECT * FROM blocks WHERE slot=20").fetchone()
        assert row is not None
        assert row["proposer_index"] == 42
        assert row["mev_boost"] == 0

    @pytest.mark.asyncio
    async def test_stores_mev_boost_block(self, monitor: Monitor, db: Database) -> None:
        relay_info = RelayInfo(
            relay_name="Flashbots",
            builder_pubkey="0x" + "cc" * 48,
            bid_value_wei=1_000_000_000_000_000_000,
        )
        monitor._relay.check_mev_boost = AsyncMock(return_value=relay_info)
        monitor._beacon.get_block = AsyncMock(return_value=_beacon_block(30, proposer_index=99))
        await monitor.handle_slot(30)

        row = db.conn.execute("SELECT * FROM blocks WHERE slot=30").fetchone()
        assert row is not None
        assert row["mev_boost"] == 1
        assert row["relay_name"] == "Flashbots"

    @pytest.mark.asyncio
    async def test_handles_empty_slot(self, monitor: Monitor, db: Database) -> None:
        monitor._beacon.get_block = AsyncMock(return_value=None)
        monitor._beacon.get_proposer_duties = AsyncMock(return_value=None)
        await monitor.handle_slot(50)  # should not raise

        count = db.conn.execute("SELECT COUNT(*) FROM blocks").fetchone()[0]
        assert count == 0

    @pytest.mark.asyncio
    async def test_records_missed_slot(self, monitor: Monitor, db: Database) -> None:
        monitor._beacon.get_block = AsyncMock(return_value=None)
        monitor._beacon.get_proposer_duties = AsyncMock(
            return_value=[{"slot": "60", "validator_index": "42"}]
        )
        await monitor.handle_slot(60)

        row = db.conn.execute("SELECT * FROM missed_slots WHERE slot=60").fetchone()
        assert row is not None
        assert row["proposer_index"] == 42
