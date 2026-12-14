"""Async Solana JSON-RPC client.

Only standard RPC methods are needed, so it works with a free Helius key, the free
public endpoint, or any other provider. Features:
- several endpoints in priority order (e.g. Helius first, public RPC as a backup)
- a rate limiter so we stay under free-tier limits (Helius free: 10 requests/s)
- retries with backoff on rate limits and server errors
- a cache for data that can never change (confirmed transactions, block times)
"""

import asyncio
import itertools
import json
import re
import time
from collections import Counter

import httpx

from rugindex.store import Cache

TX_VERSION = 1  # newest transaction version we can read (mainnet has v0 and v1 transactions)
IMMUTABLE_METHODS = {"getTransaction", "getBlockTime"}
RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class RpcError(Exception):
    """The RPC node returned an error (including rate limits) or couldn't be reached."""


class RateLimiter:
    """Spaces requests out evenly so we never go over `rate` requests per second."""

    def __init__(self, rate: float):
        self.interval = 1.0 / rate if rate > 0 else 0.0
        self._next = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        if not self.interval:
            return
        async with self._lock:
            now = time.monotonic()
            delay = self._next - now
            self._next = max(now, self._next) + self.interval
        if delay > 0:
            await asyncio.sleep(delay)


_RATE_LIMIT_TEXT = re.compile(r"rate.?limit|too many requests", re.IGNORECASE)


def _is_rate_limit_error(error: dict) -> bool:
    return error.get("code") in (429, -32429) or bool(_RATE_LIMIT_TEXT.search(str(error.get("message", ""))))


class SolanaRpc:
    def __init__(
        self,
        urls: str | list[str],
        *,
        max_rps: float = 8.0,
        max_concurrency: int = 8,
        retries: int = 3,
        backoff: float = 1.0,
        timeout: float = 20.0,
        cache: Cache | None = None,
        client: httpx.AsyncClient | None = None,
    ):
        self.urls = [urls] if isinstance(urls, str) else list(urls)
        if not self.urls:
            raise ValueError("at least one RPC URL is needed")
        self.retries = retries
        self.backoff = backoff
        self.cache = cache
        self.stats: Counter = Counter()  # requests actually sent, per method
        self._client = client or httpx.AsyncClient(timeout=timeout)
        self._ids = itertools.count(1)
        self._limiter = RateLimiter(max_rps)
        self._slots = asyncio.Semaphore(max_concurrency)

    @property
    def helius_url(self) -> str | None:
        return next((url for url in self.urls if "helius-rpc.com" in url), None)

    async def call(self, method: str, params: list, *, only_url: str | None = None):
        cache_key = json.dumps([method, params], sort_keys=True) if method in IMMUTABLE_METHODS else None
        if cache_key and self.cache is not None:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached

        errors = []
        for url in [only_url] if only_url else self.urls:
            try:
                result = await self._call_one(url, method, params)
            except _TryNextEndpoint as exc:
                errors.append(str(exc))
                continue
            if cache_key and self.cache is not None and result is not None:
                self.cache.put(cache_key, result)
            return result
        raise RpcError(f"{method}: " + "; ".join(errors))

    async def _call_one(self, url: str, method: str, params: list):
        payload = {"jsonrpc": "2.0", "id": next(self._ids), "method": method, "params": params}
        name = _endpoint_name(url)
        for attempt in range(self.retries + 1):
            if attempt:
                await asyncio.sleep(self.backoff * 2 ** (attempt - 1))
            async with self._slots:
                await self._limiter.wait()
                self.stats[method] += 1
                try:
                    response = await self._client.post(url, json=payload)
                except httpx.HTTPError as exc:
                    last = f"{name} unreachable ({exc.__class__.__name__})"
                    continue

            if response.status_code in RETRYABLE_STATUS:
                last = f"{name} HTTP {response.status_code}"
                continue
            try:
                body = response.json()
            except ValueError:
                raise _TryNextEndpoint(f"{name} HTTP {response.status_code}, not JSON")

            if "error" in body:
                error = body["error"] if isinstance(body["error"], dict) else {"message": body["error"]}
                if _is_rate_limit_error(error):
                    last = f"{name} rate limited"
                    continue
                # A real error (bad params, method not available on this plan...): don't retry here,
                # but the next endpoint might support it.
                raise _TryNextEndpoint(f"{name}: {error.get('message', error)}")
            return body["result"]
        raise _TryNextEndpoint(last)

    # ---------------- standard methods ----------------

    async def get_account_info(self, address: str, encoding: str = "jsonParsed") -> dict | None:
        """Account with parsed data (or base64), or None if it doesn't exist."""
        return (await self.call("getAccountInfo", [address, {"encoding": encoding}]))["value"]

    async def get_multiple_accounts(self, addresses: list[str], encoding: str = "jsonParsed") -> list[dict | None]:
        out = []
        for start in range(0, len(addresses), 100):  # RPC limit: 100 per call
            chunk = addresses[start : start + 100]
            out += (await self.call("getMultipleAccounts", [chunk, {"encoding": encoding}]))["value"]
        return out

    async def get_token_supply(self, mint: str) -> dict:
        return (await self.call("getTokenSupply", [mint]))["value"]

    async def get_token_largest_accounts(self, mint: str) -> list[dict]:
        """The 20 largest token accounts for a mint (some free RPCs throttle this method)."""
        return (await self.call("getTokenLargestAccounts", [mint]))["value"]

    async def get_token_accounts_by_owner(self, owner: str, mint: str) -> list[dict]:
        params = [owner, {"mint": mint}, {"encoding": "jsonParsed"}]
        return (await self.call("getTokenAccountsByOwner", params))["value"]

    async def get_signatures_for_address(self, address: str, limit: int = 1000, before: str | None = None) -> list[dict]:
        config: dict = {"limit": limit}
        if before:
            config["before"] = before
        return await self.call("getSignaturesForAddress", [address, config])

    async def get_transaction(self, signature: str) -> dict | None:
        config = {"encoding": "json", "maxSupportedTransactionVersion": TX_VERSION, "commitment": "confirmed"}
        return await self.call("getTransaction", [signature, config])

    async def get_block_time(self, slot: int) -> int | None:
        return await self.call("getBlockTime", [slot])

    # ---------------- Helius extra (free key; falls back if unavailable) ----------------

    async def get_transactions_for_address(self, address: str, config: dict) -> dict:
        """Helius getTransactionsForAddress: history oldest-first, many transactions per call."""
        if not self.helius_url:
            raise RpcError("getTransactionsForAddress needs a Helius endpoint")
        return await self.call("getTransactionsForAddress", [address, config], only_url=self.helius_url)

    async def aclose(self) -> None:
        await self._client.aclose()


class _TryNextEndpoint(Exception):
    pass


def _endpoint_name(url: str) -> str:
    """Endpoint name for error messages, without the API key."""
    return httpx.URL(url).host or "rpc"
