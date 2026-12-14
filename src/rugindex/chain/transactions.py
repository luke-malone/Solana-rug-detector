"""Reading getTransaction results (encoding "json").

Trades are found from balance changes instead of decoding instructions:
for each wallet, token balance up + SOL into the pool = a buy, and the reverse is a sell.
That keeps working when a venue changes its instruction format or a swap is routed
through an aggregator.
"""

from dataclasses import dataclass

from rugindex.chain.pubkey import is_on_curve


@dataclass
class Trade:
    signature: str
    slot: int
    block_time: int | None
    wallet: str
    side: str  # "buy" or "sell"
    tokens: int  # raw token amount (no decimals applied)
    value: int  # what the trade was worth in the quote token's base units (lamports when paired with SOL)


def signature(tx: dict) -> str:
    return tx["transaction"]["signatures"][0]


def account_keys(tx: dict) -> list[str]:
    """All account addresses in balance-index order (static keys, then address-table lookups)."""
    keys = []
    for key in tx["transaction"]["message"]["accountKeys"]:
        keys.append(key["pubkey"] if isinstance(key, dict) else key)
    loaded = (tx.get("meta") or {}).get("loadedAddresses") or {}
    return keys + list(loaded.get("writable", [])) + list(loaded.get("readonly", []))


def fee_payer(tx: dict) -> str:
    return account_keys(tx)[0]


def succeeded(tx: dict | None) -> bool:
    return bool(tx) and (tx.get("meta") or {}).get("err") is None


def lamport_change(tx: dict, address: str) -> int:
    keys = account_keys(tx)
    if address not in keys:
        return 0
    i = keys.index(address)
    meta = tx["meta"]
    return meta["postBalances"][i] - meta["preBalances"][i]


def token_changes(tx: dict, mint: str) -> dict[str, int]:
    """Net change in raw token amount per OWNER (summed over all their token accounts)."""
    meta = tx.get("meta") or {}
    changes: dict[str, int] = {}
    for sign, balances in ((-1, meta.get("preTokenBalances") or []), (1, meta.get("postTokenBalances") or [])):
        for bal in balances:
            if bal.get("mint") != mint or not bal.get("owner"):
                continue
            amount = int(bal["uiTokenAmount"]["amount"])
            changes[bal["owner"]] = changes.get(bal["owner"], 0) + sign * amount
    return {owner: delta for owner, delta in changes.items() if delta}


def pool_trades(tx: dict, pool: str, mint: str, quote_mint: str | None = None) -> list[Trade]:
    """Buys and sells against one pool account (e.g. a pump.fun bonding curve) in a transaction.

    Each wallet's token change sets its side and size. The pool's change in the quote
    asset is the value traded, split between the wallets by token amount. The quote is
    SOL (the pool's lamports) unless `quote_mint` is given - some pump.fun coins are
    paired with another token instead. (Using the pool's token
    change as the price would break on the creation transaction, where the whole
    supply is minted into the pool.) Program-controlled owners (PDAs) are skipped so
    routers and vaults don't count as traders.
    """
    if not succeeded(tx):
        return []
    changes = token_changes(tx, mint)
    if changes.pop(pool, 0) == 0:
        return []  # the pool's tokens didn't move: not a trade on this pool
    traders = {wallet: delta for wallet, delta in changes.items() if is_on_curve(wallet)}
    total_tokens = sum(abs(delta) for delta in traders.values())
    if quote_mint is None:
        pool_value = abs(lamport_change(tx, pool))
    else:
        pool_value = abs(token_changes(tx, quote_mint).get(pool, 0))

    trades = []
    for wallet, delta in traders.items():
        trades.append(
            Trade(
                signature=signature(tx),
                slot=tx["slot"],
                block_time=tx.get("blockTime"),
                wallet=wallet,
                side="buy" if delta > 0 else "sell",
                tokens=abs(delta),
                value=round(pool_value * abs(delta) / total_tokens),
            )
        )
    return trades
