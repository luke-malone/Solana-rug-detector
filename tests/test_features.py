import pytest

from chainsim import parsed_token_account, program_owned, wallet
from conftest import load_fixture
from rugindex.chain.pubkey import INCINERATOR
from rugindex.features import holders
from rugindex.features.mint import (
    NotAMintError,
    freeze_authority_active,
    mint_authority_active,
    parse_mint,
    risky_extensions,
)


def mint_from(fixture):
    return parse_mint(load_fixture(fixture)["value"])


def test_usdc_has_both_authorities_and_no_extensions():
    usdc = mint_from("usdc_mint.json")  # recorded from mainnet
    assert mint_authority_active(usdc).value is True
    assert freeze_authority_active(usdc).value is True
    assert risky_extensions(usdc).value == []
    assert not usdc.is_token_2022


def test_pyusd_permanent_delegate_is_flagged_but_inactive_hook_and_zero_fee_are_not():
    pyusd = mint_from("pyusd_mint.json")  # recorded from mainnet, Token-2022
    assert pyusd.is_token_2022
    # PYUSD has a transferHook with no program set and a 0% transfer fee - neither is risky
    assert risky_extensions(pyusd).value == ["permanentDelegate"]


def test_risky_synthetic_token():
    risky = mint_from("synthetic_risky_mint.json")
    assert risky_extensions(risky).value == ["permanentDelegate", "transferFee>5%"]


def test_clean_token_has_nothing_flagged():
    clean = mint_from("synthetic_clean_mint.json")
    assert mint_authority_active(clean).value is False
    assert freeze_authority_active(clean).value is False
    assert risky_extensions(clean).value == []


def test_token_account_is_rejected():
    account = {"owner": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "data": {"parsed": {"type": "account", "info": {}}}}
    with pytest.raises(NotAMintError):
        parse_mint(account)


def test_non_token_account_is_rejected():
    with pytest.raises(NotAMintError):
        parse_mint({"owner": "11111111111111111111111111111111", "data": ["", "base64"]})


def test_holder_concentration_is_per_wallet():
    largest = [{"address": f"acct{i}", "amount": str(a)} for i, a in enumerate([300, 100, 50, 50, 40])]
    owners = {"acct0": wallet("big"), "acct1": wallet("a"), "acct2": wallet("b"), "acct3": wallet("b"), "acct4": wallet("c")}
    view = holders.holder_view(largest, owners, supply=1000, exclude=set())
    assert view.owner_amounts[wallet("b")] == 100  # two token accounts, one owner
    assert holders.top10_holder_pct(view).value == 54.0
    assert holders.largest_holder_pct(view).value == 30.0


def test_pools_programs_and_burns_are_not_holders():
    largest = [{"address": f"acct{i}", "amount": "250"} for i in range(4)]
    owners = {"acct0": program_owned("pool authority"), "acct1": "curve", "acct2": INCINERATOR, "acct3": wallet("w")}
    view = holders.holder_view(largest, owners, supply=1000, exclude={"curve"})
    assert view.excluded_amount == 750
    assert holders.top10_holder_pct(view).value == 25.0
    assert "75.0% sits in pools" in holders.top10_holder_pct(view).detail


def test_unknown_owners_are_skipped_not_guessed():
    view = holders.holder_view([{"address": "a", "amount": "500"}], {}, supply=1000, exclude=set())
    assert view.owner_amounts == {} and view.excluded_amount == 0


def test_resolve_owners_handles_missing_accounts():
    largest = [{"address": "a"}, {"address": "b"}]
    owners = holders.resolve_owners(largest, [parsed_token_account("me", "M", 1), None])
    assert owners == {"a": "me"}


def test_zero_supply_does_not_crash():
    view = holders.holder_view([], {}, supply=0, exclude=set())
    assert holders.top10_holder_pct(view).value == 0.0