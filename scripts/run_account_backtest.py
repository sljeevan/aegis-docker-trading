#!/usr/bin/env python3
"""
Aegis Alpha — Account & Prop Firm Backtesting CLI
Run high-fidelity backtests tailored to any account profile (XM Live, FTMO, The5ers, BlueGuardian),
with parameter tuning overrides, prop firm compliance audits, and resource throttling.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT))

from gold_trader.backtest.engine import AccountBacktestEngine
from gold_trader.backtest.profile_loader import load_profile
from gold_trader.backtest.reporter import BacktestReporter
from gold_trader.backtest.strategy_vault import StrategyVault
from gold_trader.backtest.validation import (
    compute_walk_forward,
    run_monte_carlo,
    run_stress_tests,
    serialize_validation,
)


def main():
    parser = argparse.ArgumentParser(
        description="Aegis Alpha — Account & Prop Firm Backtest Engine",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--profile",
        "-p",
        default="xm_live",
        help="Account profile name ('xm_live', 'ftmo_100k', 'the5ers_100k', 'blueguardian_50k') or path to .env file",
    )
    parser.add_argument(
        "--strategy",
        default=None,
        help="Named strategy from Strategy Vault (overrides --profile and records run history back to vault)",
    )
    parser.add_argument(
        "--symbols",
        "-s",
        nargs="+",
        default=None,
        help="Symbols to backtest (e.g. XAUUSD BTCUSD ETHUSD). Default: from profile.",
    )
    parser.add_argument(
        "--period",
        default="2y",
        choices=["6mo", "1y", "2y", "3mo"],
        help="Historical horizon period (default: 2y)",
    )
    parser.add_argument(
        "--output-dir",
        "-o",
        default="reports/backtests",
        help="Directory to save certification reports and JSON artifacts",
    )
    parser.add_argument(
        "--nice",
        type=int,
        default=10,
        help="Linux CPU niceness (default: 10, ensures background backtest never starves live trading)",
    )

    # Robustness Validation Suite (Walk-Forward, Stress Tests & Monte Carlo)
    val_group = parser.add_argument_group("Validation & Stress Testing")
    val_group.add_argument("--validate", action="store_true", help="Run full validation suite (walk-forward + stress tests + 5,000-trial Monte Carlo)")
    val_group.add_argument("--walk-forward", action="store_true", help="Compute chronological walk-forward fold breakdown")
    val_group.add_argument("--fold-months", type=int, default=6, help="Months per chronological walk-forward fold (default: 6)")
    val_group.add_argument("--stress-test", action="store_true", help="Run 1.5x/2.0x spread+slippage and dropped-winner stress tests")
    val_group.add_argument("--monte-carlo", type=int, nargs="?", const=5000, default=0, help="Run N-trial Monte Carlo bootstrap (default when flag given: 5000)")

    # Runtime Parameter Tuning Overrides (In-Memory Only, Zero Live Impact)
    tuning_group = parser.add_argument_group("Tuning Overrides (In-Memory Only)")
    tuning_group.add_argument("--tune-risk-pct", type=float, default=None, help="Override risk percentage (e.g. 0.40)")
    tuning_group.add_argument("--tune-fixed-risk", type=float, default=None, help="Override flat dollar risk (e.g. 75.44)")
    tuning_group.add_argument("--starting-capital", "--starting-balance", dest="starting_balance", type=float, default=None, help="Override starting balance/capital (e.g. 3000.0)")
    tuning_group.add_argument("--tune-rr", type=float, default=None, help="Override min R:R target")
    tuning_group.add_argument("--tune-scale-out-r", type=float, default=None, help="Override scale-out R target (e.g. 1.25)")
    tuning_group.add_argument("--tune-runner-t2", type=float, default=None, help="Override runner Target 2 multiplier (e.g. 3.0)")
    tuning_group.add_argument("--tune-trail-buffer", type=float, default=None, help="Override runner trailing stop buffer")
    tuning_group.add_argument("--tune-ml-filter", type=str, choices=["true", "false"], default=None, help="Override ML filter activation")
    tuning_group.add_argument("--tune-crypto-ml-filter", type=str, choices=["true", "false"], default=None, help="Override Crypto-only ML filter activation")
    tuning_group.add_argument("--tune-regime-adaptive-ml", type=str, choices=["true", "false"], default=None, help="Override Regime-Adaptive ML gating")

    args = parser.parse_args()

    # Apply CPU scheduling priority to protect live trading daemons
    try:
        os.nice(args.nice)
    except Exception:
        pass

    # Collect tuning overrides
    overrides = {}
    if args.symbols:
        overrides["symbols"] = args.symbols
    if args.tune_risk_pct is not None:
        overrides["risk_pct"] = args.tune_risk_pct
    if args.starting_balance is not None:
        overrides["starting_balance"] = args.starting_balance
    elif os.getenv("AEGIS_BACKTESTER_DEFAULT_CAPITAL") and args.profile.lower().strip() in ("xm_live", "sandbox_demo"):
        overrides["starting_balance"] = float(os.getenv("AEGIS_BACKTESTER_DEFAULT_CAPITAL"))
    if args.tune_fixed_risk is not None:
        overrides["fixed_risk_usd"] = args.tune_fixed_risk
    if args.tune_rr is not None:
        overrides["min_rr"] = args.tune_rr
    if args.tune_scale_out_r is not None:
        overrides["scale_out_r"] = args.tune_scale_out_r
    if args.tune_runner_t2 is not None:
        overrides["runner_target_2_multiplier"] = args.tune_runner_t2
    if args.tune_trail_buffer is not None:
        overrides["runner_trail_buffer"] = args.tune_trail_buffer
    if args.tune_ml_filter is not None:
        overrides["enable_ml_filter"] = args.tune_ml_filter == "true"
    if args.tune_crypto_ml_filter is not None:
        overrides["crypto_enable_ml_filter"] = args.tune_crypto_ml_filter == "true"
    if args.tune_regime_adaptive_ml is not None:
        overrides["regime_adaptive_ml"] = args.tune_regime_adaptive_ml == "true"

    print("=" * 90)
    print(f"🚀 AEGIS ALPHA — ACCOUNT BACKTEST ENGINE: {args.profile.upper()}")
    print("=" * 90)

    # 1. Load Profile (or Named Strategy from Strategy Vault)
    vault = StrategyVault() if args.strategy else None
    if args.strategy:
        profile = vault.to_account_profile(args.strategy, runtime_overrides=overrides)
        label = args.strategy.upper()
    else:
        profile = load_profile(args.profile, overrides=overrides)
        label = args.profile.upper()
    print(f"Active Target:     {label}")
    print(f"Account Profile:   {profile.name} (Prefix: {profile.account_prefix})")
    print(f"Starting Capital:  ${profile.starting_balance:,.2f}")
    print(f"Risk Calibration:  {profile.risk_mode} ({profile.risk_pct:.2f}% equity / ${profile.fixed_risk_usd:.2f} flat)")
    print(f"Execution Targets: Scale-Out @ {profile.scale_out_r:.2f}R | Target 2 @ {profile.runner_target_2_multiplier:.2f}R")
    print(f"Assets Evaluated:  {', '.join(profile.symbols)}")
    if profile.applied_overrides:
        print(f"Tuning Overrides:  {profile.applied_overrides}")
    print(f"Prop Firm Mode:    {'YES (Strict compliance auditing active)' if profile.is_prop_firm else 'NO (Broker account)'}")
    print("-" * 90)

    # 2. Execute Simulation
    engine = AccountBacktestEngine(profile)
    print(f"Executing {args.period} walk-forward simulation across multi-asset bars...")
    result = engine.run(period=args.period)

    # 2b. Optional Validation Suite (Walk-Forward, Stress Tests, Monte Carlo)
    do_wf = args.validate or args.walk_forward
    do_st = args.validate or args.stress_test
    mc_trials = args.monte_carlo if args.monte_carlo > 0 else (5000 if args.validate else 0)

    wf_report = compute_walk_forward(result, fold_months=args.fold_months) if do_wf else None
    st_report = run_stress_tests(engine, period=args.period) if do_st else None
    mc_report = (
        run_monte_carlo(result.trades, starting_balance=profile.starting_balance, trials=mc_trials)
        if mc_trials > 0
        else None
    )
    validation_payload = serialize_validation(wf_report, st_report, mc_report)

    # 3. Save Reports (and update Strategy Vault ledger if running a named strategy)
    output_dir = Path(args.output_dir) / args.strategy if args.strategy else Path(args.output_dir)
    md_path, json_path = BacktestReporter.save(result, output_dir, validation=validation_payload)
    if vault is not None and args.strategy:
        vault.record_backtest_run(
            name=args.strategy,
            period=args.period,
            result=result,
            validation=validation_payload,
            report_md=str(md_path),
            report_json=str(json_path),
        )

    # 4. Display Terminal Summary
    c = result.compliance
    status_symbol = "🟢 [PASS]" if c.status == "CERTIFIED_PASS" else "🔴 [BREACH]"

    print("\n" + "=" * 90)
    print(f"🏆 BACKTEST EXECUTION AUDIT COMPLETE: {status_symbol}")
    print("=" * 90)
    print(f"Horizon Period:        {result.start_date} to {result.end_date} ({result.period})")
    print(f"Total Closed Trades:   {result.total_trades} ({result.winning_trades} Wins / {result.losing_trades} Losses)")
    print(f"Win Rate:              {result.win_rate_pct:.2f}%")
    print(f"Profit Factor:         {result.profit_factor:.2f}")
    print(f"Net Realized (R):      {result.net_r:+.1f} R")
    print(f"Net Realized Profit:   ${result.net_profit_usd:+,.2f} ({result.return_pct:+.2f}% on initial capital)")
    print(f"Ending Equity:         ${result.final_equity:,.2f}")
    print(f"Max Peak-to-Trough DD: -{result.max_drawdown_pct:.2f}% (-${result.max_drawdown_usd:,.2f})")
    print(f"Sharpe Ratio:          {result.sharpe_ratio:.2f} (Deflated Sharpe: {result.deflated_sharpe_ratio:.3f})")

    if profile.is_prop_firm:
        print("\n--- PROP FIRM COMPLIANCE CARD ---")
        print(f"Max Daily Drawdown:    -{c.max_daily_drawdown_pct:.2f}% (Limit: -{profile.max_daily_loss_pct:.2f}%)")
        print(f"Circuit Breaker Trips: {c.circuit_breaker_trips} trips")
        print(f"Max Overall Drawdown:  -{c.max_overall_drawdown_pct:.2f}% (Limit: -{profile.max_total_drawdown_pct:.2f}%)")
        print(f"Phase 1 Completion:    {'✅ Passed on ' + str(c.phase1_date) if c.phase1_passed else '⏳ In Progress'}")
        print(f"Phase 2 Completion:    {'✅ Passed on ' + str(c.phase2_date) if c.phase2_passed else '⏳ In Progress'}")
        print(f"Estimated Net Payout:  +${c.funded_payout_usd:,.2f} ({profile.profit_split_pct:.0f}% profit split)")

    if wf_report and wf_report.folds:
        print(f"\n--- WALK-FORWARD VALIDATION ({wf_report.profitable_folds}/{wf_report.total_folds} Folds Profitable) ---")
        for f in wf_report.folds:
            print(
                f"  {f.fold_name:<26} | {f.trades:4d}t ({f.win_rate_pct:5.1f}% WR) | PF={f.profit_factor:4.2f} | "
                f"{f.net_r:+6.1f}R | ${f.net_profit_usd:+9.2f} | P2TDD=-${f.peak_to_trough_dd_usd:,.2f}"
            )

    if st_report and st_report.scenarios:
        print("\n--- SPREAD & SLIPPAGE STRESS TESTS ---")
        for sc in st_report.scenarios:
            badge = "PASS" if sc.survived_profitable else "FAIL"
            print(
                f"  [{badge}] {sc.name:<34} | {sc.trades:4d}t ({sc.win_rate_pct:5.1f}% WR) | PF={sc.profit_factor:4.2f} | "
                f"${sc.net_profit_usd:+9.2f} | P2TDD=-${sc.peak_to_trough_dd_usd:,.2f}"
            )

    if mc_report and mc_report.trials > 0:
        print(f"\n--- MONTE CARLO BOOTSTRAP ({mc_report.trials:,} Trials) ---")
        print(f"  Profitable Sequences:  {mc_report.profitable_pct:.2f}% | Ruin (Eq<=0): {mc_report.ruin_probability_pct:.2f}%")
        print(
            f"  Peak-to-Trough DD:     p50=-${mc_report.p2t_dd_p50_usd:,.2f} | "
            f"p95=-${mc_report.p2t_dd_p95_usd:,.2f} | p99=-${mc_report.p2t_dd_p99_usd:,.2f} | "
            f"MinEq p5=${mc_report.min_equity_p5_usd:,.2f}"
        )

    print("\n--- GENERATED ARTIFACTS ---")
    print(f"📄 Markdown Report: {md_path}")
    print(f"📊 Telemetry JSON:   {json_path}")
    print("=" * 90)


if __name__ == "__main__":
    main()
