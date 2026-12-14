"""Transaction history for an address, oldest first.

Two ways to get it:
1. Helius `getTransactionsForAddress` (gTFA): sorts oldest-first and returns up to 100
   full transactions per call (~10 credits). Helius's docs don't say if the free plan
   includes it, so we try it once and remember if it's refused.
2. Standard RPC fallback (works everywhere): page `getSignaturesForAddress` back to
   the very first transaction, then `getTransaction` for each one we need.
   Capped by `max_signature_pages` so a very busy address can't burn the budget.
"""

import asyncio
from dataclasses import dataclass, field

from rugindex.chain.transactions import succeeded
from rugindex.providers.rpc import RpcError, SolanaRpc

PAGE = 1000  # max signatures per getSignaturesForAddress call


@dataclass
class HistoryResult:
    transactions: list[dict] = field(default_factory=list)  # oldest first, successful only
    complete: bool = False  # True if we have everything from the start up to the time limit
    source: str = ""
    note: str = ""


@dataclass
class FirstActivity:
    block_time: int | None
    signature: str | None
    reached_start: bool  # False = too much history to find the first transaction
    scanned: int  # how many signatures were looked at


class History:
    def __init__(self, rpc: SolanaRpc, max_signature_pages: int = 5, try_gtfa: bool = True):
        self.rpc = rpc
        self.max_signature_pages = max_signature_pages
        self.gtfa_available = try_gtfa and rpc.helius_url is not None
        self.gtfa_error: str | None = None

    async def _gtfa(self, address: str, config: dict) -> dict | None:
        """One gTFA call, or None if Helius refuses it (then we stop trying)."""
        if not self.gtfa_available:
            return None
        try:
            return await self.rpc.get_transactions_for_address(address, config)
        except RpcError as exc:
            self.gtfa_available = False
            self.gtfa_error = str(exc)
            return None

    async def _all_signatures(self, address: str) -> tuple[list[dict], bool]:
        """Every signature for the address, newest first, if it fits in the page cap."""
        signatures, before = [], None
        for _ in range(self.max_signature_pages):
            page = await self.rpc.get_signatures_for_address(address, PAGE, before)
            signatures += page
            if len(page) < PAGE:
                return signatures, True
            before = page[-1]["signature"]
        return signatures, False

    async def earliest_transactions(self, address: str, limit: int, until_time: int | None = None) -> HistoryResult:
        """The first `limit` successful transactions touching `address` (up to `until_time`)."""
        filters: dict = {"status": "succeeded"}
        if until_time is not None:
            filters["blockTime"] = {"lte": until_time}
        txs, token = [], None
        while len(txs) < limit:
            config = {
                "transactionDetails": "full",
                "sortOrder": "asc",
                "limit": min(100, limit - len(txs)),
                "encoding": "json",
                "maxSupportedTransactionVersion": 1,
                "filters": filters,
            }
            if token:
                config["paginationToken"] = token
            result = await self._gtfa(address, config)
            if result is None:
                break
            txs += [tx for tx in result.get("data", []) if succeeded(tx)]
            token = result.get("paginationToken")
            if not token:
                return HistoryResult(txs, complete=True, source="helius gTFA")
        else:
            return HistoryResult(txs, complete=False, source="helius gTFA", note=f"first {limit} transactions only")

        # ---- fallback: standard RPC ----
        signatures, reached_start = await self._all_signatures(address)
        if not reached_start:
            return HistoryResult(
                source="rpc",
                note=f"more than {len(signatures)} transactions; couldn't reach the first one with the page cap",
            )
        wanted = [
            s
            for s in reversed(signatures)
            if s.get("err") is None and (until_time is None or (s.get("blockTime") or 0) <= until_time)
        ]
        fetched = await asyncio.gather(*(self.rpc.get_transaction(s["signature"]) for s in wanted[:limit]))
        txs = [tx for tx in fetched if succeeded(tx)]
        complete = len(wanted) <= limit
        note = "" if complete else f"first {limit} of {len(wanted)} transactions"
        return HistoryResult(txs, complete=complete, source="rpc", note=note)

    async def first_activity(self, address: str) -> FirstActivity:
        """When an address was first used (for wallet age)."""
        result = await self._gtfa(address, {"transactionDetails": "signatures", "sortOrder": "asc", "limit": 1})
        if result is not None:
            data = result.get("data", [])
            if not data:
                return FirstActivity(None, None, True, 0)
            return FirstActivity(data[0].get("blockTime"), data[0].get("signature"), True, 1)

        signatures, reached_start = await self._all_signatures(address)
        if not signatures:
            return FirstActivity(None, None, True, 0)
        oldest = signatures[-1]
        return FirstActivity(oldest.get("blockTime"), oldest["signature"], reached_start, len(signatures))

    async def wallet_activity_since(self, wallet: str, since_time: int, limit: int) -> HistoryResult | None:
        """Helius only: transactions that changed any of the wallet's token balances since a time.

        Returns None when gTFA isn't available (the caller then uses another method).
        """
        txs, token = [], None
        while len(txs) < limit:
            config = {
                "transactionDetails": "full",
                "sortOrder": "asc",
                "limit": min(100, limit - len(txs)),
                "encoding": "json",
                "maxSupportedTransactionVersion": 1,
                "filters": {"status": "succeeded", "tokenAccounts": "balanceChanged", "blockTime": {"gte": since_time}},
            }
            if token:
                config["paginationToken"] = token
            result = await self._gtfa(wallet, config)
            if result is None:
                return None
            txs += [tx for tx in result.get("data", []) if succeeded(tx)]
            token = result.get("paginationToken")
            if not token:
                return HistoryResult(txs, complete=True, source="helius gTFA")
        return HistoryResult(txs, complete=False, source="helius gTFA", note=f"more than {limit} transactions")

    async def recent_transactions(self, addresses: list[str], limit: int) -> HistoryResult:
        """All successful transactions touching any of `addresses`, if there are at most `limit`."""
        pages = await asyncio.gather(*(self.rpc.get_signatures_for_address(a, limit + 1) for a in addresses))
        if any(len(page) > limit for page in pages):
            return HistoryResult(source="rpc", note=f"more than {limit} transactions")
        unique = {s["signature"]: s for page in pages for s in page if s.get("err") is None}
        if len(unique) > limit:
            return HistoryResult(source="rpc", note=f"more than {limit} transactions")
        ordered = sorted(unique.values(), key=lambda s: (s.get("slot", 0), s["signature"]))
        fetched = await asyncio.gather(*(self.rpc.get_transaction(s["signature"]) for s in ordered))
        return HistoryResult([tx for tx in fetched if succeeded(tx)], complete=True, source="rpc")
