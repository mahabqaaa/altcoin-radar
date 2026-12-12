"""Entry point: scan, score, notify.

    python -m radar.main             # full run, sends whatever clears the bar
    python -m radar.main --dry-run   # print everything, send nothing, ignore cooldown

A run that finds nothing good sends nothing. That is the intended behaviour, not
a bug: the scanner is a filter, and most of the time the right answer is "no
trade".
"""

from __future__ import annotations

import argparse
import logging
import sys

from . import cex_scan, config, dex_scan, notify, state
from .sources import coingecko, dexscreener, hyperliquid, kraken, ourbit

log = logging.getLogger("radar")


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def _universe(cfg: dict, exclude: set[str], listed: set[str]) -> list[dict]:
    uni = cfg["universe"]
    rows = coingecko.markets(pages=int(uni["pages"]))
    keep = []
    for row in rows:
        symbol = row["symbol"]
        if not symbol or symbol in exclude or symbol not in listed:
            continue
        if row["volume_24h"] < uni["min_volume_usd"]:
            continue
        if not (uni["min_market_cap_usd"] <= row["market_cap"] <= uni["max_market_cap_usd"]):
            continue
        keep.append(row)
    keep.sort(key=lambda r: r["volume_24h"], reverse=True)
    # Two CoinGecko ids can carry the same ticker (PEPE is listed twice), and
    # scoring both would send the same alert twice, so keep the most liquid one.
    seen: set[str] = set()
    unique = []
    for row in keep:
        if row["symbol"] in seen:
            continue
        seen.add(row["symbol"])
        unique.append(row)
    return unique[: int(uni["max_symbols"])]


def _candles(symbol: str, hl_context: dict) -> list | None:
    try:
        return kraken.candles(symbol, interval=60)
    except Exception as exc:
        log.debug("kraken miss %s: %s", symbol, exc)
    if symbol.upper() in hl_context:
        try:
            return hyperliquid.candles(symbol.upper(), "1h", 720)
        except Exception as exc:
            log.debug("hyperliquid miss %s: %s", symbol, exc)
    return None


def scan_cex(cfg: dict, listed: set[str]) -> tuple[list[dict], int]:
    exclude = {s.upper() for s in cfg["universe"]["exclude_symbols"]}
    try:
        universe = _universe(cfg, exclude, listed)
    except Exception as exc:
        log.error("universe build failed: %s", exc)
        return [], 0

    btc_24h, btc_7d = coingecko.btc_returns()

    hl_context: dict = {}
    hl_ranks: dict = {}
    try:
        hl_context = hyperliquid.market_context()
        hl_ranks = hyperliquid.funding_ranks(hl_context)
        log.info("positioning data for %d perps", len(hl_context))
    except Exception as exc:
        log.warning("hyperliquid unavailable, positioning neutral: %s", exc)

    found: list[dict] = []
    scanned = 0
    for meta in universe:
        symbol = meta["symbol"]
        candles = _candles(symbol, hl_context)
        if not candles:
            continue
        scanned += 1
        try:
            signal = cex_scan.analyse(
                symbol, candles, meta, btc_24h, btc_7d, hl_context, hl_ranks, cfg
            )
        except Exception as exc:
            log.warning("%s analysis failed: %s", symbol, exc)
            continue
        if signal:
            found.append(signal)

    return found, scanned


def scan_dex(cfg: dict, listed: set[str]) -> list[dict]:
    if not cfg["dex"].get("enabled", True):
        return []
    tokens = dexscreener.boosted_tokens(limit=int(cfg["dex"].get("boost_limit", 90)))
    if not tokens:
        return []
    boosts = {t["address"]: t["boost_amount"] for t in tokens}
    pairs = [p for p in dexscreener.pairs_for(tokens) if p["symbol"] in listed]
    log.info("dex: %d boosted tokens -> %d usable pairs", len(tokens), len(pairs))

    found = []
    for pair in pairs:
        try:
            signal = dex_scan.analyse(
                pair, cfg, boost_amount=boosts.get(pair["token_address"], 0.0)
            )
        except Exception as exc:
            log.debug("dex analysis failed for %s: %s", pair["symbol"], exc)
            continue
        if signal:
            found.append(signal)
    return found


TIER_RANK = {"C": 0, "B": 1, "A": 2}


def _alertable(signal: dict, cfg: dict) -> bool:
    """Tier cutoff from config, so "send everything above 55" is a config choice."""
    wanted = str(cfg.get("notify", {}).get("min_tier", "B")).upper()
    if wanted not in TIER_RANK:
        wanted = "B"
    if TIER_RANK.get(signal["tier"], 0) < TIER_RANK[wanted]:
        return False
    # Every scored coin is at least tier C, so a C alert also needs the watch
    # score; otherwise "C" would mean "send all 67 coins, good or bad".
    if signal["tier"] == "C":
        return signal["score"] >= cex_scan.WATCH_SCORE
    return True


def _print_axis_breakdown(signal: dict) -> None:
    """Show where the score was lost: a perfect axis is worth its weight x 100."""
    weights = dex_scan.WEIGHTS if signal.get("kind") == "dex" else cex_scan.WEIGHTS
    rows = []
    for name, weight in weights.items():
        score = signal["components"].get(name, 0.0)
        rows.append((name, score, (100.0 - score) * weight))
    rows.sort(key=lambda r: r[2], reverse=True)
    print("axes, biggest loss first (score, points of 100 lost):")
    for name, score, lost in rows:
        print(f"  {name:<18} {score:5.1f}   -{lost:4.1f}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="radar")
    parser.add_argument("--config", default=None)
    parser.add_argument("--dry-run", action="store_true", help="print, do not send")
    parser.add_argument(
        "--test-telegram",
        action="store_true",
        help="send one test message and exit, so delivery is proven before the first signal",
    )
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args(argv)
    _setup_logging(args.verbose)

    cfg = config.load(args.config)
    st = state.load(config.state_path())

    if args.test_telegram:
        ok = notify.send(
            "<b>Radar</b> — test message. The scanner is connected and will alert here."
        )
        log.info("test message %s", "delivered" if ok else "not delivered")
        return 0 if ok else 1

    try:
        listed = ourbit.listed_bases()
        log.info("ourbit: %d USDT perpetuals listed", len(listed))
    except Exception as exc:
        log.error("ourbit list unavailable, skipping this run: %s", exc)
        return 0

    found, scanned = scan_cex(cfg, listed)
    found += scan_dex(cfg, listed)

    log.info("%d candidates from %d CEX symbols", len(found), scanned)

    if args.dry_run:
        top = sorted(found, key=lambda s: s["score"], reverse=True)[:5]
        print("top 5 scores this run:")
        for signal in top:
            print(f"{signal['score']:.1f}  [{signal['tier']}] {signal['symbol']}  {signal['market']}")
        for signal in top:
            print("\n" + "─" * 48)
            _print_axis_breakdown(signal)
            print(notify.format_signal(signal).replace("<b>", "").replace("</b>", ""))
        if not found:
            print("no candidates were scored this run")
        return 0

    found = [s for s in found if _alertable(s, cfg)]
    fresh = [s for s in found if state.should_alert(s, st, cfg)]
    fresh.sort(key=lambda s: s["score"], reverse=True)
    fresh = fresh[: int(cfg["notify"].get("max_per_run", 6))]

    if not fresh:
        log.info("nothing new worth an alert")
        state.prune(st)
        state.save(config.state_path(), st)
        return 0

    notify.send_header(len(fresh), scanned)
    for signal in fresh:
        if notify.send(notify.format_signal(signal)):
            state.record(signal, st)
            log.info("alerted %s %s (%.0f)", signal["tier"], signal["symbol"], signal["score"])

    state.prune(st)
    st["last_run"] = {"scanned": scanned, "alerts": len(fresh)}
    state.save(config.state_path(), st)
    return 0


if __name__ == "__main__":
    sys.exit(main())
