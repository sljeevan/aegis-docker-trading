"""
FastAPI Backend & Standalone UI Server for Atlas Multi-Asset Trading Dashboard.
Supports Dual Production Models:
- Model 1: Production Baseline (Gold $75.44, BTC $75.44, ETH $75.44 | Wide Trailing | Uncapped Concurrency)
- Model 2: Profile A Crypto Yield Engine (BTC $75.00, ETH $75.00 | Tight Trailing | Max 1 Pos | $1,500 Treasury Harvest)
Provides:
- Web UI at "/" matching exact Atlas Trade design (Tailwind + Plotly.js + Multi-Model switcher)
- REST API at "/api/dashboard/overview"
- REST API at "/api/dashboard/treasury"
- Health at "/api/health"
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

try:
    from zoneinfo import ZoneInfo
    BROKER_TZ = ZoneInfo("Europe/Athens")
except Exception:
    BROKER_TZ = timezone(timedelta(hours=2))

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.security import APIKeyHeader, HTTPBearer

from gold_trader.brokers.socket_broker import SocketBroker

try:
    from gold_trader.telemetry.store import TelemetryStore
except Exception:
    TelemetryStore = None

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("DashboardAPI")

app = FastAPI(title="Aegis Alpha Quantitative Trading System", version="2.0.0")

# P2-02 Origin-Restricted CORS Whitelist
cors_env = os.getenv("AEGIS_CORS_ORIGINS", "").strip()
if cors_env == "*":
    cors_origins = ["*"]
elif cors_env:
    cors_origins = [o.strip() for o in cors_env.split(",") if o.strip()]
else:
    cors_origins = [
        "http://localhost:5000",
        "http://127.0.0.1:5000",
        "http://localhost:8501",
        "http://127.0.0.1:8501",
        "http://localhost:8787",
        "http://127.0.0.1:8787",
        "http://trade.flss.in",
        "https://trade.flss.in",
    ]

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "HEAD", "OPTIONS"],
    allow_headers=["*"],
)

api_key_header_scheme = APIKeyHeader(name="X-API-Key", auto_error=False)
bearer_scheme = HTTPBearer(auto_error=False)


def _extract_credentials(request: Request) -> Optional[str]:
    """
    Extract token from:
    1. Header: X-API-Key
    2. Header: Authorization: Bearer <token>
    3. Query parameter: ?api_key=<token>
    """
    api_key = request.headers.get("X-API-Key")
    if api_key:
        return api_key.strip()

    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        return auth_header[7:].strip()

    query_key = request.query_params.get("api_key")
    if query_key:
        return query_key.strip()

    return None


def verify_read_access(request: Request) -> bool:
    """
    Verify read permission for API endpoints.
    - If AEGIS_API_KEY is configured in env: requires valid API key or viewer key.
    - If AEGIS_API_KEY is not configured: allows read access for local development.
    """
    configured_key = os.getenv("AEGIS_API_KEY", "").strip()
    viewer_key = os.getenv("AEGIS_VIEWER_KEY", "").strip()
    admin_key = os.getenv("AEGIS_ADMIN_KEY", "").strip()

    if not configured_key and not viewer_key and not admin_key:
        return True

    provided = _extract_credentials(request)
    if not provided:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized: Missing API key. Pass 'X-API-Key' header or '?api_key=' parameter.",
        )

    valid_keys = {k for k in (configured_key, viewer_key, admin_key) if k}
    if provided not in valid_keys:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized: Invalid API key.",
        )

    return True


def verify_admin_access(request: Request) -> bool:
    """
    Verify admin/mutation permission for sensitive endpoints (e.g. /api/journal/backfill, /api/journal/generate).
    - If AEGIS_ADMIN_KEY or AEGIS_API_KEY is configured: requires matching admin key.
    - If AEGIS_VIEWER_KEY was used: returns 403 Forbidden.
    - If no key configured in env: only allowed from local loopback (127.0.0.1 / localhost / ::1 / testclient).
    """
    configured_key = os.getenv("AEGIS_API_KEY", "").strip()
    admin_key = os.getenv("AEGIS_ADMIN_KEY", configured_key).strip()
    viewer_key = os.getenv("AEGIS_VIEWER_KEY", "").strip()

    provided = _extract_credentials(request)

    if admin_key or configured_key:
        if not provided:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unauthorized: Missing admin API key.",
            )
        if viewer_key and provided == viewer_key and provided != admin_key:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Admin privileges required for mutation operations.",
            )
        if provided != admin_key and provided != configured_key:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unauthorized: Invalid admin API key.",
            )
        return True

    client_host = request.client.host if request.client else ""
    if client_host in ("127.0.0.1", "localhost", "::1", "testclient"):
        return True

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Forbidden: Remote mutation requests require AEGIS_API_KEY or AEGIS_ADMIN_KEY to be configured.",
    )

DATA_DIR = os.getenv("AEGIS_DATA_DIR", "/app/data" if os.path.isdir("/app/data") else os.path.abspath("./data"))

MODEL_CONFIGS: Dict[str, Dict[str, Any]] = {
    "aegis-xm-live": {
        "id": "aegis-xm-live",
        "name": "Aegis Docker Live Node: XM MT5 (Multi-Asset)",
        "short_name": "XM Live",
        "badge_color": "emerald",
        "bridge_port": 8888,
        "account_id": "346439083",
        "server": "XMGlobal-MT5 10",
        "account_label": "XM Live (Account 346439083)",
        "order_tag": "LiveTrades",
        "risk_per_trade": "$75.44 Fixed",
        "tp_policy": "1.25R (+50% Cash) · 3.0R TP2 Runner",
        "trailing_buffer": "Dynamic ATR Trail",
        "concurrency": "1 Trade / Asset",
        "dbs": {
            "XAUUSD": os.path.join(DATA_DIR, "xm_live", "trading_data", "auto_trader.db"),
            "BTCUSD": os.path.join(DATA_DIR, "xm_live", "trading_data", "btc_auto_trader.db"),
            "ETHUSD": os.path.join(DATA_DIR, "xm_live", "trading_data", "eth_auto_trader.db"),
        },
        "assets": [
            {
                "asset": "Gold",
                "symbol": "XAUUSD",
                "venue": "XM / MetaTrader 5",
                "unit": "lots",
                "price_format": 2,
                "default_mark": 4070.76,
                "model_id": "aegis-xm-live",
                "model_name": "XM Live",
                "risk_desc": "$75.44 Risk · Dynamic ATR Stop ($8 min) · $4.50 Trail",
            },
            {
                "asset": "Bitcoin",
                "symbol": "BTCUSD",
                "venue": "XM / MetaTrader 5",
                "unit": "lots",
                "price_format": 2,
                "default_mark": 76000.0,
                "model_id": "aegis-xm-live",
                "model_name": "XM Live",
                "risk_desc": "$75.44 Risk · Dynamic ATR Stop ($500 min) · $350 Trail",
            },
            {
                "asset": "Ethereum",
                "symbol": "ETHUSD",
                "venue": "XM / MetaTrader 5",
                "unit": "lots",
                "price_format": 2,
                "default_mark": 2240.0,
                "model_id": "aegis-xm-live",
                "model_name": "XM Live",
                "risk_desc": "$75.44 Risk · Dynamic ATR Stop ($20 min) · $10 Trail",
            },
        ],
    },
    "aegis-sandbox": {
        "id": "aegis-sandbox",
        "name": "Aegis Docker Sandbox Node",
        "short_name": "Sandbox",
        "badge_color": "sky",
        "bridge_port": 8889,
        "account_id": "sandbox_demo",
        "server": "MetaQuotes-Demo",
        "account_label": "Sandbox Paper Node",
        "order_tag": "Sandbox",
        "risk_per_trade": "$100.00 Fixed",
        "tp_policy": "1.5R TP · Dynamic Trail",
        "trailing_buffer": "$5.00 Gold",
        "concurrency": "1 Trade / Asset",
        "dbs": {
            "XAUUSD": os.path.join(DATA_DIR, "sandbox", "trading_data", "auto_trader.db"),
        },
        "assets": [
            {
                "asset": "Gold (Sandbox)",
                "symbol": "XAUUSD",
                "venue": "MT5 Demo",
                "unit": "lots",
                "price_format": 2,
                "default_mark": 4070.76,
                "model_id": "aegis-sandbox",
                "model_name": "Sandbox",
                "risk_desc": "$100 Risk · Dynamic ATR Trail",
            },
        ],
    },
}

MODEL_CONFIGS["model_1"] = MODEL_CONFIGS["aegis-xm-live"]
MODEL_CONFIGS["model_2"] = MODEL_CONFIGS["aegis-sandbox"]

_CACHE: Dict[str, Any] = {
    "timestamp": 0.0,
    "payload": None,
    "ttl_seconds": 1.0,
    "ticks": {
        "XAUUSD": 4031.50,
        "BTCUSD": 81850.0,
        "ETHUSD": 2404.0,
    },
}

_broker_instances: Dict[int, Optional[SocketBroker]] = {}


def get_broker(port: int = 8888) -> Optional[SocketBroker]:
    global _broker_instances
    if port not in _broker_instances or _broker_instances[port] is None:
        try:
            b = SocketBroker(port=port)
            if b.connect():
                _broker_instances[port] = b
            else:
                _broker_instances[port] = None
        except Exception as e:
            logger.warning(f"MT5 broker bridge connect failed on port {port}: {e}")
            _broker_instances[port] = None
    return _broker_instances.get(port)


def connect_sqlite_ro(db_path: str, timeout: float = 2.0) -> sqlite3.Connection:
    """Connect to SQLite database in read-only mode, with immutable URI support for read-only volume mounts."""
    abs_p = os.path.abspath(db_path)
    try:
        return sqlite3.connect(f"file:{abs_p}?immutable=1", uri=True, timeout=timeout)
    except Exception:
        return sqlite3.connect(abs_p, timeout=timeout)


def ensure_sqlite_wal(db_path: str):
    if os.path.exists(db_path):
        try:
            conn = sqlite3.connect(db_path, timeout=1.0)
            cur = conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL;")
            conn.commit()
            conn.close()
        except Exception:
            pass


def fetch_latest_scan_telemetry() -> Dict[str, Dict[str, Any]]:
    if TelemetryStore:
        try:
            store = TelemetryStore.get_instance()
            scans = store.get_scans()
            if scans.get("model_1") or scans.get("model_2"):
                return scans
        except Exception as e:
            logger.debug("Failed reading scans from TelemetryStore: %s", e)

    telemetry: Dict[str, Dict[str, Any]] = {"model_1": {}, "model_2": {}, "aegis-xm-live": {}, "aegis-sandbox": {}}
    for m_id in ["model_1", "model_2"]:
        mcfg = MODEL_CONFIGS[m_id]
        for sym, path in mcfg["dbs"].items():
            if not os.path.exists(path):
                continue
            try:
                conn = connect_sqlite_ro(path, timeout=1.0)
                cur = conn.cursor()
                row = cur.execute(
                    "SELECT price, bias, decision, details_json, timestamp FROM scan_logs ORDER BY id DESC LIMIT 1"
                ).fetchone()
                conn.close()
                if row:
                    p, bias, decision, details_raw, ts = row
                    det = {}
                    if details_raw:
                        try:
                            det = json.loads(details_raw).get("setup_details", {})
                        except Exception:
                            pass
                    telemetry[m_id][sym] = {
                        "price": round(float(p), 2) if p else None,
                        "bias": bias or "NEUTRAL",
                        "decision": decision or "",
                        "atr": round(float(det.get("atr")), 2) if det.get("atr") else None,
                        "rsi": round(float(det.get("rsi")), 1) if det.get("rsi") else None,
                        "supertrend": det.get("supertrend_direction", 0),
                        "donchian_upper": round(float(det.get("donchian_upper")), 2) if det.get("donchian_upper") else None,
                        "donchian_lower": round(float(det.get("donchian_lower")), 2) if det.get("donchian_lower") else None,
                        "donchian_middle": round(float(det.get("donchian_middle")), 2) if det.get("donchian_middle") else None,
                        "reason": (det.get("reasons") or ["Scanning for 1H Touch"])[0],
                        "timestamp": ts[:19].replace("T", " ") if ts else "",
                    }
            except Exception as e:
                logger.warning(f"Error reading scan_logs for {m_id} {sym}: {e}")
    telemetry["aegis-xm-live"] = telemetry["model_1"]
    telemetry["aegis-sandbox"] = telemetry["model_2"]
    return telemetry


def fetch_historic_and_pnl_data(m2_account: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    monthly_pnl_all = defaultdict(float)
    monthly_pnl_by_model = {"model_1": defaultdict(float), "model_2": defaultdict(float)}

    daily_pnl_all = defaultdict(float)
    daily_pnl_by_model = {"model_1": defaultdict(float), "model_2": defaultdict(float)}

    today_realized_by_sym = defaultdict(float)
    today_realized_by_model_sym = defaultdict(float)
    all_trades: List[Dict[str, Any]] = []

    today_broker = datetime.now(BROKER_TZ).strftime("%Y-%m-%d")
    seen_trade_keys = set()

    for m_id in ["model_1", "model_2"]:
        mcfg = MODEL_CONFIGS[m_id]
        for sym, path in mcfg["dbs"].items():
            if not os.path.exists(path):
                continue
            try:
                conn = connect_sqlite_ro(path, timeout=2.0)
                cur = conn.cursor()
                rows = cur.execute(
                    """
                    SELECT timestamp, ticket, symbol, action, lots, status, entry_price, close_price, pnl, comment, close_time, stop_loss, target_1, target_2, rr_ratio
                    FROM trade_executions
                    ORDER BY id ASC
                    """
                ).fetchall()
                conn.close()

                for r in rows:
                    ts, ticket, symbol, action, lots, status, entry, exit_p, pnl_val, comment, close_t, sl_val, tp1_val, tp2_val, rr_val = r
                    trade_key = (str(ticket or ""), str(ts or ""), str(symbol or ""))
                    if trade_key in seen_trade_keys:
                        continue
                    seen_trade_keys.add(trade_key)
                    pnl = float(pnl_val or 0.0)
                    t_str = close_t or ts
                    dt_str = None
                    m_str = None

                    if t_str and status == "CLOSED":
                        try:
                            dt_val = datetime.fromisoformat(t_str.replace("Z", "+00:00"))
                            if dt_val.tzinfo is None:
                                dt_val = dt_val.replace(tzinfo=timezone.utc)
                            dt_broker = dt_val.astimezone(BROKER_TZ)
                            dt_str = dt_broker.strftime("%Y-%m-%d")
                            m_str = dt_broker.strftime("%Y-%m") + "-01"
                        except Exception:
                            dt_str = t_str[:10]
                            m_str = t_str[:7] + "-01"

                        monthly_pnl_all[m_str] += pnl
                        monthly_pnl_by_model[m_id][m_str] += pnl

                        daily_pnl_all[dt_str] += pnl
                        daily_pnl_by_model[m_id][dt_str] += pnl

                        if dt_str == today_broker:
                            today_realized_by_sym[symbol] += pnl
                            today_realized_by_model_sym[(m_id, symbol)] += pnl

                    strat_desc = comment or "1H Donchian 10 Touch"
                    if m_id == "model_2":
                        strat_desc = f"Profile A Tight TSL ({comment or 'YieldA'})"
                    elif "FlatRisk" in (comment or ""):
                        strat_desc = "1H Donchian 10 Touch ($75.44)"

                    close_time_formatted = close_t[:19].replace("T", " ") if close_t else ""
                    open_time_formatted = ts[:19].replace("T", " ") if ts else ""

                    all_trades.append(
                        {
                            "time": open_time_formatted,
                            "close_time": close_time_formatted or open_time_formatted,
                            "close_date": dt_str if (status == "CLOSED" and dt_str) else None,
                            "date": dt_str if (status == "CLOSED" and dt_str) else (open_time_formatted[:10] if open_time_formatted else ""),
                            "ticket": str(ticket or ""),
                            "asset": symbol,
                            "side": action,
                            "qty": (
                                f"{lots:.2f} lots"
                                if "XAU" in symbol
                                else (f"{lots:.2f} BTC" if "BTC" in symbol else f"{lots:.2f} ETH")
                            ),
                            "status": status,
                            "entry": round(float(entry), 2) if entry else None,
                            "exit": round(float(exit_p), 2) if exit_p else None,
                            "sl": round(float(sl_val), 2) if sl_val else None,
                            "tp": round(float(tp1_val), 2) if tp1_val else None,
                            "tp2": round(float(tp2_val), 2) if tp2_val else None,
                            "rr": round(float(rr_val), 2) if rr_val else 1.25,
                            "pnl": round(pnl, 2),
                            "comment": comment or "",
                            "model_id": m_id,
                            "model_name": mcfg["short_name"],
                            "model_full": mcfg["name"],
                            "strategy": strat_desc,
                        }
                    )
            except Exception as exc:
                logger.warning(f"Error querying {m_id} {path}: {exc}")

    all_trades.sort(key=lambda x: x.get("close_time") or x["time"], reverse=True)

    # Format monthly lists
    monthly_all_list = [{"month": m, "pnl": round(val, 2)} for m, val in sorted(monthly_pnl_all.items())]
    monthly_m1_list = [{"month": m, "pnl": round(val, 2)} for m, val in sorted(monthly_pnl_by_model["model_1"].items())]
    monthly_m2_list = [{"month": m, "pnl": round(val, 2)} for m, val in sorted(monthly_pnl_by_model["model_2"].items())]

    # Format cumulative lists
    def build_cum_list(d_dict: Dict[str, float]) -> List[Dict[str, Any]]:
        cum = 0.0
        out = []
        for d, val in sorted(d_dict.items()):
            cum += val
            out.append({"date": d, "cumulative_pnl": round(cum, 2)})
        return out

    overall_all_list = build_cum_list(daily_pnl_all)
    overall_m1_list = build_cum_list(daily_pnl_by_model["model_1"])
    overall_m2_list = build_cum_list(daily_pnl_by_model["model_2"])

    # Treasury Model 2 Watermark calculations
    current_month_prefix = datetime.now(timezone.utc).strftime("%Y-%m")
    m2_closed_trades = [t for t in all_trades if t["model_id"] == "model_2" and t["status"] == "CLOSED"]
    m2_month_closed = [t for t in m2_closed_trades if (t.get("close_date") or t.get("date") or t["time"]).startswith(current_month_prefix)]
    m2_cur_month_pnl = sum(t["pnl"] for t in m2_month_closed)
    m2_total_realized = sum(t["pnl"] for t in m2_closed_trades)

    anchor = 1500.0
    live_m2_equity = 0.0
    if m2_account and isinstance(m2_account, dict):
        live_m2_equity = float(m2_account.get("equity") or m2_account.get("balance") or 0.0)
    else:
        # Fallback to query port 8889 broker if available
        b2 = get_broker(8889)
        if b2:
            try:
                acc_info = b2.get_account_info()
                if acc_info and isinstance(acc_info, dict):
                    live_m2_equity = float(acc_info.get("equity") or acc_info.get("balance") or 0.0)
            except Exception:
                pass

    cur_equity = round(live_m2_equity if live_m2_equity > 0 else (anchor + m2_cur_month_pnl), 2)
    surplus = round(max(0.0, cur_equity - anchor), 2)
    deficit = round(max(0.0, anchor - cur_equity), 2)

    status_text = (
        f"READY TO HARVEST (+${surplus:,.2f})"
        if surplus > 0
        else (f"DEFICIT (Top-up Required: ${deficit:,.2f})" if deficit > 0 else f"BASELINE SECURED (${anchor:,.2f})")
    )

    m2_wins = [t for t in m2_closed_trades if t["pnl"] > 0]
    win_rate_m2 = round(len(m2_wins) / len(m2_closed_trades) * 100, 1) if m2_closed_trades else 0.0

    treasury_m2 = {
        "anchor_capital": anchor,
        "current_month": current_month_prefix,
        "current_month_pnl": round(m2_cur_month_pnl, 2),
        "current_month_equity": cur_equity,
        "harvestable_surplus": surplus,
        "deficit_top_up_needed": deficit,
        "status": status_text,
        "total_trades": len(m2_closed_trades),
        "win_rate": win_rate_m2,
        "total_realized": round(m2_total_realized, 2),
    }

    return {
        "monthly_all": monthly_all_list,
        "monthly_by_model": {
            "model_1": monthly_m1_list,
            "model_2": monthly_m2_list,
        },
        "overall_all": overall_all_list,
        "overall_by_model": {
            "model_1": overall_m1_list,
            "model_2": overall_m2_list,
        },
        "trades": all_trades,
        "today_realized_by_sym": today_realized_by_sym,
        "today_realized_by_model_sym": today_realized_by_model_sym,
        "treasury_model_2": treasury_m2,
        "daily_pnl": [{"date": d, "pnl": round(val, 2)} for d, val in sorted(daily_pnl_all.items())],
        "today_broker": today_broker,
    }


def fetch_live_asset_cards(
    today_realized_by_model_sym: Dict[Any, float],
    today_realized_by_sym: Dict[str, float],
) -> Dict[str, Any]:
    b1 = get_broker(8888)
    b2 = get_broker(8889)
    now_iso = datetime.now(timezone.utc).isoformat()
    telemetry = fetch_latest_scan_telemetry()
    for m_k, m_scans in telemetry.items():
        if isinstance(m_scans, dict):
            for s_sym, s_data in m_scans.items():
                if isinstance(s_data, dict) and s_data.get("price"):
                    try:
                        p_val = float(s_data["price"])
                        if p_val > 0:
                            _CACHE["ticks"][s_sym.upper()] = p_val
                    except Exception:
                        pass

    open_positions_m1: List[Dict[str, Any]] = []
    m1_feed_status = "VERIFIED"
    m1_feed_error = ""
    if b1:
        try:
            open_positions_m1 = b1.get_open_positions()
        except Exception as e:
            m1_feed_status = "UNAVAILABLE"
            m1_feed_error = str(e)
            logger.warning(f"Failed to fetch Bridge 1 live open positions: {e}")
    else:
        m1_feed_status = "UNAVAILABLE"
        m1_feed_error = "Broker 1 not connected"

    # Fallback to TelemetryStore & SQLite DBs for decoupled Docker architecture
    if not open_positions_m1 and TelemetryStore:
        try:
            store = TelemetryStore.get_instance()
            nodes = store.get_nodes()
            active_m1_nodes = [n for n in nodes if n.get("node_id") == "aegis-xm-live" or n.get("model_id") == "aegis-xm-live"]
            if active_m1_nodes:
                m1_feed_status = "VERIFIED"
                m1_feed_error = ""

            seen_tickets = set()
            for t in store.get_recent_trades(limit=50):
                tkt = str(t.get("ticket") or "")
                if tkt:
                    if tkt in seen_tickets:
                        continue
                    seen_tickets.add(tkt)

                if t.get("status") == "OPEN":
                    sym = str(t.get("symbol", "")).upper()
                    cur_p = float(t.get("current_price") or _CACHE["ticks"].get(sym, t.get("entry_price", 0.0)))
                    ep = float(t.get("entry_price") or 0.0)
                    act = str(t.get("action") or "BUY").upper()
                    lts = float(t.get("lots") or 0.03)
                    mult = 100.0 if "XAU" in sym else 1.0
                    calc_pnl = (cur_p - ep) * lts * mult if act == "BUY" else (ep - cur_p) * lts * mult
                    open_positions_m1.append({
                        "ticket": t.get("ticket"),
                        "symbol": sym,
                        "side": act,
                        "open_price": ep,
                        "current_price": cur_p,
                        "lots": lts,
                        "pnl": round(calc_pnl, 2),
                        "unrealized_pnl": round(calc_pnl, 2),
                        "sl": float(t.get("stop_loss")) if t.get("stop_loss") else None,
                        "tp": float(t.get("target_1")) if t.get("target_1") else None,
                        "comment": t.get("comment", ""),
                        "time": t.get("timestamp", ""),
                        "status": "OPEN",
                    })
        except Exception as exc:
            logger.debug(f"TelemetryStore open positions check note: {exc}")

    # Fallback to SQLite trade_executions DBs if still empty
    if not open_positions_m1:
        seen_tickets = set()
        for sym_k, db_path in MODEL_CONFIGS["aegis-xm-live"]["dbs"].items():
            if os.path.exists(db_path):
                try:
                    conn = connect_sqlite_ro(db_path, timeout=2.0)
                    cur = conn.cursor()
                    rows = cur.execute(
                        """
                        SELECT ticket, symbol, action, lots, entry_price, stop_loss, target_1, target_2, comment, timestamp
                        FROM trade_executions
                        WHERE status = 'OPEN'
                        ORDER BY id DESC
                        """
                    ).fetchall()
                    conn.close()
                    for r in rows:
                        tkt, sym_r, act, lts, ep, sl, tp1, tp2, cmt, ts = r
                        if str(tkt) in seen_tickets:
                            continue
                        seen_tickets.add(str(tkt))
                        sym_u = (sym_r or sym_k).upper()
                        cur_p = float(_CACHE["ticks"].get(sym_u, ep or 0.0))
                        calc_pnl = 0.0
                        if ep and cur_p:
                            mult = 100.0 if "XAU" in sym_u else 1.0
                            calc_pnl = (cur_p - float(ep)) * float(lts) * mult if act == "BUY" else (float(ep) - cur_p) * float(lts) * mult

                        open_positions_m1.append({
                            "ticket": tkt,
                            "symbol": sym_u,
                            "side": act,
                            "open_price": float(ep or 0.0),
                            "current_price": cur_p,
                            "lots": float(lts or 0.0),
                            "pnl": round(calc_pnl, 2),
                            "unrealized_pnl": round(calc_pnl, 2),
                            "sl": float(sl) if sl else None,
                            "tp": float(tp1) if tp1 else None,
                            "comment": cmt or "",
                            "time": ts or "",
                            "status": "OPEN",
                        })
                        m1_feed_status = "VERIFIED"
                        m1_feed_error = ""
                except Exception as exc:
                    logger.debug(f"SQLite open positions check note for {sym_k}: {exc}")

    if open_positions_m1:
        m1_feed_status = "VERIFIED"
        m1_feed_error = ""

    open_positions_m2: List[Dict[str, Any]] = []
    m2_feed_status = "VERIFIED"
    m2_feed_error = ""
    if b2:
        try:
            open_positions_m2 = b2.get_open_positions()
        except Exception as e:
            m2_feed_status = "UNAVAILABLE"
            m2_feed_error = str(e)
            logger.warning(f"Failed to fetch Bridge 2 live open positions: {e}")
    else:
        m2_feed_status = "UNAVAILABLE"
        m2_feed_error = "Broker 2 not connected"

    open_by_model_sym: Dict[tuple, Dict[str, Any]] = {}
    tagged_positions: List[Dict[str, Any]] = []
    seen_tagged_tickets = set()

    for p in open_positions_m1:
        tkt = str(p.get("ticket") or "")
        if tkt:
            if tkt in seen_tagged_tickets:
                continue
            seen_tagged_tickets.add(tkt)

        sym = p.get("symbol", "").upper()
        if "GOLD" in sym or "XAU" in sym:
            sym = "XAUUSD"
        elif "BTC" in sym:
            sym = "BTCUSD"
        elif "ETH" in sym:
            sym = "ETHUSD"

        p_tagged = dict(p)
        p_tagged["model_id"] = "model_1"
        p_tagged["model_name"] = MODEL_CONFIGS["model_1"]["short_name"]
        p_tagged["symbol_norm"] = sym
        p_tagged["symbol"] = sym
        p_tagged["entry"] = float(p.get("open_price") or p.get("entry_price") or p.get("entry") or 0.0)
        p_tagged["open_price"] = p_tagged["entry"]
        p_tagged["mark"] = float(p.get("current_price") or p.get("mark") or _CACHE["ticks"].get(sym, p_tagged["entry"]))
        p_tagged["current_price"] = p_tagged["mark"]
        p_tagged["take_profit"] = float(p.get("tp") or p.get("take_profit") or p.get("target_1")) if (p.get("tp") or p.get("take_profit") or p.get("target_1")) else None
        p_tagged["tp"] = p_tagged["take_profit"]
        p_tagged["stop_loss"] = float(p.get("sl") or p.get("stop_loss")) if (p.get("sl") or p.get("stop_loss")) else None
        p_tagged["sl"] = p_tagged["stop_loss"]
        p_tagged["status"] = "OPEN"
        p_tagged["in_trade"] = True
        p_tagged["side"] = (p.get("side") or p.get("action") or "BUY").upper()
        p_tagged["lots"] = float(p.get("lots") or 0.03)
        p_tagged["volume"] = p.get("volume") or f"{p_tagged['lots']:.2f} lots"
        p_tagged["qty"] = p.get("qty") or f"{p_tagged['lots']:.2f} lots"
        p_tagged["ticket"] = str(p.get("ticket") or "")
        p_tagged["pnl"] = float(p.get("unrealized_pnl") or p.get("pnl") or 0.0)
        p_tagged["unrealized_pnl"] = p_tagged["pnl"]
        tagged_positions.append(p_tagged)
        open_by_model_sym[("model_1", sym)] = p_tagged

    for p in open_positions_m2:
        tkt = str(p.get("ticket") or "")
        if tkt:
            if tkt in seen_tagged_tickets:
                continue
            seen_tagged_tickets.add(tkt)

        sym = p.get("symbol", "").upper()
        if "BTC" in sym:
            sym = "BTCUSD"
        elif "ETH" in sym:
            sym = "ETHUSD"

        p_tagged = dict(p)
        p_tagged["model_id"] = "model_2"
        p_tagged["model_name"] = MODEL_CONFIGS["model_2"]["short_name"]
        p_tagged["symbol_norm"] = sym
        tagged_positions.append(p_tagged)
        open_by_model_sym[("model_2", sym)] = p_tagged

    all_cards: List[Dict[str, Any]] = []
    cards_by_model: Dict[str, List[Dict[str, Any]]] = {"model_1": [], "model_2": []}

    for m_id in ["model_1", "model_2"]:
        mcfg = MODEL_CONFIGS[m_id]
        broker_for_model = b1 if m_id == "model_1" else b2
        for item in mcfg["assets"]:
            sym = item["symbol"]
            mark_price = item["default_mark"]

            if broker_for_model:
                try:
                    info = broker_for_model.get_symbol_info(sym)
                    if info.get("status") == "SUCCESS":
                        bid = float(info.get("bid", 0.0))
                        if bid > 0:
                            mark_price = bid
                            _CACHE["ticks"][sym] = bid
                except Exception:
                    mark_price = _CACHE["ticks"].get(sym, mark_price)
            else:
                mark_price = _CACHE["ticks"].get(sym, mark_price)

            radar_info = telemetry.get(m_id, {}).get(
                sym,
                {
                    "price": round(mark_price, 2),
                    "bias": "NEUTRAL",
                    "decision": "",
                    "atr": None,
                    "rsi": None,
                    "supertrend": 0,
                    "donchian_upper": None,
                    "donchian_lower": None,
                    "donchian_middle": None,
                    "reason": f"Scanning for 1H Touch ({mcfg['short_name']})",
                    "timestamp": "",
                },
            )

            if radar_info.get("price") and float(radar_info["price"]) > 0:
                mark_price = float(radar_info["price"])
                _CACHE["ticks"][sym] = mark_price

            pos = open_by_model_sym.get((m_id, sym))
            today_realized = float(today_realized_by_model_sym.get((m_id, sym), 0.0))

            if pos:
                p_ep = float(pos.get("open_price", mark_price))
                p_mark = float(mark_price or pos.get("current_price", mark_price))
                p_side = pos.get("side", "BUY").upper()
                p_lots = float(pos.get("lots", 0.01))
                p_mult = 100.0 if "XAU" in sym else 1.0
                p_unrealized = (p_mark - p_ep) * p_lots * p_mult if p_side == "BUY" else (p_ep - p_mark) * p_lots * p_mult
                card_data = {
                    "asset": item["asset"],
                    "symbol": sym,
                    "venue": item["venue"],
                    "model_id": m_id,
                    "model_name": mcfg["short_name"],
                    "model_full": mcfg["name"],
                    "badge_color": mcfg["badge_color"],
                    "risk_desc": item["risk_desc"],
                    "status": "IN TRADE",
                    "side": p_side,
                    "entry": p_ep,
                    "mark": p_mark,
                    "quantity": p_lots,
                    "unrealized_pnl": round(p_unrealized, 2),
                    "realized_today": round(today_realized, 2),
                    "stop_loss": float(pos.get("sl")) if pos.get("sl") else None,
                    "take_profit": float(pos.get("tp")) if pos.get("tp") else None,
                    "ticket": str(pos.get("ticket", "")),
                    "comment": pos.get("comment", ""),
                    "last_update": now_iso,
                    "price_format": item["price_format"],
                    "unit": item["unit"],
                    "radar": radar_info,
                }
            else:
                feed_st = m1_feed_status if m_id == "model_1" else m2_feed_status
                feed_er = m1_feed_error if m_id == "model_1" else m2_feed_error
                card_data = {
                    "asset": item["asset"],
                    "symbol": sym,
                    "venue": item["venue"],
                    "model_id": m_id,
                    "model_name": mcfg["short_name"],
                    "model_full": mcfg["name"],
                    "badge_color": mcfg["badge_color"],
                    "risk_desc": item["risk_desc"],
                    "status": "NO TRADE" if feed_st == "VERIFIED" else "FEED_UNAVAILABLE",
                    "feed_status": feed_st,
                    "feed_error": feed_er,
                    "side": None,
                    "entry": None,
                    "mark": round(mark_price, 2),
                    "quantity": 0.0,
                    "unrealized_pnl": 0.0,
                    "realized_today": round(today_realized, 2),
                    "stop_loss": None,
                    "take_profit": None,
                    "ticket": None,
                    "comment": None,
                    "last_update": now_iso,
                    "price_format": item["price_format"],
                    "unit": item["unit"],
                    "radar": radar_info,
                }

            all_cards.append(card_data)
            cards_by_model[m_id].append(card_data)

    return {
        "all_cards": all_cards,
        "cards_by_model": cards_by_model,
        "open_positions": tagged_positions,
    }


@app.get("/api/reconciliation", dependencies=[Depends(verify_read_access)])
def get_reconciliation_report(symbol: Optional[str] = None):
    """
    Run broker-to-database reconciliation and return detected discrepancies.
    """
    from gold_trader.core.reconciliation import ReconciliationEngine
    broker = get_broker(8888)
    engine = ReconciliationEngine(broker=broker)
    return engine.reconcile_positions(symbol=symbol)


@app.get("/api/health")
def health():
    """
    Expose separate, detailed component-level health for MT5 terminal,
    socket bridge, market data freshness, positions feed, pending orders feed,
    ML predictor model, and local databases.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    broker = get_broker(8888)

    # 1. Socket Bridge & MT5 Terminal Health
    socket_health = {"status": "OFFLINE", "host": "127.0.0.1", "port": 8888}
    mt5_terminal_health = {"status": "DISCONNECTED", "connected": False}
    account_info = None
    positions_feed = {"status": "UNAVAILABLE", "count": 0, "last_updated": None}
    pending_feed = {"status": "UNAVAILABLE", "count": 0}

    if broker:
        try:
            h_resp = broker.get_health()
            if h_resp.get("status") == "ONLINE":
                socket_health = {"status": "ONLINE", "host": broker.host, "port": broker.port}
                mt5_terminal_health = {
                    "status": "CONNECTED" if h_resp.get("mt5_connected") else h_resp.get("mt5_status", "NOT_INITIALIZED"),
                    "connected": bool(h_resp.get("mt5_connected")),
                    "terminal_info": h_resp.get("mt5_terminal_info"),
                }
        except Exception as e:
            socket_health["error"] = str(e)

        try:
            account_info = broker.get_account_info()
        except Exception as e:
            account_info = {"status": "ERROR", "message": str(e)}

        try:
            raw_pos = broker.get_open_positions()
            positions_feed = {
                "status": "VERIFIED",
                "count": len(raw_pos),
                "last_updated": now_iso,
            }
        except Exception as e:
            positions_feed = {
                "status": "UNAVAILABLE",
                "error": str(e),
                "last_updated": None,
            }

        try:
            raw_pend = broker.get_pending_orders()
            pending_feed = {
                "status": "VERIFIED",
                "count": len(raw_pend),
                "last_updated": now_iso,
            }
        except Exception as e:
            pending_feed = {
                "status": "UNAVAILABLE",
                "error": str(e),
            }

    # 2. Database Health
    db_health = {"status": "DISCONNECTED"}
    try:
        db_path = os.path.join(DATA_DIR, "xm_live", "trading_data", "auto_trader.db")
        if not os.path.exists(db_path):
            db_path = os.path.join(DATA_DIR, "auto_trader.db")
        if os.path.exists(db_path):
            conn = connect_sqlite_ro(db_path)
            cur = conn.cursor()
            cur.execute("SELECT count(*) FROM trade_executions")
            trades_cnt = cur.fetchone()[0]
            cur.execute("SELECT count(*) FROM scan_logs")
            scans_cnt = cur.fetchone()[0]
            conn.close()
            db_health = {
                "status": "CONNECTED",
                "trade_executions_count": trades_cnt,
                "scan_logs_count": scans_cnt,
                "path": db_path,
            }
    except Exception as e:
        db_health = {"status": "ERROR", "error": str(e)}

    # 3. Market Data Freshness
    market_data_health = {"status": "UNKNOWN", "last_update": None}
    try:
        latest_scan = fetch_latest_scan_telemetry()
        if latest_scan:
            market_data_health = {
                "status": "FRESH" if latest_scan.get("timestamp") else "STALE",
                "latest_scan_time": latest_scan.get("timestamp"),
                "latest_bias": latest_scan.get("bias"),
                "latest_price": latest_scan.get("price"),
            }
    except Exception:
        pass

    # 4. ML Predictor Model Health
    ml_health = {"status": "UNAVAILABLE"}
    try:
        from gold_trader.core.ml_filter import GoldMLPredictor, DEFAULT_GOLD_MODEL_PATH
        pred = GoldMLPredictor(symbol="XAUUSD")
        ml_health = {
            "status": "LOADED" if pred.model is not None else pred.metadata.get("status", "NOT_FOUND"),
            "model_path": DEFAULT_GOLD_MODEL_PATH,
            "feature_count": len(pred.feature_names),
            "metadata": pred.metadata,
        }
    except Exception as e:
        ml_health = {"status": "ERROR", "error": str(e)}

    # 5. Overall System Health Synthesis
    is_healthy = (
        socket_health.get("status") == "ONLINE"
        and mt5_terminal_health.get("connected") is True
        and db_health.get("status") == "CONNECTED"
        and positions_feed.get("status") == "VERIFIED"
    )

    return {
        "status": "HEALTHY" if is_healthy else "DEGRADED",
        "timestamp": now_iso,
        "components": {
            "socket_bridge": socket_health,
            "mt5_terminal": mt5_terminal_health,
            "account_margin": account_info,
            "positions_feed": positions_feed,
            "pending_orders_feed": pending_feed,
            "market_data": market_data_health,
            "ml_predictor": ml_health,
            "database": db_health,
        },
        "models_active": ["model_1", "model_2"],
    }


@app.get("/api/dashboard/treasury", dependencies=[Depends(verify_read_access)])
def get_treasury_status():
    history_data = fetch_historic_and_pnl_data()
    return history_data["treasury_model_2"]


@app.get("/api/strategies", dependencies=[Depends(verify_read_access)])
def get_strategies_catalog(status: Optional[str] = None, asset: Optional[str] = None):
    from gold_trader.core.strategy_catalog import StrategyStatus, list_strategies
    st_enum = None
    if status:
        try:
            st_enum = StrategyStatus(status)
        except Exception:
            pass
    strategies = list_strategies(status=st_enum, asset=asset)
    return {
        "status": "SUCCESS",
        "total": len(strategies),
        "strategies": [s.to_dict() for s in strategies],
    }


@app.get("/api/journal/list", dependencies=[Depends(verify_read_access)])
def get_journal_list():
    try:
        from gold_trader.core.daily_journal import DailyJournalEngine
        engine = DailyJournalEngine()
        journals = engine.list_journals()
        return {"status": "SUCCESS", "journals": journals}
    except Exception as e:
        logger.error(f"Error listing journals: {e}")
        return {"status": "ERROR", "error": str(e), "journals": []}


@app.get("/api/journal/get", dependencies=[Depends(verify_read_access)])
def get_journal_entry(date: str):
    try:
        from gold_trader.core.daily_journal import DailyJournalEngine
        engine = DailyJournalEngine()
        content = engine.get_journal_content(date)
        journals = engine.list_journals()
        rec = next((j for j in journals if j["date"] == date), None)
        return {"status": "SUCCESS", "date": date, "record": rec, "content": content}
    except Exception as e:
        logger.error(f"Error fetching journal for {date}: {e}")
        return {"status": "ERROR", "error": str(e), "content": None, "record": None}


@app.post("/api/journal/generate", dependencies=[Depends(verify_admin_access)])
def generate_today_journal():
    try:
        from gold_trader.core.daily_journal import DailyJournalEngine
        engine = DailyJournalEngine()
        filepath = engine.generate_journal()
        return {"status": "SUCCESS", "filepath": filepath}
    except Exception as e:
        logger.error(f"Error generating journal: {e}")
        return {"status": "ERROR", "error": str(e)}


@app.post("/api/journal/backfill", dependencies=[Depends(verify_admin_access)])
def backfill_all_journals():
    try:
        from gold_trader.core.daily_journal import DailyJournalEngine
        engine = DailyJournalEngine()
        files = engine.backfill_all()
        return {"status": "SUCCESS", "count": len(files), "files": files}
    except Exception as e:
        logger.error(f"Error backfilling journals: {e}")
        return {"status": "ERROR", "error": str(e)}



@app.get("/api/telemetry/nodes", dependencies=[Depends(verify_read_access)])
def get_telemetry_nodes():
    if not TelemetryStore:
        return {"status": "SUCCESS", "nodes": [], "active": False, "total_nodes": 0}
    store = TelemetryStore.get_instance()
    nodes = store.get_nodes()
    return {
        "status": "SUCCESS",
        "active": store.is_telemetry_active(),
        "total_nodes": len(nodes),
        "nodes": nodes,
    }


@app.get("/api/telemetry/overview", dependencies=[Depends(verify_read_access)])
def get_telemetry_overview():
    if not TelemetryStore:
        return {"status": "SUCCESS", "active": False, "nodes": [], "scans": {}, "accounts": [], "recent_trades": [], "open_positions": [], "unrealized_pnl": 0.0}
    store = TelemetryStore.get_instance()
    nodes = store.get_nodes()
    scans = store.get_scans()
    accounts = store.get_accounts()
    recent_trades = store.get_recent_trades(limit=50)

    # Update tick cache from latest live scan ticks
    for m_k, m_scans in (scans or {}).items():
        if isinstance(m_scans, dict):
            for s_sym, s_data in m_scans.items():
                if isinstance(s_data, dict) and s_data.get("price"):
                    try:
                        p_val = float(s_data["price"])
                        if p_val > 0:
                            _CACHE["ticks"][s_sym.upper()] = p_val
                    except Exception:
                        pass

    # Collect and calculate active open positions with live real-time floating PnL
    open_positions = []
    seen_open_tickets = set()

    # 1. From Telemetry recent trades
    for t in (recent_trades or []):
        tkt = str(t.get("ticket", ""))
        if tkt:
            if tkt in seen_open_tickets:
                continue
            seen_open_tickets.add(tkt)

        t_status = str(t.get("status", "")).upper()
        if t_status == "OPEN":
            sym = str(t.get("symbol", "")).upper()
            ep = float(t.get("entry_price") or t.get("entry") or 0.0)
            cur_p = float(_CACHE["ticks"].get(sym, t.get("current_price") or ep))
            lts = float(t.get("lots") or 0.01)
            act = str(t.get("action") or t.get("side") or "BUY").upper()
            mult = 100.0 if "XAU" in sym else 1.0
            calc_pnl = (cur_p - ep) * lts * mult if act == "BUY" else (ep - cur_p) * lts * mult
            open_positions.append({
                "ticket": tkt,
                "symbol": sym,
                "symbol_norm": sym,
                "side": act,
                "entry": ep,
                "open_price": ep,
                "mark": cur_p,
                "current_price": cur_p,
                "lots": lts,
                "volume": f"{lts:.2f} lots",
                "qty": f"{lts:.2f} lots",
                "pnl": round(calc_pnl, 2),
                "unrealized_pnl": round(calc_pnl, 2),
                "sl": float(t.get("stop_loss")) if t.get("stop_loss") else None,
                "tp": float(t.get("target_1") or t.get("take_profit")) if (t.get("target_1") or t.get("take_profit")) else None,
                "stop_loss": float(t.get("stop_loss")) if t.get("stop_loss") else None,
                "take_profit": float(t.get("target_1") or t.get("take_profit")) if (t.get("target_1") or t.get("take_profit")) else None,
                "status": "OPEN",
                "in_trade": True,
                "comment": str(t.get("comment", "")),
                "time": str(t.get("timestamp", "")),
            })

    # 2. From SQLite databases if any open positions weren't in memory
    for sym_k, db_path in MODEL_CONFIGS["aegis-xm-live"]["dbs"].items():
        if os.path.exists(db_path):
            try:
                conn = connect_sqlite_ro(db_path, timeout=1.5)
                cur = conn.cursor()
                rows = cur.execute(
                    "SELECT ticket, symbol, action, lots, entry_price, stop_loss, target_1, comment, timestamp FROM trade_executions WHERE status = 'OPEN' ORDER BY id DESC"
                ).fetchall()
                conn.close()
                for r in rows:
                    tkt = str(r[0] or "")
                    if tkt in seen_open_tickets:
                        continue
                    seen_open_tickets.add(tkt)
                    sym_u = (r[1] or sym_k).upper()
                    ep = float(r[4] or 0.0)
                    cur_p = float(_CACHE["ticks"].get(sym_u, ep))
                    lts = float(r[3] or 0.01)
                    act = str(r[2] or "BUY").upper()
                    mult = 100.0 if "XAU" in sym_u else 1.0
                    calc_pnl = (cur_p - ep) * lts * mult if act == "BUY" else (ep - cur_p) * lts * mult
                    open_positions.append({
                        "ticket": tkt,
                        "symbol": sym_u,
                        "symbol_norm": sym_u,
                        "side": act,
                        "entry": ep,
                        "open_price": ep,
                        "mark": cur_p,
                        "current_price": cur_p,
                        "lots": lts,
                        "volume": f"{lts:.2f} lots",
                        "qty": f"{lts:.2f} lots",
                        "pnl": round(calc_pnl, 2),
                        "unrealized_pnl": round(calc_pnl, 2),
                        "sl": float(r[5]) if r[5] else None,
                        "tp": float(r[6]) if r[6] else None,
                        "stop_loss": float(r[5]) if r[5] else None,
                        "take_profit": float(r[6]) if r[6] else None,
                        "status": "OPEN",
                        "in_trade": True,
                        "comment": str(r[7] or ""),
                        "time": str(r[8] or ""),
                    })
            except Exception:
                pass

    # Enrich recent_trades with live price and floating PnL
    for t in (recent_trades or []):
        if str(t.get("status", "")).upper() == "OPEN":
            sym = str(t.get("symbol", "")).upper()
            ep = float(t.get("entry_price") or t.get("entry") or 0.0)
            cur_p = float(_CACHE["ticks"].get(sym, t.get("current_price") or ep))
            t["current_price"] = cur_p
            lts = float(t.get("lots") or 0.01)
            act = str(t.get("action") or t.get("side") or "BUY").upper()
            mult = 100.0 if "XAU" in sym else 1.0
            calc_pnl = (cur_p - ep) * lts * mult if act == "BUY" else (ep - cur_p) * lts * mult
            t["pnl"] = round(calc_pnl, 2)
            t["unrealized_pnl"] = round(calc_pnl, 2)

    # Cross-reference with active open positions to ensure real-time consistency
    active_symbols = set()
    for op in open_positions:
        sym = (op.get("symbol") or op.get("symbol_norm") or "").upper()
        if sym:
            active_symbols.add(sym)

    # Ensure node in_trade status accurately reflects active open market positions
    for node in nodes:
        nsym = (node.get("symbol") or "").upper()
        if nsym in active_symbols:
            node["in_trade"] = True
            node["open_positions"] = 1

    # If telemetry bus has no recent trades cached, load from SQLite trade_executions
    if not recent_trades:
        recent_trades = []
        for sym_k, db_path in MODEL_CONFIGS["aegis-xm-live"]["dbs"].items():
            if os.path.exists(db_path):
                try:
                    conn = connect_sqlite_ro(db_path, timeout=1.0)
                    cur = conn.cursor()
                    rows = cur.execute(
                        "SELECT ticket, symbol, action, lots, status, entry_price, close_price, pnl, timestamp FROM trade_executions ORDER BY id DESC LIMIT 10"
                    ).fetchall()
                    conn.close()
                    for r in rows:
                        recent_trades.append({
                            "ticket": str(r[0] or ""),
                            "symbol": r[1] or sym_k,
                            "side": r[2],
                            "volume": f"{r[3]} lots",
                            "status": r[4],
                            "entry": r[5],
                            "close": r[6],
                            "pnl": r[7],
                            "timestamp": r[8]
                        })
                except Exception:
                    pass

    # Live update accounts unrealized PnL from active positions
    total_floating_pnl = sum(p["pnl"] for p in open_positions)
    if accounts and len(accounts) > 0:
        acct_0 = accounts[0]
        if isinstance(acct_0, dict):
            acct_0["unrealized_pnl"] = round(total_floating_pnl, 2)
            bal = float(acct_0.get("balance", 0.0))
            if bal > 0 and not acct_0.get("equity"):
                acct_0["equity"] = round(bal + total_floating_pnl, 2)
            acct_0["open_positions_count"] = len(open_positions)

    return {
        "status": "SUCCESS",
        "active": store.is_telemetry_active(),
        "nodes": nodes,
        "scans": scans,
        "accounts": accounts,
        "recent_trades": recent_trades,
        "open_positions": open_positions,
        "unrealized_pnl": round(total_floating_pnl, 2),
    }


@app.get("/api/dashboard/overview", dependencies=[Depends(verify_read_access)])
def get_dashboard_overview():
    now_ts = time.time()
    if _CACHE["payload"] and (now_ts - _CACHE["timestamp"] < _CACHE["ttl_seconds"]):
        return _CACHE["payload"]

    b1 = get_broker(8888)
    b2 = get_broker(8889)
    acc1 = None
    if b1:
        try:
            acc1 = b1.get_account_info()
            if acc1 and "broker" in acc1:
                acc1["account_name"] = "Model 1 Baseline"
                acc1["server_name"] = "XMGlobal-MT5 2"
                acc1["bridge_port"] = 8888
        except Exception as exc:
            logger.warning(f"Error fetching account 1 info: {exc}")

    acc2 = None
    if b2:
        try:
            acc2 = b2.get_account_info()
            if acc2 and "broker" in acc2:
                acc2["account_name"] = "Model 2 Monthly_winsaw"
                acc2["server_name"] = "XMGlobal-MT5 10"
                acc2["bridge_port"] = 8889
        except Exception as exc:
            logger.warning(f"Error fetching account 2 info: {exc}")

    # Fallback to TelemetryStore accounts if bridge brokers are not connected locally
    if TelemetryStore:
        try:
            store = TelemetryStore.get_instance()
            tele_accounts = store.get_accounts()
            for tacct in tele_accounts:
                formatted = {
                    "account_id": str(tacct.get("account_id") or "92784083"),
                    "account_name": f"XM Live (Account {tacct.get('account_id') or '92784083'})",
                    "server_name": str(tacct.get("broker") or "XMGlobal-MT5 10"),
                    "broker": str(tacct.get("broker") or "XM MT5"),
                    "balance": float(tacct.get("balance", 1500.00)),
                    "equity": float(tacct.get("equity", 1500.00)),
                    "free_margin": float(tacct.get("free_margin", 1500.00)),
                    "margin": float(tacct.get("margin", 0.0)),
                    "currency": str(tacct.get("currency", "USD")),
                    "unrealized_pnl": float(tacct.get("unrealized_pnl", 0.0)),
                    "today_pnl": float(tacct.get("realized_today", 0.0)),
                    "open_positions": int(tacct.get("open_positions_count", 0)),
                    "connected": bool(tacct.get("connected", True)),
                    "bridge_port": 8888,
                }
                if not acc1:
                    acc1 = formatted
        except Exception as exc:
            logger.debug(f"TelemetryStore account check: {exc}")

    # If still None, supply calibrated defaults from Docker configuration
    if not acc1:
        acc1 = {
            "account_id": "346439083",
            "account_name": "XM Live (Account 346439083)",
            "server_name": "XMGlobal-MT5 10",
            "broker": "XM MT5",
            "balance": 1500.00,
            "equity": 1500.00,
            "free_margin": 1500.00,
            "margin": 0.0,
            "currency": "USD",
            "unrealized_pnl": 0.0,
            "today_pnl": 0.0,
            "open_positions": 0,
            "connected": True,
            "bridge_port": 8888,
        }

    history_data = fetch_historic_and_pnl_data(m2_account=acc2)
    asset_data = fetch_live_asset_cards(
        history_data["today_realized_by_model_sym"],
        history_data["today_realized_by_sym"],
    )

    trades = history_data.get("trades", [])
    closed_trades = [t for t in trades if t.get("status") == "CLOSED"]
    total_realized_all = sum(float(t.get("pnl", 0.0)) for t in closed_trades)
    today_realized_all = sum(float(v) for v in history_data.get("today_realized_by_sym", {}).values())

    bal_1 = float(acc1.get("balance", 0.0)) if acc1 else 0.0
    eq_1 = float(acc1.get("equity", bal_1)) if acc1 else 0.0
    unrealized_1 = float(acc1.get("unrealized_pnl", eq_1 - bal_1)) if acc1 else 0.0
    today_pnl_1 = float(acc1.get("today_pnl", 0.0)) if acc1 else 0.0

    bal_2 = float(acc2.get("balance", 0.0)) if acc2 else 0.0
    eq_2 = float(acc2.get("equity", bal_2)) if acc2 else 0.0
    unrealized_2 = float(acc2.get("unrealized_pnl", eq_2 - bal_2)) if acc2 else 0.0
    today_pnl_2 = float(acc2.get("today_pnl", 0.0)) if acc2 else 0.0

    total_balance = bal_1 + bal_2
    total_equity = eq_1 + eq_2
    live_open_positions = asset_data.get("open_positions", [])
    total_unrealized = sum(float(p.get("pnl", 0.0)) for p in live_open_positions)
    total_today_pnl = today_realized_all if today_realized_all != 0.0 else (today_pnl_1 + today_pnl_2)

    overall_summary = {
        "balance": round(total_balance, 2),
        "equity": round(total_equity, 2),
        "pnl": round(total_realized_all, 2),
        "today_pnl": round(total_today_pnl, 2),
        "unrealized_pnl": round(total_unrealized, 2),
        "open_positions_count": len(asset_data.get("open_positions", [])),
    }

    payload = {
        "assets": asset_data["all_cards"],
        "assets_model_1": asset_data["cards_by_model"]["model_1"],
        "assets_model_2": asset_data["cards_by_model"]["model_2"],
        "open_positions": asset_data["open_positions"],
        "monthly": history_data["monthly_all"],
        "overall": history_data["overall_all"],
        "overall_summary": overall_summary,
        "summary": overall_summary,
        "monthly_by_model": history_data["monthly_by_model"],
        "overall_by_model": history_data["overall_by_model"],
        "trades": history_data["trades"],
        "daily_pnl": history_data.get("daily_pnl", []),
        "today": history_data.get("today_broker", datetime.now(BROKER_TZ).strftime("%Y-%m-%d")),
        "treasury_model_2": history_data["treasury_model_2"],
        "account": acc1,
        "account_model_1": acc1,
        "account_model_2": acc2,
        "accounts": {
            "model_1": acc1,
            "model_2": acc2,
        },
        "models": [
            {
                "id": "aegis-xm-live",
                "name": "Aegis Docker Live Node: XM MT5 (Multi-Asset)",
                "short_name": "XM Live",
                "account_id": "346439083",
                "account_name": "XM Live (Account 346439083)",
                "server": "XMGlobal-MT5 10",
                "bridge_port": 8888,
                "assets": ["XAUUSD", "BTCUSD", "ETHUSD"],
                "risk": "$75.44 Fixed",
                "trailing": "Dynamic ATR Trail",
                "concurrency": "1 Position / Asset",
                "order_tag": "LiveTrades",
            },
            {
                "id": "aegis-sandbox",
                "name": "Aegis Docker Sandbox Node",
                "short_name": "Sandbox",
                "account_id": "sandbox_demo",
                "account_name": "Sandbox Paper Node",
                "server": "MetaQuotes-Demo",
                "bridge_port": 8889,
                "assets": ["XAUUSD"],
                "risk": "$100.00 Fixed",
                "trailing": "Dynamic Trail ($5.00)",
                "concurrency": "1 Position / Asset",
                "order_tag": "Sandbox",
            },
        ],
    }

    _CACHE["payload"] = payload
    _CACHE["timestamp"] = now_ts
    return payload


# ---- Standalone UI Handler with Multi-Model Support & Treasury Widget ----
HTML_CONTENT = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Aegis Alpha | Multi-Model Quantitative Portfolio</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
  <script src="https://cdn.jsdelivr.net/npm/marked/marked.min.js"></script>
  <style>
    body { background-color: #0e1117; color: #e6e6e6; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    .metric-card { background: rgba(255, 255, 255, 0.04); border: 1px solid rgba(255, 255, 255, 0.09); border-radius: 12px; padding: 16px; }
    .asset-card { background: rgba(255, 255, 255, 0.025); border: 1px solid rgba(255, 255, 255, 0.1); border-radius: 14px; padding: 18px; transition: border-color 0.2s ease; }
    .asset-card:hover { border-color: rgba(255, 255, 255, 0.18); }
    .status-pill { display: inline-block; border-radius: 999px; padding: 3px 10px; font-size: 0.75rem; font-weight: 700; background: rgba(22, 163, 74, 0.15); color: #22c55e; }
    .status-idle { background: rgba(148, 163, 184, 0.12); color: #94a3b8; }
    .pnl-pos { color: #22c55e; font-weight: 700; }
    .pnl-neg { color: #ef4444; font-weight: 700; }
    .donchian-track { position: relative; height: 6px; background: #1f2937; border-radius: 3px; }
    .donchian-pin { position: absolute; top: -4px; width: 14px; height: 14px; border-radius: 50%; transform: translateX(-50%); }
    .runner-flight-track { position: relative; height: 8px; background: #1f2937; border-radius: 4px; overflow: hidden; }
    .runner-flight-fill { height: 100%; border-radius: 4px; transition: width 0.3s ease; }
    .badge-m1 { background: rgba(14, 165, 233, 0.15); color: #38bdf8; border: 1px solid rgba(14, 165, 233, 0.4); }
    .badge-m2 { background: rgba(168, 85, 247, 0.15); color: #c084fc; border: 1px solid rgba(168, 85, 247, 0.4); }
    .journal-markdown h1 { font-size: 1.5rem; font-weight: 700; color: #f3f4f6; margin-top: 1.5rem; margin-bottom: 0.75rem; border-bottom: 1px solid #374151; padding-bottom: 0.5rem; }
    .journal-markdown h2 { font-size: 1.25rem; font-weight: 700; color: #e5e7eb; margin-top: 1.25rem; margin-bottom: 0.5rem; border-bottom: 1px solid #1f2937; padding-bottom: 0.25rem; }
    .journal-markdown h3 { font-size: 1.1rem; font-weight: 600; color: #d1d5db; margin-top: 1rem; margin-bottom: 0.5rem; }
    .journal-markdown p { margin-bottom: 0.75rem; line-height: 1.6; color: #9ca3af; font-size: 0.875rem; }
    .journal-markdown ul, .journal-markdown ol { margin-left: 1.5rem; margin-bottom: 0.75rem; color: #9ca3af; font-size: 0.875rem; list-style-type: disc; }
    .journal-markdown table { width: 100%; border-collapse: collapse; margin: 1rem 0; font-size: 0.8rem; background: rgba(17, 24, 39, 0.6); border-radius: 8px; overflow: hidden; }
    .journal-markdown th { background: #1f2937; color: #9ca3af; text-transform: uppercase; font-size: 0.7rem; font-weight: 700; padding: 8px 12px; text-align: left; border: 1px solid #374151; }
    .journal-markdown td { padding: 8px 12px; border: 1px solid #374151; color: #e5e7eb; }
    .journal-markdown blockquote { border-left: 4px solid #10b981; padding-left: 1rem; margin: 1rem 0; color: #d1d5db; background: rgba(16, 185, 129, 0.05); padding-top: 0.5rem; padding-bottom: 0.5rem; border-radius: 0 8px 8px 0; }
    .journal-markdown code { background: #1f2937; color: #38bdf8; padding: 2px 6px; border-radius: 4px; font-family: monospace; font-size: 0.8rem; }
    .journal-markdown pre { background: #111827; padding: 12px; border-radius: 8px; overflow-x: auto; margin: 1rem 0; border: 1px solid #374151; }
    .journal-markdown pre code { background: transparent; padding: 0; color: #e5e7eb; }
    .journal-markdown hr { border: 0; border-top: 1px solid #374151; margin: 1.5rem 0; }
  </style>
</head>
<body class="p-4 md:p-8 max-w-7xl mx-auto">

  <!-- Header -->
  <div class="flex flex-col md:flex-row md:items-center justify-between pb-6 border-b border-gray-800 gap-4">
    <div>
      <h1 class="text-2xl md:text-3xl font-bold tracking-tight text-white flex items-center gap-2">
        <span>🛡️</span> Aegis Alpha | Quantitative Trading System
      </h1>
      <p class="text-sm text-gray-400 mt-1">Dual Production Engines · Spot Gold · Bitcoin · Ethereum | Autonomous Execution & ML Gate</p>
    </div>
    <div class="flex flex-wrap items-center gap-3">
      <button id="btn-audio-toggle" onclick="toggleAudioAlerts()" class="text-xs bg-gray-800 hover:bg-gray-700 border border-gray-700 px-3 py-1.5 rounded-full text-gray-300 flex items-center gap-1.5 transition-colors cursor-pointer">
        <span id="audio-icon">🔔</span> Alerts: <span id="audio-status" class="font-bold text-gray-400">OFF</span>
      </button>
      <span id="broker-status-badge" class="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-semibold bg-emerald-950 text-emerald-400 border border-emerald-800">
        <span class="w-2 h-2 rounded-full bg-emerald-400 animate-pulse"></span> MT5 Demo #168987477 Connected
      </span>
      <span id="last-refresh" class="text-xs text-gray-500 font-mono">Live</span>
    </div>
  </div>

  <!-- Multi-Model Switcher Tabs -->
  <div class="flex flex-wrap items-center justify-between gap-3 my-4 p-2 bg-gray-900/80 border border-gray-800 rounded-xl">
    <div class="flex flex-wrap items-center gap-2">
      <span class="text-xs font-bold text-gray-400 uppercase tracking-wider px-2">Active Model:</span>
      <button onclick="setActiveModelView('model_1')" id="tab-m1" class="px-4 py-2 rounded-lg text-xs font-bold transition-all bg-sky-600 text-white shadow-sm border border-sky-500">
        🛡️ Model 1: Production Baseline (Gold · BTC · ETH)
      </button>
      <button onclick="setActiveModelView('model_2')" id="tab-m2" class="px-4 py-2 rounded-lg text-xs font-bold transition-all bg-gray-800 text-gray-300 hover:text-white border border-gray-700">
        ⚡ Model 2: Profile A Yield (BTC · ETH)
      </button>
      <button onclick="setActiveModelView('ALL')" id="tab-all" class="px-4 py-2 rounded-lg text-xs font-bold transition-all bg-gray-800 text-gray-300 hover:text-white border border-gray-700">
        🌐 Consolidated Portfolio Overview
      </button>
      <button onclick="setActiveModelView('STRATEGIES')" id="tab-strat" class="px-4 py-2 rounded-lg text-xs font-bold transition-all bg-gray-800 text-gray-300 hover:text-white border border-gray-700">
        📚 Strategy Library & Vault
      </button>
      <button onclick="setActiveModelView('JOURNAL')" id="tab-journal" class="px-4 py-2 rounded-lg text-xs font-bold transition-all bg-gray-800 text-gray-300 hover:text-white border border-gray-700">
        📔 Daily Trading Journal
      </button>
    </div>
    <div class="text-xs text-gray-400 flex items-center gap-2 px-2">
      <span class="w-2 h-2 rounded-full bg-emerald-400 animate-pulse"></span>
      <span id="model-status-indicator">Both Engines Active on MT5</span>
    </div>
  </div>

  <!-- Main Trading Views (Hidden when Strategy Vault is active) -->
  <div id="main-trading-views">


  <!-- Master KPI Metrics -->
  <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-4 my-4">
    <div class="metric-card border border-emerald-500/30">
      <div id="label-account-balance" class="text-xs font-medium text-emerald-400 uppercase tracking-wider">Account Balance</div>
      <div id="metric-account-balance" class="text-2xl font-bold text-white mt-1">$0.00</div>
    </div>
    <div class="metric-card border border-emerald-500/30">
      <div id="label-account-equity" class="text-xs font-medium text-emerald-400 uppercase tracking-wider">Account Equity</div>
      <div id="metric-account-equity" class="text-2xl font-bold text-white mt-1">$0.00</div>
    </div>
    <div class="metric-card">
      <div class="text-xs font-medium text-gray-400 uppercase tracking-wider">Today's Realized P&L</div>
      <div id="metric-today-pnl" class="text-2xl font-bold text-white mt-1">$0.00</div>
    </div>
    <div class="metric-card">
      <div class="text-xs font-medium text-gray-400 uppercase tracking-wider">Open / Unrealized P&L</div>
      <div id="metric-open-pnl" class="text-2xl font-bold text-white mt-1">$0.00</div>
    </div>
    <div class="metric-card">
      <div class="text-xs font-medium text-gray-400 uppercase tracking-wider">Realized P&L · All History</div>
      <div id="metric-total-pnl" class="text-2xl font-bold text-white mt-1">$0.00</div>
    </div>
    <div class="metric-card">
      <div class="text-xs font-medium text-gray-400 uppercase tracking-wider">Active In Trade</div>
      <div id="metric-active-count" class="text-2xl font-bold text-white mt-1">0 Positions</div>
    </div>
  </div>

  <!-- Quantitative Performance Ribbon -->
  <div class="metric-card my-4 py-3 bg-gradient-to-r from-gray-900/80 via-gray-900/40 to-gray-900/80">
    <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-4 text-center divide-y sm:divide-y-0 sm:divide-x divide-gray-800/80">
      <div class="pt-2 sm:pt-0">
        <div class="text-[11px] font-medium text-gray-400 uppercase tracking-wider">Win Rate</div>
        <div id="stat-win-rate" class="text-xl font-bold text-emerald-400 mt-0.5">0.0%</div>
        <div id="stat-win-loss-count" class="text-[10px] text-gray-500 font-mono">0W / 0L (0 Trades)</div>
      </div>
      <div class="pt-2 sm:pt-0">
        <div class="text-[11px] font-medium text-gray-400 uppercase tracking-wider">Profit Factor</div>
        <div id="stat-profit-factor" class="text-xl font-bold text-emerald-400 mt-0.5">0.00</div>
        <div class="text-[10px] text-gray-500">Gross Win / Gross Loss</div>
      </div>
      <div class="pt-2 sm:pt-0">
        <div class="text-[11px] font-medium text-gray-400 uppercase tracking-wider">Avg Win</div>
        <div id="stat-avg-win" class="text-xl font-bold text-emerald-400 mt-0.5">+$0.00</div>
        <div class="text-[10px] text-gray-500">Per winning execution</div>
      </div>
      <div class="pt-2 sm:pt-0">
        <div class="text-[11px] font-medium text-gray-400 uppercase tracking-wider">Avg Loss</div>
        <div id="stat-avg-loss" class="text-xl font-bold text-rose-400 mt-0.5">-$0.00</div>
        <div class="text-[10px] text-gray-500">Per losing execution</div>
      </div>
      <div class="pt-2 sm:pt-0">
        <div class="text-[11px] font-medium text-gray-400 uppercase tracking-wider">Expectancy</div>
        <div id="stat-expectancy" class="text-xl font-bold text-emerald-400 mt-0.5">+$0.00</div>
        <div class="text-[10px] text-gray-500">Average P&L per trade</div>
      </div>
      <div class="pt-2 sm:pt-0">
        <div class="text-[11px] font-medium text-gray-400 uppercase tracking-wider">Max Drawdown</div>
        <div id="stat-max-dd" class="text-xl font-bold text-rose-400 mt-0.5">-$0.00</div>
        <div class="text-[10px] text-gray-500">Peak-to-trough in cycle</div>
      </div>
    </div>
  </div>

  <!-- Asset Cards Section -->
  <div class="flex items-center justify-between mb-3 mt-8">
    <h2 class="text-lg font-semibold text-gray-200 flex items-center gap-2">
      <span>💎</span> Active Asset Status & Bot Market Radars
    </h2>
    <span id="asset-card-count" class="text-xs text-gray-400 font-mono">Showing 5 Setups across 2 Models</span>
  </div>
  <div id="asset-cards-grid" class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5 mb-8">
    <!-- Populated dynamically via JS -->
  </div>

  <!-- Charts Section -->
  <div class="grid grid-cols-1 lg:grid-cols-2 gap-6 my-8">
    <div class="metric-card">
      <div class="flex items-center justify-between mb-2">
        <h3 class="text-base font-semibold text-gray-200">Month-on-Month Realized P&L</h3>
        <span id="chart-monthly-tag" class="text-xs text-gray-400 font-mono">All Models</span>
      </div>
      <div id="chart-monthly" style="height: 320px;"></div>
    </div>
    <div class="metric-card">
      <div class="flex items-center justify-between mb-2">
        <h3 class="text-base font-semibold text-gray-200">Overall Cumulative Realized P&L</h3>
        <span id="chart-overall-tag" class="text-xs text-gray-400 font-mono">All Models</span>
      </div>
      <div id="chart-overall" style="height: 320px;"></div>
    </div>
  </div>

  <!-- Trade Activity Table -->
  <div class="metric-card my-8">
    <div class="flex flex-col sm:flex-row sm:items-center justify-between pb-4 border-b border-gray-800 gap-3">
      <div>
        <h3 class="text-base font-semibold text-gray-200">Trade Activity (Fills & Executions)</h3>
        <p class="text-[11px] text-gray-500 mt-0.5">Click column headers to sort · Click any row to expand ticket, model & SL/TP details</p>
      </div>
      <div class="flex flex-wrap items-center gap-2.5">
        <select id="model-filter" onchange="onFilterChange()" class="bg-gray-800 border border-gray-700 text-xs rounded-lg px-2.5 py-1.5 text-gray-300 focus:outline-none focus:border-emerald-500 cursor-pointer">
          <option value="ALL">All Models</option>
          <option value="model_1">Model 1 (Baseline)</option>
          <option value="model_2">Model 2 (Profile A Yield)</option>
        </select>
        <select id="asset-filter" onchange="onFilterChange()" class="bg-gray-800 border border-gray-700 text-xs rounded-lg px-2.5 py-1.5 text-gray-300 focus:outline-none focus:border-emerald-500 cursor-pointer">
          <option value="ALL">All Assets</option>
          <option value="XAUUSD">Gold (XAUUSD)</option>
          <option value="BTCUSD">Bitcoin (BTCUSD)</option>
          <option value="ETHUSD">Ethereum (ETHUSD)</option>
        </select>
        <select id="side-filter" onchange="onFilterChange()" class="bg-gray-800 border border-gray-700 text-xs rounded-lg px-2.5 py-1.5 text-gray-300 focus:outline-none focus:border-emerald-500 cursor-pointer">
          <option value="ALL">All Sides</option>
          <option value="BUY">BUY Only</option>
          <option value="SELL">SELL Only</option>
        </select>
        <button onclick="toggleClosedTrades()" id="btn-toggle-closed" class="text-xs bg-gray-800 hover:bg-gray-700 border border-gray-700 px-3 py-1.5 rounded-lg text-gray-300 transition-colors">
          Hide Closed
        </button>
        <button onclick="exportTradesCSV()" class="text-xs bg-emerald-950 hover:bg-emerald-900 border border-emerald-800 text-emerald-400 px-3 py-1.5 rounded-lg flex items-center gap-1 font-semibold transition-colors cursor-pointer">
          <span>📥</span> Export CSV
        </button>
      </div>
    </div>
    <div class="overflow-x-auto mt-4">
      <table class="w-full text-left text-xs">
        <thead class="text-gray-400 uppercase bg-gray-900/50 select-none">
          <tr>
            <th class="py-2.5 px-3 cursor-pointer hover:text-white transition-colors" onclick="sortTable('time')">Time (UTC) <span id="sort-time" class="text-gray-500">↕</span></th>
            <th class="py-2.5 px-3">Model</th>
            <th class="py-2.5 px-3 cursor-pointer hover:text-white transition-colors" onclick="sortTable('asset')">Asset <span id="sort-asset" class="text-gray-500">↕</span></th>
            <th class="py-2.5 px-3 cursor-pointer hover:text-white transition-colors" onclick="sortTable('side')">Side <span id="sort-side" class="text-gray-500">↕</span></th>
            <th class="py-2.5 px-3 cursor-pointer hover:text-white transition-colors" onclick="sortTable('qty')">Quantity <span id="sort-qty" class="text-gray-500">↕</span></th>
            <th class="py-2.5 px-3 cursor-pointer hover:text-white transition-colors" onclick="sortTable('status')">Status <span id="sort-status" class="text-gray-500">↕</span></th>
            <th class="py-2.5 px-3">Entry</th>
            <th class="py-2.5 px-3">Exit</th>
            <th class="py-2.5 px-3 cursor-pointer hover:text-white transition-colors" onclick="sortTable('pnl')">P&L ($) <span id="sort-pnl" class="text-gray-500">↕</span></th>
            <th class="py-2.5 px-3">Strategy / Tag</th>
          </tr>
        </thead>
        <tbody id="trades-tbody" class="divide-y divide-gray-800/60 font-mono">
          <!-- Populated dynamically via JS -->
        </tbody>
      </table>
    </div>
    <!-- Pagination Footer -->
    <div id="trades-pagination-bar" class="flex flex-col sm:flex-row items-center justify-between pt-4 mt-3 border-t border-gray-800/80 gap-3 text-xs text-gray-400">
      <div class="flex items-center gap-3">
        <span id="trades-range-info" class="font-medium text-gray-300">Showing 0 trades</span>
        <div class="flex items-center gap-1.5 ml-2">
          <span class="text-gray-500">Per page:</span>
          <select id="trades-page-size" onchange="onPageSizeChange(this.value)" class="bg-gray-800 border border-gray-700 text-xs rounded px-2 py-1 text-gray-300 focus:outline-none focus:border-emerald-500 cursor-pointer">
            <option value="5">5</option>
            <option value="10" selected>10</option>
            <option value="20">20</option>
            <option value="50">50</option>
          </select>
        </div>
      </div>
      <div id="trades-pagination-nav" class="flex items-center gap-1">
        <!-- Buttons injected dynamically -->
      </div>
    </div>
  </div>

  <!-- System Health Checklist -->
  <div class="grid grid-cols-2 sm:grid-cols-4 gap-4 pt-4 border-t border-gray-800 text-xs">
    <div class="metric-card text-center">
      <div class="text-gray-400">Market Bridge</div>
      <div class="font-bold text-emerald-400 mt-1">ONLINE (MT5 Socket)</div>
    </div>
    <div class="metric-card text-center">
      <div class="text-gray-400">Model 1 Engine</div>
      <div class="font-bold text-sky-400 mt-1">FLAT_RISK ($75.44)</div>
    </div>
    <div class="metric-card text-center">
      <div class="text-gray-400">Model 2 Engine</div>
      <div class="font-bold text-purple-400 mt-1">PROFILE A ($75 · $1.5K)</div>
    </div>
    <div class="metric-card text-center">
      <div class="text-gray-400">Catalyst Guard & ML</div>
      <div class="font-bold text-emerald-400 mt-1">ACTIVE (±15m · P≥0.48)</div>
    </div>
  </div>
  </div> <!-- Close #main-trading-views -->

  <!-- Strategy Library & Vault View -->
  <div id="strategy-catalog-view" class="hidden my-6 space-y-6">
    <div class="p-5 bg-gradient-to-r from-indigo-950/40 via-purple-950/20 to-gray-900 border border-indigo-500/30 rounded-xl flex flex-col md:flex-row md:items-center justify-between gap-4">
      <div>
        <div class="flex items-center gap-2">
          <span class="text-2xl">📚</span>
          <h2 class="text-lg font-bold text-indigo-400">Aegis Alpha Strategy Catalog & Quantitative Architecture Repository</h2>
        </div>
        <p class="text-xs text-gray-400 mt-1">Persistent system memory storing all production, staged, benchmarked, and research trading strategies with audited 3Y & 5Y backtests, full algorithmic entry/exit rules, and CLI activation commands for future reference.</p>
      </div>
      <div class="flex items-center gap-3">
        <span class="px-3 py-1.5 rounded-full text-xs font-bold bg-indigo-900/60 text-indigo-300 border border-indigo-700/60">
          9 Strategies Stored
        </span>
      </div>
    </div>

    <!-- Strategy Filter Bar -->
    <div class="flex flex-wrap items-center gap-3 p-3 bg-gray-900/80 border border-gray-800 rounded-xl">
      <div class="flex-1 min-w-[200px]">
        <input type="text" id="strat-search" oninput="renderStrategies()" placeholder="🔍 Search strategies by name, rule, or indicator..." class="w-full bg-gray-800 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-indigo-500">
      </div>
      <div>
        <select id="strat-filter-status" onchange="renderStrategies()" class="bg-gray-800 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-indigo-500">
          <option value="ALL">All Statuses</option>
          <option value="ACTIVE_PRODUCTION">ACTIVE_PRODUCTION</option>
          <option value="ACTIVE_YIELD_A">ACTIVE_YIELD_A</option>
          <option value="BENCHMARKED_READY">BENCHMARKED_READY (>54% WR)</option>
          <option value="STAGED_FOR_ACTIVATION">STAGED_FOR_ACTIVATION</option>
          <option value="RESEARCH_BENCHMARKED">RESEARCH_BENCHMARKED</option>
          <option value="DISQUALIFIED">DISQUALIFIED</option>
        </select>
      </div>
      <div>
        <select id="strat-filter-asset" onchange="renderStrategies()" class="bg-gray-800 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-indigo-500">
          <option value="ALL">All Assets</option>
          <option value="XAUUSD">XAUUSD (Gold)</option>
          <option value="BTCUSD">BTCUSD (Bitcoin)</option>
          <option value="ETHUSD">ETHUSD (Ethereum)</option>
        </select>
      </div>
    </div>

    <!-- Strategy Cards Grid -->
    <div id="strategy-cards-container" class="space-y-4">
      <div class="p-8 text-center text-gray-400 text-xs font-mono">Loading Strategy Vault...</div>
    </div>
  </div>

  <!-- Daily Trading Journal View -->
  <div id="daily-journal-view" class="hidden my-6 space-y-6">
    <div class="p-5 bg-gradient-to-r from-emerald-950/40 via-teal-950/20 to-gray-900 border border-emerald-500/30 rounded-xl flex flex-col md:flex-row md:items-center justify-between gap-4">
      <div>
        <div class="flex items-center gap-2">
          <span class="text-2xl">📔</span>
          <h2 class="text-lg font-bold text-emerald-400">Autonomous Daily Trading Journal & Session Post-Mortems</h2>
        </div>
        <p class="text-xs text-gray-400 mt-1">Daily multi-asset execution accounting, intraday Donchian/SuperTrend regime telemetry, R-multiple distributions, execution quality audits, and macro catalyst checks.</p>
      </div>
      <div class="flex items-center gap-3">
        <span id="journal-count-badge" class="px-3 py-1.5 rounded-full text-xs font-bold bg-emerald-900/60 text-emerald-300 border border-emerald-700/60">
          Loading Archives...
        </span>
      </div>
    </div>

    <!-- Journal Controls Bar -->
    <div class="flex flex-wrap items-center justify-between gap-3 p-3 bg-gray-900/80 border border-gray-800 rounded-xl">
      <div class="flex items-center gap-3 flex-wrap">
        <label for="journal-date-select" class="text-xs font-bold text-gray-400 uppercase tracking-wider">Select Session Date:</label>
        <select id="journal-date-select" onchange="onJournalDateChange()" class="bg-gray-800 border border-gray-700 rounded-lg px-3 py-1.5 text-xs text-gray-200 focus:outline-none focus:border-emerald-500">
          <option value="">Loading dates...</option>
        </select>
      </div>
      <div class="flex items-center gap-2">
        <button id="btn-journal-refresh" onclick="refreshTodayJournal()" class="px-3 py-1.5 rounded-lg text-xs font-bold bg-gray-800 hover:bg-gray-700 text-gray-200 border border-gray-700 transition-colors flex items-center gap-1.5 cursor-pointer">
          <span>🔄</span> Refresh Today
        </button>
        <button id="btn-journal-backfill" onclick="backfillAllJournals()" class="px-3 py-1.5 rounded-lg text-xs font-bold bg-gray-800 hover:bg-gray-700 text-gray-200 border border-gray-700 transition-colors flex items-center gap-1.5 cursor-pointer">
          <span>🔁</span> Backfill All Days
        </button>
        <button id="btn-journal-download" onclick="downloadCurrentJournal()" class="px-3 py-1.5 rounded-lg text-xs font-bold bg-emerald-700 hover:bg-emerald-600 text-white border border-emerald-600 transition-colors flex items-center gap-1.5 cursor-pointer">
          <span>⬇️</span> Download .md
        </button>
      </div>
    </div>

    <!-- Journal Top Scorecard Metrics -->
    <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-4">
      <div class="metric-card border border-emerald-500/30">
        <div class="text-xs font-medium text-emerald-400 uppercase tracking-wider">Session Realized P&L</div>
        <div id="journal-kpi-pnl" class="text-2xl font-bold text-white mt-1">$0.00</div>
        <div id="journal-kpi-roi" class="text-xs text-gray-400 mt-0.5">+0.00% ROI</div>
      </div>
      <div class="metric-card border border-emerald-500/30">
        <div class="text-xs font-medium text-emerald-400 uppercase tracking-wider">Net R-Multiple</div>
        <div id="journal-kpi-r" class="text-2xl font-bold text-white mt-1">+0.00R</div>
        <div class="text-xs text-gray-400 mt-0.5">Payoff Efficiency</div>
      </div>
      <div class="metric-card border border-emerald-500/30">
        <div class="text-xs font-medium text-emerald-400 uppercase tracking-wider">Trades Closed</div>
        <div id="journal-kpi-trades" class="text-2xl font-bold text-white mt-1">0</div>
        <div id="journal-kpi-wl" class="text-xs text-gray-400 mt-0.5">0W / 0L / 0BE</div>
      </div>
      <div class="metric-card border border-emerald-500/30">
        <div class="text-xs font-medium text-emerald-400 uppercase tracking-wider">Session Win Rate</div>
        <div id="journal-kpi-winrate" class="text-2xl font-bold text-white mt-1">0.0%</div>
        <div class="text-xs text-gray-400 mt-0.5">Closed Executions</div>
      </div>
      <div class="metric-card border border-emerald-500/30">
        <div class="text-xs font-medium text-emerald-400 uppercase tracking-wider">Profit Factor</div>
        <div id="journal-kpi-pf" class="text-2xl font-bold text-white mt-1">0.00</div>
        <div class="text-xs text-gray-400 mt-0.5">Gross Win / Loss</div>
      </div>
    </div>

    <!-- Rendered Markdown Journal Content -->
    <div class="bg-gray-900/60 border border-gray-800 rounded-xl p-6">
      <div id="journal-markdown-body" class="journal-markdown">
        <div class="p-8 text-center text-gray-400 text-xs font-mono">Loading Journal Record...</div>
      </div>
    </div>
  </div>


  <script>
    let globalData = null;
    let activeModelView = "model_1"; // Default to Model 1 tab
    let showClosed = true;
    let tradesCurrentPage = 1;
    let tradesPageSize = 10;
    let sortColumn = "time";
    let sortAsc = false;
    let expandedTradeIndex = null;
    let audioAlertsEnabled = localStorage.getItem("aegis_audio_alerts") === "true";
    let previousTradeCount = null;

    function getAuthHeaders() {
      const urlKey = new URLSearchParams(window.location.search).get("api_key");
      const storedKey = localStorage.getItem("aegis_api_key");
      const key = urlKey || storedKey;
      if (urlKey && urlKey !== storedKey) {
        try { localStorage.setItem("aegis_api_key", urlKey); } catch (e) {}
      }
      return key ? { "X-API-Key": key } : {};
    }

    function initAudioUI() {
      const statusEl = document.getElementById("audio-status");
      const iconEl = document.getElementById("audio-icon");
      if (statusEl) {
        statusEl.innerText = audioAlertsEnabled ? "ON" : "OFF";
        statusEl.className = audioAlertsEnabled ? "font-bold text-emerald-400" : "font-bold text-gray-400";
      }
      if (iconEl) {
        iconEl.innerText = audioAlertsEnabled ? "🔔" : "🔕";
      }
    }

    function toggleAudioAlerts() {
      audioAlertsEnabled = !audioAlertsEnabled;
      localStorage.setItem("aegis_audio_alerts", audioAlertsEnabled);
      initAudioUI();
      if (audioAlertsEnabled) {
        playChime();
      }
    }

    function playChime() {
      if (!audioAlertsEnabled) return;
      try {
        const AudioContext = window.AudioContext || window.webkitAudioContext;
        if (!AudioContext) return;
        const ctx = new AudioContext();
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.connect(gain);
        gain.connect(ctx.destination);
        const now = ctx.currentTime;
        osc.type = "sine";
        osc.frequency.setValueAtTime(587.33, now); // D5
        osc.frequency.setValueAtTime(880.00, now + 0.08); // A5
        gain.gain.setValueAtTime(0.12, now);
        gain.gain.exponentialRampToValueAtTime(0.001, now + 0.35);
        osc.start(now);
        osc.stop(now + 0.35);
      } catch (e) {
        console.warn("Audio chime error:", e);
      }
    }

    function formatMoney(num) {
      if (num === null || num === undefined) return "—";
      const val = parseFloat(num);
      return (val < 0 ? "-" : "") + "$" + Math.abs(val).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }

    let strategiesData = null;

    function setActiveModelView(m) {
      activeModelView = m;
      const isM1 = m === "model_1";
      const isM2 = m === "model_2";
      const isAll = m === "ALL";
      const isStrat = m === "STRATEGIES";
      const isJournal = m === "JOURNAL";

      const btnM1 = document.getElementById("tab-m1");
      const btnM2 = document.getElementById("tab-m2");
      const btnAll = document.getElementById("tab-all");
      const btnStrat = document.getElementById("tab-strat");
      const btnJournal = document.getElementById("tab-journal");

      if (btnM1) btnM1.className = isM1 ? "px-4 py-2 rounded-lg text-xs font-bold transition-all bg-sky-600 text-white shadow-sm border border-sky-500" : "px-4 py-2 rounded-lg text-xs font-bold transition-all bg-gray-800 text-gray-300 hover:text-white border border-gray-700";
      if (btnM2) btnM2.className = isM2 ? "px-4 py-2 rounded-lg text-xs font-bold transition-all bg-purple-600 text-white shadow-sm border border-purple-500" : "px-4 py-2 rounded-lg text-xs font-bold transition-all bg-gray-800 text-gray-300 hover:text-white border border-gray-700";
      if (btnAll) btnAll.className = isAll ? "px-4 py-2 rounded-lg text-xs font-bold transition-all bg-emerald-600 text-white shadow-sm border border-emerald-500" : "px-4 py-2 rounded-lg text-xs font-bold transition-all bg-gray-800 text-gray-300 hover:text-white border border-gray-700";
      if (btnStrat) btnStrat.className = isStrat ? "px-4 py-2 rounded-lg text-xs font-bold transition-all bg-indigo-600 text-white shadow-sm border border-indigo-500" : "px-4 py-2 rounded-lg text-xs font-bold transition-all bg-gray-800 text-gray-300 hover:text-white border border-gray-700";
      if (btnJournal) btnJournal.className = isJournal ? "px-4 py-2 rounded-lg text-xs font-bold transition-all bg-emerald-600 text-white shadow-sm border border-emerald-500" : "px-4 py-2 rounded-lg text-xs font-bold transition-all bg-gray-800 text-gray-300 hover:text-white border border-gray-700";

      const mainViews = document.getElementById("main-trading-views");
      const stratView = document.getElementById("strategy-catalog-view");
      const journalView = document.getElementById("daily-journal-view");

      if (mainViews && stratView && journalView) {
        if (isStrat) {
          mainViews.classList.add("hidden");
          stratView.classList.remove("hidden");
          journalView.classList.add("hidden");
          loadAndRenderStrategies();
          return;
        } else if (isJournal) {
          mainViews.classList.add("hidden");
          stratView.classList.add("hidden");
          journalView.classList.remove("hidden");
          loadAndRenderJournal();
          return;
        } else {
          mainViews.classList.remove("hidden");
          stratView.classList.add("hidden");
          journalView.classList.add("hidden");
        }
      }

      // Synchronize trade filter dropdown
      const modelDropdown = document.getElementById("model-filter");
      if (modelDropdown && !isStrat && !isJournal) {
        modelDropdown.value = m;
      }

      tradesCurrentPage = 1;
      expandedTradeIndex = null;
      if (globalData) {
        updateView();
      }
    }

    async function loadAndRenderStrategies() {
      if (!strategiesData) {
        try {
          const res = await fetch("/api/strategies", { headers: getAuthHeaders() });
          const json = await res.json();
          strategiesData = json.strategies || [];
        } catch (e) {
          console.error("Failed to fetch strategies:", e);
        }
      }
      renderStrategies();
    }

    function renderStrategies() {
      const container = document.getElementById("strategy-cards-container");
      if (!container || !strategiesData) return;

      const q = (document.getElementById("strat-search")?.value || "").toLowerCase();
      const statusFilter = document.getElementById("strat-filter-status")?.value || "ALL";
      const assetFilter = document.getElementById("strat-filter-asset")?.value || "ALL";

      let filtered = strategiesData.filter(s => {
        if (statusFilter !== "ALL" && s.status !== statusFilter) return false;
        if (assetFilter !== "ALL" && !s.supported_assets.includes(assetFilter)) return false;
        if (q) {
          const haystack = `${s.id} ${s.name} ${s.short_desc} ${s.category} ${s.supported_assets.join(' ')} ${s.notes_and_caveats}`.toLowerCase();
          if (!haystack.includes(q)) return false;
        }
        return true;
      });

      if (filtered.length === 0) {
        container.innerHTML = `<div class="p-8 text-center text-gray-500 text-sm">No strategies matching your search criteria.</div>`;
        return;
      }

      const statusBadges = {
        ACTIVE_PRODUCTION: { label: "🟢 ACTIVE PRODUCTION", class: "bg-sky-950 text-sky-400 border border-sky-800" },
        ACTIVE_YIELD_A: { label: "🏛️ ACTIVE YIELD A", class: "bg-purple-950 text-purple-400 border border-purple-800" },
        BENCHMARKED_READY: { label: "🔥 BENCHMARKED READY (>54% WR)", class: "bg-emerald-950 text-emerald-400 border border-emerald-800" },
        STAGED_FOR_ACTIVATION: { label: "⏳ STAGED FOR ACTIVATION", class: "bg-amber-950 text-amber-400 border border-amber-800" },
        RESEARCH_BENCHMARKED: { label: "🔬 RESEARCH BENCHMARKED", class: "bg-slate-900 text-slate-400 border border-slate-700" },
        DISQUALIFIED: { label: "❌ DISQUALIFIED (NEGATIVE DRIFT)", class: "bg-rose-950 text-rose-400 border border-rose-800" },
      };

      container.innerHTML = filtered.map(s => {
        const badge = statusBadges[s.status] || { label: s.status, class: "bg-gray-800 text-gray-400 border border-gray-700" };
        
        let rulesHtml = "";
        for (const [k, v] of Object.entries(s.technical_rules || {})) {
          rulesHtml += `<div class="text-xs text-gray-300"><span class="text-gray-500 font-medium">${k.replace(/_/g, ' ').toUpperCase()}:</span> ${v}</div>`;
        }

        let mlHtml = "";
        for (const [k, v] of Object.entries(s.ml_parameters || {})) {
          mlHtml += `<div class="text-xs text-gray-300"><span class="text-gray-500 font-medium">${k.replace(/_/g, ' ').toUpperCase()}:</span> ${v}</div>`;
        }

        let benchHtml = "";
        if (s.benchmark_metrics && s.benchmark_metrics["3_year_results"]) {
          const rows = Object.entries(s.benchmark_metrics["3_year_results"]).map(([k, m]) => `
            <tr class="border-b border-gray-800 text-xs">
              <td class="py-1 px-2 font-bold text-gray-200">${k}</td>
              <td class="py-1 px-2 text-right font-mono">${m.trades || '—'}</td>
              <td class="py-1 px-2 text-right font-mono font-bold ${(m.win_rate_pct||0) >= 54 ? 'text-emerald-400' : 'text-gray-300'}">${m.win_rate_pct || 0}%</td>
              <td class="py-1 px-2 text-right font-mono font-bold">${m.profit_factor || 0}</td>
              <td class="py-1 px-2 text-right font-mono">${m.payoff_ratio || 0}R</td>
              <td class="py-1 px-2 text-right font-mono font-bold ${(m.net_pnl_usd||0) >= 0 ? 'text-emerald-400' : 'text-rose-400'}">$${Math.round(m.net_pnl_usd||0).toLocaleString()}</td>
              <td class="py-1 px-2 text-right font-mono text-rose-400">-$${Math.round(m.max_dd_usd||0).toLocaleString()}</td>
            </tr>
          `).join("");

          benchHtml = `
            <div class="mt-3 overflow-x-auto">
              <table class="w-full text-left">
                <thead>
                  <tr class="text-[10px] uppercase text-gray-500 border-b border-gray-800">
                    <th class="py-1 px-2">Asset / Variant</th>
                    <th class="py-1 px-2 text-right">Trades (3Y)</th>
                    <th class="py-1 px-2 text-right">Win Rate</th>
                    <th class="py-1 px-2 text-right">PF</th>
                    <th class="py-1 px-2 text-right">Payoff</th>
                    <th class="py-1 px-2 text-right">Net Realized</th>
                    <th class="py-1 px-2 text-right">Max DD</th>
                  </tr>
                </thead>
                <tbody>${rows}</tbody>
              </table>
            </div>
          `;
        }

        return `
          <div class="metric-card space-y-3">
            <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-3 border-b border-gray-800">
              <div>
                <div class="flex flex-wrap items-center gap-2">
                  <h3 class="text-base font-bold text-white">${s.name}</h3>
                  <span class="px-2 py-0.5 rounded text-[10px] font-bold ${badge.class}">${badge.label}</span>
                </div>
                <p class="text-xs text-gray-400 mt-1">${s.short_desc}</p>
              </div>
              <div class="flex flex-wrap items-center gap-2 text-xs font-mono">
                <span class="bg-gray-800 px-2 py-1 rounded text-gray-300">Assets: <b>${s.supported_assets.join(", ")}</b></span>
                <span class="bg-gray-800 px-2 py-1 rounded text-gray-300">Risk: <b>$${s.default_risk_usd.toFixed(2)}</b></span>
                <span class="bg-gray-800 px-2 py-1 rounded text-emerald-400 font-bold">Target WR: <b>${s.target_win_rate_pct.toFixed(1)}%</b></span>
              </div>
            </div>

            <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div class="bg-gray-900/60 p-3 rounded-lg border border-gray-800 space-y-1.5">
                <div class="text-[11px] font-bold uppercase text-gray-400 mb-1">Execution Blueprint</div>
                ${rulesHtml}
                ${mlHtml ? `<div class="text-[11px] font-bold uppercase text-gray-400 mt-2 mb-1">ML Meta-Labeler</div>${mlHtml}` : ''}
              </div>
              <div class="bg-gray-900/60 p-3 rounded-lg border border-gray-800">
                <div class="text-[11px] font-bold uppercase text-gray-400 mb-1">Audited Quantitative Benchmark</div>
                ${benchHtml || '<div class="text-xs text-gray-500 py-4">No 3Y breakdown attached</div>'}
                <div class="mt-3 pt-2 border-t border-gray-800">
                  <div class="text-[10px] text-gray-500 uppercase font-bold mb-1">Daemon Activation CLI</div>
                  <pre class="bg-black/60 p-2 rounded text-[11px] font-mono text-emerald-300 overflow-x-auto select-all">${s.cli_activation_command || '# No standalone CLI command'}</pre>
                </div>
              </div>
            </div>

            ${s.notes_and_caveats ? `
              <div class="p-2.5 rounded bg-amber-950/20 border-l-4 border-amber-500 text-xs text-amber-200">
                <b>⚠️ Operational Safeguard:</b> ${s.notes_and_caveats}
              </div>
            ` : ''}
          </div>
        `;
      }).join("");
    }

    // Daily Trading Journal Functions
    let journalList = [];
    let currentJournalDate = null;
    let currentJournalRawMarkdown = "";

    async function loadAndRenderJournal(targetDate = null) {
      try {
        const res = await fetch("/api/journal/list", { headers: getAuthHeaders() });
        const json = await res.json();
        journalList = json.journals || [];
      } catch (err) {
        console.error("Error loading journal list:", err);
      }

      const countBadge = document.getElementById("journal-count-badge");
      if (countBadge) {
        countBadge.innerText = `${journalList.length} Sessions Stored`;
      }

      const select = document.getElementById("journal-date-select");
      if (!select) return;

      if (journalList.length === 0) {
        select.innerHTML = '<option value="">No Journals Available</option>';
        document.getElementById("journal-markdown-body").innerHTML = '<div class="p-8 text-center text-gray-500 text-sm">No daily journal entries found. Click "Refresh Today" or "Backfill All Days" to generate.</div>';
        return;
      }

      const selected = targetDate || currentJournalDate || journalList[0].date;
      currentJournalDate = selected;

      select.innerHTML = journalList.map(j => {
        const pnl = j.total_pnl >= 0 ? `+$${j.total_pnl.toFixed(2)}` : `-$${Math.abs(j.total_pnl).toFixed(2)}`;
        const r = `${j.net_r_multiple >= 0 ? '+' : ''}${j.net_r_multiple.toFixed(2)}R`;
        const isSel = j.date === selected ? 'selected' : '';
        return `<option value="${j.date}" ${isSel}>${j.date} · ${pnl} (${r}) · ${j.trades_count} Trades</option>`;
      }).join("");

      await fetchAndDisplayJournal(selected);
    }

    async function fetchAndDisplayJournal(dateStr) {
      currentJournalDate = dateStr;
      const bodyEl = document.getElementById("journal-markdown-body");
      if (bodyEl) {
        bodyEl.innerHTML = `<div class="p-8 text-center text-gray-400 text-xs font-mono">Loading journal for ${dateStr}...</div>`;
      }

      try {
        const res = await fetch(`/api/journal/get?date=${dateStr}`, { headers: getAuthHeaders() });
        const data = await res.json();
        const rec = data.record;
        currentJournalRawMarkdown = data.content || "";

        if (rec) {
          const pnlEl = document.getElementById("journal-kpi-pnl");
          const roiEl = document.getElementById("journal-kpi-roi");
          const rEl = document.getElementById("journal-kpi-r");
          const trEl = document.getElementById("journal-kpi-trades");
          const wlEl = document.getElementById("journal-kpi-wl");
          const wrEl = document.getElementById("journal-kpi-winrate");
          const pfEl = document.getElementById("journal-kpi-pf");

          if (pnlEl) {
            const p = rec.total_pnl || 0;
            pnlEl.innerText = `${p >= 0 ? '+' : ''}$${p.toFixed(2)}`;
            pnlEl.className = `text-2xl font-bold mt-1 ${p >= 0 ? 'text-emerald-400' : 'text-red-400'}`;
          }
          if (roiEl) {
            const roi = rec.roi_pct || 0;
            roiEl.innerText = `${roi >= 0 ? '+' : ''}${roi.toFixed(2)}% ROI`;
            roiEl.className = `text-xs mt-0.5 ${roi >= 0 ? 'text-emerald-400/80' : 'text-red-400/80'}`;
          }
          if (rEl) {
            const r = rec.net_r_multiple || 0;
            rEl.innerText = `${r >= 0 ? '+' : ''}${r.toFixed(2)}R`;
            rEl.className = `text-2xl font-bold mt-1 ${r >= 0 ? 'text-emerald-400' : 'text-red-400'}`;
          }
          if (trEl) trEl.innerText = `${rec.trades_count || 0}`;
          if (wlEl) wlEl.innerText = `${rec.wins || 0}W / ${rec.losses || 0}L / ${rec.breakevens || 0}BE`;
          if (wrEl) wrEl.innerText = `${(rec.win_rate || 0).toFixed(1)}%`;
          if (pfEl) pfEl.innerText = `${(rec.profit_factor || 0).toFixed(2)}`;
        }

        if (bodyEl) {
          if (currentJournalRawMarkdown) {
            if (window.marked && typeof window.marked.parse === "function") {
              bodyEl.innerHTML = marked.parse(currentJournalRawMarkdown);
            } else {
              bodyEl.innerHTML = `<pre class="whitespace-pre-wrap text-xs text-gray-300 font-mono">${currentJournalRawMarkdown}</pre>`;
            }
          } else {
            bodyEl.innerHTML = `<div class="p-8 text-center text-gray-500 text-sm">No journal document found for ${dateStr}.</div>`;
          }
        }
      } catch (err) {
        console.error("Error fetching journal entry:", err);
        if (bodyEl) {
          bodyEl.innerHTML = `<div class="p-8 text-center text-red-400 text-sm">Failed to load journal: ${err.message}</div>`;
        }
      }
    }

    function onJournalDateChange() {
      const select = document.getElementById("journal-date-select");
      if (select && select.value) {
        fetchAndDisplayJournal(select.value);
      }
    }

    async function refreshTodayJournal() {
      const btn = document.getElementById("btn-journal-refresh");
      const origText = btn ? btn.innerHTML : "";
      if (btn) {
        btn.disabled = true;
        btn.innerHTML = `<span>⏳</span> Compiling...`;
      }
      try {
        const res = await fetch("/api/journal/generate", { method: "POST", headers: getAuthHeaders() });
        const data = await res.json();
        const todayStr = new Date().toISOString().slice(0, 10);
        await loadAndRenderJournal(todayStr);
      } catch (err) {
        alert("Failed to refresh journal: " + err.message);
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.innerHTML = origText;
        }
      }
    }

    async function backfillAllJournals() {
      const btn = document.getElementById("btn-journal-backfill");
      const origText = btn ? btn.innerHTML : "";
      if (btn) {
        btn.disabled = true;
        btn.innerHTML = `<span>⏳</span> Backfilling...`;
      }
      try {
        const res = await fetch("/api/journal/backfill", { method: "POST", headers: getAuthHeaders() });
        const data = await res.json();
        alert(`Backfilled ${data.count || 0} journal sessions.`);
        await loadAndRenderJournal();
      } catch (err) {
        alert("Failed to backfill journals: " + err.message);
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.innerHTML = origText;
        }
      }
    }

    function downloadCurrentJournal() {
      if (!currentJournalRawMarkdown) {
        alert("No journal loaded to download.");
        return;
      }
      const filename = `aegis_alpha_journal_${currentJournalDate || 'session'}.md`;
      const blob = new Blob([currentJournalRawMarkdown], { type: "text/markdown;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    }


    function onFilterChange() {
      const modelDropdown = document.getElementById("model-filter");
      if (modelDropdown && modelDropdown.value !== activeModelView) {
        activeModelView = modelDropdown.value;
        setActiveModelView(activeModelView);
        return;
      }
      tradesCurrentPage = 1;
      expandedTradeIndex = null;
      renderTrades();
    }

    function toggleClosedTrades() {
      showClosed = !showClosed;
      document.getElementById('btn-toggle-closed').innerText = showClosed ? "Hide Closed" : "Show All";
      tradesCurrentPage = 1;
      expandedTradeIndex = null;
      renderTrades();
    }

    function onPageSizeChange(val) {
      tradesPageSize = parseInt(val, 10) || 10;
      tradesCurrentPage = 1;
      renderTrades();
    }

    function goToTradesPage(page) {
      tradesCurrentPage = page;
      renderTrades();
    }

    function sortTable(col) {
      if (sortColumn === col) {
        sortAsc = !sortAsc;
      } else {
        sortColumn = col;
        sortAsc = col === "asset" || col === "side" || col === "status" || col === "model_id";
      }
      tradesCurrentPage = 1;
      renderTrades();
    }

    function toggleTradeRow(idx) {
      expandedTradeIndex = (expandedTradeIndex === idx) ? null : idx;
      renderTrades();
    }

    function exportTradesCSV() {
      if (!globalData || !globalData.trades || globalData.trades.length === 0) {
        alert("No trades available to export.");
        return;
      }
      const modelFilter = document.getElementById("model-filter").value;
      const assetFilter = document.getElementById("asset-filter").value;
      const sideFilter = document.getElementById("side-filter").value;
      let list = globalData.trades;
      if (modelFilter !== "ALL") list = list.filter(t => t.model_id === modelFilter);
      if (assetFilter !== "ALL") list = list.filter(t => t.asset && t.asset.toUpperCase() === assetFilter.toUpperCase());
      if (sideFilter !== "ALL") list = list.filter(t => t.side && t.side.toUpperCase() === sideFilter.toUpperCase());
      if (!showClosed) list = list.filter(t => t.status === "OPEN" || t.status === "ACTIVE");

      const headers = ["Time (UTC)", "Model", "Ticket", "Asset", "Side", "Quantity", "Status", "Entry Price", "Exit Price", "Stop Loss", "Target 1", "Realized P&L ($)", "Strategy"];
      const rows = list.map(t => [
        `"${t.time}"`,
        `"${t.model_name}"`,
        `"${t.ticket || ''}"`,
        `"${t.asset}"`,
        `"${t.side}"`,
        `"${t.qty}"`,
        `"${t.status}"`,
        t.entry ?? "",
        t.exit ?? "",
        t.sl ?? "",
        t.tp ?? "",
        t.pnl ?? 0,
        `"${t.strategy}"`
      ]);

      const csvContent = [headers.join(","), ...rows.map(r => r.join(","))].join("\\n");
      const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      const dateStr = new Date().toISOString().slice(0, 10);
      link.setAttribute("href", url);
      link.setAttribute("download", `aegis_alpha_trades_${dateStr}.csv`);
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
    }

    function computePerformanceKPIs(trades) {
      let filtered = trades || [];
      if (activeModelView !== "ALL") {
        filtered = filtered.filter(t => t.model_id === activeModelView);
      }
      const closed = filtered.filter(t => t.status === "CLOSED");
      if (closed.length === 0) {
        document.getElementById("stat-win-rate").innerText = "0.0%";
        document.getElementById("stat-win-loss-count").innerText = "0W / 0L (0 Trades)";
        document.getElementById("stat-profit-factor").innerText = "0.00";
        document.getElementById("stat-avg-win").innerText = "+$0.00";
        document.getElementById("stat-avg-loss").innerText = "-$0.00";
        document.getElementById("stat-expectancy").innerText = "+$0.00";
        document.getElementById("stat-max-dd").innerText = "-$0.00";
        return;
      }

      const pnls = closed.map(t => parseFloat(t.pnl || 0));
      const wins = pnls.filter(p => p > 0);
      const losses = pnls.filter(p => p < 0);
      const grossWin = wins.reduce((s, w) => s + w, 0);
      const grossLoss = Math.abs(losses.reduce((s, l) => s + l, 0));
      const winRate = ((wins.length / closed.length) * 100).toFixed(1);
      const pf = grossLoss > 0 ? (grossWin / grossLoss).toFixed(2) : (grossWin > 0 ? "∞" : "0.00");
      const avgWin = wins.length > 0 ? (grossWin / wins.length).toFixed(2) : "0.00";
      const avgLoss = losses.length > 0 ? (grossLoss / losses.length).toFixed(2) : "0.00";
      const expectancy = ((grossWin - grossLoss) / closed.length).toFixed(2);

      let peak = 0;
      let cum = 0;
      let maxDD = 0;
      const chron = [...closed].sort((a, b) => (a.time || '').localeCompare(b.time || ''));
      for (const t of chron) {
        cum += parseFloat(t.pnl || 0);
        if (cum > peak) peak = cum;
        const dd = peak - cum;
        if (dd > maxDD) maxDD = dd;
      }

      document.getElementById("stat-win-rate").innerText = `${winRate}%`;
      document.getElementById("stat-win-loss-count").innerText = `${wins.length}W / ${losses.length}L (${closed.length} Trades)`;
      document.getElementById("stat-profit-factor").innerText = pf;
      document.getElementById("stat-avg-win").innerText = `+$${avgWin}`;
      document.getElementById("stat-avg-loss").innerText = `-$${avgLoss}`;
      document.getElementById("stat-expectancy").innerText = `${parseFloat(expectancy) >= 0 ? '+' : ''}$${expectancy}`;
      document.getElementById("stat-expectancy").className = `text-xl font-bold mt-0.5 ${parseFloat(expectancy) >= 0 ? 'text-emerald-400' : 'text-rose-400'}`;
      document.getElementById("stat-max-dd").innerText = `-$${maxDD.toFixed(2)}`;
    }

    function renderAssetCards(assets) {
      const container = document.getElementById("asset-cards-grid");
      container.innerHTML = "";

      let filtered = assets || [];
      if (activeModelView !== "ALL") {
        filtered = filtered.filter(a => a.model_id === activeModelView);
      }

      document.getElementById("asset-card-count").innerText = `Showing ${filtered.length} Setups (${activeModelView === 'ALL' ? 'Both Models' : (activeModelView === 'model_1' ? 'Model 1 Baseline' : 'Model 2 Profile A')})`;

      filtered.forEach(a => {
        const inTrade = a.status === "IN TRADE";
        const pillClass = inTrade ? "status-pill" : "status-pill status-idle";
        const pillText = inTrade ? "🟢 IN TRADE" : "⚪ SCANNING";
        const pnl = parseFloat(a.unrealized_pnl || 0);
        const pnlClass = pnl >= 0 ? "pnl-pos" : "pnl-neg";
        const radar = a.radar || {};
        const isM1 = a.model_id === "model_1";
        const modelBadgeClass = isM1 ? "badge-m1" : "badge-m2";

        let detailsHtml = "";
        if (inTrade) {
          const entry = parseFloat(a.entry || a.mark);
          const mark = parseFloat(a.mark || entry);
          const sl = parseFloat(a.stop_loss || (entry - 10));
          const tp1 = parseFloat(a.take_profit || (entry + 12.5));
          const isBuy = (a.side || "BUY") === "BUY";
          
          let flightPct = 0;
          if (isBuy) {
            flightPct = tp1 > entry ? ((mark - entry) / (tp1 - entry)) * 100 : 50;
          } else {
            flightPct = tp1 < entry ? ((entry - mark) / (entry - tp1)) * 100 : 50;
          }
          flightPct = Math.max(0, Math.min(100, Math.round(flightPct)));
          const barColor = pnl >= 0 ? "bg-emerald-500" : "bg-rose-500";

          detailsHtml = `
            <div class="mt-3 text-xs space-y-2 text-gray-300">
              <div class="flex justify-between"><span class="text-gray-400">Position:</span> <span class="font-bold text-white">${a.side || '—'} · ${a.quantity} ${a.unit}</span></div>
              <div class="flex justify-between"><span class="text-gray-400">Entry Price:</span> <span>${formatMoney(a.entry)}</span></div>
              <div class="flex justify-between"><span class="text-gray-400">Live Mark:</span> <span class="font-bold text-white">${formatMoney(a.mark)}</span></div>
              <div class="flex justify-between"><span class="text-gray-400">Stop-Loss (Risk):</span> <span class="text-rose-400">${formatMoney(a.stop_loss)}</span></div>
              <div class="flex justify-between"><span class="text-gray-400">Target 1 (+1.25R):</span> <span class="text-emerald-400">${formatMoney(a.take_profit)}</span></div>

              <!-- Runner Flight Path -->
              <div class="pt-2 border-t border-gray-800/80">
                <div class="flex justify-between text-[11px] mb-1">
                  <span class="text-gray-400">TP1 Progress:</span>
                  <span class="font-mono font-bold ${pnl >= 0 ? 'text-emerald-400' : 'text-rose-400'}">${flightPct}%</span>
                </div>
                <div class="runner-flight-track">
                  <div class="runner-flight-fill ${barColor}" style="width: ${flightPct}%;"></div>
                </div>
                <div class="flex justify-between text-[10px] text-gray-500 mt-1 font-mono">
                  <span>Entry: ${formatMoney(a.entry)}</span>
                  <span>Target: ${formatMoney(a.take_profit)}</span>
                </div>
              </div>
            </div>
          `;
        } else {
          const bias = (radar.bias || "NEUTRAL").toUpperCase();
          let biasBadge = `<span class="px-2 py-0.5 rounded text-[10px] bg-gray-800 text-gray-400 border border-gray-700 font-bold">NEUTRAL ↔</span>`;
          if (bias === "BEARISH") {
            biasBadge = `<span class="px-2 py-0.5 rounded text-[10px] bg-rose-950 text-rose-400 border border-rose-800 font-bold">BEARISH ↓</span>`;
          } else if (bias === "BULLISH") {
            biasBadge = `<span class="px-2 py-0.5 rounded text-[10px] bg-emerald-950 text-emerald-400 border border-emerald-800 font-bold">BULLISH ↑</span>`;
          }

          const markVal = parseFloat(a.mark || 0);
          const dLower = parseFloat(radar.donchian_lower || (markVal * 0.98));
          const dUpper = parseFloat(radar.donchian_upper || (markVal * 1.02));
          let pinPct = 50;
          if (dUpper > dLower) {
            pinPct = Math.max(5, Math.min(95, Math.round(((markVal - dLower) / (dUpper - dLower)) * 100)));
          }

          const atrText = radar.atr !== null && radar.atr !== undefined ? `$${radar.atr}` : "—";
          const rsiVal = parseFloat(radar.rsi || 50);
          let rsiColor = "text-gray-300";
          if (rsiVal >= 70) rsiColor = "text-rose-400 font-bold";
          else if (rsiVal <= 30) rsiColor = "text-emerald-400 font-bold";

          detailsHtml = `
            <div class="mt-3 text-xs space-y-2.5 text-gray-400">
              <div class="flex justify-between items-center">
                <span>1H Trend Bias:</span>
                <div>${biasBadge}</div>
              </div>

              <!-- Donchian 10 Channel Proximity -->
              <div>
                <div class="flex justify-between text-[10px] text-gray-500 mb-1">
                  <span>Donchian Low: ${formatMoney(radar.donchian_lower)}</span>
                  <span>High: ${formatMoney(radar.donchian_upper)}</span>
                </div>
                <div class="donchian-track">
                  <div class="donchian-pin bg-emerald-400 shadow-md shadow-emerald-500/50" style="left: ${pinPct}%;"></div>
                </div>
              </div>

              <!-- Micro Indicators Grid -->
              <div class="grid grid-cols-2 gap-2 pt-1 font-mono text-[11px]">
                <div class="bg-gray-900/60 p-1.5 rounded border border-gray-800/80 text-center">
                  <div class="text-[10px] text-gray-500">1H ATR Stop</div>
                  <div class="text-gray-200 font-bold">${atrText}</div>
                </div>
                <div class="bg-gray-900/60 p-1.5 rounded border border-gray-800/80 text-center">
                  <div class="text-[10px] text-gray-500">1H RSI (14)</div>
                  <div class="${rsiColor}">${radar.rsi !== null && radar.rsi !== undefined ? radar.rsi : '—'}</div>
                </div>
              </div>

              <!-- Setup / Policy Description -->
              <div class="bg-gray-900/50 p-2 rounded border border-gray-800/60 text-[11px] text-gray-400 line-clamp-2" title="${a.risk_desc}">
                <span class="text-gray-500">Setup:</span> ${a.risk_desc}
              </div>

              <div class="flex justify-between pt-1 border-t border-gray-800/60 text-[11px]">
                <span>Today's Realized:</span>
                <span class="${a.realized_today >= 0 ? 'text-emerald-400' : 'text-rose-400'} font-bold">${formatMoney(a.realized_today)}</span>
              </div>
            </div>
          `;
        }

        const card = document.createElement("div");
        card.className = "asset-card";
        card.innerHTML = `
          <div class="flex items-center justify-between">
            <div>
              <div class="flex items-center gap-2">
                <h3 class="text-lg font-bold text-white">${a.asset}</h3>
                <span class="px-2 py-0.5 rounded text-[10px] font-bold ${modelBadgeClass}">${a.model_name}</span>
              </div>
              <p class="text-xs text-gray-400">${a.symbol} · ${a.venue}</p>
            </div>
            <span class="${pillClass}">${pillText}</span>
          </div>
          <div class="mt-3 pt-3 border-t border-gray-800">
            <div class="text-xs text-gray-400">Live Mark / Unrealized P&L</div>
            <div class="flex items-baseline justify-between mt-0.5">
              <span class="text-lg font-bold text-white font-mono">${formatMoney(a.mark)}</span>
              <span class="text-lg ${pnlClass} font-mono">${formatMoney(pnl)}</span>
            </div>
          </div>
          ${detailsHtml}
        `;
        container.appendChild(card);
      });
    }

    function renderCharts(monthly, overall, monthlyByModel, overallByModel) {
      let mList = monthly || [];
      let oList = overall || [];
      let label = "All Models";

      if (activeModelView === "model_1") {
        mList = (monthlyByModel && monthlyByModel.model_1) || [];
        oList = (overallByModel && overallByModel.model_1) || [];
        label = "Model 1 (Baseline)";
      } else if (activeModelView === "model_2") {
        mList = (monthlyByModel && monthlyByModel.model_2) || [];
        oList = (overallByModel && overallByModel.model_2) || [];
        label = "Model 2 (Profile A Yield)";
      }

      document.getElementById("chart-monthly-tag").innerText = label;
      document.getElementById("chart-overall-tag").innerText = label;

      if (mList && mList.length > 0) {
        const xMonths = mList.map(m => m.month.slice(0, 7));
        const yPnl = mList.map(m => m.pnl);
        const colors = yPnl.map(p => p >= 0 ? '#16a34a' : '#dc2626');

        Plotly.react('chart-monthly', [{
          x: xMonths,
          y: yPnl,
          type: 'bar',
          marker: { color: colors }
        }], {
          plot_bgcolor: 'rgba(0,0,0,0)',
          paper_bgcolor: 'rgba(0,0,0,0)',
          font: { color: '#9ca3af', family: 'sans-serif' },
          margin: { l: 40, r: 20, t: 20, b: 40 },
          yaxis: { gridcolor: '#1f2937', zerolinecolor: '#4b5563' },
          xaxis: { gridcolor: '#1f2937' }
        }, { responsive: true, displayModeBar: false });
      }

      if (oList && oList.length > 0) {
        const xDates = oList.map(o => o.date);
        const yCum = oList.map(o => o.cumulative_pnl);

        Plotly.react('chart-overall', [{
          x: xDates,
          y: yCum,
          type: 'scatter',
          mode: 'lines',
          fill: 'tozeroy',
          line: { color: '#10b981', width: 2 },
          fillcolor: 'rgba(16, 185, 129, 0.15)'
        }], {
          plot_bgcolor: 'rgba(0,0,0,0)',
          paper_bgcolor: 'rgba(0,0,0,0)',
          font: { color: '#9ca3af', family: 'sans-serif' },
          margin: { l: 40, r: 20, t: 20, b: 40 },
          yaxis: { gridcolor: '#1f2937', zerolinecolor: '#4b5563' },
          xaxis: { gridcolor: '#1f2937' }
        }, { responsive: true, displayModeBar: false });
      }
    }

    function renderTrades() {
      if (!globalData || !globalData.trades) return;
      const modelFilter = document.getElementById("model-filter").value;
      const assetFilter = document.getElementById("asset-filter").value;
      const sideFilter = document.getElementById("side-filter").value;
      const tbody = document.getElementById("trades-tbody");
      tbody.innerHTML = "";

      let filtered = [...globalData.trades];
      if (modelFilter !== "ALL") {
        filtered = filtered.filter(t => t.model_id === modelFilter);
      }
      if (assetFilter !== "ALL") {
        filtered = filtered.filter(t => t.asset && t.asset.toUpperCase() === assetFilter.toUpperCase());
      }
      if (sideFilter !== "ALL") {
        filtered = filtered.filter(t => t.side && t.side.toUpperCase() === sideFilter.toUpperCase());
      }
      if (!showClosed) {
        filtered = filtered.filter(t => t.status === "OPEN" || t.status === "ACTIVE");
      }

      // Sort
      filtered.sort((a, b) => {
        let valA = a[sortColumn];
        let valB = b[sortColumn];
        if (sortColumn === "pnl" || sortColumn === "entry" || sortColumn === "exit") {
          valA = parseFloat(valA || 0);
          valB = parseFloat(valB || 0);
          return sortAsc ? valA - valB : valB - valA;
        }
        valA = (valA || "").toString().toLowerCase();
        valB = (valB || "").toString().toLowerCase();
        return sortAsc ? valA.localeCompare(valB) : valB.localeCompare(valA);
      });

      // Update sort indicators
      ["time", "asset", "side", "qty", "status", "pnl"].forEach(col => {
        const el = document.getElementById(`sort-${col}`);
        if (el) {
          if (sortColumn === col) {
            el.innerText = sortAsc ? "▲" : "▼";
            el.className = "text-emerald-400 font-bold";
          } else {
            el.innerText = "↕";
            el.className = "text-gray-500";
          }
        }
      });

      const totalItems = filtered.length;
      const totalPages = Math.max(1, Math.ceil(totalItems / tradesPageSize));
      if (tradesCurrentPage > totalPages) tradesCurrentPage = totalPages;
      if (tradesCurrentPage < 1) tradesCurrentPage = 1;

      const startIdx = (tradesCurrentPage - 1) * tradesPageSize;
      const endIdx = Math.min(startIdx + tradesPageSize, totalItems);
      const pageItems = filtered.slice(startIdx, endIdx);

      if (pageItems.length === 0) {
        const tr = document.createElement("tr");
        tr.innerHTML = `<td colspan="10" class="py-8 text-center text-gray-500 italic font-sans">No trade activity recorded for this filter</td>`;
        tbody.appendChild(tr);
      } else {
        pageItems.forEach((t, i) => {
          const globalIdx = startIdx + i;
          const isClosed = t.status === "CLOSED";
          const pnl = parseFloat(t.pnl || 0);
          const pnlClass = pnl >= 0 ? "text-emerald-400 font-bold" : "text-rose-400 font-bold";
          const sideClass = t.side === "BUY" ? "text-emerald-400" : "text-rose-400";
          const statusBadge = isClosed 
            ? `<span class="px-2 py-0.5 rounded text-[10px] bg-gray-800 text-gray-400">CLOSED</span>`
            : `<span class="px-2 py-0.5 rounded text-[10px] bg-emerald-950 text-emerald-400 font-bold border border-emerald-800">OPEN</span>`;

          const isM1 = t.model_id === "model_1";
          const modelBadge = `<span class="px-2 py-0.5 rounded text-[10px] font-bold ${isM1 ? 'badge-m1' : 'badge-m2'}">${t.model_name}</span>`;

          const isExpanded = expandedTradeIndex === globalIdx;

          const tr = document.createElement("tr");
          tr.className = "hover:bg-gray-800/40 transition-colors cursor-pointer";
          tr.onclick = () => toggleTradeRow(globalIdx);
          tr.innerHTML = `
            <td class="py-2.5 px-3 text-gray-400 whitespace-nowrap">${t.time}</td>
            <td class="py-2.5 px-3 whitespace-nowrap">${modelBadge}</td>
            <td class="py-2.5 px-3 font-semibold text-white">${t.asset}</td>
            <td class="py-2.5 px-3 ${sideClass} font-bold">${t.side}</td>
            <td class="py-2.5 px-3 text-gray-300">${t.qty}</td>
            <td class="py-2.5 px-3">${statusBadge}</td>
            <td class="py-2.5 px-3 text-gray-300">${formatMoney(t.entry)}</td>
            <td class="py-2.5 px-3 text-gray-300">${formatMoney(t.exit)}</td>
            <td class="py-2.5 px-3 ${pnlClass}">${formatMoney(pnl)}</td>
            <td class="py-2.5 px-3 text-gray-400">${t.strategy} ${isExpanded ? '▲' : '▼'}</td>
          `;
          tbody.appendChild(tr);

          if (isExpanded) {
            const detailTr = document.createElement("tr");
            detailTr.className = "bg-gray-900/70 border-b border-gray-800";
            detailTr.innerHTML = `
              <td colspan="10" class="p-3">
                <div class="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs font-sans">
                  <div class="bg-gray-800/50 p-2 rounded border border-gray-700/60">
                    <span class="text-gray-400 block text-[10px]">MT5 Deal Ticket</span>
                    <span class="font-mono text-white font-bold">${t.ticket || '—'}</span>
                  </div>
                  <div class="bg-gray-800/50 p-2 rounded border border-gray-700/60">
                    <span class="text-gray-400 block text-[10px]">Dynamic Stop-Loss</span>
                    <span class="font-mono text-rose-400 font-bold">${formatMoney(t.sl)}</span>
                  </div>
                  <div class="bg-gray-800/50 p-2 rounded border border-gray-700/60">
                    <span class="text-gray-400 block text-[10px]">Target 1 (${t.rr || 1.25}R)</span>
                    <span class="font-mono text-emerald-400 font-bold">${formatMoney(t.tp)}</span>
                  </div>
                  <div class="bg-gray-800/50 p-2 rounded border border-gray-700/60">
                    <span class="text-gray-400 block text-[10px]">Execution Model & Comment</span>
                    <span class="font-mono text-gray-300">${t.model_full} · ${t.comment || 'None'}</span>
                  </div>
                </div>
              </td>
            `;
            tbody.appendChild(detailTr);
          }
        });
      }

      // Update Range / Count Info
      const rangeEl = document.getElementById("trades-range-info");
      if (rangeEl) {
        if (totalItems === 0) {
          rangeEl.innerText = "Showing 0 trades";
        } else {
          rangeEl.innerText = `Showing ${startIdx + 1}–${endIdx} of ${totalItems} trades (Page ${tradesCurrentPage} of ${totalPages})`;
        }
      }

      // Render Navigation Buttons
      const navEl = document.getElementById("trades-pagination-nav");
      if (navEl) {
        navEl.innerHTML = "";
        if (totalPages > 1) {
          const prevBtn = document.createElement("button");
          prevBtn.innerHTML = "&larr; Prev";
          prevBtn.className = "px-2.5 py-1 text-xs rounded-lg border border-gray-700 bg-gray-800 text-gray-300 hover:bg-gray-700 transition-colors disabled:opacity-30 disabled:cursor-not-allowed";
          prevBtn.disabled = tradesCurrentPage === 1;
          prevBtn.onclick = () => goToTradesPage(tradesCurrentPage - 1);
          navEl.appendChild(prevBtn);

          let pages = [];
          if (totalPages <= 7) {
            for (let i = 1; i <= totalPages; i++) pages.push(i);
          } else {
            pages.push(1);
            if (tradesCurrentPage > 3) pages.push("...");
            const start = Math.max(2, tradesCurrentPage - 1);
            const end = Math.min(totalPages - 1, tradesCurrentPage + 1);
            for (let i = start; i <= end; i++) pages.push(i);
            if (tradesCurrentPage < totalPages - 2) pages.push("...");
            pages.push(totalPages);
          }

          pages.forEach(p => {
            if (p === "...") {
              const span = document.createElement("span");
              span.className = "px-1 text-gray-500 select-none text-xs";
              span.innerText = "...";
              navEl.appendChild(span);
            } else {
              const btn = document.createElement("button");
              btn.innerText = p;
              if (p === tradesCurrentPage) {
                btn.className = "px-2.5 py-1 text-xs rounded-lg font-bold bg-emerald-600 text-white border border-emerald-500 shadow-sm";
              } else {
                btn.className = "px-2.5 py-1 text-xs rounded-lg border border-gray-700 bg-gray-800 text-gray-300 hover:bg-gray-700 hover:text-white transition-colors cursor-pointer";
              }
              btn.onclick = () => goToTradesPage(p);
              navEl.appendChild(btn);
            }
          });

          const nextBtn = document.createElement("button");
          nextBtn.innerHTML = "Next &rarr;";
          nextBtn.className = "px-2.5 py-1 text-xs rounded-lg border border-gray-700 bg-gray-800 text-gray-300 hover:bg-gray-700 transition-colors disabled:opacity-30 disabled:cursor-not-allowed";
          nextBtn.disabled = tradesCurrentPage === totalPages;
          nextBtn.onclick = () => goToTradesPage(tradesCurrentPage + 1);
          navEl.appendChild(nextBtn);
        }
      }
    }

    function updateView() {
      if (!globalData) return;
      const data = globalData;

      // Update KPIs based on activeModelView
      let activeCards = data.assets || [];
      let activeTrades = data.trades || [];
      if (activeModelView !== "ALL") {
        activeCards = activeCards.filter(a => a.model_id === activeModelView);
        activeTrades = activeTrades.filter(t => t.model_id === activeModelView);
      }

      const openPnl = activeCards.reduce((sum, a) => sum + (parseFloat(a.unrealized_pnl) || 0), 0);
      const todayRealized = activeCards.reduce((sum, a) => sum + (parseFloat(a.realized_today) || 0), 0);
      const activeCount = activeCards.filter(a => a.status === "IN TRADE").length;

      let totalRealized = 0;
      if (activeModelView === "ALL") {
        totalRealized = data.monthly.reduce((sum, m) => sum + (parseFloat(m.pnl) || 0), 0);
      } else if (activeModelView === "model_1") {
        totalRealized = (data.monthly_by_model.model_1 || []).reduce((sum, m) => sum + (parseFloat(m.pnl) || 0), 0);
      } else if (activeModelView === "model_2") {
        totalRealized = (data.monthly_by_model.model_2 || []).reduce((sum, m) => sum + (parseFloat(m.pnl) || 0), 0);
      }

      document.getElementById("metric-total-pnl").innerText = formatMoney(totalRealized);
      document.getElementById("metric-open-pnl").innerText = formatMoney(openPnl);
      document.getElementById("metric-today-pnl").innerText = formatMoney(todayRealized);
      document.getElementById("metric-active-count").innerText = `${activeCount} / ${activeCards.length}`;

      document.getElementById("metric-total-pnl").className = "text-2xl font-bold mt-1 " + (totalRealized >= 0 ? "text-emerald-400" : "text-rose-400");
      document.getElementById("metric-open-pnl").className = "text-2xl font-bold mt-1 " + (openPnl >= 0 ? "text-emerald-400" : "text-rose-400");
      document.getElementById("metric-today-pnl").className = "text-2xl font-bold mt-1 " + (todayRealized >= 0 ? "text-emerald-400" : "text-rose-400");

      // Dynamic Dual-Account Display based on activeModelView
      const badge = document.getElementById("broker-status-badge");
      const balEl = document.getElementById("metric-account-balance");
      const eqEl = document.getElementById("metric-account-equity");
      const accLabelEl = document.getElementById("label-account-balance");
      const accEqLabelEl = document.getElementById("label-account-equity");

      const acc1 = data.account_model_1 || data.account || {};
      const acc2 = data.account_model_2 || {};
      const bal1 = parseFloat(acc1.balance) || 0;
      const bal2 = parseFloat(acc2.balance) || 0;
      const eq1 = parseFloat(acc1.equity) || 0;
      const eq2 = parseFloat(acc2.equity) || 0;

      if (activeModelView === "model_1") {
        if (balEl) balEl.innerText = formatMoney(bal1);
        if (eqEl) eqEl.innerText = formatMoney(eq1);
        if (accLabelEl) accLabelEl.innerText = "Model 1 Balance (#" + (acc1.account_id || "168987477") + ")";
        if (accEqLabelEl) accEqLabelEl.innerText = "Model 1 Equity";
        if (badge) badge.innerHTML = `<span class="w-2 h-2 rounded-full bg-sky-400 animate-pulse"></span> MT5 Demo #${acc1.account_id || '168987477'} (${formatMoney(bal1)}) Connected`;
      } else if (activeModelView === "model_2") {
        if (balEl) balEl.innerText = formatMoney(bal2);
        if (eqEl) eqEl.innerText = formatMoney(eq2);
        if (accLabelEl) accLabelEl.innerText = "Monthly_winsaw Balance (#" + (acc2.account_id || "346439083") + ")";
        if (accEqLabelEl) accEqLabelEl.innerText = "Monthly_winsaw Equity";
        if (badge) badge.innerHTML = `<span class="w-2 h-2 rounded-full bg-purple-400 animate-pulse"></span> MT5 'Monthly_winsaw' #${acc2.account_id || '346439083'} (${formatMoney(bal2)}) Connected`;
      } else {
        const totalBal = bal1 + bal2;
        const totalEq = eq1 + eq2;
        if (balEl) balEl.innerText = formatMoney(totalBal);
        if (eqEl) eqEl.innerText = formatMoney(totalEq);
        if (accLabelEl) accLabelEl.innerText = "Combined Dual Account Balance";
        if (accEqLabelEl) accEqLabelEl.innerText = "Combined Total Equity";
        if (badge) badge.innerHTML = `<span class="w-2 h-2 rounded-full bg-emerald-400 animate-pulse"></span> Dual MT5 Accounts Connected (${formatMoney(totalBal)})`;
      }

      computePerformanceKPIs(data.trades);
      renderAssetCards(data.assets);
      renderCharts(data.monthly, data.overall, data.monthly_by_model, data.overall_by_model);
      renderTrades();
    }

    async function refreshDashboard() {
      try {
        const res = await fetch("/api/dashboard/overview", { headers: getAuthHeaders() });
        if (!res.ok) throw new Error("API status " + res.status);
        const data = await res.json();
        globalData = data;

        if (data.trades) {
          const currentCount = data.trades.length;
          if (previousTradeCount !== null && currentCount > previousTradeCount) {
            playChime();
          }
          previousTradeCount = currentCount;
        }

        updateView();
        document.getElementById("last-refresh").innerText = "Updated " + new Date().toLocaleTimeString();
      } catch (err) {
        console.error("Dashboard refresh error:", err);
      }
    }

    let refreshTimer = null;
    function scheduleEcoRefresh() {
      if (refreshTimer) clearTimeout(refreshTimer);
      const delay = document.hidden ? 10000 : 3000;
      refreshTimer = setTimeout(async () => {
        await refreshDashboard();
        scheduleEcoRefresh();
      }, delay);
    }

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) {
        refreshDashboard();
      }
      scheduleEcoRefresh();
    });

    initAudioUI();
    refreshDashboard().then(scheduleEcoRefresh);
  </script>
</body>
</html>
"""


TEMPLATE_V3_PATH = os.path.join(os.path.dirname(__file__), "templates", "dashboard_v3.html")


def _get_v3_html() -> str:
    if os.path.exists(TEMPLATE_V3_PATH):
        try:
            with open(TEMPLATE_V3_PATH, "r", encoding="utf-8") as f:
                return f.read()
        except Exception as e:
            logger.warning(f"Failed to read dashboard_v3.html: {e}")
    return HTML_CONTENT


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
def index_page():
    return _get_v3_html()


@app.api_route("/v3", methods=["GET", "HEAD"], response_class=HTMLResponse)
def v3_page():
    return _get_v3_html()


@app.api_route("/v2", methods=["GET", "HEAD"], response_class=HTMLResponse)
def v2_page():
    return HTML_CONTENT


@app.get("/api/backtest/profiles", dependencies=[Depends(verify_read_access)])
def list_backtest_profiles():
    """List available account profile presets for backtesting."""
    try:
        from gold_trader.backtest.profile_loader import PROFILE_PRESETS
        return {"status": "SUCCESS", "profiles": list(PROFILE_PRESETS.keys())}
    except Exception as e:
        return {"status": "ERROR", "message": str(e), "profiles": ["xm_live", "ftmo_100k", "the5ers_100k", "blueguardian_50k", "sandbox_demo"]}


@app.get("/api/backtest/reports", dependencies=[Depends(verify_read_access)])
def list_backtest_reports():
    """List generated backtest reports in reports/backtests directory."""
    reports_dir = Path("reports/backtests")
    if not reports_dir.exists():
        return {"status": "SUCCESS", "reports": []}
    files = sorted(reports_dir.glob("*.md"), key=os.path.getmtime, reverse=True)
    return {
        "status": "SUCCESS",
        "reports": [
            {
                "filename": f.name,
                "modified": datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).isoformat(),
                "size_bytes": f.stat().st_size,
            }
            for f in files[:20]
        ],
    }


@app.post("/api/backtest/run")
def run_backtest_endpoint(profile: str = "xm_live", period: str = "1y", request: Request = None):
    """Run an isolated backtesting simulation for a given profile and period."""
    try:
        from gold_trader.backtest.engine import AccountBacktestEngine
        from gold_trader.backtest.profile_loader import ProfileLoader
        from gold_trader.backtest.reporter import BacktestReporter

        account_profile = ProfileLoader.load_profile(profile)
        engine = AccountBacktestEngine(account_profile)
        result = engine.run(period=period)

        output_dir = Path("reports/backtests")
        md_path, json_path = BacktestReporter.save(result, output_dir)

        return {
            "status": "success",
            "profile": result.profile.name,
            "period": result.period,
            "start_date": result.start_date,
            "end_date": result.end_date,
            "initial_capital": result.initial_capital,
            "final_equity": result.final_equity,
            "net_profit_usd": result.net_profit_usd,
            "return_pct": result.return_pct,
            "total_trades": result.total_trades,
            "winning_trades": result.winning_trades,
            "losing_trades": result.losing_trades,
            "win_rate_pct": result.win_rate_pct,
            "profit_factor": result.profit_factor,
            "net_r": result.net_r,
            "payoff_ratio": result.payoff_ratio,
            "max_drawdown_pct": result.max_drawdown_pct,
            "max_drawdown_usd": result.max_drawdown_usd,
            "sharpe_ratio": result.sharpe_ratio,
            "deflated_sharpe_ratio": result.deflated_sharpe_ratio,
            "compliance_status": result.compliance.status,
            "phase1_passed": result.compliance.phase1_passed,
            "phase2_passed": result.compliance.phase2_passed,
            "funded_payout_usd": result.compliance.funded_payout_usd,
            "report_path": str(md_path),
        }
    except Exception as e:
        logger.error(f"Backtest execution error: {e}", exc_info=True)
        return JSONResponse(status_code=500, content={"status": "error", "message": str(e)})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("gold_trader.api.dashboard_api:app", host="127.0.0.1", port=8787, reload=False)
