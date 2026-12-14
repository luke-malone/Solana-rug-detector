"""Address maths, the pump.fun decoder and trade detection."""

import pytest

from chainsim import curve_account, make_tx, program_owned, token_balance, wallet
from rugindex.chain.pubkey import (
    SYSTEM_PROGRAM,
    TOKEN_2022_PROGRAM,
    associated_token_address,
    b58decode,
    b58encode,
    find_program_address,
    is_on_curve,
    pubkey_bytes,
)
from rugindex.chain.transactions import account_keys, pool_trades, token_changes
from rugindex.venues import pumpfun

# Checked against mainnet on 2026-12-14: this bonding curve and its token account exist on-chain.
REAL_PUMP_MINT = "C8D73R3SPjRawsg41hdfyryuEniM5vPUbh9opa19pump"
REAL_CURVE = "2v2CW7bwJEjGouCidsz3cp3TvhALBQbhLuddfckM4TLG"
REAL_CURVE_TOKEN_ACCOUNT = "HMk8DdxnStkHrQsVJasmgNEydCQFkR5VS5hWutWjnYCn"


def test_base58_round_trip():
    for address in (SYSTEM_PROGRAM, TOKEN_2022_PROGRAM, REAL_PUMP_MINT):
        assert b58encode(b58decode(address)) == address
    assert len(pubkey_bytes(SYSTEM_PROGRAM)) == 32


def test_invalid_base58_is_rejected():
    with pytest.raises(ValueError):
        b58decode("0OIl")


def test_wallets_are_on_curve_and_pdas_are_not():
    assert is_on_curve(SYSTEM_PROGRAM)
    assert not is_on_curve("5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1")  # Raydium AMM authority (a PDA)
    assert not is_on_curve(REAL_CURVE)


def test_pda_and_token_account_match_mainnet():
    assert pumpfun.bonding_curve_address(REAL_PUMP_MINT) == REAL_CURVE
    assert find_program_address([b"bonding-curve", pubkey_bytes(REAL_PUMP_MINT)], pumpfun.PUMP_PROGRAM)[1] == 255
    assert associated_token_address(REAL_CURVE, REAL_PUMP_MINT, TOKEN_2022_PROGRAM) == REAL_CURVE_TOKEN_ACCOUNT


def test_decode_bonding_curve():
    creator = wallet("dev")
    curve = pumpfun.decode_bonding_curve("x", curve_account(creator, real_token_reserves=pumpfun.INITIAL_REAL_TOKEN_RESERVES // 4))
    assert curve.creator == creator
    assert curve.launcher == creator
    assert curve.created_at_slot == 1000
    assert curve.quoted_in_sol
    assert not curve.complete
    assert curve.progress_pct == 75.0


def test_older_shorter_curve_still_decodes():
    curve = pumpfun.decode_bonding_curve("x", curve_account(wallet("dev"), truncate_to=81))
    assert curve.creator == wallet("dev")
    assert curve.created_at_slot is None


def test_graduated_curve_is_100_percent():
    assert pumpfun.decode_bonding_curve("x", curve_account(wallet("dev"), complete=True)).progress_pct == 100


@pytest.mark.parametrize(
    "account",
    [None, {"owner": SYSTEM_PROGRAM, "data": ["", "base64"]}, {"owner": pumpfun.PUMP_PROGRAM, "data": ["AAAA", "base64"]}],
)
def test_non_curves_are_rejected(account):
    with pytest.raises(pumpfun.NotABondingCurveError):
        pumpfun.decode_bonding_curve("x", account)


def test_account_keys_include_lookup_tables():
    tx = make_tx("s", 1, 1, ["a", "b"])
    tx["meta"]["loadedAddresses"] = {"writable": ["c"], "readonly": ["d"]}
    assert account_keys(tx) == ["a", "b", "c", "d"]


def test_token_changes_are_summed_per_owner():
    tx = make_tx("s", 1, 1, ["a"], tokens={"alice": (10, 25), "bob": (5, 5)}, mint="M")
    assert token_changes(tx, "M") == {"alice": 15}
    assert token_changes(tx, "other mint") == {}


def test_buy_and_sell_detection():
    pool, alice, bob = program_owned("pool"), wallet("alice"), wallet("bob")
    buy = make_tx("b", 5, 100, [alice, pool], lamports={pool: (0, 2_000)}, tokens={pool: (1000, 900), alice: (0, 100)}, mint="M")
    sell = make_tx("s", 6, 101, [bob, pool], lamports={pool: (2_000, 1_500)}, tokens={pool: (900, 950), bob: (80, 30)}, mint="M")
    [b] = pool_trades(buy, pool, "M")
    [s] = pool_trades(sell, pool, "M")
    assert (b.wallet, b.side, b.tokens, b.value) == (alice, "buy", 100, 2_000)
    assert (s.wallet, s.side, s.tokens, s.value) == (bob, "sell", 50, 500)


def test_trades_priced_in_another_token():
    """Some pump.fun coins are paired with a token (e.g. a tokenized stock) instead of SOL."""
    pool, alice = program_owned("pool"), wallet("alice")
    tx = make_tx("q", 5, 100, [alice, pool], tokens={pool: (1000, 900), alice: (0, 100)}, mint="M")
    tx["meta"]["preTokenBalances"].append(token_balance(9, "QUOTE", pool, 50))
    tx["meta"]["postTokenBalances"].append(token_balance(9, "QUOTE", pool, 80))
    [trade] = pool_trades(tx, pool, "M", quote_mint="QUOTE")
    assert (trade.side, trade.tokens, trade.value) == ("buy", 100, 30)


def test_sol_is_split_between_traders_in_one_transaction():
    pool, alice, bob = program_owned("pool"), wallet("alice"), wallet("bob")
    tx = make_tx(
        "x", 5, 100, [alice, bob, pool], lamports={pool: (0, 3_000)},
        tokens={pool: (1000, 700), alice: (0, 100), bob: (0, 200)}, mint="M",
    )
    trades = {t.wallet: t.value for t in pool_trades(tx, pool, "M")}
    assert trades == {alice: 1_000, bob: 2_000}


def test_failed_and_unrelated_transactions_give_no_trades():
    pool, alice = program_owned("pool"), wallet("alice")
    failed = make_tx("f", 5, 1, [alice, pool], tokens={pool: (10, 5), alice: (0, 5)}, mint="M", err={"x": 1})
    unrelated = make_tx("u", 5, 1, [alice], tokens={alice: (0, 5)}, mint="M")
    assert pool_trades(failed, pool, "M") == []
    assert pool_trades(unrelated, pool, "M") == []


def test_program_owned_accounts_are_not_traders():
    pool, router = program_owned("pool"), program_owned("router")
    tx = make_tx("r", 5, 1, [pool], lamports={pool: (0, 10)}, tokens={pool: (10, 5), router: (0, 5)}, mint="M")
    assert pool_trades(tx, pool, "M") == []
