"""Kraken public OHLC + asset-pair map.

Chosen as the primary candle source because its public endpoints answer from
anywhere (no geo-block of the kind that kills Binance from US-based CI runners)
and it lists a few hundred alts. One 720-bar 1h request per symbol is enough:
4h structure is derived locally by aggregation.
"""

from __future__ import annotations

import logging
import time

from .. import http
from ..indicators import Candle

log = logging.getLogger(__name__)

BASE = "https://api.kraken.com/0/public"
MAX_BARS = 720
# Kraken still uses the pre-2013 tickers for two of the biggest names.
ALIASES = {"XBT": "BTC", "XDG": "DOGE"}
_pairs: dict[str, str] | None = None


def _result(payload: object) -> dict:
    if not isinstance(payload, dict):
        raise http.HttpError("kraken: unexpected payload")
    errors = payload.get("error") or []
    if errors:
        raise http.HttpError(f"kraken: {errors}")
    result = payload.get("result")
    if not isinstance(result, dict):
        raise http.HttpError("kraken: missing result")
    return result


def pair_map() -> dict[str, str]:
    """symbol (upper) -> Kraken pair key. USD pair preferred over USDT."""
    global _pairs
    if _pairs is not None:
        return _pairs

    result = _result(http.get_json(f"{BASE}/AssetPairs", timeout=25))
    mapping: dict[str, str] = {}
    for key, meta in result.items():
        if not isinstance(meta, dict):
            continue
        wsname = meta.get("wsname") or ""
        if "/" not in wsname:
            continue
        base, quote = wsname.split("/", 1)
        if quote not in ("USD", "USDT"):
            continue
        base = ALIASES.get(base.upper(), base.upper())
        if quote == "USD" or base not in mapping:
            mapping[base] = key
    _pairs = mapping
    return mapping


def candles(symbol: str, interval: int = 60, bars: int = MAX_BARS) -> list[Candle]:
    """Return ``bars`` candles of ``interval`` minutes, oldest first."""
    key = pair_map().get(symbol.upper())
    if not key:
        raise http.HttpError(f"kraken: no pair for {symbol}")

    result = _result(
        http.get_json(
            f"{BASE}/OHLC",
            params={"pair": key, "interval": interval},
            timeout=20,
        )
    )
    rows = next((v for k, v in result.items() if k != "last" and isinstance(v, list)), None)
    if not rows:
        raise http.HttpError(f"kraken: no candles for {symbol}")

    out: list[Candle] = []
    for row in rows:
        if not isinstance(row, list) or len(row) < 7:
            continue
        out.append(
            (float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[6]))
        )
    if len(out) > bars:
        out = out[-bars:]
    time.sleep(0.12)  # stay well inside the public call counter
    return out


def has_symbol(symbol: str) -> bool:
    try:
        return symbol.upper() in pair_map()
    except http.HttpError:
        return False
