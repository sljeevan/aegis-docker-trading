#!/bin/bash
# ==============================================================================
# Aegis Alpha — Container Auto-Trader Runner
# Launches the Python AutoTrader daemon according to injected environment variables
# ==============================================================================

set -e

PYTHON_BIN="/opt/aegis_venv/bin/python"
BRIDGE_PORT="${BRIDGE_PORT:-8888}"
DB_PATH="${DB_PATH:-/app/data/trading_data/auto_trader.db}"
ACTIVE_SYMBOLS="${SYMBOLS:-${SYMBOL:-XAUUSD}}"

echo "================================================================="
echo " Starting Aegis Auto-Trader Daemon in Container..."
echo " Symbols        : ${ACTIVE_SYMBOLS}"
echo " Mode           : ${STRATEGY_MODE:-FLAT_RISK_TOUCH}"
echo " Database       : ${DB_PATH}"
echo "================================================================="

# Wait for MT5 bridge socket to come online
echo "Waiting for MT5 bridge server on 127.0.0.1:${BRIDGE_PORT}..."
for i in {1..60}; do
    if python3 -c "import socket; s = socket.socket(); s.settimeout(2); s.connect(('127.0.0.1', int('${BRIDGE_PORT}'))); s.close()" 2>/dev/null; then
        echo "✅ MT5 bridge server is accepting socket connections!"
        break
    fi
    sleep 2
done

if ! python3 -c "import socket; s = socket.socket(); s.settimeout(2); s.connect(('127.0.0.1', int('${BRIDGE_PORT}'))); s.close()" 2>/dev/null; then
    echo "❌ Timeout waiting for MT5 bridge server on 127.0.0.1:${BRIDGE_PORT}."
    exit 1
fi

# Build arguments array
ARGS=(
    "-u"
    "-m" "gold_trader.scripts.run_auto_trader"
    "--bridge-port" "${BRIDGE_PORT}"
    "--symbols" "${ACTIVE_SYMBOLS}"
    "--mode" "${STRATEGY_MODE:-FLAT_RISK_TOUCH}"
    "--timeframe" "${TIMEFRAME:-1h}"
    "--min-rr" "${MIN_RR:-1.25}"
    "--scale-out-r" "${SCALE_OUT_R:-1.25}"
    "--partial-scale-out-pct" "${PARTIAL_SCALE_OUT_PCT:-0.50}"
    "--runner-trail-buffer" "${RUNNER_TRAIL_BUFFER:-4.50}"
    "--runner-target-2-multiplier" "${RUNNER_TARGET_2_MULTIPLIER:-3.00}"
    "--max-positions" "${MAX_POSITIONS:-2}"
    "--max-unhedged-positions" "${MAX_UNHEDGED_POSITIONS:-1}"
    "--loss-cooldown-minutes" "${LOSS_COOLDOWN_MINUTES:-60}"
    "--max-daily-trades" "${MAX_DAILY_TRADES:-6}"
    "--order-tag" "${ORDER_TAG:-DockerNode}"
    "--db-path" "${DB_PATH}"
    "--interval-seconds" "${SCAN_INTERVAL_SECONDS:-60}"
    "--active-interval-seconds" "${ACTIVE_INTERVAL_SECONDS:-5}"
    "--loop"
)

# Sizing & Risk Model
if [ "${RISK_MODE}" = "PERCENT" ]; then
    ARGS+=( "--risk-pct" "${RISK_PCT:-0.40}" )
else
    ARGS+=( "--flat-risk" "--fixed-risk-usd" "${FIXED_RISK_USD:-75.44}" )
fi

# Runner compounding
if [ "${ALLOW_RUNNER_COMPOUNDING:-true}" = "true" ]; then
    ARGS+=( "--allow-runner-compounding" )
fi

# Slope alignment
if [ "${REQUIRE_SLOPE_ALIGNMENT:-true}" = "true" ]; then
    ARGS+=( "--require-slope-alignment" )
fi

# One trade per bar
if [ "${ONE_TRADE_PER_BAR:-true}" = "true" ]; then
    ARGS+=( "--one-trade-per-bar" )
fi

# Loss Cooldown & Daily Loss Cap
if [ -n "${MAX_DAILY_LOSS_USD}" ]; then
    ARGS+=( "--max-daily-loss-usd" "${MAX_DAILY_LOSS_USD}" )
fi

# Dynamic runner trail buffer R
if [ -n "${RUNNER_TRAIL_BUFFER_R}" ]; then
    ARGS+=( "--runner-trail-buffer-r" "${RUNNER_TRAIL_BUFFER_R}" )
fi

# ADX threshold
if [ -n "${ADX_MIN_THRESHOLD}" ]; then
    ARGS+=( "--adx-min-threshold" "${ADX_MIN_THRESHOLD}" )
fi

# ML Filter
if [ "${ENABLE_ML_FILTER:-false}" = "true" ]; then
    ARGS+=( "--enable-ml-filter" "--ml-min-prob" "${ML_MIN_PROB:-0.50}" )
else
    ARGS+=( "--no-enable-ml-filter" )
fi

# Per-asset Crypto ML Filter override (keeps Gold ML-free while filtering BTC/ETH chop)
if [ "${CRYPTO_ENABLE_ML_FILTER:-false}" = "true" ]; then
    ARGS+=( "--crypto-enable-ml-filter" )
fi

# Regime-Adaptive ML Gate (enables strict ML in sideways markets; relaxes/bypasses in trending markets)
if [ "${REGIME_ADAPTIVE_ML:-false}" = "true" ]; then
    ARGS+=( "--regime-adaptive-ml" "--regime-chop-threshold" "${REGIME_CHOP_THRESHOLD:-50.0}" "--ml-min-prob" "${ML_MIN_PROB:-0.50}" "--crypto-trending-ml-min-prob" "${CRYPTO_TRENDING_ML_MIN_PROB:-0.45}" )
    if [ -n "${REGIME_ADX_THRESHOLD}" ]; then
        ARGS+=( "--regime-adx-threshold" "${REGIME_ADX_THRESHOLD}" )
    fi
    if [ -n "${GOLD_TRENDING_ML_MIN_PROB}" ]; then
        ARGS+=( "--gold-trending-ml-min-prob" "${GOLD_TRENDING_ML_MIN_PROB}" )
    fi
fi

# News Catalyst Guard
if [ "${ENABLE_NEWS_GUARD:-true}" = "true" ]; then
    ARGS+=( "--enable-news-catalyst-guard" "--news-guard-buffer-minutes" "${NEWS_GUARD_BUFFER_MINUTES:-15}" )
else
    ARGS+=( "--no-enable-news-catalyst-guard" )
fi

# Session Filter
if [ "${ENABLE_SESSION_FILTER:-true}" = "false" ]; then
    ARGS+=( "--no-session-filter" )
fi

# Per-Asset V2 Calibration (XAU/BTC/ETH asymmetric Donchian, ADX, trail buffer, Tier-2, MACD T2)
if [ "${PER_ASSET_V2:-false}" = "true" ]; then
    ARGS+=( "--per-asset-v2" )
fi

# Custom promoted per-asset JSON overrides (if deployed from Backtester Strategy Vault)
if [ -n "${PER_ASSET_OVERRIDES_JSON}" ]; then
    ARGS+=( "--per-asset-overrides-json" "${PER_ASSET_OVERRIDES_JSON}" )
fi

# Explicit MACD Trigger 2 / Two-Tier Polling toggles (when overriding manually)
if [ "${ENABLE_MACD_TRIGGER2:-}" = "false" ]; then
    ARGS+=( "--no-enable-macd-trigger2" )
elif [ "${ENABLE_MACD_TRIGGER2:-}" = "true" ]; then
    ARGS+=( "--enable-macd-trigger2" )
fi
if [ "${ENABLE_TWO_TIER:-}" = "false" ]; then
    ARGS+=( "--no-two-tier" )
fi

# Live real-money account opt-in & account ID guard
if [ "${ALLOW_LIVE_REAL:-false}" = "true" ]; then
    ARGS+=( "--allow-live-real" )
fi
if [ -n "${EXPECTED_ACCOUNT_ID}" ]; then
    ARGS+=( "--expected-account-id" "${EXPECTED_ACCOUNT_ID}" )
fi

export PYTHONPATH="/app/src:${PYTHONPATH}"

echo "Executing AutoTrader: ${PYTHON_BIN} ${ARGS[*]}"
exec "${PYTHON_BIN}" "${ARGS[@]}"
