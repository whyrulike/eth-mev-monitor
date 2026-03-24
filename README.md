# eth-mev-monitor

> A Python-based Ethereum MEV block monitoring service that watches a configurable set of validator indices, records builder payments to fee recipients, and detects MEV-Boost relay usage.

---

## Table of Contents

- [Overview](#overview)
- [Architecture](#architecture)
- [Requirements](#requirements)
- [Installation](#installation)
- [Configuration](#configuration)
- [Usage](#usage)
- [How It Works](#how-it-works)
- [Database Schema](#database-schema)
- [Example Output](#example-output)
- [中文说明](#中文说明)

---

## Overview

`eth-mev-monitor` subscribes to the Beacon Chain's Server-Sent Events (SSE) stream and processes every new head slot in real time.  When a block is proposed by one of the configured target validators the service:

1. Fetches the full beacon block and execution payload.
2. Calculates the builder payment to the fee recipient (last-tx MEV-Boost convention + balance diff).
3. Queries well-known MEV-Boost relays to determine whether the block was relay-delivered.
4. Persists all data to a local SQLite3 database.
5. Records any missed slots in a separate table.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    eth-mev-monitor                          │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  ┌──────────────┐    ┌──────────────────────────────────┐  │
│  │ Beacon Node  │───▶│ SSE: /eth/v1/events?topics=head  │  │
│  │   (CL)       │    │  BeaconClient.subscribe_head…    │  │
│  └──────────────┘    └─────────────┬────────────────────┘  │
│                                    │ slot number            │
│                      ┌─────────────▼────────────────────┐  │
│                      │  Monitor.handle_slot(slot)        │  │
│                      │  Is proposer_index in target set? │  │
│                      └─────────────┬──────────────────── ┘  │
│                            YES ▼    NO → skip               │
│                                                             │
│  ┌──────────────┐    ┌──────────────────────────────────┐  │
│  │ Execution    │───▶│ get_builder_payment (last tx)    │  │
│  │ Node (EL)    │    │ get_balance_diff (fee_recipient) │  │
│  └──────────────┘    └─────────────┬────────────────────┘  │
│                                    │                        │
│  ┌──────────────┐    ┌─────────────▼────────────────────┐  │
│  │ Relay APIs   │───▶│ RelayClient.check_mev_boost      │  │
│  │ (7 relays)   │    │ Concurrent queries via asyncio   │  │
│  └──────────────┘    └─────────────┬────────────────────┘  │
│                                    │                        │
│                      ┌─────────────▼────────────────────┐  │
│                      │  Database.insert_block / missed   │  │
│                      │  SQLite3: blocks, missed_slots    │  │
│                      └──────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────┘
```

### Module Overview

| Module | Responsibility |
|---|---|
| `src/main.py` | Entry point; sets up logging, wires components, handles SIGINT/SIGTERM |
| `src/config.py` | Loads and validates `config.yaml` |
| `src/beacon.py` | SSE subscription and Beacon REST API queries |
| `src/execution.py` | web3.py wrapper for Execution Layer queries |
| `src/relay.py` | Concurrent MEV-Boost relay queries |
| `src/monitor.py` | Core orchestration logic |
| `src/database.py` | SQLite3 CRUD operations |
| `src/models.py` | Typed data classes |

---

## Requirements

- Python 3.10+
- Access to a synced Beacon Node (e.g. Lighthouse, Prysm, Teku, Nimbus)
- Access to a synced Execution Node (e.g. Geth, Nethermind, Besu)

---

## Installation

```bash
# Clone the repository
git clone https://github.com/whyrulike/eth-mev-monitor.git
cd eth-mev-monitor

# (Optional) create a virtual environment
python -m venv .venv
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

---

## Configuration

Copy and edit `config.yaml`:

```yaml
# Beacon node (Consensus Layer) URL
beacon_url: "http://localhost:5052"

# Execution node URL
execution_url: "http://localhost:8545"

# Validator indices to monitor
validator_indices:
  - 12345
  - 67890

# SQLite database path
db_path: "mev_monitor.db"

# Relay URLs for MEV-Boost detection
relays:
  - name: "Flashbots"
    url: "https://boost-relay.flashbots.net"
  - name: "bloXroute Max Profit"
    url: "https://bloxroute.max-profit.blxrbdn.com"
  - name: "bloXroute Regulated"
    url: "https://bloxroute.regulated.blxrbdn.com"
  - name: "Ultrasound"
    url: "https://relay.ultrasound.money"
  - name: "Agnostic"
    url: "https://agnostic-relay.net"
  - name: "Aestus"
    url: "https://mainnet.aestus.live"
  - name: "Titan"
    url: "https://titanrelay.xyz"

# Logging level (DEBUG, INFO, WARNING, ERROR)
log_level: "INFO"

# SSE reconnect delay in seconds
reconnect_delay: 5
```

---

## Usage

```bash
# Run with default config.yaml
python -m src.main

# Run with a custom config path
python -m src.main /path/to/my-config.yaml
```

Stop the service with `Ctrl+C` (SIGINT) or `kill <PID>` (SIGTERM). The service shuts down gracefully.

### Running tests

```bash
pip install -r requirements.txt
pytest tests/ -v
```

---

## How It Works

### 1. SSE Subscription

`BeaconClient.subscribe_head_events()` connects to `/eth/v1/events?topics=head` and parses the `data:` lines in the SSE stream.  Each event contains a `slot` number.  The client reconnects automatically on failure with a configurable delay.

### 2. Validator Filtering

For each slot, the monitor fetches the beacon block via `GET /eth/v2/beacon/blocks/{slot}` and reads `proposer_index`.  If the index is not in the configured target set, the slot is skipped immediately (O(1) set lookup).

### 3. Builder Payment Analysis

Two metrics are recorded:

| Metric | Method |
|---|---|
| `builder_payment_wei` | Value (in wei) of the **last transaction** in the block, if its recipient is `fee_recipient`. This is the MEV-Boost convention: the builder places a direct ETH transfer at the end of the block as payment to the proposer. |
| `balance_diff_wei` | `balance_after - balance_before` for `fee_recipient` across the block. A useful cross-check that captures both direct transfers and coinbase transfers. |

### 4. MEV-Boost Detection

`RelayClient.check_mev_boost()` fires concurrent HTTP requests to all configured relay Data API endpoints:

```
GET /relay/v1/data/bidtraces/proposer_payload_delivered?slot={slot}
```

If any relay returns a non-empty list, the block is flagged as `mev_boost=True` and the `relay_name`, `builder_pubkey`, and relay-reported `bid_value` are stored.

### 5. Missed Slot Handling

If `get_block()` returns 404 (empty slot), the monitor fetches proposer duties for the epoch and checks whether a target validator was assigned to that slot.  If so, a record is written to `missed_slots`.

---

## Database Schema

### `blocks`

| Column | Type | Description |
|---|---|---|
| `id` | INTEGER PK | Auto-increment |
| `slot` | INTEGER UNIQUE | Beacon slot |
| `block_number` | INTEGER | EL block number |
| `proposer_index` | INTEGER | Validator index |
| `fee_recipient` | TEXT | EL fee recipient address |
| `builder_payment_wei` | TEXT | Last-tx payment in wei (text for big int) |
| `builder_payment_eth` | REAL | Last-tx payment in ETH |
| `balance_diff_wei` | TEXT | Fee recipient balance diff in wei |
| `balance_diff_eth` | REAL | Fee recipient balance diff in ETH |
| `mev_boost` | BOOLEAN | Was the block relay-delivered? |
| `relay_name` | TEXT | Name of the relay (nullable) |
| `builder_pubkey` | TEXT | Builder BLS pubkey (nullable) |
| `relay_bid_value_wei` | TEXT | Relay-reported bid in wei (nullable) |
| `relay_bid_value_eth` | REAL | Relay-reported bid in ETH (nullable) |
| `block_hash` | TEXT | EL block hash |
| `parent_hash` | TEXT | EL parent block hash |
| `timestamp` | INTEGER | EL block timestamp |
| `created_at` | TIMESTAMP | Record creation time |

### `missed_slots`

| Column | Type | Description |
|---|---|---|
| `id` | INTEGER PK | Auto-increment |
| `slot` | INTEGER UNIQUE | Beacon slot |
| `proposer_index` | INTEGER | Validator that missed the slot |
| `created_at` | TIMESTAMP | Record creation time |

---

## Example Output

```
2024-01-15T10:23:01 [INFO]  eth-mev-monitor starting up
2024-01-15T10:23:01 [INFO]  Beacon node  : http://localhost:5052
2024-01-15T10:23:01 [INFO]  Execution node: http://localhost:8545
2024-01-15T10:23:01 [INFO]  Validators   : [12345, 67890]
2024-01-15T10:23:01 [INFO]  Database     : mev_monitor.db
2024-01-15T10:23:01 [INFO]  SSE stream connected (status 200)
2024-01-15T10:23:13 [INFO]  🎯 Target validator 12345 proposed slot 8450120 – analysing…
2024-01-15T10:23:14 [INFO]  ✅ Slot 8450120 | validator=12345 | block=19223456 | MEV-Boost via Flashbots | builder=0xaabbcc… | relay_bid=0.042300 ETH | balance_diff=0.042300 ETH
2024-01-15T10:35:45 [WARNING] ⚠️  Missed slot 8450240 by target validator 67890
```

---

## 中文说明

### 项目简介

`eth-mev-monitor` 是一个基于 Python 的以太坊 MEV 区块监控服务。通过订阅 Beacon Chain 的 SSE 事件流，实时监控指定 validator 的出块情况，记录 builder 支付给 fee recipient 的收益，并判断区块是否经过 MEV-Boost relay。

### 核心功能

| 功能 | 说明 |
|---|---|
| 实时监听 | 通过 `GET /eth/v1/events?topics=head` 订阅新区块头事件 |
| Validator 过滤 | 只处理配置中指定 validator 出的区块 |
| Builder 收益分析 | 记录最后一笔交易（MEV-Boost 惯例）和 fee_recipient 余额变化 |
| MEV-Boost 检测 | 并发查询 7 个主流 relay（Flashbots、Ultrasound 等），判断是否经过 relay |
| 数据持久化 | 所有数据存入 SQLite3，包含 `blocks` 和 `missed_slots` 两张表 |
| Miss Slot 检测 | 如果目标 validator 没有出块，记录到 `missed_slots` 表 |
| 自动重连 | SSE 断线后自动重连，支持配置重连延迟 |
| 优雅退出 | 响应 SIGINT/SIGTERM 信号，安全关闭所有连接 |

### 快速开始

```bash
git clone https://github.com/whyrulike/eth-mev-monitor.git
cd eth-mev-monitor
pip install -r requirements.txt

# 编辑配置文件
vi config.yaml

# 启动监控
python -m src.main
```

### 数据存储

所有出块数据存储在 `mev_monitor.db`（SQLite3）中：
- `blocks` 表：记录每个目标 validator 的出块信息，包含 MEV 收益、relay 信息等
- `missed_slots` 表：记录目标 validator 未能出块（missed slot）的情况

可以使用任何 SQLite 工具（如 `sqlite3` CLI、DB Browser for SQLite）查看数据：

```bash
sqlite3 mev_monitor.db "SELECT slot, proposer_index, builder_payment_eth, mev_boost, relay_name FROM blocks ORDER BY slot DESC LIMIT 10;"
```