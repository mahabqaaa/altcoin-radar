from __future__ import annotations

from radar import levels
from radar import notify


def make(prices, spread=0.01):
    return [(p, p * (1 + spread), p * (1 - spread), p, 1000.0) for p in prices]


def test_levels_reject_short_history():
    assert levels.build(make([1.0, 2.0, 3.0]), atr=0.1, price=3.0) is None


def test_levels_on_uptrend_are_coherent():
    prices = [100.0 + i * 0.5 for i in range(60)]
    lv = levels.build(make(prices), atr=1.0, price=prices[-1])
    assert lv is not None
    assert lv["stop"] < lv["entry"]
    assert lv["risk"] == lv["entry"] - lv["stop"]
    assert lv["targets"][0] < lv["targets"][1] < lv["targets"][2]
    # 1.5R / 3R / at least 4.5R
    assert abs(lv["targets"][1] - lv["entry"] - 3 * lv["risk"]) < 1e-6
    assert lv["rr_to_t2"] > 2.9


def test_stop_is_capped_by_max_stop_pct():
    prices = [100.0] * 30 + [50.0]
    lv = levels.build(make(prices), atr=200.0, price=50.0, max_stop_pct=12.0)
    assert lv is not None
    assert lv["stop_pct"] <= 12.0 + 1e-9


def test_position_size_respects_risk_budget():
    prices = [100.0 + (i % 3) for i in range(60)]
    lv = levels.build(
        make(prices), atr=1.0, price=prices[-1], account_usd=1000.0, risk_pct=1.0
    )
    assert lv is not None
    # losing the stop should cost about 1% of the account
    loss = lv["position_units"] * lv["risk"]
    assert abs(loss - 10.0) < 0.01


def test_dex_levels_scale_with_stop_pct():
    lv = levels.dex_levels(1.0, stop_pct=20.0, account_usd=1000.0, risk_pct=0.5)
    assert abs(lv["stop"] - 0.8) < 1e-9
    assert abs(lv["targets"][0] - 1.35) < 1e-9
    assert lv["risk_usd"] == 5.0


def _signal(tier="A"):
    return {
        "tier": tier,
        "symbol": "XYZ",
        "name": "Example",
        "market": "CEX",
        "price": 1.234,
        "score": 81.0,
        "trigger": "breakout",
        "components": {"volume": 90.0, "compression": 20.0, "relative_strength": 70.0},
        "reasons": {"volume": "volume z 3.1", "compression": "expanded", "relative_strength": "+8pp"},
        "warnings": ["already +40% in 24h"],
        "levels": {
            "entry": 1.24,
            "entry_kind": "breakout",
            "breakout_level": 1.236,
            "stop": 1.15,
            "stop_pct": 7.3,
            "targets": [1.38, 1.51, 1.64],
            "target_pcts": [11.3, 21.8, 32.3],
            "risk_usd": 10.0,
            "size_usd": 137.0,
        },
        "link": "",
    }


def test_format_signal_includes_levels_and_reasons():
    text = notify.format_signal(_signal())
    assert "[A] XYZ" in text
    assert "Entry" in text and "Stop" in text and "Targets" in text
    assert "volume z 3.1" in text
    assert "already +40% in 24h" in text


def test_chunks_split_long_messages_under_telegram_limit():
    text = "\n".join(["x" * 100] * 100)
    parts = notify._chunks(text)
    assert len(parts) > 1
    assert all(len(p) <= notify.MAX_CHARS for p in parts)
