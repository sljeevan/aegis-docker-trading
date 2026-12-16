---
name: aegis-docker-trading
description: >-
  Use this skill whenever operating, debugging, deploying, or migrating the
  Dockerized Aegis Alpha trading stack (aegis-xm-live, aegis-dashboard-api,
  aegis-dashboard-ui, aegis-openbb, aegis-backtester, aegis-telemetry-bus).
---

# Aegis Alpha Docker Trading System Skill

Use this skill when managing `aegis-docker-trading`, verifying live/demo MT5 connections, troubleshooting dashboard telemetry, or migrating the stack to a new VPS.

## Architecture & Services (`docker-compose.yml`)

- **`aegis-xm-live`** (`trader-xm-live`, noVNC `:8081`): Wine 64-bit + XM MT5 (`terminal64.exe`), internal TCP bridge (`127.0.0.1:8888`), and multi-symbol `run_auto_trader` (`XAUUSD,BTCUSD,ETHUSD`).
- **`aegis-dashboard-api`** (`dashboard-api`, `:8788 -> 8787`): FastAPI backend + built-in HTML UI (`dashboard_v3.html`), reads Redis telemetry and SQLite trade DBs.
- **`aegis-dashboard-ui`** (`dashboard-ui`, `:5001 -> 5000`): Streamlit frontend (`atlas_trading_dashboard/app.py`).
- **`aegis-telemetry-bus`** (`telemetry-bus`, `:6379`): Redis 7 pub/sub and state hashes (`aegis:accounts`, `aegis:nodes`, `aegis:scans`).
- **`aegis-openbb`** (`openbb-service`, `:8789`): Macro & News Catalyst Guard gateway.
- **`aegis-backtester`** (`backtester`, `:8790`): Strategy Vault & live-parity backtest server.

## Core Operational Procedures

### 1. Verify Live MT5 Bridge & Account Connection
```bash
docker exec aegis-xm-live /opt/aegis_venv/bin/python -c "
import sys; sys.path.insert(0, '/app/src')
from gold_trader.brokers.socket_broker import SocketBroker
b = SocketBroker(port=8888)
print('Connected:', b.connect())
print('Account:', b.get_account_info())
print('Positions:', b.get_open_positions())
"
```

### 2. Monitor Auto-Trader & Bridge Logs
```bash
tail -f data/xm_live/trading_data/auto_trader.log
tail -n 50 data/xm_live/trading_data/bridge.log
```

### 3. Live Real-Money Safety Guardrails
`AutoTraderConfig` blocks execution on any `LIVE` account unless explicitly opted in:
- In `configs/xm_live.env`:
  - `ALLOW_LIVE_REAL=true` (passes `--allow-live-real` via `scripts/run_trader_container.sh`)
  - `EXPECTED_ACCOUNT_ID=<account_id>` (passes `--expected-account-id` to block execution if MT5 connects to a different account)
- Changes to `configs/xm_live.env` require container recreation (not just `restart`):
  ```bash
  docker compose up -d --force-recreate --no-deps trader-xm-live
  ```
- Changes to `src/` or `scripts/` only require `docker compose restart <service>` (bind-mounted).

### 4. Clear Stale Account Cache After Account Switch
When switching MT5 accounts (e.g., demo -> live), remove the old account key from Redis and restart `dashboard-api` so its in-memory `TelemetryStore` reloads cleanly:
```bash
docker exec aegis-telemetry-bus redis-cli HKEYS aegis:accounts
docker exec aegis-telemetry-bus redis-cli HDEL aegis:accounts "<old_key>"
docker compose restart dashboard-api
```
Verify both endpoints agree on `balance`, `equity`, and `unrealized_pnl`:
```bash
curl -s http://localhost:8788/api/telemetry/overview | python3 -m json.tool | head -n 30
curl -s http://localhost:8788/api/dashboard/overview | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('overall_summary'))"
```

### 5. Run Test Suite
```bash
PYTHONPATH=src python3 -m pytest tests/ -q
```

## VPS Migration Checklist

1. **On the new VPS**:
   ```bash
   git clone https://github.com/sljeevan/aegis-docker-trading.git
   cd aegis-docker-trading
   ```
2. **Transfer gitignored runtime state** (`scp`/`rsync` from old VPS):
   - `configs/xm_live.env`
   - `data/xm_live/terminal/` (portable XM MT5 binary & config)
   - `data/models/` (`*.joblib` ML models)
   - *(Optional)* `data/xm_live/trading_data/*.db` (trade history)
3. **Stop the old live node first** (never run two live engines on the same MT5 account):
   ```bash
   docker compose stop trader-xm-live
   ```
4. **Start the stack on the new VPS**:
   ```bash
   docker compose up -d --build telemetry-bus openbb-service dashboard-api dashboard-ui trader-xm-live backtester
   ```
5. **Copy any host cron jobs** (e.g., `scripts/retrain_ml_models.py` if scheduled).
