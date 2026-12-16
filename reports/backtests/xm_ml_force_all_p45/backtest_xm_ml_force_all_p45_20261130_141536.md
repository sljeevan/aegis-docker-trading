# Aegis Alpha — Account Backtest Certification Report: `XM_ML_FORCE_ALL_P45`

**Audit Status**: 🟢 **CERTIFIED PASS**  
**Execution Horizon**: `2025-11-30 23:00` to `2026-11-30 14:15` (`1y`)  
**Account Baseline Capital**: `$3,000.00`  
**Report Generated**: `2026-11-30 14:15:36 UTC`  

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
| **Total Realized Net Profit** | **+$16,298.33** | > +$0.00 | 🟢 |
| **Account Return** | **+543.28%** | Positive Growth | 🟢 |
| **Total Closed Trades** | **566 trades** | > 100 sample | 🟢 |
| **Win Rate (Target 1 Hits)** | **51.41%** (291W / 275L) | > 50.0% | 🟢 |
| **Profit Factor** | **1.77** | > 1.20 | 🟢 |
| **Net Realized Expectancy (R)** | **+207.7 R** | > +50.0 R | 🟢 |
| **Payoff Ratio (Win/Loss)** | **1.67:1** | > 1.00:1 | 🟢 |
| **Max Peak-to-Trough Drawdown** | **-11.13%** (`-$1,586.39`) | < 15.0% | 🟢 |
| **Annualized Sharpe Ratio** | **4.06** | > 1.50 | 🟢 |
| **Deflated Sharpe Ratio (DSR)** | **1.000** | > 0.95 (95% statistical confidence) | 🟢 |

---

### 📅 Monthly Performance Breakdown
| Month | Trades | Win Rate | Net Gain (R) | Net P&L (USD) |
| :---: | :---: | :---: | :---: | :---: |
| 2025-12 | 16 | 62.5% | +10.0 R | $+761.81 |
| 2026-01 | 75 | 68.0% | +72.9 R | $+5,981.03 |
| 2026-02 | 46 | 52.2% | +14.4 R | $+1,149.33 |
| 2026-03 | 72 | 43.1% | +12.7 R | $+880.41 |
| 2026-04 | 39 | 35.9% | -4.1 R | $-358.42 |
| 2026-05 | 35 | 45.7% | +4.4 R | $+359.66 |
| 2026-06 | 62 | 58.1% | +30.7 R | $+2,285.67 |
| 2026-07 | 41 | 29.3% | -12.0 R | $-902.39 |
| 2026-08 | 43 | 74.4% | +61.1 R | $+4,708.89 |
| 2026-09 | 34 | 44.1% | +3.9 R | $+276.34 |
| 2026-10 | 52 | 40.4% | -3.7 R | $-230.76 |
| 2026-11 | 51 | 56.9% | +17.5 R | $+1,386.76 |

---

### 🔁 Walk-Forward Chronological Validation (2/2 Profitable — 🟢 ALL FOLDS PROFITABLE)
| Fold | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Sharpe |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Fold 1 (2025-12..2026-05) | 283 | 51.6% | 1.83 | +110.2 R | $+8,773.82 | -$1,254.10 | 4.32 |
| Fold 2 (2026-06..2026-11) | 283 | 51.2% | 1.71 | +97.4 R | $+7,524.51 | -$1,586.39 | 3.81 |

---

### 🔥 Spread & Slippage Stress Tests
| Scenario | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1.5x Spread + Slippage | 559 | 50.1% | 1.68 | +184.9 R | $+14,544.39 | -$1,561.89 | 🟢 PASS |
| 2.0x Spread + Slippage | 550 | 47.5% | 1.51 | +143.4 R | $+11,444.99 | -$1,657.51 | 🟢 PASS |
| 2.0x Friction + Drop Top 5% Wins | 537 | 46.2% | 1.33 | +93.5 R | $+7,264.63 | -$1,746.52 | 🟢 PASS |

---

### 🎲 Monte Carlo Bootstrap (5,000 Reshuffled Sequences)
| Metric | Value |
| :--- | :---: |
| **Profitable Sequences** | **100.00%** |
| **Account Ruin Risk (Equity <= $0)** | **0.00%** |
| **Median Peak-to-Trough DD (p50)** | **-$818.86** |
| **95th Percentile DD (p95)** | **-$1,247.89** |
| **99th Percentile DD (p99)** | **-$1,509.64** |
| **5th Percentile Min Equity** | **$2,477.80** |


---

### 💾 Telemetry & Companion Artifacts
- **Machine-Readable JSON**: [`/app/reports/backtests/xm_ml_force_all_p45/backtest_xm_ml_force_all_p45_20261130_141536.json`](file:///app/reports/backtests/xm_ml_force_all_p45/backtest_xm_ml_force_all_p45_20261130_141536.json)
- **Engine Core**: [`src/gold_trader/backtest/engine.py`](file:///home/mcpuser/MCP/gold-trading-system/src/gold_trader/backtest/engine.py)
