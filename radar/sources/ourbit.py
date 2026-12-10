"""Ourbit USDT-margined perpetual list.

The public contract endpoint returns every perpetual Ourbit trades. The scanner
keeps only coins whose base symbol appears here, so each alert is a coin you can
trade on Ourbit. The list is fetched on every run, so new listings and delistings
are picked up without a code change.
"""

from __future__ import annotations

import re

from .. import http

URL = "https://futures.ourbit.com/api/v1/contract/detail"
TRADING = 0
# Ourbit quotes some low-priced coins in multiples: 1000PEPE is PEPE.
_MULTIPLIER = re.compile(r"^(1000000|10000|1000)(?=[A-Z])")


def _normal(base: str) -> str:
    return _MULTIPLIER.sub("", base.upper())


def listed_bases() -> set[str]:
    """Base symbols of tradable USDT perpetuals on Ourbit, e.g. {"BTC", "ETH", "PEPE"}."""
    payload = http.get_json(URL, timeout=30)
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise http.HttpError("ourbit: unexpected contract payload")

    bases: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        if row.get("quoteCoin") != "USDT" or row.get("state") != TRADING:
            continue
        base = row.get("baseCoin")
        if base:
            bases.add(_normal(base))
    return bases
