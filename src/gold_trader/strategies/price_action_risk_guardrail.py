"""
Automated Price-Action & Risk Guardrail Trading Strategy
Systematic implementation of the Smart Money Concepts (SMC) & Edge Flow Risk Guardrails
specified in 'Automated Price-Action & Risk Guardrail Trading Blueprint'.

Architecture:
1. Multi-Timeframe Data & Market Structure Engine:
   - N-bar Fractal Symmetry Pivot Detection (N=3 LTF, N=5 MTF/HTF).
   - Active Dealing Range (ADR) Engine with Premium/Discount Equilibrium.
   - Break of Structure (BOS) vs Liquidity Sweep (Wick Break).
   - Change of Character (CHOCH) Reversal Detection.
2. Point of Interest (POI) & Liquidity Zone Engine:
   - Supply & Demand Order Block (OB) Identification with Proximal & Distal boundaries.
   - Zone Mitigation State Machine: UNMITIGATED -> MITIGATED -> INVALIDATED.
   - Equal Highs / Equal Lows (EQH / EQL) Liquidity Pools & Sweeps.
3. Dual Execution Modes:
   - Mode 1: HTF Trend-Aligned Execution (Discount for Longs, Premium for Shorts, 1.0R allocation).
   - Mode 2: Counter-Trend Pullback Execution (Premium for Short pullback, Discount for Long pullback, 0.5R allocation).
4. Edge Flow Risk Guardrail Engine:
   - London (07:00-11:00 UTC) & NY (12:00-16:00 UTC) session gates.
   - News catalyst blackout window (+/-30m).
   - Hard 1.0% risk cap per trade.
   - 2.5% max daily loss circuit breaker (24h halt).
   - 5.0% max daily profit lock.
   - 4 max trades per 24h cycle.
   - 45-minute post-loss cooldown.
5. Profile A (Intraday) & Profile B (Swing Pyramiding) Management & Thesis Invalidation.
"""
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from gold_trader.core.indicators import calc_ema


class PivotType(str, Enum):
    HIGH = "SWING_HIGH"
    LOW = "SWING_LOW"


class ZoneState(str, Enum):
    UNMITIGATED = "UNMITIGATED"
    MITIGATED = "MITIGATED"
    INVALIDATED = "INVALIDATED"


class ExecutionMode(str, Enum):
    MODE_1_TREND_ALIGNED = "MODE_1_TREND_ALIGNED"
    MODE_2_COUNTER_TREND = "MODE_2_COUNTER_TREND"


class StrategyProfile(str, Enum):
    PROFILE_A_INTRADAY = "PROFILE_A"  # Brad Goh Model
    PROFILE_B_SWING = "PROFILE_B"     # Sanjif Saga Model


@dataclass
class FractalPivot:
    index: int
    date: str
    price: float
    pivot_type: PivotType
    confirmed_bar_idx: int  # Bar where the N confirming right bars completed


@dataclass
class DealingRange:
    dr_high: float
    dr_low: float
    equilibrium: float
    established_date: str
    active: bool = True

    @classmethod
    def create(cls, high: float, low: float, date: str) -> "DealingRange":
        eq = low + 0.5 * (high - low)
        return cls(dr_high=high, dr_low=low, equilibrium=eq, established_date=date, active=True)

    def is_discount(self, price: float) -> bool:
        return price < self.equilibrium

    def is_premium(self, price: float) -> bool:
        return price > self.equilibrium


@dataclass
class OrderBlock:
    zone_id: str
    zone_type: str  # "DEMAND" or "SUPPLY"
    proximal: float
    distal: float
    state: ZoneState = ZoneState.UNMITIGATED
    creation_idx: int = 0
    creation_date: str = ""
    bos_confirmation_date: str = ""
    associated_pool_swept: bool = False

    @property
    def width(self) -> float:
        return abs(self.proximal - self.distal)


@dataclass
class LiquidityPool:
    pool_type: str  # "EQH" or "EQL"
    price: float
    swing_indices: List[int]
    creation_date: str
    swept: bool = False
    sweep_date: Optional[str] = None


@dataclass
class BlueprintSignal:
    signal_id: str
    symbol: str
    timestamp: str
    profile: StrategyProfile
    mode: ExecutionMode
    direction: str  # "LONG" or "SHORT"
    entry_price: float
    stop_loss: float
    take_profit: float
    planned_rr: float
    risk_allocation_pct: float  # e.g., 1.0% or 0.5%
    poi_zone: Optional[OrderBlock] = None
    market_state: str = ""      # "DISCOUNT" or "PREMIUM"
    session: str = ""           # "LONDON", "NEW_YORK", "OFF_SESSION"
    news_proximity_mins: int = 999
    reason: str = ""


class EdgeFlowGuardrailEngine:
    """
    Pre-Trade Risk Guardrails & Circuit Breakers (Blueprint Section 6).
    Validates trade requests against systemic risk boundaries before order routing.
    """

    def __init__(
        self,
        max_risk_per_trade_pct: float = 1.0,
        max_daily_loss_pct: float = 2.5,
        max_daily_profit_target_pct: float = 5.0,
        max_daily_trades: int = 4,
        loss_cooldown_minutes: int = 45,
        news_blackout_minutes: int = 30,
        enforce_session_filter: bool = True,
    ):
        self.max_risk_per_trade_pct = max_risk_per_trade_pct
        self.max_daily_loss_pct = max_daily_loss_pct
        self.max_daily_profit_target_pct = max_daily_profit_target_pct
        self.max_daily_trades = max_daily_trades
        self.loss_cooldown_minutes = loss_cooldown_minutes
        self.news_blackout_minutes = news_blackout_minutes
        self.enforce_session_filter = enforce_session_filter

        # Daily tracking state (resets 00:00 UTC)
        self.current_day: Optional[str] = None
        self.daily_start_equity: float = 0.0
        self.daily_realized_pnl_usd: float = 0.0
        self.daily_completed_trades: int = 0
        self.circuit_breaker_active: bool = False
        self.profit_lock_active: bool = False
        self.last_loss_exit_time: Optional[datetime] = None

    def reset_day_if_needed(self, current_dt: datetime, current_equity: float):
        if current_dt.tzinfo is None:
            current_dt = current_dt.replace(tzinfo=timezone.utc)
        day_str = current_dt.strftime("%Y-%m-%d")
        if self.current_day != day_str:
            self.current_day = day_str
            self.daily_start_equity = current_equity
            self.daily_realized_pnl_usd = 0.0
            self.daily_completed_trades = 0
            self.circuit_breaker_active = False
            self.profit_lock_active = False

    @staticmethod
    def get_session_window(dt: datetime, session_mode: str = "STRICT") -> Tuple[bool, str]:
        """
        Session Windows:
        - STRICT: London (07:00–11:00 UTC) & New York (12:00–16:00 UTC)
        - EXTENDED: European Open through US Close (06:00–18:00 UTC)
        - ALL: Unrestricted 24/7 (00:00–24:00 UTC)
        """
        if session_mode == "ALL":
            return True, "ALL_SESSIONS"
        hour = dt.hour + (dt.minute / 60.0)
        if session_mode == "EXTENDED":
            if 6.0 <= hour <= 18.0:
                return True, "EXTENDED_SESSION"
            return False, "OFF_SESSION"
        # STRICT
        if 7.0 <= hour <= 11.0:
            return True, "LONDON"
        elif 12.0 <= hour <= 16.0:
            return True, "NEW_YORK"
        return False, "OFF_SESSION"

    def record_trade_completion(self, exit_dt: datetime, pnl_usd: float, current_equity: float):
        if exit_dt.tzinfo is None:
            exit_dt = exit_dt.replace(tzinfo=timezone.utc)
        self.reset_day_if_needed(exit_dt, current_equity)
        self.daily_completed_trades += 1
        self.daily_realized_pnl_usd += pnl_usd

        # Track loss exit for cooldown
        if pnl_usd < 0:
            self.last_loss_exit_time = exit_dt

        # Check Circuit Breaker (2.5% max daily loss)
        daily_loss_pct = (-self.daily_realized_pnl_usd / max(self.daily_start_equity, 1.0)) * 100.0
        if daily_loss_pct >= self.max_daily_loss_pct:
            self.circuit_breaker_active = True

        # Check Profit Lock (5.0% max daily gain)
        daily_profit_pct = (self.daily_realized_pnl_usd / max(self.daily_start_equity, 1.0)) * 100.0
        if daily_profit_pct >= self.max_daily_profit_target_pct:
            self.profit_lock_active = True

    def validate_pre_trade(
        self,
        current_dt: datetime,
        risk_pct: float,
        current_equity: float,
        is_news_blackout: bool = False,
        profile: StrategyProfile = StrategyProfile.PROFILE_A_INTRADAY,
        session_mode: str = "STRICT",
    ) -> Tuple[bool, str]:
        """
        Validate trade entry against Edge Flow guardrails.
        Returns (is_approved, rejection_reason).
        """
        if current_dt.tzinfo is None:
            current_dt = current_dt.replace(tzinfo=timezone.utc)
        self.reset_day_if_needed(current_dt, current_equity)

        # 1. Circuit Breaker Active
        if self.circuit_breaker_active:
            return False, "CIRCUIT_BREAKER_TRIGGERED: Max daily loss limit (-2.5%) reached"

        # 2. Profit Lock Active
        if self.profit_lock_active:
            return False, "PROFIT_LOCK_TRIGGERED: Daily profit target (+5.0%) locked until session reset"

        # 3. Max Risk Per Trade Cap
        if risk_pct > self.max_risk_per_trade_pct:
            return False, f"RISK_EXCEEDED: Requested risk {risk_pct:.2f}% exceeds hard cap {self.max_risk_per_trade_pct:.2f}%"

        # 4. Max Daily Trade Count (4 per 24h)
        if self.daily_completed_trades >= self.max_daily_trades:
            return False, f"TRADE_COUNT_LIMIT: Reached {self.max_daily_trades} completed trades for 24h cycle"

        # 5. Allowed Session Windows (strictly enforced for Profile A Intraday)
        if self.enforce_session_filter and profile == StrategyProfile.PROFILE_A_INTRADAY:
            in_session, session_name = self.get_session_window(current_dt, session_mode=session_mode)
            if not in_session:
                return False, f"OUTSIDE_SESSION_WINDOW: Current time {current_dt.strftime('%H:%M')} UTC outside allowed windows"

        # 6. Economic News Blackout
        if is_news_blackout:
            return False, "NEWS_BLACKOUT: Within +/-30m of High-Impact Macro Catalyst (CPI/NFP/FOMC)"

        # 7. Loss Cooldown Timer (45 minutes post loss)
        if self.last_loss_exit_time is not None:
            l_dt = self.last_loss_exit_time if self.last_loss_exit_time.tzinfo is not None else self.last_loss_exit_time.replace(tzinfo=timezone.utc)
            elapsed_minutes = (current_dt - l_dt).total_seconds() / 60.0
            if 0 <= elapsed_minutes < self.loss_cooldown_minutes:
                rem = self.loss_cooldown_minutes - elapsed_minutes
                return False, f"LOSS_COOLDOWN_ACTIVE: Mandatory cooling-off active ({rem:.1f}m remaining)"

        return True, "APPROVED"


class PriceActionMarketStructureEngine:
    """
    Implements Section 2 & 3:
    - Swing High & Low Pivot Detection (N-bar symmetry)
    - Active Dealing Range (ADR) & Equilibrium
    - BOS vs Liquidity Sweep
    - CHOCH Reversal
    - Order Block Detection & Zone Mitigation State Machine
    - EQH / EQL Liquidity Pools
    """

    def __init__(self, n_ltf: int = 3, n_mtf: int = 5):
        self.n_ltf = n_ltf
        self.n_mtf = n_mtf

    @staticmethod
    def detect_pivots(
        candles: List[Dict[str, Any]],
        n_bars: int = 5,
        up_to_idx: Optional[int] = None,
    ) -> List[FractalPivot]:
        """
        Calculates confirmed fractal pivots up to `up_to_idx` with zero lookahead.
        A candidate pivot at bar i requires n_bars to left and n_bars to right.
        Therefore, bar i is confirmed at bar i + n_bars.
        """
        max_idx = (len(candles) - 1) if up_to_idx is None else up_to_idx
        pivots: List[FractalPivot] = []

        # Candidate i must have at least n_bars to the left and n_bars to the right
        for i in range(n_bars, max_idx - n_bars + 1):
            confirmed_at = i + n_bars
            if confirmed_at > max_idx:
                break

            c_high = float(candles[i]["high"])
            c_low = float(candles[i]["low"])

            # Left and right windows
            left_highs = [float(candles[j]["high"]) for j in range(i - n_bars, i)]
            right_highs = [float(candles[j]["high"]) for j in range(i + 1, i + n_bars + 1)]
            left_lows = [float(candles[j]["low"]) for j in range(i - n_bars, i)]
            right_lows = [float(candles[j]["low"]) for j in range(i + 1, i + n_bars + 1)]

            is_swing_high = c_high > max(left_highs) and c_high > max(right_highs)
            is_swing_low = c_low < min(left_lows) and c_low < min(right_lows)

            if is_swing_high:
                pivots.append(FractalPivot(
                    index=i,
                    date=str(candles[i]["date"]),
                    price=c_high,
                    pivot_type=PivotType.HIGH,
                    confirmed_bar_idx=confirmed_at,
                ))
            if is_swing_low:
                pivots.append(FractalPivot(
                    index=i,
                    date=str(candles[i]["date"]),
                    price=c_low,
                    pivot_type=PivotType.LOW,
                    confirmed_bar_idx=confirmed_at,
                ))

        return pivots

    @staticmethod
    def calculate_atr(candles: List[Dict[str, Any]], period: int = 14) -> List[float]:
        """Calculates Average True Range."""
        if not candles:
            return []
        tr_list = []
        for i in range(len(candles)):
            c = candles[i]
            h = float(c["high"])
            l = float(c["low"])
            if i == 0:
                tr_list.append(h - l)
            else:
                prev_close = float(candles[i - 1]["close"])
                tr = max(h - l, abs(h - prev_close), abs(l - prev_close))
                tr_list.append(tr)

        atr = [0.0] * len(candles)
        if len(candles) < period:
            return [sum(tr_list) / max(len(tr_list), 1)] * len(candles)

        atr[period - 1] = sum(tr_list[:period]) / period
        for i in range(period, len(candles)):
            atr[i] = (atr[i - 1] * (period - 1) + tr_list[i]) / period
        # Fill earlier values
        for i in range(period - 1):
            atr[i] = atr[period - 1]
        return atr

    @staticmethod
    def identify_liquidity_pools(
        pivots: List[FractalPivot],
        current_price: float,
        atr_14: float,
    ) -> List[LiquidityPool]:
        """
        Equal Highs / Equal Lows (EQH / EQL) clusters:
        Tolerance = Price * 0.0005 or 0.2 * ATR(14)
        """
        tolerance = min(current_price * 0.0005, 0.20 * max(atr_14, 0.01))
        pools: List[LiquidityPool] = []

        # Only evaluate recent 12 pivots to avoid O(P^2) explosion on large histories
        recent_pivots = pivots[-12:] if len(pivots) > 12 else pivots
        high_pivots = [p for p in recent_pivots if p.pivot_type == PivotType.HIGH]
        low_pivots = [p for p in recent_pivots if p.pivot_type == PivotType.LOW]

        # Check EQH clusters
        for i in range(len(high_pivots)):
            cluster = [high_pivots[i]]
            for j in range(i + 1, len(high_pivots)):
                if abs(high_pivots[j].price - high_pivots[i].price) <= tolerance:
                    cluster.append(high_pivots[j])
            if len(cluster) >= 2:
                avg_p = sum(p.price for p in cluster) / len(cluster)
                pools.append(LiquidityPool(
                    pool_type="EQH",
                    price=avg_p,
                    swing_indices=[p.index for p in cluster],
                    creation_date=cluster[-1].date,
                ))

        # Check EQL clusters
        for i in range(len(low_pivots)):
            cluster = [low_pivots[i]]
            for j in range(i + 1, len(low_pivots)):
                if abs(low_pivots[j].price - low_pivots[i].price) <= tolerance:
                    cluster.append(low_pivots[j])
            if len(cluster) >= 2:
                avg_p = sum(p.price for p in cluster) / len(cluster)
                pools.append(LiquidityPool(
                    pool_type="EQL",
                    price=avg_p,
                    swing_indices=[p.index for p in cluster],
                    creation_date=cluster[-1].date,
                ))

        return pools

    @staticmethod
    def update_zone_mitigation(
        zones: List[OrderBlock],
        current_candle: Dict[str, Any],
    ) -> List[OrderBlock]:
        """
        Update state machine for Order Blocks:
        - UNMITIGATED: default
        - MITIGATED: Low <= Demand_proximal or High >= Supply_proximal
        - INVALIDATED: Body Close beyond distal edge (Close < Demand_distal or Close > Supply_distal)
        """
        c_high = float(current_candle["high"])
        c_low = float(current_candle["low"])
        c_close = float(current_candle["close"])

        active_zones: List[OrderBlock] = []

        for z in zones:
            if z.state == ZoneState.INVALIDATED:
                continue

            if z.zone_type == "DEMAND":
                # Invalidation check: candle body closes below distal
                if c_close < z.distal:
                    z.state = ZoneState.INVALIDATED
                    continue
                # Mitigation check: price taps proximal edge
                elif c_low <= z.proximal and z.state == ZoneState.UNMITIGATED:
                    z.state = ZoneState.MITIGATED

            elif z.zone_type == "SUPPLY":
                # Invalidation check: candle body closes above distal
                if c_close > z.distal:
                    z.state = ZoneState.INVALIDATED
                    continue
                # Mitigation check: price taps proximal edge
                elif c_high >= z.proximal and z.state == ZoneState.UNMITIGATED:
                    z.state = ZoneState.MITIGATED

            active_zones.append(z)

        return active_zones


class PriceActionRiskGuardrailStrategy:
    """
    Main Strategy Engine implementing all Blueprint logic:
    - Mode 1: HTF Trend-Aligned Execution
    - Mode 2: Counter-Trend Pullback Execution
    - Profile A (Intraday) & Profile B (Swing Pyramiding)
    - Full Guardrails Integration
    """

    def __init__(
        self,
        symbol: str = "XAUUSD",
        profile: StrategyProfile = StrategyProfile.PROFILE_A_INTRADAY,
        contract_size: float = 100.0,
        risk_per_trade_pct: float = 1.0,
        account_equity: float = 100000.0,
        enforce_session_filter: bool = True,
        enable_guardrails: bool = True,
        touch_window_bars: int = 12,
        session_mode: str = "STRICT",
        sl_atr_mult: float = 0.25,
        min_rr: float = 1.5,
        allow_mode_2: bool = True,
    ):
        self.symbol = symbol
        self.profile = profile
        self.contract_size = contract_size
        self.risk_per_trade_pct = min(risk_per_trade_pct, 1.0)  # Hard cap 1.0%
        self.account_equity = account_equity
        self.enforce_session_filter = enforce_session_filter
        self.enable_guardrails = enable_guardrails
        self.touch_window_bars = touch_window_bars
        self.session_mode = session_mode
        self.sl_atr_mult = sl_atr_mult
        self.min_rr = min_rr
        self.allow_mode_2 = allow_mode_2

        self.structure_engine = PriceActionMarketStructureEngine(n_ltf=3, n_mtf=5)
        self.guardrail_engine = EdgeFlowGuardrailEngine(
            max_risk_per_trade_pct=1.0,
            max_daily_loss_pct=2.5,
            max_daily_profit_target_pct=5.0,
            max_daily_trades=4,
            loss_cooldown_minutes=45,
            enforce_session_filter=enforce_session_filter,
        )

        # Active state memory
        self.active_order_blocks: List[OrderBlock] = []
        self.active_order_block_ids: set[str] = set()
        self.last_evaluated_mtf_idx: int = -1
        self.current_dealing_range: Optional[DealingRange] = None
        self.last_htf_bias: str = "NEUTRAL"
        self.mtf_structure: str = "NEUTRAL"
        self.liquidity_pools: List[LiquidityPool] = []
        self.zone_touch_tracker: Dict[str, int] = {}

    def evaluate(
        self,
        ltf_candles: List[Dict[str, Any]],
        current_ltf_idx: int,
        mtf_candles: Optional[List[Dict[str, Any]]] = None,
        htf_candles: Optional[List[Dict[str, Any]]] = None,
        is_news_blackout: bool = False,
        precomputed_pivots: Optional[Dict[str, Any]] = None,
    ) -> Optional[BlueprintSignal]:
        """
        Evaluate market condition at `current_ltf_idx` for signal generation.
        """
        if current_ltf_idx < 30 or not ltf_candles:
            return None

        curr_bar = ltf_candles[current_ltf_idx]
        dt_str = curr_bar.get("date", "")
        curr_dt = curr_bar.get("_dt")
        if curr_dt is None:
            try:
                curr_dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
                if curr_dt.tzinfo is None:
                    curr_dt = curr_dt.replace(tzinfo=timezone.utc)
            except Exception:
                curr_dt = datetime.now(timezone.utc)
            curr_bar["_dt"] = curr_dt

        # 1. Edge Flow Pre-Trade Guardrail Validation
        if self.enable_guardrails:
            approved, reason = self.guardrail_engine.validate_pre_trade(
                current_dt=curr_dt,
                risk_pct=self.risk_per_trade_pct,
                current_equity=self.account_equity,
                is_news_blackout=is_news_blackout,
                profile=self.profile,
                session_mode=self.session_mode,
            )
            if not approved:
                return None

        # 2. Determine HTF & MTF Bias & Dealing Range
        mtf_data = mtf_candles if mtf_candles else ltf_candles[: current_ltf_idx + 1]
        htf_data = htf_candles if htf_candles else mtf_data

        # Fast ATR retrieval
        if precomputed_pivots and "atr_14" in precomputed_pivots:
            atr_list = precomputed_pivots["atr_14"]
            current_atr = atr_list[current_ltf_idx] if current_ltf_idx < len(atr_list) else 1.0
        else:
            atr_series = self.structure_engine.calculate_atr(ltf_candles[: current_ltf_idx + 1], period=14)
            current_atr = atr_series[-1] if atr_series else 1.0

        # Fast or Standard MTF Pivot Retrieval
        if precomputed_pivots:
            mtf_dates = precomputed_pivots["mtf_dates"]
            mtf_pivots = precomputed_pivots["mtf_pivots"]
            mtf_conf = precomputed_pivots["mtf_conf"]

            mtf_idx = bisect.bisect_right(mtf_dates, dt_str) - 1
            if mtf_idx < 5:
                return None
            p_idx = bisect.bisect_right(mtf_conf, mtf_idx)
            cur_mtf_pivots = mtf_pivots[:p_idx]
            curr_mtf_bar = mtf_candles[mtf_idx] if mtf_candles else curr_bar
        else:
            mtf_idx = len(mtf_data) - 1
            cur_mtf_pivots = self.structure_engine.detect_pivots(mtf_data, n_bars=5)
            curr_mtf_bar = mtf_data[-1]

        if len(cur_mtf_pivots) < 2:
            return None

        high_pivots = [p for p in cur_mtf_pivots if p.pivot_type == PivotType.HIGH]
        low_pivots = [p for p in cur_mtf_pivots if p.pivot_type == PivotType.LOW]
        recent_high_p = high_pivots[-1] if high_pivots else None
        recent_low_p = low_pivots[-1] if low_pivots else None

        if recent_high_p is None or recent_low_p is None:
            return None

        # Active Dealing Range (ADR)
        self.current_dealing_range = DealingRange.create(
            high=recent_high_p.price,
            low=recent_low_p.price,
            date=curr_bar["date"],
        )
        c_price = float(curr_bar["close"])
        c_low = float(curr_bar["low"])
        c_high = float(curr_bar["high"])
        is_discount = self.current_dealing_range.is_discount(c_price)
        is_premium = self.current_dealing_range.is_premium(c_price)

        # HTF Directional Bias
        if precomputed_pivots and "htf_dates" in precomputed_pivots:
            htf_dates = precomputed_pivots["htf_dates"]
            htf_closes = precomputed_pivots["htf_closes"]
            htf_ema = precomputed_pivots["htf_ema"]
            htf_idx = bisect.bisect_right(htf_dates, dt_str) - 1
            if htf_idx >= 5:
                ema_val = htf_ema[htf_idx]
                if ema_val is not None:
                    self.last_htf_bias = "BULLISH" if htf_closes[htf_idx] > ema_val else "BEARISH"
                else:
                    self.last_htf_bias = "BULLISH" if htf_closes[htf_idx] > htf_closes[0] else "BEARISH"
            else:
                self.last_htf_bias = "BULLISH" if c_price > self.current_dealing_range.equilibrium else "BEARISH"
        elif htf_candles and len(htf_candles) >= 10:
            htf_dates = [b["date"] for b in htf_candles]
            htf_idx = bisect.bisect_right(htf_dates, dt_str) - 1
            if htf_idx >= 5:
                h_closes = [float(b["close"]) for b in htf_candles[: htf_idx + 1]]
                h_ema = calc_ema(h_closes, 20)[-1]
                if h_ema is not None:
                    self.last_htf_bias = "BULLISH" if h_closes[-1] > h_ema else "BEARISH"
                else:
                    self.last_htf_bias = "BULLISH" if h_closes[-1] > h_closes[0] else "BEARISH"
            else:
                self.last_htf_bias = "BULLISH" if c_price > self.current_dealing_range.equilibrium else "BEARISH"
        elif len(high_pivots) >= 2 and len(low_pivots) >= 2:
            hh = high_pivots[-1].price > high_pivots[-2].price
            hl = low_pivots[-1].price > low_pivots[-2].price
            lh = high_pivots[-1].price < high_pivots[-2].price
            ll = low_pivots[-1].price < low_pivots[-2].price
            if hh and hl:
                self.last_htf_bias = "BULLISH"
            elif lh and ll:
                self.last_htf_bias = "BEARISH"
            else:
                self.last_htf_bias = "BULLISH" if c_price > self.current_dealing_range.equilibrium else "BEARISH"
        else:
            self.last_htf_bias = "BULLISH" if c_price > self.current_dealing_range.equilibrium else "BEARISH"

        # Invalidate active zones if candle body closes beyond distal edge
        for z in self.active_order_blocks:
            if z.state == ZoneState.UNMITIGATED:
                if z.zone_type == "DEMAND" and c_price < z.distal:
                    z.state = ZoneState.INVALIDATED
                elif z.zone_type == "SUPPLY" and c_price > z.distal:
                    z.state = ZoneState.INVALIDATED

        # Detect BOS on completed MTF bar to create Order Blocks (only once per MTF bar)
        if mtf_idx != self.last_evaluated_mtf_idx:
            self.last_evaluated_mtf_idx = mtf_idx
            mtf_close = float(curr_mtf_bar["close"])
            if mtf_close > recent_high_p.price:
                self.mtf_structure = "BULLISH_BOS"
                z_id = f"DEMAND_{curr_mtf_bar.get('date', '')}"
                if z_id not in self.active_order_block_ids:
                    self.active_order_block_ids.add(z_id)
                    cluster_start = max(0, mtf_idx - 3)
                    cluster_candles = mtf_data[cluster_start:mtf_idx]
                    bear_candles = [c for c in cluster_candles if float(c["close"]) < float(c["open"])]
                    if bear_candles:
                        proximal = max(max(float(c["open"]), float(c["high"])) for c in bear_candles)
                        distal = min(float(c["low"]) for c in bear_candles)
                    else:
                        proximal = float(curr_mtf_bar["open"])
                        distal = float(curr_mtf_bar["low"])

                    self.active_order_blocks.append(OrderBlock(
                        zone_id=z_id,
                        zone_type="DEMAND",
                        proximal=proximal,
                        distal=distal,
                        creation_idx=current_ltf_idx,
                        creation_date=curr_bar["date"],
                        bos_confirmation_date=curr_mtf_bar.get("date", ""),
                    ))

            elif mtf_close < recent_low_p.price:
                self.mtf_structure = "BEARISH_BOS"
                z_id = f"SUPPLY_{curr_mtf_bar.get('date', '')}"
                if z_id not in self.active_order_block_ids:
                    self.active_order_block_ids.add(z_id)
                    cluster_start = max(0, mtf_idx - 3)
                    cluster_candles = mtf_data[cluster_start:mtf_idx]
                    bull_candles = [c for c in cluster_candles if float(c["close"]) > float(c["open"])]
                    if bull_candles:
                        proximal = min(min(float(c["open"]), float(c["low"])) for c in bull_candles)
                        distal = max(float(c["high"]) for c in bull_candles)
                    else:
                        proximal = float(curr_mtf_bar["open"])
                        distal = float(curr_mtf_bar["high"])

                    self.active_order_blocks.append(OrderBlock(
                        zone_id=z_id,
                        zone_type="SUPPLY",
                        proximal=proximal,
                        distal=distal,
                        creation_idx=current_ltf_idx,
                        creation_date=curr_bar["date"],
                        bos_confirmation_date=curr_mtf_bar.get("date", ""),
                    ))

            # Update Liquidity Pools on new MTF bar
            self.liquidity_pools = self.structure_engine.identify_liquidity_pools(cur_mtf_pivots, c_price, current_atr)

        # Update zone touch tracker on every LTF bar
        for z in self.active_order_blocks:
            if z.state == ZoneState.UNMITIGATED:
                if z.zone_type == "DEMAND" and c_low <= (z.proximal + 0.1 * current_atr) and c_price >= z.distal:
                    self.zone_touch_tracker[z.zone_id] = current_ltf_idx
                elif z.zone_type == "SUPPLY" and c_high >= (z.proximal - 0.1 * current_atr) and c_price <= z.distal:
                    self.zone_touch_tracker[z.zone_id] = current_ltf_idx

        for p in self.liquidity_pools:
            if not p.swept:
                if p.pool_type == "EQH" and c_high > p.price:
                    p.swept = True
                    p.sweep_date = curr_bar["date"]
                elif p.pool_type == "EQL" and c_low < p.price:
                    p.swept = True
                    p.sweep_date = curr_bar["date"]

        # Detect LTF Pivots with N=3 symmetry for LTF CHOCH
        if precomputed_pivots:
            ltf_pivots = precomputed_pivots["ltf_pivots"]
            ltf_conf = precomputed_pivots["ltf_conf"]
            ltf_p_idx = bisect.bisect_right(ltf_conf, current_ltf_idx)
            cur_ltf_pivots = ltf_pivots[:ltf_p_idx]
        else:
            cur_ltf_pivots = self.structure_engine.detect_pivots(
                ltf_candles[: current_ltf_idx + 1], n_bars=self.structure_engine.n_ltf
            )

        recent_ltf_high = None
        recent_ltf_low = None
        for p in reversed(cur_ltf_pivots):
            if recent_ltf_high is None and p.pivot_type == PivotType.HIGH:
                recent_ltf_high = p
            if recent_ltf_low is None and p.pivot_type == PivotType.LOW:
                recent_ltf_low = p
            if recent_ltf_high is not None and recent_ltf_low is not None:
                break

        ltf_choch = "NEUTRAL"
        if recent_ltf_high and c_price > recent_ltf_high.price:
            ltf_choch = "BULLISH"
        elif recent_ltf_low and c_price < recent_ltf_low.price:
            ltf_choch = "BEARISH"

        _, session_name = EdgeFlowGuardrailEngine.get_session_window(curr_dt)

        # =========================================================================
        # MODE 1: HTF Trend-Aligned Execution
        # =========================================================================
        if self.last_htf_bias == "BULLISH" and is_discount and ltf_choch == "BULLISH":
            demand_zones = [z for z in self.active_order_blocks if z.zone_type == "DEMAND" and z.state == ZoneState.UNMITIGATED]
            for dz in demand_zones:
                last_touch = self.zone_touch_tracker.get(dz.zone_id, -999)
                if 0 <= (current_ltf_idx - last_touch) <= self.touch_window_bars:
                    entry = c_price
                    sl = dz.distal - (self.sl_atr_mult * current_atr)
                    risk_pts = entry - sl
                    if risk_pts <= 0:
                        continue

                    target = max(self.current_dealing_range.dr_high, entry + max(2.0, self.min_rr) * risk_pts)
                    rr = (target - entry) / risk_pts

                    if rr >= self.min_rr:
                        dz.state = ZoneState.MITIGATED
                        return BlueprintSignal(
                            signal_id=f"SIG-M1-LONG-{current_ltf_idx}",
                            symbol=self.symbol,
                            timestamp=dt_str,
                            profile=self.profile,
                            mode=ExecutionMode.MODE_1_TREND_ALIGNED,
                            direction="LONG",
                            entry_price=round(entry, 4),
                            stop_loss=round(sl, 4),
                            take_profit=round(target, 4),
                            planned_rr=round(rr, 2),
                            risk_allocation_pct=1.0,
                            poi_zone=dz,
                            market_state="DISCOUNT",
                            session=session_name,
                            reason="Mode 1 Trend-Aligned Long: HTF Bullish in Discount + Demand Retest + LTF CHOCH",
                        )

        elif self.last_htf_bias == "BEARISH" and is_premium and ltf_choch == "BEARISH":
            supply_zones = [z for z in self.active_order_blocks if z.zone_type == "SUPPLY" and z.state == ZoneState.UNMITIGATED]
            for sz in supply_zones:
                last_touch = self.zone_touch_tracker.get(sz.zone_id, -999)
                if 0 <= (current_ltf_idx - last_touch) <= self.touch_window_bars:
                    entry = c_price
                    sl = sz.distal + (self.sl_atr_mult * current_atr)
                    risk_pts = sl - entry
                    if risk_pts <= 0:
                        continue

                    target = min(self.current_dealing_range.dr_low, entry - max(2.0, self.min_rr) * risk_pts)
                    rr = (entry - target) / risk_pts

                    if rr >= self.min_rr:
                        sz.state = ZoneState.MITIGATED
                        return BlueprintSignal(
                            signal_id=f"SIG-M1-SHORT-{current_ltf_idx}",
                            symbol=self.symbol,
                            timestamp=dt_str,
                            profile=self.profile,
                            mode=ExecutionMode.MODE_1_TREND_ALIGNED,
                            direction="SHORT",
                            entry_price=round(entry, 4),
                            stop_loss=round(sl, 4),
                            take_profit=round(target, 4),
                            planned_rr=round(rr, 2),
                            risk_allocation_pct=1.0,
                            poi_zone=sz,
                            market_state="PREMIUM",
                            session=session_name,
                            reason="Mode 1 Trend-Aligned Short: HTF Bearish in Premium + Supply Retest + LTF CHOCH",
                        )

        # =========================================================================
        # MODE 2: Counter-Trend Pullback Execution
        # =========================================================================
        if self.allow_mode_2:
            if self.last_htf_bias == "BULLISH" and is_premium and ltf_choch == "BEARISH":
                supply_zones = [z for z in self.active_order_blocks if z.zone_type == "SUPPLY" and z.state == ZoneState.UNMITIGATED]
                for sz in supply_zones:
                    last_touch = self.zone_touch_tracker.get(sz.zone_id, -999)
                    if 0 <= (current_ltf_idx - last_touch) <= self.touch_window_bars:
                        entry = c_price
                        sl = sz.distal + (self.sl_atr_mult * current_atr)
                        target = self.current_dealing_range.equilibrium
                        risk_pts = sl - entry

                        if risk_pts > 0 and entry > target:
                            rr = (entry - target) / risk_pts
                            if rr >= max(1.0, self.min_rr * 0.75):
                                sz.state = ZoneState.MITIGATED
                                return BlueprintSignal(
                                    signal_id=f"SIG-M2-SHORT-{current_ltf_idx}",
                                    symbol=self.symbol,
                                    timestamp=dt_str,
                                    profile=self.profile,
                                    mode=ExecutionMode.MODE_2_COUNTER_TREND,
                                    direction="SHORT",
                                    entry_price=round(entry, 4),
                                    stop_loss=round(sl, 4),
                                    take_profit=round(target, 4),
                                    planned_rr=round(rr, 2),
                                    risk_allocation_pct=0.50,
                                    poi_zone=sz,
                                    market_state="PREMIUM",
                                    session=session_name,
                                    reason="Mode 2 Counter-Trend Short: HTF Bullish in Premium + Supply Retest + LTF CHOCH",
                                )

            elif self.last_htf_bias == "BEARISH" and is_discount and ltf_choch == "BULLISH":
                demand_zones = [z for z in self.active_order_blocks if z.zone_type == "DEMAND" and z.state == ZoneState.UNMITIGATED]
                for dz in demand_zones:
                    last_touch = self.zone_touch_tracker.get(dz.zone_id, -999)
                    if 0 <= (current_ltf_idx - last_touch) <= self.touch_window_bars:
                        entry = c_price
                        sl = dz.distal - (self.sl_atr_mult * current_atr)
                        target = self.current_dealing_range.equilibrium
                        risk_pts = entry - sl

                        if risk_pts > 0 and target > entry:
                            rr = (target - entry) / risk_pts
                            if rr >= max(1.0, self.min_rr * 0.75):
                                dz.state = ZoneState.MITIGATED
                                return BlueprintSignal(
                                    signal_id=f"SIG-M2-LONG-{current_ltf_idx}",
                                    symbol=self.symbol,
                                    timestamp=dt_str,
                                    profile=self.profile,
                                    mode=ExecutionMode.MODE_2_COUNTER_TREND,
                                    direction="LONG",
                                    entry_price=round(entry, 4),
                                    stop_loss=round(sl, 4),
                                    take_profit=round(target, 4),
                                    planned_rr=round(rr, 2),
                                    risk_allocation_pct=0.50,
                                    poi_zone=dz,
                                    market_state="DISCOUNT",
                                    session=session_name,
                                    reason="Mode 2 Counter-Trend Long: HTF Bearish in Discount + Demand Retest + LTF CHOCH",
                                )

        return None
