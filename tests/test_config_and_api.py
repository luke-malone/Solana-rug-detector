from fastapi.testclient import TestClient

from chainsim import wallet
from conftest import PUMP, RISKY, USDC, basic_world, pump_world
from rugindex.api import create_app
from rugindex.service import is_valid_address


# ---------- config checks (would have caught the missing freeze floor in design v0.1) ----------

def test_every_floor_points_at_a_real_feature(config):
    for floor in config.floors:
        assert floor.feature in config.features


def test_permission_flags_all_have_floors(config):
    floored = {floor.feature for floor in config.floors}
    permissions = {name for name, spec in config.features.items() if spec.category == "permissions"}
    assert permissions and permissions <= floored


def test_weights_add_up_to_100(config):
    assert config.total_weight == 100


def test_numeric_features_have_safe_and_risky_ends(config):
    booleans = {"mint_authority_active", "freeze_authority_active", "risky_extensions"}
    for name, spec in config.features.items():
        assert spec.weight > 0
        if name not in booleans:
            assert spec.safe is not None and spec.risky is not None and spec.safe != spec.risky
    assert 0 < config.medium_band < config.high_band <= 100


def test_allowlist_entries_are_valid_addresses(config):
    assert all(is_valid_address(mint) for mint in config.allowlist)


def test_limits_loaded(config):
    assert config.limits.launch_window_minutes == 15
    assert config.limits.max_rps <= 10  # Helius free tier limit


# ---------- API ----------

def client(config, rpc=None):
    return TestClient(create_app(rpc=rpc or basic_world(), config=config))


def test_health(config):
    data = client(config).get("/health").json()
    assert data["status"] == "ok"
    assert data["config"] == config.version


def test_score_endpoint(config):
    data = client(config).get(f"/score/{RISKY}").json()
    assert data["band"] == "high"
    assert {c["feature"] for c in data["contributions"]} == set(config.features)
    assert "context" in data


def test_scores_are_cached(config):
    rpc = pump_world()
    api = client(config, rpc)
    first = api.get(f"/score/{PUMP}").json()
    calls = sum(rpc.stats.values())
    second = api.get(f"/score/{PUMP}").json()
    assert first["cached"] is False and second["cached"] is True
    assert sum(rpc.stats.values()) == calls  # no new RPC calls
    assert api.get(f"/score/{PUMP}?fresh=true").json()["cached"] is False


def test_allowlisted_token(config):
    assert client(config).get(f"/score/{USDC}").json()["allowlisted_as"] == "USDC"


def test_invalid_address(config):
    assert client(config).get("/score/not-a-real-address!").status_code == 400


def test_unknown_address(config):
    assert client(config).get("/score/" + wallet("nothing here")).status_code == 404


def test_base58_that_is_not_32_bytes_is_rejected(config):
    assert client(config).get("/score/" + "1" * 40).status_code == 400
