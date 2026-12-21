from __future__ import annotations

from radar import levels, notify, sr_scan


def test_swing_high_is_the_only_pivot():
    candles = []
    for i in range(20):
        high = 10.0 + i * 0.1 + (1.0 if i == 12 else 0.0)
        candles.append((high - 0.05, high, high - 0.2, high - 0.1, 1000.0))
    highs, lows = sr_scan.swings(candles, left=3, right=3)
    assert len(highs) == 1
    assert highs[0][0] == 12
    assert abs(highs[0][1] - (10.0 + 12 * 0.1 + 1.0)) < 1e-9
    assert lows == []


def test_cluster_merges_nearby_swings_and_counts_touches():
    clusters = sr_scan.cluster([(1, 100.0), (5, 100.3), (9, 100.6), (12, 105.0)], 0.5)
    assert len(clusters) == 2
    assert clusters[0]["touches"] == 3
    assert abs(clusters[0]["price"] - 100.3) < 1e-6
    assert clusters[0]["last_index"] == 9
    assert clusters[1]["touches"] == 1


def test_nearest_only_looks_on_the_requested_side():
    lower = [{"price": 99.0, "touches": 2, "last_index": 0}]
    upper = [{"price": 101.0, "touches": 3, "last_index": 0}]
    down = sr_scan.nearest(lower, 100.0, above=False, max_distance_pct=1.5)
    assert down is not None and abs(down["gap"] + 1.0) < 1e-9
    assert sr_scan.nearest(lower, 100.0, above=True, max_distance_pct=1.5) is None
    up = sr_scan.nearest(upper, 100.0, above=True, max_distance_pct=1.5)
    assert up is not None and abs(up["gap"] - 1.0) < 1e-9
    assert sr_scan.nearest(upper, 100.0, above=False, max_distance_pct=1.5) is None


def test_sr_long_plan_sits_behind_the_level():
    lv = levels.sr_build("support", 100.0, 1.0, 100.4)
    assert lv is not None
    assert lv["side"] == "long"
    assert lv["entry"] == 100.0
    assert abs(lv["stop"] - 99.25) < 1e-9
    assert abs(lv["stop_pct"] - 0.75) < 1e-9
    assert lv["targets"][0] < lv["targets"][1] < lv["targets"][2]
    # losing the stop should still cost 1% of a 1000 USD account
    assert abs(lv["position_units"] * lv["risk"] - 10.0) < 0.01


def test_sr_short_plan_is_the_mirror():
    lv = levels.sr_build("resistance", 100.0, 1.0, 99.6)
    assert lv["side"] == "short"
    assert abs(lv["stop"] - 100.75) < 1e-9
    assert lv["targets"][0] > lv["targets"][1] > lv["targets"][2]


def test_sr_targets_stop_at_the_opposing_level():
    lv = levels.sr_build("support", 100.0, 1.0, 100.4, opposite=100.5)
    assert lv["targets"] == [100.5]


def test_sr_signal_message_shows_the_level_and_plan():
    lv = levels.sr_build("support", 100.0, 1.0, 100.4)
    lv.update({"timeframe": "4h", "level_side": "support", "touches": 3})
    sig = {
        "tier": "B",
        "symbol": "XYZ",
        "name": "Example",
        "market": "CEX",
        "kind": "sr",
        "price": 100.4,
        "score": 71.0,
        "trigger": "support",
        "timeframe": "4h",
        "components": {
            "level": 90.0,
            "confluence": 100.0,
            "touches": 50.0,
            "liquidity": 40.0,
            "volume": 60.0,
        },
        "reasons": {
            "level": "0.4% above a 4h support tested 3 times",
            "confluence": "the 1h support is 0.3% away",
            "touches": "3 separate 4h swings formed this level",
            "liquidity": "4.0% of mcap traded daily",
            "volume": "volume z 1.5",
        },
        "warnings": [],
        "levels": lv,
        "link": "",
    }
    text = notify.format_signal(sig)
    assert "[B] XYZ" in text
    assert "at 4h support" in text
    assert "4h support" in text and "3 touches" in text
    assert "Entry" in text and "Stop" in text and "Targets" in text
    assert "0.4% above a 4h support tested 3 times" in text
