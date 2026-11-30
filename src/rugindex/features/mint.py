"""Capability features read straight from the token's mint account (one getAccountInfo call)."""

from dataclasses import dataclass, field

from rugindex.models import Feature

SPL_TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
TOKEN_PROGRAMS = {SPL_TOKEN_PROGRAM, TOKEN_2022_PROGRAM}

MAX_SAFE_TRANSFER_FEE_BPS = 500  # a transfer fee above 5% is treated as risky


class NotAMintError(ValueError):
    """The address exists but isn't an SPL / Token-2022 mint."""


@dataclass
class MintInfo:
    program: str
    decimals: int
    supply: int
    mint_authority: str | None
    freeze_authority: str | None
    extensions: dict[str, dict] = field(default_factory=dict)  # Token-2022 only

    @property
    def is_token_2022(self) -> bool:
        return self.program == TOKEN_2022_PROGRAM


def parse_mint(account: dict) -> MintInfo:
    """Turn a jsonParsed getAccountInfo value into a MintInfo."""
    data = account.get("data")
    if account.get("owner") not in TOKEN_PROGRAMS or not isinstance(data, dict):
        raise NotAMintError("Account is not owned by a token program")
    parsed = data.get("parsed", {})
    if parsed.get("type") != "mint":
        raise NotAMintError(f"Account is a token '{parsed.get('type')}', not a mint")

    info = parsed["info"]
    extensions = {ext["extension"]: ext.get("state") or {} for ext in info.get("extensions", [])}
    return MintInfo(
        program=account["owner"],
        decimals=info["decimals"],
        supply=int(info["supply"]),
        mint_authority=info.get("mintAuthority"),
        freeze_authority=info.get("freezeAuthority"),
        extensions=extensions,
    )


def mint_authority_active(mint: MintInfo) -> Feature:
    return Feature(
        "mint_authority_active",
        mint.mint_authority is not None,
        f"mint authority: {mint.mint_authority or 'revoked'}",
    )


def freeze_authority_active(mint: MintInfo) -> Feature:
    return Feature(
        "freeze_authority_active",
        mint.freeze_authority is not None,
        f"freeze authority: {mint.freeze_authority or 'revoked'}",
    )


def _transfer_fee_bps(state: dict) -> int:
    fees = [state.get(key, {}).get("transferFeeBasisPoints", 0) for key in ("olderTransferFee", "newerTransferFee")]
    return max(fees)


def risky_extensions(mint: MintInfo) -> Feature:
    """Token-2022 extensions that give the creator power over holders' tokens.

    Value is the list of risky extensions found (empty list = none).
    """
    ext = mint.extensions
    risky = []

    if "permanentDelegate" in ext and ext["permanentDelegate"].get("delegate"):
        risky.append("permanentDelegate")  # can transfer or burn tokens out of ANY wallet
    if "nonTransferable" in ext:
        risky.append("nonTransferable")  # can't be sold at all
    if ext.get("defaultAccountState", {}).get("accountState") == "frozen":
        risky.append("defaultAccountState:frozen")  # buyers' accounts start frozen
    if "transferHook" in ext and ext["transferHook"].get("programId"):
        risky.append("transferHook")  # custom program runs on every transfer, could block sells
    if "transferFeeConfig" in ext and _transfer_fee_bps(ext["transferFeeConfig"]) > MAX_SAFE_TRANSFER_FEE_BPS:
        risky.append("transferFee>5%")
    if "pausableConfig" in ext:
        risky.append("pausable")  # all transfers can be paused

    detail = ", ".join(risky) if risky else ("none" if mint.is_token_2022 else "standard SPL token, no extensions")
    return Feature("risky_extensions", risky, detail)
