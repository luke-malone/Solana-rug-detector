from fastapi.testclient import TestClient

from conftest import RISKY, USDC, FakeRpc
from rugindex.api import create_app
from rugindex.service import is_valid_address


# ---------- config checks (would have caught the missing freeze floor in design v0.1) ----------

def test_every_floor_points_at_a_real_feature(config):
    for floor in config.floors:
        assert floor.feature in config.features


def test_capability_flags_all_have_floors(config):
    floored = {floor.feature for floor in config.floors}
    capabilities = {name for name, spec in config.features.items() if spec.category == "capabilities"}
    assert capabilities <= floored


def test_weights_and_ranges_are_sensible(config):
    for spec in config.features.values():
        assert spec.weight > 0
        if spec.low is not None:
            assert spec.low < spec.high
    assert 0 < config.medium_band < config.high_band <= 100


def test_allowlist_entries_are_valid_addresses(config):
    assert all(is_valid_address(mint) for mint in config.allowlist)


# ---------- API ----------

def client(config, rpc=None):
    return TestClient(create_app(rpc=rpc or FakeRpc(), config=config))


def test_health(config):
    assert client(config).get("/health").json() == {"status": "ok"}


def test_score_endpoint(config):
    data = client(config).get(f"/score/{RISKY}").json()
    assert data["band"] == "high"
    assert {c["feature"] for c in data["contributions"]} == set(config.features)


def test_allowlisted_token(config):
    assert client(config).get(f"/score/{USDC}").json()["allowlisted_as"] == "USDC"


def test_invalid_address(config):
    assert client(config).get("/score/not-a-real-address!").status_code == 400


def test_unknown_address(config):
    assert client(config).get("/score/" + "1" * 40).status_code == 404
