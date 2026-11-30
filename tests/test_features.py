import pytest

from conftest import load_fixture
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


def test_holder_concentration():
    largest = load_fixture("synthetic_largest_accounts.json")["value"]
    supply = 1_000_000_000_000  # 1,000,000 tokens with 6 decimals
    assert holders.top10_holder_pct(largest, supply).value == 60.0  # only the top 10 count
    assert holders.largest_holder_pct(largest, supply).value == 30.0


def test_zero_supply_does_not_crash():
    assert holders.top10_holder_pct([], 0).value == 0.0
