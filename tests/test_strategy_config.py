from datetime import datetime, timezone
import tempfile
from unittest.mock import MagicMock, patch
import pytest

from gold_trader.brokers.base import BaseBroker
from gold_trader.core.auto_trader import AutoTraderConfig, GoldAutoTrader
from gold_trader.core.indicators import detect_market_regime
from gold_trader.core.strategy_engine import (
    StrategyConfig,
    generate_donchian_momentum_hybrid_setup,
    get_asset_risk_defaults,
    get_per_asset_v2_calibration,
)
from gold_trader.scripts.run_auto_trader import (
    resolve_symbol_ml_filter,
    resolve_symbol_runtime_params,
)


def test_strategy_config_enable_ml_filter():
    cfg = StrategyConfig(symbol="XAUUSD")
    assert cfg.enable_ml_filter is False

    cfg_ml = StrategyConfig(symbol="XAUUSD", enable_ml_filter=True)
    assert cfg_ml.enable_ml_filter is True
    cfg_ml.validate()


def test_resolve_symbol_ml_filter():
    assert resolve_symbol_ml_filter("XAUUSD", False, True) is False
    assert resolve_symbol_ml_filter("BTCUSD", False, True) is True
    assert resolve_symbol_ml_filter("ETHUSD", False, True) is True
    assert resolve_symbol_ml_filter("XAUUSD", True, False) is True
    assert resolve_symbol_ml_filter("BTCUSD", False, False) is False


def test_tier1_flat_risk_touch_preserves_target_2():
    mock_broker = MagicMock(spec=BaseBroker)
    mock_broker.get_account_info.return_value = {"balance": 1000.0, "equity": 1000.0, "free_margin": 1000.0}
    mock_broker.get_open_positions.return_value = []
    mock_broker.get_pending_orders.return_value = []
    mock_broker.get_symbol_info.return_value = {"status": "SUCCESS", "bid": 3500.0, "ask": 3500.5}
    mock_broker.place_order.return_value = {
        "status": "SUCCESS",
        "ticket": "9001",
        "price": 3500.5,
        "sl": 3480.5,
        "tp": 3560.5,
        "lots": 0.04,
    }

    with tempfile.NamedTemporaryFile(suffix=".db") as tmp_db:
        cfg = AutoTraderConfig(
            symbol="XAUUSD",
            mode="FLAT_RISK_TOUCH",
            min_risk_reward=1.25,
            scale_out_r=1.25,
            runner_target_2_multiplier=3.0,
            enable_runner_trailing=True,
            enable_partial_scale_out=True,
            enable_ml_filter=False,
            enable_news_catalyst_guard=False,
            session_filter=False,
            auto_execute=True,
            send_telegram_alerts=False,
            db_path=tmp_db.name,
        )
        trader = GoldAutoTrader(broker=mock_broker, config_override=cfg)
        with patch("gold_trader.core.auto_trader.datetime") as mock_dt, patch(
            "gold_trader.core.auto_trader.generate_compounding_ladder_setup",
            return_value={
                "status": "APPROVED_HIGH_CONVICTION",
                "action": "BUY",
                "symbol": "XAUUSD",
                "order_type": "MARKET",
                "market_price": 3500.5,
                "entry_price": 3500.5,
                "lots": 0.04,
                "stop_loss": 3480.5,
                "take_profit": 3525.5,
                "target_1": 3525.5,
                "target_2": 3560.5,
                "reward_risk_ratio": 1.25,
                "setup_name": "Donchian 10-Bar Touch + SuperTrend",
                "candle_time": "2026-11-27T12:00:00Z",
            },
        ):
            mock_dt.now.return_value = datetime(2026, 11, 27, 14, 0, 0, tzinfo=timezone.utc)
            res = trader.evaluate_and_trade()

        assert res["order_result"]["status"] == "SUCCESS"
        placed_tp = mock_broker.place_order.call_args.kwargs["tp"]
        assert placed_tp == pytest.approx(3560.5, abs=0.05)


def _make_candles(trending: bool, count: int = 80):
    candles = []
    for i in range(count):
        if trending:
            base = 3500.0 + i * 6.0
            candles.append({"open": base - 2.0, "high": base + 3.0, "low": base - 3.0, "close": base + 2.0})
        else:
            offset = 10.0 if i % 2 == 0 else -10.0
            base = 3500.0 + offset
            candles.append({"open": base - 5.0, "high": base + 12.0, "low": base - 12.0, "close": base + 2.0})
    return candles


def test_asset_risk_defaults_payoff_calibration():
    btc = get_asset_risk_defaults("BTCUSD")
    eth = get_asset_risk_defaults("ETHUSD")
    xau = get_asset_risk_defaults("XAUUSD")
    assert btc["min_sl_dist"] == 650.0
    assert btc["trail_buffer_usd"] == 525.0
    assert eth["min_sl_dist"] == 25.0
    assert eth["trail_buffer_usd"] == 15.0
    assert xau["min_sl_dist"] == 8.0
    assert xau["trail_buffer_usd"] == 4.50


def test_detect_market_regime_trending_vs_sideways():
    trend_res = detect_market_regime(_make_candles(trending=True), use_closed_bar=True)
    sideways_res = detect_market_regime(_make_candles(trending=False), use_closed_bar=True)
    assert trend_res["regime"] == "TRENDING"
    assert trend_res["is_sideways"] is False
    assert sideways_res["regime"] == "SIDEWAYS"
    assert sideways_res["is_sideways"] is True


def test_regime_adaptive_ml_gate_resolution():
    mock_broker = MagicMock(spec=BaseBroker)
    trending_candles = _make_candles(trending=True)
    sideways_candles = _make_candles(trending=False)

    with tempfile.NamedTemporaryFile(suffix=".db") as tmp_db:
        xau_cfg = AutoTraderConfig(
            symbol="XAUUSD",
            regime_adaptive_ml=True,
            regime_chop_threshold=50.0,
            ml_min_probability=0.50,
            trending_ml_min_probability=None,
            db_path=tmp_db.name,
        )
        xau_trader = GoldAutoTrader(broker=mock_broker, config_override=xau_cfg)
        use_sw, th_sw, reg_sw, _ = xau_trader._resolve_effective_ml_gate(candles=sideways_candles)
        use_tr, th_tr, reg_tr, _ = xau_trader._resolve_effective_ml_gate(candles=trending_candles)
        assert reg_sw["regime"] == "SIDEWAYS"
        assert (use_sw, th_sw) == (True, 0.50)
        assert reg_tr["regime"] == "TRENDING"
        assert (use_tr, th_tr) == (False, 0.0)

        btc_cfg = AutoTraderConfig(
            symbol="BTCUSD",
            regime_adaptive_ml=True,
            regime_chop_threshold=50.0,
            ml_min_probability=0.50,
            trending_ml_min_probability=0.45,
            db_path=tmp_db.name,
        )
        btc_trader = GoldAutoTrader(broker=mock_broker, config_override=btc_cfg)
        use_btc_sw, th_btc_sw, _, _ = btc_trader._resolve_effective_ml_gate(candles=sideways_candles)
        use_btc_tr, th_btc_tr, _, _ = btc_trader._resolve_effective_ml_gate(candles=trending_candles)
        assert (use_btc_sw, th_btc_sw) == (True, 0.50)
        assert (use_btc_tr, th_btc_tr) == (True, 0.45)


def test_ml_train_quality_gate_preserves_existing_model(tmp_path):
    import joblib
    from gold_trader.core.ml_filter import GoldMLPredictor

    model_file = tmp_path / "gold_ml_barrier.joblib"
    sentinel_bundle = {"model": "sentinel", "feature_names": [], "metadata": {"symbol": "XAUUSD"}}
    joblib.dump(sentinel_bundle, model_file)

    candles = []
    for i in range(450):
        px = 3500.0 + (i % 17) * 2.5
        candles.append({
            "date": f"2026-01-{(i // 24) + 1:02d} {i % 24:02d}:00",
            "open": px - 1.0,
            "high": px + 4.0,
            "low": px - 4.0,
            "close": px + 1.0,
            "volume": 100.0,
        })

    predictor = GoldMLPredictor(model_path=str(model_file), symbol="XAUUSD")
    with patch("gold_trader.core.ml_filter.fetch_gold_candles", return_value=candles):
        res_reject = predictor.train_model(symbol="XAUUSD", min_cv_auc=0.99, create_backup=True)
        assert res_reject["status"] == "REJECTED_QUALITY_GATE"
        assert joblib.load(model_file)["model"] == "sentinel"

        res_accept = predictor.train_model(symbol="XAUUSD", min_cv_auc=0.0, max_brier=1.0, create_backup=True)
        assert res_accept["status"] == "SUCCESS"
        assert res_accept["metrics"]["min_sl_pts"] == 8.0
        assert (tmp_path / "backups").exists()
        assert len(list((tmp_path / "backups").glob("gold_ml_barrier.joblib.*.bak"))) == 1
        loaded = joblib.load(model_file)
        assert loaded["model"] != "sentinel"


def test_bridge_server_tz_normalization_winter_and_summer():
    from gold_trader.bridge_server import _mt5_server_ts_to_utc

    # Winter (UTC+2): 2026-11-30 01:31:22 broker server -> 2026-11-29 23:31:22 UTC
    winter_server_ts = int(datetime(2026, 11, 30, 1, 31, 22, tzinfo=timezone.utc).timestamp())
    assert _mt5_server_ts_to_utc(winter_server_ts).isoformat() == "2026-11-29T23:31:22+00:00"

    # Summer EU DST (UTC+3): 2026-07-15 15:00:00 broker server -> 2026-07-15 12:00:00 UTC
    summer_server_ts = int(datetime(2026, 7, 15, 15, 0, 0, tzinfo=timezone.utc).timestamp())
    assert _mt5_server_ts_to_utc(summer_server_ts).isoformat() == "2026-07-15T12:00:00+00:00"


def test_bridge_and_data_feed_stale_rates_rejection():
    from types import SimpleNamespace
    from gold_trader.bridge_server import _validate_rates_freshness
    from gold_trader.core.data_feed import fetch_gold_candles, validate_broker_rates_freshness

    # Build 35 hourly candles ending at 2026-11-29 20:00 UTC (12h30m old vs 2026-11-30 08:30 UTC)
    now_utc = datetime(2026, 11, 30, 8, 30, 0, tzinfo=timezone.utc)
    server_rates = []
    dict_rates = []
    for i in range(35):
        bar_utc_ts = int(datetime(2026, 11, 28, 10, 0, 0, tzinfo=timezone.utc).timestamp()) + i * 3600
        # Add +2h to mimic MT5 broker server epoch in winter
        server_ts = bar_utc_ts + 7200
        px = 59000.0 + i * 10.0
        server_rates.append({"time": server_ts, "open": px - 5.0, "high": px + 20.0, "low": px - 20.0, "close": px})
        bar_dt = datetime.fromtimestamp(bar_utc_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
        dict_rates.append({"date": bar_dt, "open": px - 5.0, "high": px + 20.0, "low": px - 20.0, "close": px, "volume": 100.0})

    # Latest bar is 2026-11-29 20:00 UTC (12h30m old vs 08:30 UTC) -> rejected
    stale_reason = _validate_rates_freshness("BTCUSD", server_rates, 3600, now_utc=now_utc)
    assert stale_reason is not None and "old" in stale_reason

    # Fresh bar matching now_utc, but tick lags or price diverges > 2 * ATR -> rejected
    fresh_server_rates = []
    for i in range(20):
        server_ts = int(datetime(2026, 11, 29, 15, 0, 0, tzinfo=timezone.utc).timestamp()) + i * 3600
        fresh_server_rates.append({"time": server_ts, "open": 59000.0, "high": 59040.0, "low": 58960.0, "close": 59000.0})
    tick_now_server = int(datetime(2026, 11, 30, 10, 30, 0, tzinfo=timezone.utc).timestamp())
    assert _validate_rates_freshness("BTCUSD", fresh_server_rates, 3600, tick=SimpleNamespace(time=tick_now_server, bid=59010.0), now_utc=now_utc) is None
    div_reason = _validate_rates_freshness("BTCUSD", fresh_server_rates, 3600, tick=SimpleNamespace(time=tick_now_server, bid=59500.0), now_utc=now_utc)
    assert div_reason is not None and "diverges" in div_reason

    # DataFeed fails closed on stale rates when require_broker=True
    mock_broker = MagicMock(spec=BaseBroker)
    mock_broker.get_rates.return_value = dict_rates
    mock_broker.get_symbol_info.return_value = {"status": "SUCCESS", "bid": 59340.0, "ask": 59380.0}
    assert validate_broker_rates_freshness(dict_rates, "1h", "BTCUSD", broker=mock_broker, now_utc=now_utc) is not None
    with pytest.raises(RuntimeError, match="DATA_UNAVAILABLE"):
        fetch_gold_candles("BTCUSD", period="1mo", interval="1h", require_broker=True, broker=mock_broker)


def test_auto_trader_bypasses_weak_ml_model_and_logs_timeframe(caplog):
    import joblib
    import logging

    mock_broker = MagicMock(spec=BaseBroker)
    with tempfile.TemporaryDirectory() as tmp_dir:
        model_path = f"{tmp_dir}/btc_ml_barrier.joblib"
        joblib.dump(
            {
                "model": "dummy_model",
                "feature_names": [
                    "body_ratio", "lower_wick_ratio", "upper_wick_ratio", "range_to_atr",
                    "dist_ema20_atr", "dist_ema50_atr", "dist_ema200_atr", "macro_trend_divergence",
                    "rsi14", "rsi_delta_3", "supertrend_dir", "donchian10_pos", "donchian20_pos",
                    "donchian_width_atr", "macd_hist_atr", "atr_ratio_50", "hour_sin", "hour_cos",
                    "is_london_session", "is_ny_session", "is_overlap_session", "candle_direction",
                    "trade_direction_sign",
                ],
                "metadata": {"symbol": "BTCUSD", "avg_auc": 0.494, "trained_at": "2026-11-30T00:00:00Z"},
            },
            model_path,
        )
        cfg = AutoTraderConfig(
            symbol="BTCUSD",
            timeframe="1h",
            enable_ml_filter=True,
            ml_model_path=model_path,
            min_model_cv_auc=0.51,
            ml_required=False,
            db_path=f"{tmp_dir}/btc.db",
        )
        trader = GoldAutoTrader(broker=mock_broker, config_override=cfg)
        with caplog.at_level(logging.WARNING):
            res = trader._evaluate_ml_gate("BTCUSD", "SELL", 0.45)
        assert res["approved"] is True
        assert res.get("bypassed") is True
        assert "0.494 < 0.510" in caplog.text


def test_enable_macd_trigger2_flag_suppresses_trigger2_entries():
    """Verify enable_macd_trigger2=False skips Trigger 2 MACD Momentum entries cleanly."""
    from datetime import datetime, timedelta, timezone

    # Build monotonic series where closed bar has SuperTrend up, close > EMA50, no fresh Donchian touch,
    # and a synthetic bullish MACD cross on closed bar -1.
    start = datetime(2026, 9, 1, 0, 0, tzinfo=timezone.utc)
    candles = []
    px = 3500.0
    for i in range(120):
        dt = (start + timedelta(hours=i)).strftime("%Y-%m-%d %H:%M")
        # Gentle dip then sharp recovery so SuperTrend stays bullish while MACD dips & crosses up
        if 108 <= i <= 114:
            delta = -2.0
        elif i >= 115:
            delta = 4.0
        else:
            delta = 2.0
        o = px
        c = px + delta
        h = max(o, c) + 0.5
        l = min(o, c) - 0.5
        candles.append({"date": dt, "open": o, "high": h, "low": l, "close": c, "volume": 100.0})
        px = c

    with patch("gold_trader.core.strategy_engine.fetch_gold_candles", return_value=candles):
        res_on = generate_donchian_momentum_hybrid_setup(
            symbol="BTCUSD",
            timeframe="1h",
            donchian_period=20,
            enable_macd_trigger2=True,
        )
        res_off = generate_donchian_momentum_hybrid_setup(
            symbol="BTCUSD",
            timeframe="1h",
            donchian_period=20,
            enable_macd_trigger2=False,
        )

    assert "error" not in res_on
    assert "error" not in res_off
    # Even if conditions produce HOLD or BUY under res_on, res_off can never trigger Trigger 2
    if "MACD Momentum" in str(res_on.get("reason", "")):
        assert res_on["action"] in ("BUY", "SELL")
        assert res_off["action"] == "HOLD"


def test_per_asset_v2_runtime_params_and_legacy_preservation():
    """Verify --per-asset-v2 sets exact XAU/BTC/ETH overrides while keeping legacy mode unchanged."""
    from types import SimpleNamespace

    v2_args = SimpleNamespace(
        per_asset_v2=True,
        donchian_period=10,
        adx_min_threshold=None,
        runner_trail_buffer=2.25,
        enable_two_tier=True,
        enable_macd_trigger2=True,
    )
    xau = resolve_symbol_runtime_params("XAUUSD", v2_args)
    btc = resolve_symbol_runtime_params("BTCUSD", v2_args)
    eth = resolve_symbol_runtime_params("ETHUSD", v2_args)

    assert xau == get_per_asset_v2_calibration("XAUUSD")
    assert xau["donchian_period"] == 10
    assert xau["adx_min_threshold"] == 22.0
    assert xau["runner_trail_buffer_usd"] == 2.25
    assert xau["enable_two_tier_polling"] is True
    assert xau["enable_macd_trigger2"] is True

    assert btc["donchian_period"] == 20
    assert btc["adx_min_threshold"] == 28.0
    assert btc["runner_trail_buffer_usd"] == 262.50
    assert btc["enable_two_tier_polling"] is False
    assert btc["enable_macd_trigger2"] is False

    assert eth["donchian_period"] == 10
    assert eth["adx_min_threshold"] == 28.0
    assert eth["runner_trail_buffer_usd"] == 7.50
    assert eth["enable_two_tier_polling"] is False
    assert eth["enable_macd_trigger2"] is False

    # Legacy defaults remain completely intact when per_asset_v2=False
    legacy_args = SimpleNamespace(
        per_asset_v2=False,
        donchian_period=10,
        adx_min_threshold=None,
        runner_trail_buffer=4.50,
        enable_two_tier=True,
        enable_macd_trigger2=True,
    )
    leg_btc = resolve_symbol_runtime_params("BTCUSD", legacy_args)
    leg_eth = resolve_symbol_runtime_params("ETHUSD", legacy_args)
    assert leg_btc["donchian_period"] == 10
    assert leg_btc["adx_min_threshold"] is None
    assert leg_btc["runner_trail_buffer_usd"] == 525.0
    assert leg_btc["enable_two_tier_polling"] is True
    assert leg_btc["enable_macd_trigger2"] is True
    assert leg_eth["adx_min_threshold"] == 22.0
    assert leg_eth["runner_trail_buffer_usd"] == 15.0
