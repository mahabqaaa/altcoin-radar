from __future__ import annotations

import math

from radar import indicators as ind


def make(prices, volume=1000.0):
    return [(p, p * 1.01, p * 0.99, p, volume) for p in prices]


def test_sma_matches_manual_mean():
    values = [1, 2, 3, 4, 5]
    out = ind.sma(values, 3)
    assert out[:2] == [None, None]
    assert out[2] == 2.0
    assert out[4] == 4.0


def test_ema_starts_at_sma_seed():
    values = [float(i) for i in range(1, 21)]
    out = ind.ema(values, 5)
    assert out[:4] == [None, None, None, None]
    assert math.isclose(out[4], 3.0)


def test_rsi_is_100_when_only_gains():
    closes = [float(i) for i in range(1, 40)]
    assert ind.rsi(closes, 14) == 100.0


def test_rsi_is_symmetric_on_flat_then_down():
    closes = [100.0] * 20 + [99.0, 98.0, 97.0]
    value = ind.rsi(closes, 14)
    assert value is not None and value < 30


def test_atr_equals_range_when_no_gaps():
    candles = make([10.0] * 30, 500.0)
    value = ind.atr(candles, 14)
    assert value is not None
    # high - low is 2% of price on every bar
    assert math.isclose(value, 0.2, rel_tol=1e-6)


def test_volume_zscore_spikes_on_last_window():
    volumes = [1000.0 + (i % 7) * 25.0 for i in range(200)]
    calm = ind.volume_zscore(volumes, window=6, lookback=100)
    volumes[-6:] = [9000.0] * 6
    spiking = ind.volume_zscore(volumes, window=6, lookback=100)
    assert abs(calm) < 1.5
    assert spiking > 3.0


def test_percentile_rank_bounds():
    series = [1.0, 2.0, 3.0, 4.0]
    assert ind.percentile_rank(series, 0.0) == 0.0
    assert ind.percentile_rank(series, 5.0) == 1.0
    assert ind.percentile_rank(series, 2.0) == 0.5


def test_bollinger_width_collapses_on_flat_series():
    flat = [100.0] * 30
    bands = ind.bollinger(flat, 20)
    assert bands is not None and math.isclose(bands[3], 0.0)
    noisy = [100.0 + (5 if i % 2 else -5) for i in range(30)]
    assert ind.bollinger(noisy, 20)[3] > 0.1


def test_aggregate_rolls_up_four_bars():
    candles = [
        (1.0, 2.0, 0.5, 1.5, 10.0),
        (1.5, 2.5, 1.0, 2.0, 10.0),
        (2.0, 3.0, 1.5, 2.5, 10.0),
        (2.5, 3.5, 2.0, 3.0, 10.0),
        (3.0, 4.0, 2.5, 3.5, 10.0),
    ]
    out = ind.aggregate(candles, 4)
    assert len(out) == 1
    o, h, l, c, v = out[0]
    assert o == 1.0 and c == 3.0
    assert h == 3.5 and l == 0.5
    assert v == 40.0


def test_obv_tracks_direction_of_volume():
    candles = make([10.0, 11.0, 12.0, 11.0])
    series = ind.obv(candles)
    assert series[0] == 0.0
    assert series[2] > series[1] > series[0]
    assert series[3] < series[2]


def test_volume_delta_is_positive_on_bars_closing_at_highs():
    candles = [(10.0, 11.0, 10.0, 11.0, 100.0), (11.0, 12.0, 11.0, 11.0, 100.0)]
    deltas = ind.volume_delta(candles)
    assert deltas[0] > 0     # closed at the high
    assert deltas[1] < 0     # closed at the low
