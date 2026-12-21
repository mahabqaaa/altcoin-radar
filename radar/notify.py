"""Telegram delivery, with a terminal fallback so a bare run is still useful."""

from __future__ import annotations

import logging
import math
import os

from . import http
from . import levels as level_mod

log = logging.getLogger(__name__)

API = "https://api.telegram.org/bot{token}/sendMessage"
MAX_CHARS = 3900


def _money(value: float) -> str:
    if value >= 1000:
        return f"{value:,.0f}"
    if value >= 1:
        return f"{value:,.2f}"
    if value <= 0:
        return "0"
    # Keep four significant figures so sub-cent prices do not collapse to one number.
    decimals = 4 - math.floor(math.log10(value))
    return f"{value:.{decimals}f}".rstrip("0").rstrip(".")


def _sr_levels(lv: dict) -> list[str]:
    """Support/resistance plan: the level, the entry at it, the invalidation."""
    below = lv["level_pct"] < 0
    stop_sign = "-" if lv["side"] == "long" else "+"
    return [
        f"{lv['timeframe']} {lv['level_side']} {_money(lv['level'])}"
        f" — {abs(lv['level_pct']):.1f}% {'below' if below else 'above'} spot,"
        f" {lv['touches']} touches",
        f"Entry {_money(lv['entry'])} ({lv['entry_kind']})",
        f"Stop {_money(lv['stop'])} ({stop_sign}{lv['stop_pct']:.1f}%)",
        "Targets "
        + " / ".join(
            f"{_money(t)} ({p:+.0f}%)" for t, p in zip(lv["targets"], lv["target_pcts"])
        ),
        f"Risk {lv['risk_usd']:.0f} USD → position {lv['size_usd']:.0f} USD",
    ]


def format_signal(sig: dict) -> str:
    lv = sig["levels"]
    if sig.get("kind") == "sr":
        title = (
            f"<b>[{sig['tier']}] {sig['symbol']}</b> — at {sig['timeframe']} {sig['trigger']}"
        )
    else:
        title = f"<b>[{sig['tier']}] {sig['symbol']}</b> — score {sig['score']:.0f}"
    lines = [
        title,
        f"{sig['name']} · {sig['market']} · ${_money(sig['price'])}",
        "",
        "<b>Why</b>",
    ]
    order = sorted(sig["components"].items(), key=lambda kv: kv[1], reverse=True)
    for name, _score in order[:4]:
        lines.append(f"• {sig['reasons'][name]}")

    weak = [n for n, s in sorted(sig["components"].items(), key=lambda kv: kv[1])[:2] if s < 45]
    if weak:
        lines.append("")
        lines.append("<b>Against it</b>")
        for name in weak:
            lines.append(f"• {sig['reasons'][name]}")

    if sig.get("kind") == "sr":
        lines += ["", "<b>Levels</b>", *_sr_levels(lv)]
    else:
        entry_line = f"Entry {_money(lv['entry'])} ({lv['entry_kind']})"
        if lv.get("breakout_level"):
            entry_line += f" · breakout at {_money(lv['breakout_level'])}"
            away = lv.get("distance_to_breakout_pct")
            # Positive means the level is still above spot: say how far, so a level
            # nobody can reach is not read as a price to buy today.
            if away is not None and away > 0:
                entry_line += f" ({away:.0f}% above spot)"

        lines += [
            "",
            "<b>Levels</b>",
            entry_line,
            f"Stop {_money(lv['stop'])} (-{lv['stop_pct']:.1f}%)",
            "Targets "
            + " / ".join(
                f"{_money(t)} (+{p:.0f}%)" for t, p in zip(lv["targets"], lv["target_pcts"])
            ),
            f"Risk {lv['risk_usd']:.0f} USD → position {lv['size_usd']:.0f} USD",
        ]

    lines += ["", "<b>Exit plan</b>"]
    for rule in level_mod.exit_rules(sig.get("kind", "cex")):
        lines.append(f"• {rule}")

    if sig["warnings"]:
        lines.append("")
        lines.append("<b>Watch out</b>")
        for warning in sig["warnings"]:
            lines.append(f"• {warning}")

    if sig.get("link"):
        lines += ["", sig["link"]]
    return "\n".join(lines)


def _chunks(text: str) -> list[str]:
    if len(text) <= MAX_CHARS:
        return [text]
    parts: list[str] = []
    block: list[str] = []
    size = 0
    for line in text.split("\n"):
        if size + len(line) + 1 > MAX_CHARS and block:
            parts.append("\n".join(block))
            block, size = [], 0
        block.append(line)
        size += len(line) + 1
    if block:
        parts.append("\n".join(block))
    return parts


def send(text: str) -> bool:
    """Send HTML to Telegram. Returns False when it could not be delivered."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print(text.replace("<b>", "").replace("</b>", ""))
        return False

    ok = True
    for part in _chunks(text):
        try:
            http.post_json(
                API.format(token=token),
                {
                    "chat_id": chat_id,
                    "text": part,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
                timeout=20,
            )
        except http.HttpError as exc:
            log.error("telegram send failed: %s", exc)
            ok = False
    return ok


def send_header(count: int, scanned: int) -> None:
    if count:
        send(f"<b>Radar</b> — {count} new setup(s) from {scanned} symbols scanned")
