import asyncio

import pytest

from conftest import CLEAN, PYUSD, RISKY, USDC, FakeRpc
from rugindex.models import Feature
from rugindex.scoring import indicator, score_features
from rugindex.service import score_token


def score(mint, config, rpc=None):
    return asyncio.run(score_token(mint, rpc or FakeRpc(), config))


def test_percentage_indicator_is_linear_between_low_and_high(config):
    spec = config.features["top10_holder_pct"]  # low 20, high 80
    assert indicator(spec, 10) == 0
    assert indicator(spec, 50) == 50
    assert indicator(spec, 95) == 100


def test_risky_token_hits_the_extension_floor(config):
    result = score(RISKY, config)
    # weighted average is ~78.9, but the risky-extension floor lifts it to 80
    assert result.raw_score == pytest.approx(78.89, abs=0.01)
    assert result.score == 80
    assert result.band == "high"
    assert len(result.floors_applied) == 3
    assert result.confidence == 1.0


def test_clean_token_is_only_scored_on_concentration(config):
    result = score(CLEAN, config)
    assert result.score == pytest.approx(32.22, abs=0.01)
    assert result.band == "low"
    assert result.floors_applied == []


def test_missing_features_are_left_out_not_counted_as_zero(config):
    result = score(CLEAN, config, FakeRpc(holders_fail=True))
    assert set(result.missing) == {"top10_holder_pct", "largest_holder_pct"}
    assert result.score == 0  # only the capability features (all safe) were known
    assert result.confidence == pytest.approx(35 / 75, abs=0.001)


def test_freeze_authority_alone_cannot_be_averaged_away(config):
    features = [
        Feature("mint_authority_active", False),
        Feature("freeze_authority_active", True),
        Feature("risky_extensions", []),
        Feature("top10_holder_pct", 10.0),
        Feature("largest_holder_pct", 5.0),
    ]
    result = score_features("x", features, config)
    assert result.raw_score < 20  # on its own the weighted average looks safe...
    assert result.score == 70  # ...but the freeze floor keeps it high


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
