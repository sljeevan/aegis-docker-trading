#!/usr/bin/env python3
"""
Daily ML Meta-Labeling Model Retraining Job for Gold (XAUUSD), Bitcoin (BTCUSD), and Ethereum (ETHUSD).
Fetches latest 2y 1H market data, performs purged walk-forward cross-validation with regularized LightGBM,
validates quality gates (CV AUC / Brier score), backs up prior models, and atomically replaces `.joblib` files
mounted into Aegis Docker containers (`./data/models:/app/data/models:ro`).
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path
from typing import Dict, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT))

import joblib
import sklearn
from gold_trader.core.ml_filter import GoldMLPredictor

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("DailyMLRetrainer")

MODEL_FILENAME_MAP: Dict[str, str] = {
    "XAUUSD": "gold_ml_barrier.joblib",
    "BTCUSD": "btc_ml_barrier.joblib",
    "ETHUSD": "eth_ml_barrier.joblib",
}


def retrain_models(
    symbols: List[str],
    models_dir: Path,
    period: str = "2y",
    interval: str = "1h",
    min_cv_auc: float = 0.52,
    max_brier: float = 0.26,
) -> Dict[str, Dict]:
    """Retrain ML models for the requested symbols with validation gates and atomic backups."""
    models_dir.mkdir(parents=True, exist_ok=True)
    logger.info("ML Retrainer runtime: python=%s, scikit-learn=%s, joblib=%s", sys.version.split()[0], sklearn.__version__, joblib.__version__)
    results: Dict[str, Dict] = {}

    for raw_sym in symbols:
        sym = raw_sym.upper().strip()
        filename = MODEL_FILENAME_MAP.get(sym, f"{sym.lower()}_ml_barrier.joblib")
        target_path = models_dir / filename

        logger.info("Starting daily ML retrain for %s -> %s (period=%s, interval=%s)", sym, target_path, period, interval)
        try:
            predictor = GoldMLPredictor(model_path=str(target_path), symbol=sym)
            res = predictor.train_model(
                symbol=sym,
                period=period,
                interval=interval,
                min_cv_auc=min_cv_auc,
                max_brier=max_brier,
                create_backup=True,
            )
            results[sym] = res
            status = res.get("status", "ERROR")
            metrics = res.get("metrics", {})
            if status == "SUCCESS":
                logger.info(
                    "✅ %s retrained successfully: samples=%s, CV_AUC=%.3f, Brier=%.4f, trained_at=%s",
                    sym,
                    metrics.get("samples_count"),
                    metrics.get("avg_auc", 0.0),
                    metrics.get("avg_brier", 0.0),
                    metrics.get("trained_at"),
                )
            elif status == "REJECTED_QUALITY_GATE":
                logger.warning(
                    "🛡️ %s kept previous model (quality gate rejected update: %s | metrics=%s)",
                    sym,
                    res.get("reason"),
                    metrics,
                )
            else:
                logger.error("❌ %s retrain returned error: %s", sym, res.get("error", res))
        except Exception as exc:
            logger.exception("❌ Unhandled exception retraining %s: %s", sym, exc)
            results[sym] = {"status": "ERROR", "error": str(exc)}

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Daily ML Retraining Job for Aegis Trading System")
    parser.add_argument(
        "--symbols",
        nargs="+",
        default=["XAUUSD", "BTCUSD", "ETHUSD"],
        help="Symbols to retrain (default: XAUUSD BTCUSD ETHUSD)",
    )
    parser.add_argument(
        "--models-dir",
        default=str(PROJECT_ROOT / "data" / "models"),
        help="Target directory for .joblib models (default: ./data/models)",
    )
    parser.add_argument("--period", default="2y", help="Historical lookback period (default: 2y)")
    parser.add_argument("--interval", default="1h", help="Candle timeframe (default: 1h)")
    parser.add_argument("--min-cv-auc", type=float, default=0.52, help="Minimum purged CV AUC to replace model (default: 0.52)")
    parser.add_argument("--max-brier", type=float, default=0.26, help="Maximum purged CV Brier score to replace model (default: 0.26)")

    args = parser.parse_args()
    results = retrain_models(
        symbols=args.symbols,
        models_dir=Path(args.models_dir),
        period=args.period,
        interval=args.interval,
        min_cv_auc=args.min_cv_auc,
        max_brier=args.max_brier,
    )

    hard_errors = [s for s, r in results.items() if r.get("status") not in ("SUCCESS", "REJECTED_QUALITY_GATE")]
    return 1 if hard_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
