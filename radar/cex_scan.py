"""The scan itself: turn candles plus positioning into a scored setup.

The model is deliberately boring and old, because the exciting versions do not
survive contact with real money:

    accumulation  ->  compression  ->  ignition

We buy the *edge* of ignition, not the middle of it. Every candidate is scored
on the same seven axes so the output is comparable, and each axis carries a
one-line reason so the alert explains itself instead of asserting a number.
"""

from __future__ import annotations

import logging

from . import levels as level_mod
from .indicators import (
    aggregate,
    atr,
    bollinger,
    bollinger_width_series,
    close_location_value,
    cumulative,
    ema,
    linreg_slope,
    obv,
    percentile_rank,
    range_high,
    rsi,
    sma,
    volume_delta,
    volume_zscore,
)
from .indicators import Candle

log = logging.getLogger(__name__)

WEIGHTS = {
    "volume": 0.18,
    "compression": 0.15,
    "relative_strength": 0.15,
    "structure": 0.12,
    "accumulation": 0.15,
    "positioning": 0.15,
    "liquidity": 0.10,
}

TIER_SCORE = {"A": 78.0, "B": 66.0}
WATCH_SCORE = 55.0


def band(value: float, low: float, high: float) -> float:
    """Map a value onto 0..100 between two anchors, clamped."""
    if high <= low:
        return 50.0
    pct = (value - low) / (high - low) * 100.0
    return max(0.0, min(100.0, pct))


def _features(candles_1h: list[Candle], meta: dict, btc_24h: float, btc_7d: float) -> dict:
    closes = [c[3] for c in candles_1h]
    volumes = [c[4] for c in candles_1h]
    candles_4h = aggregate(candles_1h, 4)
    closes_4h = [c[3] for c in candles_4h]

    price = closes[-1]
    widths = bollinger_width_series(closes_4h, 20)
    bands = bollinger(closes_4h, 20)
    bbw_pct = percentile_rank(widths[:-1], widths[-1]) if len(widths) > 20 else 0.5

    ema_fast_series = ema(closes_4h, 50)
    ema_fast = ema_fast_series[-1] if ema_fast_series and ema_fast_series[-1] else price
    sma_slow_series = sma(closes_4h, 60)
    sma_slow = sma_slow_series[-1] if sma_slow_series and sma_slow_series[-1] else price
    fast_slope = 0.0
    if len([v for v in ema_fast_series if v]) >= 25:
        tail = [v for v in ema_fast_series if v][-25:]
        fast_slope = linreg_slope(tail)

    obv_series = obv(candles_1h)
    cvd_series = cumulative(volume_delta(candles_1h))
    window = min(72, len(closes))
    price_slope = linreg_slope(closes[-window:])
    obv_slope = linreg_slope(obv_series[-window:])

    return {
        "price": price,
        "candles_4h": candles_4h,
        "atr_4h": atr(candles_4h, 14),
        "rsi_4h": rsi(closes_4h, 14),
        "vol_z_6": volume_zscore(volumes, 6, 100),
        "vol_z_24": volume_zscore(volumes, 24, 100),
        "bbw_pct": bbw_pct,
        "bollinger": bands,
        "ema_fast": ema_fast,
        "sma_slow": sma_slow,
        "ema_fast_slope": fast_slope,
        "obv_slope": obv_slope,
        "cvd_slope": linreg_slope(cvd_series[-window:]),
        "price_slope": price_slope,
        "range_high_20": range_high(candles_4h[:-1], 20) if len(candles_4h) > 21 else price,
        "turnover": (meta.get("volume_24h") or 0.0) / meta["market_cap"] if meta.get("market_cap") else 0.0,
        "change_24h": meta.get("change_24h") or 0.0,
        "change_7d": meta.get("change_7d") or 0.0,
        "rs_24h": (meta.get("change_24h") or 0.0) - btc_24h,
        "rs_7d": (meta.get("change_7d") or 0.0) - btc_7d,
        "close_strength": sum(close_location_value(c) for c in candles_1h[-12:]) / 12.0,
    }


def _judge_volume(f: dict) -> tuple[float, str]:
    z = 0.55 * f["vol_z_6"] + 0.45 * f["vol_z_24"]
    score = band(z, -0.6, 3.8)
    if z >= 2.5:
        why = f"volume z {z:.1f} - aggressive accumulation"
    elif z >= 1.2:
        why = f"volume z {z:.1f} - interest returning"
    elif z >= 0.2:
        why = f"volume z {z:.1f} - mild pickup"
    else:
        why = f"volume z {z:.1f} - dormant"
    return score, why


def _judge_compression(f: dict) -> tuple[float, str]:
    pct = f["bbw_pct"]
    score = (1.0 - pct) * 100.0
    if pct <= 0.15:
        why = f"Bollinger width percentile {pct * 100:.0f} - coiled tight"
    elif pct <= 0.35:
        why = f"Bollinger width percentile {pct * 100:.0f} - contracting"
    elif pct >= 0.8:
        why = f"Bollinger width percentile {pct * 100:.0f} - expanded, move already spent"
    else:
        why = f"Bollinger width percentile {pct * 100:.0f} - average"
    return score, why


def _judge_relative_strength(f: dict) -> tuple[float, str]:
    blended = 0.7 * f["rs_7d"] + 0.5 * f["rs_24h"]
    score = band(blended, -20.0, 25.0)
    if blended >= 8:
        why = f"outperforming BTC by {blended:+.1f}pp - real demand, not beta"
    elif blended >= 0:
        why = f"{blended:+.1f}pp vs BTC - holding up"
    else:
        why = f"{blended:+.1f}pp vs BTC - lagging, weak hands own it"
    return score, why


def _judge_structure(f: dict) -> tuple[float, str]:
    price = f["price"]
    score = 15.0
    bits = []
    if price > f["ema_fast"]:
        score += 30
        bits.append("above EMA50(4h)")
    if f["ema_fast"] > f["sma_slow"]:
        score += 25
        bits.append("EMA50 over SMA60")
    if f["ema_fast_slope"] > 0:
        score += 15
        bits.append("EMA50 rising")
    if f["range_high_20"] and price > f["range_high_20"] * 0.95:
        score += 15
        bits.append("pressing the 20-bar high")
    score = min(score, 100.0)
    why = ", ".join(bits) if bits else "below key averages, no trend to ride"
    return score, why


def _judge_accumulation(f: dict) -> tuple[float, str]:
    divergence = (f["obv_slope"] - f["price_slope"] + f["cvd_slope"] - f["price_slope"]) / 2.0
    score = max(0.0, min(100.0, 50.0 + 26000.0 * divergence))
    if divergence > 0.0008:
        why = "OBV/CVD rising while price is flat - someone is absorbing supply"
    elif divergence > 0.0:
        why = "volume flow mildly ahead of price"
    elif divergence > -0.0008:
        why = "volume flow in line with price - no divergence"
    else:
        why = "volume flow weaker than price - distribution risk"
    return score, why


def _judge_positioning(f: dict) -> tuple[float, str]:
    rank = f.get("funding_rank")
    ratio = f.get("oi_to_volume")
    if rank is None:
        return 50.0, "no perp listed - positioning unknown, price action only"
    score = max(0.0, min(100.0, 50.0 + (0.5 - rank) * 80.0))
    apr = f.get("funding_apr") or 0.0
    if rank <= 0.2:
        why = f"funding percentile {rank * 100:.0f} of all perps ({apr:+.0f}% APR) - shorts are paying, squeeze fuel"
    elif rank <= 0.45:
        why = f"funding below median ({apr:+.0f}% APR) - longs are not crowded"
    elif rank >= 0.85:
        why = f"funding in the top {(1 - rank) * 100:.0f}% of all perps ({apr:+.0f}% APR) - longs crowded, no fuel"
    else:
        why = f"funding mid-range ({apr:+.0f}% APR)"
    if ratio and ratio > 0.6:
        why += f"; OI/24h volume {ratio:.2f} - leveraged, expect violence both ways"
    return score, why


def _judge_liquidity(f: dict) -> tuple[float, str]:
    turnover = f["turnover"]
    score = band(turnover, 0.004, 0.12)
    if turnover >= 0.08:
        why = f"{turnover * 100:.1f}% of mcap traded daily - deep enough to exit"
    elif turnover >= 0.02:
        why = f"{turnover * 100:.1f}% of mcap traded daily - acceptable"
    else:
        why = f"{turnover * 100:.1f}% of mcap traded daily - thin, size down"
    return score, why


def _trigger(f: dict) -> str:
    price = f["price"]
    high = f["range_high_20"]
    if not high:
        return "none"
    if price > high and f["vol_z_6"] > 1.2:
        return "breakout"
    gap = (high - price) / price * 100.0
    if 0 <= gap <= 3.0 and f["bbw_pct"] <= 0.35:
        return "pre_breakout"
    if price > high:
        return "breakout_no_volume"
    return "none"


def analyse(
    symbol: str,
    candles_1h: list[Candle],
    meta: dict,
    btc_24h: float,
    btc_7d: float,
    hl_context: dict[str, dict],
    hl_ranks: dict[str, float],
    cfg: dict,
) -> dict | None:
    """Score one symbol. Returns None when there is not enough history."""
    if len(candles_1h) < 240:
        return None

    f = _features(candles_1h, meta, btc_24h, btc_7d)

    perp = hl_context.get(symbol.upper())
    if perp:
        f["funding_rank"] = hl_ranks.get(symbol.upper())
        f["funding_apr"] = perp["funding_apr"]
        f["funding"] = perp["funding"]
        day_vol = perp["day_volume_usd"]
        f["oi_to_volume"] = perp["oi_usd"] / day_vol if day_vol > 0 else None

    judges = {
        "volume": _judge_volume(f),
        "compression": _judge_compression(f),
        "relative_strength": _judge_relative_strength(f),
        "structure": _judge_structure(f),
        "accumulation": _judge_accumulation(f),
        "positioning": _judge_positioning(f),
        "liquidity": _judge_liquidity(f),
    }
    components = {name: round(res[0], 1) for name, res in judges.items()}
    reasons = {name: res[1] for name, res in judges.items()}

    total = sum(components[name] * WEIGHTS[name] for name in WEIGHTS)

    warnings: list[str] = []
    if f["change_24h"] > 35:
        warnings.append(f"already {f['change_24h']:+.0f}% in 24h - chasing, not accumulating")
        total -= 8
    if f["rsi_4h"] is not None and f["rsi_4h"] > 78:
        warnings.append(f"RSI(4h) {f['rsi_4h']:.0f} - overbought, wait for a pullback")
        total -= 5
    if f["turnover"] < 0.01:
        warnings.append("low turnover - slippage will eat the edge")
    if f["close_strength"] < -0.3 and f["vol_z_6"] > 2:
        warnings.append("heavy volume closing near lows - possible distribution")

    trigger = _trigger(f)
    risk_cfg = cfg.get("risk", {})
    lv = level_mod.build(
        f["candles_4h"],
        f["atr_4h"],
        f["price"],
        atr_mult=risk_cfg.get("atr_mult", 1.6),
        max_stop_pct=risk_cfg.get("max_stop_pct", 12.0),
        account_usd=risk_cfg.get("account_usd", 1000.0),
        risk_pct=risk_cfg.get("risk_pct", 1.0),
    )
    if lv is None:
        return None

    # A setup is only tradeable if it is either breaking out or coiled at the
    # edge; a good score in the middle of a range is just a nice chart.
    if trigger == "breakout":
        tier = "A" if total >= TIER_SCORE["A"] else ("B" if total >= TIER_SCORE["B"] else "C")
    elif trigger in ("pre_breakout", "breakout_no_volume"):
        # Breaking out without volume, or coiled just under the level: both need
        # a better score to compensate for the missing confirmation.
        tier = "A" if total >= TIER_SCORE["A"] + 4 else ("B" if total >= TIER_SCORE["B"] else "C")
    else:
        tier = "C"

    if lv["chasing"]:
        warnings.append("price far past breakout - let it retest instead of buying here")
        if tier == "A":
            tier = "B"

    away = lv.get("distance_to_breakout_pct") or 0.0
    if away > 25.0:
        warnings.append(
            f"breakout level is {away:.0f}% above spot - nothing to buy until price gets there"
        )

    return {
        "symbol": symbol.upper(),
        "market": "CEX",
        "kind": "cex",
        "name": meta.get("name") or symbol,
        "price": f["price"],
        "score": round(total, 1),
        "tier": tier,
        "trigger": trigger,
        "components": components,
        "reasons": reasons,
        "warnings": warnings,
        "levels": lv,
        "features": {
            "rsi_4h": f["rsi_4h"],
            "vol_z_6": f["vol_z_6"],
            "vol_z_24": f["vol_z_24"],
            "bbw_pct": f["bbw_pct"],
            "rs_7d": f["rs_7d"],
            "turnover": f["turnover"],
            "change_24h": f["change_24h"],
            "funding_apr": f.get("funding_apr"),
            "funding_rank": f.get("funding_rank"),
        },
        "link": f"https://www.tradingview.com/chart/?symbol=KRAKEN:{symbol.upper()}USD",
    }
