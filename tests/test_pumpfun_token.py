"""End to end: score a simulated pump.fun launch with no network access."""

import asyncio

import pytest

from conftest import CREATOR, PUMP, pump_world
from rugindex.service import score_token


def run(config, rpc):
    result = asyncio.run(score_token(PUMP, rpc, config))
    return result, {c.feature: c for c in result.contributions}


def test_dev_dump_launch(config):
    result, by_name = run(config, pump_world(creator_dumps=True, wallet_age_days=0.5))

    assert result.context["venue"] == "pump.fun bonding curve"
    assert result.context["creator"] == CREATOR
    assert result.context["launch_time"].startswith("2025-12-06")

    assert by_name["sniper_supply_pct"].value == 20.0  # sniper bought 20% one slot after launch
    assert by_name["creator_holding_pct"].value == 0.0
    assert by_name["creator_sold_pct"].value == 100.0  # dev sold everything
    assert by_name["creator_wallet_age_days"].value == 0.5
    assert by_name["early_unique_buyers"].value == 32  # creator + sniper + 30 buyers, late buy excluded
    assert by_name["early_sell_buy_ratio"].value == pytest.approx(0.3)  # 3 SOL out / 10 SOL in
    # the bonding curve holds most of the supply but is a program, not a holder
    assert by_name["top10_holder_pct"].value == pytest.approx(21.0)
    assert by_name["largest_holder_pct"].value == 20.0

    assert result.confidence == 1.0
    # revoked authorities (always the case on pump.fun) pull the average down,
    # but the creator-dump floor keeps the score out of "low"
    assert result.raw_score < 35
    assert result.score == 60
    assert any("creator has already sold" in r.lower() for r in result.floors_applied)


def test_holding_dev_with_old_wallet_scores_lower_on_creator_features(config):
    hold, by_name = run(config, pump_world(creator_dumps=False, wallet_age_days=400))
    assert by_name["creator_sold_pct"].value == 0.0
    assert by_name["creator_holding_pct"].value == 10.0
    assert by_name["creator_wallet_age_days"].indicator == 0
    assert hold.floors_applied == []


def test_launch_history_failure_only_removes_launch_features(config):
    rpc = pump_world()
    rpc.fail.add("getSignaturesForAddress")
    result, by_name = run(config, rpc)
    for name in ("sniper_supply_pct", "early_sell_buy_ratio", "early_unique_buyers", "creator_sold_pct"):
        assert by_name[name].value is None, name
    assert by_name["creator_holding_pct"].value == 0.0
    assert 0 < result.confidence < 1


def test_budget_cap_makes_launch_unknown_not_zero(config):
    config.limits.max_signature_pages = 1
    rpc = pump_world()
    # pretend the curve has a huge history: a full first page means "there's more"
    curve_sigs = next(sigs for addr, sigs in rpc.signatures.items() if len(sigs) > 30)
    curve_sigs.extend({"signature": f"pad{i}", "slot": 1, "blockTime": 1, "err": None} for i in range(1000))
    _, by_name = run(config, rpc)
    assert by_name["early_unique_buyers"].value is None
    assert "page cap" in by_name["early_unique_buyers"].detail


def test_rpc_calls_are_counted(config):
    result, _ = run(config, pump_world())
    assert 5 < result.context["rpc_calls"] < 100
