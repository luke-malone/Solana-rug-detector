"""FastAPI backend used by the Chrome extension.

Run:  uvicorn rugindex.api:app --reload
Then: GET http://localhost:8000/score/<mint address>

API keys (the Helius key) stay here on the backend, never in the extension.
Scores are cached for a couple of minutes so refreshing the popup doesn't spend credits.
"""

import time

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException

from rugindex import __version__
from rugindex.config import Config, load_config
from rugindex.features.mint import NotAMintError
from rugindex.providers.factory import build_rpc
from rugindex.providers.rpc import RpcError, SolanaRpc
from rugindex.service import TokenNotFoundError, is_valid_address, score_token


def create_app(rpc: SolanaRpc | None = None, config: Config | None = None) -> FastAPI:
    load_dotenv()
    config = config or load_config()
    rpc = rpc or build_rpc(config)
    recent: dict[str, tuple[float, dict]] = {}  # mint -> (time scored, result)

    app = FastAPI(
        title="Solana Rug Detector",
        description="Interpretable 0-100 rug-pull risk index for Solana tokens. Not financial advice.",
        version=__version__,
    )

    @app.get("/health")
    async def health():
        return {"status": "ok", "version": __version__, "config": config.version}

    @app.get("/score/{mint}")
    async def score(mint: str, fresh: bool = False):
        if not is_valid_address(mint):
            raise HTTPException(400, "That doesn't look like a Solana address")

        cached = recent.get(mint)
        if cached and not fresh and time.time() - cached[0] < config.limits.score_cache_seconds:
            return {**cached[1], "cached": True}

        try:
            result = (await score_token(mint, rpc, config)).to_dict()
        except TokenNotFoundError:
            raise HTTPException(404, "No account found at that address")
        except NotAMintError as exc:
            raise HTTPException(422, f"Not a token mint: {exc}")
        except RpcError as exc:
            raise HTTPException(502, f"RPC problem: {exc}")

        if len(recent) > 1000:
            recent.clear()
        recent[mint] = (time.time(), result)
        return {**result, "cached": False}

    return app


app = create_app()
