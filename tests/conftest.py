import json
from pathlib import Path

import pytest

from rugindex.config import load_config
from rugindex.providers.rpc import RpcError

FIXTURES = Path(__file__).parent / "fixtures"

USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
PYUSD = "2b1kV6DkPAnxd5ixfnxCpjxmKwqjjaYmCZfHsFu24GXo"
RISKY = "Risky1111111111111111111111111111111111111"
CLEAN = "C1ean111111111111111111111111111111111111"


def load_fixture(name: str):
    """Return the 'result' of a recorded (or hand-made) RPC response."""
    return json.loads((FIXTURES / name).read_text())["result"]


class FakeRpc:
    """Stands in for SolanaRpc, answering from fixture files instead of the network."""

    def __init__(self, holders_fail: bool = False):
        self.holders_fail = holders_fail
        self.accounts = {
            USDC: load_fixture("usdc_mint.json")["value"],
            PYUSD: load_fixture("pyusd_mint.json")["value"],
            RISKY: load_fixture("synthetic_risky_mint.json")["value"],
            CLEAN: load_fixture("synthetic_clean_mint.json")["value"],
        }

    async def get_account_info(self, address):
        return self.accounts.get(address)

    async def get_token_largest_accounts(self, mint):
        if self.holders_fail:
            raise RpcError("getTokenLargestAccounts: rate limited by the RPC provider")
        return load_fixture("synthetic_largest_accounts.json")["value"]


@pytest.fixture
def config():
    return load_config()


@pytest.fixture
def fake_rpc():
    return FakeRpc()
