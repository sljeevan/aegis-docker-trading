"""
Aegis Alpha — Decoupled Account & Prop Firm Backtesting Engine
Provides institutional backtesting, parameter tuning sweeps, and prop firm compliance audits.
"""

from gold_trader.backtest.profile_loader import AccountProfile, load_profile
from gold_trader.backtest.compliance import PropFirmAuditor, ComplianceResult
from gold_trader.backtest.engine import AccountBacktestEngine, BacktestResult
from gold_trader.backtest.reporter import BacktestReporter
from gold_trader.backtest.strategy_vault import StrategyVault, StrategyVaultEntry
from gold_trader.backtest.validation import (
    MonteCarloReport,
    StressTestReport,
    WalkForwardReport,
    compute_walk_forward,
    run_monte_carlo,
    run_stress_tests,
    serialize_validation,
)

__all__ = [
    "AccountProfile",
    "load_profile",
    "PropFirmAuditor",
    "ComplianceResult",
    "AccountBacktestEngine",
    "BacktestResult",
    "BacktestReporter",
    "StrategyVault",
    "StrategyVaultEntry",
    "WalkForwardReport",
    "StressTestReport",
    "MonteCarloReport",
    "compute_walk_forward",
    "run_stress_tests",
    "run_monte_carlo",
    "serialize_validation",
]
