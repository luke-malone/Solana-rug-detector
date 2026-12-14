"""Solana address helpers written in plain Python (no solders/solana-py needed).

- base58 encode/decode
- is_on_curve: normal wallets are points on the ed25519 curve; program-derived
  addresses (PDAs) are deliberately OFF the curve, so nobody has a private key for
  them. That gives a cheap way to spot accounts controlled by a program
  (bonding curves, pool authorities, lockers) instead of a person.
- find_program_address / associated_token_address: same algorithm as the Solana SDK.
"""

import hashlib

ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_INDEX = {c: i for i, c in enumerate(ALPHABET)}

SYSTEM_PROGRAM = "11111111111111111111111111111111"
TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
ASSOCIATED_TOKEN_PROGRAM = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
WRAPPED_SOL = "So11111111111111111111111111111111111111112"
INCINERATOR = "1nc1nerator11111111111111111111111111111111"  # common burn address


def b58decode(text: str) -> bytes:
    number = 0
    for char in text:
        if char not in _INDEX:
            raise ValueError(f"invalid base58 character {char!r}")
        number = number * 58 + _INDEX[char]
    body = number.to_bytes((number.bit_length() + 7) // 8, "big") if number else b""
    leading_zeros = len(text) - len(text.lstrip("1"))
    return b"\x00" * leading_zeros + body


def b58encode(data: bytes) -> str:
    number = int.from_bytes(data, "big")
    out = ""
    while number:
        number, rem = divmod(number, 58)
        out = ALPHABET[rem] + out
    leading_zeros = len(data) - len(data.lstrip(b"\x00"))
    return "1" * leading_zeros + out


def pubkey_bytes(address: str) -> bytes:
    raw = b58decode(address)
    if len(raw) != 32:
        raise ValueError(f"{address} is not a 32-byte public key")
    return raw


# ---- ed25519 point decompression (RFC 8032, section 5.1.3) ----
_P = 2**255 - 19
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)


def is_on_curve(address: str | bytes) -> bool:
    """True if the 32 bytes decode to a valid ed25519 point (i.e. could be a wallet)."""
    raw = pubkey_bytes(address) if isinstance(address, str) else address
    y = int.from_bytes(raw, "little") & ((1 << 255) - 1)
    if y >= _P:
        return False
    u = (y * y - 1) % _P
    v = (_D * y * y + 1) % _P
    # candidate square root of u/v
    x = (u * pow(v, 3, _P) * pow(u * pow(v, 7, _P), (_P - 5) // 8, _P)) % _P
    check = (v * x * x) % _P
    return check == u or check == (-u) % _P


def find_program_address(seeds: list[bytes], program_id: str) -> tuple[str, int]:
    """Return (address, bump) of the PDA for these seeds, exactly like the Solana SDK."""
    program = pubkey_bytes(program_id)
    for bump in range(255, -1, -1):
        digest = hashlib.sha256(b"".join(seeds) + bytes([bump]) + program + b"ProgramDerivedAddress").digest()
        if not is_on_curve(digest):
            return b58encode(digest), bump
    raise ValueError("could not find a viable program address")


def associated_token_address(owner: str, mint: str, token_program: str = TOKEN_PROGRAM) -> str:
    address, _ = find_program_address(
        [pubkey_bytes(owner), pubkey_bytes(token_program), pubkey_bytes(mint)], ASSOCIATED_TOKEN_PROGRAM
    )
    return address
