"""Minimal async Solana JSON-RPC client.

Uses only standard RPC methods, so it works with the free public endpoint,
a free Helius key, or any other provider - no paid APIs needed.
"""

import itertools

import httpx


class RpcError(Exception):
    """The RPC node returned an error (including rate limits) or couldn't be reached."""


class SolanaRpc:
    def __init__(self, url: str, timeout: float = 15.0, client: httpx.AsyncClient | None = None):
        self.url = url
        self._client = client or httpx.AsyncClient(timeout=timeout)
        self._ids = itertools.count(1)

    async def call(self, method: str, params: list):
        payload = {"jsonrpc": "2.0", "id": next(self._ids), "method": method, "params": params}
        try:
            response = await self._client.post(self.url, json=payload)
        except httpx.HTTPError as exc:
            raise RpcError(f"{method}: could not reach RPC ({exc})") from exc

        if response.status_code == 429:
            raise RpcError(f"{method}: rate limited by the RPC provider")
        try:
            body = response.json()
        except ValueError as exc:
            raise RpcError(f"{method}: HTTP {response.status_code}, response was not JSON") from exc

        if "error" in body:
            raise RpcError(f"{method}: {body['error'].get('message', body['error'])}")
        return body["result"]

    async def get_account_info(self, address: str) -> dict | None:
        """Account with parsed data (mint fields, Token-2022 extensions), or None if it doesn't exist."""
        result = await self.call("getAccountInfo", [address, {"encoding": "jsonParsed"}])
        return result["value"]

    async def get_token_supply(self, mint: str) -> dict:
        return (await self.call("getTokenSupply", [mint]))["value"]

    async def get_token_largest_accounts(self, mint: str) -> list[dict]:
        """The 20 largest token accounts for a mint (note: some free RPCs throttle this method)."""
        return (await self.call("getTokenLargestAccounts", [mint]))["value"]

    async def aclose(self):
        await self._client.aclose()
