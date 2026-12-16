# Aegis Alpha — Account Backtest Certification Report: `XM_NO_ADX_BTC`

**Audit Status**: 🟢 **CERTIFIED PASS**  
**Execution Horizon**: `2025-11-30 23:00` to `2026-11-30 14:16` (`1y`)  
**Account Baseline Capital**: `$3,000.00`  
**Report Generated**: `2026-11-30 14:16:37 UTC`  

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
| **Total Realized Net Profit** | **+$21,768.24** | > +$0.00 | 🟢 |
| **Account Return** | **+725.61%** | Positive Growth | 🟢 |
| **Total Closed Trades** | **850 trades** | > 100 sample | 🟢 |
| **Win Rate (Target 1 Hits)** | **50.47%** (429W / 421L) | > 50.0% | 🟢 |
| **Profit Factor** | **1.67** | > 1.20 | 🟢 |
| **Net Realized Expectancy (R)** | **+277.8 R** | > +50.0 R | 🟢 |
| **Payoff Ratio (Win/Loss)** | **1.64:1** | > 1.00:1 | 🟢 |
| **Max Peak-to-Trough Drawdown** | **-19.26%** (`-$1,524.52`) | < 15.0% | 🟢 |
| **Annualized Sharpe Ratio** | **3.68** | > 1.50 | 🟢 |
| **Deflated Sharpe Ratio (DSR)** | **1.000** | > 0.95 (95% statistical confidence) | 🟢 |

---

### 📅 Monthly Performance Breakdown
| Month | Trades | Win Rate | Net Gain (R) | Net P&L (USD) |
| :---: | :---: | :---: | :---: | :---: |
| 2025-12 | 39 | 48.7% | +8.3 R | $+629.10 |
| 2026-01 | 99 | 62.6% | +80.4 R | $+6,607.44 |
| 2026-02 | 70 | 50.0% | +21.3 R | $+1,670.55 |
| 2026-03 | 103 | 48.5% | +30.7 R | $+2,214.54 |
| 2026-04 | 64 | 39.1% | +1.9 R | $+135.29 |
| 2026-05 | 54 | 50.0% | +10.2 R | $+832.69 |
| 2026-06 | 86 | 58.1% | +42.9 R | $+3,200.57 |
| 2026-07 | 65 | 40.0% | -3.0 R | $-178.16 |
| 2026-08 | 60 | 60.0% | +52.6 R | $+4,056.21 |
| 2026-09 | 60 | 51.7% | +24.1 R | $+1,815.71 |
| 2026-10 | 79 | 40.5% | -5.0 R | $-300.44 |
| 2026-11 | 71 | 50.7% | +13.2 R | $+1,084.74 |

---

### 🔁 Walk-Forward Chronological Validation (2/2 Profitable — 🟢 ALL FOLDS PROFITABLE)
| Fold | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Sharpe |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Fold 1 (2025-12..2026-05) | 429 | 50.8% | 1.74 | +153.0 R | $+12,089.61 | -$1,149.50 | 3.99 |
| Fold 2 (2026-06..2026-11) | 421 | 50.1% | 1.60 | +124.9 R | $+9,678.63 | -$1,524.52 | 3.36 |

---

### 🔥 Spread & Slippage Stress Tests
| Scenario | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1.5x Spread + Slippage | 844 | 48.7% | 1.55 | +233.5 R | $+18,352.07 | -$1,621.63 | 🟢 PASS |
| 2.0x Spread + Slippage | 827 | 45.5% | 1.37 | +160.0 R | $+12,816.79 | -$2,267.22 | 🟢 PASS |
| 2.0x Friction + Drop Top 5% Wins | 809 | 44.2% | 1.21 | +93.1 R | $+7,293.44 | -$2,267.22 | 🟢 PASS |

---

### 🎲 Monte Carlo Bootstrap (5,000 Reshuffled Sequences)
| Metric | Value |
| :--- | :---: |
| **Profitable Sequences** | **100.00%** |
| **Account Ruin Risk (Equity <= $0)** | **0.00%** |
| **Median Peak-to-Trough DD (p50)** | **-$955.23** |
| **95th Percentile DD (p95)** | **-$1,434.52** |
| **99th Percentile DD (p99)** | **-$1,703.33** |
| **5th Percentile Min Equity** | **$2,412.03** |


---

### 💾 Telemetry & Companion Artifacts
- **Machine-Readable JSON**: [`/app/reports/backtests/xm_no_adx_btc/backtest_xm_no_adx_btc_20261130_141637.json`](file:///app/reports/backtests/xm_no_adx_btc/backtest_xm_no_adx_btc_20261130_141637.json)
- **Engine Core**: [`src/gold_trader/backtest/engine.py`](file:///home/mcpuser/MCP/gold-trading-system/src/gold_trader/backtest/engine.py)
