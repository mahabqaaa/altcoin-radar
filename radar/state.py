"""Alert memory: stops the same symbol being pushed every run.

State lives in state.json at the repo root so the CI job can commit it back;
without it every run would re-send everything that still scores well.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

log = logging.getLogger(__name__)


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("alerts", {})
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"alerts": {}}


def save(path: Path, state: dict) -> None:
    try:
        path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as exc:
        log.warning("could not persist state: %s", exc)


def key(signal: dict) -> str:
    return f"{signal.get('market', '')}:{signal['symbol']}"


def should_alert(signal: dict, state: dict, cfg: dict, *, ignore_cooldown: bool = False) -> bool:
    """Novelty gate: new symbol, cooldown expired, or the setup improved materially."""
    if ignore_cooldown:
        return True

    notify_cfg = cfg.get("notify", {})
    cooldown_h = float(notify_cfg.get("cooldown_hours", 12))
    score_step = float(notify_cfg.get("score_step", 8))

    previous = state["alerts"].get(key(signal))
    if not previous:
        return True

    age_h = (time.time() - float(previous.get("ts", 0))) / 3600.0
    if age_h >= cooldown_h:
        return True
    # Re-alert inside the cooldown only when the picture genuinely changed.
    if signal["score"] >= float(previous.get("score", 0)) + score_step:
        return True
    rank = {"C": 0, "B": 1, "A": 2}
    return rank.get(signal["tier"], 0) > rank.get(previous.get("tier", "C"), 0)


def record(signal: dict, state: dict) -> None:
    state["alerts"][key(signal)] = {
        "tier": signal["tier"],
        "score": signal["score"],
        "price": signal["price"],
        "ts": time.time(),
    }


def prune(state: dict, days: int = 30) -> None:
    cutoff = time.time() - days * 86_400
    state["alerts"] = {
        k: v for k, v in state["alerts"].items() if float(v.get("ts", 0)) >= cutoff
    }
