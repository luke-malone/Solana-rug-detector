"""Builds the RPC client from environment variables (.env).

HELIUS_API_KEY   free key from dashboard.helius.dev -> used first
SOLANA_RPC_URL   backup endpoint (default: the free public Solana RPC)
RUGINDEX_CACHE   where to keep the SQLite cache (default: .cache/rugindex.sqlite)
"""

import os

from rugindex.config import Config
from rugindex.providers.rpc import SolanaRpc
from rugindex.store import Cache

PUBLIC_RPC = "https://api.mainnet-beta.solana.com"
HELIUS_RPC = "https://mainnet.helius-rpc.com/?api-key={key}"


def rpc_urls() -> list[str]:
    urls = []
    if key := os.getenv("HELIUS_API_KEY", "").strip():
        urls.append(HELIUS_RPC.format(key=key))
    backup = os.getenv("SOLANA_RPC_URL", "").strip() or PUBLIC_RPC
    if backup not in urls:
        urls.append(backup)
    return urls


def build_rpc(config: Config) -> SolanaRpc:
    urls = rpc_urls()
    # The public endpoint allows ~100 requests per 10 s (and 40 per method), so go slower without Helius.
    max_rps = config.limits.max_rps if "helius-rpc.com" in urls[0] else min(config.limits.max_rps, 3.5)
    cache = Cache(os.getenv("RUGINDEX_CACHE", ".cache/rugindex.sqlite"))
    return SolanaRpc(urls, max_rps=max_rps, cache=cache)
