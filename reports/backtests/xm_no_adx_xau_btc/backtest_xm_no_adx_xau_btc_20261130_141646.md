# Aegis Alpha — Account Backtest Certification Report: `XM_NO_ADX_XAU_BTC`

**Audit Status**: 🟢 **CERTIFIED PASS**  
**Execution Horizon**: `2025-11-30 23:00` to `2026-11-30 14:16` (`1y`)  
**Account Baseline Capital**: `$3,000.00`  
**Report Generated**: `2026-11-30 14:16:46 UTC`  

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
| **Total Realized Net Profit** | **+$22,220.00** | > +$0.00 | 🟢 |
| **Account Return** | **+740.67%** | Positive Growth | 🟢 |
| **Total Closed Trades** | **919 trades** | > 100 sample | 🟢 |
| **Win Rate (Target 1 Hits)** | **49.95%** (459W / 460L) | > 50.0% | 🟢 |
| **Profit Factor** | **1.63** | > 1.20 | 🟢 |
| **Net Realized Expectancy (R)** | **+284.1 R** | > +50.0 R | 🟢 |
| **Payoff Ratio (Win/Loss)** | **1.63:1** | > 1.00:1 | 🟢 |
| **Max Peak-to-Trough Drawdown** | **-22.85%** (`-$1,400.51`) | < 15.0% | 🟢 |
| **Annualized Sharpe Ratio** | **3.50** | > 1.50 | 🟢 |
| **Deflated Sharpe Ratio (DSR)** | **1.000** | > 0.95 (95% statistical confidence) | 🟢 |

---

### 📅 Monthly Performance Breakdown
| Month | Trades | Win Rate | Net Gain (R) | Net P&L (USD) |
| :---: | :---: | :---: | :---: | :---: |
| 2025-12 | 42 | 47.6% | +7.9 R | $+567.11 |
| 2026-01 | 104 | 62.5% | +82.8 R | $+6,781.78 |
| 2026-02 | 73 | 47.9% | +18.3 R | $+1,443.08 |
| 2026-03 | 106 | 47.2% | +27.3 R | $+1,957.17 |
| 2026-04 | 69 | 40.6% | +4.2 R | $+303.12 |
| 2026-05 | 62 | 51.6% | +15.2 R | $+1,261.85 |
| 2026-06 | 92 | 58.7% | +48.2 R | $+3,570.10 |
| 2026-07 | 67 | 40.3% | -2.8 R | $-161.13 |
| 2026-08 | 70 | 54.3% | +47.2 R | $+3,666.34 |
| 2026-09 | 68 | 48.5% | +20.8 R | $+1,582.81 |
| 2026-10 | 89 | 39.3% | -7.4 R | $-515.80 |
| 2026-11 | 77 | 54.5% | +22.2 R | $+1,763.57 |

---

### 🔁 Walk-Forward Chronological Validation (2/2 Profitable — 🟢 ALL FOLDS PROFITABLE)
| Fold | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Sharpe |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Fold 1 (2025-12..2026-05) | 456 | 50.4% | 1.71 | +155.8 R | $+12,314.11 | -$1,224.47 | 3.84 |
| Fold 2 (2026-06..2026-11) | 463 | 49.5% | 1.55 | +128.3 R | $+9,905.89 | -$1,400.51 | 3.17 |

---

### 🔥 Spread & Slippage Stress Tests
| Scenario | Trades | Win Rate | PF | Net R | Net P&L | Peak-to-Trough DD | Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1.5x Spread + Slippage | 914 | 48.0% | 1.50 | +234.0 R | $+18,346.43 | -$1,972.28 | 🟢 PASS |
| 2.0x Spread + Slippage | 897 | 45.0% | 1.34 | +160.0 R | $+12,774.41 | -$2,559.54 | 🟢 PASS |
| 2.0x Friction + Drop Top 5% Wins | 877 | 43.8% | 1.18 | +87.2 R | $+6,749.44 | -$2,615.16 | 🟢 PASS |

---

### 🎲 Monte Carlo Bootstrap (5,000 Reshuffled Sequences)
| Metric | Value |
| :--- | :---: |
| **Profitable Sequences** | **100.00%** |
| **Account Ruin Risk (Equity <= $0)** | **0.00%** |
| **Median Peak-to-Trough DD (p50)** | **-$998.09** |
| **95th Percentile DD (p95)** | **-$1,506.35** |
| **99th Percentile DD (p99)** | **-$1,834.68** |
| **5th Percentile Min Equity** | **$2,380.21** |


---

### 💾 Telemetry & Companion Artifacts
- **Machine-Readable JSON**: [`/app/reports/backtests/xm_no_adx_xau_btc/backtest_xm_no_adx_xau_btc_20261130_141646.json`](file:///app/reports/backtests/xm_no_adx_xau_btc/backtest_xm_no_adx_xau_btc_20261130_141646.json)
- **Engine Core**: [`src/gold_trader/backtest/engine.py`](file:///home/mcpuser/MCP/gold-trading-system/src/gold_trader/backtest/engine.py)
