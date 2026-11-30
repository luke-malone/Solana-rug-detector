"""Fetches what's needed from RPC, computes the features and scores them."""

import re

from rugindex.config import Config
from rugindex.features import holders, mint as mint_features
from rugindex.models import ScoreResult
from rugindex.providers.rpc import RpcError, SolanaRpc
from rugindex.scoring import score_features

# Solana addresses are base58, 32-44 characters (no 0, O, I or l)
ADDRESS_PATTERN = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


class TokenNotFoundError(LookupError):
    pass


def is_valid_address(address: str) -> bool:
    return bool(ADDRESS_PATTERN.match(address))


async def score_token(mint: str, rpc: SolanaRpc, config: Config) -> ScoreResult:
    account = await rpc.get_account_info(mint)
    if account is None:
        raise TokenNotFoundError(mint)
    info = mint_features.parse_mint(account)  # raises NotAMintError

    features = [
        mint_features.mint_authority_active(info),
        mint_features.freeze_authority_active(info),
        mint_features.risky_extensions(info),
    ]

    # Holder data is optional: if the RPC refuses (some free tiers throttle this call)
    # the features become "unknown" and the confidence drops, instead of failing.
    try:
        largest = await rpc.get_token_largest_accounts(mint)
        features += [
            holders.top10_holder_pct(largest, info.supply),
            holders.largest_holder_pct(largest, info.supply),
        ]
    except RpcError as exc:
        features += [
            holders.unknown("top10_holder_pct", str(exc)),
            holders.unknown("largest_holder_pct", str(exc)),
        ]

    return score_features(mint, features, config)
