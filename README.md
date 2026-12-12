# Altcoin Radar

A scanner that hunts for altcoins **while they are still being accumulated**, scores them
on seven independent axes, works out entry / stop / targets, and pushes the ones that
clear the bar to Telegram with a reason for every claim.

Runs free on GitHub Actions every 20 minutes. No paid data, no API keys required
(one optional CoinGecko key for higher rate limits).

---

## The method, and why it is this method

Nobody can reliably predict a pump. What is *observable* is the sequence that tends to
come before one, and each stage of that sequence has a cheap, public fingerprint:

| Stage | What is actually happening | The fingerprint you can measure |
|---|---|---|
| **1. Accumulation** | Patient buyers absorb supply without moving price | Volume picks up while price goes nowhere; OBV and volume-delta climb ahead of price; funding rate sits at or below the median of every perp listed |
| **2. Compression** | Supply above is gone, so the order book gets thin near the price | Bollinger width falls into the bottom quintile; range tightens; volume dries up |
| **3. Ignition** | A small buy order meets no resistance | Price clears the 20-bar high on a volume z-score above 1.2 |

Buying stage 3 is buying the *edge* of ignition, not the middle of it. Buying stage 2 is
front-running with a worse price. Buying after price has already run 35% in a day is
donating money to whoever accumulated in stage 1. That distinction is the entire edge,
and it is why the scanner refuses to alert a good-looking chart that is mid-range.

### What "smart money" honestly means here

There is no free feed of whale wallets. What there is, and what this scanner uses:

- **Funding-rate rank across every Hyperliquid perp.** The single best public positioning
  signal. If a coin's funding is in the bottom 20% of all perps, shorts are paying longs
  to hold — that is literal fuel for a squeeze. If it is in the top 15%, longs are already
  crowded and every new buyer is exit liquidity.
- **Open interest versus 24h volume.** High ratio means leveraged hands, which means
  violent moves in both directions; it changes sizing, not direction.
- **OBV and volume-delta divergence.** Rising cumulative signed volume while price is flat
  is the oldest description of absorption that still works.
- **Buy/sell transaction split on-chain.** Who is hitting the ask, right now.

### Scoring

Each signal gets 0–100 on seven axes; the weighted total decides the tier.

| Axis | Weight | Measures |
|---|---|---|
| Volume | 0.18 | Volume z-score over 6h and 24h windows |
| Compression | 0.15 | Percentile of Bollinger width |
| Relative strength | 0.15 | Return minus BTC, 7d and 24h |
| Accumulation | 0.15 | OBV/CVD slope minus price slope |
| Positioning | 0.15 | Funding rank, OI-to-volume |
| Structure | 0.12 | EMA50 / SMA60 stack on 4h, EMA slope, proximity to range high |
| Liquidity | 0.10 | Daily turnover as % of market cap |

Tier A needs ≥78 **and** an actual breakout. Tier B needs ≥66 and a breakout or a coil
within 3% of it. Anything else is a nice chart, not a trade, and stays silent.

### Trade management (this is the part that decides whether you make money)

- Stop sits below the 10-bar swing low *or* 1.6×ATR14, whichever is further, capped at −12%.
- Position size is derived from that stop: risking 1% of the account means
  `size = 1% / stop_distance`. The alert prints the dollar size so this is not arithmetic you do at 2am.
- Take 40% at 1.5R, 40% at 3R, trail the rest under the last 4h higher low.
- Exit early if funding flips strongly positive while open interest falls — that is longs
  being trapped, and the move is over.
- Ten days without progress means the setup is stale. Free the capital.

---

## What this will not do

- It will not catch a pump before it starts. It catches **the conditions** that precede
  outsized moves, some of which fizzle.
- It cannot see insider buying, exchange listing news, or a team wallet moving tokens.
- On-chain microcaps are a lottery with a chart. The DEX side of the scanner hard-filters
  pairs under 3 days old, under $75k liquidity, or already up 400% in 24h — because those
  are rug shapes far more often than pump shapes.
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

- `universe.max_market_cap_usd` — lower it (e.g. 500M) for smaller, more explosive names.
- `universe.min_volume_usd` — raise it to cut slippage risk.
- `risk.account_usd` / `risk.risk_pct` — drives the position-size figures in every alert.
- `notify.min_tier` — `C` (current) sends every coin scoring 55 or more, not only the
  66+ trades; set `B` to go back to trades only.
- `notify.max_per_run` — caps messages per run; with `C`, lower it to 2 or 3 if the feed is noisy.
- `notify.cooldown_hours` — how long before the same coin can alert again.
- `notify.score_step` — how much a score must improve to re-alert inside the cooldown.
- `dex.enabled` — turn off the on-chain side if you only trade CEX.

## Layout

```
radar/
  main.py         orchestration: scan -> score -> notify -> persist
  cex_scan.py     the seven-axis scoring model for exchange-listed alts
  dex_scan.py     on-chain microcap scoring and trap filters
  indicators.py   pure price/volume math, no I/O
  levels.py       entry / stop / targets / position size
  notify.py       Telegram formatting and delivery
  state.py        alert cooldown memory
  sources/        kraken, hyperliquid, coingecko, dexscreener clients
tests/            unit tests for the math and the alert rendering
```
