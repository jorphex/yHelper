from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException

from app.common import _utc_iso
from app.flex_performance import SELECTORS, Archive, CoverageError
from app.flex_service import CURVE_PEG_POOLS, _read_cursor


def flex_market_peg_response(market_address: str) -> dict[str, object] | None:
    since = datetime.now(UTC) - timedelta(days=30)
    with _read_cursor() as cur:
        cur.execute(
            """SELECT d.collateral_token_address, d.borrow_token_address, s.block_number, s.block_hash, s.block_time
               FROM flex_market_dim d
               LEFT JOIN LATERAL (
                   SELECT block_number, block_hash, block_time FROM flex_market_snapshots
                   WHERE chain_id = d.chain_id AND market_address = d.market_address
                   ORDER BY sampled_hour DESC LIMIT 1
               ) s ON TRUE
               WHERE d.chain_id = 1 AND d.market_address = %s""",
            (market_address,),
        )
        row = cur.fetchone()
        if row is None:
            raise HTTPException(404, "Flex market not found")
        pool = CURVE_PEG_POOLS.get((row["collateral_token_address"], row["borrow_token_address"]))
        if pool is None or row["block_number"] is None:
            return None
        cur.execute(
            """
            WITH ranked AS (
                SELECT block_number, block_time,
                       ROW_NUMBER() OVER (
                           PARTITION BY date_trunc('day', sampled_hour)
                           ORDER BY sampled_hour DESC
                       ) AS rank
                FROM flex_market_snapshots
                WHERE chain_id = 1 AND market_address = %s AND sampled_hour >= %s
            )
            SELECT block_number, block_time FROM ranked WHERE rank = 1 ORDER BY block_time ASC
            """,
            (market_address, since),
        )
        daily_blocks = list(cur.fetchall())

    asset, address, index = pool
    block = int(row["block_number"])
    arg = f"{index:064x}{1 - index:064x}{10**18:064x}"
    try:
        archive = Archive()
        archive.deadline = time.monotonic() + 10
        archive.bind(block, row["block_hash"])
        # get_dy(int128,int128,uint256) on one 18-decimal token, quoted in six-decimal USDC.
        quote = archive.uint(address, block, "curve_get_dy", arg)
        if quote <= 0:
            raise CoverageError("Pool quote is unavailable.")
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(503, "Curve quote is temporarily unavailable.") from exc

    history: list[dict[str, object]] = []
    if daily_blocks:
        try:
            archive.warm([
                ("eth_call", [{"to": address, "data": SELECTORS["curve_get_dy"] + arg}, hex(int(item["block_number"]))])
                for item in daily_blocks
                if int(item["block_number"]) != block
            ])
        except (CoverageError, KeyError, TypeError, ValueError):
            pass
        for item in daily_blocks:
            b = int(item["block_number"])
            try:
                q = quote if b == block else archive.uint(address, b, "curve_get_dy", arg)
                if q > 0:
                    history.append({
                        "block_number": b,
                        "block_time": _utc_iso(item["block_time"]),
                        "usdc_per_token": q / 10**6,
                    })
            except (CoverageError, KeyError, TypeError, ValueError):
                continue
    stats = None
    if history:
        vals = [float(p["usdc_per_token"]) for p in history]
        min_v, max_v = min(vals), max(vals)
        stats = {
            "min_30d": min_v,
            "max_30d": max_v,
            "avg_30d": sum(vals) / len(vals),
            "max_drop_30d": max(0.0, 1.0 - min_v),
            "points": len(vals),
        }
    return {
        "asset_symbol": asset,
        "usdc_per_token": quote / 10**6,
        "pool_address": address,
        "block_number": block,
        "block_time": _utc_iso(row["block_time"]),
        "history": history,
        "stats": stats,
    }
