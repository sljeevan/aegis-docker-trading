from datetime import datetime, timezone
import tempfile
from unittest.mock import MagicMock, patch
import pytest

from gold_trader.brokers.base import BaseBroker
from gold_trader.core.auto_trader import AutoTraderConfig, GoldAutoTrader
from gold_trader.core.indicators import detect_market_regime
from gold_trader.core.strategy_engine import StrategyConfig, get_asset_risk_defaults
from gold_trader.scripts.run_auto_trader import resolve_symbol_ml_filter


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
