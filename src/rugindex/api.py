"""FastAPI backend used by the Chrome extension.

Run:  uvicorn rugindex.api:app --reload
Then: GET http://localhost:8000/score/<mint address>

API keys (e.g. a Helius RPC URL) stay here on the backend, never in the extension.
"""

import os

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException

from rugindex.config import Config, load_config
from rugindex.features.mint import NotAMintError
from rugindex.providers.rpc import RpcError, SolanaRpc
from rugindex.service import TokenNotFoundError, is_valid_address, score_token

PUBLIC_RPC = "https://api.mainnet-beta.solana.com"


def create_app(rpc: SolanaRpc | None = None, config: Config | None = None) -> FastAPI:
    load_dotenv()
    rpc = rpc or SolanaRpc(os.getenv("SOLANA_RPC_URL", PUBLIC_RPC))
    config = config or load_config()

    app = FastAPI(
        title="Solana Rug Detector",
        description="Interpretable 0-100 rug-pull risk index for Solana tokens. Not financial advice.",
        version="0.1.0",
    )

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/score/{mint}")
    async def score(mint: str):
        if not is_valid_address(mint):
            raise HTTPException(400, "That doesn't look like a Solana address")
        try:
            result = await score_token(mint, rpc, config)
        except TokenNotFoundError:
            raise HTTPException(404, "No account found at that address")
        except NotAMintError as exc:
            raise HTTPException(422, f"Not a token mint: {exc}")
        except RpcError as exc:
            raise HTTPException(502, f"RPC problem: {exc}")
        return result.to_dict()

    return app


app = create_app()
