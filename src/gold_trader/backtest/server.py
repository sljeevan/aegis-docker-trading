"""
Aegis Alpha — Persistent Backtester Container Server
Bootstraps the Strategy Vault by cloning the live XM configuration on startup and
serves HTTP endpoints for strategy inspection, execution, comparison, and healthchecks.
"""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from gold_trader.backtest.engine import AccountBacktestEngine
from gold_trader.backtest.reporter import BacktestReporter
from gold_trader.backtest.strategy_vault import StrategyVault
from gold_trader.backtest.validation import (
    compute_walk_forward,
    run_monte_carlo,
    run_stress_tests,
    serialize_validation,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("AegisBacktesterServer")

app = FastAPI(
    title="Aegis Alpha Backtester & Strategy Vault",
    version="1.0.0",
    description="Isolated backtesting engine, live-clone baseline vault, and strategy lab API.",
)

_BACKTEST_LOCK = threading.Lock()


def _get_vault() -> StrategyVault:
    return StrategyVault()


@app.on_event("startup")
def bootstrap_vault_on_startup() -> None:
    """Ensure the Strategy Vault always has a clean, credential-free snapshot of live XM."""
    vault = _get_vault()
    entry = vault.bootstrap_from_live(overwrite_baseline=not vault.exists("xm_live_baseline"))
    logger.info(
        "Strategy Vault ready at %s | Baseline='%s' hash=%s (%d strategies stored)",
        vault.vault_dir,
        entry.name,
        entry.config_hash,
        len(vault.list_entries()),
    )


class CloneRequest(BaseModel):
    source_name: str = "xm_live_baseline"
    new_name: str
    description: Optional[str] = None
    param_overrides: Optional[Dict[str, Any]] = None
    per_asset_updates: Optional[Dict[str, Dict[str, Any]]] = None
    notes: str = ""
    overwrite: bool = False


class RunBacktestRequest(BaseModel):
    strategy_name: str = "xm_live_baseline"
    period: str = "1y"
    validate: bool = True
    fold_months: int = 6
    monte_carlo_trials: int = 5000
    starting_balance: Optional[float] = None


class UpdateStrategyRequest(BaseModel):
    description: Optional[str] = None
    param_overrides: Optional[Dict[str, Any]] = None
    per_asset_updates: Optional[Dict[str, Dict[str, Any]]] = None
    notes: Optional[str] = None
    status: Optional[str] = None


class ImportBundleRequest(BaseModel):
    bundle: Dict[str, Any]
    overwrite: bool = False


@app.get("/health")
def health() -> Dict[str, Any]:
    vault = _get_vault()
    entries = vault.list_entries()
    return {
        "status": "ok",
        "service": "aegis-backtester",
        "vault_dir": str(vault.vault_dir),
        "strategies_count": len(entries),
        "live_baseline_present": vault.exists("xm_live_baseline"),
    }


@app.post("/vault/sync-live")
def sync_live_baseline(overwrite: bool = True) -> Dict[str, Any]:
    vault = _get_vault()
    entry = vault.bootstrap_from_live(overwrite_baseline=overwrite)
    return {"status": "ok", "strategy": asdict(entry)}


@app.get("/strategies")
def list_strategies() -> Dict[str, Any]:
    vault = _get_vault()
    entries = vault.list_entries()
    return {
        "status": "ok",
        "count": len(entries),
        "strategies": [
            {
                "name": e.name,
                "status": e.status,
                "parent_strategy": e.parent_strategy,
                "config_hash": e.config_hash,
                "description": e.description,
                "updated_at_utc": e.updated_at_utc,
                "latest_run": e.latest_run(),
                "total_runs": len(e.runs),
            }
            for e in entries
        ],
    }


@app.get("/strategies/compare")
def compare_strategies(names: Optional[str] = None) -> Dict[str, Any]:
    vault = _get_vault()
    target_names = [n.strip() for n in names.split(",") if n.strip()] if names else [e.name for e in vault.list_entries()]
    rows: List[Dict[str, Any]] = []
    for n in target_names:
        try:
            e = vault.load(n)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        rows.append({
            "name": e.name,
            "status": e.status,
            "parent_strategy": e.parent_strategy,
            "config_hash": e.config_hash,
            "latest_run": e.latest_run(),
            "total_runs": len(e.runs),
        })
    return {"status": "ok", "count": len(rows), "comparison": rows}


@app.get("/strategies/{name}")
def get_strategy(name: str) -> Dict[str, Any]:
    vault = _get_vault()
    try:
        entry = vault.load(name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"status": "ok", "strategy": asdict(entry)}


@app.patch("/strategies/{name}")
def update_strategy(name: str, req: UpdateStrategyRequest) -> Dict[str, Any]:
    vault = _get_vault()
    try:
        entry = vault.update_strategy(
            name=name,
            description=req.description,
            param_overrides=req.param_overrides,
            per_asset_updates=req.per_asset_updates,
            notes=req.notes,
            status=req.status,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "ok", "strategy": asdict(entry)}


@app.delete("/strategies/{name}")
def delete_strategy(name: str, force: bool = False) -> Dict[str, Any]:
    vault = _get_vault()
    try:
        vault.delete_strategy(name=name, force=force)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    return {"status": "ok", "deleted": name}


@app.get("/strategies/{name}/promote-preview")
def promote_preview(name: str, force: bool = False) -> Dict[str, Any]:
    vault = _get_vault()
    try:
        res = vault.promote_to_live(name=name, force=force, apply=False)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "ok", "preview": res}


@app.get("/vault/export")
def export_vault() -> Dict[str, Any]:
    vault = _get_vault()
    return vault.export_bundle()


@app.post("/vault/import")
def import_vault(req: ImportBundleRequest) -> Dict[str, Any]:
    vault = _get_vault()
    try:
        res = vault.import_bundle(req.bundle, overwrite=req.overwrite)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "ok", **res}


@app.post("/strategies/clone")
def clone_strategy(req: CloneRequest) -> Dict[str, Any]:
    vault = _get_vault()
    try:
        entry = vault.clone_strategy(
            source_name=req.source_name,
            new_name=req.new_name,
            description=req.description,
            param_overrides=req.param_overrides,
            per_asset_updates=req.per_asset_updates,
            notes=req.notes,
            overwrite=req.overwrite,
        )
    except (FileNotFoundError, FileExistsError, KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"status": "ok", "strategy": asdict(entry)}


@app.post("/backtest/run")
def run_strategy_backtest(req: RunBacktestRequest) -> Dict[str, Any]:
    vault = _get_vault()
    try:
        profile = vault.to_account_profile(req.strategy_name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    if req.starting_balance is not None:
        profile.starting_balance = req.starting_balance
        profile.applied_overrides["starting_balance"] = req.starting_balance

    with _BACKTEST_LOCK:
        engine = AccountBacktestEngine(profile)
        result = engine.run(period=req.period)

        validation = None
        if req.validate:
            wf = compute_walk_forward(result, fold_months=req.fold_months)
            st = run_stress_tests(engine, period=req.period)
            mc = run_monte_carlo(result.trades, starting_balance=profile.starting_balance, trials=req.monte_carlo_trials)
            validation = serialize_validation(wf, st, mc)

    out_dir = Path("/app/reports/backtests") if Path("/app/reports").exists() else Path("reports/backtests")
    md_path, json_path = BacktestReporter.save(result, out_dir, validation=validation)
    updated = vault.record_backtest_run(
        name=req.strategy_name,
        period=req.period,
        result=result,
        validation=validation,
        report_md=str(md_path),
        report_json=str(json_path),
    )
    return {
        "status": "ok",
        "strategy_status": updated.status,
        "latest_run": updated.latest_run(),
        "report_md": str(md_path),
        "report_json": str(json_path),
    }


def main() -> None:
    port = int(os.getenv("BACKTESTER_PORT", "8790"))
    uvicorn.run("gold_trader.backtest.server:app", host="0.0.0.0", port=port, log_level="info")


if __name__ == "__main__":
    main()
