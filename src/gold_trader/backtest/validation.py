"""
Aegis Alpha — Backtest Validation Suite
Provides institutional robustness verification for AccountBacktestEngine runs:
1. Chronological Walk-Forward Fold Validation (out-of-sample regime stability)
2. Spread & Slippage Stress Testing (1.5x, 2.0x friction shocks + missed top winners)
3. Monte Carlo Bootstrap Resampling (5,000-trial drawdown & ruin probability distribution)
"""

from __future__ import annotations

import copy
import math
import random
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from gold_trader.backtest.engine import ASSET_SPECS, AccountBacktestEngine, BacktestResult


@dataclass
class WalkForwardFold:
    fold_name: str
    start_month: str
    end_month: str
    trades: int
    wins: int
    losses: int
    win_rate_pct: float
    profit_factor: float
    net_r: float
    net_profit_usd: float
    peak_to_trough_dd_usd: float
    sharpe_ratio: float


@dataclass
class WalkForwardReport:
    fold_months: int
    folds: List[WalkForwardFold] = field(default_factory=list)
    profitable_folds: int = 0
    total_folds: int = 0
    all_folds_profitable: bool = False
    min_fold_pf: float = 0.0
    min_fold_pnl_usd: float = 0.0


@dataclass
class StressScenario:
    name: str
    friction_multiplier: float
    dropped_top_win_pct: float
    trades: int
    win_rate_pct: float
    profit_factor: float
    net_r: float
    net_profit_usd: float
    peak_to_trough_dd_usd: float
    sharpe_ratio: float
    survived_profitable: bool


@dataclass
class StressTestReport:
    scenarios: List[StressScenario] = field(default_factory=list)
    all_scenarios_profitable: bool = False


@dataclass
class MonteCarloReport:
    trials: int
    starting_capital: float
    profitable_pct: float
    ruin_probability_pct: float
    p2t_dd_p50_usd: float
    p2t_dd_p95_usd: float
    p2t_dd_p99_usd: float
    min_equity_p5_usd: float
    median_final_equity_usd: float


def compute_trade_metrics(trades: Sequence[Dict[str, Any]], starting_balance: float = 1000.0) -> Dict[str, Any]:
    """Compute core performance and peak-to-trough drawdown statistics for a trade sequence."""
    tot = len(trades)
    wins = [t for t in trades if float(t.get("net_pnl", 0.0)) > 0]
    losses = [t for t in trades if float(t.get("net_pnl", 0.0)) <= 0]
    gp = sum(float(t.get("net_pnl", 0.0)) for t in wins)
    gl = abs(sum(float(t.get("net_pnl", 0.0)) for t in losses))
    pf = round(gp / max(1.0, gl), 2) if tot > 0 else 0.0
    net_pnl = round(sum(float(t.get("net_pnl", 0.0)) for t in trades), 2)
    net_r = round(sum(float(t.get("net_r", 0.0)) for t in trades), 1)
    rets = [float(t.get("net_r", 0.0)) for t in trades]
    sharpe = round((float(np.mean(rets)) / max(1e-6, float(np.std(rets)))) * math.sqrt(252), 2) if len(rets) > 5 else 0.0

    eq = starting_balance
    peak = starting_balance
    max_p2t_dd = 0.0
    for t in trades:
        eq += float(t.get("net_pnl", 0.0))
        if eq > peak:
            peak = eq
        max_p2t_dd = max(max_p2t_dd, peak - eq)

    return {
        "trades": tot,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": round((len(wins) / tot) * 100.0, 2) if tot > 0 else 0.0,
        "profit_factor": pf,
        "net_r": net_r,
        "net_profit_usd": net_pnl,
        "peak_to_trough_dd_usd": round(max_p2t_dd, 2),
        "sharpe_ratio": sharpe,
    }


def compute_walk_forward(result: BacktestResult, fold_months: int = 6) -> WalkForwardReport:
    """Split chronological closed trades into non-overlapping multi-month walk-forward folds."""
    trades = sorted(result.trades, key=lambda t: str(t.get("exit_date", "")))
    if not trades:
        return WalkForwardReport(fold_months=fold_months)

    months = sorted({str(t.get("exit_date", ""))[:7] for t in trades if t.get("exit_date")})
    if not months:
        return WalkForwardReport(fold_months=fold_months)

    step = max(1, fold_months)
    if len(months) <= step and len(months) >= 4:
        step = max(2, len(months) // 2)

    folds: List[WalkForwardFold] = []
    for idx in range(0, len(months), step):
        chunk = months[idx : idx + step]
        if len(chunk) == 1 and folds:
            # Merge trailing partial boundary month into the final fold
            prev = folds.pop()
            m_start, m_end = prev.start_month, chunk[-1]
            fold_idx = len(folds) + 1
        else:
            m_start, m_end = chunk[0], chunk[-1]
            fold_idx = len(folds) + 1

        fold_trades = [t for t in trades if m_start <= str(t.get("exit_date", ""))[:7] <= m_end]
        m = compute_trade_metrics(fold_trades, starting_balance=result.initial_capital)
        folds.append(WalkForwardFold(
            fold_name=f"Fold {fold_idx} ({m_start}..{m_end})",
            start_month=m_start,
            end_month=m_end,
            trades=m["trades"],
            wins=m["wins"],
            losses=m["losses"],
            win_rate_pct=m["win_rate_pct"],
            profit_factor=m["profit_factor"],
            net_r=m["net_r"],
            net_profit_usd=m["net_profit_usd"],
            peak_to_trough_dd_usd=m["peak_to_trough_dd_usd"],
            sharpe_ratio=m["sharpe_ratio"],
        ))

    profitable = sum(1 for f in folds if f.net_profit_usd > 0)
    return WalkForwardReport(
        fold_months=step,
        folds=folds,
        profitable_folds=profitable,
        total_folds=len(folds),
        all_folds_profitable=(profitable == len(folds) and len(folds) > 0),
        min_fold_pf=min((f.profit_factor for f in folds), default=0.0),
        min_fold_pnl_usd=min((f.net_profit_usd for f in folds), default=0.0),
    )


def run_stress_tests(
    engine: AccountBacktestEngine,
    period: str,
    multipliers: Tuple[float, ...] = (1.5, 2.0),
    drop_top_win_pct: float = 0.05,
    cached_market_data: Optional[Dict[str, Dict[str, Any]]] = None,
) -> StressTestReport:
    """
    Evaluate strategy resilience under multiplied spreads/slippage and adverse missed-winner shocks.
    Restores ASSET_SPECS cleanly after simulation.
    """
    market_data = cached_market_data or getattr(engine, "_last_market_data", None)
    if not market_data:
        market_data = {s: engine.load_market_data(s, period=period, interval="1h") for s in engine.profile.symbols}

    orig_specs = copy.deepcopy(ASSET_SPECS)
    scenarios: List[StressScenario] = []
    last_stressed_trades: List[Dict[str, Any]] = []

    try:
        for mult in multipliers:
            for sym in engine.profile.symbols:
                if sym in orig_specs:
                    for field_key in ("spread", "slippage", "normal_spread", "rollover_spread", "ny_open_spread"):
                        if field_key in orig_specs[sym]:
                            ASSET_SPECS[sym][field_key] = round(orig_specs[sym][field_key] * mult, 4)

            stress_engine = AccountBacktestEngine(engine.profile)
            res = stress_engine.run(period=period, market_data=market_data)
            last_stressed_trades = res.trades
            m = compute_trade_metrics(res.trades, starting_balance=engine.profile.starting_balance)
            scenarios.append(StressScenario(
                name=f"{mult:.1f}x Spread + Slippage",
                friction_multiplier=mult,
                dropped_top_win_pct=0.0,
                trades=m["trades"],
                win_rate_pct=m["win_rate_pct"],
                profit_factor=m["profit_factor"],
                net_r=m["net_r"],
                net_profit_usd=m["net_profit_usd"],
                peak_to_trough_dd_usd=m["peak_to_trough_dd_usd"],
                sharpe_ratio=m["sharpe_ratio"],
                survived_profitable=(m["net_profit_usd"] > 0),
            ))

        if drop_top_win_pct > 0 and last_stressed_trades:
            wins_sorted = sorted(
                [t for t in last_stressed_trades if float(t.get("net_pnl", 0.0)) > 0],
                key=lambda x: float(x.get("net_pnl", 0.0)),
                reverse=True,
            )
            drop_n = max(1, int(len(wins_sorted) * drop_top_win_pct)) if wins_sorted else 0
            drop_ids = {id(w) for w in wins_sorted[:drop_n]}
            filtered = [t for t in last_stressed_trades if id(t) not in drop_ids]
            top_mult = multipliers[-1] if multipliers else 1.0
            m = compute_trade_metrics(filtered, starting_balance=engine.profile.starting_balance)
            scenarios.append(StressScenario(
                name=f"{top_mult:.1f}x Friction + Drop Top {int(drop_top_win_pct * 100)}% Wins",
                friction_multiplier=top_mult,
                dropped_top_win_pct=drop_top_win_pct,
                trades=m["trades"],
                win_rate_pct=m["win_rate_pct"],
                profit_factor=m["profit_factor"],
                net_r=m["net_r"],
                net_profit_usd=m["net_profit_usd"],
                peak_to_trough_dd_usd=m["peak_to_trough_dd_usd"],
                sharpe_ratio=m["sharpe_ratio"],
                survived_profitable=(m["net_profit_usd"] > 0),
            ))
    finally:
        ASSET_SPECS.clear()
        ASSET_SPECS.update(orig_specs)

    return StressTestReport(
        scenarios=scenarios,
        all_scenarios_profitable=(all(sc.survived_profitable for sc in scenarios) and len(scenarios) > 0),
    )


def run_monte_carlo(
    trades: Sequence[Dict[str, Any]],
    starting_balance: float = 1000.0,
    trials: int = 5000,
    seed: int = 42,
) -> MonteCarloReport:
    """Reshuffle trade PnL sequences to estimate tail peak-to-trough drawdown and ruin probability."""
    pnls = [float(t.get("net_pnl", 0.0)) for t in trades]
    if not pnls or trials <= 0:
        return MonteCarloReport(
            trials=0,
            starting_capital=starting_balance,
            profitable_pct=0.0,
            ruin_probability_pct=0.0,
            p2t_dd_p50_usd=0.0,
            p2t_dd_p95_usd=0.0,
            p2t_dd_p99_usd=0.0,
            min_equity_p5_usd=starting_balance,
            median_final_equity_usd=starting_balance,
        )

    rng = random.Random(seed)
    p2t_dds: List[float] = []
    min_equities: List[float] = []
    final_equities: List[float] = []
    ruin_count = 0

    for _ in range(trials):
        seq = rng.sample(pnls, len(pnls))
        eq = starting_balance
        peak = starting_balance
        max_dd = 0.0
        min_eq = starting_balance
        for pnl in seq:
            eq += pnl
            if eq > peak:
                peak = eq
            dd = peak - eq
            if dd > max_dd:
                max_dd = dd
            if eq < min_eq:
                min_eq = eq
        p2t_dds.append(max_dd)
        min_equities.append(min_eq)
        final_equities.append(eq)
        if min_eq <= 0.0:
            ruin_count += 1

    dd_arr = np.array(p2t_dds)
    profitable_count = sum(1 for f in final_equities if f > starting_balance)
    return MonteCarloReport(
        trials=trials,
        starting_capital=starting_balance,
        profitable_pct=round((profitable_count / trials) * 100.0, 2),
        ruin_probability_pct=round((ruin_count / trials) * 100.0, 2),
        p2t_dd_p50_usd=round(float(np.percentile(dd_arr, 50)), 2),
        p2t_dd_p95_usd=round(float(np.percentile(dd_arr, 95)), 2),
        p2t_dd_p99_usd=round(float(np.percentile(dd_arr, 99)), 2),
        min_equity_p5_usd=round(float(np.percentile(min_equities, 5)), 2),
        median_final_equity_usd=round(float(np.percentile(final_equities, 50)), 2),
    )


def serialize_validation(
    walk_forward: Optional[WalkForwardReport] = None,
    stress_test: Optional[StressTestReport] = None,
    monte_carlo: Optional[MonteCarloReport] = None,
) -> Optional[Dict[str, Any]]:
    """Serialize any populated validation reports into a JSON-compatible dictionary."""
    out: Dict[str, Any] = {}
    if walk_forward is not None:
        out["walk_forward"] = asdict(walk_forward)
    if stress_test is not None:
        out["stress_test"] = asdict(stress_test)
    if monte_carlo is not None:
        out["monte_carlo"] = asdict(monte_carlo)
    return out or None
