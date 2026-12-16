"""
Aegis Alpha — Persistent Strategy Vault & Lifecycle Manager
Clones the live XM container strategy configuration safely (stripping broker secrets),
stores named candidate strategies for repeatable backtesting & iteration, compares
performance side-by-side, and provides gated promotion back to the live XM config.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from gold_trader.backtest.profile_loader import AccountProfile, load_profile
from gold_trader.core.strategy_engine import get_per_asset_v2_calibration

# Keys containing secrets, credentials, or container runtime internals NEVER stored in vault copies
SENSITIVE_ENV_PATTERNS = (
    "LOGIN",
    "PASSWORD",
    "PASSWD",
    "SERVER",
    "TOKEN",
    "SECRET",
    "API_KEY",
    "CHAT_ID",
    "MT5_TERMINAL_PATH",
    "BRIDGE_PORT",
    "NOVNC_PORT",
    "DB_PATH",
    "ORDER_TAG",
    "ACCOUNT_PREFIX",
)

# Canonical bidirectional mapping between .env keys and AccountProfile attributes
ENV_KEY_TO_FIELD: Dict[str, Tuple[str, type]] = {
    "STRATEGY_MODE": ("strategy_mode", str),
    "TIMEFRAME": ("timeframe", str),
    "RISK_MODE": ("risk_mode", str),
    "FIXED_RISK_USD": ("fixed_risk_usd", float),
    "RISK_PCT": ("risk_pct", float),
    "MIN_RR": ("min_rr", float),
    "SCALE_OUT_R": ("scale_out_r", float),
    "PARTIAL_SCALE_OUT_PCT": ("scale_out_pct", float),
    "RUNNER_TRAIL_BUFFER": ("runner_trail_buffer", float),
    "RUNNER_TRAIL_BUFFER_R": ("runner_trail_buffer_r", float),
    "RUNNER_TARGET_2_MULTIPLIER": ("runner_target_2_multiplier", float),
    "DONCHIAN_PERIOD": ("donchian_period", int),
    "ADX_MIN_THRESHOLD": ("adx_min", float),
    "MAX_POSITIONS": ("max_positions", int),
    "MAX_UNHEDGED_POSITIONS": ("max_unhedged_positions", int),
    "ALLOW_RUNNER_COMPOUNDING": ("allow_runner_compounding", bool),
    "REQUIRE_SLOPE_ALIGNMENT": ("require_slope_alignment", bool),
    "ONE_TRADE_PER_BAR": ("one_trade_per_bar", bool),
    "ENABLE_ML_FILTER": ("enable_ml_filter", bool),
    "CRYPTO_ENABLE_ML_FILTER": ("crypto_enable_ml_filter", bool),
    "REGIME_ADAPTIVE_ML": ("regime_adaptive_ml", bool),
    "REGIME_CHOP_THRESHOLD": ("regime_chop_threshold", float),
    "REGIME_ADX_THRESHOLD": ("regime_adx_threshold", float),
    "ML_MIN_PROB": ("ml_threshold", float),
    "MIN_MODEL_CV_AUC": ("min_model_cv_auc", float),
    "ML_REQUIRED": ("ml_required", bool),
    "CRYPTO_TRENDING_ML_MIN_PROB": ("crypto_trending_ml_min_prob", float),
    "GOLD_TRENDING_ML_MIN_PROB": ("gold_trending_ml_min_prob", float),
    "ENABLE_NEWS_GUARD": ("enable_news_guard", bool),
    "NEWS_GUARD_BUFFER_MINUTES": ("news_guard_buffer_minutes", int),
    "ENABLE_SESSION_FILTER": ("enable_session_filter", bool),
    "SESSION_START_HOUR_UTC": ("session_start_hour_utc", int),
    "SESSION_END_HOUR_UTC": ("session_end_hour_utc", int),
    "MAX_DAILY_TRADES": ("max_daily_trades", int),
    "MAX_DAILY_LOSS_USD": ("max_daily_loss_usd", float),
    "LOSS_COOLDOWN_MINUTES": ("loss_cooldown_minutes", int),
    "PER_ASSET_V2": ("per_asset_v2", bool),
    "ENABLE_MACD_TRIGGER2": ("enable_macd_trigger2", bool),
    "ENABLE_TWO_TIER": ("allow_tier2_touch", bool),
}

# Explicit scalar types for Optional[...] AccountProfile fields whose default is None
OPTIONAL_FIELD_TYPES: Dict[str, type] = {
    "runner_trail_buffer_r": float,
    "sl_atr_mult": float,
    "adx_min": float,
    "regime_adx_threshold": float,
    "gold_trending_ml_min_prob": float,
    "max_daily_loss_usd": float,
    "max_holding_bars": int,
}

# Canonical strategy fields persisted inside each vault entry
VAULT_PROFILE_FIELDS: Tuple[str, ...] = (
    "symbols",
    "strategy_mode",
    "timeframe",
    "starting_balance",
    "risk_mode",
    "fixed_risk_usd",
    "risk_pct",
    "min_rr",
    "scale_out_r",
    "scale_out_pct",
    "runner_trail_buffer",
    "runner_trail_buffer_r",
    "runner_trail_buffer_mult",
    "runner_target_2_multiplier",
    "donchian_period",
    "sl_atr_mult",
    "adx_min",
    "max_positions",
    "max_unhedged_positions",
    "allow_runner_compounding",
    "require_slope_alignment",
    "enable_ml_filter",
    "crypto_enable_ml_filter",
    "regime_adaptive_ml",
    "regime_chop_threshold",
    "regime_adx_threshold",
    "crypto_trending_ml_min_prob",
    "gold_trending_ml_min_prob",
    "ml_threshold",
    "min_model_cv_auc",
    "ml_required",
    "ml_failure_policy",
    "enable_session_filter",
    "session_start_hour_utc",
    "session_end_hour_utc",
    "max_daily_trades",
    "max_daily_loss_usd",
    "commission_per_lot",
    "enable_news_guard",
    "news_guard_buffer_minutes",
    "enable_dynamic_spreads",
    "use_subbar_resolution",
    "subbar_timeframe",
    "one_trade_per_bar",
    "loss_cooldown_bars",
    "loss_cooldown_minutes",
    "max_holding_bars",
    "enable_macd_trigger2",
    "allow_tier2_touch",
    "per_asset_v2",
    "per_asset_overrides",
)

_SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def resolve_vault_dir(vault_dir: Optional[str | Path] = None) -> Path:
    """Resolve persistent vault directory cleanly for host or container."""
    if vault_dir is not None:
        return Path(vault_dir)
    env_dir = os.getenv("AEGIS_BACKTESTER_VAULT_DIR")
    if env_dir:
        return Path(env_dir)
    container_data = Path("/app/data/backtester")
    if Path("/app/data").exists():
        return container_data / "vault"
    return _repo_root() / "data" / "backtester" / "vault"


def resolve_live_env_path(live_env_path: Optional[str | Path] = None) -> Path:
    """Resolve path to live XM .env configuration (preferring writable host configs/ over :ro mount)."""
    if live_env_path is not None:
        return Path(live_env_path)
    env_path = os.getenv("AEGIS_LIVE_XM_ENV_PATH")
    if env_path:
        return Path(env_path)
    repo_env = _repo_root() / "configs" / "xm_live.env"
    if repo_env.exists():
        return repo_env
    for candidate in (Path("/app/live_config/xm_live.env"), Path("/app/configs/xm_live.env")):
        if candidate.exists():
            return candidate
    return repo_env


def parse_env_file(path: Path) -> Dict[str, str]:
    """Parse KEY=VALUE pairs from an .env file without exposing secrets."""
    parsed: Dict[str, str] = {}
    if not path.exists():
        return parsed
    with open(path, "r", encoding="utf-8") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            parsed[k.strip()] = v.strip().strip('"').strip("'")
    return parsed


def sanitize_env_dict(env_vars: Dict[str, str]) -> Dict[str, str]:
    """Return a credential-free strategy-only view of container .env variables."""
    clean: Dict[str, str] = {}
    for k, v in env_vars.items():
        ku = k.upper()
        if any(pat in ku for pat in SENSITIVE_ENV_PATTERNS):
            continue
        clean[k] = v
    return clean


def _compute_config_hash(cfg: Dict[str, Any]) -> str:
    payload = json.dumps(cfg, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def _normalize_name(name: str) -> str:
    clean = name.strip()
    if not _SLUG_RE.match(clean):
        raise ValueError(
            f"Invalid strategy name '{name}'. Use 1-64 characters: letters, digits, '_', '-', '.'."
        )
    return clean


def _build_per_asset_v2_map(symbols: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """Materialize explicit per-asset V2 settings so future variants can edit any field cleanly."""
    out: Dict[str, Dict[str, Any]] = {}
    for sym in symbols:
        v2 = get_per_asset_v2_calibration(sym)
        out[sym.upper()] = {
            "donchian_period": int(v2["donchian_period"]),
            "adx_min": float(v2["adx_min_threshold"]),
            "runner_trail_buffer": float(v2["runner_trail_buffer_usd"]),
            "allow_tier2_touch": bool(v2["enable_two_tier_polling"]),
            "enable_macd_trigger2": bool(v2["enable_macd_trigger2"]),
        }
    return out


def _coerce_value(val: Any, target_type: type) -> Any:
    if isinstance(val, target_type):
        return val
    s = str(val).strip()
    if s.lower() in ("none", "null", ""):
        return None
    if target_type is bool:
        if s.lower() in ("true", "1", "yes", "on"):
            return True
        if s.lower() in ("false", "0", "no", "off"):
            return False
        raise ValueError(f"Cannot coerce '{val}' to bool")
    if target_type is int:
        return int(float(s))
    if target_type is float:
        return float(s)
    return s


def _format_env_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, float):
        return f"{val:.2f}" if val in (1.25, 2.25, 4.0, 75.44) or abs(val * 100 - round(val * 100)) < 1e-9 and abs(val * 10 - round(val * 10)) > 1e-6 else f"{val:g}"
    if isinstance(val, (list, tuple)):
        return ",".join(str(x) for x in val)
    if isinstance(val, dict):
        return json.dumps(val, separators=(",", ":"), sort_keys=True)
    return str(val)


def _inspect_live_models() -> Dict[str, Dict[str, Any]]:
    """Collect lightweight metadata (sha256 prefix & size) for mounted ML models without secrets."""
    models_dir_candidates = [
        Path(os.getenv("GOLD_TRADING_DATA_DIR", "")) / "models" if os.getenv("GOLD_TRADING_DATA_DIR") else None,
        Path("/app/data/models"),
        _repo_root() / "data" / "models",
    ]
    models_dir = next((p for p in models_dir_candidates if p is not None and p.exists()), None)
    out: Dict[str, Dict[str, Any]] = {}
    if not models_dir:
        return out
    for model_file in sorted(models_dir.glob("*.joblib")):
        try:
            data = model_file.read_bytes()
            out[model_file.name] = {
                "size_bytes": len(data),
                "sha256_prefix": hashlib.sha256(data).hexdigest()[:12],
            }
        except Exception:
            continue
    return out


@dataclass
class StrategyVaultEntry:
    """Serialized definition and performance ledger for a named strategy in the vault."""

    name: str
    description: str
    parent_strategy: Optional[str]
    status: str  # LIVE_ACTIVE | CANDIDATE | PASSED | FAILED | ARCHIVED
    created_at_utc: str
    updated_at_utc: str
    config_hash: str
    profile_config: Dict[str, Any] = field(default_factory=dict)
    sanitized_env: Dict[str, str] = field(default_factory=dict)
    notes: str = ""
    promoted_at_utc: Optional[str] = None
    runs: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def latest_run(self) -> Optional[Dict[str, Any]]:
        return self.runs[-1] if self.runs else None


_ENTRY_FIELD_NAMES = {f.name for f in fields(StrategyVaultEntry)}
_ACCOUNT_PROFILE_FIELDS = {f.name for f in fields(AccountProfile)}


def _entry_from_dict(raw: Dict[str, Any]) -> StrategyVaultEntry:
    filtered = {k: v for k, v in raw.items() if k in _ENTRY_FIELD_NAMES}
    return StrategyVaultEntry(**filtered)


class StrategyVault:
    """Persistent file-backed repository of named strategies and live promotion history."""

    def __init__(self, vault_dir: Optional[str | Path] = None):
        self.vault_dir = resolve_vault_dir(vault_dir)
        self.strategies_dir = self.vault_dir / "strategies"
        self.backups_dir = self.vault_dir / "backups"
        self.live_snapshot_path = self.vault_dir / "live_snapshot.json"
        self.strategies_dir.mkdir(parents=True, exist_ok=True)
        self.backups_dir.mkdir(parents=True, exist_ok=True)

    def _entry_json_path(self, name: str) -> Path:
        return self.strategies_dir / f"{_normalize_name(name)}.json"

    def _entry_env_path(self, name: str) -> Path:
        return self.strategies_dir / f"{_normalize_name(name)}.env"

    def exists(self, name: str) -> bool:
        return self._entry_json_path(name).exists()

    def save(self, entry: StrategyVaultEntry) -> StrategyVaultEntry:
        entry.updated_at_utc = _utc_now()
        entry.config_hash = _compute_config_hash(entry.profile_config)
        json_path = self._entry_json_path(entry.name)
        env_path = self._entry_env_path(entry.name)

        with open(json_path, "w", encoding="utf-8") as fh:
            json.dump(asdict(entry), fh, indent=2)

        env_lines = [
            f"# Aegis Strategy Vault Snapshot: {entry.name}",
            f"# Status: {entry.status} | Hash: {entry.config_hash} | Updated: {entry.updated_at_utc}",
            "# NOTE: Broker credentials intentionally excluded.",
        ]
        for k, v in self.profile_to_env_dict(entry.profile_config).items():
            env_lines.append(f"{k}={v}")
        with open(env_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(env_lines) + "\n")

        return entry

    def load(self, name: str) -> StrategyVaultEntry:
        path = self._entry_json_path(name)
        if not path.exists():
            raise FileNotFoundError(f"Strategy '{name}' not found in vault ({self.strategies_dir}).")
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        return _entry_from_dict(raw)

    def list_entries(self) -> List[StrategyVaultEntry]:
        entries: List[StrategyVaultEntry] = []
        for p in sorted(self.strategies_dir.glob("*.json")):
            try:
                with open(p, "r", encoding="utf-8") as fh:
                    entries.append(_entry_from_dict(json.load(fh)))
            except Exception:
                continue
        return entries

    @staticmethod
    def profile_to_dict(profile: AccountProfile) -> Dict[str, Any]:
        cfg: Dict[str, Any] = {}
        for f_name in VAULT_PROFILE_FIELDS:
            cfg[f_name] = getattr(profile, f_name)
        if cfg.get("per_asset_v2") and not cfg.get("per_asset_overrides"):
            cfg["per_asset_overrides"] = _build_per_asset_v2_map(cfg.get("symbols") or ["XAUUSD", "BTCUSD", "ETHUSD"])
        return cfg

    @staticmethod
    def profile_to_env_dict(profile_cfg: Dict[str, Any]) -> Dict[str, str]:
        env_out: Dict[str, str] = {}
        if profile_cfg.get("symbols"):
            syms = [str(s).upper() for s in profile_cfg["symbols"]]
            env_out["SYMBOLS"] = ",".join(syms)
            env_out["SYMBOL"] = syms[0]
        field_to_env = {field_name: env_k for env_k, (field_name, _) in ENV_KEY_TO_FIELD.items()}
        for f_name, env_k in field_to_env.items():
            if f_name not in profile_cfg:
                continue
            val = profile_cfg[f_name]
            if val is None:
                continue
            if env_k == "FIXED_RISK_USD":
                env_out[env_k] = f"{float(val):.2f}"
            elif isinstance(val, float) and env_k in ("MIN_RR", "SCALE_OUT_R", "PARTIAL_SCALE_OUT_PCT", "RUNNER_TRAIL_BUFFER", "RUNNER_TARGET_2_MULTIPLIER", "ML_MIN_PROB", "CRYPTO_TRENDING_ML_MIN_PROB"):
                env_out[env_k] = f"{val:.2f}"
            else:
                env_out[env_k] = _format_env_value(val)

        # Persist custom per-asset overrides explicitly if present
        pao = profile_cfg.get("per_asset_overrides")
        if pao:
            symbols = profile_cfg.get("symbols") or list(pao.keys())
            v2_default = _build_per_asset_v2_map(symbols)
            if not profile_cfg.get("per_asset_v2") or pao != v2_default:
                env_out["PER_ASSET_OVERRIDES_JSON"] = json.dumps(pao, separators=(",", ":"), sort_keys=True)
        return env_out

    def to_account_profile(
        self,
        name: str,
        runtime_overrides: Optional[Dict[str, Any]] = None,
    ) -> AccountProfile:
        entry = self.load(name)
        cfg = dict(entry.profile_config)
        profile = AccountProfile(
            name=entry.name,
            account_prefix="XM_LAB",
            **{k: v for k, v in cfg.items() if k in _ACCOUNT_PROFILE_FIELDS},
        )
        if runtime_overrides:
            for k, v in runtime_overrides.items():
                if hasattr(profile, k) and v is not None:
                    setattr(profile, k, v)
                    profile.applied_overrides[k] = v
        return profile

    def bootstrap_from_live(
        self,
        live_env_path: Optional[str | Path] = None,
        strategy_name: str = "xm_live_baseline",
        overwrite_baseline: bool = True,
    ) -> StrategyVaultEntry:
        """
        Clone the live XM container's strategy configuration into the Strategy Vault,
        preserving all risk/signal settings while excluding broker credentials.
        """
        resolved_env = resolve_live_env_path(live_env_path)
        if resolved_env.exists():
            raw_env = parse_env_file(resolved_env)
            sanitized = sanitize_env_dict(raw_env)
            profile = load_profile(str(resolved_env))
            source_desc = str(resolved_env)
        else:
            raw_env = {}
            sanitized = {}
            profile = load_profile("xm_live")
            source_desc = "PROFILE_PRESETS[xm_live]"

        profile_cfg = self.profile_to_dict(profile)
        if "STARTING_BALANCE" not in raw_env:
            default_cap = os.getenv("AEGIS_BACKTESTER_DEFAULT_CAPITAL", "3000.0")
            try:
                profile_cfg["starting_balance"] = float(default_cap)
            except ValueError:
                pass
        cfg_hash = _compute_config_hash(profile_cfg)
        now = _utc_now()

        # Always refresh the live clone snapshot metadata
        models_meta = _inspect_live_models()
        snapshot = {
            "cloned_from": "aegis-xm-live",
            "source_path": source_desc,
            "cloned_at_utc": now,
            "config_hash": cfg_hash,
            "sanitized_env": sanitized,
            "profile_config": profile_cfg,
            "ml_models": models_meta,
        }
        with open(self.live_snapshot_path, "w", encoding="utf-8") as fh:
            json.dump(snapshot, fh, indent=2)

        if self.exists(strategy_name) and not overwrite_baseline:
            return self.load(strategy_name)

        prior_runs = self.load(strategy_name).runs if self.exists(strategy_name) else []
        entry = StrategyVaultEntry(
            name=_normalize_name(strategy_name),
            description=f"Cloned baseline from live XM container ({source_desc})",
            parent_strategy="aegis-xm-live",
            status="LIVE_ACTIVE",
            created_at_utc=self.load(strategy_name).created_at_utc if self.exists(strategy_name) else now,
            updated_at_utc=now,
            config_hash=cfg_hash,
            profile_config=profile_cfg,
            sanitized_env=sanitized,
            notes="Auto-cloned from aegis-xm-live without broker credentials. Use `clone` from this strategy for V3+ experiments.",
            runs=prior_runs,
            metadata={"cloned_from": "aegis-xm-live", "ml_models": models_meta},
        )
        return self.save(entry)

    @staticmethod
    def _apply_overrides(
        profile_cfg: Dict[str, Any],
        param_overrides: Optional[Dict[str, Any]] = None,
        per_asset_updates: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        new_cfg = json.loads(json.dumps(profile_cfg))
        if param_overrides:
            for k, v in param_overrides.items():
                if k == "symbols" and isinstance(v, str):
                    new_cfg["symbols"] = [s.strip().upper() for s in v.split(",") if s.strip()]
                elif k in _ACCOUNT_PROFILE_FIELDS:
                    cur_val = getattr(AccountProfile(name="tmp", account_prefix="tmp"), k)
                    target_type = OPTIONAL_FIELD_TYPES.get(k) or (type(cur_val) if cur_val is not None else type(v))
                    new_cfg[k] = _coerce_value(v, target_type)
                else:
                    raise KeyError(f"Unknown strategy parameter '{k}'")

        if per_asset_updates:
            pao = dict(new_cfg.get("per_asset_overrides") or {})
            for sym, updates in per_asset_updates.items():
                sym_u = sym.upper()
                cur_sym = dict(pao.get(sym_u) or {})
                cur_sym.update(updates)
                pao[sym_u] = cur_sym
            new_cfg["per_asset_overrides"] = pao
        return new_cfg

    def clone_strategy(
        self,
        source_name: str,
        new_name: str,
        description: Optional[str] = None,
        param_overrides: Optional[Dict[str, Any]] = None,
        per_asset_updates: Optional[Dict[str, Dict[str, Any]]] = None,
        notes: str = "",
        overwrite: bool = False,
    ) -> StrategyVaultEntry:
        """Clone an existing stored strategy into a new named candidate with optional overrides."""
        target = _normalize_name(new_name)
        if self.exists(target) and not overwrite:
            raise FileExistsError(f"Strategy '{target}' already exists in vault. Pass overwrite=True to replace.")

        src = self.load(source_name)
        new_cfg = self._apply_overrides(src.profile_config, param_overrides, per_asset_updates)

        now = _utc_now()
        entry = StrategyVaultEntry(
            name=target,
            description=description or f"Variant cloned from {src.name}",
            parent_strategy=src.name,
            status="CANDIDATE",
            created_at_utc=now,
            updated_at_utc=now,
            config_hash="",
            profile_config=new_cfg,
            sanitized_env=self.profile_to_env_dict(new_cfg),
            notes=notes,
            runs=[],
        )
        return self.save(entry)

    def update_strategy(
        self,
        name: str,
        description: Optional[str] = None,
        param_overrides: Optional[Dict[str, Any]] = None,
        per_asset_updates: Optional[Dict[str, Dict[str, Any]]] = None,
        notes: Optional[str] = None,
        status: Optional[str] = None,
    ) -> StrategyVaultEntry:
        """Update a stored candidate strategy in-place (blocks parameter mutations on LIVE_ACTIVE)."""
        entry = self.load(name)
        has_param_changes = bool(param_overrides or per_asset_updates)
        if entry.status == "LIVE_ACTIVE" and has_param_changes:
            raise PermissionError(
                f"Strategy '{name}' is LIVE_ACTIVE. Clone it into a new candidate before modifying parameters."
            )

        if has_param_changes:
            entry.profile_config = self._apply_overrides(entry.profile_config, param_overrides, per_asset_updates)
            entry.sanitized_env = self.profile_to_env_dict(entry.profile_config)
            if entry.status in ("PASSED", "FAILED"):
                entry.status = "CANDIDATE"

        if description is not None:
            entry.description = description
        if notes is not None:
            entry.notes = notes
        if status is not None:
            entry.status = status
        return self.save(entry)

    def delete_strategy(self, name: str, force: bool = False) -> None:
        """Remove a stored strategy from the vault (blocks LIVE_ACTIVE unless force=True)."""
        entry = self.load(name)
        if entry.status == "LIVE_ACTIVE" and not force:
            raise PermissionError(
                f"Strategy '{name}' is LIVE_ACTIVE and cannot be deleted without force=True."
            )
        for p in (self._entry_json_path(name), self._entry_env_path(name)):
            if p.exists():
                p.unlink()

    def export_bundle(self, output_path: Optional[str | Path] = None) -> Dict[str, Any]:
        """Export the entire Strategy Vault (credential-free) as a portable JSON bundle for VPS migration."""
        snapshot = {}
        if self.live_snapshot_path.exists():
            snapshot = json.loads(self.live_snapshot_path.read_text(encoding="utf-8"))
        bundle = {
            "format": "aegis-strategy-vault-v1",
            "exported_at_utc": _utc_now(),
            "live_snapshot": snapshot,
            "strategies": [asdict(e) for e in self.list_entries()],
        }
        if output_path is not None:
            out_p = Path(output_path)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
        return bundle

    def import_bundle(self, bundle_or_path: Dict[str, Any] | str | Path, overwrite: bool = False) -> Dict[str, Any]:
        """Import a portable Strategy Vault bundle onto this host/VPS."""
        if isinstance(bundle_or_path, (str, Path)):
            bundle = json.loads(Path(bundle_or_path).read_text(encoding="utf-8"))
        else:
            bundle = bundle_or_path

        if bundle.get("format") != "aegis-strategy-vault-v1":
            raise ValueError("Unsupported vault bundle format.")

        imported: List[str] = []
        skipped: List[str] = []
        if bundle.get("live_snapshot") and (overwrite or not self.live_snapshot_path.exists()):
            self.live_snapshot_path.write_text(json.dumps(bundle["live_snapshot"], indent=2), encoding="utf-8")

        for raw_entry in bundle.get("strategies", []):
            entry = _entry_from_dict(raw_entry)
            if self.exists(entry.name) and not overwrite:
                skipped.append(entry.name)
                continue
            self.save(entry)
            imported.append(entry.name)

        return {"imported": imported, "skipped": skipped, "total_in_vault": len(self.list_entries())}

    def record_backtest_run(
        self,
        name: str,
        period: str,
        result: Any,
        validation: Optional[Dict[str, Any]] = None,
        report_md: Optional[str] = None,
        report_json: Optional[str] = None,
    ) -> StrategyVaultEntry:
        """Attach a backtest + validation audit record to a named strategy and grade its status."""
        entry = self.load(name)
        wf = (validation or {}).get("walk_forward") or {}
        st = (validation or {}).get("stress_test") or (validation or {}).get("stress_tests") or {}
        mc = (validation or {}).get("monte_carlo") or {}

        wf_prof = wf.get("profitable_folds")
        wf_tot = wf.get("total_folds")
        st_passed = st.get("all_scenarios_profitable", st.get("all_survived_profitable"))

        passed_gate = (result.profit_factor > 1.0 and result.net_profit_usd > 0 and result.total_trades > 0)
        if wf_tot:
            passed_gate = passed_gate and (wf_prof >= max(1, int(wf_tot) // 2 + (int(wf_tot) % 2)))
        if st:
            passed_gate = passed_gate and bool(st_passed)

        run_summary = {
            "timestamp_utc": _utc_now(),
            "period": period,
            "config_hash": entry.config_hash,
            "total_trades": int(result.total_trades),
            "win_rate_pct": round(float(result.win_rate_pct), 2),
            "profit_factor": round(float(result.profit_factor), 2),
            "net_r": round(float(result.net_r), 2),
            "net_profit_usd": round(float(result.net_profit_usd), 2),
            "max_drawdown_pct": round(float(result.max_drawdown_pct), 2),
            "sharpe_ratio": round(float(result.sharpe_ratio), 2),
            "walk_forward": f"{wf_prof}/{wf_tot}" if wf_tot else None,
            "stress_passed": st_passed,
            "mc_ruin_pct": mc.get("ruin_probability_pct"),
            "passed_gate": bool(passed_gate),
            "report_md": report_md,
            "report_json": report_json,
        }
        entry.runs.append(run_summary)
        if entry.status != "LIVE_ACTIVE":
            entry.status = "PASSED" if passed_gate else "FAILED"
        return self.save(entry)

    def promote_to_live(
        self,
        name: str,
        live_env_path: Optional[str | Path] = None,
        force: bool = False,
        apply: bool = False,
    ) -> Dict[str, Any]:
        """
        Preview or apply promotion of a tested named strategy into configs/xm_live.env.
        Preserves all broker credentials, paths, and comments; creates a timestamped backup.
        """
        entry = self.load(name)
        latest = entry.latest_run()
        if not force:
            if entry.status not in ("PASSED", "LIVE_ACTIVE") or (latest and not latest.get("passed_gate", True)):
                raise RuntimeError(
                    f"Strategy '{name}' has status '{entry.status}' and has not passed backtest validation. "
                    f"Run validated backtest first or pass force=True."
                )

        target_env = resolve_live_env_path(live_env_path)
        desired_env = self.profile_to_env_dict(entry.profile_config)
        current_env = parse_env_file(target_env) if target_env.exists() else {}

        changes: Dict[str, Tuple[Optional[str], str]] = {}
        for k, new_v in desired_env.items():
            if any(pat in k.upper() for pat in SENSITIVE_ENV_PATTERNS):
                continue
            old_v = current_env.get(k)
            if old_v != new_v:
                changes[k] = (old_v, new_v)

        backup_path: Optional[Path] = None
        if apply:
            if not target_env.exists():
                raise FileNotFoundError(f"Live env file not found at {target_env}")
            ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            backup_path = self.backups_dir / f"xm_live.env.{ts}.bak"
            shutil.copy2(target_env, backup_path)

            existing_lines = target_env.read_text(encoding="utf-8").splitlines()
            replaced_keys = set()
            updated_lines: List[str] = []
            managed_keys = set(desired_env.keys()) | {"PER_ASSET_OVERRIDES_JSON"}

            for line in existing_lines:
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    updated_lines.append(line)
                    continue
                k, _ = stripped.split("=", 1)
                k = k.strip()
                if k in desired_env and not any(pat in k.upper() for pat in SENSITIVE_ENV_PATTERNS):
                    updated_lines.append(f"{k}={desired_env[k]}")
                    replaced_keys.add(k)
                elif k == "PER_ASSET_OVERRIDES_JSON" and k not in desired_env:
                    # Remove stale per-asset JSON override if the promoted strategy no longer needs it
                    replaced_keys.add(k)
                else:
                    updated_lines.append(line)

            missing_keys = [k for k in desired_env if k not in replaced_keys and not any(pat in k.upper() for pat in SENSITIVE_ENV_PATTERNS)]
            if missing_keys:
                updated_lines.append(f"# Promoted from Strategy Vault ({entry.name}) @ {_utc_now()}")
                for k in missing_keys:
                    updated_lines.append(f"{k}={desired_env[k]}")

            target_env.write_text("\n".join(updated_lines) + "\n", encoding="utf-8")

            # Mark prior LIVE_ACTIVE entries as ARCHIVED and promote target entry
            for other in self.list_entries():
                if other.name != entry.name and other.status == "LIVE_ACTIVE":
                    other.status = "ARCHIVED"
                    self.save(other)
            entry.status = "LIVE_ACTIVE"
            entry.promoted_at_utc = _utc_now()
            self.save(entry)

        return {
            "strategy": entry.name,
            "config_hash": entry.config_hash,
            "live_env_path": str(target_env),
            "applied": apply,
            "backup_path": str(backup_path) if backup_path else None,
            "changes": changes,
        }
