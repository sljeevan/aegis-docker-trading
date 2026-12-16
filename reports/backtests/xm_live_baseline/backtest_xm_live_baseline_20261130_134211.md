# Aegis Alpha — Account Backtest Certification Report: `XM_LIVE_BASELINE`

**Audit Status**: 🟢 **CERTIFIED PASS**  
**Execution Horizon**: `2025-11-30 23:00` to `2026-11-30 13:32` (`1y`)  
**Account Baseline Capital**: `$1,000.00`  
**Report Generated**: `2026-11-30 13:42:11 UTC`  

---

### ⚙️ Execution Configuration & Tuning Overrides
- **Risk Model**: `FLAT_USD` ($75.44 Fixed)
- **Target R:R**: Target 1 = `1.25R` (50% scale-out) | Target 2 = `4.00R` (Runner trailing)
- **Symbols**: `XAUUSD`
- **Frictions Simulated**: Standard broker spreads + slippage + overnight swaps + `$0.00/lot` commission
- **Tuning Overrides Applied**:
None (Executed with baseline profile settings)



---

### 📊 Institutional Performance Summary
| Performance Metric | Recorded Result | Benchmark Target | Status |
| :--- | :---: | :---: | :---: |
| **Total Realized Net Profit** | **+$7,304.49** | > +$0.00 | 🟢 |
| **Account Return** | **+730.45%** | Positive Growth | 🟢 |
| **Total Closed Trades** | **186 trades** | > 100 sample | 🟢 |
| **Win Rate (Target 1 Hits)** | **55.91%** (104W / 82L) | > 50.0% | 🟢 |
| **Profit Factor** | **2.16** | > 1.20 | 🟢 |
| **Net Realized Expectancy (R)** | **+89.2 R** | > +50.0 R | 🟢 |
| **Payoff Ratio (Win/Loss)** | **1.70:1** | > 1.00:1 | 🟢 |
| **Max Peak-to-Trough Drawdown** | **-0.00%** (`-$0.00`) | < 15.0% | 🟢 |
| **Annualized Sharpe Ratio** | **5.56** | > 1.50 | 🟢 |
| **Deflated Sharpe Ratio (DSR)** | **1.000** | > 0.95 (95% statistical confidence) | 🟢 |

---

### 📅 Monthly Performance Breakdown
| Month | Trades | Win Rate | Net Gain (R) | Net P&L (USD) |
| :---: | :---: | :---: | :---: | :---: |
| 2025-12 | 6 | 83.3% | +8.6 R | $+658.90 |
| 2026-01 | 16 | 62.5% | +12.1 R | $+1,351.35 |
| 2026-02 | 5 | 60.0% | +1.9 R | $+267.45 |
| 2026-03 | 31 | 51.6% | +18.9 R | $+1,271.82 |
| 2026-04 | 9 | 44.4% | +1.9 R | $+121.53 |
| 2026-05 | 11 | 45.5% | +0.9 R | $+120.09 |
| 2026-06 | 18 | 72.2% | +14.0 R | $+998.63 |
| 2026-07 | 18 | 33.3% | -1.1 R | $-68.72 |
| 2026-08 | 19 | 73.7% | +17.1 R | $+1,370.77 |
| 2026-09 | 17 | 58.8% | +8.5 R | $+615.23 |
| 2026-10 | 15 | 40.0% | -1.0 R | $-28.51 |
| 2026-11 | 21 | 57.1% | +7.5 R | $+625.95 |


---

### 💾 Telemetry & Companion Artifacts
- **Machine-Readable JSON**: [`reports/backtests/xm_live_baseline/backtest_xm_live_baseline_20261130_134211.json`](file://reports/backtests/xm_live_baseline/backtest_xm_live_baseline_20261130_134211.json)
- **Engine Core**: [`src/gold_trader/backtest/engine.py`](file:///home/mcpuser/MCP/gold-trading-system/src/gold_trader/backtest/engine.py)
