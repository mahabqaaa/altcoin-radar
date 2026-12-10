"""DexScreener: where microcaps actually move first.

The CEX scanner finds liquid alts. This one finds the on-chain names that are
being accumulated before the first big green candle, using only public
endpoints:

* ``token-boosts/latest/v1`` - tokens someone is paying to promote. Marketing
  spend is not a buy signal on its own, but it reliably precedes attention.
* ``latest/dex/tokens/{addrs}`` - volume, transaction counts, buy/sell split,
  liquidity and pair age for up to 30 tokens in a single call.
"""

from __future__ import annotations

import logging

from .. import http

log = logging.getLogger(__name__)

BASE = "https://api.dexscreener.com"
CHUNK = 30


def boosted_tokens(limit: int = 90) -> list[dict]:
    """Tokens with an active DexScreener boost, most funded first."""
    try:
        payload = http.get_json(f"{BASE}/token-boosts/latest/v1", timeout=20)
    except http.HttpError as exc:
        log.warning("dexscreener boosts failed: %s", exc)
        return []
    if not isinstance(payload, list):
        return []
    out = []
    for row in payload[:limit]:
        address = row.get("tokenAddress")
        chain = row.get("chainId")
        if address and chain:
            out.append(
                {
                    "address": address,
                    "chain": chain,
                    "boost_amount": float(row.get("totalAmount") or row.get("amount") or 0),
                }
            )
    return out


def _num(value) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _pair_metrics(pair: dict) -> dict | None:
    volume = pair.get("volume") or {}
    txns = pair.get("txns") or {}
    change = pair.get("priceChange") or {}
    liquidity = pair.get("liquidity") or {}
    base = (pair.get("baseToken") or {}).get("symbol")

    price = _num(pair.get("priceUsd"))
    liq = _num(liquidity.get("usd"))
    if not price or liq <= 0 or not base:
        return None

    def side(interval: str) -> tuple[float, float]:
        row = txns.get(interval) or {}
        return _num(row.get("buys")), _num(row.get("sells"))

    buys_h1, sells_h1 = side("h1")
    buys_h24, sells_h24 = side("h24")

    return {
        "symbol": base.upper(),
        "name": (pair.get("baseToken") or {}).get("name") or base,
        "chain": pair.get("chainId"),
        "dex": pair.get("dexId"),
        "pair_address": pair.get("pairAddress"),
        "token_address": (pair.get("baseToken") or {}).get("address") or "",
        "url": pair.get("url"),
        "price": price,
        "liquidity_usd": liq,
        "fdv": _num(pair.get("fdv")) or _num(pair.get("marketCap")),
        "volume_m5": _num(volume.get("m5")),
        "volume_h1": _num(volume.get("h1")),
        "volume_h6": _num(volume.get("h6")),
        "volume_h24": _num(volume.get("h24")),
        "change_m5": _num(change.get("m5")),
        "change_h1": _num(change.get("h1")),
        "change_h6": _num(change.get("h6")),
        "change_h24": _num(change.get("h24")),
        "buys_h1": buys_h1,
        "sells_h1": sells_h1,
        "buys_h24": buys_h24,
        "sells_h24": sells_h24,
        "pair_created_at": int(pair.get("pairCreatedAt") or 0),
    }


def pairs_for(tokens: list[dict]) -> list[dict]:
    """Best (deepest liquidity) USD-quoted pair per token address."""
    best: dict[str, dict] = {}
    addresses = [t["address"] for t in tokens]
    for start in range(0, len(addresses), CHUNK):
        batch = addresses[start : start + CHUNK]
        try:
            payload = http.get_json(
                f"{BASE}/latest/dex/tokens/{','.join(batch)}", timeout=25
            )
        except http.HttpError as exc:
            log.warning("dexscreener tokens failed: %s", exc)
            continue
        for pair in (payload or {}).get("pairs") or []:
            quote = ((pair.get("quoteToken") or {}).get("symbol") or "").upper()
            if quote not in ("USDT", "USDC", "USD", "DAI", "USDG"):
                continue
            metrics = _pair_metrics(pair)
            if not metrics:
                continue
            address = (pair.get("baseToken") or {}).get("address") or ""
            current = best.get(address)
            if current is None or metrics["liquidity_usd"] > current["liquidity_usd"]:
                best[address] = metrics
    return list(best.values())
