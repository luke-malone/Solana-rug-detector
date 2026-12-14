# Design notes

These notes summarise my design document *"Solana Rug-Pull Risk Index: API-to-Feature Mapping
and Weights" (v0.1)* and the changes I've made after reviewing it.

## Core ideas (kept from v0.1)

- **Four layers:** raw data → feature → indicator (0–100) → contribution (indicator × weight).
  Weights belong to features, never to API endpoints.
- **One set of feature functions, two modes.** *Live mode* scores a token now (the extension).
  *Research mode* computes the same features "as of" a time *t* after launch for past tokens, so
  there's no difference between how the model is trained and how it's used.
- **Assessment time:** *t* = T0 + 15 minutes, where T0 is when the token first has liquidity
  (later also T0 + 5, 30, 60).
- **Gates + weights:** dangerous capabilities set a floor on the score instead of being averaged.
- **Missing is not zero:** unknown features are dropped, weights renormalised and a confidence reported.
- **Weights from a rubric for now**, to be replaced by fitted weights once there's labelled data.

## Changes after reviewing v0.1

| Problem found in v0.1 | Change |
|---|---|
| The text says freeze authority sets a floor, but the floor rules didn't include it – on its own it only added ~5 points | Floors for freeze authority, mint authority and risky Token-2022 extensions; a test checks every capability flag has a floor |
| No definition of what counts as a rug, so the score can't be evaluated | Outcome labels defined in `labels.py`: liquidity rug, dump rug, freeze rug, and a separate "died" class |
| Designed mainly around liquidity removal, but most recent Solana rugs are creator/insider dumps | Roadmap prioritises creator and insider selling features |
| T0 is unclear for pump.fun tokens (most launches start on a bonding curve, with no LP) | Start with pump.fun only, T0 = bonding-curve creation, assess at T0 + 5 and T0 + 15; LP features count as "not applicable" on the curve rather than 0 |
| T0 + 15 is late – a lot of rugs happen within the first half hour | T0 + 5 added as a second assessment time; tokens already rugged by *t* are excluded from evaluation |
| Stablecoins like USDC get flagged because they keep mint/freeze authority | Allowlist in `weights.toml` |
| Depended on paid Birdeye / Helius Wallet endpoints | Only standard RPC (+ an optional free Helius method); see `data-sources.md` |
| Holder concentration counted pool vaults as "holders" | v1 groups by owner wallet and leaves out program-owned (off-curve) owners, the bonding curve and the burn address |

## What v1 implements

- **Venue:** pump.fun bonding curve (found from the mint, decoded from the published IDL). Other
  tokens still get the permission and holder checks; launch checks count as "not applicable".
- **Checks:** 11 features in 4 of the design's categories – permissions, holders, creator, early
  trading (first 15 minutes). Weights = design feature weight × category weight, rescaled to 100.
- **Floors:** freeze (70), mint (50), risky extensions (80), and a new threshold floor – creator has
  sold ≥ 90% → at least 60. Without it, a dev who already dumped scored "low", because pump.fun
  always revokes mint/freeze authority and those three checks dilute the average.
- **Live mode only:** scores the token *now*. The launch checks look at its first 15 minutes, but
  holders and creator balance are current values. "As of T0 + t" research mode is next.

Known weak spots to measure before trusting it: thresholds are guesses; sniper share ignores
whether snipers are linked to the creator; creator "sold" counts transfers to other wallets too;
only the 20 largest token accounts are visible.

## Planned label definitions

Measured only **after** *t* (7-day window, 72 hours with no trades = inactive):

- **rug_liquidity** – a creator-linked wallet removes ≥ 90% of liquidity at a profit
- **rug_dump** – creator/insider wallets sell most of their supply and price falls ≥ 90%
- **rug_freeze** – freeze authority or a Token-2022 extension used against holders
- **died** – activity stops without insider extraction (kept separate, because almost every memecoin dies)

## Evaluation plan

1. Rules-only score (this repo, v1)
2. Build a labelled sample of past launches (a few thousand tokens is realistic for free)
3. Compare the score against simple baselines and existing checkers, using a time-based split
   (train on earlier months, test on later ones)
4. Fit a logistic regression and calibrate it, keeping the score explainable
