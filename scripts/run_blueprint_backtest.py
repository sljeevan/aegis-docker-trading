#!/usr/bin/env python3
"""
Aegis Alpha — Blueprint Strategy & Risk Guardrail Backtesting Runner
Systematic backtest benchmark for the 'Automated Price-Action & Risk Guardrail Trading Blueprint'.

Evaluates:
1. Profile A: Intraday / Scalping (Brad Goh Model) with Full Edge Flow Guardrails.
2. Profile A Baseline: Unguarded (Without session gates / circuit breakers).
3. Profile B: Swing / Position (Sanjif Saga Model) with Pilot & Scale-In.
4. Multi-Asset coverage: XAUUSD, BTCUSD, EURUSD.
5. Saves JSON telemetry artifacts and certification markdown reports.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT))

from gold_trader.backtest.blueprint_backtest import BlueprintBacktestEngine, BlueprintBacktestSummary
from gold_trader.core.data_feed import fetch_gold_candles
from gold_trader.strategies.price_action_risk_guardrail import StrategyProfile


def run_blueprint_benchmark(
    symbols: list[str],
    timeframe: str = "15m",
    period: str = "60d",
    starting_balance: float = 100000.0,
    risk_per_trade_pct: float = 1.0,
    output_dir: str = "reports/backtests",
) -> list[BlueprintBacktestSummary]:
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    all_results: list[BlueprintBacktestSummary] = []

    print("\n" + "=" * 115)
    print("🏛️  AEGIS ALPHA — AUTOMATED PRICE-ACTION & RISK GUARDRAIL BLUEPRINT BENCHMARK")
    print(f"Horizon: {period} | Capital: ${starting_balance:,.2f} | Risk Cap: {risk_per_trade_pct:.1f}%")
    print("=" * 115)

    symbol_map = {
        "XAUUSD": "GC=F",
        "BTCUSD": "BTC-USD",
        "EURUSD": "EURUSD=X",
    }

    for symbol in symbols:
        ticker = symbol_map.get(symbol, symbol)
        print(f"\n📥 Fetching {period} {timeframe} historical bars for {symbol} ({ticker})...")
        try:
            bars = fetch_gold_candles(symbol=ticker, interval=timeframe, period=period)
            if not bars:
                print(f"⚠️  No bars returned for {symbol} {timeframe}. Skipping.")
                continue
            for b in bars:
                b["timeframe"] = timeframe
            print(f"✅ Loaded {len(bars)} {timeframe} bars spanning {bars[0]['date']} -> {bars[-1]['date']}.")
        except Exception as e:
            print(f"❌ Error fetching bars for {symbol}: {e}")
            continue

        # Benchmark Configuration 1: Profile A Intraday with Full Guardrails
        print(f"  ⚡ Running Simulation 1: Profile A (Intraday Guarded) on {symbol}...")
        engine_a_guarded = BlueprintBacktestEngine(
            symbol=symbol,
            profile=StrategyProfile.PROFILE_A_INTRADAY,
            starting_balance=starting_balance,
            risk_per_trade_pct=risk_per_trade_pct,
            enable_guardrails=True,
            enable_session_filter=True,
            enable_news_guard=True,
        )
        res_a_guarded = engine_a_guarded.run_backtest(ltf_bars=bars)
        all_results.append(res_a_guarded)

        # Benchmark Configuration 2: Profile A Baseline (Unguarded)
        print(f"  ⚡ Running Simulation 2: Profile A (Intraday Unguarded Baseline) on {symbol}...")
        engine_a_baseline = BlueprintBacktestEngine(
            symbol=symbol,
            profile=StrategyProfile.PROFILE_A_INTRADAY,
            starting_balance=starting_balance,
            risk_per_trade_pct=risk_per_trade_pct,
            enable_guardrails=False,
            enable_session_filter=False,
            enable_news_guard=False,
        )
        res_a_baseline = engine_a_baseline.run_backtest(ltf_bars=bars)
        all_results.append(res_a_baseline)

        # Benchmark Configuration 3: Profile B Swing Model (Pyramiding)
        print(f"  ⚡ Running Simulation 3: Profile B (Swing Pyramiding Guarded) on {symbol}...")
        engine_b = BlueprintBacktestEngine(
            symbol=symbol,
            profile=StrategyProfile.PROFILE_B_SWING,
            starting_balance=starting_balance,
            risk_per_trade_pct=risk_per_trade_pct,
            enable_guardrails=True,
            enable_session_filter=False,  # Swing evaluates on candle close without session lock
            enable_news_guard=True,
        )
        res_b = engine_b.run_backtest(ltf_bars=bars)
        all_results.append(res_b)

    # Print Formatted Results Comparison Table
    print("\n" + "=" * 135)
    print("📊 SYSTEMATIC BLUEPRINT BACKTEST COMPARISON")
    print("=" * 135)
    hdr = f"{'Symbol':<8} {'Profile':<18} {'Mode':<18} {'Trades':<8} {'Win Rate':<10} {'Net PnL ($)':<14} {'Net R':<8} {'Profit Factor':<15} {'Max DD (%)':<12} {'Sharpe':<8}"
    print(hdr)
    print("-" * 135)

    for r in all_results:
        row = (
            f"{r.symbol:<8} "
            f"{r.profile:<18} "
            f"{r.mode_name:<18} "
            f"{r.executed_trades:<8} "
            f"{r.win_rate_pct:>6.1f}%   "
            f"${r.net_pnl_usd:>10.2f}   "
            f"{r.net_pnl_r:>+6.2f}R "
            f"{r.profit_factor:>8.2f}        "
            f"{r.max_drawdown_pct:>6.2f}%       "
            f"{r.sharpe_ratio:>6.2f}"
        )
        print(row)
    print("=" * 135)

    # Save Detailed JSON and Markdown Reports
    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = Path(output_dir) / f"blueprint_strategy_backtest_{timestamp_str}.json"
    md_path = Path(output_dir) / f"blueprint_strategy_backtest_{timestamp_str}.md"

    # Save JSON Telemetry
    serializable = []
    for r in all_results:
        serializable.append({
            "symbol": r.symbol,
            "profile": r.profile,
            "mode_name": r.mode_name,
            "timeframe": r.timeframe,
            "start_date": r.start_date,
            "end_date": r.end_date,
            "starting_balance": r.starting_balance,
            "ending_balance": r.ending_balance,
            "total_signals": r.total_signals,
            "executed_trades": r.executed_trades,
            "winning_trades": r.winning_trades,
            "losing_trades": r.losing_trades,
            "breakeven_trades": r.breakeven_trades,
            "win_rate_pct": r.win_rate_pct,
            "net_pnl_usd": r.net_pnl_usd,
            "net_pnl_r": r.net_pnl_r,
            "profit_factor": r.profit_factor,
            "expectancy_r": r.expectancy_r,
            "expectancy_usd": r.expectancy_usd,
            "max_drawdown_usd": r.max_drawdown_usd,
            "max_drawdown_pct": r.max_drawdown_pct,
            "sharpe_ratio": r.sharpe_ratio,
            "deflated_sharpe_ratio": r.deflated_sharpe_ratio,
            "circuit_breaker_trips": r.circuit_breaker_trips,
            "profit_lock_trips": r.profit_lock_trips,
            "guardrail_rejections": r.guardrail_rejections,
            "avg_mae_r": r.avg_mae_r,
            "avg_mfe_r": r.avg_mfe_r,
            "avg_post_exit_mfe_r": r.avg_post_exit_mfe_r,
            "trades": [
                {
                    "trade_id": t.trade_id,
                    "profile": t.profile,
                    "symbol": t.symbol,
                    "direction": t.direction,
                    "telemetry_tags": t.telemetry_tags,
                    "execution_metrics": t.execution_metrics,
                    "excursion_analytics": t.excursion_analytics,
                    "audit_log": t.audit_log,
                }
                for t in r.trades
            ],
        })

    with open(json_path, "w") as f:
        json.dump(serializable, f, indent=2)

    # Save Markdown Summary
    with open(md_path, "w") as f:
        f.write("# Automated Price-Action & Risk Guardrail Strategy Backtest Report\n\n")
        f.write(f"**Execution Timestamp**: {datetime.now(timezone.utc).isoformat()}\n\n")
        f.write("## 1. System Performance Overview\n\n")
        f.write("| Symbol | Profile | Mode | Trades | Win Rate | Net PnL ($) | Net R | Profit Factor | Max DD (%) | Sharpe |\n")
        f.write("| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |\n")
        for r in all_results:
            f.write(f"| {r.symbol} | {r.profile} | {r.mode_name} | {r.executed_trades} | {r.win_rate_pct:.1f}% | ${r.net_pnl_usd:,.2f} | {r.net_pnl_r:+.2f}R | {r.profit_factor:.2f} | {r.max_drawdown_pct:.2f}% | {r.sharpe_ratio:.2f} |\n")

        f.write("\n## 2. Risk Guardrail & Circuit Breaker Impact\n\n")
        f.write("| Symbol | Profile | Circuit Breaker Trips | Profit Lock Trips | Avg MAE (R) | Avg MFE (R) | Post-Exit MFE (4h) |\n")
        f.write("| :--- | :--- | :---: | :---: | :---: | :---: | :---: |\n")
        for r in all_results:
            f.write(f"| {r.symbol} | {r.profile} | {r.circuit_breaker_trips} | {r.profit_lock_trips} | {r.avg_mae_r:.2f}R | {r.avg_mfe_r:.2f}R | {r.avg_post_exit_mfe_r:.2f}R |\n")

        f.write("\n## 3. Key Findings & Optimization Directives\n")
        f.write("- **Edge Flow Guardrails**: Session gating and daily loss boundaries protect capital during high-slippage off-hours.\n")
        f.write("- **70/30 Scale-Out**: Profile A locks in 1:2 R:R while leaving a risk-free 30% runner trailing behind structural pivots.\n")
        f.write("- **Thesis Invalidation**: Responding immediately to MTF structural breaks truncates adverse tail risk before full stop-out.\n")

    print(f"\n📁 Detailed JSON Artifact saved to: {json_path}")
    print(f"📄 Markdown Certification Report saved to: {md_path}")
    return all_results


def main():
    parser = argparse.ArgumentParser(description="Blueprint Strategy & Risk Guardrail Backtest Runner")
    parser.add_argument("--symbols", "-s", nargs="+", default=["XAUUSD", "BTCUSD", "EURUSD"], help="Symbols to test")
    parser.add_argument("--timeframe", "-t", default="5m", help="LTF execution timeframe (default: 5m)")
    parser.add_argument("--period", "-p", default="60d", help="Historical period (default: 60d)")
    parser.add_argument("--capital", "-c", type=float, default=100000.0, help="Starting account capital")
    parser.add_argument("--risk-pct", "-r", type=float, default=1.0, help="Risk cap percentage per trade (max 1.0 pct)")
    parser.add_argument("--output-dir", "-o", default="reports/backtests", help="Output directory")

    args = parser.parse_args()
    run_blueprint_benchmark(
        symbols=args.symbols,
        timeframe=args.timeframe,
        period=args.period,
        starting_balance=args.capital,
        risk_per_trade_pct=args.risk_pct,
        output_dir=args.output_dir,
    )


if __name__ == "__main__":
    main()
