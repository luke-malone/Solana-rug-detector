import json
from pathlib import Path

import pytest

from chainsim import (
    FakeRpc,
    curve_account,
    make_tx,
    parsed_token_account,
    program_owned,
    wallet,
)
from rugindex.chain.pubkey import TOKEN_2022_PROGRAM, associated_token_address
from rugindex.config import load_config
from rugindex.venues import pumpfun

FIXTURES = Path(__file__).parent / "fixtures"

USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
PYUSD = "2b1kV6DkPAnxd5ixfnxCpjxmKwqjjaYmCZfHsFu24GXo"
RISKY = program_owned("risky mint")  # made-up but valid 32-byte addresses
CLEAN = program_owned("clean mint")
PUMP = program_owned("pump mint")

LAUNCH_SLOT = 1000
LAUNCH_TIME = 1_765_000_000
SUPPLY = 10**15  # 1B tokens, 6 decimals (pump.fun standard)
SOL = 1_000_000_000


def load_fixture(name: str):
    """Return the 'result' of a recorded (or hand-made) RPC response."""
    return json.loads((FIXTURES / name).read_text())["result"]


def basic_world(holders_fail: bool = False) -> FakeRpc:
    """Real USDC/PYUSD mints plus two synthetic SPL tokens with simple holder lists."""
    rpc = FakeRpc()
    rpc.accounts.update(
        {
            USDC: load_fixture("usdc_mint.json")["value"],
            PYUSD: load_fixture("pyusd_mint.json")["value"],
            RISKY: load_fixture("synthetic_risky_mint.json")["value"],
            CLEAN: load_fixture("synthetic_clean_mint.json")["value"],
        }
    )
    largest = load_fixture("synthetic_largest_accounts.json")["value"]
    for i, entry in enumerate(largest):
        rpc.accounts[entry["address"]] = parsed_token_account(wallet(f"holder{i}"), "x", int(entry["amount"]))
    for mint in (USDC, PYUSD, RISKY, CLEAN):
        rpc.largest[mint] = largest
    if holders_fail:
        rpc.fail.add("getTokenLargestAccounts")
    return rpc


CREATOR = wallet("creator")
SNIPER = wallet("sniper")
BUYERS = [wallet(f"buyer{i}") for i in range(30)]


def pump_world(*, creator_dumps: bool = True, wallet_age_days: float = 0.5) -> FakeRpc:
    """A pump.fun token: creator buys 10% at launch, a sniper buys 20% one slot later,
    30 small buyers follow, then (optionally) the creator sells everything."""
    rpc = FakeRpc()
    rpc.accounts[PUMP] = {
        "owner": TOKEN_2022_PROGRAM,
        "data": {
            "program": "spl-token-2022",
            "parsed": {
                "type": "mint",
                "info": {"decimals": 6, "supply": str(SUPPLY), "mintAuthority": None, "freezeAuthority": None},
            },
        },
    }
    curve = pumpfun.bonding_curve_address(PUMP)
    rpc.accounts[curve] = curve_account(CREATOR, created_at_slot=LAUNCH_SLOT)
    rpc.block_times[LAUNCH_SLOT] = LAUNCH_TIME

    in_curve = SUPPLY
    curve_sol = 0
    balances: dict[str, int] = {}

    def trade(sig, slot, seconds, who, tokens, lamports):
        """tokens > 0 = buy, < 0 = sell."""
        nonlocal in_curve, curve_sol
        before = balances.get(who, 0)
        balances[who] = before + tokens
        tx = make_tx(
            sig, slot, LAUNCH_TIME + seconds, [who, curve],
            lamports={curve: (curve_sol, curve_sol + lamports)},
            tokens={curve: (in_curve, in_curve - tokens), who: (before, before + tokens)},
            mint=PUMP,
        )
        in_curve -= tokens
        curve_sol += lamports
        rpc.add_transaction(tx, curve, associated_token_address(who, PUMP, TOKEN_2022_PROGRAM))

    # creation + dev buy: the whole supply is minted to the curve in the same transaction
    create = make_tx(
        "create", LAUNCH_SLOT, LAUNCH_TIME, [CREATOR, curve],
        lamports={curve: (0, 2 * SOL)},
        tokens={curve: (0, SUPPLY - SUPPLY // 10), CREATOR: (0, SUPPLY // 10)},
        mint=PUMP,
    )
    rpc.add_transaction(create, curve, associated_token_address(CREATOR, PUMP, TOKEN_2022_PROGRAM))
    in_curve, curve_sol, balances[CREATOR] = SUPPLY - SUPPLY // 10, 2 * SOL, SUPPLY // 10

    trade("snipe", LAUNCH_SLOT + 1, 1, SNIPER, SUPPLY // 5, 5 * SOL)
    for i, buyer in enumerate(BUYERS):
        trade(f"buy{i}", LAUNCH_SLOT + 20 + i, 30 + i * 10, buyer, SUPPLY // 1000, SOL // 10)
    if creator_dumps:
        trade("dump", LAUNCH_SLOT + 100, 400, CREATOR, -(SUPPLY // 10), -3 * SOL)
    trade("late", LAUNCH_SLOT + 5000, 3600, BUYERS[0], SUPPLY // 1000, SOL // 10)  # outside the 15 min window

    # holders: the curve (program-owned, excluded), the sniper and the creator if still holding
    holder_list = [(curve, in_curve), (SNIPER, balances[SNIPER])]
    if balances[CREATOR]:
        holder_list.append((CREATOR, balances[CREATOR]))
    holder_list += [(b, balances[b]) for b in BUYERS[:10]]
    rpc.largest[PUMP] = []
    for i, (owner, amount) in enumerate(holder_list):
        account = program_owned(f"tokacct{i}")
        rpc.largest[PUMP].append({"address": account, "amount": str(amount)})
        rpc.accounts[account] = parsed_token_account(owner, PUMP, amount)
    if balances[CREATOR]:
        ata = associated_token_address(CREATOR, PUMP, TOKEN_2022_PROGRAM)
        rpc.token_accounts[(CREATOR, PUMP)] = [
            {"pubkey": ata, "account": parsed_token_account(CREATOR, PUMP, balances[CREATOR])}
        ]

    # the creator wallet's first ever transaction (funding), N days before launch
    funded = make_tx(
        "funding", 10, LAUNCH_TIME - int(wallet_age_days * 86400), [wallet("exchange"), CREATOR],
        lamports={CREATOR: (0, 3 * SOL)},
    )
    rpc.add_transaction(funded, CREATOR)
    rpc.signatures[CREATOR].insert(0, {"signature": "create", "slot": LAUNCH_SLOT, "blockTime": LAUNCH_TIME, "err": None})
    return rpc


@pytest.fixture
def config():
    return load_config()
