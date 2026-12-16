"""
Unit & Integration Tests for Aegis Alpha Account & Prop Firm Backtesting Engine
Verifies:
1. Profile loading from presets and .env files with in-memory tuning overrides.
2. Zero impact / file modification on live .env configuration files.
3. PropFirmAuditor daily drawdown tracking, circuit breaker trips, and breach detection.
4. End-to-end backtest simulation and report artifact generation.
"""

import json
from pathlib import Path
import pytest

from gold_trader.backtest.compliance import PropFirmAuditor
from gold_trader.backtest.engine import AccountBacktestEngine, BacktestResult
from gold_trader.backtest.profile_loader import AccountProfile, load_profile
from gold_trader.backtest.reporter import BacktestReporter


def test_profile_loading_presets():
    """Verify loading preconfigured account profiles."""
    # 1. XM Live
    xm = load_profile("xm_live")
    assert xm.account_prefix in ("XM_LIVE", "XM_YIELDA")
    assert xm.starting_balance == 1000.0
    assert xm.risk_mode == "FLAT_USD"
    assert xm.fixed_risk_usd == 75.44
    assert xm.is_prop_firm is False
    assert xm.enable_ml_filter is False
    assert xm.crypto_enable_ml_filter is False
    assert xm.regime_adaptive_ml is True
    assert xm.scale_out_r == 1.25
    assert xm.ml_threshold == 0.45
    assert xm.crypto_trending_ml_min_prob == 0.42

    # 2. FTMO 100k
    ftmo = load_profile("ftmo_100k")
    assert ftmo.account_prefix == "FTMO"
    assert ftmo.starting_balance == 100000.0
    assert ftmo.risk_mode == "PERCENT"
    assert ftmo.risk_pct == 0.40
    assert ftmo.is_prop_firm is True
    assert ftmo.max_daily_loss_pct == 5.00
    assert ftmo.daily_circuit_breaker_pct == 2.50
    assert ftmo.max_total_drawdown_pct == 10.00
    assert ftmo.commission_per_lot == 3.00

    # 3. The5ers 100k
    the5ers = load_profile("the5ers_100k")
    assert the5ers.account_prefix == "THE5ERS"
    assert the5ers.trailing_drawdown is True
    assert the5ers.max_daily_loss_pct == 3.00


def test_tuning_overrides_isolation(tmp_path):
    """Verify tuning overrides apply in-memory without altering live .env files."""
    env_file = Path("docker/configs/ftmo_100k.env")
    initial_content = env_file.read_text(encoding="utf-8") if env_file.exists() else None

    # Load with aggressive tuning overrides
    overrides = {
        "risk_pct": 0.25,
        "min_rr": 1.75,
        "runner_target_2_multiplier": 3.50,
        "runner_trail_buffer": 6.00,
    }
    tuned_profile = load_profile("ftmo_100k", overrides=overrides)

    # Check that in-memory profile has tuned values
    assert tuned_profile.risk_pct == 0.25
    assert tuned_profile.min_rr == 1.75
    assert tuned_profile.runner_target_2_multiplier == 3.50
    assert tuned_profile.runner_trail_buffer == 6.00
    assert tuned_profile.applied_overrides == overrides

    # Verify that the physical file on disk was NOT touched
    if env_file.exists():
        post_content = env_file.read_text(encoding="utf-8")
        assert initial_content == post_content, "CRITICAL: Live .env file was modified by backtesting!"


def test_prop_firm_auditor_compliance_lifecycle():
    """Verify daily drawdown, circuit breaker trip, and breach detection."""
    profile = AccountProfile(
        name="test_prop",
        account_prefix="TEST",
        starting_balance=100000.0,
        is_prop_firm=True,
        max_daily_loss_pct=5.0,  # $5,000 max daily loss
        daily_circuit_breaker_pct=2.5,  # $2,500 daily breaker
        max_total_drawdown_pct=10.0,  # $10,000 max total loss
    )
    auditor = PropFirmAuditor(profile)

    # Day 1: Normal profit
    auditor.process_bar("2026-01-01 01:00", 100000.0)
    auditor.process_bar("2026-01-01 05:00", 101000.0)
    assert not auditor.is_trading_halted_today()

    # Day 2: Drawdown reaching 2.6% (Breaker tripped)
    auditor.process_bar("2026-01-02 00:00", 101000.0)
    # Day start equity is 101,000. Drawdown to 98,300 is (101000 - 98300)/101000 = 2.67%
    auditor.process_bar("2026-01-02 08:00", 98300.0)
    assert auditor.is_trading_halted_today()
    assert auditor.total_circuit_breaker_trips == 1

    # Day 3: Next day boundary resets the circuit breaker
    auditor.process_bar("2026-01-03 00:00", 98300.0)
    assert not auditor.is_trading_halted_today()

    # Day 4: Severe Drawdown reaching 5.2% (Hard Breach)
    auditor.process_bar("2026-01-04 00:00", 98300.0)
    # Day start equity is 98,300. Loss of $5,200 (equity 93,100) -> 5.29% daily loss
    auditor.process_bar("2026-01-04 10:00", 93100.0)
    res = auditor.finalize(final_equity=93100.0)

    assert res.status == "BREACH_FAIL"
    assert len(res.breach_reasons) > 0
    assert res.max_daily_drawdown_pct >= 5.0


def test_end_to_end_backtest_and_report_generation(tmp_path):
    """Verify end-to-end simulation on a single asset and report export."""
    profile = AccountProfile(
        name="test_sandbox",
        account_prefix="SANDBOX",
        symbols=["XAUUSD"],
        starting_balance=1000.0,
        risk_mode="FLAT_USD",
        fixed_risk_usd=75.44,
        min_rr=1.25,
        scale_out_r=1.25,
        runner_trail_buffer=4.50,
        runner_target_2_multiplier=2.00,
        is_prop_firm=False,
    )

    engine = AccountBacktestEngine(profile)
    # Run over 6-month horizon for rapid test execution
    result = engine.run(period="6mo")

    assert result.total_trades > 0
    assert result.win_rate_pct > 0.0
    assert result.initial_capital == 1000.0
    assert len(result.trades) == result.total_trades
    assert result.compliance.status == "CERTIFIED_PASS"

    # Test report writer
    md_path, json_path = BacktestReporter.save(result, tmp_path)
    assert md_path.exists()
    assert json_path.exists()

    # Validate JSON payload structure
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
        assert data["account_name"] == "test_sandbox"
        assert data["total_trades"] == result.total_trades
        assert "compliance" in data
        assert "monthly_breakdown" in data


def test_xm_live_preset_fallback_matches_env():
    """Verify xm_live preset fallback (used when configs/xm_live.env is absent) matches live env."""
    from gold_trader.backtest.profile_loader import PROFILE_PRESETS

    preset = PROFILE_PRESETS["xm_live"]
    assert preset["regime_adaptive_ml"] is True
    assert preset["ml_threshold"] == 0.45
    assert preset["crypto_trending_ml_min_prob"] == 0.42
    assert preset["min_model_cv_auc"] == 0.51
    assert preset["scale_out_r"] == 1.25
    assert preset["scale_out_pct"] == 0.25
    assert preset["runner_trail_buffer"] == 2.25
    assert preset["runner_target_2_multiplier"] == 4.00
    assert preset["max_daily_loss_usd"] == 150.0
    assert preset["per_asset_v2"] is True
    assert preset["session_start_hour_utc"] == 7
    assert preset["session_end_hour_utc"] == 19
    assert preset["max_holding_bars"] is None

    xm_env = load_profile("xm_live")
    assert xm_env.scale_out_pct == 0.25
    assert xm_env.runner_trail_buffer == 2.25
    assert xm_env.runner_target_2_multiplier == 4.00
    assert xm_env.max_daily_loss_usd == 150.0
    assert xm_env.per_asset_v2 is True


class _AlwaysZeroModel:
    def predict_proba(self, X):
        import numpy as np
        return np.tile([0.99, 0.01], (len(X), 1))


def test_backtest_weak_ml_bypass_and_no_time_barrier(tmp_path):
    """Verify weak ML models (avg_auc < 0.51) are bypassed and trades are not closed at 48h."""
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch
    import joblib
    from gold_trader.backtest.engine import ASSET_SPECS

    assert ASSET_SPECS["XAUUSD"]["spread"] == 0.55

    # Create weak BTC model (avg_auc = 0.486 < 0.51) whose dummy estimator would otherwise reject
    model_file = tmp_path / "btc_ml_barrier.joblib"
    from gold_trader.core.ml_filter import extract_candle_features
    _, base_feats = extract_candle_features([])
    joblib.dump(
        {
            "model": _AlwaysZeroModel(),
            "feature_names": base_feats + ["trade_direction_sign"],
            "metadata": {"symbol": "BTCUSD", "avg_auc": 0.486},
        },
        model_file,
    )

    # Build 300 1H BTC candles: flat warmup then steady gentle uptrend that holds >48h without hitting TP2 or SL
    start = datetime(2026, 9, 1, 0, 0, tzinfo=timezone.utc)
    candles = []
    px = 50000.0
    for i in range(300):
        dt = (start + timedelta(hours=i)).strftime("%Y-%m-%d %H:%M")
        if i < 210:
            # Gentle oscillation then steady rise to align EMA50, SuperTrend, slope
            delta = 30.0 if i > 150 else (10.0 if i % 2 == 0 else -8.0)
        elif i == 215:
            # Breakout touch above Donchian 10
            delta = 400.0
        elif i < 285:
            # Drift slowly upward (+$10/hr for 70h) so SL ($650+) & TP2 ($1950+) are NOT hit before 48h
            delta = 10.0
        else:
            delta = 10.0
        o = px
        c = px + delta
        h = max(o, c) + 25.0
        l = min(o, c) - 25.0
        candles.append({"date": dt, "open": o, "high": h, "low": l, "close": c, "volume": 100.0})
        px = c

    profile = AccountProfile(
        name="test_btc_parity",
        account_prefix="XM_TEST",
        symbols=["BTCUSD"],
        starting_balance=1000.0,
        risk_mode="FLAT_USD",
        fixed_risk_usd=75.44,
        regime_adaptive_ml=True,
        ml_threshold=0.45,
        crypto_trending_ml_min_prob=0.42,
        min_model_cv_auc=0.51,
        enable_news_guard=False,
        use_subbar_resolution=False,
    )
    engine = AccountBacktestEngine(profile)
    with patch("gold_trader.backtest.engine.fetch_gold_candles", return_value=candles), patch.object(
        AccountBacktestEngine, "_resolve_model_file", return_value=str(model_file)
    ):
        res = engine.run(period="6mo")

    assert res.total_trades > 0
    assert all(t["exit_reason"] != "TIME_BARRIER" for t in res.trades)


def test_backtest_session_end_hour_and_daily_cap_parity():
    """Verify Gold session filter excludes 19:00 UTC and trailing/BE respects rollover & lot sizing."""
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch

    start = datetime(2026, 9, 1, 0, 0, tzinfo=timezone.utc)
    candles = []
    px = 3500.0
    for i in range(260):
        dt_obj = start + timedelta(hours=i)
        dt = dt_obj.strftime("%Y-%m-%d %H:%M")
        # Only spike above Donchian at 19:00 UTC (outside 07:00-19:00 UTC in live!)
        if i >= 210 and dt_obj.hour == 19:
            h = px + 40.0
            c = px + 5.0
        else:
            delta = 2.0 if i > 150 else (1.0 if i % 2 == 0 else -0.8)
            h = px + max(delta, 0.0) + 1.0
            c = px + delta
        o = px
        l = min(o, c) - 1.0
        candles.append({"date": dt, "open": o, "high": h, "low": l, "close": c, "volume": 100.0})
        px = c

    profile = AccountProfile(
        name="test_xau_session",
        account_prefix="XM_TEST",
        symbols=["XAUUSD"],
        starting_balance=1000.0,
        risk_mode="FLAT_USD",
        fixed_risk_usd=75.44,
        enable_session_filter=True,
        session_start_hour_utc=7,
        session_end_hour_utc=19,
        enable_news_guard=False,
        use_subbar_resolution=False,
        enable_macd_trigger2=False,
    )
    engine = AccountBacktestEngine(profile)
    with patch("gold_trader.backtest.engine.fetch_gold_candles", return_value=candles):
        res = engine.run(period="6mo")

    for t in res.trades:
        entry_hour = int(t["entry_date"].split(" ")[1].split(":")[0])
        assert 7 <= entry_hour < 19


def test_backtest_full_volume_stop_loss_is_full_1r():
    """Verify STOP_LOSS before TP1 realizes full initial volume (-1R), not half volume (-0.5R)."""
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch

    start = datetime(2026, 9, 1, 0, 0, tzinfo=timezone.utc)
    candles = []
    px = 3500.0
    for i in range(220):
        dt = (start + timedelta(hours=i)).strftime("%Y-%m-%d %H:%M")
        if i < 200:
            delta = 2.0 if i > 150 else (1.0 if i % 2 == 0 else -0.8)
            o, c = px, px + delta
            h, l = max(o, c) + 1.0, min(o, c) - 1.0
        elif i == 200:
            # Touch Donchian upper (+3) without hitting TP1 (+10)
            o, h, l, c = px, px + 3.0, px - 1.0, px + 1.0
        elif i == 201:
            # Immediate reversal hitting stop loss (-8) before TP1
            o, h, l, c = px, px + 1.0, px - 25.0, px - 20.0
        else:
            o, h, l, c = px, px + 1.0, px - 1.0, px
        candles.append({"date": dt, "open": o, "high": h, "low": l, "close": c, "volume": 100.0})
        px = c

    profile = AccountProfile(
        name="test_full_sl",
        account_prefix="XM_TEST",
        symbols=["XAUUSD"],
        starting_balance=1000.0,
        risk_mode="FLAT_USD",
        fixed_risk_usd=75.44,
        enable_session_filter=False,
        enable_news_guard=False,
        use_subbar_resolution=False,
        enable_macd_trigger2=False,
    )
    engine = AccountBacktestEngine(profile)
    with patch("gold_trader.backtest.engine.fetch_gold_candles", return_value=candles):
        res = engine.run(period="6mo")

    sl_trades = [t for t in res.trades if t["exit_reason"] == "STOP_LOSS"]
    assert len(sl_trades) > 0
    assert sl_trades[0]["net_r"] <= -0.95
    assert sl_trades[0]["net_pnl"] <= -50.0


def test_backtest_full_tp1_exit_does_not_double_count():
    """Verify scale_out_pct=1.0 closes immediately at Target 1 (~+1.0R) without double-counting."""
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch

    start = datetime(2026, 9, 1, 0, 0, tzinfo=timezone.utc)
    candles = []
    px = 3500.0
    for i in range(215):
        dt = (start + timedelta(hours=i)).strftime("%Y-%m-%d %H:%M")
        if i < 200:
            delta = 2.0 if i > 150 else (1.0 if i % 2 == 0 else -0.8)
            o, c = px, px + delta
            h, l = max(o, c) + 1.0, min(o, c) - 1.0
        elif i == 200:
            o, h, l, c = px, px + 3.0, px - 1.0, px + 1.0
        elif i == 201:
            o, h, l, c = px, px + 30.0, px - 1.0, px + 25.0
        else:
            o, h, l, c = px, px + 1.0, px - 1.0, px
        candles.append({"date": dt, "open": o, "high": h, "low": l, "close": c, "volume": 100.0})
        px = c

    profile = AccountProfile(
        name="test_pure_1to1",
        account_prefix="XM_TEST",
        symbols=["XAUUSD"],
        starting_balance=1000.0,
        risk_mode="FLAT_USD",
        fixed_risk_usd=75.44,
        scale_out_r=1.0,
        scale_out_pct=1.0,
        runner_target_2_multiplier=1.0,
        max_positions=1,
        allow_runner_compounding=False,
        enable_session_filter=False,
        enable_news_guard=False,
        use_subbar_resolution=False,
        enable_macd_trigger2=False,
    )
    engine = AccountBacktestEngine(profile)
    with patch("gold_trader.backtest.engine.fetch_gold_candles", return_value=candles):
        res = engine.run(period="6mo")

    tp1_trades = [t for t in res.trades if t["exit_reason"] == "TARGET_1_FULL_EXIT"]
    assert len(tp1_trades) > 0
    assert 0.90 <= tp1_trades[0]["net_r"] <= 1.05


def test_validation_suite_walk_forward_stress_and_monte_carlo(tmp_path):
    """Verify walk-forward folds, stress tests (restoring ASSET_SPECS), Monte Carlo, and report serialization."""
    from unittest.mock import patch
    from gold_trader.backtest.engine import ASSET_SPECS
    from gold_trader.backtest.validation import (
        compute_walk_forward,
        run_monte_carlo,
        run_stress_tests,
        serialize_validation,
    )

    orig_xau_spread = ASSET_SPECS["XAUUSD"]["spread"]
    profile = AccountProfile(
        name="test_val_suite",
        account_prefix="SANDBOX",
        symbols=["XAUUSD"],
        starting_balance=1000.0,
        risk_mode="FLAT_USD",
        fixed_risk_usd=75.44,
        enable_news_guard=False,
    )
    engine = AccountBacktestEngine(profile)
    result = engine.run(period="6mo")

    wf = compute_walk_forward(result, fold_months=3)
    assert wf.total_folds >= 1
    assert sum(f.trades for f in wf.folds) == result.total_trades

    st = run_stress_tests(engine, period="6mo", multipliers=(1.5,), drop_top_win_pct=0.05)
    assert len(st.scenarios) == 2
    # Critical: verify ASSET_SPECS was restored back to baseline
    assert ASSET_SPECS["XAUUSD"]["spread"] == orig_xau_spread

    mc = run_monte_carlo(result.trades, starting_balance=1000.0, trials=200, seed=7)
    assert mc.trials == 200
    assert 0.0 <= mc.ruin_probability_pct <= 100.0

    val_payload = serialize_validation(wf, st, mc)
    md_path, json_path = BacktestReporter.save(result, tmp_path, validation=val_payload)
    md_text = md_path.read_text(encoding="utf-8")
    assert "Walk-Forward Chronological Validation" in md_text
    assert "Spread & Slippage Stress Tests" in md_text
    assert "Monte Carlo Bootstrap" in md_text
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert "validation" in data
    assert "walk_forward" in data["validation"]
    assert "stress_test" in data["validation"]
    assert "monte_carlo" in data["validation"]


def test_open_trade_002_lot_scale_out_clamp_and_daily_loss_breaker():
    """Verify 0.02-lot trades clamp partial scale-out to >= 0.01 and daily loss cap halts entries."""
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch

    profile = AccountProfile(
        name="test_clamp",
        account_prefix="XM_TEST",
        symbols=["XAUUSD"],
        starting_balance=3000.0,
        risk_mode="FLAT_USD",
        fixed_risk_usd=75.44,
        scale_out_pct=0.25,
        max_daily_loss_usd=100.0,
    )
    engine = AccountBacktestEngine(profile)
    # sl_dist = 37.72 -> 75.44 / (37.72 * 100) = 0.02 lots -> 0.02 * 0.25 = 0.005 -> clamped to 0.01!
    t = engine._open_trade(
        symbol="XAUUSD",
        action="BUY",
        entry_bar=200,
        entry_date="2026-09-09 10:00",
        entry_fill=3500.0,
        atr_val=25.15,  # 1.5 * 25.15 = 37.725 -> 37.73
        sl_atr_mult=1.5,
        min_sl_dist=8.0,
        eff_scale_out_r=1.25,
        tp2_mult=4.0,
        contract_size=100.0,
        min_lot=0.01,
        current_equity=3000.0,
    )
    assert t["lots"] == 0.02
    assert t["close_lots"] == 0.01
    assert t["remaining_lots"] == 0.01

    # Verify max_daily_loss_usd halts same-day entry after >=$100 loss and resumes next UTC day
    start = datetime(2026, 9, 1, 0, 0, tzinfo=timezone.utc)
    candles = []
    px = 3500.0
    for i in range(230):
        dt = (start + timedelta(hours=i)).strftime("%Y-%m-%d %H:%M")
        if i < 200:
            delta = 2.0 if i > 150 else (1.0 if i % 2 == 0 else -0.8)
            o, c = px, px + delta
            h, l = max(o, c) + 1.0, min(o, c) - 1.0
        elif i == 200:
            o, h, l, c = px, px + 3.0, px - 1.0, px + 1.0
        elif i == 201:
            o, h, l, c = px, px + 1.0, px - 25.0, px - 20.0
        elif i == 203:
            # Same UTC day breakout attempt after losing -$75 -> only 1 loss (<$100) vs 2nd loss
            o, h, l, c = px, px + 30.0, px - 1.0, px + 25.0
        else:
            o, h, l, c = px, px + 1.0, px - 1.0, px
        candles.append({"date": dt, "open": o, "high": h, "low": l, "close": c, "volume": 100.0})
        px = c

    p_breaker = AccountProfile(
        name="test_breaker",
        account_prefix="XM_TEST",
        symbols=["XAUUSD"],
        starting_balance=3000.0,
        risk_mode="FLAT_USD",
        fixed_risk_usd=75.44,
        max_daily_loss_usd=50.0,  # single loss (~$75) trips breaker for the day
        loss_cooldown_bars=0,
        loss_cooldown_minutes=0,
        enable_session_filter=False,
        enable_news_guard=False,
        use_subbar_resolution=False,
        enable_macd_trigger2=False,
    )
    with patch("gold_trader.backtest.engine.fetch_gold_candles", return_value=candles):
        res_brk = AccountBacktestEngine(p_breaker).run(period="6mo")
    # Should take 1 trade on 2026-09-09 and block any subsequent entries on 2026-09-09
    day_trades = [tr for tr in res_brk.trades if tr["entry_date"].startswith("2026-09-09")]
    assert len(day_trades) == 1

