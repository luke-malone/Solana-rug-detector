# Data sources (keeping it free)

The original design relied on Helius (paid Wallet API) and Birdeye (paid security and history
endpoints). This project instead aims to compute as much as possible **itself from standard
Solana RPC**, using free tiers only. Notes as of November 2026 – free tiers change, so check them.

## What's used now

| Source | Cost | Used for |
|---|---|---|
| Helius free key (`HELIUS_API_KEY`) – tried first | Free, 1M credits/month, 10 req/s | Every standard RPC call below, plus `getTransactionsForAddress` for history if the plan allows it |
| Public Solana RPC (`SOLANA_RPC_URL`) – backup | Free, ~100 req/10 s per IP | Same calls, used when Helius is rate limited or down |

Standard RPC methods used in v1 (all 1 credit on Helius):

| Method | For |
|---|---|
| `getAccountInfo` | mint (authorities, extensions), pump.fun bonding curve (base64, decoded by hand) |
| `getTokenLargestAccounts` + `getMultipleAccounts` | 20 biggest token accounts and who owns them |
| `getTokenAccountsByOwner` | creator's current balance |
| `getSignaturesForAddress` + `getTransaction` | launch window trades, creator's token history, wallet age |
| `getBlockTime` | launch time from the curve's `created_at_slot` |

Optional Helius method: `getTransactionsForAddress` (oldest-first, up to 100 full transactions
for ~10 credits). Helius's docs don't say whether the free plan includes it; it worked on a free key in
December 2026. The code still tries it once and falls back to the standard methods if it's refused (the result's `context` says which
was used).

Rough cost per pump.fun token on the standard-RPC path: ~25–250 calls depending on how busy the
launch was (transactions are cached in SQLite, so re-scoring is much cheaper). On 1M free credits
that's thousands of tokens a month.

## Plan for the other features

| Feature group | Paid source in v0.1 design | Free approach |
|---|---|---|
| Authorities, extensions, metadata | Birdeye `token_security` | **Compute** from `getAccountInfo` (done) |
| Holder concentration | Birdeye holders | **Compute** from `getTokenLargestAccounts` (done), excluding pool vaults (todo) |
| Liquidity in USD, LP burned % | Birdeye liquidity OHLC | **Compute** by decoding the pool account (pump.fun bonding curve, PumpSwap, Raydium) and its vault balances, priced with a SOL/USD pool or Jupiter's free price API |
| Early trades, snipers, bundles | Birdeye trades / first-buyers | **Compute** buys and sells from the pool's transactions (`getSignaturesForAddress` + `getTransaction`, token balance changes) |
| Creator funding / wallet links | Helius Wallet API `funded-by` (paid only) | **Compute** from the creator wallet's first incoming SOL transfer |
| Live new-token feed | Helius Enhanced WebSockets (paid) | Standard `logsSubscribe`, or PumpPortal's free new-token stream |
| Sellability (honeypot check) | – | Live only: Jupiter quote + `simulateTransaction` |
| Cross-checks | – | RugCheck and Jupiter token APIs (free, keyless/free key) – useful as a benchmark |

## Historical data for research mode

| Option | Notes |
|---|---|
| Free RPC archive (e.g. Helius free plan) | Can replay a past token's first hour, but each transaction costs a call – fine for a few thousand tokens over time |
| Google BigQuery public Solana dataset | Free sandbox with 1 TB of queries/month – good for picking a sample of past launches cheaply |
| SolRPDS dataset (2025, CC BY 4.0) | Labelled Solana pools up to Nov 2024 – useful as a rough starting point, but its labels are "signals", not proof |

## Still to test (one call each with a free key)

- [x] Does the Helius free plan allow `getTransactionsForAddress`? **Yes** (tested 14 Dec 2026): a full score of a graduated pump.fun token took 9 calls with no fallback
- [ ] Does the free RPC actually return 2024 transactions?
- [ ] How many transactions does a typical pool have in its first 15 minutes? (decides how many tokens per month the free tier covers)
