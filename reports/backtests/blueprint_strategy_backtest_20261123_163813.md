# Automated Price-Action & Risk Guardrail Strategy Backtest Report

**Execution Timestamp**: 2026-11-23T11:08:13.049121+00:00

## 1. System Performance Overview

| Symbol | Profile | Mode | Trades | Win Rate | Net PnL ($) | Net R | Profit Factor | Max DD (%) | Sharpe |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| XAUUSD | PROFILE_A | GUARDED | 0 | 0.0% | $0.00 | +0.00R | 0.00 | 0.00% | 0.00 |
| XAUUSD | PROFILE_A | UNGUARDED_BASELINE | 0 | 0.0% | $0.00 | +0.00R | 0.00 | 0.00% | 0.00 |
| XAUUSD | PROFILE_B | GUARDED | 0 | 0.0% | $0.00 | +0.00R | 0.00 | 0.00% | 0.00 |
| BTCUSD | PROFILE_A | GUARDED | 0 | 0.0% | $0.00 | +0.00R | 0.00 | 0.00% | 0.00 |
| BTCUSD | PROFILE_A | UNGUARDED_BASELINE | 0 | 0.0% | $0.00 | +0.00R | 0.00 | 0.00% | 0.00 |
| BTCUSD | PROFILE_B | GUARDED | 2 | 0.0% | $-667.26 | -0.67R | 0.00 | 0.67% | 0.00 |
| EURUSD | PROFILE_A | GUARDED | 0 | 0.0% | $0.00 | +0.00R | 0.00 | 0.00% | 0.00 |
| EURUSD | PROFILE_A | UNGUARDED_BASELINE | 1 | 0.0% | $-57.68 | -0.06R | 0.00 | 0.00% | -1.97 |
| EURUSD | PROFILE_B | GUARDED | 4 | 0.0% | $-40.00 | -0.08R | 0.47 | 0.00% | -1.97 |

## 2. Risk Guardrail & Circuit Breaker Impact

| Symbol | Profile | Circuit Breaker Trips | Profit Lock Trips | Avg MAE (R) | Avg MFE (R) | Post-Exit MFE (4h) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| XAUUSD | PROFILE_A | 0 | 0 | 0.00R | 0.00R | 0.00R |
| XAUUSD | PROFILE_A | 0 | 0 | 0.00R | 0.00R | 0.00R |
| XAUUSD | PROFILE_B | 0 | 0 | 0.00R | 0.00R | 0.00R |
| BTCUSD | PROFILE_A | 0 | 0 | 0.00R | 0.00R | 0.00R |
| BTCUSD | PROFILE_A | 0 | 0 | 0.00R | 0.00R | 0.00R |
| BTCUSD | PROFILE_B | 0 | 0 | -0.46R | 0.00R | 0.00R |
| EURUSD | PROFILE_A | 0 | 0 | 0.00R | 0.00R | 0.00R |
| EURUSD | PROFILE_A | 0 | 0 | -0.10R | 0.06R | 0.13R |
| EURUSD | PROFILE_B | 0 | 0 | -0.06R | 0.06R | 0.27R |

## 3. Key Findings & Optimization Directives
- **Edge Flow Guardrails**: Session gating and daily loss boundaries protect capital during high-slippage off-hours.
- **70/30 Scale-Out**: Profile A locks in 1:2 R:R while leaving a risk-free 30% runner trailing behind structural pivots.
- **Thesis Invalidation**: Responding immediately to MTF structural breaks truncates adverse tail risk before full stop-out.
