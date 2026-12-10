"""On-chain microcap scan.

Different animal from the CEX scan: no exchange listing, no funding, no clean
structure. What you *do* get on-chain is the thing that actually precedes a
pump - a sudden imbalance between buys and sells while liquidity is still thin
enough for the imbalance to move price.

The filters here exist to keep you out of the traps, because on this side of the
market the default outcome of a "signal" is a rug.
"""

from __future__ import annotations

import logging
import time

from . import levels as level_mod

log = logging.getLogger(__name__)

WEIGHTS = {
    "acceleration": 0.24,
    "buy_pressure": 0.22,
    "liquidity": 0.18,
    "traction": 0.16,
    "freshness": 0.10,
    "marketing": 0.10,
}

MIN_AGE_DAYS = 3
MAX_AGE_DAYS = 240
MIN_LIQ_OVER_FDV = 0.02


def band(value: float, low: float, high: float) -> float:
    if high <= low:
        return 50.0
    return max(0.0, min(100.0, (value - low) / (high - low) * 100.0))


def _age_days(created_ms: int) -> float | None:
    if not created_ms:
        return None
    return (time.time() * 1000 - created_ms) / 86_400_000.0


def analyse(pair: dict, cfg: dict, boost_amount: float = 0.0) -> dict | None:
    """Score one DEX pair. Returns None when it fails a hard safety filter."""
    dex_cfg = cfg.get("dex", {})
    min_liq = dex_cfg.get("min_liquidity_usd", 75_000)
    min_vol = dex_cfg.get("min_volume_h24", 400_000)

    liq = pair["liquidity_usd"]
    vol24 = pair["volume_h24"]
    if liq < min_liq or vol24 < min_vol:
        return None

    age = _age_days(pair["pair_created_at"])
    if age is not None and not (MIN_AGE_DAYS <= age <= MAX_AGE_DAYS):
        return None
    if pair["fdv"] > 0 and liq / pair["fdv"] < MIN_LIQ_OVER_FDV:
        return None

    # Hard trap filters: these are the shapes that precede a rug, not a pump.
    if pair["change_h24"] > 400:
        return None
    if pair["change_h1"] > 45:
        return None

    hourly_baseline = pair["volume_h24"] / 24.0
    acceleration = (pair["volume_h1"] / hourly_baseline) if hourly_baseline > 0 else 0.0
    last5_baseline = pair["volume_h1"] / 12.0
    burst = (pair["volume_m5"] / last5_baseline) if last5_baseline > 0 else 0.0

    txn_h1 = pair["buys_h1"] + pair["sells_h1"]
    buy_share_h1 = pair["buys_h1"] / txn_h1 if txn_h1 else 0.5
    txn_h24 = pair["buys_h24"] + pair["sells_h24"]
    buy_share_h24 = pair["buys_h24"] / txn_h24 if txn_h24 else 0.5

    components = {
        "acceleration": round(band(0.6 * acceleration + 0.4 * burst, 0.6, 5.0), 1),
        "buy_pressure": round(band(0.65 * buy_share_h1 + 0.35 * buy_share_h24, 0.42, 0.68), 1),
        "liquidity": round(band(liq / pair["fdv"] if pair["fdv"] else 0.0, 0.01, 0.12), 1),
        "traction": round(band(pair["volume_h24"] / max(liq, 1.0), 0.5, 6.0), 1),
        "freshness": round(
            100.0 if age is not None and 5 <= age <= 60 else 55.0 if age is not None else 50.0, 1
        ),
        "marketing": round(min(100.0, band(boost_amount, 0.0, 500.0)), 1),
    }
    total = sum(components[k] * WEIGHTS[k] for k in WEIGHTS)

    reasons = {
        "acceleration": f"1h volume {acceleration:.1f}x its 24h hourly average, last 5m {burst:.1f}x",
        "buy_pressure": f"{buy_share_h1 * 100:.0f}% of 1h transactions are buys ({txn_h1:.0f} txns)",
        "liquidity": f"${liq:,.0f} liquidity = {liq / pair['fdv'] * 100:.1f}% of FDV"
        if pair["fdv"]
        else f"${liq:,.0f} liquidity",
        "traction": f"${pair['volume_h24']:,.0f} 24h volume on ${liq:,.0f} liquidity",
        "freshness": f"{age:.0f} days old" if age is not None else "pair age unknown",
        "marketing": f"${boost_amount:,.0f} paid boost" if boost_amount else "no paid boost",
    }

    warnings: list[str] = []
    if pair["change_m5"] > 8:
        warnings.append(f"+{pair['change_m5']:.1f}% in 5 minutes - the first candle already happened")
    if buy_share_h1 < 0.5 and pair["change_h1"] > 3:
        warnings.append("price up on sell-skew - one wallet is holding the bid")
    if age is not None and age < 14:
        warnings.append("under two weeks old - treat as a gamble, not a trade")
    if boost_amount >= 300:
        warnings.append("heavily promoted right now - expect a coordinated dump later")

    # Still early enough to matter: small move so far, real flow behind it.
    early = pair["change_h1"] < 12 and pair["change_h6"] < 30 and acceleration > 1.1
    tier = "A" if (total >= 74 and early) else ("B" if total >= 62 else "C")

    risk_cfg = cfg.get("risk", {})
    lv = level_mod.dex_levels(
        pair["price"],
        stop_pct=dex_cfg.get("stop_pct", 18.0),
        account_usd=risk_cfg.get("account_usd", 1000.0),
        risk_pct=risk_cfg.get("risk_pct", 1.0) * 0.5,
    )

    return {
        "symbol": pair["symbol"],
        "market": f"{pair['chain']}/{pair['dex']}",
        "kind": "dex",
        "name": pair["name"],
        "price": pair["price"],
        "score": round(total, 1),
        "tier": tier,
        "trigger": "flow_imbalance" if early else "extended",
        "components": components,
        "reasons": reasons,
        "warnings": warnings,
        "levels": lv,
        "features": {
            "change_h1": pair["change_h1"],
            "change_h24": pair["change_h24"],
            "volume_h24": pair["volume_h24"],
            "liquidity_usd": pair["liquidity_usd"],
            "buys_h1": pair["buys_h1"],
            "sells_h1": pair["sells_h1"],
        },
        "link": pair.get("url") or "",
    }
