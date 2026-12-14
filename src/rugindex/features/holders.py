"""Holder concentration, measured per OWNER (wallet) rather than per token account.

Data: getTokenLargestAccounts (the 20 biggest token accounts) + getMultipleAccounts
to find who owns each one.

Accounts owned by programs are left out: the pump.fun bonding curve, AMM pool vaults,
lockers and the burn address hold tokens that no person can simply sell. We spot them
because their owner is a PDA (an address off the ed25519 curve) - in v0.1 these were
counted as "holders", which made every token with a pool look concentrated.

Limitation: only the 20 largest token accounts are visible, and a multisig vault
(also a PDA) is treated as program-controlled.
"""

from dataclasses import dataclass

from rugindex.chain.pubkey import INCINERATOR, is_on_curve
from rugindex.models import Feature


@dataclass
class HolderView:
    owner_amounts: dict[str, int]  # wallet -> raw amount, real people only
    excluded_amount: int  # held by programs / pools / burn address
    supply: int


def resolve_owners(largest_accounts: list[dict], parsed_accounts: list[dict | None]) -> dict[str, str]:
    """token account address -> owner, from a jsonParsed getMultipleAccounts result."""
    owners = {}
    for entry, account in zip(largest_accounts, parsed_accounts):
        try:
            owners[entry["address"]] = account["data"]["parsed"]["info"]["owner"]
        except (TypeError, KeyError):
            continue
    return owners


def holder_view(largest_accounts: list[dict], owners: dict[str, str], supply: int, exclude: set[str]) -> HolderView:
    amounts: dict[str, int] = {}
    excluded = 0
    for entry in largest_accounts:
        amount = int(entry["amount"])
        owner = owners.get(entry["address"])
        if owner is None:
            continue  # owner unknown: leave it out rather than guess
        if owner in exclude or owner == INCINERATOR or not is_on_curve(owner):
            excluded += amount
        else:
            amounts[owner] = amounts.get(owner, 0) + amount
    return HolderView(amounts, excluded, supply)


def _pct(part: int, total: int) -> float:
    return round(100 * part / total, 2) if total else 0.0


def top10_holder_pct(view: HolderView) -> Feature:
    top = sorted(view.owner_amounts.values(), reverse=True)[:10]
    pct = _pct(sum(top), view.supply)
    excluded = _pct(view.excluded_amount, view.supply)
    return Feature(
        "top10_holder_pct", pct, f"top 10 wallets hold {pct}% (another {excluded}% sits in pools/programs, not counted)"
    )


def largest_holder_pct(view: HolderView) -> Feature:
    biggest = max(view.owner_amounts.values(), default=0)
    pct = _pct(biggest, view.supply)
    return Feature("largest_holder_pct", pct, f"largest wallet holds {pct}% of supply")


def unknown(name: str, reason: str) -> Feature:
    return Feature(name, None, reason)
