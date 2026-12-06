from __future__ import annotations

import re
from enum import IntEnum
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Query, Response

from app.flex_performance import performance_response
from app.flex_prices import flex_market_peg_response
from app.flex_service import (
    flex_activity_response,
    flex_market_detail_response,
    flex_market_history_response,
    flex_markets_response,
    flex_protocol_response,
    flex_redemption_priority_response,
    flex_trove_health_response,
)
from app.models import (
    FlexActivityResponse,
    FlexMarketDetailResponse,
    FlexMarketHistoryResponse,
    FlexMarketPeg,
    FlexMarketsResponse,
    FlexPerformanceResponse,
    FlexProtocolResponse,
    FlexRedemptionPriorityResponse,
    FlexTroveHealthResponse,
)

router = APIRouter()
ADDRESS_PATTERN = re.compile(r"^0x[0-9a-fA-F]{40}$")
ENS_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\.eth$")


class HistoryDays(IntEnum):
    seven = 7
    thirty = 30
    ninety = 90


def _address(value: str) -> str:
    normalized = value.strip().lower()
    if not ADDRESS_PATTERN.fullmatch(normalized):
        raise HTTPException(status_code=422, detail="Invalid Ethereum address")
    return normalized


async def _resolve_address_or_ens(value: str) -> tuple[str, str | None]:
    normalized = value.strip().lower()
    if ADDRESS_PATTERN.fullmatch(normalized):
        return normalized, None
    if not ENS_PATTERN.fullmatch(normalized):
        raise HTTPException(status_code=422, detail="Enter a valid Ethereum address or .eth name")
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            res = await client.get(f"https://api.ensideas.com/ens/resolve/{normalized}")
            res.raise_for_status()
            payload = res.json()
            resolved = str(payload.get("address") or "").strip().lower() if isinstance(payload, dict) else ""
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="ENS lookup is temporarily unavailable.") from exc
    if not ADDRESS_PATTERN.fullmatch(resolved):
        raise HTTPException(status_code=422, detail=f"ENS name {normalized} did not resolve to an Ethereum address")
    return resolved, normalized


@router.get(
    "/api/flex/performance",
    response_model=FlexPerformanceResponse,
    summary="Get flow-adjusted borrower and lender performance",
)
async def flex_performance(
    response: Response,
    address: str | None = None,
    days: HistoryDays = HistoryDays.thirty,
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    resolved, ens_name = await _resolve_address_or_ens(address) if address is not None else (None, None)
    payload = await performance_response(resolved, int(days))
    if ens_name and isinstance(payload, dict) and isinstance(payload.get("scope"), dict):
        return {**payload, "scope": {**payload["scope"], "ens_name": ens_name}}
    return payload


@router.get(
    "/api/flex/protocol",
    response_model=FlexProtocolResponse,
    summary="Get Flex protocol overview",
    description=(
        "Returns Ethereum-wide Flex market counts and current aggregates. USD values are estimates; "
        "utilization and rate fields are decimal ratios. Freshness includes indexing and reconciliation state."
    ),
)
def flex_protocol() -> dict[str, object]:
    return flex_protocol_response()


@router.get(
    "/api/flex/markets",
    response_model=FlexMarketsResponse,
    summary="List Flex markets",
    description=(
        "Returns deployed Ethereum Flex markets with current metrics. Filter by status: all, active, "
        "deprecated, or unendorsed. USD values are estimates; utilization and rates are decimal ratios."
    ),
)
def flex_markets(
    status: Literal["all", "active", "deprecated", "unendorsed"] = "all",
) -> dict[str, object]:
    return flex_markets_response(status=status)


@router.get(
    "/api/flex/markets/{market_address}",
    response_model=FlexMarketDetailResponse,
    summary="Get Flex market detail",
    description=(
        "Returns the current Ethereum market state, lending metrics, risk parameters, and oracle values. "
        "USD values are estimates; rates and LTV values are decimal ratios."
    ),
)
def flex_market_detail(market_address: str) -> dict[str, object]:
    response = flex_market_detail_response(_address(market_address))
    if response is None:
        raise HTTPException(status_code=404, detail="Flex market not found")
    return response


@router.get(
    "/api/flex/markets/{market_address}/peg",
    response_model=FlexMarketPeg | None,
    summary="Get a verified Curve pool quote for a Flex collateral's underlying asset",
)
def flex_market_peg(market_address: str) -> dict[str, object] | None:
    return flex_market_peg_response(_address(market_address))


@router.get(
    "/api/flex/markets/{market_address}/redemption-priority",
    response_model=FlexRedemptionPriorityResponse,
    summary="Get current Flex redemption priority",
    description=(
        "Returns the official current discrete rate curve for one Flex market. Each point reports accrued "
        "borrow-token debt at strictly lower chosen annual rates, together with idle liquidity from the same "
        "source block. Freshness is independent from archive history."
    ),
)
def flex_redemption_priority(market_address: str) -> dict[str, object]:
    response = flex_redemption_priority_response(_address(market_address))
    if response is None:
        raise HTTPException(status_code=404, detail="Flex market not found")
    return response


@router.get(
    "/api/flex/markets/{market_address}/trove-health",
    response_model=FlexTroveHealthResponse,
    summary="Get current aggregate Flex trove health",
    description=(
        "Returns privacy-preserving aggregate position metrics for one current Flex market. "
        "LTV and debt-share fields are decimal ratios; near-maximum debt is within one "
        "percentage point of the market maximum. No owner or trove identifiers are returned."
    ),
)
def flex_trove_health(market_address: str) -> dict[str, object]:
    response = flex_trove_health_response(_address(market_address))
    if response is None:
        raise HTTPException(status_code=404, detail="Flex market not found")
    return response


@router.get(
    "/api/flex/markets/{market_address}/history",
    response_model=FlexMarketHistoryResponse,
    summary="Get Flex market history",
    description=(
        "Returns 7, 30, or 90 days of sampled market metrics. Use hourly or daily intervals. Coverage "
        "reports the available span and point count; freshness reports the latest indexed state."
    ),
)
def flex_market_history(
    market_address: str,
    days: HistoryDays = HistoryDays.ninety,
    interval: Literal["hour", "day"] = "day",
) -> dict[str, object]:
    response = flex_market_history_response(
        _address(market_address),
        days=int(days),
        interval=interval,
    )
    if response is None:
        raise HTTPException(status_code=404, detail="Flex market not found")
    return response


@router.get(
    "/api/flex/activity",
    response_model=FlexActivityResponse,
    summary="List Flex activity",
    description=(
        "Returns recent Ethereum Flex events. Filter by market address or event name. Results are ordered "
        "newest first and paginated with a block-number and log-index cursor; limit is 1 to 200. "
        "A trove ID and exclusive start and inclusive end blocks can scope a position timeline. "
        "Grouped redemptions use one row per market and transaction."
    ),
)
def flex_activity(
    market_address: str | None = Query(default=None),
    event: str | None = Query(default=None, min_length=1, max_length=64),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None, pattern=r"^\d+:\d+$"),
    trove_id: str | None = Query(default=None, pattern=r"^(0|[1-9][0-9]{0,77})$"),
    after_block: int | None = Query(default=None, ge=0),
    through_block: int | None = Query(default=None, ge=0),
    group_redemptions: bool = False,
) -> dict[str, object]:
    if group_redemptions and (event != "redemption" or trove_id is not None):
        raise HTTPException(422, "Grouping requires aggregate redemption events")
    return flex_activity_response(
        market_address=_address(market_address) if market_address else None,
        event=event,
        limit=limit,
        cursor=cursor,
        trove_id=trove_id,
        after_block=after_block,
        through_block=through_block,
        group_redemptions=group_redemptions,
    )
