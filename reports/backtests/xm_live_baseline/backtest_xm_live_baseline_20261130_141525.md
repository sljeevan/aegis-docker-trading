# Aegis Alpha — Account Backtest Certification Report: `XM_LIVE_BASELINE`

**Audit Status**: 🟢 **CERTIFIED PASS**  
**Execution Horizon**: `2025-11-30 23:00` to `2026-11-30 14:15` (`1y`)  
**Account Baseline Capital**: `$3,000.00`  
**Report Generated**: `2026-11-30 14:15:25 UTC`  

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
| **Total Realized Net Profit** | **+$17,040.90** | > +$0.00 | 🟢 |
| **Account Return** | **+568.03%** | Positive Growth | 🟢 |
| **Total Closed Trades** | **611 trades** | > 100 sample | 🟢 |
| **Win Rate (Target 1 Hits)** | **51.23%** (313W / 298L) | > 50.0% | 🟢 |
| **Profit Factor** | **1.74** | > 1.20 | 🟢 |
| **Net Realized Expectancy (R)** | **+217.4 R** | > +50.0 R | 🟢 |
| **Payoff Ratio (Win/Loss)** | **1.66:1** | > 1.00:1 | 🟢 |
| **Max Peak-to-Trough Drawdown** | **-10.98%** (`-$1,625.65`) | < 15.0% | 🟢 |
| **Annualized Sharpe Ratio** | **3.97** | > 1.50 | 🟢 |
| **Deflated Sharpe Ratio (DSR)** | **1.000** | > 0.95 (95% statistical confidence) | 🟢 |

---

### 📅 Monthly Performance Breakdown
| Month | Trades | Win Rate | Net Gain (R) | Net P&L (USD) |
| :---: | :---: | :---: | :---: | :---: |
| 2025-12 | 17 | 58.8% | +9.0 R | $+685.61 |
| 2026-01 | 81 | 65.4% | +72.0 R | $+5,947.24 |
| 2026-02 | 49 | 53.1% | +15.9 R | $+1,265.35 |
| 2026-03 | 77 | 42.9% | +13.3 R | $+871.13 |
| 2026-04 | 44 | 36.4% | -4.8 R | $-392.09 |
| 2026-05 | 41 | 46.3% | +5.6 R | $+478.61 |
| 2026-06 | 66 | 59.1% | +34.4 R | $+2,543.28 |
| 2026-07 | 46 | 30.4% | -10.9 R | $-811.93 |
| 2026-08 | 43 | 74.4% | +61.1 R | $+4,708.89 |
| 2026-09 | 41 | 43.9% | +4.3 R | $+297.11 |
| 2026-10 | 54 | 42.6% | -1.4 R | $-39.10 |
| 2026-11 | 52 | 57.7% | +18.8 R | $+1,486.80 |

---

### 🔁 Walk-Forward Chronological Validation (2/2 Profitable — 🟢 ALL FOLDS PROFITABLE)
| Fold | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Sharpe |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Fold 1 (2025-12..2026-05) | 309 | 50.8% | 1.76 | +111.1 R | $+8,855.85 | -$1,225.83 | 4.02 |
| Fold 2 (2026-06..2026-11) | 302 | 51.7% | 1.73 | +106.3 R | $+8,185.05 | -$1,625.65 | 3.91 |

---

### 🔥 Spread & Slippage Stress Tests
| Scenario | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1.5x Spread + Slippage | 608 | 49.5% | 1.62 | +187.8 R | $+14,780.12 | -$1,601.86 | 🟢 PASS |
| 2.0x Spread + Slippage | 599 | 46.7% | 1.46 | +141.1 R | $+11,288.93 | -$1,735.31 | 🟢 PASS |
| 2.0x Friction + Drop Top 5% Wins | 585 | 45.5% | 1.28 | +88.7 R | $+6,858.42 | -$2,017.60 | 🟢 PASS |

---

### 🎲 Monte Carlo Bootstrap (5,000 Reshuffled Sequences)
| Metric | Value |
| :--- | :---: |
| **Profitable Sequences** | **100.00%** |
| **Account Ruin Risk (Equity <= $0)** | **0.00%** |
| **Median Peak-to-Trough DD (p50)** | **-$845.24** |
| **95th Percentile DD (p95)** | **-$1,295.01** |
| **99th Percentile DD (p99)** | **-$1,592.17** |
| **5th Percentile Min Equity** | **$2,483.92** |


---

### 💾 Telemetry & Companion Artifacts
- **Machine-Readable JSON**: [`/app/reports/backtests/xm_live_baseline/backtest_xm_live_baseline_20261130_141525.json`](file:///app/reports/backtests/xm_live_baseline/backtest_xm_live_baseline_20261130_141525.json)
- **Engine Core**: [`src/gold_trader/backtest/engine.py`](file:///home/mcpuser/MCP/gold-trading-system/src/gold_trader/backtest/engine.py)
