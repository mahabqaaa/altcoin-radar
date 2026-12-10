from __future__ import annotations

from radar.sources.ourbit import _normal


def test_multiplier_prefix_is_removed():
    assert _normal("1000PEPE") == "PEPE"
    assert _normal("1000000MOG") == "MOG"


def test_plain_and_digit_led_symbols_are_kept():
    assert _normal("BTC") == "BTC"
    assert _normal("ETH") == "ETH"
    assert _normal("1INCH") == "1INCH"
