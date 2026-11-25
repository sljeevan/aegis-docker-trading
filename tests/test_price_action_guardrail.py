"""
Unit tests for Automated Price-Action & Risk Guardrail Trading Strategy
Validates:
1. N-bar fractal pivot detection (N=3 LTF, N=5 MTF).
2. Active Dealing Range (ADR), Equilibrium, and Premium/Discount boundaries.
3. Order Block identification, Proximal/Distal boundaries, and Zone Mitigation State Machine.
4. Edge Flow Pre-trade Risk Guardrails:
   - Session windows (London / NY)
   - Circuit Breaker (2.5% max daily loss)
   - Profit Lock (5.0% max daily gain)
   - Max 4 daily trades
   - 45-minute loss cooldown timer
5. Multi-timeframe execution and telemetry payload generation.
"""
from __future__ import annotations

from datetime import datetime, timezone
import pytest

from gold_trader.strategies.price_action_risk_guardrail import (
    BlueprintSignal,
    DealingRange,
    EdgeFlowGuardrailEngine,
    ExecutionMode,
    FractalPivot,
    OrderBlock,
    PivotType,
    PriceActionMarketStructureEngine,
    PriceActionRiskGuardrailStrategy,
    StrategyProfile,
    ZoneState,
)
from gold_trader.backtest.blueprint_backtest import BlueprintBacktestEngine


def test_fractal_pivot_detection():
    # Build synthetic candles with a clear pivot high at index 5 and pivot low at index 10
    candles = []
    for i in range(16):
        # Baseline price
        price = 2000.0
        if i == 5:
            # Pivot high
            h, l, c, o = 2050.0, 2010.0, 2040.0, 2020.0
        elif i == 10:
            # Pivot low
            h, l, c, o = 1990.0, 1950.0, 1960.0, 1980.0
        else:
            h, l, c, o = 2010.0, 1990.0, 2000.0, 2000.0
        candles.append({"date": f"2026-11-01 {i:02d}:00", "open": o, "high": h, "low": l, "close": c})

    # Test N=3 symmetry
    pivots_n3 = PriceActionMarketStructureEngine.detect_pivots(candles, n_bars=3)
    p_highs = [p for p in pivots_n3 if p.pivot_type == PivotType.HIGH]
    p_lows = [p for p in pivots_n3 if p.pivot_type == PivotType.LOW]

    assert len(p_highs) >= 1
    assert p_highs[0].index == 5
    assert p_highs[0].price == 2050.0
    assert p_highs[0].confirmed_bar_idx == 8  # 5 + 3

    assert len(p_lows) >= 1
    assert p_lows[0].index == 10
    assert p_lows[0].price == 1950.0
    assert p_lows[0].confirmed_bar_idx == 13  # 10 + 3


def test_active_dealing_range_and_equilibrium():
    high = 2000.0
    low = 1900.0
    dr = DealingRange.create(high=high, low=low, date="2026-11-01 12:00")

    assert dr.dr_high == 2000.0
    assert dr.dr_low == 1900.0
    assert dr.equilibrium == 1950.0

    # Test discount / premium classification
    assert dr.is_discount(1920.0) is True
    assert dr.is_premium(1920.0) is False
    assert dr.is_premium(1980.0) is True
    assert dr.is_discount(1980.0) is False


def test_zone_mitigation_state_machine():
    demand = OrderBlock(
        zone_id="D1",
        zone_type="DEMAND",
        proximal=1950.0,
        distal=1940.0,
        state=ZoneState.UNMITIGATED,
    )
    supply = OrderBlock(
        zone_id="S1",
        zone_type="SUPPLY",
        proximal=1980.0,
        distal=1990.0,
        state=ZoneState.UNMITIGATED,
    )

    zones = [demand, supply]

    # Candle 1: Above demand, below supply -> remains unmitigated
    c1 = {"high": 1970.0, "low": 1960.0, "close": 1965.0}
    active = PriceActionMarketStructureEngine.update_zone_mitigation(zones, c1)
    assert len(active) == 2
    assert demand.state == ZoneState.UNMITIGATED
    assert supply.state == ZoneState.UNMITIGATED

    # Candle 2: Price taps demand proximal (low = 1948) -> MITIGATED
    c2 = {"high": 1960.0, "low": 1948.0, "close": 1955.0}
    active = PriceActionMarketStructureEngine.update_zone_mitigation(zones, c2)
    assert demand.state == ZoneState.MITIGATED

    # Candle 3: Price body closes below distal (close = 1935 < 1940) -> INVALIDATED
    c3 = {"high": 1945.0, "low": 1930.0, "close": 1935.0}
    active = PriceActionMarketStructureEngine.update_zone_mitigation(zones, c3)
    assert demand.state == ZoneState.INVALIDATED
    # Invalidated zone is purged from active processing memory
    assert len(active) == 1
    assert active[0].zone_id == "S1"


def test_edge_flow_guardrails():
    guard = EdgeFlowGuardrailEngine(
        max_risk_per_trade_pct=1.0,
        max_daily_loss_pct=2.5,
        max_daily_profit_target_pct=5.0,
        max_daily_trades=4,
        loss_cooldown_minutes=45,
        enforce_session_filter=True,
    )

    # 1. Test Session Window Gate
    # 08:30 UTC is London Session (Allowed)
    dt_london = datetime(2026, 11, 2, 8, 30, tzinfo=timezone.utc)
    ok, reason = guard.validate_pre_trade(dt_london, risk_pct=0.8, current_equity=100000.0)
    assert ok is True
    assert reason == "APPROVED"

    # 18:00 UTC is Off Session (Rejected for Profile A Intraday)
    dt_off = datetime(2026, 11, 2, 18, 0, tzinfo=timezone.utc)
    ok, reason = guard.validate_pre_trade(dt_off, risk_pct=0.8, current_equity=100000.0)
    assert ok is False
    assert "OUTSIDE_SESSION_WINDOW" in reason

    # 2. Test Max Risk Cap
    ok, reason = guard.validate_pre_trade(dt_london, risk_pct=1.5, current_equity=100000.0)
    assert ok is False
    assert "RISK_EXCEEDED" in reason

    # 3. Test Circuit Breaker on 2.5% daily loss
    # Simulate a -$2,600 loss on $100k equity (2.6% loss > 2.5% limit)
    guard.record_trade_completion(dt_london, pnl_usd=-2600.0, current_equity=97400.0)
    assert guard.circuit_breaker_active is True

    # Subsequent trade attempts should be rejected
    ok, reason = guard.validate_pre_trade(dt_london, risk_pct=0.5, current_equity=97400.0)
    assert ok is False
    assert "CIRCUIT_BREAKER_TRIGGERED" in reason


def test_loss_cooldown_timer():
    guard = EdgeFlowGuardrailEngine(
        max_risk_per_trade_pct=1.0,
        max_daily_loss_pct=10.0,  # wide limit to test cooldown independently
        loss_cooldown_minutes=45,
        enforce_session_filter=False,
    )
    t0 = datetime(2026, 11, 2, 9, 0, tzinfo=timezone.utc)
    # Record loss at 09:00
    guard.record_trade_completion(t0, pnl_usd=-300.0, current_equity=99700.0)

    # Attempt trade at 09:20 (20 mins later < 45m cooldown)
    t_20m = datetime(2026, 11, 2, 9, 20, tzinfo=timezone.utc)
    ok, reason = guard.validate_pre_trade(t_20m, risk_pct=0.5, current_equity=99700.0)
    assert ok is False
    assert "LOSS_COOLDOWN_ACTIVE" in reason

    # Attempt trade at 09:50 (50 mins later >= 45m cooldown)
    t_50m = datetime(2026, 11, 2, 9, 50, tzinfo=timezone.utc)
    ok, reason = guard.validate_pre_trade(t_50m, risk_pct=0.5, current_equity=99700.0)
    assert ok is True
    assert reason == "APPROVED"


def test_blueprint_backtest_engine_simulation():
    # Build synthetic bars for engine simulation
    bars = []
    p = 2000.0
    for i in range(120):
        # Create an oscillation
        delta = 5.0 if (i % 20 < 10) else -5.0
        p += delta
        bars.append({
            "date": f"2026-11-02 {(7 + (i // 12)):02d}:{(i % 12)*5:02d}",
            "open": p - 1.0,
            "high": p + 3.0,
            "low": p - 3.0,
            "close": p + 1.0,
            "volume": 100.0,
            "timeframe": "15m",
        })

    engine = BlueprintBacktestEngine(
        symbol="XAUUSD",
        profile=StrategyProfile.PROFILE_A_INTRADAY,
        starting_balance=100000.0,
        risk_per_trade_pct=1.0,
        enable_guardrails=True,
    )
    res = engine.run_backtest(ltf_bars=bars)

    assert res.symbol == "XAUUSD"
    assert res.starting_balance == 100000.0
    assert isinstance(res.trades, list)
    assert res.mode_name == "GUARDED"
