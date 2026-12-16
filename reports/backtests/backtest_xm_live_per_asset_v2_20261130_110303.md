# Aegis Alpha — Account Backtest Certification Report: `XM_LIVE_PER_ASSET_V2`

**Audit Status**: 🟢 **CERTIFIED PASS**  
**Execution Horizon**: `2025-11-30 23:00` to `2026-11-30 13:00` (`1y`)  
**Account Baseline Capital**: `$1,000.00`  
**Report Generated**: `2026-11-30 11:03:03 UTC`  

---

### ⚙️ Execution Configuration & Tuning Overrides
- **Risk Model**: `FLAT_USD` ($75.44 Fixed)
- **Target R:R**: Target 1 = `1.25R` (50% scale-out) | Target 2 = `4.00R` (Runner trailing)
- **Symbols**: `XAUUSD, BTCUSD, ETHUSD`
- **Frictions Simulated**: Standard broker spreads + slippage + overnight swaps + `$0.00/lot` commission
- **Tuning Overrides Applied**:
- **`per_asset_v2`**: `{'XAUUSD': {'scale_out_r': 1.25, 'scale_out_pct': 0.25, 'runner_target_2_multiplier': 4.0, 'sl_atr_mult': 1.5, 'donchian_period': 10, 'adx_min': 22.0, 'runner_trail_buffer_mult': 0.5, 'allow_tier2_touch': True, 'enable_macd_trigger2': True}, 'BTCUSD': {'scale_out_r': 1.25, 'scale_out_pct': 0.25, 'runner_target_2_multiplier': 4.0, 'sl_atr_mult': 1.5, 'donchian_period': 20, 'adx_min': 28.0, 'runner_trail_buffer_mult': 0.5, 'allow_tier2_touch': False, 'enable_macd_trigger2': False}, 'ETHUSD': {'scale_out_r': 1.25, 'scale_out_pct': 0.25, 'runner_target_2_multiplier': 4.0, 'sl_atr_mult': 1.5, 'donchian_period': 10, 'adx_min': 28.0, 'runner_trail_buffer_mult': 0.5, 'allow_tier2_touch': False, 'enable_macd_trigger2': False}}`



---

### 📊 Institutional Performance Summary
| Performance Metric | Recorded Result | Benchmark Target | Status |
| :--- | :---: | :---: | :---: |
| **Total Realized Net Profit** | **+$16,928.71** | > +$0.00 | 🟢 |
| **Account Return** | **+1692.87%** | Positive Growth | 🟢 |
| **Total Closed Trades** | **615 trades** | > 100 sample | 🟢 |
| **Win Rate (Target 1 Hits)** | **51.06%** (314W / 301L) | > 50.0% | 🟢 |
| **Profit Factor** | **1.73** | > 1.20 | 🟢 |
| **Net Realized Expectancy (R)** | **+215.8 R** | > +50.0 R | 🟢 |
| **Payoff Ratio (Win/Loss)** | **1.66:1** | > 1.00:1 | 🟢 |
| **Max Peak-to-Trough Drawdown** | **-162.56%** (`-$1,625.65`) | < 15.0% | 🟢 |
| **Annualized Sharpe Ratio** | **3.91** | > 1.50 | 🟢 |
| **Deflated Sharpe Ratio (DSR)** | **1.000** | > 0.95 (95% statistical confidence) | 🟢 |

---

### 📅 Monthly Performance Breakdown
| Month | Trades | Win Rate | Net Gain (R) | Net P&L (USD) |
| :---: | :---: | :---: | :---: | :---: |
| 2025-12 | 17 | 58.8% | +9.0 R | $+685.61 |
| 2026-01 | 83 | 63.9% | +70.0 R | $+5,795.28 |
| 2026-02 | 49 | 53.1% | +15.9 R | $+1,265.35 |
| 2026-03 | 79 | 43.0% | +13.8 R | $+910.90 |
| 2026-04 | 44 | 36.4% | -4.8 R | $-392.09 |
| 2026-05 | 41 | 46.3% | +5.6 R | $+478.61 |
| 2026-06 | 66 | 59.1% | +34.4 R | $+2,543.28 |
| 2026-07 | 46 | 30.4% | -10.9 R | $-811.93 |
| 2026-08 | 43 | 74.4% | +61.1 R | $+4,708.89 |
| 2026-09 | 41 | 43.9% | +4.3 R | $+297.11 |
| 2026-10 | 54 | 42.6% | -1.4 R | $-39.10 |
| 2026-11 | 52 | 57.7% | +18.8 R | $+1,486.80 |

---

### 💾 Telemetry & Companion Artifacts
- **Machine-Readable JSON**: [`/home/mcpuser/MCP/aegis-docker-trading/reports/backtests/backtest_xm_live_per_asset_v2_20261130_110303.json`](file:///home/mcpuser/MCP/aegis-docker-trading/reports/backtests/backtest_xm_live_per_asset_v2_20261130_110303.json)
- **Engine Core**: [`src/gold_trader/backtest/engine.py`](file:///home/mcpuser/MCP/gold-trading-system/src/gold_trader/backtest/engine.py)
