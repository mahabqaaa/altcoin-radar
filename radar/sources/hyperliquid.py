"""Hyperliquid public ``info`` endpoint: the best free smart-money feed.

One POST to ``metaAndAssetCtxs`` returns funding, open interest and 24h notional
volume for every listed perp, which gives us three of the strongest-positioning
signals available without a key:

* funding rate, ranked *against every other perp* (low/negative = shorts pay,
  i.e. fuel for a squeeze; high positive = longs are crowded, i.e. no fuel left)
* open interest, and how it moved while price went nowhere (positions building)
* premium to oracle (who is pressing: buyers lifting the mark, or sellers)
"""

from __future__ import annotations

import logging

from .. import http

log = logging.getLogger(__name__)

BASE = "https://api.hyperliquid.xyz/info"


def _post(body: dict) -> object:
    return http.post_json(BASE, body, timeout=20)


def market_context() -> dict[str, dict]:
    """coin -> {funding, funding_apr, oi_usd, day_volume_usd, premium, mark}.

    ``funding_apr`` is the hourly funding rate annualised, in percent.
    """
    payload = _post({"type": "metaAndAssetCtxs"})
    if not isinstance(payload, list) or len(payload) < 2:
        raise http.HttpError("hyperliquid: unexpected metaAndAssetCtxs payload")
    meta, ctxs = payload[0], payload[1]
    universe = (meta or {}).get("universe") or []
    if not isinstance(ctxs, list):
        raise http.HttpError("hyperliquid: missing contexts")

    out: dict[str, dict] = {}
    for entry, ctx in zip(universe, ctxs):
        if not isinstance(entry, dict) or not isinstance(ctx, dict):
            continue
        coin = entry.get("name")
        if not coin:
            continue
        try:
            funding = float(ctx.get("funding") or 0.0)
            oi = float(ctx.get("openInterest") or 0.0)
            mark = float(ctx.get("markPx") or 0.0)
        except (TypeError, ValueError):
            continue
        try:
            day_vol = float(ctx.get("dayNtlVlm") or 0.0)
        except (TypeError, ValueError):
            day_vol = 0.0
        try:
            premium = float(ctx.get("premium") or 0.0)
        except (TypeError, ValueError):
            premium = 0.0
        out[coin.upper()] = {
            "funding": funding,
            "funding_apr": funding * 24.0 * 365.0 * 100.0,
            "oi_usd": oi * mark,
            "day_volume_usd": day_vol,
            "premium": premium,
            "mark": mark,
        }
    return out


def funding_ranks(context: dict[str, dict]) -> dict[str, float]:
    """coin -> percentile (0..1) of its funding rate across all listed perps.

    0.0 means it is paying the least funding of every perp listed (shorts
    crowded), 1.0 means the most (longs crowded).
    """
    rates = sorted(v["funding"] for v in context.values())
    if not rates:
        return {}
    ranks: dict[str, float] = {}
    for coin, data in context.items():
        below = sum(1 for r in rates if r <= data["funding"])
        ranks[coin] = below / len(rates)
    return ranks


def candles(coin: str, interval: str = "1h", bars: int = 720) -> list[tuple]:
    """Fallback candle source for perps Kraken does not list."""
    import time

    now_ms = int(time.time() * 1000)
    step_min = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240}.get(interval, 60)
    start = now_ms - bars * step_min * 60_000
    payload = _post(
        {"type": "candleSnapshot", "req": {"coin": coin, "interval": interval, "startTime": start}}
    )
    if not isinstance(payload, list):
        raise http.HttpError(f"hyperliquid: no candles for {coin}")
    out = []
    for row in payload:
        try:
            out.append(
                (
                    float(row["o"]),
                    float(row["h"]),
                    float(row["l"]),
                    float(row["c"]),
                    float(row["v"]),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return out
