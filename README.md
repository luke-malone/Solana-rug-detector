# Solana Rug Detector

![tests](https://github.com/luke-malone/Solana-rug-detector/actions/workflows/tests.yml/badge.svg)

An **explainable rug-pull risk score (0–100)** for Solana tokens, with a FastAPI backend and a
Chrome extension. Instead of a black-box "safe / scam" label, it shows *which* checks pushed the
score up, and how much of the score it could actually calculate.

> 🚧 **v1 – first working version.** 11 checks covering token permissions, holders, the creator
> wallet and the first 15 minutes of trading on pump.fun. The weights are still hand-set guesses –
> measuring how well it actually works is the next step (see the [roadmap](#roadmap)).

**Tech:** Python · FastAPI · httpx · SQLite · Solana JSON-RPC · Chrome extension (Manifest V3) · pytest · GitHub Actions

## Why

Most new Solana tokens are memecoins, and lots of them are set up so the creator can take the
money ("rug pull") – by keeping the power to mint or freeze tokens, holding most of the supply,
or buying in early and dumping on everyone else. Existing checkers mostly give a score without
saying how it's calculated. This project aims to:

- be **transparent** – every point of the score is traced back to a check
- run for **£0** – it only uses standard Solana RPC calls (a free Helius key + the free public RPC), no paid data APIs
- eventually be **evaluated** – checked against labelled rug pulls, not just hand-picked rules

## How the score works

```
Solana RPC ──▶ features ──────────────▶ indicators (0-100) ──▶ weighted score ──▶ floors ──▶ 0-100 risk index
               "freeze authority: yes"   100                    × weight              e.g. freeze active → at least 70
               "creator sold 100%"       100                                          creator dumped → at least 60
```

1. **Features** – raw facts about the token (e.g. "freeze authority is still active", "snipers bought 20% in the first 5 slots")
2. **Indicators** – each feature mapped to 0 (safe) … 100 (risky)
3. **Weighted score** – average of the indicators, using the weights in [`config/weights.toml`](config/weights.toml)
4. **Floors** – dangerous powers (freeze authority, Token-2022 tricks) and a creator who has already
   dumped set a minimum score, so they can't be averaged away by good-looking stats
5. **Missing ≠ zero** – if a check can't be done (rate limit, too much history, not a pump.fun
   token), it's left out and the **confidence** goes down, instead of pretending it was safe

### The checks (v1)

| Check | What it means | Weight | Floor |
|---|---|---|---|
| Mint authority active | Creator can print more tokens | 12 | 50 |
| Freeze authority active | Creator can freeze your tokens so you can't sell | 12 | 70 |
| Risky Token-2022 extensions | Permanent delegate, non-transferable, frozen by default, transfer hook, fee > 5%, pausable | 12 | 80 |
| Top 10 wallets % | Supply held by the 10 biggest **wallets** (pools, bonding curve, burn address left out) | 11 | – |
| Largest wallet % | Supply held by the single biggest wallet | 5 | – |
| Creator holding % | How much the creator still holds (how much they *could* dump) | 13 | – |
| Sniper / bundle % | Supply bought by other wallets within 5 slots of launch | 9 | – |
| Creator sold % | How much of the creator's tokens they've already sold | 8 | 60 if ≥ 90% |
| Creator wallet age | Days between the wallet's first transaction and the launch | 6 | – |
| Early sell/buy ratio | SOL out vs SOL in during the first 15 minutes | 6 | – |
| Early unique buyers | How many different wallets bought in the first 15 minutes | 6 | – |

The weights come from the rubric in my design doc (feature weight × category weight), rescaled to
add up to 100. They're **priors, not fitted values** – that's what the research part is for.

Regulated stablecoins (USDC, USDT, PYUSD) are **allowlisted** – they keep mint/freeze authority for
legal reasons, and other checkers wrongly flag them.

### How it gets the data for free

- **pump.fun bonding curve**: every pump.fun token has its curve at an address derived from the
  mint, so one `getAccountInfo` gives the creator, the launch slot and how close it is to graduating.
  I decode it by hand from pump.fun's published IDL.
- **Trades without decoding instructions**: a trade is found from balance changes – a wallet's
  token balance goes up while SOL goes into the curve = a buy. This keeps working when a program
  changes its instruction format.
- **Wallets vs programs**: normal wallets are points on the ed25519 curve, program-owned addresses
  (PDAs) aren't. Checking that (in plain Python) separates real holders from pools and vaults.
- **History**: uses Helius `getTransactionsForAddress` (oldest-first, 100 transactions per call)
  when the key allows it, otherwise pages through `getSignaturesForAddress` + `getTransaction`.
- **Budget**: transactions are cached in SQLite (they never change), requests are rate-limited to
  stay under the free tier, and every history lookup has a cap in `[limits]` in the config.

## Example

A simulated pump.fun launch from the test suite ([`tests/conftest.py`](tests/conftest.py)): the
creator buys 10% at launch, a sniper grabs 20% one slot later, 30 small buyers follow, and then the
creator sells everything.

```
Risk score: 60.0 / 100  (medium)
Confidence: 100% of features available

  venue                      pump.fun bonding curve
  bonding_curve_progress_pct 24.35
  creator                    Cm5B9viz4vN4vAF3v6tGBmx4vMx58rJQzV7KnBmXTC1D
  launch_time                2025-12-06T05:46:40+00:00

  mint_authority_active        0.0   mint authority: revoked
  freeze_authority_active      0.0   freeze authority: revoked
  risky_extensions             0.0   none
  top10_holder_pct             2.5   top 10 wallets hold 21.0% (another 76.9% sits in pools/programs, not counted)
  largest_holder_pct          60.0   largest wallet holds 20.0% of supply
  creator_holding_pct          0.0   creator wallet holds 0.0% of supply
  sniper_supply_pct           60.0   other wallets bought 20.0% of supply in the first 6 slots
  creator_sold_pct           100.0   creator has sold or sent 100.0% of the tokens they got
  creator_wallet_age_days    100.0   wallet first used 0.5 days before launch
  early_sell_buy_ratio         0.0   first 15 min: 3.00 SOL sold vs 10.00 SOL bought
  early_unique_buyers         75.6   32 different wallets bought in the first 15 min

  ! The creator has already sold almost all of their tokens: a dump may already have happened
```

The revoked authorities (normal on pump.fun) pull the raw average down to about 27, but the
"creator already dumped" floor keeps it at 60. The same command works on a real mint address.

## Running it

Needs Python 3.11+.

```bash
python -m venv .venv
.venv\Scripts\activate                # Mac/Linux: source .venv/bin/activate
pip install -e ".[dev]"
copy .env.example .env                # then paste your free Helius key into .env

python -m rugindex <token mint address>     # command line
uvicorn rugindex.api:app --reload           # API on http://localhost:8000/docs
pytest                                      # tests (no network needed)
```

Without a Helius key it falls back to the public Solana RPC, which works but rate-limits a lot,
so some checks will come back "unknown".

### Chrome extension

1. Start the API (above)
2. Go to `chrome://extensions`, turn on **Developer mode**, click **Load unpacked** and pick the `extension/` folder
3. Open a token page on pump.fun, Solscan, Birdeye or RugCheck and click the extension – it reads the
   address from the URL and shows the score, the reasons and some context (creator, launch time, curve progress)

The extension only talks to the local API, so the Helius key never leaves the backend.

## Project structure

```
config/weights.toml        weights, floors, limits and allowlist (all scoring settings in one place)
src/rugindex/
  chain/pubkey.py          base58, ed25519 on-curve check, PDA + token account derivation
  chain/transactions.py    reading transactions, finding trades from balance changes
  venues/pumpfun.py        pump.fun bonding curve address + decoder
  providers/rpc.py         async JSON-RPC client: rate limit, retries, Helius → public fallback, cache
  providers/history.py     transaction history (Helius gTFA or standard RPC), with caps
  features/                mint (permissions), holders, creator, launch (first 15 minutes)
  scoring.py               indicators, weighted score, floors, confidence
  service.py               fetch → features → score
  api.py                   FastAPI backend (caches scores for 2 minutes)
extension/                 Chrome extension (Manifest V3)
tests/                     pytest with a small fake blockchain (tests/chainsim.py), no network
docs/                      design notes and free data sources
```

## Roadmap

- [x] v0.1 – scoring pipeline, 5 snapshot checks, API, extension, tests + CI
- [x] v1 – pump.fun bonding curve, wallet-level holders, creator checks, first-15-minute trading checks, caching
- [ ] Research mode: score past launches *as of* T0 + 5 and T0 + 15 minutes and label what happened after (see [`labels.py`](src/rugindex/labels.py))
- [ ] Measure it: average precision vs simple baselines and existing checkers (RugCheck, Jupiter)
- [ ] Replace hand-set weights with fitted ones (logistic regression) – the permission checks are almost
      always "revoked" on pump.fun, so they probably need a much smaller weight there
- [ ] PumpSwap / Raydium pools: liquidity and LP-burned checks after graduation
- [ ] Serial launchers: remember creators across tokens and flag repeat launches

See [docs/design.md](docs/design.md) for the full design and [docs/data-sources.md](docs/data-sources.md)
for how it stays free.

## Disclaimer

This is a student project for learning. The score is a risk *indicator*, not a guarantee and not
financial advice. A low score doesn't mean a token is safe.
