from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from math import isfinite
from typing import Literal

import psycopg
from psycopg.rows import dict_row

from app.common import _public_error, _seconds_since, _utc_iso
from app.db import connect

WAD = Decimal(10**18)
FLEX_STALE_AFTER_SECONDS = 2 * 60 * 60
RATE_SCALE_FALLBACK = Decimal(10**6)
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
# Verified two-coin pools, with the underlying token's index in each pool.
CURVE_PEG_POOLS = {
    ("0x23346b04a7f55b8760e5860aa5a77383d63491cd", USDC): ("BOLD", "0xefc6516323fbd28e80b85a497b65a86243a54b3e", 0),
    ("0xbf319ddc2edc1eb6fdf9910e39b37be221c8805f", USDC): ("crvUSD", "0x4dece678ceceb27446b35c672dc7d61f30bad69e", 1),
}


@contextmanager
def _read_cursor() -> Iterator[psycopg.Cursor]:
    with connect(row_factory=dict_row) as conn, conn.cursor() as cur:
        yield cur


def _decimal(value: object | None) -> Decimal:
    return Decimal(value or 0)


def _scaled(value: object | None, decimals: int) -> float:
    return float(_decimal(value) / Decimal(10**decimals))


def _usd(value: object | None) -> float:
    return _scaled(value, 18)


def _scope() -> dict[str, object]:
    return {"chain_id": 1, "network": "ethereum", "source": "ethereum_archive_rpc"}


def _redemption_priority_scope() -> dict[str, object]:
    return {"chain_id": 1, "network": "ethereum", "source": "flex_ui_api"}


def _floor_bucket(value: datetime, interval: Literal["hour", "day"]) -> datetime:
    if interval == "day":
        return value.replace(hour=0, minute=0, second=0, microsecond=0)
    return value.replace(minute=0, second=0, microsecond=0)


def _coverage_start_bucket(value: datetime, interval: Literal["hour", "day"]) -> datetime:
    floored = _floor_bucket(value, interval)
    if interval == "day" or value == floored:
        return floored
    return floored + timedelta(hours=1)


def _freshness(cur: psycopg.Cursor, now: datetime) -> dict[str, object]:
    cur.execute(
        """
        SELECT
            COUNT(s.block_time) AS snapshot_markets,
            COUNT(*) AS discovered_markets,
            MIN(s.block_time) AS indexed_through,
            MIN(s.block_number) AS block_number
        FROM flex_market_dim d
        LEFT JOIN LATERAL (
            SELECT block_number, block_time
            FROM flex_market_snapshots
            WHERE chain_id = d.chain_id AND market_address = d.market_address
            ORDER BY sampled_hour DESC
            LIMIT 1
        ) s ON TRUE
        WHERE d.chain_id = 1
        """
    )
    row = cur.fetchone() or {}
    indexed_through = row.get("indexed_through")
    age = max(0, int((now - indexed_through).total_seconds())) if isinstance(indexed_through, datetime) else None
    discovered = int(row.get("discovered_markets") or 0)
    covered = int(row.get("snapshot_markets") or 0)
    if discovered == 0 or covered == 0:
        state = "unavailable"
    elif covered < discovered or age is None or age > FLEX_STALE_AFTER_SECONDS:
        state = "delayed"
    else:
        state = "ready"
    cur.execute(
        """
        SELECT checked_at, verdict
        FROM flex_reconciliations
        ORDER BY checked_at DESC, id DESC
        LIMIT 1
        """
    )
    reconciliation = cur.fetchone() or {}
    return {
        "data_state": state,
        "indexed_through": _utc_iso(indexed_through),
        "age_seconds": age,
        "stale_after_seconds": FLEX_STALE_AFTER_SECONDS,
        "block_number": int(row["block_number"]) if row.get("block_number") is not None else None,
        "reconciliation_verdict": reconciliation.get("verdict"),
        "reconciliation_checked_at": _utc_iso(reconciliation.get("checked_at")),
    }


MARKET_SELECT = """
    SELECT
        d.*,
        COALESCE(d.raw_metadata->>'label', d.collateral_token_symbol || '/' || d.borrow_token_symbol) AS label,
        s.sampled_hour,
        s.block_number AS latest_block_number,
        s.block_time AS latest_block_time,
        s.collateral_raw,
        s.debt_raw,
        s.deposits_raw,
        s.idle_liquidity_raw,
        s.collateral_usd_e18,
        s.debt_usd_e18,
        s.deposits_usd_e18,
        s.idle_liquidity_usd_e18,
        s.utilization_wad,
        s.lender_apr_wad,
        s.avg_borrow_rate_raw,
        s.collateral_price_in_borrow_wad,
        s.borrow_usd_price_raw,
        s.borrow_usd_price_decimals,
        v.token_symbol AS yield_asset,
        latest_pps.ts AS yield_ts,
        latest_pps.pps_raw AS current_pps,
        initial_pps.pps_raw AS initial_pps,
        prev_oracle.collateral_price_in_borrow_wad AS prev_oracle_price_wad,
        prev_oracle.block_time AS prev_oracle_time
    FROM flex_market_dim d
    LEFT JOIN LATERAL (
        SELECT *
        FROM flex_market_snapshots snapshot
        WHERE snapshot.chain_id = d.chain_id
          AND snapshot.market_address = d.market_address
        ORDER BY snapshot.sampled_hour DESC
        LIMIT 1
    ) s ON TRUE
    LEFT JOIN LATERAL (
        SELECT collateral_price_in_borrow_wad, block_time
        FROM flex_market_snapshots prev
        WHERE prev.chain_id = d.chain_id
          AND prev.market_address = d.market_address
          AND s.sampled_hour IS NOT NULL
          AND prev.sampled_hour <= s.sampled_hour - INTERVAL '7 days'
          AND prev.sampled_hour >= s.sampled_hour - INTERVAL '8 days'
        ORDER BY prev.sampled_hour DESC
        LIMIT 1
    ) prev_oracle ON TRUE
    LEFT JOIN vault_dim v ON v.chain_id = d.chain_id AND v.origin = 'yearn'
        AND v.vault_address = d.collateral_token_address
    LEFT JOIN LATERAL (
        SELECT ts, pps_raw FROM pps_timeseries
        WHERE chain_id = v.chain_id AND vault_address = v.vault_address
          AND ts <= extract(epoch FROM now())::bigint
        ORDER BY ts DESC LIMIT 1
    ) latest_pps ON TRUE
    LEFT JOIN pps_timeseries initial_pps ON initial_pps.chain_id = v.chain_id
        AND initial_pps.vault_address = v.vault_address AND initial_pps.ts = latest_pps.ts - 604800
"""


def _market_response(row: dict[str, object]) -> dict[str, object]:
    collateral_decimals = int(row["collateral_token_decimals"])
    borrow_decimals = int(row["borrow_token_decimals"])
    has_metrics = row.get("latest_block_number") is not None
    metrics = None
    collateral_yield = None
    current, initial = row.get("current_pps"), row.get("initial_pps")
    if row.get("yield_asset") and all(point is not None and isfinite(point) and point > 0 for point in (current, initial)):
        apr = (current / initial - 1) * 365 / 7
        if isfinite(apr):
            collateral_yield = {
                "apr": apr,
                "asset_symbol": row["yield_asset"],
                "observed_at": _utc_iso(datetime.fromtimestamp(row["yield_ts"], UTC)),
                "source": "pps",
            }
    elif (
        has_metrics
        and row.get("collateral_price_in_borrow_wad")
        and row.get("prev_oracle_price_wad")
        and isinstance(row.get("latest_block_time"), datetime)
        and isinstance(row.get("prev_oracle_time"), datetime)
    ):
        cur_p = _decimal(row["collateral_price_in_borrow_wad"])
        prev_p = _decimal(row["prev_oracle_price_wad"])
        span_days = (row["latest_block_time"] - row["prev_oracle_time"]).total_seconds() / 86400
        if cur_p > 0 and prev_p > 0 and span_days >= 6:
            apr = float((cur_p / prev_p - Decimal(1)) * Decimal(365) / Decimal(str(span_days)))
            if isfinite(apr) and -1.0 <= apr <= 5.0:
                collateral_yield = {
                    "apr": apr,
                    "asset_symbol": str(row["borrow_token_symbol"]),
                    "observed_at": _utc_iso(row["latest_block_time"]),
                    "source": "oracle_price",
                }
    if has_metrics:
        metrics = {
            "collateral_raw": str(row["collateral_raw"]),
            "collateral": _scaled(row["collateral_raw"], collateral_decimals),
            "collateral_usd": _usd(row["collateral_usd_e18"]),
            "debt_raw": str(row["debt_raw"]),
            "debt": _scaled(row["debt_raw"], borrow_decimals),
            "debt_usd": _usd(row["debt_usd_e18"]),
            "deposits_raw": str(row["deposits_raw"]),
            "deposits": _scaled(row["deposits_raw"], borrow_decimals),
            "deposits_usd": _usd(row["deposits_usd_e18"]),
            "idle_liquidity_raw": str(row["idle_liquidity_raw"]),
            "idle_liquidity": _scaled(row["idle_liquidity_raw"], borrow_decimals),
            "idle_liquidity_usd": _usd(row["idle_liquidity_usd_e18"]),
            "utilization": float(_decimal(row["utilization_wad"]) / WAD),
            "lender_apr": float(_decimal(row["lender_apr_wad"]) / WAD),
            "average_borrow_rate": float(
                _decimal(row["avg_borrow_rate_raw"])
                / (Decimal(row.get("one_pct_raw") or 10000) * Decimal(100))
            ),
        }
    return {
        "chain_id": 1,
        "label": str(row["label"]),
        "status": str(row["market_status"]),
        "endorsement_status": str(row["endorsement_status"]),
        "contract_version": str(row["contract_version"]),
        "deployment_block": int(row["deployment_block"]),
        "deployment_time": _utc_iso(row["deployment_time"]),
        "collateral_token": {
            "address": str(row["collateral_token_address"]),
            "symbol": str(row["collateral_token_symbol"]),
            "decimals": collateral_decimals,
        },
        "borrow_token": {
            "address": str(row["borrow_token_address"]),
            "symbol": str(row["borrow_token_symbol"]),
            "decimals": borrow_decimals,
        },
        "addresses": {
            "market": str(row["market_address"]),
            "lender": str(row["lender_address"]),
            "collateral_token": str(row["collateral_token_address"]),
            "borrow_token": str(row["borrow_token_address"]),
            "price_oracle": str(row["price_oracle_address"]),
            "auction": str(row["auction_address"]),
        },
        "metrics": metrics,
        "collateral_yield": collateral_yield,
        "has_market_peg": (row["collateral_token_address"], row["borrow_token_address"]) in CURVE_PEG_POOLS,
        "latest_block_number": int(row["latest_block_number"]) if row.get("latest_block_number") else None,
        "latest_block_time": _utc_iso(row.get("latest_block_time")),
    }


def _summary(rows: list[dict[str, object]]) -> dict[str, object]:
    counts = {"total": len(rows), "active": 0, "deprecated": 0, "unendorsed": 0}
    for row in rows:
        status = str(row["market_status"])
        if status in counts:
            counts[status] += 1
    collateral = sum((_decimal(row.get("collateral_usd_e18")) for row in rows), Decimal(0))
    debt = sum((_decimal(row.get("debt_usd_e18")) for row in rows), Decimal(0))
    deposits = sum((_decimal(row.get("deposits_usd_e18")) for row in rows), Decimal(0))
    idle = sum((_decimal(row.get("idle_liquidity_usd_e18")) for row in rows), Decimal(0))
    weighted_lender = sum(
        (_decimal(row.get("lender_apr_wad")) * _decimal(row.get("deposits_usd_e18")) for row in rows),
        Decimal(0),
    )
    weighted_borrow = sum(
        (
            _decimal(row.get("avg_borrow_rate_raw"))
            / (Decimal(row.get("one_pct_raw") or 10000) * Decimal(100))
            * _decimal(row.get("debt_usd_e18"))
            for row in rows
        ),
        Decimal(0),
    )
    return {
        "markets": counts,
        "collateral_usd": float(collateral / WAD),
        "debt_usd": float(debt / WAD),
        "deposits_usd": float(deposits / WAD),
        "idle_liquidity_usd": float(idle / WAD),
        "utilization": float(debt / deposits) if deposits else None,
        "weighted_lender_apr": float(weighted_lender / deposits / WAD) if deposits else None,
        "weighted_average_borrow_rate": float(weighted_borrow / debt) if debt else None,
    }


def flex_markets_response(
    *, status: Literal["all", "active", "deprecated", "unendorsed"] = "all"
) -> dict[str, object]:
    now = datetime.now(UTC)
    with _read_cursor() as cur:
            conditions = ["d.chain_id = 1"]
            params: dict[str, object] = {}
            if status != "all":
                conditions.append("d.market_status = %(status)s")
                params["status"] = status
            cur.execute(
                MARKET_SELECT
                + " WHERE "
                + " AND ".join(conditions)
                + " ORDER BY CASE d.market_status WHEN 'active' THEN 0 WHEN 'deprecated' THEN 1 ELSE 2 END, "
                "COALESCE(s.deposits_usd_e18, 0) DESC, d.deployment_block DESC",
                params,
            )
            rows = list(cur.fetchall())
            freshness = _freshness(cur, now)
    return {
        "scope": _scope(),
        "filters": {"status": status},
        "freshness": freshness,
        "summary": _summary(rows),
        "rows": [_market_response(row) for row in rows],
    }


def flex_protocol_response() -> dict[str, object]:
    now = datetime.now(UTC)
    with _read_cursor() as cur:
        cur.execute(
            """
            SELECT
                d.market_status,
                d.one_pct_raw,
                s.collateral_usd_e18,
                s.debt_usd_e18,
                s.deposits_usd_e18,
                s.idle_liquidity_usd_e18,
                s.lender_apr_wad,
                s.avg_borrow_rate_raw
            FROM flex_market_dim d
            LEFT JOIN LATERAL (
                SELECT
                    collateral_usd_e18,
                    debt_usd_e18,
                    deposits_usd_e18,
                    idle_liquidity_usd_e18,
                    lender_apr_wad,
                    avg_borrow_rate_raw
                FROM flex_market_snapshots
                WHERE chain_id = d.chain_id
                  AND market_address = d.market_address
                ORDER BY sampled_hour DESC
                LIMIT 1
            ) s ON TRUE
            WHERE d.chain_id = 1
            """
        )
        rows = list(cur.fetchall())
        freshness = _freshness(cur, now)
    return {"scope": _scope(), "freshness": freshness, "summary": _summary(rows)}


def _market_events_summary(
    cur: psycopg.Cursor,
    *,
    market_address: str,
    borrow_decimals: int,
    collateral_decimals: int,
    rate_scale: Decimal,
) -> dict[str, object]:
    cur.execute(
        """
        WITH per_tx AS (
            SELECT tx_hash,
                   MAX(block_time) AS block_time,
                   SUM((amounts->>'debt_raw')::numeric) AS debt_raw
            FROM flex_events
            WHERE chain_id = 1 AND market_address = %s AND event_name = 'redemption'
            GROUP BY tx_hash
        ),
        redeemed_rates AS (
            SELECT MAX(r.rate) AS highest_rate
            FROM flex_events e
            JOIN LATERAL (
                SELECT (r.amounts->>'annual_interest_rate_raw')::numeric AS rate
                FROM flex_events r
                WHERE r.chain_id = 1 AND r.market_address = e.market_address
                  AND r.event_name IN ('open_trove', 'adjust_interest_rate')
                  AND r.amounts->>'trove_id' = e.amounts->>'trove_id'
                  AND (r.block_number, r.log_index) < (e.block_number, e.log_index)
                ORDER BY r.block_number DESC, r.log_index DESC
                LIMIT 1
            ) r ON TRUE
            WHERE e.chain_id = 1 AND e.market_address = %s AND e.event_name = 'redeem_trove'
        )
        SELECT
            (SELECT COUNT(*) FROM per_tx) AS red_count,
            (SELECT COALESCE(SUM(debt_raw), 0) FROM per_tx) AS red_total_debt,
            (SELECT MAX(debt_raw) FROM per_tx) AS red_largest_debt,
            (SELECT MAX(block_time) FROM per_tx) AS red_last_at,
            (SELECT highest_rate FROM redeemed_rates) AS red_highest_rate
        """,
        (market_address, market_address),
    )
    red = cur.fetchone() or {}
    cur.execute(
        """
        SELECT
            COUNT(*) AS liq_count,
            COUNT(*) FILTER (WHERE (amounts->>'is_full_liquidation')::boolean IS NOT TRUE) AS partial_count,
            COUNT(*) FILTER (WHERE (amounts->>'is_full_liquidation')::boolean IS TRUE) AS full_count,
            COALESCE(SUM((amounts->>'debt_raw')::numeric), 0) AS total_debt,
            COALESCE(SUM((amounts->>'collateral_raw')::numeric), 0) AS total_collateral,
            MAX(block_time) AS last_at
        FROM flex_events
        WHERE chain_id = 1 AND market_address = %s AND event_name = 'liquidation'
        """,
        (market_address,),
    )
    liq = cur.fetchone() or {}
    highest_rate = red.get("red_highest_rate")
    return {
        "redemptions": {
            "count": int(red.get("red_count") or 0),
            "total_debt": _scaled(red.get("red_total_debt"), borrow_decimals),
            "largest_debt": _scaled(red["red_largest_debt"], borrow_decimals) if red.get("red_largest_debt") is not None else None,
            "highest_annual_rate": float(_decimal(highest_rate) / rate_scale) if highest_rate is not None and rate_scale > 0 else None,
            "last_at": _utc_iso(red.get("red_last_at")),
        },
        "liquidations": {
            "count": int(liq.get("liq_count") or 0),
            "partial_count": int(liq.get("partial_count") or 0),
            "full_count": int(liq.get("full_count") or 0),
            "total_debt": _scaled(liq.get("total_debt"), borrow_decimals),
            "total_collateral": _scaled(liq.get("total_collateral"), collateral_decimals),
            "last_at": _utc_iso(liq.get("last_at")),
        },
    }


def flex_market_detail_response(market_address: str) -> dict[str, object] | None:
    now = datetime.now(UTC)
    with _read_cursor() as cur:
            cur.execute(
                MARKET_SELECT + " WHERE d.chain_id = 1 AND d.market_address = %(market_address)s",
                {"market_address": market_address},
            )
            row = cur.fetchone()
            if not row:
                return None
            freshness = _freshness(cur, now)
            one_pct = _decimal(row.get("one_pct_raw")) or Decimal(10000)
            hundred_pct = one_pct * Decimal(100)
            events_summary = _market_events_summary(
                cur,
                market_address=market_address,
                borrow_decimals=int(row["borrow_token_decimals"]),
                collateral_decimals=int(row["collateral_token_decimals"]),
                rate_scale=hundred_pct,
            )
    minimum_cr = _decimal(row.get("minimum_collateral_ratio_raw"))
    safe_cr = _decimal(row.get("safe_collateral_ratio_raw"))
    max_penalty_cr = _decimal(row.get("max_penalty_collateral_ratio_raw"))
    borrow_decimals = int(row["borrow_token_decimals"])
    oracle_price = (
        float(_decimal(row["collateral_price_in_borrow_wad"]) / WAD)
        if row.get("collateral_price_in_borrow_wad") is not None
        else None
    )
    borrow_price = (
        _scaled(row["borrow_usd_price_raw"], int(row["borrow_usd_price_decimals"]))
        if row.get("borrow_usd_price_raw") is not None
        else None
    )
    return {
        "scope": _scope(),
        "freshness": freshness,
        "market": _market_response(row),
        "risk": {
            "minimum_debt_raw": str(row["min_debt_raw"]) if row.get("min_debt_raw") is not None else None,
            "minimum_debt": _scaled(row["min_debt_raw"], borrow_decimals) if row.get("min_debt_raw") else None,
            "safe_ltv": float(hundred_pct / safe_cr) if safe_cr else None,
            "maximum_ltv": float(hundred_pct / minimum_cr) if minimum_cr else None,
            "maximum_penalty_ltv": float(hundred_pct / max_penalty_cr) if max_penalty_cr else None,
            "minimum_liquidation_fee": float(_decimal(row.get("min_liquidation_fee_raw")) / hundred_pct),
            "maximum_liquidation_fee": float(_decimal(row.get("max_liquidation_fee_raw")) / hundred_pct),
            "minimum_annual_interest_rate": float(
                _decimal(row.get("min_annual_interest_rate_raw")) / hundred_pct
            ),
            "maximum_annual_interest_rate": float(
                _decimal(row.get("max_annual_interest_rate_raw")) / hundred_pct
            ),
        },
        "oracle": {
            "address": str(row["price_oracle_address"]),
            "description": row.get("oracle_description"),
            "collateral_price_in_borrow_token": oracle_price,
            "borrow_token_usd_price": borrow_price,
        },
        "events_summary": events_summary,
    }


def _ui_api_freshness(
    row: dict[str, object],
    *,
    has_sample: bool,
    now: datetime,
) -> dict[str, object]:
    source_block_time = row.get("source_block_time")
    fetched_at = row.get("fetched_at")
    attempted_at = row.get("attempted_at")
    source_dt = source_block_time if isinstance(source_block_time, datetime) else None
    fetched_dt = fetched_at if isinstance(fetched_at, datetime) else None
    attempted_dt = attempted_at if isinstance(attempted_at, datetime) else None
    source_age = _seconds_since(source_dt, now)
    fetched_age = _seconds_since(fetched_dt, now)
    last_error = _public_error(row.get("last_error"))
    if not has_sample:
        data_state = "unavailable"
    elif (
        last_error is not None
        or source_age is None
        or source_age > FLEX_STALE_AFTER_SECONDS
        or fetched_age is None
        or fetched_age > FLEX_STALE_AFTER_SECONDS
    ):
        data_state = "delayed"
    else:
        data_state = "ready"
    return {
        "data_state": data_state,
        "source_block_number": (
            int(row["source_block_number"]) if row.get("source_block_number") is not None else None
        ),
        "source_block_time": _utc_iso(source_dt),
        "source_age_seconds": source_age,
        "fetched_at": _utc_iso(fetched_dt),
        "fetched_age_seconds": fetched_age,
        "stale_after_seconds": FLEX_STALE_AFTER_SECONDS,
        "last_attempted_at": _utc_iso(attempted_dt),
        "last_error": last_error,
    }


def _redemption_priority_response(
    row: dict[str, object],
    *,
    now: datetime,
) -> dict[str, object]:
    decimals = int(row["borrow_token_decimals"])
    one_pct_raw = _decimal(row.get("one_pct_raw")) or Decimal(10000)
    annual_rate_scale = one_pct_raw * Decimal(100)
    raw_payload = row.get("raw_payload")
    raw_metrics = raw_payload.get("metrics") if isinstance(raw_payload, dict) else None
    idle_value = raw_metrics.get("idle_liquidity") if isinstance(raw_metrics, dict) else None
    idle_liquidity_raw = (
        idle_value
        if isinstance(idle_value, str) and idle_value.isascii() and idle_value.isdigit()
        else None
    )
    has_sample = (
        row.get("source_block_number") is not None
        and isinstance(row.get("source_block_time"), datetime)
        and row.get("total_debt_raw") is not None
        and idle_liquidity_raw is not None
        and isinstance(row.get("fetched_at"), datetime)
    )
    raw_points = row.get("points")
    points: list[dict[str, object]] = []
    if has_sample and isinstance(raw_points, list):
        for point in raw_points:
            if not isinstance(point, dict):
                continue
            rate_raw = str(point.get("rate") or "")
            redeemable_before_raw = str(point.get("redeemable_before") or "")
            if not rate_raw.isascii() or not rate_raw.isdigit():
                continue
            if not redeemable_before_raw.isascii() or not redeemable_before_raw.isdigit():
                continue
            points.append(
                {
                    "annual_interest_rate_raw": rate_raw,
                    "annual_interest_rate": float(Decimal(rate_raw) / annual_rate_scale),
                    "redeemable_before_raw": redeemable_before_raw,
                    "redeemable_before": _scaled(redeemable_before_raw, decimals),
                }
            )
    total_debt_raw = str(row["total_debt_raw"]) if has_sample else None
    return {
        "scope": _redemption_priority_scope(),
        "market_address": str(row["market_address"]),
        "borrow_token": {
            "address": str(row["borrow_token_address"]),
            "symbol": str(row["borrow_token_symbol"]),
            "decimals": decimals,
        },
        "rate_scale": {
            "one_pct_raw": str(row.get("one_pct_raw") or 10000),
            "unit": "annual_decimal_ratio",
        },
        "total_debt_raw": total_debt_raw,
        "total_debt": _scaled(total_debt_raw, decimals) if total_debt_raw is not None else None,
        "idle_liquidity_raw": idle_liquidity_raw if has_sample else None,
        "idle_liquidity": _scaled(idle_liquidity_raw, decimals) if has_sample else None,
        "points": points,
        "source_url": str(row["source_url"]) if row.get("source_url") else None,
        "freshness": _ui_api_freshness(row, has_sample=has_sample, now=now),
    }


def flex_redemption_priority_response(market_address: str) -> dict[str, object] | None:
    with _read_cursor() as cur:
        cur.execute(
            """
            SELECT
                d.market_address,
                d.borrow_token_address,
                d.borrow_token_symbol,
                d.borrow_token_decimals,
                d.one_pct_raw,
                priority.source_block_number,
                priority.source_block_time,
                priority.total_debt_raw,
                priority.points,
                priority.raw_payload,
                priority.source_url,
                priority.fetched_at,
                priority.attempted_at,
                priority.last_error
            FROM flex_market_dim d
            LEFT JOIN flex_redemption_priority_current priority
                ON priority.chain_id = d.chain_id
               AND priority.market_address = d.market_address
            WHERE d.chain_id = 1
              AND d.market_address = %s
            """,
            (market_address,),
        )
        row = cur.fetchone()
    if not row:
        return None
    return _redemption_priority_response(row, now=datetime.now(UTC))


def _trove_health_response(
    row: dict[str, object],
    *,
    now: datetime,
) -> dict[str, object]:
    has_sample = (
        row.get("source_block_number") is not None
        and isinstance(row.get("source_block_time"), datetime)
        and row.get("active_troves") is not None
        and isinstance(row.get("fetched_at"), datetime)
    )
    collateral_decimals = int(row["collateral_token_decimals"])
    borrow_decimals = int(row["borrow_token_decimals"])
    metrics = None
    if has_sample:
        total_collateral_raw = str(row.get("total_collateral_raw") or "0")
        total_debt_raw = str(row.get("total_debt_raw") or "0")
        debt_near_max_raw = str(row.get("debt_near_max_raw") or "0")
        total_debt = _decimal(total_debt_raw)
        debt_near_max = _decimal(debt_near_max_raw)

        def _ratio(field: str) -> float | None:
            value = row.get(field)
            return float(_decimal(value) / WAD) if value is not None else None

        metrics = {
            "active_troves": int(row.get("active_troves") or 0),
            "total_collateral_raw": total_collateral_raw,
            "total_collateral": _scaled(total_collateral_raw, collateral_decimals),
            "total_debt_raw": total_debt_raw,
            "total_debt": _scaled(total_debt_raw, borrow_decimals),
            "median_ltv": _ratio("median_ltv_wad"),
            "maximum_position_ltv": _ratio("maximum_position_ltv_wad"),
            "minimum_buffer_to_max_ltv": _ratio("minimum_buffer_wad"),
            "near_max_threshold": 0.01,
            "near_max_troves": int(row.get("near_max_troves") or 0),
            "debt_near_max_raw": debt_near_max_raw,
            "debt_near_max": _scaled(debt_near_max_raw, borrow_decimals),
            "debt_near_max_share": float(debt_near_max / total_debt) if total_debt else None,
            "largest_debt_share": _ratio("largest_debt_share_wad"),
        }
    return {
        "scope": _redemption_priority_scope(),
        "market_address": str(row["market_address"]),
        "collateral_token": {
            "address": str(row["collateral_token_address"]),
            "symbol": str(row["collateral_token_symbol"]),
            "decimals": collateral_decimals,
        },
        "borrow_token": {
            "address": str(row["borrow_token_address"]),
            "symbol": str(row["borrow_token_symbol"]),
            "decimals": borrow_decimals,
        },
        "metrics": metrics,
        "freshness": _ui_api_freshness(row, has_sample=has_sample, now=now),
    }


def flex_trove_health_response(market_address: str) -> dict[str, object] | None:
    with _read_cursor() as cur:
        cur.execute(
            """
            SELECT
                d.market_address,
                d.collateral_token_address,
                d.collateral_token_symbol,
                d.collateral_token_decimals,
                d.borrow_token_address,
                d.borrow_token_symbol,
                d.borrow_token_decimals,
                health.source_block_number,
                health.source_block_time,
                health.active_troves,
                health.total_collateral_raw,
                health.total_debt_raw,
                health.median_ltv_wad,
                health.maximum_position_ltv_wad,
                health.minimum_buffer_wad,
                health.near_max_troves,
                health.debt_near_max_raw,
                health.largest_debt_share_wad,
                health.fetched_at,
                health.attempted_at,
                health.last_error
            FROM flex_market_dim d
            LEFT JOIN flex_trove_health_current health
                ON health.chain_id = d.chain_id
               AND health.market_address = d.market_address
            WHERE d.chain_id = 1
              AND d.market_address = %s
            """,
            (market_address,),
        )
        row = cur.fetchone()
    if not row:
        return None
    return _trove_health_response(row, now=datetime.now(UTC))


def flex_market_history_response(
    market_address: str,
    *,
    days: Literal[7, 30, 90],
    interval: Literal["hour", "day"],
) -> dict[str, object] | None:
    now = datetime.now(UTC)
    requested_start = now - timedelta(days=days)
    with _read_cursor() as cur:
            cur.execute(
                "SELECT deployment_time, one_pct_raw, collateral_token_address FROM flex_market_dim WHERE chain_id = 1 AND market_address = %s",
                (market_address,),
            )
            market = cur.fetchone()
            if not market:
                return None
            bucket = "hour" if interval == "hour" else "day"
            warmup_start = requested_start - timedelta(days=8)
            cur.execute(
                f"""
                WITH ranked AS (
                    SELECT
                        date_trunc('{bucket}', sampled_hour) AS sampled_at,
                        block_number, block_time, collateral_usd_e18, debt_usd_e18,
                        deposits_usd_e18, idle_liquidity_usd_e18, utilization_wad,
                        lender_apr_wad, avg_borrow_rate_raw, collateral_price_in_borrow_wad,
                        ROW_NUMBER() OVER (
                            PARTITION BY date_trunc('{bucket}', sampled_hour)
                            ORDER BY sampled_hour DESC
                        ) AS rank
                    FROM flex_market_snapshots
                    WHERE chain_id = 1
                      AND market_address = %s
                      AND sampled_hour >= %s
                )
                SELECT * FROM ranked WHERE rank = 1 ORDER BY sampled_at
                """,
                (market_address, warmup_start),
            )
            all_rows = list(cur.fetchall())
            cur.execute(
                """
                SELECT ts, pps_raw
                FROM pps_timeseries
                WHERE chain_id = 1
                  AND vault_address = %s
                  AND ts >= %s
                ORDER BY ts ASC
                """,
                (str(market["collateral_token_address"]), int(warmup_start.timestamp())),
            )
            pps_rows = [(int(r["ts"]), float(r["pps_raw"])) for r in cur.fetchall() if r["pps_raw"] is not None]
            freshness = _freshness(cur, now)
    rate_scale = _decimal(market.get("one_pct_raw")) * Decimal(100) or RATE_SCALE_FALLBACK
    collateral_apr_source: Literal["pps", "oracle_price"] | None = None
    pps_by_ts = dict(pps_rows)
    oracle_series = [
        (int(r["block_time"].timestamp()), float(_decimal(r["collateral_price_in_borrow_wad"]) / WAD))
        for r in all_rows
        if isinstance(r.get("block_time"), datetime)
    ]

    def _trailing_apr(series: list[tuple[int, float]], series_ts: list[int], ts: int) -> float | None:
        # Find latest point <= ts (within 14d staleness bound) and point closest to cur - 7d.
        idx = bisect_right(series_ts, ts) - 1
        if idx < 0:
            return None
        cur_pt = series[idx]
        if cur_pt[1] <= 0 or ts - cur_pt[0] > 14 * 86400:
            return None
        target = cur_pt[0] - 604800
        if target in pps_by_ts and series is pps_rows and pps_by_ts[target] > 0:
            apr = (cur_pt[1] / pps_by_ts[target] - 1.0) * 365.0 / 7.0
            return apr if isfinite(apr) and -1.0 <= apr <= 5.0 else None
        prev_pt = None
        best_dist = 86401
        pos = bisect_right(series_ts, target)
        # Scan outward from insertion point while within 1 day of target.
        for j in range(pos - 1, -1, -1):
            dist = target - series_ts[j]
            if dist >= best_dist:
                break
            if series[j][1] > 0:
                best_dist = dist
                prev_pt = series[j]
                break
        for j in range(pos, len(series)):
            dist = series_ts[j] - target
            if dist >= best_dist:
                break
            if series[j][1] > 0:
                best_dist = dist
                prev_pt = series[j]
                break
        if prev_pt is None or cur_pt[0] - prev_pt[0] < 6 * 86400:
            return None
        span_days = (cur_pt[0] - prev_pt[0]) / 86400.0
        apr = (cur_pt[1] / prev_pt[1] - 1.0) * 365.0 / span_days
        return apr if isfinite(apr) and -1.0 <= apr <= 5.0 else None

    requested_bucket = _floor_bucket(requested_start, interval)
    rows = [r for r in all_rows if r["sampled_at"] >= requested_bucket]
    row_timestamps = [
        int(r["block_time"].timestamp()) if isinstance(r.get("block_time"), datetime) else None
        for r in rows
    ]
    pps_ts = [pt[0] for pt in pps_rows]
    pps_aprs = [_trailing_apr(pps_rows, pps_ts, ts) if ts is not None else None for ts in row_timestamps] if len(pps_rows) >= 2 else []
    if any(value is not None for value in pps_aprs):
        coll_aprs = pps_aprs
        collateral_apr_source = "pps"
    else:
        oracle_ts = [pt[0] for pt in oracle_series]
        coll_aprs = [_trailing_apr(oracle_series, oracle_ts, ts) if ts is not None else None for ts in row_timestamps]
        if any(value is not None for value in coll_aprs):
            collateral_apr_source = "oracle_price"
    points = []
    for row, coll_apr in zip(rows, coll_aprs):
        points.append(
            {
                "sampled_at": _utc_iso(row["sampled_at"]),
                "block_number": int(row["block_number"]),
                "block_time": _utc_iso(row["block_time"]),
                "collateral_usd": _usd(row["collateral_usd_e18"]),
                "debt_usd": _usd(row["debt_usd_e18"]),
                "deposits_usd": _usd(row["deposits_usd_e18"]),
                "idle_liquidity_usd": _usd(row["idle_liquidity_usd_e18"]),
                "utilization": float(_decimal(row["utilization_wad"]) / WAD),
                "lender_apr": float(_decimal(row["lender_apr_wad"]) / WAD),
                "average_borrow_rate": float(_decimal(row["avg_borrow_rate_raw"]) / rate_scale),
                "collateral_price_in_borrow_token": float(_decimal(row["collateral_price_in_borrow_wad"]) / WAD),
                "collateral_apr": coll_apr,
            }
        )
    coverage_start = _coverage_start_bucket(max(requested_start, market["deployment_time"]), interval)
    indexed_through = freshness.get("indexed_through")
    coverage_end_raw = datetime.fromisoformat(str(indexed_through)) if indexed_through else now
    coverage_end = _floor_bucket(min(now, coverage_end_raw), interval)
    interval_seconds = 3600 if interval == "hour" else 86400
    expected = max(0, int((coverage_end - coverage_start).total_seconds() // interval_seconds) + 1)
    return {
        "scope": _scope(),
        "market_address": market_address,
        "filters": {"days": days, "interval": interval},
        "freshness": freshness,
        "coverage": {
            "requested_start": _utc_iso(requested_start),
            "first_point_at": points[0]["sampled_at"] if points else None,
            "latest_point_at": points[-1]["sampled_at"] if points else None,
            "points": len(points),
            "expected_points": expected,
            "coverage_ratio": min(1.0, len(points) / expected) if expected else 0.0,
        },
        "collateral_apr_source": collateral_apr_source,
        "points": points,
    }


def _cursor(value: str | None) -> tuple[int, int] | None:
    if not value:
        return None
    try:
        block, log_index = value.split(":", 1)
        parsed = int(block), int(log_index)
    except (ValueError, AttributeError):
        return None
    return parsed if parsed[0] >= 0 and parsed[1] >= 0 else None


def _attach_redemption_groups(cur: psycopg.Cursor, rows: list[dict[str, object]]) -> None:
    cur.execute(
        """
        WITH logs AS (
            SELECT market_address, tx_hash, block_number, log_index, event_name,
                   (amounts->>'debt_raw')::numeric AS debt,
                   (amounts->>'collateral_raw')::numeric AS collateral,
                   amounts->>'trove_id' AS trove_id
            FROM flex_events
            WHERE chain_id = 1 AND tx_hash = ANY(%s) AND event_name IN ('redemption', 'redeem_trove')
        )
        SELECT e.market_address, e.tx_hash,
               SUM(debt) FILTER (WHERE e.event_name = 'redemption') AS debt,
               SUM(collateral) FILTER (WHERE e.event_name = 'redemption') AS collateral,
               bool_and(debt IS NOT NULL AND collateral IS NOT NULL)
                   FILTER (WHERE e.event_name = 'redemption') AS complete_total,
               SUM(debt) FILTER (WHERE e.event_name = 'redeem_trove') AS trove_debt,
               SUM(collateral) FILTER (WHERE e.event_name = 'redeem_trove') AS trove_collateral,
               COUNT(DISTINCT trove_id) FILTER (WHERE e.event_name = 'redeem_trove') AS troves,
               bool_and(trove_id IS NOT NULL AND debt IS NOT NULL AND collateral IS NOT NULL)
                   FILTER (WHERE e.event_name = 'redeem_trove') AS complete_troves,
               bool_and(rate IS NOT NULL) FILTER (WHERE e.event_name = 'redeem_trove') AS complete_rates,
               MAX(rate) AS highest_rate
        FROM logs e
        LEFT JOIN LATERAL (
            SELECT (amounts->>'annual_interest_rate_raw')::numeric AS rate
            FROM flex_events r
            WHERE r.chain_id = 1 AND r.market_address = e.market_address
              AND r.event_name IN ('open_trove', 'adjust_interest_rate')
              AND r.amounts->>'trove_id' = e.trove_id
              AND (r.block_number, r.log_index) < (e.block_number, e.log_index)
            ORDER BY r.block_number DESC, r.log_index DESC LIMIT 1
        ) r ON e.event_name = 'redeem_trove'
        GROUP BY e.market_address, e.tx_hash
        """,
        (list({row["tx_hash"] for row in rows}),),
    )
    groups = {(group["market_address"], group["tx_hash"]): group for group in cur.fetchall()}
    for row in rows:
        group = groups[row["market_address"], row["tx_hash"]]
        matched = (group["complete_total"] and group["complete_troves"]
                   and group["debt"] == group["trove_debt"] and group["collateral"] == group["trove_collateral"])
        scale = _decimal(row["one_pct_raw"]) * 100
        row["amounts"] = {f"{key}_raw": str(group[key]) for key in ("debt", "collateral")} if group["complete_total"] else {}
        row["actors"] = {}
        row["redemption"] = {
            "troves": group["troves"] if matched else None,
            "highest_annual_rate": float(group["highest_rate"] / scale) if matched and group["complete_rates"] and scale > 0 else None,
        }


def flex_activity_response(
    *,
    market_address: str | None,
    event: str | None,
    limit: int,
    cursor: str | None,
    group_redemptions: bool = False,
    trove_id: str | None = None,
    after_block: int | None = None,
    through_block: int | None = None,
) -> dict[str, object]:
    now = datetime.now(UTC)
    conditions = ["e.chain_id = 1"]
    params: dict[str, object] = {"limit": limit + 1}
    if market_address:
        conditions.append("e.market_address = %(market_address)s")
        params["market_address"] = market_address
    if event:
        conditions.append("e.event_name = %(event)s")
        params["event"] = event
    if trove_id is not None:
        conditions.append("e.amounts->>'trove_id' = %(trove_id)s")
        params["trove_id"] = trove_id
    if after_block is not None:
        conditions.append("e.block_number > %(after_block)s")
        params["after_block"] = after_block
    if through_block is not None:
        conditions.append("e.block_number <= %(through_block)s")
        params["through_block"] = through_block
    if group_redemptions:
        conditions.append("""
            NOT EXISTS (SELECT 1 FROM flex_events later WHERE later.chain_id = e.chain_id
                AND later.tx_hash = e.tx_hash AND later.market_address = e.market_address
                AND later.event_name = 'redemption' AND later.log_index > e.log_index)
        """)
    parsed_cursor = _cursor(cursor)
    if parsed_cursor:
        conditions.append("(e.block_number, e.log_index) < (%(before_block)s, %(before_log)s)")
        params["before_block"], params["before_log"] = parsed_cursor
    with _read_cursor() as cur:
        if group_redemptions:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute(
            """
            SELECT
                e.*, d.one_pct_raw, COALESCE(d.raw_metadata->>'label', d.collateral_token_symbol || '/' || d.borrow_token_symbol)
                    AS market_label
            FROM flex_events e
            JOIN flex_market_dim d USING (chain_id, market_address)
            WHERE
            """
            + " AND ".join(conditions)
            + " ORDER BY e.block_number DESC, e.log_index DESC LIMIT %(limit)s",
            params,
        )
        rows = list(cur.fetchall())
        if group_redemptions and rows:
            _attach_redemption_groups(cur, rows[:limit])
        freshness = _freshness(cur, now)
    has_more = len(rows) > limit
    visible = rows[:limit]
    next_cursor = None
    if has_more and visible:
        next_cursor = f"{visible[-1]['block_number']}:{visible[-1]['log_index']}"
    return {
        "scope": _scope(),
        "filters": {"market_address": market_address, "event": event, "trove_id": trove_id,
                    "after_block": after_block, "through_block": through_block},
        "freshness": freshness,
        "pagination": {"limit": limit, "next_cursor": next_cursor},
        "rows": [
            {
                "chain_id": 1,
                "market_address": str(row["market_address"]),
                "market_label": str(row["market_label"]),
                "contract_version": str(row["contract_version"]),
                "block_number": int(row["block_number"]),
                "block_time": _utc_iso(row["block_time"]),
                "tx_hash": str(row["tx_hash"]),
                "log_index": int(row["log_index"]),
                "event": str(row["event_name"]),
                "actors": row["actors"] if isinstance(row["actors"], dict) else {},
                "amounts": row["amounts"] if isinstance(row["amounts"], dict) else {},
                "redemption": row.get("redemption"),
            }
            for row in visible
        ],
    }
