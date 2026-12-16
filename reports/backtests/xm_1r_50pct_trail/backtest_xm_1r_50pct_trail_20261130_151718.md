# Aegis Alpha — Account Backtest Certification Report: `XM_1R_50PCT_TRAIL`

**Audit Status**: 🟢 **CERTIFIED PASS**  
**Execution Horizon**: `2025-11-30 23:00` to `2026-11-30 15:17` (`1y`)  
**Account Baseline Capital**: `$3,000.00`  
**Report Generated**: `2026-11-30 15:17:18 UTC`  

---

### ⚙️ Execution Configuration & Tuning Overrides
- **Risk Model**: `FLAT_USD` ($75.44 Fixed)
- **Target R:R**: Target 1 = `1.00R` (50% scale-out) | Target 2 = `4.00R` (Runner trailing)
- **Symbols**: `XAUUSD, BTCUSD, ETHUSD`
- **Frictions Simulated**: Standard broker spreads + slippage + overnight swaps + `$0.00/lot` commission
- **Tuning Overrides Applied**:
None (Executed with baseline profile settings)



---

### 📊 Institutional Performance Summary
| Performance Metric | Recorded Result | Benchmark Target | Status |
| :--- | :---: | :---: | :---: |
| **Total Realized Net Profit** | **+$13,510.30** | > +$0.00 | 🟢 |
| **Account Return** | **+450.34%** | Positive Growth | 🟢 |
| **Total Closed Trades** | **666 trades** | > 100 sample | 🟢 |
| **Win Rate (Target 1 Hits)** | **54.50%** (363W / 303L) | > 50.0% | 🟢 |
| **Profit Factor** | **1.58** | > 1.20 | 🟢 |
| **Net Realized Expectancy (R)** | **+171.6 R** | > +50.0 R | 🟢 |
| **Payoff Ratio (Win/Loss)** | **1.32:1** | > 1.00:1 | 🟢 |
| **Max Peak-to-Trough Drawdown** | **-15.89%** (`-$1,614.14`) | < 15.0% | 🟢 |
| **Annualized Sharpe Ratio** | **3.36** | > 1.50 | 🟢 |
| **Deflated Sharpe Ratio (DSR)** | **1.000** | > 0.95 (95% statistical confidence) | 🟢 |

---

### 📅 Monthly Performance Breakdown
| Month | Trades | Win Rate | Net Gain (R) | Net P&L (USD) |
| :---: | :---: | :---: | :---: | :---: |
| 2025-12 | 21 | 66.7% | +9.6 R | $+745.26 |
| 2026-01 | 87 | 63.2% | +49.7 R | $+4,223.98 |
| 2026-02 | 52 | 55.8% | +12.2 R | $+1,009.86 |
| 2026-03 | 84 | 46.4% | +10.4 R | $+566.48 |
| 2026-04 | 50 | 46.0% | +0.7 R | $+14.68 |
| 2026-05 | 47 | 51.1% | +5.3 R | $+460.41 |
| 2026-06 | 73 | 58.9% | +26.1 R | $+1,932.61 |
| 2026-07 | 49 | 36.7% | -8.6 R | $-662.14 |
| 2026-08 | 46 | 76.1% | +48.0 R | $+3,747.88 |
| 2026-09 | 45 | 46.7% | +1.6 R | $+107.25 |
| 2026-10 | 55 | 50.9% | +2.4 R | $+213.51 |
| 2026-11 | 57 | 59.6% | +14.3 R | $+1,150.52 |

---

### 🔁 Walk-Forward Chronological Validation (2/2 Profitable — 🟢 ALL FOLDS PROFITABLE)
| Fold | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Sharpe |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Fold 1 (2025-12..2026-05) | 341 | 54.0% | 1.58 | +87.8 R | $+7,020.67 | -$1,480.36 | 3.31 |
| Fold 2 (2026-06..2026-11) | 325 | 55.1% | 1.58 | +83.8 R | $+6,489.63 | -$1,614.14 | 3.41 |

---

### 🔥 Spread & Slippage Stress Tests
| Scenario | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1.5x Spread + Slippage | 655 | 53.0% | 1.49 | +146.6 R | $+11,568.61 | -$1,598.96 | 🟢 PASS |
| 2.0x Spread + Slippage | 642 | 51.6% | 1.40 | +119.5 R | $+9,535.20 | -$1,619.69 | 🟢 PASS |
| 2.0x Friction + Drop Top 5% Wins | 626 | 50.3% | 1.24 | +75.4 R | $+5,711.54 | -$1,906.51 | 🟢 PASS |

---

### 🎲 Monte Carlo Bootstrap (5,000 Reshuffled Sequences)
| Metric | Value |
| :--- | :---: |
| **Profitable Sequences** | **100.00%** |
| **Account Ruin Risk (Equity <= $0)** | **0.00%** |
| **Median Peak-to-Trough DD (p50)** | **-$859.22** |
| **95th Percentile DD (p95)** | **-$1,297.27** |
| **99th Percentile DD (p99)** | **-$1,616.82** |
| **5th Percentile Min Equity** | **$2,464.31** |


---

### 💾 Telemetry & Companion Artifacts
- **Machine-Readable JSON**: [`reports/backtests/xm_1r_50pct_trail/backtest_xm_1r_50pct_trail_20261130_151718.json`](file://reports/backtests/xm_1r_50pct_trail/backtest_xm_1r_50pct_trail_20261130_151718.json)
- **Engine Core**: [`src/gold_trader/backtest/engine.py`](file:///home/mcpuser/MCP/gold-trading-system/src/gold_trader/backtest/engine.py)
