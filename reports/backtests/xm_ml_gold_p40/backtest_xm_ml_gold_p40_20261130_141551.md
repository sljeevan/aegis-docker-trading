# Aegis Alpha — Account Backtest Certification Report: `XM_ML_GOLD_P40`

**Audit Status**: 🟢 **CERTIFIED PASS**  
**Execution Horizon**: `2025-11-30 23:00` to `2026-11-30 14:15` (`1y`)  
**Account Baseline Capital**: `$3,000.00`  
**Report Generated**: `2026-11-30 14:15:51 UTC`  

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
| **Total Realized Net Profit** | **+$16,629.64** | > +$0.00 | 🟢 |
| **Account Return** | **+554.32%** | Positive Growth | 🟢 |
| **Total Closed Trades** | **628 trades** | > 100 sample | 🟢 |
| **Win Rate (Target 1 Hits)** | **50.64%** (318W / 310L) | > 50.0% | 🟢 |
| **Profit Factor** | **1.70** | > 1.20 | 🟢 |
| **Net Realized Expectancy (R)** | **+212.6 R** | > +50.0 R | 🟢 |
| **Payoff Ratio (Win/Loss)** | **1.65:1** | > 1.00:1 | 🟢 |
| **Max Peak-to-Trough Drawdown** | **-12.55%** (`-$1,398.76`) | < 15.0% | 🟢 |
| **Annualized Sharpe Ratio** | **3.78** | > 1.50 | 🟢 |
| **Deflated Sharpe Ratio (DSR)** | **1.000** | > 0.95 (95% statistical confidence) | 🟢 |

---

### 📅 Monthly Performance Breakdown
| Month | Trades | Win Rate | Net Gain (R) | Net P&L (USD) |
| :---: | :---: | :---: | :---: | :---: |
| 2025-12 | 19 | 52.6% | +7.0 R | $+515.97 |
| 2026-01 | 82 | 64.6% | +71.0 R | $+5,872.27 |
| 2026-02 | 52 | 50.0% | +12.9 R | $+1,052.37 |
| 2026-03 | 78 | 42.3% | +12.3 R | $+774.49 |
| 2026-04 | 47 | 40.4% | -0.4 R | $-78.41 |
| 2026-05 | 42 | 45.2% | +4.6 R | $+389.64 |
| 2026-06 | 66 | 59.1% | +34.4 R | $+2,543.28 |
| 2026-07 | 48 | 33.3% | -8.0 R | $-585.04 |
| 2026-08 | 45 | 71.1% | +59.0 R | $+4,557.57 |
| 2026-09 | 42 | 42.9% | +3.3 R | $+213.09 |
| 2026-10 | 55 | 41.8% | -2.4 R | $-112.39 |
| 2026-11 | 52 | 57.7% | +18.8 R | $+1,486.80 |

---

### 🔁 Walk-Forward Chronological Validation (2/2 Profitable — 🟢 ALL FOLDS PROFITABLE)
| Fold | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Sharpe |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Fold 1 (2025-12..2026-05) | 320 | 50.0% | 1.69 | +107.4 R | $+8,526.33 | -$1,360.47 | 3.77 |
| Fold 2 (2026-06..2026-11) | 308 | 51.3% | 1.70 | +105.2 R | $+8,103.31 | -$1,398.76 | 3.80 |

---

### 🔥 Spread & Slippage Stress Tests
| Scenario | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1.5x Spread + Slippage | 624 | 49.0% | 1.59 | +184.0 R | $+14,440.19 | -$1,377.37 | 🟢 PASS |
| 2.0x Spread + Slippage | 615 | 46.3% | 1.43 | +137.1 R | $+10,942.06 | -$1,869.90 | 🟢 PASS |
| 2.0x Friction + Drop Top 5% Wins | 601 | 45.1% | 1.26 | +84.7 R | $+6,511.55 | -$2,031.29 | 🟢 PASS |

---

### 🎲 Monte Carlo Bootstrap (5,000 Reshuffled Sequences)
| Metric | Value |
| :--- | :---: |
| **Profitable Sequences** | **100.00%** |
| **Account Ruin Risk (Equity <= $0)** | **0.00%** |
| **Median Peak-to-Trough DD (p50)** | **-$877.90** |
| **95th Percentile DD (p95)** | **-$1,344.95** |
| **99th Percentile DD (p99)** | **-$1,649.04** |
| **5th Percentile Min Equity** | **$2,445.20** |


---

### 💾 Telemetry & Companion Artifacts
- **Machine-Readable JSON**: [`/app/reports/backtests/xm_ml_gold_p40/backtest_xm_ml_gold_p40_20261130_141551.json`](file:///app/reports/backtests/xm_ml_gold_p40/backtest_xm_ml_gold_p40_20261130_141551.json)
- **Engine Core**: [`src/gold_trader/backtest/engine.py`](file:///home/mcpuser/MCP/gold-trading-system/src/gold_trader/backtest/engine.py)
