# Aegis Alpha — Account Backtest Certification Report: `XM_ML_GOLD_ALLREG_P45`

**Audit Status**: 🟢 **CERTIFIED PASS**  
**Execution Horizon**: `2025-11-30 23:00` to `2026-11-30 14:15` (`1y`)  
**Account Baseline Capital**: `$3,000.00`  
**Report Generated**: `2026-11-30 14:15:44 UTC`  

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
| **Total Realized Net Profit** | **+$16,348.66** | > +$0.00 | 🟢 |
| **Account Return** | **+544.96%** | Positive Growth | 🟢 |
| **Total Closed Trades** | **596 trades** | > 100 sample | 🟢 |
| **Win Rate (Target 1 Hits)** | **51.01%** (304W / 292L) | > 50.0% | 🟢 |
| **Profit Factor** | **1.73** | > 1.20 | 🟢 |
| **Net Realized Expectancy (R)** | **+208.2 R** | > +50.0 R | 🟢 |
| **Payoff Ratio (Win/Loss)** | **1.66:1** | > 1.00:1 | 🟢 |
| **Max Peak-to-Trough Drawdown** | **-12.37%** (`-$1,818.00`) | < 15.0% | 🟢 |
| **Annualized Sharpe Ratio** | **3.89** | > 1.50 | 🟢 |
| **Deflated Sharpe Ratio (DSR)** | **1.000** | > 0.95 (95% statistical confidence) | 🟢 |

---

### 📅 Monthly Performance Breakdown
| Month | Trades | Win Rate | Net Gain (R) | Net P&L (USD) |
| :---: | :---: | :---: | :---: | :---: |
| 2025-12 | 17 | 58.8% | +9.0 R | $+685.61 |
| 2026-01 | 79 | 65.8% | +71.5 R | $+5,883.91 |
| 2026-02 | 49 | 53.1% | +15.9 R | $+1,265.35 |
| 2026-03 | 75 | 42.7% | +11.7 R | $+806.96 |
| 2026-04 | 43 | 34.9% | -6.0 R | $-504.20 |
| 2026-05 | 38 | 47.4% | +6.1 R | $+489.42 |
| 2026-06 | 66 | 57.6% | +32.2 R | $+2,391.50 |
| 2026-07 | 42 | 28.6% | -13.1 R | $-981.01 |
| 2026-08 | 43 | 74.4% | +61.1 R | $+4,708.89 |
| 2026-09 | 38 | 42.1% | +2.5 R | $+168.43 |
| 2026-10 | 54 | 42.6% | -1.4 R | $-53.00 |
| 2026-11 | 52 | 57.7% | +18.8 R | $+1,486.80 |

---

### 🔁 Walk-Forward Chronological Validation (2/2 Profitable — 🟢 ALL FOLDS PROFITABLE)
| Fold | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Sharpe |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Fold 1 (2025-12..2026-05) | 301 | 50.8% | 1.76 | +108.2 R | $+8,627.05 | -$1,290.00 | 4.02 |
| Fold 2 (2026-06..2026-11) | 295 | 51.2% | 1.70 | +100.0 R | $+7,721.61 | -$1,818.00 | 3.76 |

---

### 🔥 Spread & Slippage Stress Tests
| Scenario | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1.5x Spread + Slippage | 593 | 49.2% | 1.61 | +178.8 R | $+14,093.66 | -$1,794.16 | 🟢 PASS |
| 2.0x Spread + Slippage | 584 | 46.4% | 1.44 | +132.2 R | $+10,611.62 | -$1,890.28 | 🟢 PASS |
| 2.0x Friction + Drop Top 5% Wins | 571 | 45.2% | 1.27 | +82.3 R | $+6,431.26 | -$2,100.91 | 🟢 PASS |

---

### 🎲 Monte Carlo Bootstrap (5,000 Reshuffled Sequences)
| Metric | Value |
| :--- | :---: |
| **Profitable Sequences** | **100.00%** |
| **Account Ruin Risk (Equity <= $0)** | **0.00%** |
| **Median Peak-to-Trough DD (p50)** | **-$847.79** |
| **95th Percentile DD (p95)** | **-$1,302.89** |
| **99th Percentile DD (p99)** | **-$1,584.48** |
| **5th Percentile Min Equity** | **$2,462.90** |


---

### 💾 Telemetry & Companion Artifacts
- **Machine-Readable JSON**: [`/app/reports/backtests/xm_ml_gold_allreg_p45/backtest_xm_ml_gold_allreg_p45_20261130_141544.json`](file:///app/reports/backtests/xm_ml_gold_allreg_p45/backtest_xm_ml_gold_allreg_p45_20261130_141544.json)
- **Engine Core**: [`src/gold_trader/backtest/engine.py`](file:///home/mcpuser/MCP/gold-trading-system/src/gold_trader/backtest/engine.py)
