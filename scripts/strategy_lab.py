#!/usr/bin/env python3
"""
Aegis Alpha — Strategy Vault & Backtesting Lab CLI
Manage cloned live strategies, create named experimental variants, execute Dockerized
backtests with walk-forward/stress/Monte Carlo validation, compare strategies, and
promote validated winners back to the live XM container safely.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT))

from gold_trader.backtest.engine import AccountBacktestEngine
from gold_trader.backtest.reporter import BacktestReporter
from gold_trader.backtest.strategy_vault import StrategyVault
from gold_trader.backtest.validation import (
    compute_walk_forward,
    run_monte_carlo,
    run_stress_tests,
    serialize_validation,
)


def _parse_kv_assignments(pairs: list[str]) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """
    Parse `--set key=value` flags into:
    - shared profile overrides (`key=value`)
    - per-asset overrides (`SYMBOL.field=value`, e.g. `BTCUSD.adx_min=30.0`)
    """
    shared: Dict[str, Any] = {}
    per_asset: Dict[str, Dict[str, Any]] = {}
    for item in pairs:
        if "=" not in item:
            raise ValueError(f"Expected key=value format, got '{item}'")
        k, v = item.split("=", 1)
        k = k.strip()
        v = v.strip()
        if "." in k:
            sym, field = k.split(".", 1)
            sym_u = sym.strip().upper()
            field = field.strip()
            # Infer basic scalar types for per-asset map
            parsed_v: Any
            if v.lower() in ("true", "false"):
                parsed_v = v.lower() == "true"
            elif v.lower() in ("none", "null"):
                parsed_v = None
            else:
                try:
                    parsed_v = int(v) if field == "donchian_period" else float(v)
                except ValueError:
                    parsed_v = v
            per_asset.setdefault(sym_u, {})[field] = parsed_v
        else:
            shared[k] = v
    return shared, per_asset


def cmd_bootstrap(args: argparse.Namespace, vault: StrategyVault) -> None:
    entry = vault.bootstrap_from_live(
        live_env_path=args.live_env,
        strategy_name=args.name,
        overwrite_baseline=True,
    )
    print(f"✅ Synced live XM snapshot -> vault strategy '{entry.name}' (hash={entry.config_hash})")
    print(f"   Vault path: {vault.vault_dir}")


def cmd_list(args: argparse.Namespace, vault: StrategyVault) -> None:
    entries = vault.list_entries()
    if not entries:
        print("Vault is empty. Run `bootstrap` first.")
        return
    print(f"{'STRATEGY':<26} | {'STATUS':<11} | {'PARENT':<20} | {'RUNS':>4} | {'LATEST RESULT'}")
    print("-" * 105)
    for e in entries:
        lr = e.latest_run()
        if lr:
            summary = (
                f"{lr['period']} | {lr['total_trades']}t | {lr['win_rate_pct']:.1f}% WR | "
                f"PF {lr['profit_factor']:.2f} | ${lr['net_profit_usd']:+,.2f}"
            )
            if lr.get("walk_forward"):
                summary += f" | WF {lr['walk_forward']}"
        else:
            summary = "(not tested yet)"
        print(f"{e.name:<26} | {e.status:<11} | {str(e.parent_strategy or '-'):<20} | {len(e.runs):>4} | {summary}")


def cmd_show(args: argparse.Namespace, vault: StrategyVault) -> None:
    e = vault.load(args.name)
    print(json.dumps({
        "name": e.name,
        "status": e.status,
        "parent_strategy": e.parent_strategy,
        "config_hash": e.config_hash,
        "description": e.description,
        "created_at_utc": e.created_at_utc,
        "updated_at_utc": e.updated_at_utc,
        "promoted_at_utc": e.promoted_at_utc,
        "profile_config": e.profile_config,
        "runs": e.runs,
    }, indent=2))


def cmd_clone(args: argparse.Namespace, vault: StrategyVault) -> None:
    shared, per_asset = _parse_kv_assignments(args.set or [])
    entry = vault.clone_strategy(
        source_name=args.source,
        new_name=args.new_name,
        description=args.description,
        param_overrides=shared,
        per_asset_updates=per_asset,
        notes=args.notes or "",
        overwrite=args.overwrite,
    )
    print(f"✅ Cloned '{args.source}' -> '{entry.name}' (status={entry.status}, hash={entry.config_hash})")


def cmd_update(args: argparse.Namespace, vault: StrategyVault) -> None:
    shared, per_asset = _parse_kv_assignments(args.set or [])
    entry = vault.update_strategy(
        name=args.name,
        description=args.description,
        param_overrides=shared or None,
        per_asset_updates=per_asset or None,
        notes=args.notes,
        status=args.status,
    )
    print(f"✅ Updated '{entry.name}' (status={entry.status}, hash={entry.config_hash})")


def cmd_delete(args: argparse.Namespace, vault: StrategyVault) -> None:
    vault.delete_strategy(args.name, force=args.force)
    print(f"🗑️  Deleted strategy '{args.name}' from vault.")


def cmd_export_vault(args: argparse.Namespace, vault: StrategyVault) -> None:
    bundle = vault.export_bundle(args.output)
    print(f"📦 Exported {len(bundle['strategies'])} strategies -> {args.output}")


def cmd_import_vault(args: argparse.Namespace, vault: StrategyVault) -> None:
    res = vault.import_bundle(args.input, overwrite=args.overwrite)
    print(f"📥 Imported {len(res['imported'])} strategies (skipped {len(res['skipped'])}); total in vault: {res['total_in_vault']}")


def cmd_run(args: argparse.Namespace, vault: StrategyVault) -> None:
    profile = vault.to_account_profile(args.name)
    if args.starting_balance is not None:
        profile.starting_balance = args.starting_balance
        profile.applied_overrides["starting_balance"] = args.starting_balance

    print(f"🚀 Running {args.period} backtest for vault strategy '{args.name}' (hash={vault.load(args.name).config_hash})...")
    engine = AccountBacktestEngine(profile)
    result = engine.run(period=args.period)

    validation = None
    if args.validate:
        wf = compute_walk_forward(result, fold_months=args.fold_months)
        st = run_stress_tests(engine, period=args.period)
        mc = run_monte_carlo(result.trades, starting_balance=profile.starting_balance, trials=args.monte_carlo)
        validation = serialize_validation(wf, st, mc)

    out_dir = Path(args.output_dir) / args.name
    md_path, json_path = BacktestReporter.save(result, out_dir, validation=validation)
    updated = vault.record_backtest_run(
        name=args.name,
        period=args.period,
        result=result,
        validation=validation,
        report_md=str(md_path),
        report_json=str(json_path),
    )
    lr = updated.latest_run()
    print(f"🏆 Completed '{updated.name}' -> Status: {updated.status}")
    print(f"   Trades: {lr['total_trades']} | WR: {lr['win_rate_pct']}% | PF: {lr['profit_factor']} | Net: {lr['net_r']:+.1f}R (${lr['net_profit_usd']:+,.2f})")
    if lr.get("walk_forward") is not None:
        print(f"   Walk-Forward: {lr['walk_forward']} | Stress Passed: {lr['stress_passed']} | MC Ruin: {lr['mc_ruin_pct']}%")
    print(f"   Report: {md_path}")


def cmd_compare(args: argparse.Namespace, vault: StrategyVault) -> None:
    names = args.names or [e.name for e in vault.list_entries()]
    print(f"{'STRATEGY':<24} | {'STATUS':<11} | {'TRADES':>6} | {'WR%':>6} | {'PF':>5} | {'NET $':>11} | {'MAXDD%':>7} | {'WF':>6} | {'STRESS':>6}")
    print("-" * 105)
    for name in names:
        e = vault.load(name)
        lr = e.latest_run()
        if not lr:
            print(f"{e.name:<24} | {e.status:<11} | {'-':>6} | {'-':>6} | {'-':>5} | {'-':>11} | {'-':>7} | {'-':>6} | {'-':>6}")
            continue
        stress_str = "PASS" if lr.get("stress_passed") is True else ("FAIL" if lr.get("stress_passed") is False else "-")
        print(
            f"{e.name:<24} | {e.status:<11} | {lr['total_trades']:>6d} | {lr['win_rate_pct']:>5.1f}% | "
            f"{lr['profit_factor']:>5.2f} | ${lr['net_profit_usd']:>+10,.2f} | {lr['max_drawdown_pct']:>6.2f}% | "
            f"{str(lr.get('walk_forward') or '-'):>6} | {stress_str:>6}"
        )


def cmd_promote(args: argparse.Namespace, vault: StrategyVault) -> None:
    res = vault.promote_to_live(
        name=args.name,
        live_env_path=args.live_env,
        force=args.force,
        apply=args.apply,
    )
    print(f"Target live env: {res['live_env_path']} | Strategy: {res['strategy']} (hash={res['config_hash']})")
    if not res["changes"]:
        print("ℹ️  No parameter differences vs live XM env.")
    else:
        print("Parameter Changes:")
        for k, (old_v, new_v) in sorted(res["changes"].items()):
            print(f"  - {k}: {old_v} -> {new_v}")

    if args.apply:
        print(f"✅ Promoted '{res['strategy']}' to {res['live_env_path']}")
        print(f"   Backup saved: {res['backup_path']}")
        print("   Next step to apply on live container: docker compose up -d --force-recreate trader-xm-live")
    else:
        print("ℹ️  Dry-run preview only. Re-run with `--apply` on the host to write configs/xm_live.env.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Aegis Strategy Vault & Backtesting Lab CLI")
    parser.add_argument("--vault-dir", default=None, help="Override Strategy Vault directory")
    sub = parser.add_subparsers(dest="command", required=True)

    p_boot = sub.add_parser("bootstrap", help="Clone live XM config cleanly into vault baseline")
    p_boot.add_argument("--name", default="xm_live_baseline")
    p_boot.add_argument("--live-env", default=None)

    sub.add_parser("list", help="List all stored strategies in the vault")

    p_show = sub.add_parser("show", help="Show full config and backtest runs for a strategy")
    p_show.add_argument("name")

    p_clone = sub.add_parser("clone", help="Clone an existing strategy into a new named variant")
    p_clone.add_argument("source")
    p_clone.add_argument("new_name")
    p_clone.add_argument("--description", default=None)
    p_clone.add_argument("--notes", default="")
    p_clone.add_argument("--set", action="append", default=[], help="Override `param=val` or `SYMBOL.field=val`")
    p_clone.add_argument("--overwrite", action="store_true")

    p_upd = sub.add_parser("update", help="Update parameters, notes, or status on a candidate strategy")
    p_upd.add_argument("name")
    p_upd.add_argument("--description", default=None)
    p_upd.add_argument("--notes", default=None)
    p_upd.add_argument("--status", default=None, choices=["CANDIDATE", "PASSED", "FAILED", "ARCHIVED"])
    p_upd.add_argument("--set", action="append", default=[], help="Override `param=val` or `SYMBOL.field=val`")

    p_del = sub.add_parser("delete", help="Delete a candidate/archived strategy from the vault")
    p_del.add_argument("name")
    p_del.add_argument("--force", action="store_true")

    p_exp = sub.add_parser("export-vault", help="Export the credential-free Strategy Vault bundle for VPS migration")
    p_exp.add_argument("--output", default="data/backtester/aegis_vault_bundle.json")

    p_imp = sub.add_parser("import-vault", help="Import a Strategy Vault bundle on a new VPS")
    p_imp.add_argument("input")
    p_imp.add_argument("--overwrite", action="store_true")

    p_run = sub.add_parser("run", help="Run backtest on a named strategy and store results in vault")
    p_run.add_argument("name")
    p_run.add_argument("--period", default="1y", choices=["3mo", "6mo", "1y", "2y"])
    p_run.add_argument("--validate", action=argparse.BooleanOptionalAction, default=True)
    p_run.add_argument("--fold-months", type=int, default=6)
    p_run.add_argument("--monte-carlo", type=int, default=5000)
    p_run.add_argument("--starting-balance", type=float, default=None)
    p_run.add_argument("--output-dir", default="reports/backtests")

    p_cmp = sub.add_parser("compare", help="Compare stored strategies side-by-side")
    p_cmp.add_argument("names", nargs="*")

    p_prom = sub.add_parser("promote", help="Preview or promote a tested strategy into configs/xm_live.env")
    p_prom.add_argument("name")
    p_prom.add_argument("--live-env", default=None)
    p_prom.add_argument("--force", action="store_true")
    p_prom.add_argument("--apply", action="store_true")

    args = parser.parse_args()
    vault = StrategyVault(args.vault_dir)

    dispatch = {
        "bootstrap": cmd_bootstrap,
        "list": cmd_list,
        "show": cmd_show,
        "clone": cmd_clone,
        "update": cmd_update,
        "delete": cmd_delete,
        "export-vault": cmd_export_vault,
        "import-vault": cmd_import_vault,
        "run": cmd_run,
        "compare": cmd_compare,
        "promote": cmd_promote,
    }
    dispatch[args.command](args, vault)


if __name__ == "__main__":
    main()
