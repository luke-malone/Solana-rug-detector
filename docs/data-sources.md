# Data sources (keeping it free)

The original design relied on Helius (paid Wallet API) and Birdeye (paid security and history
endpoints). This project instead aims to compute as much as possible **itself from standard
Solana RPC**, using free tiers only. Notes as of November 2026 – free tiers change, so check them.

## What's used now

| Source | Cost | Used for |
|---|---|---|
| Solana JSON-RPC (public endpoint or free Helius key) | Free | Mint account (authorities, Token-2022 extensions), supply, largest holders |

The public endpoint (`api.mainnet-beta.solana.com`) is heavily rate limited and often refuses
`getTokenLargestAccounts`. A free Helius key (1M credits/month, 10 requests/s, no card needed)
is the recommended setup – put its URL in `.env`.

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

- [ ] Does the Helius free plan allow `getTransactionsForAddress` (much cheaper history paging)?
- [ ] Does the free RPC actually return 2024 transactions?
- [ ] How many transactions does a typical pool have in its first 15 minutes? (decides how many tokens per month the free tier covers)
