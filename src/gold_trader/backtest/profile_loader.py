"""
Aegis Alpha — Account Profile Loader
Parses account profiles from docker/configs/*.env or preset definitions,
and merges tuning overrides cleanly in memory without modifying source files.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class AccountProfile:
    name: str
    account_prefix: str
    symbols: List[str] = field(default_factory=lambda: ["XAUUSD"])
    strategy_mode: str = "FLAT_RISK_TOUCH"
    timeframe: str = "1h"
    starting_balance: float = 1000.0
    risk_mode: str = "FLAT_USD"  # 'FLAT_USD' or 'PERCENT'
    fixed_risk_usd: float = 75.44
    risk_pct: float = 0.40  # In percent, e.g. 0.40 means 0.40% ($400 on $100k)
    min_rr: float = 1.25
    scale_out_r: float = 1.25
    scale_out_pct: float = 0.50
    runner_trail_buffer: float = 4.50
    runner_trail_buffer_r: Optional[float] = None
    runner_trail_buffer_mult: float = 1.0
    runner_target_2_multiplier: float = 3.00
    donchian_period: int = 10
    sl_atr_mult: Optional[float] = None
    adx_min: Optional[float] = None
    max_positions: int = 2
    max_unhedged_positions: int = 1
    allow_runner_compounding: bool = True
    require_slope_alignment: bool = True
    enable_ml_filter: bool = False
    crypto_enable_ml_filter: bool = False
    regime_adaptive_ml: bool = False
    regime_chop_threshold: float = 50.0
    regime_adx_threshold: Optional[float] = None
    crypto_trending_ml_min_prob: float = 0.45
    gold_trending_ml_min_prob: Optional[float] = None
    ml_threshold: float = 0.50
    min_model_cv_auc: float = 0.51
    ml_required: bool = False
    ml_failure_policy: str = "FAIL_CLOSED"
    enable_session_filter: bool = True
    session_start_hour_utc: int = 7
    session_end_hour_utc: int = 19
    max_daily_trades: int = 6
    max_daily_loss_usd: Optional[float] = None
    commission_per_lot: float = 0.0

    # Production Parity & Discrepancy Elimination Parameters
    enable_news_guard: bool = True
    news_guard_buffer_minutes: int = 15
    enable_dynamic_spreads: bool = True
    use_subbar_resolution: bool = True
    subbar_timeframe: str = "5m"
    one_trade_per_bar: bool = True
    loss_cooldown_bars: int = 1
    loss_cooldown_minutes: int = 60
    max_holding_bars: Optional[int] = None
    enable_macd_trigger2: bool = True
    allow_tier2_touch: bool = True
    per_asset_v2: bool = False
    per_asset_overrides: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    # Prop Firm Compliance Parameters
    is_prop_firm: bool = False
    max_daily_loss_pct: float = 5.00  # Hard daily breach threshold (e.g. 5.0% for FTMO)
    daily_circuit_breaker_pct: float = 2.50  # Soft breaker halting new entries
    max_total_drawdown_pct: float = 10.00  # Hard total loss limit
    trailing_drawdown: bool = False  # False for FTMO (static), True for The5ers (trailing)
    profit_target_phase1_pct: float = 10.00  # Phase 1 Target
    profit_target_phase2_pct: float = 5.00   # Phase 2 Target
    profit_split_pct: float = 80.00  # Operator profit split (80%)

    # Tracking any tuning overrides passed for this test run
    applied_overrides: Dict[str, Any] = field(default_factory=dict)

    def calculate_trade_risk_usd(self, current_equity: float) -> float:
        """Calculate planned dollar risk based on profile mode and current equity."""
        if self.risk_mode == "PERCENT":
            # If current equity is tracked, risk is based on starting balance or equity
            base = current_equity if current_equity > 0 else self.starting_balance
            return round(base * (self.risk_pct / 100.0), 2)
        return float(self.fixed_risk_usd)


# Preset account archetypes for instant invocation
PROFILE_PRESETS: Dict[str, Dict[str, Any]] = {
    "xm_live": {
        "account_prefix": "XM_LIVE",
        "symbols": ["XAUUSD", "BTCUSD", "ETHUSD"],
        "strategy_mode": "FLAT_RISK_TOUCH",
        "timeframe": "1h",
        "starting_balance": 1000.0,
        "risk_mode": "FLAT_USD",
        "fixed_risk_usd": 75.44,
        "min_rr": 1.25,
        "scale_out_r": 1.25,
        "scale_out_pct": 0.25,
        "runner_trail_buffer": 2.25,
        "runner_target_2_multiplier": 4.00,
        "max_positions": 2,
        "max_unhedged_positions": 1,
        "allow_runner_compounding": True,
        "require_slope_alignment": True,
        "enable_ml_filter": False,
        "crypto_enable_ml_filter": False,
        "regime_adaptive_ml": True,
        "regime_chop_threshold": 50.0,
        "ml_threshold": 0.45,
        "crypto_trending_ml_min_prob": 0.42,
        "min_model_cv_auc": 0.51,
        "ml_required": False,
        "enable_session_filter": True,
        "session_start_hour_utc": 7,
        "session_end_hour_utc": 19,
        "max_daily_trades": 6,
        "max_daily_loss_usd": 150.0,
        "commission_per_lot": 0.0,
        "is_prop_firm": False,
        "max_daily_loss_pct": 25.0,  # $250 soft daily stop
        "daily_circuit_breaker_pct": 15.0,
        "max_total_drawdown_pct": 100.0,
        "trailing_drawdown": False,
        "enable_news_guard": True,
        "news_guard_buffer_minutes": 15,
        "enable_dynamic_spreads": True,
        "use_subbar_resolution": True,
        "subbar_timeframe": "5m",
        "one_trade_per_bar": True,
        "loss_cooldown_bars": 1,
        "loss_cooldown_minutes": 60,
        "max_holding_bars": None,
        "enable_macd_trigger2": True,
        "allow_tier2_touch": True,
        "per_asset_v2": True,
    },
    "ftmo_100k": {
        "account_prefix": "FTMO",
        "symbols": ["XAUUSD", "BTCUSD", "ETHUSD"],
        "starting_balance": 100000.0,
        "risk_mode": "PERCENT",
        "risk_pct": 0.40,  # 0.40% = $400 / trade
        "min_rr": 1.25,
        "scale_out_r": 1.25,
        "runner_trail_buffer": 4.50,
        "runner_target_2_multiplier": 3.00,
        "commission_per_lot": 3.00,  # $3/lot round-turn prop commission
        "is_prop_firm": True,
        "max_daily_loss_pct": 5.00,  # $5,000 max daily loss
        "daily_circuit_breaker_pct": 2.50,  # $2,500 daily circuit breaker
        "max_total_drawdown_pct": 10.00,  # $10,000 max overall drawdown
        "trailing_drawdown": False,  # FTMO is static initial balance
        "profit_target_phase1_pct": 10.00,  # $10,000
        "profit_target_phase2_pct": 5.00,   # $5,000
        "profit_split_pct": 80.00,
    },
    "the5ers_100k": {
        "account_prefix": "THE5ERS",
        "symbols": ["XAUUSD", "BTCUSD", "ETHUSD"],
        "starting_balance": 100000.0,
        "risk_mode": "PERCENT",
        "risk_pct": 0.30,  # 0.30% = $300 / trade
        "min_rr": 1.25,
        "scale_out_r": 1.25,
        "runner_trail_buffer": 4.50,
        "runner_target_2_multiplier": 3.00,
        "commission_per_lot": 0.0,  # Spread-only
        "is_prop_firm": True,
        "max_daily_loss_pct": 3.00,  # $3,000 max daily loss limit
        "daily_circuit_breaker_pct": 2.00,  # $2,000 circuit breaker
        "max_total_drawdown_pct": 6.00,  # 6% max trailing drawdown
        "trailing_drawdown": True,  # The5ers trails high-water mark
        "profit_target_phase1_pct": 10.00,
        "profit_target_phase2_pct": 5.00,
        "profit_split_pct": 80.00,
    },
    "blueguardian_50k": {
        "account_prefix": "BLUEGUARDIAN",
        "symbols": ["XAUUSD", "BTCUSD", "ETHUSD"],
        "starting_balance": 50000.0,
        "risk_mode": "PERCENT",
        "risk_pct": 0.50,  # 0.50% = $250 / trade
        "min_rr": 1.25,
        "scale_out_r": 1.25,
        "runner_trail_buffer": 4.50,
        "runner_target_2_multiplier": 3.00,
        "commission_per_lot": 2.00,
        "is_prop_firm": True,
        "max_daily_loss_pct": 4.00,  # 4% daily loss
        "daily_circuit_breaker_pct": 2.00,
        "max_total_drawdown_pct": 8.00,  # 8% max loss
        "trailing_drawdown": False,
        "profit_target_phase1_pct": 8.00,
        "profit_target_phase2_pct": 4.00,
        "profit_split_pct": 85.00,
    },
    "sandbox_demo": {
        "account_prefix": "XM_DEMO",
        "symbols": ["XAUUSD"],
        "starting_balance": 1000.0,
        "risk_mode": "FLAT_USD",
        "fixed_risk_usd": 75.44,
        "min_rr": 1.25,
        "scale_out_r": 1.25,
        "runner_trail_buffer": 4.50,
        "runner_target_2_multiplier": 3.00,
        "commission_per_lot": 0.0,
        "is_prop_firm": False,
        "max_daily_loss_pct": 25.0,
        "daily_circuit_breaker_pct": 15.0,
        "max_total_drawdown_pct": 100.0,
        "trailing_drawdown": False,
        "enable_news_guard": True,
        "news_guard_buffer_minutes": 15,
        "enable_dynamic_spreads": True,
        "use_subbar_resolution": True,
        "subbar_timeframe": "5m",
        "one_trade_per_bar": True,
        "loss_cooldown_bars": 1,
    },
}


def _parse_env_file(filepath: Path) -> Dict[str, str]:
    """Parse key=value pairs from a .env file."""
    env_vars: Dict[str, str] = {}
    if not filepath.exists():
        return env_vars
    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            env_vars[k] = v
    return env_vars


def load_profile(
    profile_name_or_path: str,
    overrides: Optional[Dict[str, Any]] = None,
) -> AccountProfile:
    """
    Load an account profile by name (e.g. 'ftmo_100k', 'xm_live') or path to .env file,
    merging any runtime tuning overrides without altering the disk file.
    """
    profile_key = profile_name_or_path.lower().strip()
    if profile_key.endswith(".env"):
        profile_key = Path(profile_key).stem.lower()

    # Base attributes from presets if available
    base_data: Dict[str, Any] = PROFILE_PRESETS.get(profile_key, {}).copy()

    # Check for corresponding .env file in configs/ or docker/configs/
    potential_paths = [
        Path(profile_name_or_path),
        Path("configs") / f"{profile_key}.env",
        Path("docker/configs") / f"{profile_key}.env",
        Path("/home/mcpuser/MCP/aegis-docker-trading/configs") / f"{profile_key}.env",
        Path("/home/mcpuser/MCP/gold-trading-system/docker/configs") / f"{profile_key}.env",
    ]
    env_file = None
    for p in potential_paths:
        if p.exists() and p.is_file():
            env_file = p
            break

    if env_file:
        env_vars = _parse_env_file(env_file)
        if "ACCOUNT_PREFIX" in env_vars:
            base_data["account_prefix"] = env_vars["ACCOUNT_PREFIX"]
        if "SYMBOLS" in env_vars:
            base_data["symbols"] = [s.strip().upper() for s in env_vars["SYMBOLS"].split(",") if s.strip()]
        elif "SYMBOL" in env_vars:
            base_data["symbols"] = [env_vars["SYMBOL"].strip().upper()]
        if "STRATEGY_MODE" in env_vars:
            base_data["strategy_mode"] = env_vars["STRATEGY_MODE"].strip()
        if "TIMEFRAME" in env_vars:
            base_data["timeframe"] = env_vars["TIMEFRAME"].strip()
        if "STARTING_BALANCE" in env_vars and env_vars["STARTING_BALANCE"].strip():
            base_data["starting_balance"] = float(env_vars["STARTING_BALANCE"])
        if "RISK_MODE" in env_vars:
            base_data["risk_mode"] = env_vars["RISK_MODE"].upper()
        if "FIXED_RISK_USD" in env_vars:
            base_data["fixed_risk_usd"] = float(env_vars["FIXED_RISK_USD"])
        if "RISK_PCT" in env_vars:
            base_data["risk_pct"] = float(env_vars["RISK_PCT"])
        if "MIN_RR" in env_vars:
            base_data["min_rr"] = float(env_vars["MIN_RR"])
        if "SCALE_OUT_R" in env_vars:
            base_data["scale_out_r"] = float(env_vars["SCALE_OUT_R"])
        if "PARTIAL_SCALE_OUT_PCT" in env_vars:
            base_data["scale_out_pct"] = float(env_vars["PARTIAL_SCALE_OUT_PCT"])
        if "RUNNER_TRAIL_BUFFER" in env_vars:
            base_data["runner_trail_buffer"] = float(env_vars["RUNNER_TRAIL_BUFFER"])
        if "RUNNER_TRAIL_BUFFER_R" in env_vars and env_vars["RUNNER_TRAIL_BUFFER_R"].strip():
            base_data["runner_trail_buffer_r"] = float(env_vars["RUNNER_TRAIL_BUFFER_R"])
        if "RUNNER_TARGET_2_MULTIPLIER" in env_vars:
            base_data["runner_target_2_multiplier"] = float(env_vars["RUNNER_TARGET_2_MULTIPLIER"])
        if "DONCHIAN_PERIOD" in env_vars:
            base_data["donchian_period"] = int(env_vars["DONCHIAN_PERIOD"])
        if "ADX_MIN_THRESHOLD" in env_vars and env_vars["ADX_MIN_THRESHOLD"].strip():
            base_data["adx_min"] = float(env_vars["ADX_MIN_THRESHOLD"])
        if "MAX_POSITIONS" in env_vars:
            base_data["max_positions"] = int(env_vars["MAX_POSITIONS"])
        if "MAX_UNHEDGED_POSITIONS" in env_vars:
            base_data["max_unhedged_positions"] = int(env_vars["MAX_UNHEDGED_POSITIONS"])
        if "ALLOW_RUNNER_COMPOUNDING" in env_vars:
            base_data["allow_runner_compounding"] = env_vars["ALLOW_RUNNER_COMPOUNDING"].lower() == "true"
        if "REQUIRE_SLOPE_ALIGNMENT" in env_vars:
            base_data["require_slope_alignment"] = env_vars["REQUIRE_SLOPE_ALIGNMENT"].lower() == "true"
        if "ENABLE_ML_FILTER" in env_vars:
            base_data["enable_ml_filter"] = env_vars["ENABLE_ML_FILTER"].lower() == "true"
        if "CRYPTO_ENABLE_ML_FILTER" in env_vars:
            base_data["crypto_enable_ml_filter"] = env_vars["CRYPTO_ENABLE_ML_FILTER"].lower() == "true"
        if "REGIME_ADAPTIVE_ML" in env_vars:
            base_data["regime_adaptive_ml"] = env_vars["REGIME_ADAPTIVE_ML"].lower() == "true"
        if "REGIME_CHOP_THRESHOLD" in env_vars:
            base_data["regime_chop_threshold"] = float(env_vars["REGIME_CHOP_THRESHOLD"])
        if "REGIME_ADX_THRESHOLD" in env_vars and env_vars["REGIME_ADX_THRESHOLD"].strip():
            base_data["regime_adx_threshold"] = float(env_vars["REGIME_ADX_THRESHOLD"])
        if "ML_MIN_PROB" in env_vars:
            base_data["ml_threshold"] = float(env_vars["ML_MIN_PROB"])
        if "MIN_MODEL_CV_AUC" in env_vars:
            base_data["min_model_cv_auc"] = float(env_vars["MIN_MODEL_CV_AUC"])
        if "ML_REQUIRED" in env_vars:
            base_data["ml_required"] = env_vars["ML_REQUIRED"].lower() == "true"
        if "ML_FAILURE_POLICY" in env_vars:
            base_data["ml_failure_policy"] = env_vars["ML_FAILURE_POLICY"].upper()
        if "CRYPTO_TRENDING_ML_MIN_PROB" in env_vars:
            base_data["crypto_trending_ml_min_prob"] = float(env_vars["CRYPTO_TRENDING_ML_MIN_PROB"])
        if "GOLD_TRENDING_ML_MIN_PROB" in env_vars and env_vars["GOLD_TRENDING_ML_MIN_PROB"].strip():
            base_data["gold_trending_ml_min_prob"] = float(env_vars["GOLD_TRENDING_ML_MIN_PROB"])
        if "ENABLE_SESSION_FILTER" in env_vars:
            base_data["enable_session_filter"] = env_vars["ENABLE_SESSION_FILTER"].lower() == "true"
        if "SESSION_START_HOUR_UTC" in env_vars:
            base_data["session_start_hour_utc"] = int(env_vars["SESSION_START_HOUR_UTC"])
        if "SESSION_END_HOUR_UTC" in env_vars:
            base_data["session_end_hour_utc"] = int(env_vars["SESSION_END_HOUR_UTC"])
        if "MAX_DAILY_TRADES" in env_vars:
            base_data["max_daily_trades"] = int(env_vars["MAX_DAILY_TRADES"])
        if "MAX_DAILY_LOSS_USD" in env_vars and env_vars["MAX_DAILY_LOSS_USD"].strip():
            base_data["max_daily_loss_usd"] = float(env_vars["MAX_DAILY_LOSS_USD"])
        if "PER_ASSET_V2" in env_vars:
            base_data["per_asset_v2"] = env_vars["PER_ASSET_V2"].lower() == "true"
        if "PER_ASSET_OVERRIDES_JSON" in env_vars and env_vars["PER_ASSET_OVERRIDES_JSON"].strip():
            try:
                parsed = json.loads(env_vars["PER_ASSET_OVERRIDES_JSON"])
                if isinstance(parsed, dict):
                    base_data["per_asset_overrides"] = parsed
            except Exception:
                pass
        if "ENABLE_NEWS_GUARD" in env_vars:
            base_data["enable_news_guard"] = env_vars["ENABLE_NEWS_GUARD"].lower() == "true"
        if "NEWS_GUARD_BUFFER_MINUTES" in env_vars:
            base_data["news_guard_buffer_minutes"] = int(env_vars["NEWS_GUARD_BUFFER_MINUTES"])
        if "ENABLE_DYNAMIC_SPREADS" in env_vars:
            base_data["enable_dynamic_spreads"] = env_vars["ENABLE_DYNAMIC_SPREADS"].lower() == "true"
        if "USE_SUBBAR_RESOLUTION" in env_vars:
            base_data["use_subbar_resolution"] = env_vars["USE_SUBBAR_RESOLUTION"].lower() == "true"
        if "SUBBAR_TIMEFRAME" in env_vars:
            base_data["subbar_timeframe"] = env_vars["SUBBAR_TIMEFRAME"].strip().lower()
        if "ONE_TRADE_PER_BAR" in env_vars:
            base_data["one_trade_per_bar"] = env_vars["ONE_TRADE_PER_BAR"].lower() == "true"
        if "LOSS_COOLDOWN_MINUTES" in env_vars:
            mins = int(env_vars["LOSS_COOLDOWN_MINUTES"])
            base_data["loss_cooldown_minutes"] = mins
            base_data["loss_cooldown_bars"] = max(1, int(mins / 60)) if mins > 0 else 0
        elif "LOSS_COOLDOWN_BARS" in env_vars:
            bars = int(env_vars["LOSS_COOLDOWN_BARS"])
            base_data["loss_cooldown_bars"] = bars
            base_data["loss_cooldown_minutes"] = bars * 60
        if "ENABLE_MACD_TRIGGER2" in env_vars:
            base_data["enable_macd_trigger2"] = env_vars["ENABLE_MACD_TRIGGER2"].lower() == "true"
        if "ENABLE_TWO_TIER" in env_vars:
            base_data["allow_tier2_touch"] = env_vars["ENABLE_TWO_TIER"].lower() == "true"

    # Default fallback values if neither preset nor .env provided everything
    base_data.setdefault("name", profile_key)
    base_data.setdefault("account_prefix", profile_key.upper())

    # Build dataclass instance
    profile = AccountProfile(**base_data)

    # Apply runtime tuning overrides (without touching disk)
    if overrides:
        for k, v in overrides.items():
            if hasattr(profile, k) and v is not None:
                setattr(profile, k, v)
                profile.applied_overrides[k] = v

    return profile


class ProfileLoader:
    """Convenience class wrapper for loading account profiles."""
    load_profile = staticmethod(load_profile)

