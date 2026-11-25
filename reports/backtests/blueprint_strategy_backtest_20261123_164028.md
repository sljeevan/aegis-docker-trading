# Automated Price-Action & Risk Guardrail Strategy Backtest Report

**Execution Timestamp**: 2026-11-23T11:10:28.850155+00:00

## 1. System Performance Overview

| Symbol | Profile | Mode | Trades | Win Rate | Net PnL ($) | Net R | Profit Factor | Max DD (%) | Sharpe |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| XAUUSD | PROFILE_A | GUARDED | 3 | 33.3% | $-1,902.69 | -1.91R | 0.07 | 0.88% | -2.74 |
| XAUUSD | PROFILE_A | UNGUARDED_BASELINE | 10 | 40.0% | $160.83 | +1.47R | 1.03 | 2.21% | 0.12 |
| XAUUSD | PROFILE_B | GUARDED | 2 | 0.0% | $-679.13 | -0.68R | 0.00 | 0.00% | -2.08 |
| BTCUSD | PROFILE_A | GUARDED | 3 | 66.7% | $2,287.28 | +2.56R | 99.00 | 0.00% | 2.41 |
| BTCUSD | PROFILE_A | UNGUARDED_BASELINE | 9 | 66.7% | $8,062.05 | +8.13R | 6.85 | 1.09% | 3.95 |
| BTCUSD | PROFILE_B | GUARDED | 5 | 0.0% | $-2,345.62 | -2.39R | 0.00 | 2.35% | -3.00 |
| EURUSD | PROFILE_A | GUARDED | 4 | 100.0% | $7,478.74 | +7.28R | 99.00 | 0.00% | 3.90 |
| EURUSD | PROFILE_A | UNGUARDED_BASELINE | 5 | 100.0% | $8,010.71 | +7.77R | 99.00 | 0.00% | 4.15 |
| EURUSD | PROFILE_B | GUARDED | 1 | 0.0% | $-25.60 | -0.03R | 0.00 | 0.00% | -1.97 |

## 2. Risk Guardrail & Circuit Breaker Impact

| Symbol | Profile | Circuit Breaker Trips | Profit Lock Trips | Avg MAE (R) | Avg MFE (R) | Post-Exit MFE (4h) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| XAUUSD | PROFILE_A | 0 | 0 | -1.33R | 0.20R | 1.26R |
| XAUUSD | PROFILE_A | 0 | 0 | -0.96R | 1.45R | 2.29R |
| XAUUSD | PROFILE_B | 0 | 0 | -0.36R | 0.00R | 0.01R |
| BTCUSD | PROFILE_A | 0 | 0 | -0.09R | 1.32R | 1.39R |
| BTCUSD | PROFILE_A | 0 | 0 | -0.31R | 1.54R | 1.90R |
| BTCUSD | PROFILE_B | 0 | 0 | -0.68R | 0.55R | 0.55R |
| EURUSD | PROFILE_A | 0 | 0 | -0.86R | 2.80R | 4.24R |
| EURUSD | PROFILE_A | 0 | 0 | -0.77R | 2.49R | 3.65R |
| EURUSD | PROFILE_B | 0 | 0 | -0.21R | 3.38R | 3.38R |

## 3. Key Findings & Optimization Directives
- **Edge Flow Guardrails**: Session gating and daily loss boundaries protect capital during high-slippage off-hours.
- **70/30 Scale-Out**: Profile A locks in 1:2 R:R while leaving a risk-free 30% runner trailing behind structural pivots.
- **Thesis Invalidation**: Responding immediately to MTF structural breaks truncates adverse tail risk before full stop-out.
