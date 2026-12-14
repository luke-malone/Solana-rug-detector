"""Fetches what's needed from RPC, computes the features and scores them.

Every data source is optional: if a call fails or hits a budget cap, the features
that needed it become "unknown" (and confidence drops) instead of the whole score failing.

Rough call budget for a pump.fun token on a free Helius key:
  mint + bonding curve + holders ........ 4 calls
  creator holdings + history ............ 2-45 calls
  creator wallet age .................... 1-5 calls
  launch window ......................... 2-160 calls (or ~3 with Helius gTFA)
Transactions are cached, so scoring the same token again is far cheaper.
"""

import asyncio
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from rugindex.chain.pubkey import associated_token_address, pubkey_bytes
from rugindex.chain.transactions import fee_payer, pool_trades
from rugindex.config import Config
from rugindex.features import creator as creator_features
from rugindex.features import holders, launch
from rugindex.features import mint as mint_features
from rugindex.models import Feature, ScoreResult
from rugindex.providers.history import History
from rugindex.providers.rpc import RpcError, SolanaRpc
from rugindex.scoring import score_features
from rugindex.venues import pumpfun

# Solana addresses are base58, 32-44 characters (no 0, O, I or l)
ADDRESS_PATTERN = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


class TokenNotFoundError(LookupError):
    pass


def is_valid_address(address: str) -> bool:
    """Base58 text that decodes to exactly 32 bytes (a Solana public key)."""
    if not ADDRESS_PATTERN.match(address):
        return False
    try:
        pubkey_bytes(address)
    except ValueError:
        return False
    return True


@dataclass
class CreatorResult:
    features: list[Feature]
    holding: int | None = None  # creator's current balance (raw units)
    sold_needs_estimate: bool = False  # full history too long -> estimate from the launch window


@dataclass
class Launch:
    creator: str | None
    time: int | None
    slot: int | None


def _iso(timestamp: int | None) -> str | None:
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat() if timestamp else None


async def _bonding_curve(rpc: SolanaRpc, mint: str) -> pumpfun.BondingCurve | None:
    address = pumpfun.bonding_curve_address(mint)
    try:
        return pumpfun.decode_bonding_curve(address, await rpc.get_account_info(address, "base64"))
    except (RpcError, pumpfun.NotABondingCurveError):
        return None


async def _token_label(rpc: SolanaRpc, mint: str) -> tuple[str, int]:
    """(symbol, decimals) for a token, falling back to a shortened address."""
    short = f"{mint[:4]}…{mint[-4:]}"
    try:
        info = (await rpc.get_account_info(mint))["data"]["parsed"]["info"]
    except (RpcError, TypeError, KeyError):
        return short, 0
    symbol = next(
        (e["state"].get("symbol") for e in info.get("extensions", []) if e.get("extension") == "tokenMetadata"),
        None,
    )
    return symbol or short, info.get("decimals", 0)


async def _holder_features(rpc: SolanaRpc, mint: str, supply: int, exclude: set[str]) -> list[Feature]:
    # Holder data is optional: some free RPCs throttle getTokenLargestAccounts.
    try:
        largest = await rpc.get_token_largest_accounts(mint)
        parsed = await rpc.get_multiple_accounts([entry["address"] for entry in largest])
    except RpcError as exc:
        return [holders.unknown("top10_holder_pct", str(exc)), holders.unknown("largest_holder_pct", str(exc))]
    view = holders.holder_view(largest, holders.resolve_owners(largest, parsed), supply, exclude)
    return [holders.top10_holder_pct(view), holders.largest_holder_pct(view)]


async def _find_launch(rpc: SolanaRpc, history: History, mint: str, curve) -> Launch:
    """Who created the token, and when."""
    if curve is not None:
        launch_time = None
        if curve.created_at_slot:
            try:
                launch_time = await rpc.get_block_time(curve.created_at_slot)
            except RpcError:
                pass
        return Launch(curve.launcher, launch_time, curve.created_at_slot)

    # Not pump.fun: the fee payer of the mint's very first transaction created it.
    try:
        first = await history.earliest_transactions(mint, limit=1)
    except RpcError:
        return Launch(None, None, None)
    if not first.transactions:
        return Launch(None, None, None)
    tx = first.transactions[0]
    return Launch(fee_payer(tx), tx.get("blockTime"), tx.get("slot"))


async def _creator_features(
    rpc: SolanaRpc, history: History, mint: str, token_program: str, supply: int, launch_info: Launch, config: Config
) -> CreatorResult:
    creator = launch_info.creator
    if creator is None:
        reason = "couldn't identify the creator"
        names = ("creator_holding_pct", "creator_sold_pct", "creator_wallet_age_days")
        return CreatorResult([Feature(name, None, reason) for name in names])

    async def holding_and_sold() -> CreatorResult:
        try:
            accounts = await rpc.get_token_accounts_by_owner(creator, mint)
        except RpcError as exc:
            return CreatorResult([Feature("creator_holding_pct", None, str(exc)), Feature("creator_sold_pct", None, str(exc))])
        holding = creator_features.creator_holding_amount(accounts)
        features = [creator_features.creator_holding_pct(accounts, supply)]
        limit = config.limits.max_creator_transactions
        try:
            # Best: Helius returns only the creator's balance-changing transactions since launch.
            past = None
            if launch_info.time:
                past = await history.wallet_activity_since(creator, launch_info.time - 60, limit * 3)
            if past is None or not past.complete:
                # Standard RPC: full history of the creator's token accounts. The ATA is included
                # even if it's closed now - creators often sell everything and close it.
                ata = associated_token_address(creator, mint, token_program)
                addresses = {acc["pubkey"] for acc in accounts} | {ata}
                past = await history.recent_transactions(sorted(addresses), limit)
        except RpcError as exc:
            return CreatorResult(features + [Feature("creator_sold_pct", None, str(exc))], holding)
        if not past.complete:
            too_long = Feature("creator_sold_pct", None, f"creator token history too long ({past.note})")
            return CreatorResult(features + [too_long], holding, sold_needs_estimate=True)
        return CreatorResult(features + [creator_features.creator_sold_pct(past.transactions, creator, mint)], holding)

    async def wallet_age() -> Feature:
        try:
            first = await history.first_activity(creator)
        except RpcError as exc:
            return Feature("creator_wallet_age_days", None, str(exc))
        safe_days = config.features["creator_wallet_age_days"].safe or 30
        return creator_features.creator_wallet_age_days(
            first.block_time, first.reached_start, launch_info.time, safe_days
        )

    result, age = await asyncio.gather(holding_and_sold(), wallet_age())
    result.features.append(age)
    return result


async def _launch_features(
    history: History, mint: str, curve, launch_info: Launch, supply: int, config: Config, context: dict
) -> tuple[list[Feature], "launch.LaunchWindow | None"]:
    if curve is None:
        return launch.not_applicable("launch analysis only covers pump.fun tokens in v1"), None
    quote_mint, symbol, decimals = None, "SOL", 9
    if not curve.quoted_in_sol:
        quote_mint = curve.quote_mint
        symbol, decimals = await _token_label(history.rpc, quote_mint)
        context["quote_token"] = f"{symbol} ({quote_mint})"

    limits = config.limits
    window_seconds = limits.launch_window_minutes * 60
    until = launch_info.time + window_seconds if launch_info.time else None
    try:
        result = await history.earliest_transactions(curve.address, limits.max_launch_transactions, until)
    except RpcError as exc:
        return launch.not_applicable(f"couldn't load launch history: {exc}"), None
    context["history_source"] = result.source
    if not result.transactions:
        return launch.not_applicable(f"couldn't load launch history ({result.note or 'no transactions'})"), None

    first_tx, last_tx = result.transactions[0], result.transactions[-1]
    launch_time = launch_info.time or first_tx.get("blockTime")
    creation_slot = launch_info.slot or first_tx["slot"]
    if launch_info.time is None and launch_time:
        context["launch_time"] = _iso(launch_time)
    window_end = (launch_time or 0) + window_seconds
    covers = result.complete or (last_tx.get("blockTime") or 0) > window_end

    trades = [t for tx in result.transactions for t in pool_trades(tx, curve.address, mint, quote_mint)]
    window = launch.LaunchWindow(
        trades=trades,
        creation_slot=creation_slot,
        launch_time=launch_time or 0,
        window_end=window_end,
        covers_window=covers,
        last_seen_slot=last_tx["slot"],
        note=result.note,
        quote_symbol=symbol,
        quote_decimals=decimals,
    )
    minutes = limits.launch_window_minutes
    features = [
        launch.sniper_supply_pct(window, launch_info.creator, supply, limits.sniper_slots),
        launch.early_sell_buy_ratio(window, minutes),
        launch.early_unique_buyers(window, minutes, config.features["early_unique_buyers"].safe or 100),
    ]
    return features, window


async def score_token(mint: str, rpc: SolanaRpc, config: Config, history: History | None = None) -> ScoreResult:
    history = history or History(rpc, config.limits.max_signature_pages)
    calls_before = sum(rpc.stats.values()) if hasattr(rpc, "stats") else 0

    account = await rpc.get_account_info(mint)
    if account is None:
        raise TokenNotFoundError(mint)
    info = mint_features.parse_mint(account)  # raises NotAMintError

    features = [
        mint_features.mint_authority_active(info),
        mint_features.freeze_authority_active(info),
        mint_features.risky_extensions(info),
    ]

    curve = await _bonding_curve(rpc, mint)
    context: dict = {}
    if curve is None:
        context["venue"] = "not a pump.fun token"
    else:
        context["venue"] = "pump.fun (graduated to PumpSwap)" if curve.complete else "pump.fun bonding curve"
        context["bonding_curve_progress_pct"] = curve.progress_pct
        if curve.quoted_in_sol:
            context["curve_sol"] = round(curve.real_quote_reserves / launch.LAMPORTS_PER_SOL, 3)

    exclude = {curve.address} if curve else set()
    holder_feats, launch_info = await asyncio.gather(
        _holder_features(rpc, mint, info.supply, exclude),
        _find_launch(rpc, history, mint, curve),
    )
    features += holder_feats
    context["creator"] = launch_info.creator
    context["launch_time"] = _iso(launch_info.time)

    creator_result, (launch_feats, window) = await asyncio.gather(
        _creator_features(rpc, history, mint, info.program, info.supply, launch_info, config),
        _launch_features(history, mint, curve, launch_info, info.supply, config, context),
    )
    creator_feats = creator_result.features
    if creator_result.sold_needs_estimate and window is not None:
        bought = sum(t.tokens for t in window.trades if t.wallet == launch_info.creator and t.side == "buy")
        estimate = creator_features.creator_sold_pct_estimate(bought, creator_result.holding or 0)
        if estimate.value is not None:
            creator_feats = [estimate if f.name == "creator_sold_pct" else f for f in creator_feats]
    features += creator_feats + launch_feats

    if history.gtfa_error:
        context["helius_gtfa"] = "not available on this key, used standard RPC instead"
    if hasattr(rpc, "stats"):
        context["rpc_calls"] = sum(rpc.stats.values()) - calls_before

    result = score_features(mint, features, config)
    result.context = context
    return result
