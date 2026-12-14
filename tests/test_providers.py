"""RPC client (retries, fallback, cache) and history (Helius gTFA with fallback). No network."""

import asyncio
import json

import httpx
import pytest

from chainsim import FakeRpc, make_tx
from rugindex.providers.factory import PUBLIC_RPC, rpc_urls
from rugindex.providers.history import History
from rugindex.providers.rpc import RpcError, SolanaRpc
from rugindex.store import Cache

HELIUS = "https://mainnet.helius-rpc.com/?api-key=SECRET"
PUBLIC = "https://api.mainnet-beta.solana.com"


def make_rpc(handler, urls=(HELIUS, PUBLIC), cache=None):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return SolanaRpc(list(urls), max_rps=0, backoff=0, cache=cache, client=client)


def ok(request, result):
    return httpx.Response(200, json={"jsonrpc": "2.0", "id": json.loads(request.content)["id"], "result": result})


def test_retries_after_rate_limit():
    responses = iter([httpx.Response(429), httpx.Response(429)])

    def handler(request):
        return next(responses, None) or ok(request, 42)

    rpc = make_rpc(handler, urls=[PUBLIC])
    assert asyncio.run(rpc.call("getSlot", [])) == 42
    assert rpc.stats["getSlot"] == 3


def test_falls_back_to_second_endpoint():
    seen = []

    def handler(request):
        seen.append(request.url.host)
        if "helius" in request.url.host:
            return httpx.Response(503)
        return ok(request, "from public")

    rpc = make_rpc(handler)
    assert asyncio.run(rpc.call("getSlot", [])) == "from public"
    assert seen.count("mainnet.helius-rpc.com") == rpc.retries + 1


def test_errors_never_leak_the_api_key():
    rpc = make_rpc(lambda request: httpx.Response(503))
    with pytest.raises(RpcError) as info:
        asyncio.run(rpc.call("getSlot", []))
    assert "SECRET" not in str(info.value)


def test_json_rpc_error_is_not_retried_on_same_endpoint():
    calls = []

    def handler(request):
        calls.append(request.url.host)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "error": {"code": -32602, "message": "bad params"}})

    rpc = make_rpc(handler)
    with pytest.raises(RpcError, match="bad params"):
        asyncio.run(rpc.call("getSlot", []))
    assert len(calls) == 2  # once per endpoint


def test_rate_limit_inside_json_body_is_retried():
    responses = iter([httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "error": {"code": -32005, "message": "Rate limit exceeded"}})])

    def handler(request):
        return next(responses, None) or ok(request, "fine")

    assert asyncio.run(make_rpc(handler, urls=[PUBLIC]).call("getSlot", [])) == "fine"


def test_transactions_are_cached():
    calls = []

    def handler(request):
        calls.append(1)
        return ok(request, {"slot": 5})

    rpc = make_rpc(handler, cache=Cache())
    for _ in range(3):
        assert asyncio.run(rpc.get_transaction("sig")) == {"slot": 5}
    assert len(calls) == 1


def test_changing_data_is_not_cached():
    calls = []

    def handler(request):
        calls.append(1)
        return ok(request, {"value": None})

    rpc = make_rpc(handler, cache=Cache())
    asyncio.run(rpc.get_account_info("x"))
    asyncio.run(rpc.get_account_info("x"))
    assert len(calls) == 2


def test_gtfa_only_goes_to_helius():
    rpc = make_rpc(lambda r: ok(r, {}), urls=[PUBLIC])
    with pytest.raises(RpcError):
        asyncio.run(rpc.get_transactions_for_address("x", {}))


def test_rpc_urls_put_helius_first(monkeypatch):
    monkeypatch.setenv("HELIUS_API_KEY", "abc")
    monkeypatch.delenv("SOLANA_RPC_URL", raising=False)
    assert rpc_urls() == ["https://mainnet.helius-rpc.com/?api-key=abc", PUBLIC_RPC]
    monkeypatch.setenv("HELIUS_API_KEY", "")
    assert rpc_urls() == [PUBLIC_RPC]


# ---------------- history ----------------

def chain_with(n_txs: int) -> FakeRpc:
    rpc = FakeRpc()
    for i in range(n_txs):
        rpc.add_transaction(make_tx(f"t{i}", i, 1000 + i, ["a"]), "addr")
    return rpc


def test_earliest_transactions_oldest_first():
    result = asyncio.run(History(chain_with(10)).earliest_transactions("addr", limit=3))
    assert [tx["slot"] for tx in result.transactions] == [0, 1, 2]
    assert not result.complete


def test_earliest_transactions_with_time_limit():
    result = asyncio.run(History(chain_with(10)).earliest_transactions("addr", limit=50, until_time=1004))
    assert [tx["slot"] for tx in result.transactions] == [0, 1, 2, 3, 4]
    assert result.complete


def test_page_cap_stops_runaway_history():
    rpc = chain_with(2500)
    history = History(rpc, max_signature_pages=2)
    result = asyncio.run(history.earliest_transactions("addr", limit=10))
    assert result.transactions == [] and "page cap" in result.note
    assert rpc.stats["getTransaction"] == 0  # didn't waste calls on transactions


def test_first_activity():
    first = asyncio.run(History(chain_with(5)).first_activity("addr"))
    assert (first.block_time, first.reached_start, first.scanned) == (1000, True, 5)
    empty = asyncio.run(History(FakeRpc()).first_activity("nobody"))
    assert empty.block_time is None


def test_recent_transactions_refuses_long_histories():
    assert not asyncio.run(History(chain_with(50)).recent_transactions(["addr"], limit=10)).complete
    assert asyncio.run(History(chain_with(5)).recent_transactions(["addr"], limit=10)).complete


class GtfaRpc(FakeRpc):
    helius_url = HELIUS

    def __init__(self, works: bool):
        super().__init__()
        self.works = works

    async def get_transactions_for_address(self, address, config):
        self._count("getTransactionsForAddress")
        if not self.works:
            raise RpcError("getTransactionsForAddress: method not available on this plan")
        txs = [make_tx(f"g{i}", i, 1000 + i, ["a"]) for i in range(5)]
        return {"data": txs[: config["limit"]], "paginationToken": None}


def test_uses_helius_gtfa_when_available():
    rpc = GtfaRpc(works=True)
    result = asyncio.run(History(rpc).earliest_transactions("addr", limit=50))
    assert result.source == "helius gTFA" and result.complete and len(result.transactions) == 5
    assert rpc.stats["getSignaturesForAddress"] == 0


def test_falls_back_when_gtfa_refused_and_stops_trying():
    rpc = GtfaRpc(works=False)
    for i in range(3):
        rpc.add_transaction(make_tx(f"t{i}", i, 1000 + i, ["a"]), "addr")
    history = History(rpc)
    first = asyncio.run(history.earliest_transactions("addr", limit=50))
    second = asyncio.run(history.earliest_transactions("addr", limit=50))
    assert first.source == second.source == "rpc"
    assert rpc.stats["getTransactionsForAddress"] == 1  # only tried once
    assert history.gtfa_error
