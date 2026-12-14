import asyncio

import pytest

from conftest import CLEAN, PYUSD, RISKY, USDC, basic_world
from rugindex.models import Feature
from rugindex.scoring import indicator, score_features
from rugindex.service import score_token


def score(mint, config, rpc=None):
    return asyncio.run(score_token(mint, rpc or basic_world(), config))


def test_indicator_is_linear_between_safe_and_risky(config):
    spec = config.features["top10_holder_pct"]  # safe 20, risky 60
    assert indicator(spec, 10) == 0
    assert indicator(spec, 40) == 50
    assert indicator(spec, 95) == 100


def test_indicator_works_for_lower_is_riskier_features(config):
    spec = config.features["creator_wallet_age_days"]  # safe 30 days, risky 1 day
    assert indicator(spec, 365) == 0
    assert indicator(spec, 0.2) == 100
    assert 0 < indicator(spec, 10) < 100


def test_booleans_and_lists(config):
    spec = config.features["risky_extensions"]
    assert indicator(spec, []) == 0
    assert indicator(spec, ["permanentDelegate"]) == 100
    assert indicator(spec, None) is None


def test_risky_token_hits_the_extension_floor(config):
    result = score(RISKY, config)
    assert result.score >= 80
    assert result.band == "high"
    assert len(result.floors_applied) == 3


def test_extension_floor_lifts_an_otherwise_safe_score(config):
    features = [Feature("risky_extensions", ["permanentDelegate"]), Feature("top10_holder_pct", 5.0)]
    result = score_features("x", features, config)
    assert result.raw_score < 80
    assert result.score == 80


def test_threshold_floor_for_creator_dump(config):
    def sold(pct):
        safe_permissions = [
            Feature("mint_authority_active", False),
            Feature("freeze_authority_active", False),
            Feature("risky_extensions", []),
        ]
        return score_features("x", safe_permissions + [Feature("creator_sold_pct", pct)], config)

    assert sold(95.0).score == 60 and sold(95.0).floors_applied
    assert sold(50.0).floors_applied == []


def test_clean_spl_token_is_scored_on_what_is_known(config):
    result = score(CLEAN, config)
    assert result.floors_applied == []
    assert result.context["venue"] == "not a pump.fun token"
    # no creator / launch data for a non-pump token without history -> left out, not zero
    assert {"creator_holding_pct", "sniper_supply_pct", "early_unique_buyers"} <= set(result.missing)
    assert 0 < result.confidence < 1


def test_missing_features_are_left_out_not_counted_as_zero(config):
    full = score(CLEAN, config)
    no_holders = score(CLEAN, config, basic_world(holders_fail=True))
    assert {"top10_holder_pct", "largest_holder_pct"} <= set(no_holders.missing)
    assert no_holders.confidence < full.confidence
    assert no_holders.score == 0  # only the permission features (all safe) were known


def test_freeze_authority_alone_cannot_be_averaged_away(config):
    features = [
        Feature("mint_authority_active", False),
        Feature("freeze_authority_active", True),
        Feature("risky_extensions", []),
        Feature("top10_holder_pct", 10.0),
        Feature("largest_holder_pct", 2.0),
    ]
    result = score_features("x", features, config)
    assert result.raw_score < 30  # on its own the weighted average looks safe...
    assert result.score == 70  # ...but the freeze floor keeps it high


def test_activating_freeze_never_lowers_the_score(config):
    base = [Feature("mint_authority_active", False), Feature("top10_holder_pct", 70.0)]
    off = score_features("x", base + [Feature("freeze_authority_active", False)], config)
    on = score_features("x", base + [Feature("freeze_authority_active", True)], config)
    assert on.score >= off.score


def test_stablecoins_are_allowlisted(config):
    for mint, name in [(USDC, "USDC"), (PYUSD, "PYUSD")]:
        result = score(mint, config)
        assert result.band == "allowlisted"
        assert result.allowlisted_as == name
        assert result.raw_score > 0  # the raw evidence is still shown


def test_no_features_gives_unknown(config):
    result = score_features("x", [], config)
    assert result.band == "unknown"
    assert result.confidence == 0


def test_result_carries_config_version(config):
    assert score_features("x", [Feature("mint_authority_active", False)], config).config_version == config.version


@pytest.mark.parametrize("value", [0.0, 50.0, 100.0])
def test_score_stays_in_range(config, value):
    features = [Feature(name, value) for name, spec in config.features.items() if spec.safe is not None]
    result = score_features("x", features, config)
    assert 0 <= result.score <= 100
