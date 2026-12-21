"""Support and resistance scan: how close spot is to the level the chart drew.

The scanner no longer guesses which coin is about to pump. It measures what the
chart states as fact: the swing highs and lows price turned at more than once
on the 1h and 4h candles, and where spot sits against them. A coin 0.4% under
a 4h high that rejected it three times is the alert.

A high is only a level if price was rejected from it. A random bar high is
noise, so a bar is a swing only when it is the extreme of the bars around it;
nearby swings are clustered into one level and the cluster counts how many
separate times the market turned there. One touch is a guess, two is a memory,
so a level needs at least two touches before it is worth a message.
"""

from __future__ import annotations

from . import levels as level_mod
from .indicators import Candle, aggregate, atr, volume_zscore

WEIGHTS = {
    "level": 0.30,        # how close spot is to the level
    "confluence": 0.25,   # the same zone on the other timeframe
    "touches": 0.20,      # how often the market turned there
    "liquidity": 0.15,
    "volume": 0.10,
}

TIER_SCORE = {"A": 78.0, "B": 66.0}


def band(value: float, low: float, high: float) -> float:
    """Map a value onto 0..100 between two anchors, clamped."""
    if high <= low:
        return 50.0
    pct = (value - low) / (high - low) * 100.0
    return max(0.0, min(100.0, pct))


def swings(
    candles: list[Candle], left: int, right: int
) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
    """(index, price) of swing highs and swing lows, oldest first."""
    highs: list[tuple[int, float]] = []
    lows: list[tuple[int, float]] = []
    for i in range(left, len(candles) - right):
        high = candles[i][1]
        low = candles[i][2]
        if all(high > candles[j][1] for j in range(i - left, i + right + 1) if j != i):
            highs.append((i, high))
        if all(low < candles[j][2] for j in range(i - left, i + right + 1) if j != i):
            lows.append((i, low))
    return highs, lows


def cluster(points: list[tuple[int, float]], tolerance_pct: float) -> list[dict]:
    """Merge pivots within ``tolerance_pct`` of each other into one level.

    Sorted by price, so the tolerance is a band around the level's running mean
    rather than a step between neighbours: neighbouring swings can never chain a
    cluster into a range wider than the tolerance.
    """
    groups: list[list[tuple[int, float]]] = []
    for point in sorted(points, key=lambda p: p[1]):
        if groups:
            prices = [p for _, p in groups[-1]]
            mid = sum(prices) / len(prices)
            if (point[1] - mid) / mid * 100.0 <= tolerance_pct:
                groups[-1].append(point)
                continue
        groups.append([point])

    return [
        {
            "price": sum(p for _, p in group) / len(group),
            "touches": len(group),
            "last_index": max(i for i, _ in group),
        }
        for group in groups
    ]


def timeframe_levels(
    candles: list[Candle],
    *,
    left: int,
    right: int,
    lookback: int,
    tolerance_pct: float,
) -> tuple[list[dict], list[dict]]:
    """(supports, resistances) of one timeframe: clustered swing lows and highs."""
    window = candles[-lookback:] if lookback else candles
    offset = len(candles) - len(window)
    highs, lows = swings(window, left, right)
    supports = cluster(lows, tolerance_pct)
    resistances = cluster(highs, tolerance_pct)
    for level in supports + resistances:
        level["last_index"] += offset
    return supports, resistances


def nearest(
    lines: list[dict], price: float, *, above: bool, max_distance_pct: float
) -> dict | None:
    """Closest level on one side of price, inside the distance band."""
    best = None
    for level in lines:
        gap = (level["price"] - price) / price * 100.0
        if above and not 0.0 <= gap <= max_distance_pct:
            continue
        if not above and not -max_distance_pct <= gap <= 0.0:
            continue
        if best is None or abs(gap) < abs(best["gap"]):
            best = {**level, "gap": gap}
    return best


def _volume_reason(z: float) -> str:
    if z >= 2.5:
        return f"volume z {z:.1f} - aggressive trade at the level"
    if z >= 1.2:
        return f"volume z {z:.1f} - interest returning"
    if z >= 0.2:
        return f"volume z {z:.1f} - mild pickup"
    return f"volume z {z:.1f} - quiet"


def analyse(
    symbol: str,
    candles_1h: list[Candle],
    meta: dict,
    cfg: dict,
) -> dict | None:
    """Score one symbol. Returns None unless spot is near a tested 1h or 4h level."""
    if len(candles_1h) < 240:
        return None

    sr_cfg = cfg.get("sr", {})
    max_dist = float(sr_cfg.get("max_distance_pct", 1.5))
    min_touches = int(sr_cfg.get("min_touches", 2))
    tolerance = float(sr_cfg.get("tolerance_pct", 0.5))
    confluence_pct = float(sr_cfg.get("confluence_pct", 1.0))
    left = int(sr_cfg.get("pivot_left", 3))
    right = int(sr_cfg.get("pivot_right", 3))

    candles_4h = aggregate(candles_1h, 4)
    price = candles_1h[-1][3]
    volumes = [c[4] for c in candles_1h]

    books = {
        "1h": timeframe_levels(
            candles_1h,
            left=left,
            right=right,
            lookback=int(sr_cfg.get("lookback_1h", 240)),
            tolerance_pct=tolerance,
        ),
        "4h": timeframe_levels(
            candles_4h,
            left=left,
            right=right,
            lookback=int(sr_cfg.get("lookback_4h", 120)),
            tolerance_pct=tolerance,
        ),
    }

    candidates = []
    for timeframe, (supports, resistances) in books.items():
        for side, lines, above in (
            ("support", supports, False),
            ("resistance", resistances, True),
        ):
            level = nearest(lines, price, above=above, max_distance_pct=max_dist)
            if level and level["touches"] >= min_touches:
                candidates.append((side, timeframe, level))
    if not candidates:
        return None

    side, timeframe, level = min(candidates, key=lambda c: abs(c[2]["gap"]))
    distance = abs(level["gap"])
    touches = level["touches"]

    # Does the other timeframe draw a level of the same kind in the same zone?
    other = "4h" if timeframe == "1h" else "1h"
    other_lines = books[other][0 if side == "support" else 1]
    agree: dict | None = None
    for cand in other_lines:
        if cand["touches"] < min_touches:
            continue
        on_side = cand["price"] <= price if side == "support" else cand["price"] >= price
        apart = abs(cand["price"] - level["price"]) / level["price"] * 100.0
        if on_side and apart <= confluence_pct and (agree is None or apart < agree["apart"]):
            agree = {**cand, "apart": apart}

    # The nearest tested level on the opposite side, where the other side waits.
    opposite: float | None = None
    if side == "support":
        above_levels = [
            lvl["price"]
            for _, (_supports, resistances) in books.items()
            for lvl in resistances
            if lvl["touches"] >= min_touches and lvl["price"] > level["price"]
        ]
        if above_levels:
            opposite = min(above_levels)
    else:
        below_levels = [
            lvl["price"]
            for _, (supports, _resistances) in books.items()
            for lvl in supports
            if lvl["touches"] >= min_touches and lvl["price"] < level["price"]
        ]
        if below_levels:
            opposite = max(below_levels)

    tf_candles = candles_1h if timeframe == "1h" else candles_4h
    tf_atr = atr(tf_candles, 14)
    age_bars = max(0, len(tf_candles) - 1 - level["last_index"])
    bar_hours = 1 if timeframe == "1h" else 4
    age_days = age_bars * bar_hours / 24.0

    level_score = 100.0 * (1.0 - min(distance / max_dist, 1.0)) if max_dist > 0 else 0.0
    if side == "support":
        level_why = f"{distance:.1f}% above a {timeframe} support tested {touches} times"
    else:
        level_why = f"{distance:.1f}% under a {timeframe} resistance tested {touches} times"

    if agree is None:
        confluence_score = 35.0
        confluence_why = (
            f"no {side} of the same kind within {confluence_pct:.0f}% on {other}"
            " - one timeframe only"
        )
    else:
        confluence_score = 100.0
        confluence_why = (
            f"the {other} {side} is {agree['apart']:.1f}% away"
            " - both timeframes, one zone"
        )

    touches_score = band(float(touches), 1.0, 5.0)
    touches_why = (
        f"{touches} separate {timeframe} swings formed this level,"
        f" the last {age_bars} bars ago"
    )

    turnover = (
        (meta.get("volume_24h") or 0.0) / meta["market_cap"] if meta.get("market_cap") else 0.0
    )
    liquidity_score = band(turnover, 0.004, 0.12)
    if turnover >= 0.08:
        liquidity_why = f"{turnover * 100:.1f}% of mcap traded daily - deep enough to exit"
    elif turnover >= 0.02:
        liquidity_why = f"{turnover * 100:.1f}% of mcap traded daily - acceptable"
    else:
        liquidity_why = f"{turnover * 100:.1f}% of mcap traded daily - thin, size down"

    vol_z = volume_zscore(volumes, 6, 100)
    volume_score = band(vol_z, -0.6, 3.8)

    components = {
        "level": round(level_score, 1),
        "confluence": round(confluence_score, 1),
        "touches": round(touches_score, 1),
        "liquidity": round(liquidity_score, 1),
        "volume": round(volume_score, 1),
    }
    reasons = {
        "level": level_why,
        "confluence": confluence_why,
        "touches": touches_why,
        "liquidity": liquidity_why,
        "volume": _volume_reason(vol_z),
    }
    total = sum(components[name] * WEIGHTS[name] for name in WEIGHTS)

    tier = "C"
    if total >= TIER_SCORE["B"]:
        tier = "B"
        if agree is not None and total >= TIER_SCORE["A"]:
            tier = "A"

    warnings: list[str] = []
    change_24h = meta.get("change_24h") or 0.0
    if change_24h > 30:
        warnings.append(
            f"already {change_24h:+.0f}% in 24h - the level may break before it holds"
        )
    if age_days > 30:
        warnings.append(f"last tested {age_days:.0f} days ago - stale, treat it as weaker")
    if turnover < 0.01:
        warnings.append("low turnover - slippage will eat a level trade")

    risk_cfg = cfg.get("risk", {})
    lv = level_mod.sr_build(
        side,
        level["price"],
        tf_atr,
        price,
        opposite=opposite,
        stop_mult=float(sr_cfg.get("stop_atr_mult", 0.75)),
        max_stop_pct=float(sr_cfg.get("max_stop_pct", 6.0)),
        account_usd=risk_cfg.get("account_usd", 1000.0),
        risk_pct=risk_cfg.get("risk_pct", 1.0),
    )
    if lv is None:
        return None
    lv["timeframe"] = timeframe
    lv["level_side"] = side
    lv["level_pct"] = level["gap"]
    lv["touches"] = touches

    return {
        "symbol": symbol.upper(),
        "market": "CEX",
        "kind": "sr",
        "name": meta.get("name") or symbol,
        "price": price,
        "score": round(total, 1),
        "tier": tier,
        "trigger": side,
        "timeframe": timeframe,
        "components": components,
        "reasons": reasons,
        "warnings": warnings,
        "levels": lv,
        "features": {
            "distance_pct": distance,
            "touches": touches,
            "age_bars": age_bars,
            "vol_z_6": vol_z,
            "turnover": turnover,
            "change_24h": change_24h,
        },
        "link": f"https://www.tradingview.com/chart/?symbol=KRAKEN:{symbol.upper()}USD",
    }
