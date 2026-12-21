# Altcoin Radar

A scanner that watches where price sits against the **support and resistance levels the
chart has already drawn** on the 1h and 4h candles, plans the trade at the level, and
pushes the coins trading close to one to Telegram with the level, how many times it
has held, and what invalidates it.

Runs free on GitHub Actions every 20 minutes. No paid data, no API keys required
(one optional CoinGecko key for higher rate limits).

---

## The method

A level is only a level if price was rejected from it. The scanner takes 720 hourly
Kraken candles (30 days), rolls them into 4h candles, and then for each timeframe:

- marks a bar as a **swing high** when its high is the highest of the three bars either
  side of it, and a **swing low** the same way on the low;
- clusters swings within 0.5% of each other into one level, and counts them: the count
  is how many separate times the market turned there;
- ignores a level with only one touch. One touch is a guess, two is a memory;
- finds the nearest tested level **in front of spot** — a resistance above the price or
  a support below it — inside 1.5%;
- alerts the coin when it is one of those, up to six per run.

The 1h and 4h books are built separately. When the other timeframe draws a level of
the same kind within 1% of the one that triggered, the alert says so, and that is the
strongest form of the setup: two timeframes, one zone.

Why swing pivots and not round numbers or a fixed lookback: round numbers are not
price, and a 20-bar high is 20 bars of noise. A pivot is the market's own record of
where it turned, and the touch count is the only honest measure of whether that
memory still matters.

### What "smart money" honestly means here

There is no free feed of whale wallets, and this scanner no longer pretends to read
one: a level with three touches is the trace that someone with size defended it. What
the levels cannot tell you is who, or how much, or when they stop defending it.

### Scoring

Each signal gets 0–100 on five axes; the weighted total decides the tier.

| Axis | Weight | Measures |
|---|---|---|
| Level | 0.30 | How close spot is to the level: 0% away scores 100, 1.5% away scores 0 |
| Confluence | 0.25 | Whether the other timeframe draws the same kind of level within 1% |
| Touches | 0.20 | How many swings formed the level: 5 or more scores 100 |
| Liquidity | 0.15 | Daily turnover as % of market cap |
| Volume | 0.10 | Volume z-score over 6h |

Tier A needs ≥78 **and** both timeframes agreeing. Tier B is ≥66. Any coin near a
tested level is at least tier C, and `notify.min_tier` in `config.json` decides which
of those are sent.

### Trade management (this is the part that decides whether you make money)

- Entry is the level itself: long at a support, short at a resistance.
- Stop sits 0.75×ATR(level timeframe) behind the level, capped at 6%.
- Position size is derived from that stop: risking 1% of the account means
  `size = 1% / stop_distance`. The alert prints the dollar size so this is not arithmetic you do at 2am.
- Targets are 1.5R / 3R / 4.5R, capped at the nearest tested level on the other side:
  do not plan to sell through the resistance you are buying under.
- A 4h close through the level ends it; a wick does not. If price closes back on the
  wrong side, the level failed — exit, do not average.
- Ten days without reaching target 1 means the level is dead. Free the capital.

---

## What this will not do

- It will not tell you which way a level breaks. A level near price is a decision point,
  not a direction.
- It cannot see insider buying, exchange listing news, or a team wallet moving tokens.
- It only sees levels inside the 30 days of hourly candles it fetches (20 days for the
  4h book). An older level is not in the scan.
- A wick is not a level here. Only bar highs and lows in the middle of a swing count.
- The on-chain microcap side still runs the older flow model, because DexScreener gives
  no 4h or 1h candles to draw levels from.
- Signals are mechanical and shared. If many people run the same scan, the edge decays.

Nothing here is financial advice.

---

## Setup

1. **Push this repo to GitHub.** The workflow runs from there.
2. **Create a Telegram bot:** message `@BotFather`, send `/newbot`, copy the token.
3. **Get your chat id:** send your new bot any message, then open
   `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` and read
   `result[0].message.chat.id`.
4. **Add repository secrets** (Settings → Secrets and variables → Actions):
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
   - `COINGECKO_API_KEY` (optional, raises rate limits)
5. **Enable Actions.** In the `radar` workflow, run once with `test_telegram` checked:
   you get one message in Telegram, which proves delivery works. Then run with
   `dry_run` checked to see what a scan produces before it starts messaging on its own.

From then on it runs by itself every 20 minutes, and messages only what clears the bar.

Without the Telegram secrets the scan still runs and prints to the log — useful for
tuning, useless for alerting.

## Running locally

```bash
pip install -r requirements.txt
python -m radar.main --dry-run -v
python -m pytest -q
```

`--dry-run` prints the top 5 candidates with the per-axis breakdown, and ignores the
alert cooldown.

## Tuning

`config.json`:

- `sr.max_distance_pct` — how close spot must be to a level for the coin to be a
  signal (1.5 by default). Lower it to 0.75 for only the tightest setups.
- `sr.min_touches` — how many swings a level needs before it counts (2 by default).
- `sr.tolerance_pct` — how far apart two swings can be and still be one level.
- `sr.confluence_pct` — how close the other timeframe's level must be to agree.
- `sr.stop_atr_mult` / `sr.max_stop_pct` — stop behind the level, and its cap.
- `universe.max_market_cap_usd` — lower it (e.g. 500M) for smaller, more explosive names.
- `universe.min_volume_usd` — raise it to cut slippage risk.
- `risk.account_usd` / `risk.risk_pct` — drives the position-size figures in every alert.
- `notify.min_tier` — `C` (current) sends every coin near a tested level; `B` sends only
  the 66+ setups, `A` only the 78+ with both timeframes agreeing.
- `notify.max_per_run` — caps messages per run; lower it to 2 or 3 if the feed is noisy.
- `notify.cooldown_hours` — how long before the same coin can alert again.
- `notify.score_step` — how much a score must improve to re-alert inside the cooldown.
- `dex.enabled` — turn off the on-chain side if you only trade CEX.

## Layout

```
radar/
  main.py         orchestration: scan -> score -> notify -> persist
  sr_scan.py      swing pivots, support/resistance levels and proximity scoring
  dex_scan.py      on-chain microcap scoring and trap filters
  indicators.py    pure price/volume math, no I/O
  levels.py        entry / stop / targets / position size
  notify.py        Telegram formatting and delivery
  state.py         alert cooldown memory
  sources/         kraken, hyperliquid, coingecko, dexscreener clients
tests/             unit tests for the math and the alert rendering
```
