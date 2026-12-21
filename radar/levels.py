"""Turn a setup into numbers someone can actually trade.

Every level is derived from structure first and volatility second, so the stop
sits where the idea is wrong rather than at an arbitrary percentage. Position
size falls out of the stop distance, which is the part most people get
backwards.
"""

from __future__ import annotations

from .indicators import Candle, range_high, range_low

LEVELS = (1.5, 3.0, 4.5)


def build(
    candles: list[Candle],
    atr: float | None,
    price: float,
    *,
    range_bars: int = 20,
    stop_lookback: int = 10,
    atr_mult: float = 1.6,
    max_stop_pct: float = 12.0,
    entry_buffer: float = 0.003,
    account_usd: float = 1000.0,
    risk_pct: float = 1.0,
) -> dict | None:
    """Returns entry/stop/targets/size, or None when no sane trade exists."""
    if len(candles) < range_bars + 2:
        return None

    # Structure extremes, excluding the bar in progress.
    history = candles[:-1]
    hi = range_high(history, range_bars)
    lo = range_low(history, range_bars)
    swing_low = range_low(history, stop_lookback)
    range_height = hi - lo

    broken_out = price > hi
    entry = price if broken_out else hi * (1.0 + entry_buffer)

    # Stop: the wider of structure and volatility, so noise does not take us out.
    candidates = [swing_low]
    if atr:
        candidates.append(entry - atr_mult * atr)
    stop = min(candidates)
    floor = entry * (1.0 - max_stop_pct / 100.0)
    stop = max(stop, floor)

    risk = entry - stop
    if risk <= 0 or entry <= 0:
        return None

    targets = [entry + multiple * risk for multiple in LEVELS]
    measured_move = entry + range_height
    targets[2] = max(targets[2], measured_move)

    size_usd = account_usd * (risk_pct / 100.0) / (risk / entry)
    distance_to_breakout = (hi - price) / price * 100.0

    return {
        "entry": entry,
        "entry_kind": "market" if broken_out else "breakout",
        "breakout_level": hi,
        "range_low": lo,
        "range_height_pct": range_height / price * 100.0 if price else 0.0,
        "stop": stop,
        "risk": risk,
        "stop_pct": risk / entry * 100.0,
        "targets": targets,
        "target_pcts": [(t - entry) / entry * 100.0 for t in targets],
        "rr_to_t2": (targets[1] - entry) / risk,
        "size_usd": size_usd,
        "position_units": size_usd / entry if entry else 0.0,
        "risk_usd": account_usd * (risk_pct / 100.0),
        "distance_to_breakout_pct": distance_to_breakout,
        "chasing": broken_out and distance_to_breakout < -8.0,
    }


def sr_build(
    side: str,
    level: float,
    atr_val: float | None,
    price: float,
    *,
    opposite: float | None = None,
    stop_mult: float = 0.75,
    max_stop_pct: float = 6.0,
    account_usd: float = 1000.0,
    risk_pct: float = 1.0,
) -> dict | None:
    """Plan a trade off a support or resistance level: long off support, short at it.

    Entry is the level itself; the stop sits ``stop_mult`` ATRs behind the level,
    where the idea is wrong, and is capped so a level far from spot cannot make a
    wide trade. Targets are 1.5R / 3R / 4.5R, capped at the nearest level on the
    other side when there is one: do not plan to sell through the resistance you
    are buying under.
    """
    if level <= 0 or price <= 0:
        return None
    atr_val = atr_val or level * 0.01
    long = side == "support"

    entry = level
    if long:
        stop = max(level - stop_mult * atr_val, level * (1.0 - max_stop_pct / 100.0))
        risk = entry - stop
    else:
        stop = min(level + stop_mult * atr_val, level * (1.0 + max_stop_pct / 100.0))
        risk = stop - entry
    if risk <= 0:
        return None

    sign = 1.0 if long else -1.0
    targets = [entry + sign * multiple * risk for multiple in LEVELS]
    if opposite and opposite > 0:
        if (long and opposite > entry) or (not long and opposite < entry):
            targets = [min(t, opposite) if long else max(t, opposite) for t in targets]
        kept: list[float] = []
        for t in targets:
            if not kept or abs(t - kept[-1]) > entry * 1e-6:
                kept.append(t)
        targets = kept

    size_usd = account_usd * (risk_pct / 100.0) / (risk / entry)
    return {
        "side": "long" if long else "short",
        "level": level,
        "level_pct": (level - price) / price * 100.0,
        "entry": entry,
        "entry_kind": "long at support" if long else "short at resistance",
        "stop": stop,
        "stop_pct": risk / entry * 100.0,
        "risk": risk,
        "targets": targets,
        "target_pcts": [(t - entry) / entry * 100.0 for t in targets],
        "risk_usd": account_usd * (risk_pct / 100.0),
        "size_usd": size_usd,
        "position_units": size_usd / entry,
    }


def dex_levels(
    price: float,
    *,
    stop_pct: float = 18.0,
    targets_pct: tuple[float, float, float] = (35.0, 75.0, 150.0),
    account_usd: float = 1000.0,
    risk_pct: float = 0.5,
) -> dict:
    """On-chain names have no reliable structure at this timeframe: fixed bands."""
    stop = price * (1.0 - stop_pct / 100.0)
    targets = [price * (1.0 + t / 100.0) for t in targets_pct]
    risk = price - stop
    size_usd = account_usd * (risk_pct / 100.0) / (stop_pct / 100.0)
    return {
        "entry": price,
        "entry_kind": "market",
        "stop": stop,
        "risk": risk,
        "stop_pct": stop_pct,
        "targets": targets,
        "target_pcts": list(targets_pct),
        "rr_to_t2": (targets_pct[1] / stop_pct) if stop_pct else 0.0,
        "size_usd": size_usd,
        "risk_usd": account_usd * (risk_pct / 100.0),
    }


def exit_rules(kind: str) -> list[str]:
    common = [
        "Stop out on a 4h close below the stop. Do not widen it.",
        "Take 40% at target 1, 40% at target 2, trail the rest under the last 4h higher low.",
    ]
    if kind == "dex":
        return common + [
            "Exit fully if liquidity drops more than 30% in an hour (rug precursor).",
            "Exit if sells outnumber buys for two consecutive 15m windows.",
        ]
    if kind == "sr":
        return [
            "A 4h close through the level ends it. A wick does not count; do not widen it.",
            "Take 40% at target 1, 40% at target 2, trail the rest behind the last 4h higher low"
            " (short: lower high).",
            "If price closes back on the wrong side of the level it failed - exit, do not average.",
            "Time stop: 10 days without reaching target 1 means the level is dead, free the capital.",
        ]
    return common + [
        "Exit if funding flips strongly positive while open interest falls (longs trapped).",
        "Time stop: if nothing happens in 10 days the setup is stale, free the capital.",
    ]
