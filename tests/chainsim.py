"""Tiny fake blockchain for tests: deterministic addresses, transactions and a fake RPC.

Nothing here touches the network.
"""

import base64
import hashlib
import struct
from collections import Counter

from rugindex.chain.pubkey import TOKEN_2022_PROGRAM, b58encode, is_on_curve, pubkey_bytes
from rugindex.providers.rpc import RpcError
from rugindex.venues import pumpfun


def _address(label: str, want_on_curve: bool) -> str:
    counter = 0
    while True:
        raw = hashlib.sha256(f"{label}/{counter}".encode()).digest()
        if is_on_curve(raw) == want_on_curve:
            return b58encode(raw)
        counter += 1


def wallet(label: str) -> str:
    """A deterministic address ON the curve (looks like a normal wallet)."""
    return _address(label, True)


def program_owned(label: str) -> str:
    """A deterministic address OFF the curve (looks like a PDA / pool authority)."""
    return _address(label, False)


def token_balance(index: int, mint: str, owner: str, amount: int) -> dict:
    return {
        "accountIndex": index,
        "mint": mint,
        "owner": owner,
        "programId": TOKEN_2022_PROGRAM,
        "uiTokenAmount": {"amount": str(amount), "decimals": 6},
    }


def make_tx(
    sig: str,
    slot: int,
    block_time: int,
    keys: list[str],
    lamports: dict[str, tuple[int, int]] | None = None,
    tokens: dict[str, tuple[int, int]] | None = None,
    mint: str = "",
    err=None,
) -> dict:
    """A getTransaction-style result.

    lamports: address -> (pre, post) SOL balance
    tokens:   owner -> (pre, post) token balance of `mint` (one token account per owner)
    """
    lamports = lamports or {}
    tokens = tokens or {}
    pre_balances = [lamports.get(k, (0, 0))[0] for k in keys]
    post_balances = [lamports.get(k, (0, 0))[1] for k in keys]
    pre_tokens, post_tokens = [], []
    for i, (owner, (pre, post)) in enumerate(tokens.items()):
        index = len(keys) + i  # pretend token accounts sit after the listed keys
        pre_tokens.append(token_balance(index, mint, owner, pre))
        post_tokens.append(token_balance(index, mint, owner, post))
    return {
        "slot": slot,
        "blockTime": block_time,
        "transaction": {"signatures": [sig], "message": {"accountKeys": keys}},
        "meta": {
            "err": err,
            "fee": 5000,
            "preBalances": pre_balances,
            "postBalances": post_balances,
            "preTokenBalances": pre_tokens,
            "postTokenBalances": post_tokens,
            "loadedAddresses": {"writable": [], "readonly": []},
        },
    }


def curve_account(
    creator: str,
    *,
    real_token_reserves: int = 600_000_000_000_000,
    real_quote_reserves: int = 20_000_000_000,
    complete: bool = False,
    created_at_slot: int = 1000,
    truncate_to: int | None = None,
) -> dict:
    """A base64 getAccountInfo value for a pump.fun BondingCurve (206-byte layout)."""
    zero = bytes(32)
    data = pumpfun.BONDING_CURVE_DISCRIMINATOR
    data += struct.pack("<QQQQQ", 1_000_000_000_000_000, 30_000_000_000, real_token_reserves, real_quote_reserves, 10**15)
    data += bytes([complete]) + pubkey_bytes(creator) + b"\x00\x00"  # complete, creator, mayhem, cashback
    data += zero  # quote_mint (default = SOL)
    data += struct.pack("<Q", 0) + b"\x00\x00" + struct.pack("<QQ", 0, 0)  # fee bps, flags, fees
    data += b"\x00" + struct.pack("<QQQQ", 0, 0, 0, created_at_slot)  # depth .. created_at_slot
    data += zero  # tax_exempt_creator
    assert len(data) == 206
    if truncate_to:
        data = data[:truncate_to]
    return {"owner": pumpfun.PUMP_PROGRAM, "data": [base64.b64encode(data).decode(), "base64"], "lamports": 1}


def parsed_token_account(owner: str, mint: str, amount: int) -> dict:
    return {
        "owner": TOKEN_2022_PROGRAM,
        "data": {
            "program": "spl-token-2022",
            "parsed": {"type": "account", "info": {"owner": owner, "mint": mint, "tokenAmount": {"amount": str(amount)}}},
        },
    }


class FakeRpc:
    """Answers the RPC methods the service uses from in-memory dictionaries."""

    helius_url = None

    def __init__(self):
        self.stats: Counter = Counter()
        self.accounts: dict[str, dict] = {}
        self.largest: dict[str, list[dict]] = {}
        self.token_accounts: dict[tuple[str, str], list[dict]] = {}
        self.signatures: dict[str, list[dict]] = {}  # newest first, like the real RPC
        self.transactions: dict[str, dict] = {}
        self.block_times: dict[int, int] = {}
        self.fail: set[str] = set()  # method names that should raise RpcError

    def _count(self, method: str) -> None:
        self.stats[method] += 1
        if method in self.fail:
            raise RpcError(f"{method}: rate limited by the RPC provider")

    def add_transaction(self, tx: dict, *addresses: str) -> None:
        sig = tx["transaction"]["signatures"][0]
        self.transactions[sig] = tx
        for address in addresses:
            info = {"signature": sig, "slot": tx["slot"], "blockTime": tx["blockTime"], "err": tx["meta"]["err"]}
            self.signatures.setdefault(address, []).insert(0, info)

    async def get_account_info(self, address, encoding="jsonParsed"):
        self._count("getAccountInfo")
        return self.accounts.get(address)

    async def get_multiple_accounts(self, addresses, encoding="jsonParsed"):
        self._count("getMultipleAccounts")
        return [self.accounts.get(a) for a in addresses]

    async def get_token_largest_accounts(self, mint):
        self._count("getTokenLargestAccounts")
        return self.largest.get(mint, [])

    async def get_token_accounts_by_owner(self, owner, mint):
        self._count("getTokenAccountsByOwner")
        return self.token_accounts.get((owner, mint), [])

    async def get_signatures_for_address(self, address, limit=1000, before=None):
        self._count("getSignaturesForAddress")
        sigs = self.signatures.get(address, [])
        if before:
            index = next(i for i, s in enumerate(sigs) if s["signature"] == before)
            sigs = sigs[index + 1 :]
        return sigs[:limit]

    async def get_transaction(self, signature):
        self._count("getTransaction")
        return self.transactions.get(signature)

    async def get_block_time(self, slot):
        self._count("getBlockTime")
        return self.block_times.get(slot)
