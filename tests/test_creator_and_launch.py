"""Creator and launch-window features on hand-built data."""

from chainsim import make_tx, parsed_token_account, wallet
from rugindex.chain.transactions import Trade
from rugindex.features import creator, launch

DEV = wallet("dev")
DAY = 86_400


def holding(amount):
    return [{"pubkey": "ata", "account": parsed_token_account(DEV, "M", amount)}]


def test_creator_holding():
    assert creator.creator_holding_pct(holding(150), 1000).value == 15.0
    assert creator.creator_holding_pct([], 1000).value == 0.0


def test_creator_sold_fraction():
    txs = [
        make_tx("a", 1, 1, [DEV], tokens={DEV: (0, 100)}, mint="M"),
        make_tx("b", 2, 2, [DEV], tokens={DEV: (100, 40)}, mint="M"),
        make_tx("c", 3, 3, [DEV], tokens={DEV: (40, 140)}, mint="M"),
        make_tx("d", 4, 4, [DEV], tokens={DEV: (140, 0)}, mint="M"),
    ]
    assert creator.creator_sold_pct(txs[:2], DEV, "M").value == 60.0
    assert creator.creator_sold_pct(txs, DEV, "M").value == 100.0


def test_creator_who_never_held_is_unknown_not_zero():
    assert creator.creator_sold_pct([], DEV, "M").value is None


def test_sold_estimate_from_launch_buys():
    assert creator.creator_sold_pct_estimate(launch_bought=100, holding=25).value == 75.0
    assert creator.creator_sold_pct_estimate(launch_bought=100, holding=500).value == 0.0
    assert creator.creator_sold_pct_estimate(launch_bought=0, holding=0).value is None
    assert "estimated" in creator.creator_sold_pct_estimate(100, 0).detail


def test_wallet_age():
    launch_time = 100 * DAY
    assert creator.creator_wallet_age_days(launch_time - 2 * DAY, True, launch_time, 30).value == 2.0
    # only a lower bound, but already "old enough" -> usable
    assert creator.creator_wallet_age_days(launch_time - 90 * DAY, False, launch_time, 30).value == 90.0
    # only a lower bound and it looks young -> could be wrong, so unknown
    assert creator.creator_wallet_age_days(launch_time - 1 * DAY, False, launch_time, 30).value is None
    assert creator.creator_wallet_age_days(None, True, launch_time, 30).value is None


def trade(slot, seconds, who, side, tokens, sol):
    return Trade(f"{slot}{who}", slot, 1000 + seconds, who, side, tokens, int(sol * 1e9))


def window(trades, covers=True, last_slot=None):
    return launch.LaunchWindow(
        trades=trades, creation_slot=100, launch_time=1000, window_end=1000 + 900,
        covers_window=covers, last_seen_slot=last_slot or (trades[-1].slot if trades else 100),
    )


TRADES = [
    trade(100, 0, DEV, "buy", 100, 1.0),  # creator's own launch buy: not a "sniper"
    trade(101, 1, wallet("s1"), "buy", 150, 2.0),
    trade(105, 3, wallet("s2"), "buy", 50, 1.0),
    trade(106, 4, wallet("late"), "buy", 300, 1.0),  # just outside the sniper slots
    trade(200, 300, wallet("s1"), "sell", 150, 2.5),
    trade(900, 2000, wallet("after"), "buy", 10, 1.0),  # outside the 15 minute window
]


def test_sniper_share_excludes_creator_and_late_buys():
    feature = launch.sniper_supply_pct(window(TRADES), DEV, supply=1000, sniper_slots=5)
    assert feature.value == 20.0


def test_sniper_share_unknown_if_history_stops_too_early():
    partial = window(TRADES[:2], covers=False)
    assert launch.sniper_supply_pct(partial, DEV, 1000, 5).value is None


def test_sell_buy_ratio_uses_only_the_window():
    feature = launch.early_sell_buy_ratio(window(TRADES), 15)
    assert feature.value == 0.5  # 2.5 SOL out / 5 SOL in
    assert "2.50 SOL sold vs 5.00 SOL bought" in feature.detail


def test_unique_buyers():
    assert launch.early_unique_buyers(window(TRADES), 15, safe_count=100).value == 4
    # partial window and few buyers -> can't say
    assert launch.early_unique_buyers(window(TRADES, covers=False), 15, safe_count=100).value is None
    # partial window but already plenty of buyers -> fine
    assert launch.early_unique_buyers(window(TRADES, covers=False), 15, safe_count=3).value == 4


def test_no_buys_means_unknown_ratio():
    assert launch.early_sell_buy_ratio(window([]), 15).value is None
