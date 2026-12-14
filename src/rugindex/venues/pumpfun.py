"""pump.fun bonding curve: find it, decode it.

Every pump.fun token has a bonding-curve account at a PDA derived from its mint, so
no pool search is needed. Layout taken from pump.fun's published IDL
(github.com/pump-fun/pump-public-docs, idl/pump.json). The account has grown over
time (it is 206 bytes in late 2026), so fields are read in order and anything past
the end of an older, shorter account is left as None.
"""

import base64
import struct
from dataclasses import dataclass

from rugindex.chain.pubkey import SYSTEM_PROGRAM, WRAPPED_SOL, b58encode, find_program_address, pubkey_bytes

PUMP_PROGRAM = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
PUMP_AMM_PROGRAM = "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA"
BONDING_CURVE_DISCRIMINATOR = bytes([23, 183, 248, 55, 96, 216, 172, 96])

# Tokens the curve starts with that can be bought before graduation (Global.initial_real_token_reserves).
# Standard value for pump.fun coins (793.1M tokens with 6 decimals). Used only for the progress %.
INITIAL_REAL_TOKEN_RESERVES = 793_100_000_000_000

# (field name, struct format or "pubkey"/"bool") in on-chain order, after the 8-byte discriminator
_LAYOUT = [
    ("virtual_token_reserves", "<Q"),
    ("virtual_quote_reserves", "<Q"),
    ("real_token_reserves", "<Q"),
    ("real_quote_reserves", "<Q"),
    ("token_total_supply", "<Q"),
    ("complete", "bool"),
    ("creator", "pubkey"),
    ("is_mayhem_mode", "bool"),
    ("is_cashback_coin", "bool"),
    ("quote_mint", "pubkey"),
    ("creator_fee_bps", "<Q"),
    ("can_edit_creator_fee", "bool"),
    ("is_holder_reward", "bool"),
    ("creator_fee", "<Q"),
    ("protocol_fees", "<Q"),
    ("depth", "<B"),
    ("initial_virtual_quote_reserves", "<Q"),
    ("post_complete_base_out", "<Q"),
    ("post_complete_quote_in", "<Q"),
    ("created_at_slot", "<Q"),
    ("tax_exempt_creator", "pubkey"),
]


class NotABondingCurveError(ValueError):
    pass


@dataclass
class BondingCurve:
    address: str
    virtual_token_reserves: int
    virtual_quote_reserves: int
    real_token_reserves: int
    real_quote_reserves: int
    token_total_supply: int
    complete: bool  # True once the coin has graduated to PumpSwap
    creator: str
    is_holder_reward: bool | None = None
    quote_mint: str | None = None
    created_at_slot: int | None = None
    tax_exempt_creator: str | None = None

    @property
    def launcher(self) -> str:
        """The wallet that launched the coin.

        On "holder reward" coins `creator` is a rewards PDA, and the real launcher is
        stored in `tax_exempt_creator` instead.
        """
        if self.tax_exempt_creator and self.tax_exempt_creator != SYSTEM_PROGRAM:
            return self.tax_exempt_creator
        return self.creator

    @property
    def quoted_in_sol(self) -> bool:
        return self.quote_mint in (None, SYSTEM_PROGRAM, WRAPPED_SOL)

    @property
    def progress_pct(self) -> float:
        """How far along the curve is towards graduation (100 = graduated)."""
        if self.complete:
            return 100.0
        sold = INITIAL_REAL_TOKEN_RESERVES - self.real_token_reserves
        return round(max(0.0, min(100.0, 100 * sold / INITIAL_REAL_TOKEN_RESERVES)), 2)


def bonding_curve_address(mint: str) -> str:
    address, _ = find_program_address([b"bonding-curve", pubkey_bytes(mint)], PUMP_PROGRAM)
    return address


def decode_bonding_curve(address: str, account: dict | None) -> BondingCurve:
    """Decode a base64 getAccountInfo result for the bonding-curve PDA."""
    if account is None:
        raise NotABondingCurveError("no bonding curve account (not a pump.fun token)")
    if account.get("owner") != PUMP_PROGRAM:
        raise NotABondingCurveError(f"account is owned by {account.get('owner')}, not pump.fun")
    data = base64.b64decode(account["data"][0])
    if data[:8] != BONDING_CURVE_DISCRIMINATOR:
        raise NotABondingCurveError("account is not a pump.fun BondingCurve")

    fields, offset = {}, 8
    for name, kind in _LAYOUT:
        size = 32 if kind == "pubkey" else 1 if kind == "bool" else struct.calcsize(kind)
        if offset + size > len(data):
            break  # older, shorter account: later fields don't exist yet
        chunk = data[offset : offset + size]
        if kind == "pubkey":
            fields[name] = b58encode(chunk)
        elif kind == "bool":
            fields[name] = chunk != b"\x00"
        else:
            fields[name] = struct.unpack(kind, chunk)[0]
        offset += size

    if "creator" not in fields:
        raise NotABondingCurveError("bonding curve account is too short to decode")
    if fields.get("created_at_slot") == 0:
        fields["created_at_slot"] = None  # 0 means "not recorded" on older coins
    known = {k: v for k, v in fields.items() if k in BondingCurve.__dataclass_fields__}
    return BondingCurve(address=address, **known)
