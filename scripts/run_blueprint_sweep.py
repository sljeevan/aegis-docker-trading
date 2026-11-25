#!/usr/bin/env python3
"""
Aegis Alpha — Blueprint Parameter Combinations Grid Sweep
Systematic optimization across:
- session_mode: ['STRICT', 'EXTENDED', 'ALL']
- touch_window_bars: [6, 12, 18]
- min_rr: [1.5, 2.0]
- sl_atr_mult: [0.20, 0.30]
- allow_mode_2: [True, False]
- scale_out_pct: [0.50, 0.70]

Finds optimal combinations maximizing trade frequency and profit % while minimizing drawdown.
DOES NOT touch or interact with live Docker containers.
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT))

from gold_trader.backtest.blueprint_backtest import (
    BLUEPRINT_ASSET_SPECS,
    BlueprintBacktestEngine,
    BlueprintBacktestSummary,
)
from gold_trader.core.data_feed import fetch_gold_candles
from gold_trader.core.indicators import calc_ema
from gold_trader.strategies.price_action_risk_guardrail import (
    PriceActionMarketStructureEngine,
    StrategyProfile,
)


def calculate_rank_score(net_pnl_r: float, trades: int, win_rate: float, max_dd_pct: float, pf: float) -> float:
    """
    Composite ranking score balancing:
    - High Profit (Net R)
    - High Frequency (sqrt(Trades))
    - Low Drawdown (1 / max(DD%, 0.25))
    - Win Rate & Profit Factor
    """
    if trades == 0 or net_pnl_r <= 0:
        return 0.0
    safe_dd = max(max_dd_pct, 0.25)
    safe_pf = min(max(pf, 0.5), 5.0)
    score = (net_pnl_r * (trades ** 0.5) * (win_rate / 100.0) * safe_pf) / safe_dd
    return round(score, 3)


def run_parameter_sweep(
    symbols: List[str],
    timeframe: str = "5m",
    period: str = "60d",
    starting_balance: float = 100000.0,
    risk_per_trade_pct: float = 1.0,
    output_dir: str = "reports/backtests",
) -> Dict[str, Any]:
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    symbol_map = {
        "XAUUSD": "GC=F",
        "BTCUSD": "BTC-USD",
        "EURUSD": "EURUSD=X",
    }

    # Grid parameter dimensions
    grid = {
        "session_mode": ["STRICT", "EXTENDED", "ALL"],
        "touch_window_bars": [6, 12, 18],
        "min_rr": [1.5, 2.0],
        "sl_atr_mult": [0.20, 0.30],
        "allow_mode_2": [True, False],
        "scale_out_pct": [0.50, 0.70],
    }

    param_keys = list(grid.keys())
    param_combinations = list(itertools.product(*[grid[k] for k in param_keys]))
    total_combos = len(param_combinations)

    print("\n" + "=" * 115)
    print("🔬  AEGIS ALPHA — BLUEPRINT PARAMETER COMBINATIONS SWEEP")
    print(f"Horizon: {period} | Timeframe: {timeframe} | Capital: ${starting_balance:,.2f} | Risk Cap: {risk_per_trade_pct:.1f}%")
    print(f"Total Combinations per Asset: {total_combos} | Evaluated Assets: {symbols}")
    print("=" * 115)

    all_sweep_results: Dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "timeframe": timeframe,
        "period": period,
        "starting_balance": starting_balance,
        "risk_per_trade_pct": risk_per_trade_pct,
        "total_combinations_per_asset": total_combos,
        "assets": {},
    }

    for symbol in symbols:
        ticker = symbol_map.get(symbol, symbol)
        print(f"\n📥 Fetching {period} {timeframe} historical bars for {symbol} ({ticker})...")
        try:
            bars = fetch_gold_candles(symbol=ticker, interval=timeframe, period=period)
            if not bars:
                print(f"⚠️  No bars returned for {symbol}. Skipping.")
                continue
            for b in bars:
                b["timeframe"] = timeframe
            print(f"✅ Loaded {len(bars)} {timeframe} bars spanning {bars[0]['date']} -> {bars[-1]['date']}.")
        except Exception as e:
            print(f"❌ Error fetching bars for {symbol}: {e}")
            continue

        # One-time precomputation of MTF (15m), HTF (60m), pivots, and ATR
        print(f"⚙️  Precomputing 15m/60m structural pivots and ATR series for {symbol}...")
        t0 = time.time()
        mtf_bars = BlueprintBacktestEngine.resample_bars(bars, target_minutes=15)
        htf_bars = BlueprintBacktestEngine.resample_bars(bars, target_minutes=60)
        mtf_pivots = PriceActionMarketStructureEngine.detect_pivots(mtf_bars, n_bars=5)
        ltf_pivots = PriceActionMarketStructureEngine.detect_pivots(bars, n_bars=3)
        atr_14 = PriceActionMarketStructureEngine.calculate_atr(bars, period=14)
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
        print(f"✅ Precomputed in {time.time() - t0:.2f}s (MTF bars: {len(mtf_bars)}, HTF bars: {len(htf_bars)})")

        print(f"🚀 Running {total_combos} simulation permutations for {symbol}...")
        t_sweep_start = time.time()
        asset_runs: List[Dict[str, Any]] = []

        for idx, values in enumerate(param_combinations):
            params = dict(zip(param_keys, values))
            
            engine = BlueprintBacktestEngine(
                symbol=symbol,
                profile=StrategyProfile.PROFILE_A_INTRADAY,
                starting_balance=starting_balance,
                risk_per_trade_pct=risk_per_trade_pct,
                enable_guardrails=True,
                enable_session_filter=True,
                enable_news_guard=True,
                session_mode=params["session_mode"],
                touch_window_bars=params["touch_window_bars"],
                min_rr=params["min_rr"],
                sl_atr_mult=params["sl_atr_mult"],
                allow_mode_2=params["allow_mode_2"],
                scale_out_pct=params["scale_out_pct"],
            )

            res = engine.run_backtest(
                ltf_bars=bars,
                mtf_bars=mtf_bars,
                htf_bars=htf_bars,
                precomputed_pivots=precomputed_pivots,
                precomputed_atr=atr_14,
            )

            score = calculate_rank_score(
                net_pnl_r=res.net_pnl_r,
                trades=res.executed_trades,
                win_rate=res.win_rate_pct,
                max_dd_pct=res.max_drawdown_pct,
                pf=res.profit_factor,
            )

            ret_pct = ((res.ending_balance - starting_balance) / starting_balance) * 100.0

            run_entry = {
                "combo_id": idx + 1,
                "params": params,
                "trades": res.executed_trades,
                "win_rate_pct": round(res.win_rate_pct, 1),
                "net_pnl_usd": round(res.net_pnl_usd, 2),
                "net_pnl_r": round(res.net_pnl_r, 2),
                "return_pct": round(ret_pct, 2),
                "profit_factor": round(res.profit_factor, 2),
                "max_drawdown_pct": round(res.max_drawdown_pct, 2),
                "max_drawdown_usd": round(res.max_drawdown_usd, 2),
                "sharpe_ratio": round(res.sharpe_ratio, 2),
                "expectancy_r": round(res.expectancy_r, 2),
                "circuit_trips": res.circuit_breaker_trips,
                "score": score,
            }
            asset_runs.append(run_entry)

            if (idx + 1) % 15 == 0 or idx == total_combos - 1:
                cur_elapsed = time.time() - t_sweep_start
                avg_time = cur_elapsed / (idx + 1)
                remaining = (total_combos - (idx + 1)) * avg_time
                best_sc = max([r["score"] for r in asset_runs] or [0.0])
                print(f"  ⚡ [{idx+1:03d}/{total_combos}] Completed in {cur_elapsed:.1f}s (~{remaining:.1f}s left) | Top Score: {best_sc:.1f}", flush=True)

        elapsed = time.time() - t_sweep_start
        print(f"🏁 Finished {total_combos} permutations for {symbol} in {elapsed:.2f}s ({elapsed / total_combos * 1000:.1f}ms/sim).")

        # Sort runs by score descending
        asset_runs.sort(key=lambda x: x["score"], reverse=True)

        all_sweep_results["assets"][symbol] = {
            "total_runs": len(asset_runs),
            "top_10_balanced": asset_runs[:10],
            "top_5_most_trades": sorted(
                [r for r in asset_runs if r["return_pct"] > 0 and r["max_drawdown_pct"] <= 3.0],
                key=lambda x: x["trades"],
                reverse=True,
            )[:5],
            "top_5_max_profit": sorted(
                [r for r in asset_runs if r["max_drawdown_pct"] <= 3.0],
                key=lambda x: x["net_pnl_usd"],
                reverse=True,
            )[:5],
            "top_5_min_drawdown": sorted(
                [r for r in asset_runs if r["trades"] >= 10 and r["return_pct"] > 0],
                key=lambda x: (x["max_drawdown_pct"], -x["return_pct"]),
            )[:5],
            "all_runs": asset_runs,
        }

        # Print Top 5 for this asset
        print(f"\n🏆 TOP 5 OPTIMAL COMBINATIONS FOR {symbol} (High Trades + High Profit + Low Drawdown):")
        print("-" * 115)
        print(f"{'Rank':<5} | {'Session':<8} | {'Window':<6} | {'MinRR':<5} | {'SL_ATR':<6} | {'Mode2':<5} | {'ScaleOut':<8} | {'Trades':<6} | {'Win%':<6} | {'Net PnL ($)':<12} | {'Net R':<7} | {'Max DD%':<7} | {'PF':<5} | {'Score':<7}")
        print("-" * 115)
        for r_idx, r in enumerate(asset_runs[:5], 1):
            p = r["params"]
            print(
                f"{r_idx:<5} | {p['session_mode']:<8} | {p['touch_window_bars']:<6} | {p['min_rr']:<5} | {p['sl_atr_mult']:<6} | {str(p['allow_mode_2']):<5} | {p['scale_out_pct']:<8} | "
                f"{r['trades']:<6} | {r['win_rate_pct']:<6} | ${r['net_pnl_usd']:>10,.2f} | {r['net_pnl_r']:>5.2f}R | {r['max_drawdown_pct']:>5.2f}% | {r['profit_factor']:<5} | {r['score']:<7}"
            )
        print("-" * 115)

    # Save complete sweep JSON
    out_file = Path(output_dir) / "blueprint_parameter_sweep.json"
    with open(out_file, "w") as f:
        json.dump(all_sweep_results, f, indent=2)
    print(f"\n💾 Full parameter sweep results saved to {out_file}")

    return all_sweep_results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Aegis Alpha — Blueprint Strategy Parameter Sweep")
    parser.add_argument("--symbols", nargs="+", default=["BTCUSD", "XAUUSD", "EURUSD"], help="Symbols to test")
    parser.add_argument("--timeframe", default="5m", help="Candle timeframe (5m recommended for intraday)")
    parser.add_argument("--period", default="60d", help="Backtest historical window")
    parser.add_argument("--capital", type=float, default=100000.0, help="Starting account equity")
    parser.add_argument("--risk", type=float, default=1.0, help="Risk per trade pct (max 1.0 pct)")
    parser.add_argument("--outdir", default="reports/backtests", help="Directory to save report outputs")

    args = parser.parse_args()

    run_parameter_sweep(
        symbols=args.symbols,
        timeframe=args.timeframe,
        period=args.period,
        starting_balance=args.capital,
        risk_per_trade_pct=args.risk,
        output_dir=args.outdir,
    )
