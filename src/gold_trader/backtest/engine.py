"""
Aegis Alpha — Account Backtest Engine
High-fidelity, zero-lookahead backtesting simulation with 100% production execution parity.
Mirrors the live XM container engine (GoldAutoTrader + generate_compounding_ladder_setup):
- Causal 5M sub-bar developing 1H indicators (Trigger 1 Donchian Touch, Trigger 2 MACD Momentum, Tier-2 1s Touch)
- Two-Stage Execution (+1.25R partial scale-out when lots >= 0.02, BE + offset, Runner Trailing with rollover pause)
- Bid/Ask spread + slippage execution, adverse-first same-bar priority, no artificial 48h time barrier
- Weak-ML CV AUC bypass (< 0.51) & regime-adaptive ML gating, SQLite-parity daily cap, exact loss cooldown
"""

from __future__ import annotations

import math
import os
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import requests

try:
    import scipy.stats as stats
except ImportError:
    stats = None

from gold_trader.backtest.compliance import ComplianceResult, PropFirmAuditor
from gold_trader.backtest.profile_loader import AccountProfile
from gold_trader.core.data_feed import fetch_gold_candles
from gold_trader.core.strategy_engine import get_per_asset_v2_calibration, resolve_effective_min_sl
from gold_trader.core.indicators import (
    calc_adx,
    calc_atr,
    calc_choppiness_index,
    calc_donchian,
    calc_ema,
    calc_macd,
    calc_rsi,
    calc_supertrend,
)

# Standard asset properties & institutional session frictions (calibrated to XM MT5 live quotes)
ASSET_SPECS: Dict[str, Dict[str, Any]] = {
    "XAUUSD": {
        "contract_size": 100.0,
        "min_sl_dist": 8.00,
        "sl_atr_mult": 1.50,
        "min_lot": 0.01,
        "be_offset": 0.50,
        "spread": 0.55,
        "slippage": 0.15,
        "swap_daily": 0.05,
        "default_session_filter": True,
        "adx_min": None,
        "trail_buffer": 4.50,
        "scale_out_r": 1.25,
        "normal_spread": 0.55,
        "rollover_spread": 1.80,
        "ny_open_spread": 0.85,
    },
    "BTCUSD": {
        "contract_size": 1.0,
        "min_sl_dist": 650.00,
        "sl_atr_mult": 1.50,
        "min_lot": 0.01,
        "be_offset": 30.00,
        "spread": 40.00,
        "slippage": 5.00,
        "swap_daily": 2.50,
        "default_session_filter": False,
        "adx_min": None,
        "trail_buffer": 525.00,
        "scale_out_r": 1.25,
        "normal_spread": 40.00,
        "rollover_spread": 45.00,
        "ny_open_spread": 40.00,
    },
    "ETHUSD": {
        "contract_size": 1.0,
        "min_sl_dist": 25.00,
        "sl_atr_mult": 1.50,
        "min_lot": 0.02,
        "be_offset": 2.00,
        "spread": 3.00,
        "slippage": 0.25,
        "swap_daily": 0.10,
        "default_session_filter": False,
        "adx_min": 22.0,
        "trail_buffer": 15.00,
        "scale_out_r": 1.25,
        "normal_spread": 3.00,
        "rollover_spread": 4.00,
        "ny_open_spread": 3.00,
    },
}


def get_session_friction(
    symbol: str,
    dt_str: str,
    base_spec: Dict[str, Any],
    dynamic_enabled: bool = True,
) -> Tuple[float, float, float]:
    """
    Returns (spread, slippage, half_friction) taking into account session liquidity.
    Accounts for 21:00-23:00 UTC rollover spread blowouts and NY cash open volatility.
    """
    base_spread = base_spec["spread"]
    base_slippage = base_spec["slippage"]
    if not dynamic_enabled:
        return base_spread, base_slippage, (base_spread / 2.0) + base_slippage

    try:
        time_part = dt_str.split(" ")[1] if " " in dt_str else dt_str.split("T")[1]
        hour = int(time_part.split(":")[0])
    except Exception:
        hour = 12

    if symbol == "XAUUSD":
        if hour in (21, 22):
            spread = base_spec.get("rollover_spread", 1.80)
            slippage = 0.40
        elif hour in (13, 14):
            spread = base_spec.get("ny_open_spread", 0.85)
            slippage = 0.30
        else:
            spread = base_spread
            slippage = base_slippage
    elif symbol == "ETHUSD":
        if hour in (21, 22, 23):
            spread = base_spec.get("rollover_spread", 4.00)
            slippage = 0.50
        elif hour in (13, 14):
            spread = base_spec.get("ny_open_spread", 3.00)
            slippage = 0.40
        else:
            spread = base_spread
            slippage = base_slippage
    elif symbol == "BTCUSD":
        if hour in (21, 22):
            spread = base_spec.get("rollover_spread", 45.00)
            slippage = 7.00
        else:
            spread = base_spread
            slippage = base_slippage
    else:
        spread = base_spread
        slippage = base_slippage

    half_friction = (spread / 2.0) + slippage
    return spread, slippage, half_friction


class BacktestNewsGuard:
    """
    Simulates production News Catalyst Guard by querying the Aegis OpenBB microservice
    or local OpenBB engine to block entries around high-impact US macro releases.
    """
    _cached_events: Optional[List[Tuple[float, str]]] = None

    def __init__(self, buffer_minutes: int = 15):
        self.buffer_minutes = buffer_minutes
        self.event_timestamps: List[Tuple[float, str]] = []
        if BacktestNewsGuard._cached_events is not None:
            self.event_timestamps = list(BacktestNewsGuard._cached_events)
        else:
            self._init_calendar()
            BacktestNewsGuard._cached_events = list(self.event_timestamps)

    def _init_calendar(self):
        base_url = os.getenv("OPENBB_SERVICE_URL", "http://localhost:8789").rstrip("/")
        try:
            resp = requests.get(f"{base_url}/api/v1/calendar?limit=200", timeout=1.5)
            if resp.status_code == 200:
                data = resp.json()
                for ev in data.get("events", []):
                    t_str = ev.get("time_utc")
                    if t_str:
                        dt = datetime.fromisoformat(t_str.replace("Z", "+00:00"))
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=timezone.utc)
                        self.event_timestamps.append((dt.timestamp(), ev.get("title", "High-Impact Catalyst")))
        except Exception:
            pass

        if not self.event_timestamps:
            try:
                from gold_trader.core.openbb_feed import _get_cached_economic_calendar
                events = _get_cached_economic_calendar()
                for ev in events:
                    t_val = ev.get("time_utc")
                    if isinstance(t_val, str):
                        dt = datetime.fromisoformat(t_val.replace("Z", "+00:00"))
                    elif isinstance(t_val, datetime):
                        dt = t_val
                    else:
                        continue
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    self.event_timestamps.append((dt.timestamp(), ev.get("title", "News Catalyst")))
            except Exception:
                pass

    def is_in_news_window(self, dt_str: str) -> Tuple[bool, str]:
        if not self.event_timestamps:
            return False, ""
        try:
            clean_str = dt_str.replace("T", " ")
            parts = clean_str.split(" ")
            d_part = parts[0]
            t_part = parts[1] if len(parts) > 1 else "00:00"
            h, m = int(t_part.split(":")[0]), int(t_part.split(":")[1])
            y, mo, d = [int(x) for x in d_part.split("-")]
            candle_dt = datetime(y, mo, d, h, m, tzinfo=timezone.utc)
            candle_ts = candle_dt.timestamp()
        except Exception:
            return False, ""

        buf_sec = self.buffer_minutes * 60.0
        for ev_ts, title in self.event_timestamps:
            if abs(ev_ts - candle_ts) <= buf_sec:
                return True, title
        return False, ""


@dataclass
class BacktestTrade:
    symbol: str
    direction: str  # 'BUY' or 'SELL'
    entry_bar: int
    entry_date: str
    entry_price: float
    initial_sl: float
    current_sl: float
    risk_distance: float
    planned_risk_usd: float
    initial_volume: float
    remaining_volume: float
    scale_out_executed: bool = False
    scale_out_price: Optional[float] = None
    scale_out_pnl: float = 0.0
    scale_out_date: Optional[str] = None
    is_runner: bool = False
    peak_excursion: float = 0.0
    exit_bar: Optional[int] = None
    exit_date: Optional[str] = None
    exit_price: Optional[float] = None
    exit_reason: Optional[str] = None
    net_pnl: float = 0.0
    net_r: float = 0.0
    commission: float = 0.0
    swaps: float = 0.0


@dataclass
class BacktestResult:
    profile: AccountProfile
    period: str
    start_date: str
    end_date: str
    initial_capital: float
    final_equity: float
    net_profit_usd: float
    return_pct: float
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate_pct: float
    profit_factor: float
    net_r: float
    payoff_ratio: float
    max_drawdown_pct: float
    max_drawdown_usd: float
    sharpe_ratio: float
    deflated_sharpe_ratio: float
    compliance: ComplianceResult
    trades: List[Dict[str, Any]] = field(default_factory=list)
    monthly_breakdown: Dict[str, Dict[str, Any]] = field(default_factory=dict)


def compute_deflated_sharpe_ratio(
    returns: List[float],
    num_trials: int = 50,
    annualization_factor: float = math.sqrt(252),
) -> float:
    """Bailey & López de Prado (2014) Deflated Sharpe Ratio."""
    if len(returns) < 5:
        return 0.0
    r = np.array(returns)
    mean = np.mean(r)
    std = np.std(r, ddof=1)
    if std <= 1e-8:
        return 0.0
    sr_ann = (mean / std) * annualization_factor
    n = len(r)

    if stats is None:
        z_stat = (sr_ann - 1.0) / max(0.1, 1.0 / math.sqrt(n))
        return float(max(0.0, min(1.0, 0.5 * (1.0 + math.erf(z_stat / math.sqrt(2.0))))))

    skew = float(stats.skew(r))
    kurt = float(stats.kurtosis(r, fisher=False))
    euler = 0.5772156649
    exp_max_sr = (
        (1.0 - euler) * stats.norm.ppf(1.0 - 1.0 / max(num_trials, 2))
        + euler * stats.norm.ppf(1.0 - 1.0 / (max(num_trials, 2) * math.e))
    )
    gamma_1 = skew / annualization_factor
    gamma_2 = (kurt - 3.0) / (annualization_factor**2)
    var_sr = (
        1.0
        - gamma_1 * (sr_ann / annualization_factor)
        + (gamma_2 / 4.0) * ((sr_ann / annualization_factor) ** 2)
    ) / max(n - 1, 1)
    if var_sr <= 1e-12:
        return 0.0
    z_stat = (sr_ann - exp_max_sr) / math.sqrt(var_sr)
    return float(stats.norm.cdf(z_stat))


def _parse_dt_fields(dt_str: str) -> Tuple[int, int, int, float]:
    """Parse (hour, minute, weekday, utc_timestamp) from candle timestamp string."""
    try:
        clean = dt_str.replace("T", " ").split("+")[0].rstrip("Z").strip()
        d_part, t_part = (clean.split(" ") + ["12:00"])[:2]
        y, mo, d = [int(x) for x in d_part.split("-")]
        t_pieces = t_part.split(":")
        h = int(t_pieces[0])
        m = int(t_pieces[1]) if len(t_pieces) > 1 else 0
        dt = datetime(y, mo, d, h, m, tzinfo=timezone.utc)
        return h, m, dt.weekday(), dt.timestamp()
    except Exception:
        return 12, 0, 2, 0.0


def _is_gold_weekend(weekday: int, hour: int, minute: int) -> bool:
    """Match GoldAutoTrader weekend market-closed guard (Fri >=21:00 UTC to Sun <22:05 UTC)."""
    return (
        (weekday == 4 and hour >= 21)
        or weekday == 5
        or (weekday == 6 and (hour < 22 or (hour == 22 and minute < 5)))
    )


def _is_gold_rollover(hour: int, minute: int) -> bool:
    """Match GoldAutoTrader rollover window (21:00-23:05 UTC) where trailing SL advancement pauses."""
    return 21 <= hour <= 22 or (hour == 23 and minute < 5)


def _bar_bid_ask(
    o: float, h: float, l: float, c: float, spread: float, is_bid: bool
) -> Tuple[float, float, float, float, float, float, float, float]:
    """Convert OHLC bar into (bid_o, bid_h, bid_l, bid_c, ask_o, ask_h, ask_l, ask_c)."""
    if is_bid:
        return o, h, l, c, o + spread, h + spread, l + spread, c + spread
    half = spread / 2.0
    return o - half, h - half, l - half, c - half, o + half, h + half, l + half, c + half


def _precompute_rsi_state(closes: List[float], period: int = 14) -> Tuple[List[Optional[float]], List[Optional[float]]]:
    """Precompute Wilder avg_gain and avg_loss arrays for exact causal intrabar RSI updates."""
    n = len(closes)
    avg_gains: List[Optional[float]] = [None] * n
    avg_losses: List[Optional[float]] = [None] * n
    if n <= period:
        return avg_gains, avg_losses

    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, period + 1)]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, period + 1)]
    ag = sum(gains) / float(period)
    al = sum(losses) / float(period)
    avg_gains[period] = ag
    avg_losses[period] = al
    for i in range(period + 1, n):
        diff = closes[i] - closes[i - 1]
        ag = (ag * (period - 1) + max(diff, 0.0)) / float(period)
        al = (al * (period - 1) + max(-diff, 0.0)) / float(period)
        avg_gains[i] = ag
        avg_losses[i] = al
    return avg_gains, avg_losses


def _precompute_adx_state(
    highs: List[float], lows: List[float], closes: List[float], period: int = 14
) -> Tuple[List[Optional[float]], List[Optional[float]], List[Optional[float]]]:
    """Precompute Wilder smoothed TR, +DM, -DM arrays for exact causal intrabar ADX updates."""
    n = len(closes)
    s_trs: List[Optional[float]] = [None] * n
    s_pdms: List[Optional[float]] = [None] * n
    s_mdms: List[Optional[float]] = [None] * n
    if n < period * 2:
        return s_trs, s_pdms, s_mdms

    plus_dm: List[float] = []
    minus_dm: List[float] = []
    tr_list: List[float] = []
    for i in range(1, n):
        up_move = highs[i] - highs[i - 1]
        down_move = lows[i - 1] - lows[i]
        plus_dm.append(up_move if (up_move > down_move and up_move > 0) else 0.0)
        minus_dm.append(down_move if (down_move > up_move and down_move > 0) else 0.0)
        tr_list.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))

    s_tr = sum(tr_list[:period])
    s_pdm = sum(plus_dm[:period])
    s_mdm = sum(minus_dm[:period])
    for k in range(period, len(tr_list)):
        s_tr = s_tr - (s_tr / period) + tr_list[k]
        s_pdm = s_pdm - (s_pdm / period) + plus_dm[k]
        s_mdm = s_mdm - (s_mdm / period) + minus_dm[k]
        s_trs[k + 1] = s_tr
        s_pdms[k + 1] = s_pdm
        s_mdms[k + 1] = s_mdm
    return s_trs, s_pdms, s_mdms


def _check_wick_and_candle(
    action: str, o: float, h: float, l: float, c: float, atr_val: float
) -> bool:
    """Match generate_donchian_momentum_hybrid_setup price-action wick and candle-color filters."""
    min_body = max(1.0, 0.15 * atr_val)
    if action == "BUY":
        body = max(c - o, 0.0)
        upper_wick = h - max(c, o)
        return (c >= o) and (upper_wick <= 1.8 * max(body, min_body))
    body = max(o - c, 0.0)
    lower_wick = min(c, o) - l
    return (c <= o) and (lower_wick <= 1.8 * max(body, min_body))


class AccountBacktestEngine:
    def __init__(self, profile: AccountProfile):
        self.profile = profile
        self.auditor = PropFirmAuditor(profile)

    @staticmethod
    def _resolve_model_file(symbol: str) -> Optional[str]:
        """Resolve trained ML model path preferring container/repo data/models over stale home dir."""
        sym = symbol.upper()
        fname = "btc_ml_barrier.joblib" if "BTC" in sym else ("eth_ml_barrier.joblib" if "ETH" in sym else "gold_ml_barrier.joblib")
        repo_models = Path(__file__).resolve().parents[3] / "data" / "models" / fname
        candidates = [
            Path(os.getenv("GOLD_TRADING_DATA_DIR", "")) / "models" / fname if os.getenv("GOLD_TRADING_DATA_DIR") else None,
            Path("/app/data/models") / fname,
            repo_models,
        ]
        for p in candidates:
            if p is not None and p.exists():
                return str(p)
        return None

    @staticmethod
    def _passes_ml_gate(
        ml_predictor: Any,
        ml_features: Any,
        prev_i: int,
        action: str,
        ml_threshold: float,
    ) -> bool:
        """Evaluate precomputed closed-bar features against the ML win probability threshold."""
        if ml_predictor is None or ml_features is None:
            return True
        feat_row = ml_features[prev_i]
        if np.isnan(feat_row).any():
            return True
        dir_sign = 1.0 if action == "BUY" else -1.0
        x_in = np.append(feat_row, dir_sign).reshape(1, -1)
        win_prob = round(float(ml_predictor.model.predict_proba(x_in)[0][1]), 3)
        return win_prob >= ml_threshold

    def _resolve_trail_buffer(self, symbol: str, spec: Dict[str, Any], sl_dist: float, entry_price: Optional[float] = None) -> float:
        """Match GoldAutoTrader + run_auto_trader.py runner trailing buffer resolution."""
        mult = float(getattr(self.profile, "runner_trail_buffer_mult", 1.0))
        applied_overrides = getattr(self.profile, "applied_overrides", {})
        per_asset_map = getattr(self.profile, "per_asset_overrides", {}) or {}
        sym_up = symbol.upper()
        sym_ov = per_asset_map.get(symbol) or per_asset_map.get(sym_up) or {}

        pct_buf = sym_ov.get("runner_trail_buffer_pct")
        if pct_buf is not None and float(pct_buf) > 0 and entry_price is not None and entry_price > 0 and "runner_trail_buffer" not in applied_overrides:
            return round(float(entry_price) * (float(pct_buf) / 100.0) * mult, 2)

        buf_r = getattr(self.profile, "runner_trail_buffer_r", None)
        if buf_r is not None and buf_r > 0:
            return round(float(buf_r) * sl_dist * mult, 2)

        prof_buf = float(getattr(self.profile, "runner_trail_buffer", 4.50))
        if "runner_trail_buffer" in sym_ov and "runner_trail_buffer" not in applied_overrides:
            return round(float(sym_ov["runner_trail_buffer"]) * mult, 2)
        if getattr(self.profile, "per_asset_v2", False) and "runner_trail_buffer" not in applied_overrides:
            base_buf = float(get_per_asset_v2_calibration(symbol)["runner_trail_buffer_usd"])
            return round(base_buf * mult, 2)

        if "BTC" in sym_up:
            base_buf = prof_buf if prof_buf > 50.0 else spec["trail_buffer"]
        elif "ETH" in sym_up:
            base_buf = prof_buf if prof_buf != 4.50 else spec["trail_buffer"]
        else:
            base_buf = prof_buf if prof_buf != 4.50 else spec.get("trail_buffer", prof_buf)
        return round(base_buf * mult, 2)

    def load_market_data(self, symbol: str, period: str = "2y", interval: str = "1h") -> Dict[str, Any]:
        """Fetch and cache candle data with technical indicators."""
        candles = fetch_gold_candles(symbol, period=period, interval=interval)
        n = len(candles)
        if n < 50:
            raise RuntimeError(f"Insufficient candle history for {symbol}: {n} candles.")

        closes = [float(c["close"]) for c in candles]
        highs = [float(c["high"]) for c in candles]
        lows = [float(c["low"]) for c in candles]
        opens = [float(c["open"]) for c in candles]
        dates = [str(c["date"]) for c in candles]
        is_bid_bars = [str(c.get("source", "")) == "MT5_BROKER" for c in candles]

        # Calculate indicators
        ema50 = calc_ema(closes, 50)
        ema12 = calc_ema(closes, 12)
        ema26 = calc_ema(closes, 26)
        atr14 = calc_atr(highs, lows, closes, 14)
        atr10 = calc_atr(highs, lows, closes, 10)
        st = calc_supertrend(highs, lows, closes, 10, 3.0)
        dc10 = calc_donchian(highs, lows, 10)
        dc_channels = {
            10: dc10,
            15: calc_donchian(highs, lows, 15),
            20: calc_donchian(highs, lows, 20),
            25: calc_donchian(highs, lows, 25),
        }
        adx_dict = calc_adx(highs, lows, closes, 14)
        adx = adx_dict.get("adx", [20.0] * n)
        chop24 = calc_choppiness_index(highs, lows, closes, 24)
        rsi14 = calc_rsi(closes, 14)
        macd = calc_macd(closes, 12, 26, 9)
        rsi_state = _precompute_rsi_state(closes, 14)
        adx_state = _precompute_adx_state(highs, lows, closes, 14)

        # 50 EMA Slope
        ema50_slopes = [0.0] * n
        for i in range(6, n):
            if ema50[i] is not None and ema50[i - 5] is not None and ema50[i - 5] > 0:
                ema50_slopes[i] = ((ema50[i] - ema50[i - 5]) / ema50[i - 5]) * 100.0

        # Sub-bar (5M) high-fidelity resolution data for micro-loop touch & intra-bar exits
        subbars_by_hour: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        if getattr(self.profile, "use_subbar_resolution", True):
            try:
                sub_period = "60d" if period in ("6mo", "1y", "2y", "5y", "max") else period
                sub_candles = fetch_gold_candles(
                    symbol, period=sub_period, interval=getattr(self.profile, "subbar_timeframe", "5m")
                )
                for sc in sub_candles:
                    d_str = str(sc["date"])
                    h_key = d_str[:13] + ":00"
                    subbars_by_hour[h_key].append({
                        "open": float(sc["open"]),
                        "high": float(sc["high"]),
                        "low": float(sc["low"]),
                        "close": float(sc["close"]),
                        "date": d_str,
                        "is_bid": str(sc.get("source", "")) == "MT5_BROKER",
                    })
            except Exception:
                pass

        return {
            "symbol": symbol,
            "candles": candles,
            "n": n,
            "closes": closes,
            "highs": highs,
            "lows": lows,
            "opens": opens,
            "dates": dates,
            "is_bid_bars": is_bid_bars,
            "ema50": ema50,
            "ema12": ema12,
            "ema26": ema26,
            "ema50_slopes": ema50_slopes,
            "atr14": atr14,
            "atr10": atr10,
            "st": st,
            "dc10": dc10,
            "dc_channels": dc_channels,
            "adx": adx,
            "chop24": chop24,
            "rsi14": rsi14,
            "macd": macd,
            "rsi_state": rsi_state,
            "adx_state": adx_state,
            "subbars_by_hour": subbars_by_hour,
        }

    @staticmethod
    def _ensure_precomputed(c_data: Dict[str, Any]) -> None:
        """Populate any newly added indicator caches if caller injected a legacy market_data dict."""
        closes = c_data["closes"]
        highs = c_data["highs"]
        lows = c_data["lows"]
        if "ema12" not in c_data:
            c_data["ema12"] = calc_ema(closes, 12)
        if "ema26" not in c_data:
            c_data["ema26"] = calc_ema(closes, 26)
        if "atr10" not in c_data:
            c_data["atr10"] = calc_atr(highs, lows, closes, 10)
        if "rsi14" not in c_data:
            c_data["rsi14"] = calc_rsi(closes, 14)
        if "macd" not in c_data:
            c_data["macd"] = calc_macd(closes, 12, 26, 9)
        if "rsi_state" not in c_data:
            c_data["rsi_state"] = _precompute_rsi_state(closes, 14)
        if "adx_state" not in c_data:
            c_data["adx_state"] = _precompute_adx_state(highs, lows, closes, 14)
        if "is_bid_bars" not in c_data:
            c_data["is_bid_bars"] = [str(c.get("source", "")) == "MT5_BROKER" for c in c_data.get("candles", [])]

    @staticmethod
    def _compute_developing_state(
        c_data: Dict[str, Any],
        prev_i: int,
        dev_o: float,
        dev_h: float,
        dev_l: float,
        dev_c: float,
    ) -> Dict[str, Any]:
        """Compute exact causal developing 1H indicators at bar i from closed state at prev_i."""
        closes = c_data["closes"]
        highs = c_data["highs"]
        lows = c_data["lows"]
        ema50 = c_data["ema50"]
        ema12 = c_data["ema12"]
        ema26 = c_data["ema26"]
        atr14 = c_data["atr14"]
        atr10 = c_data["atr10"]
        st = c_data["st"]
        macd = c_data["macd"]
        adx_vals = c_data["adx"]
        avg_gains, avg_losses = c_data["rsi_state"]
        s_trs, s_pdms, s_mdms = c_data["adx_state"]

        prev_c = closes[prev_i]
        prev_ema50 = ema50[prev_i]
        dev_ema50 = (dev_c * (2.0 / 51.0) + prev_ema50 * (1.0 - 2.0 / 51.0)) if prev_ema50 is not None else dev_c
        ref_idx = prev_i - 4
        if ref_idx >= 0 and ema50[ref_idx] is not None and ema50[ref_idx] > 0:
            dev_slope = ((dev_ema50 - ema50[ref_idx]) / ema50[ref_idx]) * 100.0
        else:
            dev_slope = c_data["ema50_slopes"][prev_i]

        dev_tr = max(dev_h - dev_l, abs(dev_h - prev_c), abs(dev_l - prev_c))
        prev_atr14 = atr14[prev_i] or max(1.0, dev_c * 0.005)
        dev_atr14 = (prev_atr14 * 13.0 + dev_tr) / 14.0

        prev_atr10 = atr10[prev_i] or prev_atr14
        dev_atr10 = (prev_atr10 * 9.0 + dev_tr) / 10.0

        # SuperTrend (10, 3.0)
        hl2 = (dev_h + dev_l) / 2.0
        u = hl2 + 3.0 * dev_atr10
        l_band = hl2 - 3.0 * dev_atr10
        prev_u = st["upper"][prev_i]
        prev_l = st["lower"][prev_i]
        prev_st_dir = st["direction"][prev_i]
        if prev_u is not None:
            u = min(u, prev_u) if prev_c < prev_u else u
            l_band = max(l_band, prev_l) if prev_c > prev_l else l_band
        if prev_st_dir == 1:
            dev_st_dir = 1 if dev_c >= l_band else -1
        elif prev_st_dir == -1:
            dev_st_dir = -1 if dev_c <= u else 1
        else:
            dev_st_dir = 1 if dev_c > u else -1

        # RSI (14)
        ag_prev = avg_gains[prev_i]
        al_prev = avg_losses[prev_i]
        if ag_prev is not None and al_prev is not None:
            diff = dev_c - prev_c
            ag = (ag_prev * 13.0 + max(diff, 0.0)) / 14.0
            al = (al_prev * 13.0 + max(-diff, 0.0)) / 14.0
            dev_rsi = 100.0 if al == 0.0 else (100.0 - 100.0 / (1.0 + ag / al))
        else:
            dev_rsi = 50.0

        # MACD (12, 26, 9)
        prev_e12 = ema12[prev_i]
        prev_e26 = ema26[prev_i]
        prev_sig = macd["signal"][prev_i]
        prev_macd_line = macd["macd"][prev_i]
        if prev_e12 is not None and prev_e26 is not None and prev_sig is not None:
            dev_e12 = dev_c * (2.0 / 13.0) + prev_e12 * (1.0 - 2.0 / 13.0)
            dev_e26 = dev_c * (2.0 / 27.0) + prev_e26 * (1.0 - 2.0 / 27.0)
            dev_macd = dev_e12 - dev_e26
            dev_macd_sig = dev_macd * (2.0 / 10.0) + prev_sig * (1.0 - 2.0 / 10.0)
        else:
            dev_macd = None
            dev_macd_sig = None

        # ADX (14)
        s_tr_p = s_trs[prev_i]
        s_pdm_p = s_pdms[prev_i]
        s_mdm_p = s_mdms[prev_i]
        adx_p = adx_vals[prev_i] if (prev_i < len(adx_vals) and adx_vals[prev_i] is not None) else 20.0
        if s_tr_p is not None and s_pdm_p is not None and s_mdm_p is not None and s_tr_p > 0:
            up_move = dev_h - highs[prev_i]
            down_move = lows[prev_i] - dev_l
            pdm = up_move if (up_move > down_move and up_move > 0) else 0.0
            mdm = down_move if (down_move > up_move and down_move > 0) else 0.0
            s_tr = s_tr_p - (s_tr_p / 14.0) + dev_tr
            s_pdm = s_pdm_p - (s_pdm_p / 14.0) + pdm
            s_mdm = s_mdm_p - (s_mdm_p / 14.0) + mdm
            pdi = (s_pdm / s_tr) * 100.0 if s_tr > 0 else 0.0
            mdi = (s_mdm / s_tr) * 100.0 if s_tr > 0 else 0.0
            dx = (abs(pdi - mdi) / (pdi + mdi) * 100.0) if (pdi + mdi) > 0 else 0.0
            dev_adx = (adx_p * 13.0 + dx) / 14.0
        else:
            dev_adx = adx_p

        return {
            "o": dev_o,
            "h": dev_h,
            "l": dev_l,
            "c": dev_c,
            "ema50": dev_ema50,
            "ema50_slope": dev_slope,
            "atr14": dev_atr14,
            "st_dir": dev_st_dir,
            "rsi14": dev_rsi,
            "macd": dev_macd,
            "macd_sig": dev_macd_sig,
            "prev_macd": prev_macd_line,
            "prev_macd_sig": prev_sig,
            "adx": dev_adx,
        }

    def _manage_trade_step(
        self,
        trade: Dict[str, Any],
        bar_idx: int,
        dt_str: str,
        hour: int,
        minute: int,
        bid_h: float,
        bid_l: float,
        bid_c: float,
        ask_h: float,
        ask_l: float,
        ask_c: float,
        slippage: float,
        swap_daily: float,
        contract_size: float,
        be_offset: float,
        tsl_buffer: float,
        is_crypto: bool,
        max_holding_bars: Optional[int],
    ) -> Optional[BacktestTrade]:
        """Manage a single open trade for one bar/sub-bar using Bid/Ask execution parity."""
        entry_bar = trade["entry_bar"]
        hours_held = bar_idx - entry_bar
        sl_dist = trade["sl_dist"]
        entry_fill = trade["entry_fill"]
        lots = trade["lots"]
        close_lots = trade["close_lots"]
        rem_lots = trade["remaining_lots"]
        active_lots = rem_lots if trade["stage1_closed"] else lots
        actual_risk = max(1e-6, sl_dist * lots * contract_size)
        swap_usd = (hours_held / 24.0) * swap_daily * active_lots * contract_size
        comm_usd = float(self.profile.commission_per_lot) * lots
        is_rollover = (not is_crypto) and _is_gold_rollover(hour, minute)

        def _finalize(exit_fill: float, reason: str, is_runner: bool = False, rem_override: Optional[float] = None) -> BacktestTrade:
            exit_lots = active_lots if rem_override is None else rem_override
            if trade["action"] == "BUY":
                stage2_pnl = (exit_fill - entry_fill) * exit_lots * contract_size
            else:
                stage2_pnl = (entry_fill - exit_fill) * exit_lots * contract_size
            net_pnl = round(trade["stage1_pnl"] + stage2_pnl - swap_usd - comm_usd, 2)
            net_r = round(net_pnl / actual_risk, 2)
            return BacktestTrade(
                symbol=trade["symbol"],
                direction=trade["action"],
                entry_bar=entry_bar,
                entry_date=trade["entry_date"],
                entry_price=entry_fill,
                initial_sl=trade["initial_sl"],
                current_sl=trade["current_sl"],
                risk_distance=sl_dist,
                planned_risk_usd=trade["planned_risk_usd"],
                initial_volume=lots,
                remaining_volume=exit_lots,
                scale_out_executed=trade["stage1_closed"],
                scale_out_price=trade.get("stage1_exit_fill"),
                scale_out_pnl=round(trade["stage1_pnl"], 2),
                scale_out_date=trade.get("stage1_date"),
                is_runner=is_runner,
                peak_excursion=trade["peak_price"],
                exit_bar=bar_idx,
                exit_date=dt_str,
                exit_price=exit_fill,
                exit_reason=reason,
                net_pnl=net_pnl,
                net_r=net_r,
                commission=round(comm_usd, 2),
                swaps=round(swap_usd, 2),
            )

        if trade["action"] == "BUY":
            trade["peak_price"] = max(trade["peak_price"], bid_h)
            if not trade["stage1_closed"]:
                if bid_l <= trade["current_sl"]:
                    return _finalize(round(trade["current_sl"] - slippage, 2), "STOP_LOSS")
                if bid_h >= trade["tp1_price"]:
                    trade["stage1_closed"] = True
                    trade["stage1_exit_fill"] = trade["tp1_price"]
                    trade["stage1_date"] = dt_str
                    trade["stage1_pnl"] = (trade["tp1_price"] - entry_fill) * close_lots * contract_size
                    if rem_lots <= 0.0:
                        return _finalize(trade["tp1_price"], "TARGET_1_FULL_EXIT", is_runner=False, rem_override=0.0)
                    be_sl = round(entry_fill + be_offset, 2)
                    trade["current_sl"] = max(trade["current_sl"], be_sl)
            else:
                if not is_rollover:
                    be_sl = round(entry_fill + be_offset, 2)
                    trailed = round(trade["peak_price"] - tsl_buffer, 2)
                    if trailed >= trade["current_sl"] + be_offset and trailed >= be_sl:
                        trade["current_sl"] = trailed
                if bid_l <= trade["current_sl"]:
                    return _finalize(round(trade["current_sl"] - slippage, 2), "RUNNER_TRAILING_STOP", is_runner=True)
                if bid_h >= trade["tp2_price"]:
                    return _finalize(trade["tp2_price"], "TARGET_2_LIMIT", is_runner=True)

            if max_holding_bars is not None and hours_held >= max_holding_bars:
                return _finalize(round(bid_c - slippage, 2), "TIME_BARRIER", is_runner=trade["stage1_closed"])
        else:
            trade["peak_price"] = min(trade["peak_price"], ask_l)
            if not trade["stage1_closed"]:
                if ask_h >= trade["current_sl"]:
                    return _finalize(round(trade["current_sl"] + slippage, 2), "STOP_LOSS")
                if ask_l <= trade["tp1_price"]:
                    trade["stage1_closed"] = True
                    trade["stage1_exit_fill"] = trade["tp1_price"]
                    trade["stage1_date"] = dt_str
                    trade["stage1_pnl"] = (entry_fill - trade["tp1_price"]) * close_lots * contract_size
                    if rem_lots <= 0.0:
                        return _finalize(trade["tp1_price"], "TARGET_1_FULL_EXIT", is_runner=False, rem_override=0.0)
                    be_sl = round(entry_fill - be_offset, 2)
                    trade["current_sl"] = min(trade["current_sl"], be_sl)
            else:
                if not is_rollover:
                    be_sl = round(entry_fill - be_offset, 2)
                    trailed = round(trade["peak_price"] + tsl_buffer, 2)
                    if trailed <= trade["current_sl"] - be_offset and trailed <= be_sl:
                        trade["current_sl"] = trailed
                if ask_h >= trade["current_sl"]:
                    return _finalize(round(trade["current_sl"] + slippage, 2), "RUNNER_TRAILING_STOP", is_runner=True)
                if ask_l <= trade["tp2_price"]:
                    return _finalize(trade["tp2_price"], "TARGET_2_LIMIT", is_runner=True)

            if max_holding_bars is not None and hours_held >= max_holding_bars:
                return _finalize(round(ask_c + slippage, 2), "TIME_BARRIER", is_runner=trade["stage1_closed"])

        return None

    def _open_trade(
        self,
        symbol: str,
        action: str,
        entry_bar: int,
        entry_date: str,
        entry_fill: float,
        atr_val: float,
        sl_atr_mult: float,
        min_sl_dist: float,
        eff_scale_out_r: float,
        tp2_mult: float,
        contract_size: float,
        min_lot: float,
        current_equity: float,
    ) -> Dict[str, Any]:
        """Construct a new open trade anchored to live Bid/Ask entry fill."""
        per_asset_map = getattr(self.profile, "per_asset_overrides", {}) or {}
        sym_ov = per_asset_map.get(symbol) or per_asset_map.get(symbol.upper()) or {}
        eff_min_sl = resolve_effective_min_sl(min_sl_dist, entry_fill, sym_ov.get("min_sl_pct"))
        sl_dist = round(max(sl_atr_mult * atr_val, eff_min_sl), 2)
        tp1_dist = eff_scale_out_r * sl_dist
        tp2_dist = tp2_mult * sl_dist

        planned_risk = self.profile.calculate_trade_risk_usd(current_equity)
        lots = max(min_lot, round(planned_risk / (sl_dist * contract_size), 2))
        scale_pct = float(getattr(self.profile, "scale_out_pct", 0.50))
        close_lots = max(0.01, round(lots * scale_pct, 2)) if lots >= 0.02 else 0.0
        rem_lots = max(0.0, round(lots - close_lots, 2))

        if action == "BUY":
            initial_sl = round(entry_fill - sl_dist, 2)
            tp1_price = round(entry_fill + tp1_dist, 2)
            tp2_price = round(entry_fill + tp2_dist, 2)
        else:
            initial_sl = round(entry_fill + sl_dist, 2)
            tp1_price = round(entry_fill - tp1_dist, 2)
            tp2_price = round(entry_fill - tp2_dist, 2)

        return {
            "symbol": symbol,
            "entry_bar": entry_bar,
            "entry_day": entry_date[:10],
            "action": action,
            "entry_price": entry_fill,
            "entry_fill": entry_fill,
            "entry_date": entry_date,
            "sl_dist": sl_dist,
            "initial_sl": initial_sl,
            "current_sl": initial_sl,
            "tp1_price": tp1_price,
            "tp2_price": tp2_price,
            "peak_price": entry_fill,
            "stage1_closed": False,
            "stage1_pnl": 0.0,
            "planned_risk_usd": planned_risk,
            "lots": lots,
            "close_lots": close_lots,
            "remaining_lots": rem_lots,
        }

    def run(
        self,
        period: str = "2y",
        market_data: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> BacktestResult:
        """Run synchronized multi-asset backtest with strict live-container parity."""
        if period.lower() in ("6m", "3m", "1m"):
            period = period.lower() + "mo"

        if market_data is None:
            market_data = {}
            for s in self.profile.symbols:
                market_data[s] = self.load_market_data(s, period=period, interval="1h")
        self._last_market_data = market_data

        date_set = set()
        for d in market_data.values():
            date_set.update(d["dates"])
        all_dates = sorted(list(date_set))

        news_guard = None
        if getattr(self.profile, "enable_news_guard", True):
            news_guard = BacktestNewsGuard(
                buffer_minutes=getattr(self.profile, "news_guard_buffer_minutes", 15)
            )

        closed_trades: List[BacktestTrade] = []
        sess_start = int(getattr(self.profile, "session_start_hour_utc", 7))
        sess_end = int(getattr(self.profile, "session_end_hour_utc", 19))
        max_holding_bars = getattr(self.profile, "max_holding_bars", None)
        applied_overrides = getattr(self.profile, "applied_overrides", {})
        per_asset_v2 = bool(getattr(self.profile, "per_asset_v2", False))
        loss_cooldown_mins = int(getattr(self.profile, "loss_cooldown_minutes", 60))
        loss_cooldown_bars = int(getattr(self.profile, "loss_cooldown_bars", 1))
        min_cv_auc = float(getattr(self.profile, "min_model_cv_auc", 0.51))
        ml_required = bool(getattr(self.profile, "ml_required", False))
        ml_fail_closed = str(getattr(self.profile, "ml_failure_policy", "FAIL_CLOSED")).upper() == "FAIL_CLOSED"

        for s in self.profile.symbols:
            c_data = market_data[s]
            self._ensure_precomputed(c_data)
            spec = ASSET_SPECS[s]
            per_asset_map = getattr(self.profile, "per_asset_overrides", {}) or {}
            sym_ov = per_asset_map.get(s) or per_asset_map.get(s.upper()) or {}
            sym_v2 = get_per_asset_v2_calibration(s) if per_asset_v2 else None

            def _resolve_sym_param(override_key: str, sym_key: str, v2_key: Optional[str], fallback_val: Any) -> Any:
                if override_key in applied_overrides:
                    return getattr(self.profile, override_key)
                if sym_key in sym_ov and sym_ov[sym_key] is not None:
                    return sym_ov[sym_key]
                if sym_v2 and v2_key and v2_key in sym_v2:
                    return sym_v2[v2_key]
                return fallback_val

            eff_donchian = int(_resolve_sym_param("donchian_period", "donchian_period", "donchian_period", getattr(self.profile, "donchian_period", 10)))
            enable_macd_t2 = bool(_resolve_sym_param("enable_macd_trigger2", "enable_macd_trigger2", "enable_macd_trigger2", getattr(self.profile, "enable_macd_trigger2", True)))
            allow_tier2_touch = bool(_resolve_sym_param("allow_tier2_touch", "allow_tier2_touch", "enable_two_tier_polling", getattr(self.profile, "allow_tier2_touch", True)))
            n = c_data["n"]
            closes = c_data["closes"]
            highs = c_data["highs"]
            lows = c_data["lows"]
            opens = c_data["opens"]
            dates = c_data["dates"]
            is_bid_bars = c_data["is_bid_bars"]
            ema50 = c_data["ema50"]
            ema_slopes = c_data["ema50_slopes"]
            atr14 = c_data["atr14"]
            st = c_data["st"]
            dc10 = c_data["dc10"]
            dc_channels = c_data.setdefault("dc_channels", {})
            if eff_donchian not in dc_channels:
                dc_channels[eff_donchian] = calc_donchian(highs, lows, eff_donchian)
            dc_curr = dc_channels[eff_donchian]
            adx_vals = c_data["adx"]
            chop24_vals = c_data.get("chop24", [None] * n)
            rsi14 = c_data["rsi14"]
            macd = c_data["macd"]
            subbars_by_hour = c_data.get("subbars_by_hour", {})
            use_subbars = getattr(self.profile, "use_subbar_resolution", True) and bool(subbars_by_hour)
            dynamic_spreads = getattr(self.profile, "enable_dynamic_spreads", True)

            swap_daily = spec["swap_daily"]
            contract_size = spec["contract_size"]
            sl_atr_mult = getattr(self.profile, "sl_atr_mult", None) or spec["sl_atr_mult"]
            min_sl_dist = spec["min_sl_dist"]
            is_crypto_sym = ("BTC" in s.upper() or "ETH" in s.upper())
            is_btc_sym = "BTC" in s.upper()
            loss_pnl_threshold = -1.00 if is_btc_sym else -0.50

            has_scale_override = "scale_out_r" in getattr(self.profile, "applied_overrides", {})
            eff_scale_out_r = (
                self.profile.scale_out_r
                if (self.profile.scale_out_r is not None or has_scale_override)
                else spec.get("scale_out_r", 1.25)
            )

            be_offset = spec["be_offset"]
            tp2_mult = float(sym_ov.get("runner_target_2_multiplier", self.profile.runner_target_2_multiplier))
            if "adx_min" in applied_overrides:
                raw_adx = getattr(self.profile, "adx_min", None)
                adx_threshold = float(raw_adx) if (raw_adx is not None and float(raw_adx) > 0) else None
            elif "adx_min" in sym_ov:
                raw_adx = sym_ov["adx_min"]
                adx_threshold = float(raw_adx) if (raw_adx is not None and float(raw_adx) > 0) else None
            else:
                raw_adx = _resolve_sym_param("adx_min", "adx_min", "adx_min_threshold", getattr(self.profile, "adx_min", None))
                adx_threshold = float(raw_adx) if raw_adx is not None else spec.get("adx_min")

            # ML Gate configuration (matching GoldAutoTrader._resolve_effective_ml_gate & _evaluate_ml_gate)
            use_regime_ml = bool(getattr(self.profile, "regime_adaptive_ml", False))
            use_ml_gate = (
                use_regime_ml
                or bool(getattr(self.profile, "enable_ml_filter", False))
                or (is_crypto_sym and bool(getattr(self.profile, "crypto_enable_ml_filter", False)))
            )
            regime_chop_th = float(getattr(self.profile, "regime_chop_threshold", 50.0))
            regime_adx_th = (
                float(getattr(self.profile, "regime_adx_threshold"))
                if getattr(self.profile, "regime_adx_threshold", None) is not None
                else (25.0 if is_crypto_sym else 23.0)
            )
            trending_ml_th = (
                float(getattr(self.profile, "crypto_trending_ml_min_prob", 0.45))
                if is_crypto_sym
                else getattr(self.profile, "gold_trending_ml_min_prob", None)
            )
            ml_threshold = float(getattr(self.profile, "ml_threshold", 0.50))

            ml_predictor = None
            ml_features = None
            ml_bypassed_weak = False
            ml_unavailable = False
            if use_ml_gate:
                try:
                    from gold_trader.core.ml_filter import GoldMLPredictor, extract_candle_features
                    resolved_path = self._resolve_model_file(s)
                    pred = GoldMLPredictor(model_path=resolved_path, symbol=s)
                    avg_auc = pred.metadata.get("avg_auc") if isinstance(pred.metadata, dict) else None
                    if not ml_required and avg_auc is not None and float(avg_auc) < min_cv_auc:
                        ml_bypassed_weak = True
                    elif pred.model is not None:
                        ml_features, _ = extract_candle_features(c_data["candles"])
                        ml_predictor = pred
                    else:
                        ml_unavailable = True
                except Exception:
                    ml_unavailable = True

            def _should_pass_ml(prev_idx: int, dir_action: str, prev_adx: float) -> bool:
                if not use_ml_gate or ml_bypassed_weak:
                    return True
                if use_regime_ml:
                    c24 = chop24_vals[prev_idx] if (prev_idx < len(chop24_vals) and chop24_vals[prev_idx] is not None) else 50.0
                    is_sw = (c24 >= regime_chop_th) or (prev_adx < regime_adx_th)
                    if is_sw:
                        eff_th = ml_threshold
                    elif trending_ml_th is not None and float(trending_ml_th) > 0.0:
                        eff_th = float(trending_ml_th)
                    elif ml_required:
                        eff_th = ml_threshold
                    else:
                        return True
                else:
                    eff_th = ml_threshold

                if ml_unavailable or ml_predictor is None:
                    return not (ml_required or ml_fail_closed)
                return self._passes_ml_gate(ml_predictor, ml_features, prev_idx, dir_action, eff_th)

            active_trades: List[Dict[str, Any]] = []
            last_loss_exit_bar = -100
            cooldown_until_ts = 0.0
            last_trade_bar_idx = -1
            daily_trade_counts: Dict[str, int] = defaultdict(int)
            daily_realized_pnl: Dict[str, float] = defaultdict(float)
            max_daily_loss_usd = getattr(self.profile, "max_daily_loss_usd", None)
            sym_equity = float(self.profile.starting_balance)

            def _record_exit(done_trade: BacktestTrade, exit_ts: float) -> None:
                nonlocal last_loss_exit_bar, cooldown_until_ts, sym_equity
                closed_trades.append(done_trade)
                sym_equity += done_trade.net_pnl
                entry_day = done_trade.entry_date[:10]
                exit_day = (done_trade.exit_date or "")[:10]
                if exit_day:
                    daily_realized_pnl[exit_day] += done_trade.net_pnl
                    if exit_day != entry_day:
                        daily_trade_counts[exit_day] += 1
                if done_trade.net_pnl < loss_pnl_threshold:
                    last_loss_exit_bar = done_trade.exit_bar if done_trade.exit_bar is not None else last_loss_exit_bar
                    if loss_cooldown_mins > 0 and exit_ts > 0:
                        cooldown_until_ts = exit_ts + loss_cooldown_mins * 60.0

            def _can_enter(
                bar_idx: int,
                day_str: str,
                dt_check: str,
                hour: int,
                minute: int,
                weekday: int,
                ts_val: float,
                use_ts_cooldown: bool,
            ) -> bool:
                if self.profile.one_trade_per_bar and last_trade_bar_idx == bar_idx:
                    return False
                if not is_crypto_sym and _is_gold_weekend(weekday, hour, minute):
                    return False
                session_filter = self.profile.enable_session_filter and spec["default_session_filter"]
                if session_filter and not (sess_start <= hour < sess_end):
                    return False
                if use_ts_cooldown:
                    if loss_cooldown_mins > 0 and ts_val > 0 and ts_val < cooldown_until_ts:
                        return False
                else:
                    if loss_cooldown_bars > 0 and (bar_idx - last_loss_exit_bar) < loss_cooldown_bars:
                        return False
                if self.profile.max_daily_trades > 0 and daily_trade_counts[day_str] >= self.profile.max_daily_trades:
                    return False
                if max_daily_loss_usd is not None and max_daily_loss_usd > 0 and daily_realized_pnl[day_str] <= -abs(float(max_daily_loss_usd)):
                    return False
                if len(active_trades) >= self.profile.max_positions:
                    return False
                unhedged = [t for t in active_trades if not t["stage1_closed"]]
                if len(unhedged) >= self.profile.max_unhedged_positions:
                    return False
                if not getattr(self.profile, "allow_runner_compounding", True) and active_trades:
                    return False
                if news_guard:
                    in_news, _ = news_guard.is_in_news_window(dt_check)
                    if in_news:
                        return False
                return True

            for i in range(200, n):
                h_curr, l_curr, o_curr, c_curr = highs[i], lows[i], opens[i], closes[i]
                dt_str = dates[i]
                hour_bar, min_bar, wday_bar, ts_bar = _parse_dt_fields(dt_str)
                subbars = subbars_by_hour.get(dt_str[:13] + ":00", []) if use_subbars else []

                prev_i = i - 1
                prev_adx = adx_vals[prev_i] if (prev_i < len(adx_vals) and adx_vals[prev_i] is not None) else 20.0
                prev_d_up = dc_curr["upper"][prev_i]
                prev_d_low = dc_curr["lower"][prev_i]

                if subbars:
                    # =====================================================================
                    # 5M SUB-BAR EXECUTION: Causal Developing 1H State + Tier-1 & Tier-2
                    # =====================================================================
                    dev_o = subbars[0]["open"]
                    dev_h = dev_o
                    dev_l = dev_o
                    # Initial Tier-2 arming state at start of 1H bar from prev_i
                    prev_state = (
                        self._compute_developing_state(c_data, prev_i, dev_o, dev_o, dev_o, dev_o)
                        if (ema50[prev_i] is not None and atr14[prev_i] is not None and prev_d_up is not None)
                        else None
                    )

                    for sub_b in subbars:
                        sb_o, sb_h, sb_l, sb_c = sub_b["open"], sub_b["high"], sub_b["low"], sub_b["close"]
                        sb_date = sub_b["date"]
                        sb_day = sb_date[:10]
                        sb_hour, sb_min, sb_wday, sb_ts = _parse_dt_fields(sb_date)
                        sb_spread, sb_slip, _ = get_session_friction(s, sb_date, spec, dynamic_spreads)
                        sb_bid_o, sb_bid_h, sb_bid_l, sb_bid_c, sb_ask_o, sb_ask_h, sb_ask_l, sb_ask_c = _bar_bid_ask(
                            sb_o, sb_h, sb_l, sb_c, sb_spread, sub_b.get("is_bid", False)
                        )

                        # 1. Manage open positions on this 5m sub-bar
                        surviving = []
                        for t in active_trades:
                            tsl_buf = self._resolve_trail_buffer(s, spec, t["sl_dist"], entry_price=t["entry_fill"])
                            done = self._manage_trade_step(
                                trade=t,
                                bar_idx=i,
                                dt_str=sb_date,
                                hour=sb_hour,
                                minute=sb_min,
                                bid_h=sb_bid_h,
                                bid_l=sb_bid_l,
                                bid_c=sb_bid_c,
                                ask_h=sb_ask_h,
                                ask_l=sb_ask_l,
                                ask_c=sb_ask_c,
                                slippage=sb_slip,
                                swap_daily=swap_daily,
                                contract_size=contract_size,
                                be_offset=be_offset,
                                tsl_buffer=tsl_buf,
                                is_crypto=is_crypto_sym,
                                max_holding_bars=max_holding_bars,
                            )
                            if done is not None:
                                _record_exit(done, sb_ts)
                            else:
                                surviving.append(t)
                        active_trades = surviving

                        # Update causal developing 1H candle up to end of sub_b
                        dev_h = max(dev_h, sb_h)
                        dev_l = min(dev_l, sb_l)

                        if ema50[prev_i] is None or atr14[prev_i] is None or prev_d_up is None or prev_d_low is None:
                            continue

                        if not _can_enter(i, sb_day, sb_date, sb_hour, sb_min, sb_wday, sb_ts, use_ts_cooldown=True):
                            prev_state = self._compute_developing_state(c_data, prev_i, dev_o, dev_h, dev_l, sb_c)
                            continue

                        # 2A. Check Tier-2 1-second Touch Trigger (armed from prior scan state when flat)
                        tier2_eligible = allow_tier2_touch and (len(active_trades) == 0)
                        entered_trade = None
                        if tier2_eligible and prev_state is not None:
                            st_p = prev_state
                            adx_ok_p = (adx_threshold is None) or (st_p["adx"] >= adx_threshold)
                            if adx_ok_p:
                                bull_armed = (
                                    (st_p["c"] > st_p["ema50"])
                                    and (st_p["st_dir"] == 1)
                                    and (not self.profile.require_slope_alignment or st_p["ema50_slope"] >= 0.0)
                                    and (sb_bid_h >= prev_d_up)
                                )
                                bear_armed = (
                                    (st_p["c"] < st_p["ema50"])
                                    and (st_p["st_dir"] == -1)
                                    and (not self.profile.require_slope_alignment or st_p["ema50_slope"] <= 0.0)
                                    and (sb_ask_l <= prev_d_low)
                                )
                                if bull_armed and _should_pass_ml(prev_i, "BUY", prev_adx):
                                    fill_px = round(max(sb_ask_o, prev_d_up + sb_spread) + sb_slip, 2)
                                    entered_trade = self._open_trade(
                                        s, "BUY", i, sb_date, fill_px, st_p["atr14"],
                                        sl_atr_mult, min_sl_dist, eff_scale_out_r, tp2_mult,
                                        contract_size, spec["min_lot"], sym_equity,
                                    )
                                elif bear_armed and _should_pass_ml(prev_i, "SELL", prev_adx):
                                    fill_px = round(min(sb_bid_o, prev_d_low - sb_spread) - sb_slip, 2)
                                    entered_trade = self._open_trade(
                                        s, "SELL", i, sb_date, fill_px, st_p["atr14"],
                                        sl_atr_mult, min_sl_dist, eff_scale_out_r, tp2_mult,
                                        contract_size, spec["min_lot"], sym_equity,
                                    )

                        if entered_trade is not None:
                            daily_trade_counts[sb_day] += 1
                            last_trade_bar_idx = i
                            # Check same-subbar adverse excursion on Tier-2 intrabar fill
                            tsl_buf = self._resolve_trail_buffer(s, spec, entered_trade["sl_dist"], entry_price=entered_trade["entry_fill"])
                            done_same = self._manage_trade_step(
                                trade=entered_trade,
                                bar_idx=i,
                                dt_str=sb_date,
                                hour=sb_hour,
                                minute=sb_min,
                                bid_h=sb_bid_h,
                                bid_l=sb_bid_l,
                                bid_c=sb_bid_c,
                                ask_h=sb_ask_h,
                                ask_l=sb_ask_l,
                                ask_c=sb_ask_c,
                                slippage=sb_slip,
                                swap_daily=swap_daily,
                                contract_size=contract_size,
                                be_offset=be_offset,
                                tsl_buffer=tsl_buf,
                                is_crypto=is_crypto_sym,
                                max_holding_bars=max_holding_bars,
                            )
                            if done_same is not None:
                                _record_exit(done_same, sb_ts)
                            else:
                                active_trades.append(entered_trade)
                            prev_state = self._compute_developing_state(c_data, prev_i, dev_o, dev_h, dev_l, sb_c)
                            continue

                        # 2B. Check Tier-1 at 5m close (Donchian Touch Trigger 1 + MACD Trigger 2)
                        cur_state = self._compute_developing_state(c_data, prev_i, dev_o, dev_h, dev_l, sb_c)
                        prev_state = cur_state
                        adx_ok_c = (adx_threshold is None) or (cur_state["adx"] >= adx_threshold)
                        if not adx_ok_c:
                            continue

                        t1_action: Optional[str] = None
                        slope_val = cur_state["ema50_slope"]
                        # Trigger 1: Donchian Touch + Price Action
                        bull_t1 = (
                            (dev_h >= prev_d_up or sb_c >= prev_d_up)
                            and cur_state["st_dir"] == 1
                            and cur_state["c"] > cur_state["ema50"]
                            and cur_state["rsi14"] <= 75.0
                            and (not self.profile.require_slope_alignment or slope_val >= 0.0)
                            and _check_wick_and_candle("BUY", dev_o, dev_h, dev_l, sb_c, cur_state["atr14"])
                        )
                        bear_t1 = (
                            (dev_l <= prev_d_low or sb_c <= prev_d_low)
                            and cur_state["st_dir"] == -1
                            and cur_state["c"] < cur_state["ema50"]
                            and cur_state["rsi14"] >= 25.0
                            and (not self.profile.require_slope_alignment or slope_val <= 0.0)
                            and _check_wick_and_candle("SELL", dev_o, dev_h, dev_l, sb_c, cur_state["atr14"])
                        )
                        if bull_t1:
                            t1_action = "BUY"
                        elif bear_t1:
                            t1_action = "SELL"
                        elif enable_macd_t2 and cur_state["macd"] is not None and cur_state["prev_macd"] is not None:
                            # Trigger 2: SuperTrend + MACD Momentum Continuation
                            m_c, ms_c = cur_state["macd"], cur_state["macd_sig"]
                            m_p, ms_p = cur_state["prev_macd"], cur_state["prev_macd_sig"]
                            if (
                                cur_state["st_dir"] == 1
                                and cur_state["c"] > cur_state["ema50"]
                                and (m_p <= ms_p and m_c > ms_c)
                                and (45.0 <= cur_state["rsi14"] <= 70.0)
                                and (sb_c > dev_o)
                                and (not self.profile.require_slope_alignment or slope_val >= 0.0)
                                and _check_wick_and_candle("BUY", dev_o, dev_h, dev_l, sb_c, cur_state["atr14"])
                            ):
                                t1_action = "BUY"
                            elif (
                                cur_state["st_dir"] == -1
                                and cur_state["c"] < cur_state["ema50"]
                                and (m_p >= ms_p and m_c < ms_c)
                                and (30.0 <= cur_state["rsi14"] <= 55.0)
                                and (sb_c < dev_o)
                                and (not self.profile.require_slope_alignment or slope_val <= 0.0)
                                and _check_wick_and_candle("SELL", dev_o, dev_h, dev_l, sb_c, cur_state["atr14"])
                            ):
                                t1_action = "SELL"

                        if t1_action is not None and _should_pass_ml(prev_i, t1_action, prev_adx):
                            fill_px = (
                                round(sb_ask_c + sb_slip, 2)
                                if t1_action == "BUY"
                                else round(sb_bid_c - sb_slip, 2)
                            )
                            new_t = self._open_trade(
                                s, t1_action, i, sb_date, fill_px, cur_state["atr14"],
                                sl_atr_mult, min_sl_dist, eff_scale_out_r, tp2_mult,
                                contract_size, spec["min_lot"], sym_equity,
                            )
                            daily_trade_counts[sb_day] += 1
                            last_trade_bar_idx = i
                            active_trades.append(new_t)
                    continue

                # =========================================================================
                # 1H DISCRETE FALLBACK (when 5M subbars are unavailable, e.g. >60d ago)
                # =========================================================================
                day_str = dt_str[:10]
                spread, slippage, _ = get_session_friction(s, dt_str, spec, dynamic_spreads)
                bid_o, bid_h, bid_l, bid_c, ask_o, ask_h, ask_l, ask_c = _bar_bid_ask(
                    o_curr, h_curr, l_curr, c_curr, spread, is_bid_bars[i]
                )

                # 1. Manage existing open positions on bar i
                surviving_trades: List[Dict[str, Any]] = []
                for t in active_trades:
                    tsl_buf = self._resolve_trail_buffer(s, spec, t["sl_dist"], entry_price=t["entry_fill"])
                    done = self._manage_trade_step(
                        trade=t,
                        bar_idx=i,
                        dt_str=dt_str,
                        hour=hour_bar,
                        minute=min_bar,
                        bid_h=bid_h,
                        bid_l=bid_l,
                        bid_c=bid_c,
                        ask_h=ask_h,
                        ask_l=ask_l,
                        ask_c=ask_c,
                        slippage=slippage,
                        swap_daily=swap_daily,
                        contract_size=contract_size,
                        be_offset=be_offset,
                        tsl_buffer=tsl_buf,
                        is_crypto=is_crypto_sym,
                        max_holding_bars=max_holding_bars,
                    )
                    if done is not None:
                        _record_exit(done, ts_bar)
                    else:
                        surviving_trades.append(t)
                active_trades = surviving_trades

                # 2. Evaluate new entry signals on bar i (zero lookahead)
                if ema50[prev_i] is None or atr14[prev_i] is None or prev_d_up is None or prev_d_low is None:
                    continue
                if not _can_enter(i, day_str, dt_str, hour_bar, min_bar, wday_bar, ts_bar, use_ts_cooldown=False):
                    continue

                c_prev, trend_val, st_dir = closes[prev_i], ema50[prev_i], st["direction"][prev_i]
                slope_val = ema_slopes[prev_i]
                h_prev, l_prev, o_prev = highs[prev_i], lows[prev_i], opens[prev_i]
                adx_ok = (adx_threshold is None) or (prev_adx >= adx_threshold)

                # Trigger 1: Intrabar Donchian Touch based on causal closed bar prev_i
                macro_bull = c_prev > trend_val
                macro_bear = c_prev < trend_val
                if self.profile.require_slope_alignment:
                    if macro_bull and slope_val < 0.0:
                        macro_bull = False
                    if macro_bear and slope_val > 0.0:
                        macro_bear = False

                tier2_eligible = allow_tier2_touch and (len(active_trades) == 0)
                if not tier2_eligible:
                    if not _check_wick_and_candle("BUY", o_prev, h_prev, l_prev, c_prev, atr14[prev_i]):
                        macro_bull = False
                    if not _check_wick_and_candle("SELL", o_prev, h_prev, l_prev, c_prev, atr14[prev_i]):
                        macro_bear = False

                is_bull = adx_ok and (bid_h >= prev_d_up) and (st_dir == 1) and macro_bull
                is_bear = adx_ok and (ask_l <= prev_d_low) and (st_dir == -1) and macro_bear

                if is_bull or is_bear:
                    action = "BUY" if is_bull else "SELL"
                    if _should_pass_ml(prev_i, action, prev_adx):
                        if action == "BUY":
                            fill_px = round(max(ask_o, prev_d_up + spread) + slippage, 2)
                        else:
                            fill_px = round(min(bid_o, prev_d_low - spread) - slippage, 2)
                        new_trade = self._open_trade(
                            s, action, i, dt_str, fill_px, atr14[prev_i],
                            sl_atr_mult, min_sl_dist, eff_scale_out_r, tp2_mult,
                            contract_size, spec["min_lot"], sym_equity,
                        )
                        daily_trade_counts[day_str] += 1
                        last_trade_bar_idx = i
                        tsl_buf = self._resolve_trail_buffer(s, spec, new_trade["sl_dist"], entry_price=new_trade["entry_fill"])
                        done_same = self._manage_trade_step(
                            trade=new_trade,
                            bar_idx=i,
                            dt_str=dt_str,
                            hour=hour_bar,
                            minute=min_bar,
                            bid_h=bid_h,
                            bid_l=bid_l,
                            bid_c=bid_c,
                            ask_h=ask_h,
                            ask_l=ask_l,
                            ask_c=ask_c,
                            slippage=slippage,
                            swap_daily=swap_daily,
                            contract_size=contract_size,
                            be_offset=be_offset,
                            tsl_buffer=tsl_buf,
                            is_crypto=is_crypto_sym,
                            max_holding_bars=max_holding_bars,
                        )
                        if done_same is not None:
                            _record_exit(done_same, ts_bar)
                        else:
                            active_trades.append(new_trade)
                    continue

                # Trigger 2 (1H Close): MACD Momentum Continuation evaluated at bar i close, filled at c_curr
                if enable_macd_t2:
                    m_line, m_sig = macd["macd"], macd["signal"]
                    if (
                        ema50[i] is not None
                        and atr14[i] is not None
                        and rsi14[i] is not None
                        and m_line[i] is not None
                        and m_sig[i] is not None
                        and m_line[prev_i] is not None
                        and m_sig[prev_i] is not None
                    ):
                        adx_i = adx_vals[i] if (i < len(adx_vals) and adx_vals[i] is not None) else 20.0
                        if adx_threshold is None or adx_i >= adx_threshold:
                            st_i = st["direction"][i]
                            slope_i = ema_slopes[i]
                            rsi_i = rsi14[i]
                            t2_action: Optional[str] = None
                            if (
                                st_i == 1
                                and c_curr > ema50[i]
                                and (m_line[prev_i] <= m_sig[prev_i] and m_line[i] > m_sig[i])
                                and (45.0 <= rsi_i <= 70.0)
                                and (c_curr > o_curr)
                                and (not self.profile.require_slope_alignment or slope_i >= 0.0)
                                and _check_wick_and_candle("BUY", o_curr, h_curr, l_curr, c_curr, atr14[i])
                            ):
                                t2_action = "BUY"
                            elif (
                                st_i == -1
                                and c_curr < ema50[i]
                                and (m_line[prev_i] >= m_sig[prev_i] and m_line[i] < m_sig[i])
                                and (30.0 <= rsi_i <= 55.0)
                                and (c_curr < o_curr)
                                and (not self.profile.require_slope_alignment or slope_i <= 0.0)
                                and _check_wick_and_candle("SELL", o_curr, h_curr, l_curr, c_curr, atr14[i])
                            ):
                                t2_action = "SELL"

                            if t2_action is not None and _should_pass_ml(prev_i, t2_action, prev_adx):
                                fill_px = round(ask_c + slippage, 2) if t2_action == "BUY" else round(bid_c - slippage, 2)
                                new_trade = self._open_trade(
                                    s, t2_action, i, dt_str, fill_px, atr14[i],
                                    sl_atr_mult, min_sl_dist, eff_scale_out_r, tp2_mult,
                                    contract_size, spec["min_lot"], sym_equity,
                                )
                                daily_trade_counts[day_str] += 1
                                last_trade_bar_idx = i
                                active_trades.append(new_trade)

            # Mark-to-market any positions still open at end of historical window
            if active_trades and n > 0:
                last_idx = n - 1
                last_dt = dates[last_idx]
                l_h, l_m, _, _ = _parse_dt_fields(last_dt)
                sp_end, slp_end, _ = get_session_friction(s, last_dt, spec, dynamic_spreads)
                _, _, _, bid_end, _, _, _, ask_end = _bar_bid_ask(
                    opens[last_idx], highs[last_idx], lows[last_idx], closes[last_idx], sp_end, is_bid_bars[last_idx]
                )
                for t in active_trades:
                    exit_fill = round(bid_end - slp_end, 2) if t["action"] == "BUY" else round(ask_end + slp_end, 2)
                    actual_risk = max(1e-6, t["sl_dist"] * t["lots"] * contract_size)
                    hours_held = last_idx - t["entry_bar"]
                    active_lots = t["remaining_lots"] if t["stage1_closed"] else t["lots"]
                    swap_usd = (hours_held / 24.0) * swap_daily * active_lots * contract_size
                    comm_usd = float(self.profile.commission_per_lot) * t["lots"]
                    if t["action"] == "BUY":
                        stage2_pnl = (exit_fill - t["entry_fill"]) * active_lots * contract_size
                    else:
                        stage2_pnl = (t["entry_fill"] - exit_fill) * active_lots * contract_size
                    net_pnl = round(t["stage1_pnl"] + stage2_pnl - swap_usd - comm_usd, 2)
                    net_r = round(net_pnl / actual_risk, 2)
                    closed_trades.append(BacktestTrade(
                        symbol=s,
                        direction=t["action"],
                        entry_bar=t["entry_bar"],
                        entry_date=t["entry_date"],
                        entry_price=t["entry_fill"],
                        initial_sl=t["initial_sl"],
                        current_sl=t["current_sl"],
                        risk_distance=t["sl_dist"],
                        planned_risk_usd=t["planned_risk_usd"],
                        initial_volume=t["lots"],
                        remaining_volume=active_lots,
                        scale_out_executed=t["stage1_closed"],
                        scale_out_price=t.get("stage1_exit_fill"),
                        scale_out_pnl=round(t["stage1_pnl"], 2),
                        scale_out_date=t.get("stage1_date"),
                        is_runner=t["stage1_closed"],
                        peak_excursion=t["peak_price"],
                        exit_bar=last_idx,
                        exit_date=last_dt,
                        exit_price=exit_fill,
                        exit_reason="END_OF_BACKTEST",
                        net_pnl=net_pnl,
                        net_r=net_r,
                        commission=round(comm_usd, 2),
                        swaps=round(swap_usd, 2),
                    ))

        # Sort all completed trades chronologically by exit_date
        closed_trades.sort(key=lambda t: t.exit_date or "")
        current_equity = self.profile.starting_balance
        peak_equity = current_equity
        p2t_dd_usd = 0.0
        p2t_dd_pct = 0.0
        for t in closed_trades:
            current_equity += t.net_pnl
            if current_equity > peak_equity:
                peak_equity = current_equity
            dd_usd = peak_equity - current_equity
            dd_pct = (dd_usd / peak_equity) * 100.0 if peak_equity > 0 else 0.0
            if dd_usd > p2t_dd_usd:
                p2t_dd_usd = dd_usd
            if dd_pct > p2t_dd_pct:
                p2t_dd_pct = dd_pct
            self.auditor.process_bar(t.exit_date or all_dates[-1], current_equity)

        # -------------------------------------------------------------
        # COMPUTE PERFORMANCE METRICS
        # -------------------------------------------------------------
        total_trades = len(closed_trades)
        wins = [t for t in closed_trades if t.net_pnl > 0]
        losses = [t for t in closed_trades if t.net_pnl <= 0]
        win_count = len(wins)
        loss_count = len(losses)
        win_rate = (win_count / total_trades * 100.0) if total_trades > 0 else 0.0

        gross_profit = sum(t.net_pnl for t in wins)
        gross_loss = abs(sum(t.net_pnl for t in losses))
        profit_factor = round(gross_profit / max(1.0, gross_loss), 2)

        net_profit_usd = round(sum(t.net_pnl for t in closed_trades), 2)
        net_r = round(sum(t.net_r for t in closed_trades), 1)
        return_pct = round((net_profit_usd / self.profile.starting_balance) * 100.0, 2)

        avg_win = (gross_profit / win_count) if win_count > 0 else 0.0
        avg_loss = (gross_loss / loss_count) if loss_count > 0 else 0.0
        payoff_ratio = round(avg_win / max(0.01, avg_loss), 2)

        # Compute Monthly Breakdown
        monthly_groups: Dict[str, List[BacktestTrade]] = defaultdict(list)
        for t in closed_trades:
            m = t.exit_date[:7] if t.exit_date else "Unknown"
            monthly_groups[m].append(t)

        monthly_breakdown: Dict[str, Dict[str, Any]] = {}
        for m, m_trades in sorted(monthly_groups.items()):
            m_wins = [t for t in m_trades if t.net_pnl > 0]
            m_pnl = sum(t.net_pnl for t in m_trades)
            monthly_breakdown[m] = {
                "trades": len(m_trades),
                "win_rate": round(len(m_wins) / len(m_trades) * 100.0, 1),
                "pnl_usd": round(m_pnl, 2),
                "net_r": round(sum(t.net_r for t in m_trades), 1),
            }

        # Deflated Sharpe Ratio
        trade_returns = [t.net_r for t in closed_trades]
        dsr = compute_deflated_sharpe_ratio(trade_returns)
        sharpe = (
            round((np.mean(trade_returns) / max(1e-6, np.std(trade_returns))) * math.sqrt(252), 2)
            if len(trade_returns) > 5
            else 0.0
        )

        # Compliance Audit Finalization
        compliance = self.auditor.finalize(current_equity)

        serializable_trades = [
            {
                "symbol": t.symbol,
                "direction": t.direction,
                "entry_date": t.entry_date,
                "entry_price": t.entry_price,
                "exit_date": t.exit_date,
                "exit_price": t.exit_price,
                "exit_reason": t.exit_reason,
                "net_pnl": t.net_pnl,
                "net_r": t.net_r,
                "volume": t.initial_volume,
            }
            for t in closed_trades
        ]

        return BacktestResult(
            profile=self.profile,
            period=period,
            start_date=all_dates[0],
            end_date=all_dates[-1],
            initial_capital=self.profile.starting_balance,
            final_equity=round(current_equity, 2),
            net_profit_usd=net_profit_usd,
            return_pct=return_pct,
            total_trades=total_trades,
            winning_trades=win_count,
            losing_trades=loss_count,
            win_rate_pct=round(win_rate, 2),
            profit_factor=profit_factor,
            net_r=net_r,
            payoff_ratio=payoff_ratio,
            max_drawdown_pct=compliance.max_overall_drawdown_pct if self.profile.is_prop_firm else round(p2t_dd_pct, 2),
            max_drawdown_usd=compliance.max_overall_drawdown_usd if self.profile.is_prop_firm else round(p2t_dd_usd, 2),
            sharpe_ratio=sharpe,
            deflated_sharpe_ratio=round(dsr, 3),
            compliance=compliance,
            trades=serializable_trades,
            monthly_breakdown=monthly_breakdown,
        )
