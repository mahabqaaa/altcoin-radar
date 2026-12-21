"""Config loading: config.json over sane defaults, env vars win for secrets."""

from __future__ import annotations

import json
import os
from pathlib import Path

DEFAULTS: dict = {
    "universe": {
        "pages": 2,
        "min_volume_usd": 15_000_000,
        "min_market_cap_usd": 40_000_000,
        "max_market_cap_usd": 6_000_000_000,
        "max_symbols": 80,
        "exclude_symbols": [
            "BTC", "WBTC", "CBBTC", "ETH", "WETH", "STETH", "WSTETH", "RETH",
            "USDT", "USDC", "DAI", "FDUSD", "TUSD", "USDE", "USDS", "BUSD",
            "PYUSD", "USDD", "FRAX", "LUSD", "GHO", "WBETH", "SOLVBTC",
            "EURC", "EURT", "XAUT", "PAXG",
        ],
    },
    "sr": {
        "max_distance_pct": 1.5,
        "min_touches": 2,
        "tolerance_pct": 0.5,
        "confluence_pct": 1.0,
        "pivot_left": 3,
        "pivot_right": 3,
        "lookback_1h": 240,
        "lookback_4h": 120,
        "stop_atr_mult": 0.75,
        "max_stop_pct": 6.0,
    },
    "dex": {
        "enabled": True,
        "min_liquidity_usd": 75_000,
        "min_volume_h24": 400_000,
        "stop_pct": 18.0,
        "boost_limit": 90,
    },
    "risk": {
        "account_usd": 1000.0,
        "risk_pct": 1.0,
        "atr_mult": 1.6,
        "max_stop_pct": 12.0,
    },
    "notify": {
        "cooldown_hours": 12,
        "max_per_run": 6,
        "score_step": 8,
        "min_tier": "B",
    },
}

ROOT = Path(__file__).resolve().parent.parent


def _merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load(path: str | None = None) -> dict:
    target = Path(path) if path else ROOT / "config.json"
    if not target.exists():
        return DEFAULTS
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return DEFAULTS
    return _merge(DEFAULTS, data)


def state_path() -> Path:
    override = os.environ.get("RADAR_STATE_PATH")
    return Path(override) if override else ROOT / "state.json"
