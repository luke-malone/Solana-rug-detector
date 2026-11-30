"""Command line: python -m rugindex <mint address>"""

import asyncio
import os
import sys

from dotenv import load_dotenv

from rugindex.config import load_config
from rugindex.providers.rpc import SolanaRpc
from rugindex.service import is_valid_address, score_token


async def main(mint: str) -> None:
    load_dotenv()
    rpc = SolanaRpc(os.getenv("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com"))
    try:
        result = await score_token(mint, rpc, load_config())
    finally:
        await rpc.aclose()

    print(f"\nToken:      {result.mint}")
    if result.allowlisted_as:
        print(f"Allowlisted as {result.allowlisted_as} (raw score {result.raw_score})")
    print(f"Risk score: {result.score} / 100  ({result.band})")
    print(f"Confidence: {result.confidence:.0%} of features available\n")

    for c in result.contributions:
        value = "unknown" if c.indicator is None else f"{c.indicator:>5.1f}"
        print(f"  {c.feature:<24} {value}   {c.detail}")
    for reason in result.floors_applied:
        print(f"\n  ! {reason}")
    print()


if __name__ == "__main__":
    if len(sys.argv) != 2 or not is_valid_address(sys.argv[1]):
        sys.exit("usage: python -m rugindex <token mint address>")
    asyncio.run(main(sys.argv[1]))
