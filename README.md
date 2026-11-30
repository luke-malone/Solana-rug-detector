# Solana Rug Detector

![tests](https://github.com/luke-malone/Solana-rug-detector/actions/workflows/tests.yml/badge.svg)

An **explainable rug-pull risk score (0–100)** for Solana tokens, with a FastAPI backend and a
Chrome extension. Instead of a black-box "safe / scam" label, it shows *which* checks pushed the
score up, and how much of the score it could actually calculate.

> 🚧 **Work in progress (v0.1).** The scoring pipeline, API and extension work end to end with the
> first five checks. Early-trading checks (snipers, liquidity pulls, creator selling) are next –
> see the [roadmap](#roadmap).

**Tech:** Python · FastAPI · httpx · Solana JSON-RPC · Chrome extension (Manifest V3) · pytest · GitHub Actions

## Why

Most new Solana tokens are memecoins, and lots of them are set up so the creator can take the
money ("rug pull") – by keeping the power to mint or freeze tokens, holding most of the supply,
or pulling the liquidity. Existing checkers mostly give a score without saying how it's
calculated. This project aims to:

- be **transparent** – every point of the score is traced back to a check
- run for **£0** – it only needs standard Solana RPC calls, no paid data APIs
- eventually be **evaluated** – checked against labelled rug pulls, not just hand-picked rules

## How the score works

```
Solana RPC ──▶ features ──────────────▶ indicators (0-100) ──▶ weighted score ──▶ floors ──▶ 0-100 risk index
               "freeze authority: yes"   100                    × weight              e.g. freeze active → at least 70
               "top 10 hold 60%"         67
```

1. **Features** – raw facts about the token (e.g. "freeze authority is still active", "top 10 accounts hold 60%")
2. **Indicators** – each feature mapped to 0 (safe) … 100 (risky)
3. **Weighted score** – average of the indicators, using the weights in [`config/weights.toml`](config/weights.toml)
4. **Floors** – dangerous powers (freeze authority, Token-2022 tricks like a permanent delegate) set
   a minimum score so they can't be averaged away by good-looking stats
5. **Missing ≠ zero** – if a check can't be done (e.g. the RPC rate-limits it), it's left out and the
   **confidence** goes down, instead of pretending it was safe

### Current checks (v0.1)

| Check | What it means | Weight | Floor |
|---|---|---|---|
| Mint authority active | Creator can print more tokens | 10 | 50 |
| Freeze authority active | Creator can freeze your tokens so you can't sell | 10 | 70 |
| Risky Token-2022 extensions | Permanent delegate, non-transferable, frozen by default, transfer hook, fee > 5%, pausable | 15 | 80 |
| Top 10 holder % | Share of supply in the 10 biggest accounts | 25 | – |
| Largest holder % | Share of supply in the biggest account | 15 | – |

Regulated stablecoins (USDC, USDT, PYUSD) are **allowlisted** – they keep mint/freeze authority for
legal reasons, and other checkers wrongly flag them.

## Example

```
$ python -m rugindex DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263

Risk score: 0.0 / 100  (low)
Confidence: 47% of features available

  mint_authority_active      0.0   mint authority: revoked
  freeze_authority_active    0.0   freeze authority: revoked
  risky_extensions           0.0   standard SPL token, no extensions
  top10_holder_pct         unknown   getTokenLargestAccounts: rate limited by the RPC provider
  largest_holder_pct       unknown   getTokenLargestAccounts: rate limited by the RPC provider
```

(The free public RPC refused the holder lookup here, so the confidence drops to 47% – with a free
Helius key all five checks run.)

## Running it

Needs Python 3.11+.

```bash
python -m venv .venv
.venv\Scripts\activate                # Mac/Linux: source .venv/bin/activate
pip install -e ".[dev]"
copy .env.example .env                # optional: put a free Helius RPC URL in here

python -m rugindex <token mint address>     # command line
uvicorn rugindex.api:app --reload           # API on http://localhost:8000/docs
pytest                                      # tests (no network needed)
```

### Chrome extension

1. Start the API (above)
2. Go to `chrome://extensions`, turn on **Developer mode**, click **Load unpacked** and pick the `extension/` folder
3. Open a token page on Solscan, Birdeye, pump.fun or RugCheck and click the extension – it reads the
   address from the URL and shows the score

## Project structure

```
config/weights.toml        weights, floors and allowlist (all scoring settings in one place)
src/rugindex/
  providers/rpc.py         small async Solana JSON-RPC client
  features/mint.py         checks from the mint account (authorities, Token-2022 extensions)
  features/holders.py      holder concentration checks
  scoring.py               indicators, weighted score, floors, confidence
  service.py               fetch → features → score
  labels.py                outcome labels for the research dataset (planned)
  api.py                   FastAPI backend
extension/                 Chrome extension (Manifest V3)
tests/                     pytest, using recorded mainnet responses + hand-made fixtures
docs/                      design notes and free data sources
```

## Roadmap

- [x] v0.1 – scoring pipeline, 5 snapshot checks, API, extension, tests + CI
- [ ] Focus on pump.fun launches first: decode the bonding curve (T0 = curve creation), then PumpSwap / Raydium pools → liquidity and LP burned %
- [ ] Exclude pool vaults from holder concentration
- [ ] Early-trading checks at T0 + 5 and T0 + 15 minutes: sniper / same-slot bundle buys, creator and insider selling, liquidity removed
- [ ] Creator wallet history (how it was funded, previous launches)
- [ ] Research mode: build a labelled dataset of past launches (see [`labels.py`](src/rugindex/labels.py)) and measure how well the score works
- [ ] Replace hand-set weights with fitted ones (logistic regression) and compare against existing checkers

See [docs/design.md](docs/design.md) for the full design and [docs/data-sources.md](docs/data-sources.md)
for how it stays free.

## Disclaimer

This is a student project for learning. The score is a risk *indicator*, not a guarantee and not
financial advice. A low score doesn't mean a token is safe.
