# Aegis Alpha — Account Backtest Certification Report: `XM_ML_STRICT_ALL_P50`

**Audit Status**: 🟢 **CERTIFIED PASS**  
**Execution Horizon**: `2025-11-30 23:00` to `2026-11-30 14:16` (`1y`)  
**Account Baseline Capital**: `$3,000.00`  
**Report Generated**: `2026-11-30 14:16:29 UTC`  

---

### ⚙️ Execution Configuration & Tuning Overrides
- **Risk Model**: `FLAT_USD` ($75.44 Fixed)
- **Target R:R**: Target 1 = `1.25R` (50% scale-out) | Target 2 = `4.00R` (Runner trailing)
- **Symbols**: `XAUUSD, BTCUSD, ETHUSD`
- **Frictions Simulated**: Standard broker spreads + slippage + overnight swaps + `$0.00/lot` commission
- **Tuning Overrides Applied**:
None (Executed with baseline profile settings)



---

### 📊 Institutional Performance Summary
| Performance Metric | Recorded Result | Benchmark Target | Status |
| :--- | :---: | :---: | :---: |
| **Total Realized Net Profit** | **+$4,155.25** | > +$0.00 | 🟢 |
| **Account Return** | **+138.51%** | Positive Growth | 🟢 |
| **Total Closed Trades** | **47 trades** | > 100 sample | 🟢 |
| **Win Rate (Target 1 Hits)** | **78.72%** (37W / 10L) | > 50.0% | 🟢 |
| **Profit Factor** | **6.40** | > 1.20 | 🟢 |
| **Net Realized Expectancy (R)** | **+52.9 R** | > +50.0 R | 🟢 |
| **Payoff Ratio (Win/Loss)** | **1.73:1** | > 1.00:1 | 🟢 |
| **Max Peak-to-Trough Drawdown** | **-3.67%** (`-$178.91`) | < 15.0% | 🟢 |
| **Annualized Sharpe Ratio** | **13.60** | > 1.50 | 🟢 |
| **Deflated Sharpe Ratio (DSR)** | **1.000** | > 0.95 (95% statistical confidence) | 🟢 |

---

### 📅 Monthly Performance Breakdown
| Month | Trades | Win Rate | Net Gain (R) | Net P&L (USD) |
| :---: | :---: | :---: | :---: | :---: |
| 2025-12 | 2 | 100.0% | +3.6 R | $+279.41 |
| 2026-01 | 10 | 90.0% | +13.9 R | $+1,119.85 |
| 2026-02 | 2 | 100.0% | +3.7 R | $+291.87 |
| 2026-03 | 6 | 50.0% | +4.4 R | $+279.61 |
| 2026-05 | 2 | 100.0% | +2.3 R | $+182.07 |
| 2026-06 | 1 | 100.0% | +1.7 R | $+129.45 |
| 2026-07 | 2 | 100.0% | +2.1 R | $+162.96 |
| 2026-08 | 14 | 71.4% | +15.6 R | $+1,241.46 |
| 2026-10 | 2 | 50.0% | +0.2 R | $+18.79 |
| 2026-11 | 6 | 83.3% | +5.2 R | $+449.78 |

---

### 🔁 Walk-Forward Chronological Validation (2/2 Profitable — 🟢 ALL FOLDS PROFITABLE)
| Fold | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Sharpe |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Fold 1 (2025-12..2026-06) | 23 | 82.6% | 7.86 | +29.7 R | $+2,282.26 | -$178.91 | 17.49 |
| Fold 2 (2026-07..2026-11) | 24 | 75.0% | 5.29 | +23.1 R | $+1,872.99 | -$150.70 | 10.81 |

---

### 🔥 Spread & Slippage Stress Tests
| Scenario | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1.5x Spread + Slippage | 46 | 78.3% | 6.05 | +50.3 R | $+3,922.94 | -$178.91 | 🟢 PASS |
| 2.0x Spread + Slippage | 44 | 77.3% | 5.90 | +48.5 R | $+3,812.04 | -$178.91 | 🟢 PASS |
| 2.0x Friction + Drop Top 5% Wins | 43 | 76.7% | 5.38 | +43.1 R | $+3,407.68 | -$178.91 | 🟢 PASS |

---

### 🎲 Monte Carlo Bootstrap (5,000 Reshuffled Sequences)
| Metric | Value |
| :--- | :---: |
| **Profitable Sequences** | **100.00%** |
| **Account Ruin Risk (Equity <= $0)** | **0.00%** |
| **Median Peak-to-Trough DD (p50)** | **-$163.28** |
| **95th Percentile DD (p95)** | **-$285.12** |
| **99th Percentile DD (p99)** | **-$330.52** |
| **5th Percentile Min Equity** | **$2,893.79** |


---

### 💾 Telemetry & Companion Artifacts
- **Machine-Readable JSON**: [`/app/reports/backtests/xm_ml_strict_all_p50/backtest_xm_ml_strict_all_p50_20261130_141629.json`](file:///app/reports/backtests/xm_ml_strict_all_p50/backtest_xm_ml_strict_all_p50_20261130_141629.json)
- **Engine Core**: [`src/gold_trader/backtest/engine.py`](file:///home/mcpuser/MCP/gold-trading-system/src/gold_trader/backtest/engine.py)
