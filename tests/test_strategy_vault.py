"""
Tests for Aegis Strategy Vault, live XM cloning, named variant storage,
VPS export/import portability, gated live promotion, and Backtester API server.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from gold_trader.backtest.profile_loader import load_profile
from gold_trader.backtest.strategy_vault import StrategyVault


SAMPLE_XM_ENV = """# Live XM Node
ACCOUNT_PREFIX=XM_YIELDA
XM_YIELDA_LOGIN=99999999
XM_YIELDA_PASSWORD=SuperSecretPassword!
XM_YIELDA_SERVER="XMGlobal-MT5 10"
MT5_TERMINAL_PATH=/app/data/terminal/terminal64.exe
BRIDGE_PORT=8888
NOVNC_PORT=8081
SYMBOLS=XAUUSD,BTCUSD,ETHUSD
SYMBOL=XAUUSD
STRATEGY_MODE=FLAT_RISK_TOUCH
TIMEFRAME=1h
RISK_MODE=FLAT_USD
FIXED_RISK_USD=75.44
MIN_RR=1.25
SCALE_OUT_R=1.25
PARTIAL_SCALE_OUT_PCT=0.25
RUNNER_TRAIL_BUFFER=2.25
RUNNER_TARGET_2_MULTIPLIER=4.00
PER_ASSET_V2=true
MAX_POSITIONS=2
MAX_UNHEDGED_POSITIONS=1
ALLOW_RUNNER_COMPOUNDING=true
ONE_TRADE_PER_BAR=true
REQUIRE_SLOPE_ALIGNMENT=true
ENABLE_ML_FILTER=false
CRYPTO_ENABLE_ML_FILTER=false
REGIME_ADAPTIVE_ML=true
REGIME_CHOP_THRESHOLD=50.0
ML_MIN_PROB=0.45
CRYPTO_TRENDING_ML_MIN_PROB=0.42
ENABLE_NEWS_GUARD=true
NEWS_GUARD_BUFFER_MINUTES=15
ENABLE_SESSION_FILTER=true
MAX_DAILY_TRADES=6
MAX_DAILY_LOSS_USD=150.0
LOSS_COOLDOWN_MINUTES=60
ORDER_TAG=XMYieldADemo
"""


def _fake_result(pf: float = 1.65, net_profit: float = 4200.0, total_trades: int = 120):
    return SimpleNamespace(
        total_trades=total_trades,
        win_rate_pct=52.5,
        profit_factor=pf,
        net_r=55.0,
        net_profit_usd=net_profit,
        max_drawdown_pct=6.8,
        sharpe_ratio=2.45,
    )


def test_bootstrap_strips_secrets_and_clones_live_config(tmp_path):
    live_env = tmp_path / "xm_live.env"
    live_env.write_text(SAMPLE_XM_ENV, encoding="utf-8")
    vault = StrategyVault(tmp_path / "vault")

    baseline = vault.bootstrap_from_live(live_env_path=live_env)
    assert baseline.name == "xm_live_baseline"
    assert baseline.status == "LIVE_ACTIVE"
    assert baseline.profile_config["starting_balance"] == 3000.0
    assert baseline.profile_config["fixed_risk_usd"] == 75.44
    assert baseline.profile_config["scale_out_pct"] == 0.25
    assert baseline.profile_config["per_asset_v2"] is True
    assert baseline.profile_config["strategy_mode"] == "FLAT_RISK_TOUCH"
    assert baseline.profile_config["timeframe"] == "1h"

    # Credentials must NEVER be stored in sanitized_env or generated .env snapshot
    env_snapshot = (vault.strategies_dir / "xm_live_baseline.env").read_text(encoding="utf-8")
    for secret_word in ("99999999", "SuperSecretPassword!", "XMGlobal-MT5", "LOGIN", "PASSWORD"):
        assert secret_word not in env_snapshot
        assert all(secret_word not in v for v in baseline.sanitized_env.values())


def test_clone_update_delete_and_live_protection(tmp_path):
    live_env = tmp_path / "xm_live.env"
    live_env.write_text(SAMPLE_XM_ENV, encoding="utf-8")
    vault = StrategyVault(tmp_path / "vault")
    vault.bootstrap_from_live(live_env_path=live_env)

    # LIVE_ACTIVE cannot be edited or deleted directly
    with pytest.raises(PermissionError):
        vault.update_strategy("xm_live_baseline", param_overrides={"fixed_risk_usd": 100.0})
    with pytest.raises(PermissionError):
        vault.delete_strategy("xm_live_baseline")

    # Clone into named variant with per-asset override
    v3 = vault.clone_strategy(
        source_name="xm_live_baseline",
        new_name="xm_v3_btc_adx30",
        description="Raise BTC ADX threshold to 30 and daily loss cap to $225",
        param_overrides={"max_daily_loss_usd": "225.0"},
        per_asset_updates={"BTCUSD": {"adx_min": 30.0}},
    )
    assert v3.status == "CANDIDATE"
    assert v3.parent_strategy == "xm_live_baseline"
    assert v3.profile_config["max_daily_loss_usd"] == 225.0
    assert v3.profile_config["per_asset_overrides"]["BTCUSD"]["adx_min"] == 30.0

    # Verify to_account_profile preserves multi-asset symbols & per_asset_overrides (default_factory fields)
    loaded_profile = vault.to_account_profile("xm_v3_btc_adx30")
    assert loaded_profile.symbols == ["XAUUSD", "BTCUSD", "ETHUSD"]
    assert loaded_profile.per_asset_overrides["BTCUSD"]["adx_min"] == 30.0

    # Record passing backtest + validation (matching serialize_validation structure)
    validation_ok = {
        "walk_forward": {"profitable_folds": 2, "total_folds": 2},
        "stress_test": {"all_scenarios_profitable": True},
        "monte_carlo": {"ruin_probability_pct": 0.0},
    }
    updated = vault.record_backtest_run("xm_v3_btc_adx30", period="1y", result=_fake_result(), validation=validation_ok)
    assert updated.status == "PASSED"
    assert updated.latest_run()["stress_passed"] is True

    # Modifying parameters on a PASSED candidate resets it back to CANDIDATE
    edited = vault.update_strategy("xm_v3_btc_adx30", param_overrides={"fixed_risk_usd": 80.0})
    assert edited.status == "CANDIDATE"
    assert edited.profile_config["fixed_risk_usd"] == 80.0

    vault.delete_strategy("xm_v3_btc_adx30")
    assert not vault.exists("xm_v3_btc_adx30")


def test_promote_gated_and_preserves_credentials_roundtrip(tmp_path):
    live_env = tmp_path / "xm_live.env"
    live_env.write_text(SAMPLE_XM_ENV, encoding="utf-8")
    vault = StrategyVault(tmp_path / "vault")
    vault.bootstrap_from_live(live_env_path=live_env)

    vault.clone_strategy(
        source_name="xm_live_baseline",
        new_name="xm_v3_winner",
        param_overrides={"max_daily_loss_usd": 225.0},
        per_asset_updates={"BTCUSD": {"adx_min": 30.0}},
    )

    # Unvalidated candidate cannot be promoted without force=True
    with pytest.raises(RuntimeError):
        vault.promote_to_live("xm_v3_winner", live_env_path=live_env, apply=True)

    vault.record_backtest_run(
        "xm_v3_winner",
        period="1y",
        result=_fake_result(),
        validation={
            "walk_forward": {"profitable_folds": 2, "total_folds": 2},
            "stress_tests": {"all_survived_profitable": True},
            "monte_carlo": {"ruin_probability_pct": 0.0},
        },
    )

    preview = vault.promote_to_live("xm_v3_winner", live_env_path=live_env, apply=False)
    assert preview["applied"] is False
    assert "MAX_DAILY_LOSS_USD" in preview["changes"]
    assert "PER_ASSET_OVERRIDES_JSON" in preview["changes"]

    applied = vault.promote_to_live("xm_v3_winner", live_env_path=live_env, apply=True)
    assert applied["applied"] is True
    assert applied["backup_path"] is not None

    # Live credentials preserved + new strategy promoted + round-trips cleanly via load_profile
    new_env_text = live_env.read_text(encoding="utf-8")
    assert "XM_YIELDA_LOGIN=99999999" in new_env_text
    assert "XM_YIELDA_PASSWORD=SuperSecretPassword!" in new_env_text
    assert "MAX_DAILY_LOSS_USD=225" in new_env_text

    reloaded = load_profile(str(live_env))
    assert reloaded.max_daily_loss_usd == 225.0
    assert reloaded.per_asset_overrides["BTCUSD"]["adx_min"] == 30.0
    assert vault.load("xm_v3_winner").status == "LIVE_ACTIVE"
    assert vault.load("xm_live_baseline").status == "ARCHIVED"


def test_vault_export_import_for_vps_migration(tmp_path):
    live_env = tmp_path / "xm_live.env"
    live_env.write_text(SAMPLE_XM_ENV, encoding="utf-8")

    src_vault = StrategyVault(tmp_path / "vps1_vault")
    src_vault.bootstrap_from_live(live_env_path=live_env)
    src_vault.clone_strategy("xm_live_baseline", "v3_low_dd", param_overrides={"fixed_risk_usd": 50.0})

    bundle_path = tmp_path / "vault_bundle.json"
    bundle = src_vault.export_bundle(bundle_path)
    assert bundle["format"] == "aegis-strategy-vault-v1"
    assert len(bundle["strategies"]) == 2
    assert "SuperSecretPassword!" not in bundle_path.read_text(encoding="utf-8")

    dst_vault = StrategyVault(tmp_path / "vps2_vault")
    res = dst_vault.import_bundle(bundle_path)
    assert set(res["imported"]) == {"xm_live_baseline", "v3_low_dd"}
    assert dst_vault.load("v3_low_dd").profile_config["fixed_risk_usd"] == 50.0


def test_backtester_fastapi_endpoints(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    from gold_trader.backtest import server as backtest_server

    live_env = tmp_path / "xm_live.env"
    live_env.write_text(SAMPLE_XM_ENV, encoding="utf-8")
    vault_dir = tmp_path / "api_vault"
    monkeypatch.setenv("AEGIS_BACKTESTER_VAULT_DIR", str(vault_dir))
    monkeypatch.setenv("AEGIS_LIVE_XM_ENV_PATH", str(live_env))

    with TestClient(backtest_server.app) as client:
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["live_baseline_present"] is True

        c = client.post(
            "/strategies/clone",
            json={
                "source_name": "xm_live_baseline",
                "new_name": "api_variant_1",
                "param_overrides": {"fixed_risk_usd": 60.0},
            },
        )
        assert c.status_code == 200
        assert c.json()["strategy"]["name"] == "api_variant_1"

        cmp_res = client.get("/strategies/compare")
        assert cmp_res.status_code == 200
        assert cmp_res.json()["count"] == 2

        upd = client.patch("/strategies/api_variant_1", json={"notes": "Updated via API"})
        assert upd.status_code == 200
        assert upd.json()["strategy"]["notes"] == "Updated via API"

        exp = client.get("/vault/export")
        assert exp.status_code == 200
        assert len(exp.json()["strategies"]) == 2

        prev = client.get("/strategies/xm_live_baseline/promote-preview")
        assert prev.status_code == 200
        assert prev.json()["preview"]["strategy"] == "xm_live_baseline"
