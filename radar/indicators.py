"""Pure price/volume math. Stdlib only, no I/O, so it is unit-testable.

A candle is ``(open, high, low, close, volume)`` as floats, oldest first.
"""

from __future__ import annotations

import math
from statistics import mean

Candle = tuple[float, float, float, float, float]


def stdev(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    m = mean(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / (len(values) - 1))


def sma(values: list[float], n: int) -> list[float | None]:
    out: list[float | None] = []
    acc = 0.0
    for i, v in enumerate(values):
        acc += v
        if i >= n:
            acc -= values[i - n]
        out.append(acc / n if i >= n - 1 else None)
    return out


def ema(values: list[float], n: int) -> list[float | None]:
    if not values:
        return []
    k = 2.0 / (n + 1.0)
    out: list[float | None] = [None] * len(values)
    if len(values) < n:
        return out
    seed = mean(values[:n])
    out[n - 1] = seed
    for i in range(n, len(values)):
        seed = values[i] * k + seed * (1.0 - k)
        out[i] = seed
    return out


def rsi(closes: list[float], n: int = 14) -> float | None:
    """Wilder's RSI over the whole series; returns the latest value."""
    if len(closes) <= n:
        return None
    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_g = sum(gains[:n]) / n
    avg_l = sum(losses[:n]) / n
    for i in range(n, len(gains)):
        avg_g = (avg_g * (n - 1) + gains[i]) / n
        avg_l = (avg_l * (n - 1) + losses[i]) / n
    if avg_l == 0.0:
        return 100.0
    rs = avg_g / avg_l
    return 100.0 - 100.0 / (1.0 + rs)


def true_ranges(candles: list[Candle]) -> list[float]:
    out: list[float] = []
    for i, (_o, h, l, c, _v) in enumerate(candles):
        if i == 0:
            out.append(h - l)
            continue
        prev_c = candles[i - 1][3]
        out.append(max(h - l, abs(h - prev_c), abs(l - prev_c)))
    return out


def atr(candles: list[Candle], n: int = 14) -> float | None:
    """Wilder's ATR, latest value."""
    trs = true_ranges(candles)
    if len(trs) < n:
        return None
    val = sum(trs[:n]) / n
    for tr in trs[n:]:
        val = (val * (n - 1) + tr) / n
    return val


def bollinger(closes: list[float], n: int = 20, k: float = 2.0):
    """Returns (middle, upper, lower, width) for the latest bar, or None."""
    if len(closes) < n:
        return None
    window = closes[-n:]
    mid = mean(window)
    sd = stdev(window)
    upper = mid + k * sd
    lower = mid - k * sd
    width = (upper - lower) / mid if mid else 0.0
    return mid, upper, lower, width


def bollinger_width_series(closes: list[float], n: int = 20, k: float = 2.0) -> list[float]:
    out: list[float] = []
    for i in range(n - 1, len(closes)):
        window = closes[i - n + 1 : i + 1]
        mid = mean(window)
        if not mid:
            continue
        out.append((2.0 * k * stdev(window)) / mid)
    return out


def percentile_rank(series: list[float], value: float) -> float:
    """Fraction of ``series`` at or below ``value``, in 0..1."""
    if not series:
        return 0.5
    below = sum(1 for s in series if s <= value)
    return below / len(series)


def zscore_of_last(values: list[float]) -> float:
    """Z-score of the final element against the rest of the series."""
    if len(values) < 8:
        return 0.0
    hist = values[:-1]
    sd = stdev(hist)
    if sd == 0.0:
        return 0.0
    return (values[-1] - mean(hist)) / sd


def rolling_sum(values: list[float], n: int) -> list[float]:
    if len(values) < n:
        return []
    acc = sum(values[:n])
    out = [acc]
    for i in range(n, len(values)):
        acc += values[i] - values[i - n]
        out.append(acc)
    return out


def volume_zscore(volumes: list[float], window: int = 6, lookback: int = 100) -> float:
    """How unusual the last ``window`` bars of volume are versus history.

    Z-score of the trailing window sum against every prior window of the same
    size. This is the single most useful early-warning number in the scanner:
    volume shows up before price does.
    """
    if len(volumes) < window + lookback + 2:
        lookback = max(20, len(volumes) - window - 2)
    sums = rolling_sum(volumes, window)
    if len(sums) < 8:
        return 0.0
    return zscore_of_last(sums[-(lookback + 1) :])


def obv(candles: list[Candle]) -> list[float]:
    out = [0.0]
    for i in range(1, len(candles)):
        c, prev = candles[i][3], candles[i - 1][3]
        vol = candles[i][4]
        step = vol if c > prev else (-vol if c < prev else 0.0)
        out.append(out[-1] + step)
    return out


def close_location_value(candle: Candle) -> float:
    """Where the bar closed inside its range: +1 at the high, -1 at the low."""
    _o, h, l, c, _v = candle
    rng = h - l
    if rng <= 0:
        return 0.0
    return ((c - l) - (h - c)) / rng


def volume_delta(candles: list[Candle]) -> list[float]:
    """Signed volume per bar (CLV weighted). Proxy for taker buy/sell imbalance."""
    return [c[4] * close_location_value(c) for c in candles]


def cumulative(values: list[float]) -> list[float]:
    out: list[float] = []
    acc = 0.0
    for v in values:
        acc += v
        out.append(acc)
    return out


def linreg_slope(values: list[float]) -> float:
    """Least-squares slope, normalised by the series mean (a %/bar drift)."""
    n = len(values)
    if n < 2:
        return 0.0
    mx = (n - 1) / 2.0
    my = mean(values)
    num = sum((x - mx) * (y - my) for x, y in enumerate(values))
    den = sum((x - mx) ** 2 for x in range(n))
    if den == 0:
        return 0.0
    slope = num / den
    return slope / abs(my) if my else 0.0


def aggregate(candles: list[Candle], factor: int) -> list[Candle]:
    """Roll up N base candles into one (e.g. 1h -> 4h). Partial tails are dropped."""
    out: list[Candle] = []
    for i in range(0, len(candles) - factor + 1, factor):
        chunk = candles[i : i + factor]
        out.append(
            (
                chunk[0][0],
                max(c[1] for c in chunk),
                min(c[2] for c in chunk),
                chunk[-1][3],
                sum(c[4] for c in chunk),
            )
        )
    return out


def range_high(candles: list[Candle], n: int) -> float:
    return max(c[1] for c in candles[-n:])


def range_low(candles: list[Candle], n: int) -> float:
    return min(c[2] for c in candles[-n:])


def pct_change(a: float, b: float) -> float:
    return (b - a) / a * 100.0 if a else 0.0
