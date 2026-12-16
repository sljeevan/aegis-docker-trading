# Aegis Alpha — Account Backtest Certification Report: `XM_ML_GOLD_P50`

**Audit Status**: 🟢 **CERTIFIED PASS**  
**Execution Horizon**: `2025-11-30 23:00` to `2026-11-30 14:15` (`1y`)  
**Account Baseline Capital**: `$3,000.00`  
**Report Generated**: `2026-11-30 14:16:00 UTC`  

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
| **Total Realized Net Profit** | **+$17,069.33** | > +$0.00 | 🟢 |
| **Account Return** | **+568.98%** | Positive Growth | 🟢 |
| **Total Closed Trades** | **574 trades** | > 100 sample | 🟢 |
| **Win Rate (Target 1 Hits)** | **52.26%** (300W / 274L) | > 50.0% | 🟢 |
| **Profit Factor** | **1.81** | > 1.20 | 🟢 |
| **Net Realized Expectancy (R)** | **+218.9 R** | > +50.0 R | 🟢 |
| **Payoff Ratio (Win/Loss)** | **1.65:1** | > 1.00:1 | 🟢 |
| **Max Peak-to-Trough Drawdown** | **-10.57%** (`-$1,541.05`) | < 15.0% | 🟢 |
| **Annualized Sharpe Ratio** | **4.25** | > 1.50 | 🟢 |
| **Deflated Sharpe Ratio (DSR)** | **1.000** | > 0.95 (95% statistical confidence) | 🟢 |

---

### 📅 Monthly Performance Breakdown
| Month | Trades | Win Rate | Net Gain (R) | Net P&L (USD) |
| :---: | :---: | :---: | :---: | :---: |
| 2025-12 | 17 | 58.8% | +9.0 R | $+685.61 |
| 2026-01 | 78 | 66.7% | +71.7 R | $+5,940.46 |
| 2026-02 | 48 | 54.2% | +16.9 R | $+1,353.87 |
| 2026-03 | 68 | 42.6% | +11.0 R | $+602.83 |
| 2026-04 | 41 | 39.0% | -2.5 R | $-247.26 |
| 2026-05 | 40 | 47.5% | +7.0 R | $+587.59 |
| 2026-06 | 62 | 59.7% | +33.0 R | $+2,448.82 |
| 2026-07 | 45 | 31.1% | -9.9 R | $-732.43 |
| 2026-08 | 41 | 78.0% | +62.6 R | $+4,855.19 |
| 2026-09 | 37 | 43.2% | +3.1 R | $+183.17 |
| 2026-10 | 48 | 39.6% | -5.0 R | $-323.47 |
| 2026-11 | 49 | 61.2% | +22.0 R | $+1,714.95 |

---

### 🔁 Walk-Forward Chronological Validation (2/2 Profitable — 🟢 ALL FOLDS PROFITABLE)
| Fold | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Sharpe |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Fold 1 (2025-12..2026-05) | 292 | 52.0% | 1.83 | +113.1 R | $+8,923.10 | -$1,188.58 | 4.35 |
| Fold 2 (2026-06..2026-11) | 282 | 52.5% | 1.79 | +105.7 R | $+8,146.23 | -$1,541.05 | 4.15 |

---

### 🔥 Spread & Slippage Stress Tests
| Scenario | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1.5x Spread + Slippage | 571 | 50.4% | 1.68 | +189.6 R | $+14,833.81 | -$1,515.84 | 🟢 PASS |
| 2.0x Spread + Slippage | 563 | 47.6% | 1.50 | +145.3 R | $+11,484.36 | -$1,765.18 | 🟢 PASS |
| 2.0x Friction + Drop Top 5% Wins | 550 | 46.4% | 1.32 | +96.1 R | $+7,330.97 | -$1,863.04 | 🟢 PASS |

---

### 🎲 Monte Carlo Bootstrap (5,000 Reshuffled Sequences)
| Metric | Value |
| :--- | :---: |
| **Profitable Sequences** | **100.00%** |
| **Account Ruin Risk (Equity <= $0)** | **0.00%** |
| **Median Peak-to-Trough DD (p50)** | **-$791.74** |
| **95th Percentile DD (p95)** | **-$1,200.39** |
| **99th Percentile DD (p99)** | **-$1,464.02** |
| **5th Percentile Min Equity** | **$2,528.20** |


---

### 💾 Telemetry & Companion Artifacts
- **Machine-Readable JSON**: [`/app/reports/backtests/xm_ml_gold_p50/backtest_xm_ml_gold_p50_20261130_141600.json`](file:///app/reports/backtests/xm_ml_gold_p50/backtest_xm_ml_gold_p50_20261130_141600.json)
- **Engine Core**: [`src/gold_trader/backtest/engine.py`](file:///home/mcpuser/MCP/gold-trading-system/src/gold_trader/backtest/engine.py)
