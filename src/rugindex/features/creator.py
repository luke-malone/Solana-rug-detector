"""Features about the wallet that launched the token.

- creator_holding_pct: share of supply the creator holds right now
- creator_sold_pct: of all the tokens the creator ever received, how much they've sent
  away or sold (the classic "dev dumped" signal)
- creator_wallet_age_days: how long the wallet existed before the launch. Fresh,
  single-use wallets are common for rugs (weak evidence on its own)
"""

from rugindex.chain.transactions import token_changes
from rugindex.models import Feature

DAY = 86_400


def creator_holding_pct(token_accounts: list[dict], supply: int) -> Feature:
    """From getTokenAccountsByOwner(creator, mint) with jsonParsed encoding."""
    held = creator_holding_amount(token_accounts)
    pct = round(100 * held / supply, 2) if supply else 0.0
    return Feature("creator_holding_pct", pct, f"creator wallet holds {pct}% of supply")


def creator_sold_pct(transactions: list[dict], creator: str, mint: str) -> Feature:
    """Sum the creator's token changes over the full history of their token accounts."""
    received = sent = 0
    for tx in transactions:
        delta = token_changes(tx, mint).get(creator, 0)
        if delta > 0:
            received += delta
        else:
            sent -= delta
    if received == 0:
        return Feature("creator_sold_pct", None, "creator never held this token")
    pct = round(min(100.0, 100 * sent / received), 2)
    return Feature("creator_sold_pct", pct, f"creator has sold or sent {pct}% of the tokens they got")


def creator_sold_pct_estimate(launch_bought: int, holding: int) -> Feature:
    """Fallback when the full history is too long: compare launch-window buys with today's balance.

    Underestimates "received" if the creator also bought later or was sent tokens,
    so it is labelled as an estimate.
    """
    if launch_bought == 0:
        return Feature("creator_sold_pct", None, "creator history too long to check, and no launch buys seen")
    gone = max(0, launch_bought - holding)
    pct = round(min(100.0, 100 * gone / launch_bought), 2)
    return Feature(
        "creator_sold_pct", pct, f"estimated: creator bought at launch and {pct}% of that is no longer in their wallet"
    )


def creator_holding_amount(token_accounts: list[dict]) -> int:
    return sum(int(acc["account"]["data"]["parsed"]["info"]["tokenAmount"]["amount"]) for acc in token_accounts)


def creator_wallet_age_days(
    first_seen: int | None, reached_start: bool, launch_time: int | None, safe_days: float
) -> Feature:
    name = "creator_wallet_age_days"
    if first_seen is None or launch_time is None:
        return Feature(name, None, "couldn't date the creator wallet")
    age = max(0.0, round((launch_time - first_seen) / DAY, 2))
    if not reached_start:
        # We only know the wallet is AT LEAST this old. That's enough if it's already "old".
        if age >= safe_days:
            return Feature(name, age, f"wallet active for at least {age} days before launch")
        return Feature(name, None, "very busy wallet; couldn't find its first transaction")
    return Feature(name, age, f"wallet first used {age} days before launch")
