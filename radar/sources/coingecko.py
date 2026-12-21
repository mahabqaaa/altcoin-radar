"""CoinGecko free API: the market universe the scanner filters down from.

Two calls get us 500 coins with price, market cap, 24h turnover and 24h change.
That is all the scan needs to pick the universe and size its liquidity, so the
keyless rate limit is never a problem.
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
