"""Configuration loading and validation."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

import yaml

logger = logging.getLogger(__name__)


@dataclass
class RelayConfig:
    """Configuration for a single MEV-Boost relay."""

    name: str
    url: str


@dataclass
class Config:
    """Top-level application configuration."""

    beacon_url: str
    execution_url: str
    validator_indices: List[int]
    db_path: str
    relays: List[RelayConfig]
    log_level: str = "INFO"
    reconnect_delay: int = 5

    @property
    def validator_set(self) -> set[int]:
        """Return validator indices as a set for O(1) lookups."""
        return set(self.validator_indices)


def load_config(path: str | Path = "config.yaml") -> Config:
    """Load and validate configuration from a YAML file.

    Args:
        path: Path to the YAML configuration file.

    Returns:
        A populated :class:`Config` instance.

    Raises:
        FileNotFoundError: If the config file does not exist.
        ValueError: If required fields are missing or invalid.
    """
    config_path = Path(path)
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with config_path.open() as f:
        raw = yaml.safe_load(f)

    if raw is None:
        raise ValueError("Config file is empty")

    required = ["beacon_url", "execution_url", "validator_indices", "db_path", "relays"]
    for key in required:
        if key not in raw:
            raise ValueError(f"Missing required config key: {key}")

    relays = [RelayConfig(name=r["name"], url=r["url"]) for r in raw["relays"]]

    config = Config(
        beacon_url=raw["beacon_url"].rstrip("/"),
        execution_url=raw["execution_url"].rstrip("/"),
        validator_indices=[int(v) for v in raw["validator_indices"]],
        db_path=raw["db_path"],
        relays=relays,
        log_level=raw.get("log_level", "INFO"),
        reconnect_delay=int(raw.get("reconnect_delay", 5)),
    )

    logger.debug(
        "Loaded config: %d validators, %d relays",
        len(config.validator_indices),
        len(config.relays),
    )
    return config
