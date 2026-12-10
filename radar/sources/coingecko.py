"""CoinGecko free API: the market universe and BTC-relative performance.

Two calls get us 500 coins with price, market cap, 24h and 7d returns. That is
all the context the scanner needs to rank an alt against the rest of the market
and against BTC, so the keyless rate limit is never a problem.
"""

from __future__ import annotations

import logging
import os

from .. import http

log = logging.getLogger(__name__)

BASE = "https://api.coingecko.com/api/v3"
PER_PAGE = 250


def _key_params() -> dict:
    key = os.environ.get("COINGECKO_API_KEY", "").strip()
    return {"x_cg_demo_api_key": key} if key else {}


def markets(pages: int = 2) -> list[dict]:
    """Top coins by market cap, flattened to the fields the scanner uses."""
    rows: list[dict] = []
    for page in range(1, pages + 1):
        params = {
            "vs_currency": "usd",
            "order": "market_cap_desc",
            "per_page": PER_PAGE,
            "page": page,
            "sparkline": "false",
            "price_change_percentage": "24h,7d",
            **_key_params(),
        }
        try:
            payload = http.get_json(f"{BASE}/coins/markets", params=params, timeout=25)
        except http.HttpError as exc:
            log.warning("coingecko markets page %s failed: %s", page, exc)
            break
        if not isinstance(payload, list) or not payload:
            break
        for coin in payload:
            try:
                rows.append(
                    {
                        "id": coin.get("id"),
                        "symbol": (coin.get("symbol") or "").upper(),
                        "name": coin.get("name"),
                        "price": float(coin.get("current_price") or 0.0),
                        "market_cap": float(coin.get("market_cap") or 0.0),
                        "volume_24h": float(coin.get("total_volume") or 0.0),
                        "change_24h": coin.get("price_change_percentage_24h_in_currency"),
                        "change_7d": coin.get("price_change_percentage_7d_in_currency"),
                        "rank": coin.get("market_cap_rank"),
                    }
                )
            except (TypeError, ValueError):
                continue
    return rows


def btc_returns() -> tuple[float, float]:
    """(24h %, 7d %) for bitcoin, used as the relative-strength benchmark."""
    try:
        payload = http.get_json(
            f"{BASE}/simple/price",
            params={
                "ids": "bitcoin",
                "vs_currencies": "usd",
                "include_24hr_change": "true",
                "include_7d_change": "true",
                **_key_params(),
            },
            timeout=20,
        )
        data = (payload or {}).get("bitcoin") or {}
        return float(data.get("usd_24h_change") or 0.0), float(data.get("usd_7d_change") or 0.0)
    except (http.HttpError, TypeError, ValueError) as exc:
        log.warning("coingecko btc returns failed: %s", exc)
        return 0.0, 0.0
