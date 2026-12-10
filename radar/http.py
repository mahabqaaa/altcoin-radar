"""Tiny HTTP layer: one session, timeouts, retries, and clean failures.

Every upstream feed here is free and rate limited, so the rule is: retry the
transient errors (429, 5xx, socket) and fail fast on the permanent ones
(403 geo-block, 404 unknown pair) instead of burning the run's time budget.
"""

from __future__ import annotations

import logging
import time

import requests

log = logging.getLogger(__name__)

USER_AGENT = "altcoin-radar/1.0"

_session: requests.Session | None = None


class HttpError(RuntimeError):
    """Any upstream call that never produced usable JSON."""


def session() -> requests.Session:
    global _session
    if _session is None:
        s = requests.Session()
        s.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        _session = s
    return _session


def _request(
    method: str,
    url: str,
    *,
    params: dict | None = None,
    body: dict | None = None,
    timeout: float = 15.0,
    retries: int = 2,
) -> object:
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = session().request(
                method, url, params=params, json=body, timeout=timeout
            )
        except Exception as exc:  # socket, DNS, TLS, timeout
            last = exc
            time.sleep(0.5 * (attempt + 1))
            continue

        if resp.status_code == 429 or resp.status_code >= 500:
            last = HttpError(f"{url} -> HTTP {resp.status_code}")
            time.sleep(0.8 * (attempt + 1))
            continue
        if resp.status_code >= 400:
            # Permanent for this run: geo-block, unknown pair, bad params.
            raise HttpError(f"{url} -> HTTP {resp.status_code}")
        try:
            return resp.json()
        except ValueError as exc:
            last = exc
            time.sleep(0.5 * (attempt + 1))

    raise HttpError(f"{url} -> {last}")


def get_json(url: str, *, params: dict | None = None, **kw) -> object:
    return _request("GET", url, params=params, **kw)


def post_json(url: str, body: dict, **kw) -> object:
    return _request("POST", url, body=body, **kw)
