# Aegis Alpha — Account Backtest Certification Report: `XM_ML_GOLD_P55`

**Audit Status**: 🟢 **CERTIFIED PASS**  
**Execution Horizon**: `2025-11-30 23:00` to `2026-11-30 14:15` (`1y`)  
**Account Baseline Capital**: `$3,000.00`  
**Report Generated**: `2026-11-30 14:16:09 UTC`  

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
| **Total Realized Net Profit** | **+$16,415.55** | > +$0.00 | 🟢 |
| **Account Return** | **+547.18%** | Positive Growth | 🟢 |
| **Total Closed Trades** | **567 trades** | > 100 sample | 🟢 |
| **Win Rate (Target 1 Hits)** | **52.03%** (295W / 272L) | > 50.0% | 🟢 |
| **Profit Factor** | **1.78** | > 1.20 | 🟢 |
| **Net Realized Expectancy (R)** | **+210.2 R** | > +50.0 R | 🟢 |
| **Payoff Ratio (Win/Loss)** | **1.65:1** | > 1.00:1 | 🟢 |
| **Max Peak-to-Trough Drawdown** | **-12.38%** (`-$1,541.05`) | < 15.0% | 🟢 |
| **Annualized Sharpe Ratio** | **4.14** | > 1.50 | 🟢 |
| **Deflated Sharpe Ratio (DSR)** | **1.000** | > 0.95 (95% statistical confidence) | 🟢 |

---

### 📅 Monthly Performance Breakdown
| Month | Trades | Win Rate | Net Gain (R) | Net P&L (USD) |
| :---: | :---: | :---: | :---: | :---: |
| 2025-12 | 17 | 58.8% | +9.0 R | $+685.61 |
| 2026-01 | 78 | 66.7% | +71.7 R | $+5,940.46 |
| 2026-02 | 48 | 54.2% | +16.9 R | $+1,353.87 |
| 2026-03 | 64 | 40.6% | +4.6 R | $+148.59 |
| 2026-04 | 41 | 39.0% | -2.5 R | $-247.26 |
| 2026-05 | 40 | 47.5% | +7.0 R | $+587.59 |
| 2026-06 | 62 | 59.7% | +33.0 R | $+2,448.82 |
| 2026-07 | 45 | 31.1% | -9.9 R | $-732.43 |
| 2026-08 | 38 | 78.9% | +60.4 R | $+4,655.65 |
| 2026-09 | 37 | 43.2% | +3.1 R | $+183.17 |
| 2026-10 | 48 | 39.6% | -5.0 R | $-323.47 |
| 2026-11 | 49 | 61.2% | +22.0 R | $+1,714.95 |

---

### 🔁 Walk-Forward Chronological Validation (2/2 Profitable — 🟢 ALL FOLDS PROFITABLE)
| Fold | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Sharpe |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Fold 1 (2025-12..2026-05) | 288 | 51.7% | 1.79 | +106.7 R | $+8,468.86 | -$1,391.54 | 4.19 |
| Fold 2 (2026-06..2026-11) | 279 | 52.3% | 1.78 | +103.5 R | $+7,946.69 | -$1,541.05 | 4.10 |

---

### 🔥 Spread & Slippage Stress Tests
| Scenario | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1.5x Spread + Slippage | 564 | 50.2% | 1.66 | +181.0 R | $+14,184.40 | -$1,515.84 | 🟢 PASS |
| 2.0x Spread + Slippage | 556 | 47.3% | 1.48 | +136.7 R | $+10,839.22 | -$1,803.79 | 🟢 PASS |
| 2.0x Friction + Drop Top 5% Wins | 543 | 46.0% | 1.30 | +87.5 R | $+6,685.83 | -$2,305.41 | 🟢 PASS |

---

### 🎲 Monte Carlo Bootstrap (5,000 Reshuffled Sequences)
| Metric | Value |
| :--- | :---: |
| **Profitable Sequences** | **100.00%** |
| **Account Ruin Risk (Equity <= $0)** | **0.00%** |
| **Median Peak-to-Trough DD (p50)** | **-$799.55** |
| **95th Percentile DD (p95)** | **-$1,201.86** |
| **99th Percentile DD (p99)** | **-$1,456.76** |
| **5th Percentile Min Equity** | **$2,515.49** |


---

### 💾 Telemetry & Companion Artifacts
- **Machine-Readable JSON**: [`/app/reports/backtests/xm_ml_gold_p55/backtest_xm_ml_gold_p55_20261130_141609.json`](file:///app/reports/backtests/xm_ml_gold_p55/backtest_xm_ml_gold_p55_20261130_141609.json)
- **Engine Core**: [`src/gold_trader/backtest/engine.py`](file:///home/mcpuser/MCP/gold-trading-system/src/gold_trader/backtest/engine.py)
