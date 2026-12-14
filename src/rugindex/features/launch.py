"""What happened in the first minutes after launch (pump.fun tokens).

Built from the earliest transactions on the bonding curve, turned into a trade list
by chain/transactions.pool_trades. Research on Solana rugs (Heydaridoost et al. 2026,
Chen et al. 2026) found early trading behaviour and bundled launches among the
strongest signals, and they're free to compute from standard RPC.

- sniper_supply_pct: share of supply bought by wallets OTHER than the creator within
  the first few slots (same-slot "bundled" buys are usually the creator's own wallets)
- early_sell_buy_ratio: value taken out by sells / value put in by buys in the window
  (in SOL, or in the quote token for coins paired with something else)
- early_unique_buyers: how many different wallets bought in the window
"""

from dataclasses import dataclass

from rugindex.chain.transactions import Trade
from rugindex.models import Feature

LAMPORTS_PER_SOL = 1_000_000_000


@dataclass
class LaunchWindow:
    trades: list[Trade]  # oldest first
    creation_slot: int
    launch_time: int
    window_end: int  # launch_time + window
    covers_window: bool  # False if we only have the first N transactions of the window
    last_seen_slot: int  # slot of the newest transaction we loaded
    note: str = ""
    quote_symbol: str = "SOL"  # what the curve is priced in
    quote_decimals: int = 9

    def in_window(self) -> list[Trade]:
        return [t for t in self.trades if t.block_time is not None and t.block_time <= self.window_end]


def sniper_supply_pct(window: LaunchWindow, creator: str | None, supply: int, sniper_slots: int) -> Feature:
    last_slot = window.creation_slot + sniper_slots
    bought = sum(
        t.tokens for t in window.trades if t.side == "buy" and t.slot <= last_slot and t.wallet != creator
    )
    if not window.covers_window and window.last_seen_slot <= last_slot:
        # we never saw past the sniper slots, so there may be more early buys we missed
        return Feature("sniper_supply_pct", None, "not enough launch history to check early buyers")
    pct = round(100 * bought / supply, 2) if supply else 0.0
    return Feature(
        "sniper_supply_pct", pct, f"other wallets bought {pct}% of supply in the first {sniper_slots + 1} slots"
    )


def early_sell_buy_ratio(window: LaunchWindow, minutes: int) -> Feature:
    trades = window.in_window()
    bought = sum(t.value for t in trades if t.side == "buy")
    sold = sum(t.value for t in trades if t.side == "sell")
    if bought == 0:
        return Feature("early_sell_buy_ratio", None, "no buys found in the launch window")
    ratio = round(sold / bought, 3)
    unit, symbol = 10**window.quote_decimals, window.quote_symbol
    scope = f"first {minutes} min" if window.covers_window else f"first {len(trades)} trades"
    return Feature(
        "early_sell_buy_ratio",
        ratio,
        f"{scope}: {sold / unit:,.2f} {symbol} sold vs {bought / unit:,.2f} {symbol} bought",
    )


def early_unique_buyers(window: LaunchWindow, minutes: int, safe_count: float) -> Feature:
    buyers = {t.wallet for t in window.in_window() if t.side == "buy"}
    count = len(buyers)
    if window.covers_window:
        return Feature("early_unique_buyers", count, f"{count} different wallets bought in the first {minutes} min")
    if count >= safe_count:
        return Feature("early_unique_buyers", count, f"at least {count} different wallets bought early")
    return Feature("early_unique_buyers", None, "launch window only partly loaded; buyer count unknown")


def not_applicable(reason: str) -> list[Feature]:
    return [
        Feature("sniper_supply_pct", None, reason),
        Feature("early_sell_buy_ratio", None, reason),
        Feature("early_unique_buyers", None, reason),
    ]
