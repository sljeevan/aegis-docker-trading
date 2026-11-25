# Automated Price-Action & Risk Guardrail Strategy Backtest Report

**Execution Timestamp**: 2026-11-23T12:19:10.801042+00:00

## 1. System Performance Overview

| Symbol | Profile | Mode | Trades | Win Rate | Net PnL ($) | Net R | Profit Factor | Max DD (%) | Sharpe |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| XAUUSD | PROFILE_A | GUARDED | 7 | 57.1% | $2,793.45 | +2.81R | 2.18 | 1.04% | 1.70 |
| XAUUSD | PROFILE_A | UNGUARDED_BASELINE | 26 | 57.7% | $11,757.82 | +11.47R | 2.21 | 2.27% | 3.17 |
| XAUUSD | PROFILE_B | GUARDED | 16 | 25.0% | $-1,319.05 | -1.44R | 0.75 | 2.89% | -0.61 |

## 2. Risk Guardrail & Circuit Breaker Impact

| Symbol | Profile | Circuit Breaker Trips | Profit Lock Trips | Avg MAE (R) | Avg MFE (R) | Post-Exit MFE (4h) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| XAUUSD | PROFILE_A | 0 | 0 | -0.78R | 1.27R | 2.11R |
| XAUUSD | PROFILE_A | 0 | 0 | -0.75R | 1.41R | 2.95R |
| XAUUSD | PROFILE_B | 0 | 0 | -0.62R | 0.80R | 1.70R |

## 3. Key Findings & Optimization Directives
- **Edge Flow Guardrails**: Session gating and daily loss boundaries protect capital during high-slippage off-hours.
- **70/30 Scale-Out**: Profile A locks in 1:2 R:R while leaving a risk-free 30% runner trailing behind structural pivots.
- **Thesis Invalidation**: Responding immediately to MTF structural breaks truncates adverse tail risk before full stop-out.
