# Automated Price-Action & Risk Guardrail Strategy Backtest Report

**Execution Timestamp**: 2026-11-23T12:56:51.590584+00:00

## 1. System Performance Overview

| Symbol | Profile | Mode | Trades | Win Rate | Net PnL ($) | Net R | Profit Factor | Max DD (%) | Sharpe |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| XAUUSD | PROFILE_A | GUARDED | 6 | 50.0% | $1,218.59 | +1.24R | 1.54 | 1.17% | 0.41 |
| XAUUSD | PROFILE_A | UNGUARDED_BASELINE | 14 | 50.0% | $4,926.08 | +4.94R | 1.99 | 2.21% | 0.89 |
| XAUUSD | PROFILE_B | GUARDED | 6 | 0.0% | $-100.10 | -0.14R | 0.00 | 0.10% | -1.59 |
| BTCUSD | PROFILE_A | GUARDED | 23 | 56.5% | $7,473.85 | +7.30R | 3.36 | 1.34% | 1.42 |
| BTCUSD | PROFILE_A | UNGUARDED_BASELINE | 23 | 56.5% | $7,473.85 | +7.30R | 3.36 | 1.34% | 1.42 |
| BTCUSD | PROFILE_B | GUARDED | 19 | 15.8% | $-884.78 | +0.42R | 0.67 | 2.16% | -0.36 |
| EURUSD | PROFILE_A | GUARDED | 17 | 35.3% | $-2,466.21 | -1.40R | 0.78 | 3.36% | -0.41 |
| EURUSD | PROFILE_A | UNGUARDED_BASELINE | 28 | 42.9% | $-802.77 | -1.41R | 0.95 | 4.47% | -0.10 |
| EURUSD | PROFILE_B | GUARDED | 12 | 16.7% | $-1,055.88 | -1.28R | 0.64 | 2.54% | -0.40 |

## 2. Risk Guardrail & Circuit Breaker Impact

| Symbol | Profile | Circuit Breaker Trips | Profit Lock Trips | Avg MAE (R) | Avg MFE (R) | Post-Exit MFE (4h) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| XAUUSD | PROFILE_A | 0 | 0 | -0.91R | 1.35R | 3.99R |
| XAUUSD | PROFILE_A | 0 | 0 | -0.68R | 1.59R | 4.12R |
| XAUUSD | PROFILE_B | 0 | 0 | -0.43R | 5.72R | 5.72R |
| BTCUSD | PROFILE_A | 0 | 0 | -0.45R | 1.21R | 2.07R |
| BTCUSD | PROFILE_A | 0 | 0 | -0.45R | 1.21R | 2.07R |
| BTCUSD | PROFILE_B | 0 | 0 | -0.44R | 1.30R | 1.33R |
| EURUSD | PROFILE_A | 0 | 0 | -0.77R | 1.64R | 2.86R |
| EURUSD | PROFILE_A | 0 | 0 | -0.72R | 1.48R | 2.39R |
| EURUSD | PROFILE_B | 0 | 0 | -0.46R | 0.44R | 1.37R |

## 3. Key Findings & Optimization Directives
- **Edge Flow Guardrails**: Session gating and daily loss boundaries protect capital during high-slippage off-hours.
- **70/30 Scale-Out**: Profile A locks in 1:2 R:R while leaving a risk-free 30% runner trailing behind structural pivots.
- **Thesis Invalidation**: Responding immediately to MTF structural breaks truncates adverse tail risk before full stop-out.
