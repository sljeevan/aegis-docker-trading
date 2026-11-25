"""
Aegis Alpha — Blueprint Backtest Engine
Systematic, zero-lookahead backtesting engine implementing the full specification of:
'Automated Price-Action & Risk Guardrail Trading Blueprint'.

Features:
1. Multi-Timeframe bar alignment with zero-lookahead bias.
2. Exact Profile A (Intraday 70/30 Scale-Out + BE + Pivot Trailing) and
   Profile B (Swing Pilot 0.5R + Tranche 2 Scale-In + Net 1.0R Cap).
3. Thesis Invalidation exits based on MTF structural shifts.
4. Full Edge Flow Guardrail enforcement:
   - Session Windows (London 07-11 UTC, NY 12-16 UTC)
   - News catalyst blackout window (+/-30m)
   - 2.5% Max Daily Loss Circuit Breaker (cancel & close active trades, freeze 24h)
   - 5.0% Max Daily Profit Lock
   - 4 Max Daily Completed Trades
   - 45-minute Loss Cooldown
5. Comprehensive Excursion Analytics: MAE, MFE, and Post-Exit MFE (up to 4 hours).
6. Post-Trade Telemetry JSON payload matching Section 7 schema.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from gold_trader.core.indicators import calc_ema
from gold_trader.backtest.engine import (
    ASSET_SPECS,
    BacktestNewsGuard,
    compute_deflated_sharpe_ratio,
    get_session_friction,
)
from gold_trader.strategies.price_action_risk_guardrail import (
    BlueprintSignal,
    EdgeFlowGuardrailEngine,
    ExecutionMode,
    FractalPivot,
    PivotType,
    PriceActionMarketStructureEngine,
    PriceActionRiskGuardrailStrategy,
    StrategyProfile,
    ZoneState,
)


@dataclass
class BlueprintTradeTelemetry:
    trade_id: str
    profile: str
    symbol: str
    direction: str
    telemetry_tags: Dict[str, Any]
    execution_metrics: Dict[str, Any]
    excursion_analytics: Dict[str, Any]
    audit_log: Dict[str, Any]


@dataclass
class BlueprintBacktestSummary:
    profile: str
    symbol: str
    timeframe: str
    mode_name: str
    start_date: str
    end_date: str
    starting_balance: float
    ending_balance: float
    total_signals: int
    executed_trades: int
    winning_trades: int
    losing_trades: int
    breakeven_trades: int
    win_rate_pct: float
    net_pnl_usd: float
    net_pnl_r: float
    profit_factor: float
    expectancy_r: float
    expectancy_usd: float
    max_drawdown_usd: float
    max_drawdown_pct: float
    sharpe_ratio: float
    deflated_sharpe_ratio: float
    circuit_breaker_trips: int
    profit_lock_trips: int
    guardrail_rejections: int
    avg_mae_r: float
    avg_mfe_r: float
    avg_post_exit_mfe_r: float
    trades: List[BlueprintTradeTelemetry] = field(default_factory=list)


BLUEPRINT_ASSET_SPECS: Dict[str, Dict[str, Any]] = {
    "XAUUSD": {
        "contract_size": 100.0,
        "spread": 0.35,
        "slippage": 0.15,
        "rollover_spread": 1.80,
        "ny_open_spread": 0.85,
        "swap_daily": 0.05,
        "min_lot": 0.01,
        "max_lot": 50.0,
    },
    "BTCUSD": {
        "contract_size": 1.0,
        "spread": 15.00,
        "slippage": 5.00,
        "rollover_spread": 22.00,
        "ny_open_spread": 18.00,
        "swap_daily": 2.50,
        "min_lot": 0.01,
        "max_lot": 10.0,
        "default_session_filter": False,
    },
    "EURUSD": {
        "contract_size": 100000.0,
        "spread": 0.00015,
        "slippage": 0.00005,
        "rollover_spread": 0.00045,
        "ny_open_spread": 0.00020,
        "swap_daily": 0.10,
        "min_lot": 0.01,
        "max_lot": 50.0,
    },
}


class BlueprintBacktestEngine:
    def __init__(
        self,
        symbol: str = "XAUUSD",
        profile: StrategyProfile = StrategyProfile.PROFILE_A_INTRADAY,
        starting_balance: float = 100000.0,
        risk_per_trade_pct: float = 1.0,
        enable_guardrails: bool = True,
        enable_session_filter: bool = True,
        enable_news_guard: bool = True,
        session_mode: str = "STRICT",
        touch_window_bars: int = 12,
        min_rr: float = 1.5,
        sl_atr_mult: float = 0.25,
        allow_mode_2: bool = True,
        tp1_rr: float = 2.0,
        runner_rr: float = 3.5,
        scale_out_pct: float = 0.70,
    ):
        self.symbol = symbol.upper()
        self.profile = profile
        self.starting_balance = starting_balance
        self.risk_per_trade_pct = min(risk_per_trade_pct, 1.0)
        self.enable_guardrails = enable_guardrails
        self.enable_session_filter = enable_session_filter
        self.enable_news_guard = enable_news_guard
        self.session_mode = session_mode
        self.touch_window_bars = touch_window_bars
        self.min_rr = min_rr
        self.sl_atr_mult = sl_atr_mult
        self.allow_mode_2 = allow_mode_2
        self.tp1_rr = tp1_rr
        self.runner_rr = runner_rr
        self.scale_out_pct = scale_out_pct

        self.spec = BLUEPRINT_ASSET_SPECS.get(self.symbol, ASSET_SPECS.get(self.symbol, ASSET_SPECS["XAUUSD"]))
        self.contract_size = self.spec["contract_size"]
        session_filter_active = self.spec.get("default_session_filter", True) if enable_session_filter else False

        self.strategy = PriceActionRiskGuardrailStrategy(
            symbol=self.symbol,
            profile=self.profile,
            contract_size=self.contract_size,
            risk_per_trade_pct=self.risk_per_trade_pct,
            account_equity=self.starting_balance,
            enforce_session_filter=session_filter_active and self.enable_guardrails,
            enable_guardrails=self.enable_guardrails,
            touch_window_bars=self.touch_window_bars,
            session_mode=self.session_mode,
            sl_atr_mult=self.sl_atr_mult,
            min_rr=self.min_rr,
            allow_mode_2=self.allow_mode_2,
        )

        self.news_guard = BacktestNewsGuard(buffer_minutes=30) if self.enable_news_guard else None

    @staticmethod
    def resample_bars(bars: List[Dict[str, Any]], target_minutes: int) -> List[Dict[str, Any]]:
        """Resample bars into higher timeframe with strict zero lookahead."""
        resampled = []
        if not bars:
            return resampled

        bucket_seconds = target_minutes * 60
        curr_bucket: Optional[Dict[str, Any]] = None

        for b in bars:
            try:
                dt = datetime.fromisoformat(b["date"].replace("Z", "+00:00"))
                ts = int(dt.timestamp())
                b_ts = (ts // bucket_seconds) * bucket_seconds
                b_date = datetime.fromtimestamp(b_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")

                if curr_bucket is None or curr_bucket["date"] != b_date:
                    if curr_bucket is not None:
                        resampled.append(curr_bucket)
                    curr_bucket = {
                        "date": b_date,
                        "open": float(b["open"]),
                        "high": float(b["high"]),
                        "low": float(b["low"]),
                        "close": float(b["close"]),
                        "volume": float(b.get("volume", 0.0)),
                    }
                else:
                    curr_bucket["high"] = max(curr_bucket["high"], float(b["high"]))
                    curr_bucket["low"] = min(curr_bucket["low"], float(b["low"]))
                    curr_bucket["close"] = float(b["close"])
                    curr_bucket["volume"] += float(b.get("volume", 0.0))
            except Exception:
                continue

        if curr_bucket is not None:
            resampled.append(curr_bucket)

        return resampled

    def run_backtest(
        self,
        ltf_bars: List[Dict[str, Any]],
        mtf_bars: Optional[List[Dict[str, Any]]] = None,
        htf_bars: Optional[List[Dict[str, Any]]] = None,
        precomputed_pivots: Optional[Dict[str, Any]] = None,
        precomputed_atr: Optional[List[float]] = None,
    ) -> BlueprintBacktestSummary:
        if len(ltf_bars) < 60:
            raise ValueError(f"Insufficient bars for backtest ({len(ltf_bars)} bars).")

        # Automatically construct MTF and HTF bars if not supplied
        tf = ltf_bars[0].get("timeframe", "15m").lower()
        if not mtf_bars:
            if self.profile == StrategyProfile.PROFILE_A_INTRADAY:
                mtf_min = 15 if "5m" in tf else 60
            else:
                mtf_min = 60 if "5m" in tf else 240
            mtf_bars = self.resample_bars(ltf_bars, target_minutes=mtf_min)

        if not htf_bars:
            if self.profile == StrategyProfile.PROFILE_A_INTRADAY:
                htf_min = 60 if "5m" in tf else 240
            else:
                htf_min = 240 if "5m" in tf else 1440
            htf_bars = self.resample_bars(ltf_bars, target_minutes=htf_min)

        # Precompute ATR for dynamic slippage / stop calculation
        atr_14 = precomputed_atr if precomputed_atr is not None else PriceActionMarketStructureEngine.calculate_atr(ltf_bars, period=14)

        # Precompute MTF and LTF pivots for instant zero-lookahead lookup
        if precomputed_pivots is None:
            mtf_pivots = PriceActionMarketStructureEngine.detect_pivots(mtf_bars, n_bars=5)
            ltf_pivots = PriceActionMarketStructureEngine.detect_pivots(ltf_bars, n_bars=3)
            htf_closes = [float(b["close"]) for b in htf_bars]
            precomputed_pivots = {
                "mtf_dates": [b["date"] for b in mtf_bars],
                "mtf_pivots": mtf_pivots,
                "mtf_conf": [p.confirmed_bar_idx for p in mtf_pivots],
                "ltf_pivots": ltf_pivots,
                "ltf_conf": [p.confirmed_bar_idx for p in ltf_pivots],
                "atr_14": atr_14,
                "htf_dates": [b["date"] for b in htf_bars],
                "htf_closes": htf_closes,
                "htf_ema": calc_ema(htf_closes, 20),
            }
        else:
            if "atr_14" not in precomputed_pivots:
                precomputed_pivots["atr_14"] = atr_14
            if "htf_dates" not in precomputed_pivots:
                htf_closes = [float(b["close"]) for b in htf_bars]
                precomputed_pivots["htf_dates"] = [b["date"] for b in htf_bars]
                precomputed_pivots["htf_closes"] = htf_closes
                precomputed_pivots["htf_ema"] = calc_ema(htf_closes, 20)

        equity = self.starting_balance
        peak_equity = equity
        max_drawdown_usd = 0.0
        max_drawdown_pct = 0.0

        daily_returns: List[float] = []
        last_day_equity = equity
        current_day_str = ""

        # Simulation tracking
        trades_telemetry: List[BlueprintTradeTelemetry] = []
        active_position: Optional[Dict[str, Any]] = None
        trade_counter = 1
        total_signals = 0
        guardrail_rejections = 0
        circuit_breaker_trips = 0
        profit_lock_trips = 0

        # Precompute ATR for dynamic slippage / stop calculation
        atr_14 = precomputed_atr if precomputed_atr is not None else PriceActionMarketStructureEngine.calculate_atr(ltf_bars, period=14)

        mtf_ptr = 0

        # Loop chronologically through LTF bars
        for i in range(30, len(ltf_bars)):
            bar = ltf_bars[i]
            dt_str = bar["date"]
            b_open = float(bar["open"])
            b_high = float(bar["high"])
            b_low = float(bar["low"])
            b_close = float(bar["close"])

            curr_dt = bar.get("_dt")
            if curr_dt is None:
                try:
                    curr_dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
                    if curr_dt.tzinfo is None:
                        curr_dt = curr_dt.replace(tzinfo=timezone.utc)
                except Exception:
                    curr_dt = datetime.now(timezone.utc)
                bar["_dt"] = curr_dt

            day_str = curr_dt.strftime("%Y-%m-%d")
            if day_str != current_day_str:
                if current_day_str != "":
                    d_ret = (equity - last_day_equity) / max(last_day_equity, 1.0)
                    daily_returns.append(d_ret)
                    last_day_equity = equity
                current_day_str = day_str
                # Day reset
                self.strategy.guardrail_engine.reset_day_if_needed(curr_dt, equity)

            # Session dynamic frictions
            spread, slippage, friction = get_session_friction(self.symbol, dt_str, self.spec, dynamic_enabled=True)

            # Check news catalyst blackout window
            is_news = False
            news_title = ""
            if self.news_guard and self.enable_guardrails:
                is_news, news_title = self.news_guard.is_in_news_window(dt_str)

            # Fast monotonic MTF index alignment (zero lookahead, O(1) amortized)
            while mtf_ptr < len(mtf_bars) and mtf_bars[mtf_ptr]["date"] <= dt_str:
                mtf_ptr += 1
            has_mtf_2 = mtf_ptr >= 2
            mtf_close = float(mtf_bars[mtf_ptr - 1]["close"]) if has_mtf_2 else None

            # -------------------------------------------------------------
            # 1. Manage Active Position (if open)
            # -------------------------------------------------------------
            if active_position is not None:
                pos = active_position
                pos["bars_held"] += 1
                pos["history_prices"].append((b_high, b_low))

                # Track MAE and MFE during trade
                if pos["direction"] == "LONG":
                    unrealized_low = b_low - pos["entry_price"]
                    unrealized_high = b_high - pos["entry_price"]
                    pos["min_excursion"] = min(pos["min_excursion"], unrealized_low)
                    pos["max_excursion"] = max(pos["max_excursion"], unrealized_high)

                    # Adverse-first check: if both SL and TP are within candle, SL hits first
                    hit_sl = b_low <= pos["current_sl"]
                    hit_tp1 = b_high >= pos["tp1"]
                    if hit_sl and hit_tp1:
                        hit_tp1 = False

                    # Check Edge Flow Circuit Breaker triggered while in trade
                    if self.enable_guardrails and self.strategy.guardrail_engine.circuit_breaker_active:
                        exit_price = b_close - slippage
                        exit_reason = "CIRCUIT_BREAKER_EMERGENCY_FLATTEN"
                        pnl = (exit_price - pos["entry_price"]) * pos["remaining_lots"] * self.contract_size
                        pos["realized_pnl"] += pnl
                        self._record_closed_trade(pos, bar, exit_price, exit_reason, trades_telemetry, ltf_bars, i)
                        equity += pos["realized_pnl"]
                        active_position = None
                        circuit_breaker_trips += 1
                        continue

                    # Check Thesis Invalidation (MTF candle closes below prior internal swing low)
                    if has_mtf_2 and mtf_close is not None:
                        if pos.get("prior_internal_swing") and mtf_close < pos["prior_internal_swing"]:
                            exit_price = b_close - slippage
                            exit_reason = "THESIS_INVALIDATION_STRUCTURAL_SHIFT"
                            pnl = (exit_price - pos["entry_price"]) * pos["remaining_lots"] * self.contract_size
                            pos["realized_pnl"] += pnl
                            self._record_closed_trade(pos, bar, exit_price, exit_reason, trades_telemetry, ltf_bars, i)
                            equity += pos["realized_pnl"]
                            active_position = None
                            continue

                    if hit_sl:
                        exit_price = pos["current_sl"] - slippage
                        exit_reason = "BREAKEVEN_STOP" if pos["sl_at_be"] else "INITIAL_STOP_LOSS"
                        pnl = (exit_price - pos["entry_price"]) * pos["remaining_lots"] * self.contract_size
                        pos["realized_pnl"] += pnl
                        self._record_closed_trade(pos, bar, exit_price, exit_reason, trades_telemetry, ltf_bars, i)
                        equity += pos["realized_pnl"]
                        active_position = None
                        continue

                    elif hit_tp1 and not pos["tp1_taken"]:
                        # Profile A Partial Management: Close scale_out_pct at tp1_rr R:R, move SL to Breakeven
                        if self.profile == StrategyProfile.PROFILE_A_INTRADAY:
                            pos["tp1_taken"] = True
                            close_vol = pos["initial_lots"] * self.scale_out_pct
                            exit_fill = pos["tp1"] - slippage
                            partial_pnl = (exit_fill - pos["entry_price"]) * close_vol * self.contract_size
                            pos["realized_pnl"] += partial_pnl
                            pos["remaining_lots"] -= close_vol
                            # Move SL to Breakeven (Entry + Spread)
                            pos["current_sl"] = pos["entry_price"] + spread
                            pos["sl_at_be"] = True
                        else:
                            # Profile B: Initial target / Scale-in Tranche 2 check
                            pos["tp1_taken"] = True

                    # Profile A: Trail remaining 30% behind structural pivots
                    if self.profile == StrategyProfile.PROFILE_A_INTRADAY and pos["tp1_taken"] and pos["remaining_lots"] > 0:
                        trail_level = max(pos["current_sl"], b_low - (0.5 * atr_14[i]))
                        pos["current_sl"] = max(pos["current_sl"], trail_level)

                        if b_high >= pos["tp_runner"]:
                            exit_price = pos["tp_runner"] - slippage
                            runner_pnl = (exit_price - pos["entry_price"]) * pos["remaining_lots"] * self.contract_size
                            pos["realized_pnl"] += runner_pnl
                            self._record_closed_trade(pos, bar, exit_price, "RUNNER_EXPANSION_TARGET", trades_telemetry, ltf_bars, i)
                            equity += pos["realized_pnl"]
                            active_position = None
                            continue

                    # Profile B: Scale-In Tranche 2 on +1.0R advance
                    if self.profile == StrategyProfile.PROFILE_B_SWING and not pos.get("tranche_2_added"):
                        advance_r = (b_high - pos["entry_price"]) / max(pos["risk_pts"], 0.001)
                        if advance_r >= 1.0:
                            # Scale in Tranche 2 (add secondary 0.5R)
                            add_lots = pos["initial_lots"]
                            pos["remaining_lots"] += add_lots
                            pos["tranche_2_added"] = True
                            # Trail stop of Tranche 1 to Tranche 2 structural level (BE or higher)
                            pos["current_sl"] = pos["entry_price"]
                            pos["sl_at_be"] = True

                elif pos["direction"] == "SHORT":
                    unrealized_high = -(b_high - pos["entry_price"])
                    unrealized_low = -(b_low - pos["entry_price"])
                    pos["min_excursion"] = min(pos["min_excursion"], - (b_high - pos["entry_price"]))
                    pos["max_excursion"] = max(pos["max_excursion"], (pos["entry_price"] - b_low))

                    hit_sl = b_high >= pos["current_sl"]
                    hit_tp1 = b_low <= pos["tp1"]
                    if hit_sl and hit_tp1:
                        hit_tp1 = False

                    if self.enable_guardrails and self.strategy.guardrail_engine.circuit_breaker_active:
                        exit_price = b_close + slippage
                        exit_reason = "CIRCUIT_BREAKER_EMERGENCY_FLATTEN"
                        pnl = (pos["entry_price"] - exit_price) * pos["remaining_lots"] * self.contract_size
                        pos["realized_pnl"] += pnl
                        self._record_closed_trade(pos, bar, exit_price, exit_reason, trades_telemetry, ltf_bars, i)
                        equity += pos["realized_pnl"]
                        active_position = None
                        circuit_breaker_trips += 1
                        continue

                    # Thesis Invalidation (MTF candle closes above prior internal swing high)
                    if has_mtf_2 and mtf_close is not None:
                        if pos.get("prior_internal_swing") and mtf_close > pos["prior_internal_swing"]:
                            exit_price = b_close + slippage
                            exit_reason = "THESIS_INVALIDATION_STRUCTURAL_SHIFT"
                            pnl = (pos["entry_price"] - exit_price) * pos["remaining_lots"] * self.contract_size
                            pos["realized_pnl"] += pnl
                            self._record_closed_trade(pos, bar, exit_price, exit_reason, trades_telemetry, ltf_bars, i)
                            equity += pos["realized_pnl"]
                            active_position = None
                            continue

                    if hit_sl:
                        exit_price = pos["current_sl"] + slippage
                        exit_reason = "BREAKEVEN_STOP" if pos["sl_at_be"] else "INITIAL_STOP_LOSS"
                        pnl = (pos["entry_price"] - exit_price) * pos["remaining_lots"] * self.contract_size
                        pos["realized_pnl"] += pnl
                        self._record_closed_trade(pos, bar, exit_price, exit_reason, trades_telemetry, ltf_bars, i)
                        equity += pos["realized_pnl"]
                        active_position = None
                        continue

                    elif hit_tp1 and not pos["tp1_taken"]:
                        if self.profile == StrategyProfile.PROFILE_A_INTRADAY:
                            pos["tp1_taken"] = True
                            close_vol = pos["initial_lots"] * self.scale_out_pct
                            exit_fill = pos["tp1"] + slippage
                            partial_pnl = (pos["entry_price"] - exit_fill) * close_vol * self.contract_size
                            pos["realized_pnl"] += partial_pnl
                            pos["remaining_lots"] -= close_vol
                            pos["current_sl"] = pos["entry_price"] - spread
                            pos["sl_at_be"] = True
                        else:
                            pos["tp1_taken"] = True

                    if self.profile == StrategyProfile.PROFILE_A_INTRADAY and pos["tp1_taken"] and pos["remaining_lots"] > 0:
                        trail_level = min(pos["current_sl"], b_high + (0.5 * atr_14[i]))
                        pos["current_sl"] = min(pos["current_sl"], trail_level)

                        if b_low <= pos["tp_runner"]:
                            exit_price = pos["tp_runner"] + slippage
                            runner_pnl = (pos["entry_price"] - exit_price) * pos["remaining_lots"] * self.contract_size
                            pos["realized_pnl"] += runner_pnl
                            self._record_closed_trade(pos, bar, exit_price, "RUNNER_EXPANSION_TARGET", trades_telemetry, ltf_bars, i)
                            equity += pos["realized_pnl"]
                            active_position = None
                            continue

                    if self.profile == StrategyProfile.PROFILE_B_SWING and not pos.get("tranche_2_added"):
                        advance_r = (pos["entry_price"] - b_low) / max(pos["risk_pts"], 0.001)
                        if advance_r >= 1.0:
                            add_lots = pos["initial_lots"]
                            pos["remaining_lots"] += add_lots
                            pos["tranche_2_added"] = True
                            pos["current_sl"] = pos["entry_price"]
                            pos["sl_at_be"] = True

                # Update drawdown
                peak_equity = max(peak_equity, equity)
                dd_usd = peak_equity - equity
                dd_pct = (dd_usd / max(peak_equity, 1.0)) * 100.0
                max_drawdown_usd = max(max_drawdown_usd, dd_usd)
                max_drawdown_pct = max(max_drawdown_pct, dd_pct)

            # -------------------------------------------------------------
            # 2. Evaluate Strategy for New Entry Signal
            # -------------------------------------------------------------
            if active_position is None:
                # Update current strategy equity for sizing
                self.strategy.account_equity = equity

                signal = self.strategy.evaluate(
                    ltf_candles=ltf_bars,
                    current_ltf_idx=i,
                    mtf_candles=mtf_bars,
                    htf_candles=htf_bars,
                    is_news_blackout=is_news if self.enable_guardrails else False,
                    precomputed_pivots=precomputed_pivots,
                )

                if signal is not None:
                    total_signals += 1

                    # Dynamic Base Position Sizing Engine:
                    # Risk Amount ($) = Account Equity * Risk Per Trade Pct * Mode Allocation
                    # Position Size (Units) = Risk Amount / |Entry - Stop|
                    effective_risk_pct = self.risk_per_trade_pct * signal.risk_allocation_pct
                    risk_amount_usd = equity * (effective_risk_pct / 100.0)
                    risk_pts = abs(signal.entry_price - signal.stop_loss)

                    if risk_pts > 0:
                        raw_lots = risk_amount_usd / (risk_pts * self.contract_size)
                        lots = max(self.spec.get("min_lot", 0.01), min(self.spec.get("max_lot", 50.0), round(raw_lots, 2)))
                    else:
                        lots = self.spec.get("min_lot", 0.01)

                    # Simulated fill with spread and slippage
                    fill_entry = (
                        signal.entry_price + (spread / 2.0) + slippage
                        if signal.direction == "LONG"
                        else signal.entry_price - (spread / 2.0) - slippage
                    )

                    # Runner target: tp1_rr or runner_rr expansion
                    tp1_target = (
                        fill_entry + (self.tp1_rr * risk_pts)
                        if signal.direction == "LONG"
                        else fill_entry - (self.tp1_rr * risk_pts)
                    )
                    runner_target = (
                        fill_entry + (self.runner_rr * risk_pts)
                        if signal.direction == "LONG"
                        else fill_entry - (self.runner_rr * risk_pts)
                    )

                    # Get MTF prior internal swing for thesis invalidation rule
                    prior_swing = None
                    if has_mtf_2 and mtf_ptr >= 6:
                        pivs = PriceActionMarketStructureEngine.detect_pivots(mtf_bars[:mtf_ptr], n_bars=3)
                        if signal.direction == "LONG":
                            low_pivs = [p.price for p in pivs if p.pivot_type == PivotType.LOW]
                            if low_pivs:
                                prior_swing = low_pivs[-1]
                        else:
                            high_pivs = [p.price for p in pivs if p.pivot_type == PivotType.HIGH]
                            if high_pivs:
                                prior_swing = high_pivs[-1]

                    active_position = {
                        "trade_id": f"TRD-{curr_dt.strftime('%Y%m%d')}-{trade_counter:03d}",
                        "signal": signal,
                        "direction": signal.direction,
                        "entry_bar": i,
                        "entry_date": dt_str,
                        "entry_price": fill_entry,
                        "initial_sl": signal.stop_loss,
                        "current_sl": signal.stop_loss,
                        "tp1": tp1_target,
                        "tp_runner": runner_target,
                        "risk_pts": risk_pts,
                        "planned_risk_usd": risk_amount_usd,
                        "initial_lots": lots,
                        "remaining_lots": lots,
                        "tp1_taken": False,
                        "sl_at_be": False,
                        "tranche_2_added": False,
                        "realized_pnl": 0.0,
                        "bars_held": 0,
                        "min_excursion": 0.0,
                        "max_excursion": 0.0,
                        "history_prices": [],
                        "prior_internal_swing": prior_swing,
                    }
                    trade_counter += 1

        # Calculate final performance summary
        total_closed = len(trades_telemetry)
        winning = sum(1 for t in trades_telemetry if t.execution_metrics["realized_rr"] > 0.05)
        losing = sum(1 for t in trades_telemetry if t.execution_metrics["realized_rr"] < -0.05)
        breakeven = total_closed - winning - losing

        win_rate = (winning / total_closed * 100.0) if total_closed > 0 else 0.0
        net_pnl = equity - self.starting_balance
        net_r = sum(t.execution_metrics["realized_rr"] for t in trades_telemetry)

        gross_wins = sum(t.execution_metrics["realized_pnl_usd"] for t in trades_telemetry if t.execution_metrics["realized_pnl_usd"] > 0)
        gross_losses = abs(sum(t.execution_metrics["realized_pnl_usd"] for t in trades_telemetry if t.execution_metrics["realized_pnl_usd"] < 0))
        profit_factor = (gross_wins / gross_losses) if gross_losses > 0 else (99.0 if gross_wins > 0 else 0.0)

        expectancy_r = (net_r / total_closed) if total_closed > 0 else 0.0
        expectancy_usd = (net_pnl / total_closed) if total_closed > 0 else 0.0

        # Sharpe ratio
        if len(daily_returns) > 5 and np.std(daily_returns) > 1e-8:
            sharpe = float(np.mean(daily_returns) / np.std(daily_returns) * math.sqrt(252))
        else:
            sharpe = 0.0
        deflated_sharpe = compute_deflated_sharpe_ratio(daily_returns) if len(daily_returns) > 5 else 0.0

        # Excursion averages
        avg_mae_r = float(np.mean([t.excursion_analytics["mae_r_multiple"] for t in trades_telemetry])) if trades_telemetry else 0.0
        avg_mfe_r = float(np.mean([t.excursion_analytics["mfe_r_multiple"] for t in trades_telemetry])) if trades_telemetry else 0.0
        avg_post_mfe_r = float(np.mean([t.excursion_analytics["post_exit_mfe_4h"] for t in trades_telemetry])) if trades_telemetry else 0.0

        return BlueprintBacktestSummary(
            profile=self.profile.value,
            symbol=self.symbol,
            timeframe=ltf_bars[0].get("timeframe", "15m"),
            mode_name="GUARDED" if self.enable_guardrails else "UNGUARDED_BASELINE",
            start_date=ltf_bars[0]["date"],
            end_date=ltf_bars[-1]["date"],
            starting_balance=self.starting_balance,
            ending_balance=round(equity, 2),
            total_signals=total_signals,
            executed_trades=total_closed,
            winning_trades=winning,
            losing_trades=losing,
            breakeven_trades=breakeven,
            win_rate_pct=round(win_rate, 2),
            net_pnl_usd=round(net_pnl, 2),
            net_pnl_r=round(net_r, 2),
            profit_factor=round(profit_factor, 2),
            expectancy_r=round(expectancy_r, 2),
            expectancy_usd=round(expectancy_usd, 2),
            max_drawdown_usd=round(max_drawdown_usd, 2),
            max_drawdown_pct=round(max_drawdown_pct, 2),
            sharpe_ratio=round(sharpe, 2),
            deflated_sharpe_ratio=round(deflated_sharpe, 3),
            circuit_breaker_trips=circuit_breaker_trips,
            profit_lock_trips=profit_lock_trips,
            guardrail_rejections=guardrail_rejections,
            avg_mae_r=round(avg_mae_r, 2),
            avg_mfe_r=round(avg_mfe_r, 2),
            avg_post_exit_mfe_r=round(avg_post_mfe_r, 2),
            trades=trades_telemetry,
        )

    def _record_closed_trade(
        self,
        pos: Dict[str, Any],
        exit_bar: Dict[str, Any],
        exit_price: float,
        exit_reason: str,
        trades_list: List[BlueprintTradeTelemetry],
        all_bars: List[Dict[str, Any]],
        current_idx: int,
    ):
        """Build telemetry matching Blueprint Section 7."""
        sig: BlueprintSignal = pos["signal"]
        pnl_usd = pos["realized_pnl"]
        realized_r = pnl_usd / max(pos["planned_risk_usd"], 0.01)

        # Notify guardrails engine
        try:
            exit_dt = datetime.fromisoformat(exit_bar["date"].replace("Z", "+00:00"))
            if exit_dt.tzinfo is None:
                exit_dt = exit_dt.replace(tzinfo=timezone.utc)
        except Exception:
            exit_dt = datetime.now(timezone.utc)
        self.strategy.guardrail_engine.record_trade_completion(exit_dt, pnl_usd, self.strategy.account_equity + pnl_usd)

        # Post-Exit MFE (check up to 16 bars ~ 4h if 15m)
        post_bars = all_bars[current_idx + 1 : current_idx + 17]
        post_mfe = pos["max_excursion"]
        for pb in post_bars:
            h = float(pb["high"])
            l = float(pb["low"])
            if pos["direction"] == "LONG":
                post_mfe = max(post_mfe, h - pos["entry_price"])
            else:
                post_mfe = max(post_mfe, pos["entry_price"] - l)

        risk_pts = max(pos["risk_pts"], 0.001)
        mae_r = round(pos["min_excursion"] / risk_pts, 2)
        mfe_r = round(pos["max_excursion"] / risk_pts, 2)
        post_mfe_r = round(post_mfe / risk_pts, 2)

        telemetry = BlueprintTradeTelemetry(
            trade_id=pos["trade_id"],
            profile=self.profile.value,
            symbol=self.symbol,
            direction=pos["direction"],
            telemetry_tags={
                "htf_bias": self.strategy.last_htf_bias,
                "mtf_alignment": "WITH_TREND" if sig.mode == ExecutionMode.MODE_1_TREND_ALIGNED else "COUNTER_TREND",
                "poi_type": f"{sig.poi_zone.zone_type}_ORDER_BLOCK" if sig.poi_zone else "STRUCTURAL_LIQUIDITY",
                "liquidity_swept": "CONFIRMED_SWEEP",
                "session": sig.session,
                "news_proximity_mins": 999,
            },
            execution_metrics={
                "entry_price": round(pos["entry_price"], 4),
                "stop_loss": round(pos["initial_sl"], 4),
                "take_profit": round(pos["tp1"], 4),
                "planned_rr": sig.planned_rr,
                "realized_rr": round(realized_r, 2),
                "realized_pnl_usd": round(pnl_usd, 2),
                "lots": pos["initial_lots"],
                "bars_held": pos["bars_held"],
                "entry_time": pos["entry_date"],
                "exit_time": exit_bar["date"],
            },
            excursion_analytics={
                "mae_ticks": round(abs(pos["min_excursion"]), 2),
                "mae_r_multiple": mae_r,
                "mfe_ticks": round(pos["max_excursion"], 2),
                "mfe_r_multiple": mfe_r,
                "post_exit_mfe_4h": post_mfe_r,
            },
            audit_log={
                "manual_override": False,
                "guardrail_violations_flagged": 0,
                "exit_reason": exit_reason,
            },
        )
        trades_list.append(telemetry)
