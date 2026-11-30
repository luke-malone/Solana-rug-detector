"""Concentration features from getTokenSupply + getTokenLargestAccounts.

Known limitation (v0.1): the largest accounts include the liquidity pool's vault and
exchange wallets, so concentration is overestimated for tokens with a big pool.
Excluding pool vaults is on the roadmap (needs pool decoding).
"""

from rugindex.models import Feature


def _pct(part: int, total: int) -> float:
    return round(100 * part / total, 2) if total else 0.0


def top10_holder_pct(largest_accounts: list[dict], supply: int) -> Feature:
    amounts = sorted((int(acc["amount"]) for acc in largest_accounts), reverse=True)[:10]
    pct = _pct(sum(amounts), supply)
    return Feature("top10_holder_pct", pct, f"top 10 accounts hold {pct}% of supply")


def largest_holder_pct(largest_accounts: list[dict], supply: int) -> Feature:
    biggest = max((int(acc["amount"]) for acc in largest_accounts), default=0)
    pct = _pct(biggest, supply)
    return Feature("largest_holder_pct", pct, f"largest account holds {pct}% of supply")


def unknown(name: str, reason: str) -> Feature:
    return Feature(name, None, reason)
