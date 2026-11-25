# Automated Price-Action & Risk Guardrail Strategy Backtest Report

**Execution Timestamp**: 2026-11-23T11:37:40.465810+00:00

## 1. System Performance Overview

| Symbol | Profile | Mode | Trades | Win Rate | Net PnL ($) | Net R | Profit Factor | Max DD (%) | Sharpe |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| XAUUSD | PROFILE_A | GUARDED | 7 | 57.1% | $2,793.45 | +2.81R | 2.18 | 1.04% | 1.70 |
| XAUUSD | PROFILE_A | UNGUARDED_BASELINE | 26 | 57.7% | $11,757.82 | +11.47R | 2.21 | 2.27% | 3.17 |
| XAUUSD | PROFILE_B | GUARDED | 16 | 25.0% | $-1,319.05 | -1.44R | 0.75 | 2.89% | -0.61 |
| BTCUSD | PROFILE_A | GUARDED | 23 | 69.6% | $16,990.16 | +18.17R | 3.34 | 1.10% | 4.98 |
| BTCUSD | PROFILE_A | UNGUARDED_BASELINE | 24 | 70.8% | $18,432.20 | +19.40R | 3.53 | 1.10% | 5.48 |
| BTCUSD | PROFILE_B | GUARDED | 12 | 58.3% | $10,068.38 | +9.97R | 5.29 | 1.08% | 2.37 |
| EURUSD | PROFILE_A | GUARDED | 4 | 50.0% | $558.78 | +0.57R | 1.44 | 0.00% | 0.55 |
| EURUSD | PROFILE_A | UNGUARDED_BASELINE | 13 | 38.5% | $631.63 | +0.76R | 1.08 | 3.14% | 0.29 |
| EURUSD | PROFILE_B | GUARDED | 1 | 0.0% | $-58.80 | -0.06R | 0.00 | 0.06% | -1.97 |

## 2. Risk Guardrail & Circuit Breaker Impact

| Symbol | Profile | Circuit Breaker Trips | Profit Lock Trips | Avg MAE (R) | Avg MFE (R) | Post-Exit MFE (4h) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| XAUUSD | PROFILE_A | 0 | 0 | -0.78R | 1.27R | 2.11R |
| XAUUSD | PROFILE_A | 0 | 0 | -0.75R | 1.41R | 2.95R |
| XAUUSD | PROFILE_B | 0 | 0 | -0.62R | 0.80R | 1.70R |
| BTCUSD | PROFILE_A | 0 | 0 | -0.76R | 1.90R | 2.81R |
| BTCUSD | PROFILE_A | 0 | 0 | -0.73R | 1.88R | 2.86R |
| BTCUSD | PROFILE_B | 0 | 0 | -0.59R | 1.59R | 1.78R |
| EURUSD | PROFILE_A | 0 | 0 | -0.58R | 0.90R | 0.97R |
| EURUSD | PROFILE_A | 0 | 0 | -0.38R | 0.86R | 1.01R |
| EURUSD | PROFILE_B | 0 | 0 | -0.07R | 1.10R | 1.10R |

## 3. Key Findings & Optimization Directives
- **Edge Flow Guardrails**: Session gating and daily loss boundaries protect capital during high-slippage off-hours.
- **70/30 Scale-Out**: Profile A locks in 1:2 R:R while leaving a risk-free 30% runner trailing behind structural pivots.
- **Thesis Invalidation**: Responding immediately to MTF structural breaks truncates adverse tail risk before full stop-out.
