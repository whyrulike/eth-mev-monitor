"""Entry point for the ETH MEV monitor service."""

from __future__ import annotations

import asyncio
import logging
import signal
import sys
from pathlib import Path

import aiohttp

from .beacon import BeaconClient
from .config import load_config
from .database import Database
from .execution import ExecutionClient
from .monitor import Monitor
from .relay import RelayClient


def _setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )


async def _run(config_path: str) -> None:
    """Load config and run the monitor until cancelled."""
    config = load_config(config_path)
    _setup_logging(config.log_level)

    logger = logging.getLogger(__name__)
    logger.info("eth-mev-monitor starting up")
    logger.info("Beacon node  : %s", config.beacon_url)
    logger.info("Execution node: %s", config.execution_url)
    logger.info("Validators   : %s", config.validator_indices)
    logger.info("Database     : %s", config.db_path)

    async with aiohttp.ClientSession() as session:
        beacon = BeaconClient(
            base_url=config.beacon_url,
            reconnect_delay=config.reconnect_delay,
            session=session,
        )
        relay = RelayClient(relays=config.relays, session=session)
        execution = ExecutionClient(rpc_url=config.execution_url)

        with Database(config.db_path) as db:
            monitor = Monitor(
                config=config,
                beacon=beacon,
                execution=execution,
                relay=relay,
                database=db,
            )
            await monitor.run()


def main(config_path: str = "config.yaml") -> None:
    """Start the MEV monitor.

    Args:
        config_path: Path to the YAML configuration file.
    """
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    main_task: asyncio.Task | None = None

    def _shutdown(signum: int, frame: object) -> None:  # noqa: ARG001
        logging.getLogger(__name__).info(
            "Received signal %d – shutting down…", signum
        )
        if main_task and not main_task.done():
            main_task.cancel()

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, _shutdown)

    try:
        main_task = loop.create_task(_run(config_path))
        loop.run_until_complete(main_task)
    except asyncio.CancelledError:
        logging.getLogger(__name__).info("Monitor stopped cleanly.")
    except KeyboardInterrupt:
        logging.getLogger(__name__).info("Interrupted.")
    finally:
        loop.close()


if __name__ == "__main__":
    cfg = sys.argv[1] if len(sys.argv) > 1 else "config.yaml"
    main(cfg)
