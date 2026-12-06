from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query
from psycopg.rows import dict_row

from app.analytics_service import BOUNDED_MOMENTUM_SQL, BOUNDED_REALIZED_APY_SQL
from app.common import (
    _aggregate_tvl_sql,
    _locked_yvusd_filter_sql,
    _rank_gate_filter_sql,
    _resolve_universe_gate,
    _user_visible_filter_sql,
)
from app.config import APY_MAX, APY_MIN
from app.db import connect
from app.models import AssetVaultsResponse

router = APIRouter()


@router.get(
    "/api/assets/{token_symbol:path}/vaults",
    response_model=AssetVaultsResponse,
    deprecated=True,
    summary="List exact-symbol vaults (deprecated)",
    description=(
        "Compatibility endpoint for existing ySupport clients. New consumers should use "
        "GET /api/discover?token_symbol={symbol}, which is the canonical vault discovery contract."
    ),
)
def asset_vaults(
    token_symbol: str,
    universe: Literal["core", "extended", "raw"] = "core",
    min_tvl_usd: float | None = Query(default=None, ge=0.0),
    min_points: int | None = Query(default=None, ge=0),
    max_vaults: int | None = Query(default=None, ge=0),
    limit: int = Query(default=150, ge=1, le=500),
) -> dict[str, object]:
    min_tvl_usd, min_points, max_vaults = _resolve_universe_gate(
        universe, min_tvl_usd=min_tvl_usd, min_points=min_points, max_vaults=max_vaults
    )
    rank_filter = _rank_gate_filter_sql("d", max_vaults=max_vaults, include_locked=True)
    rank_clause = f"AND {rank_filter}" if rank_filter else ""
    params: dict[str, object] = {
        "token_symbol": token_symbol.strip(),
        "min_tvl_usd": min_tvl_usd,
        "min_points": min_points,
    }
    if max_vaults is not None:
        params["max_vaults"] = max_vaults
    filtered_cte = f"""
        WITH filtered AS (
            SELECT
                d.vault_address,
                d.chain_id,
                d.symbol,
                d.tvl_usd,
                {_aggregate_tvl_sql("d")} AS aggregate_tvl_usd,
                d.est_apy,
                {BOUNDED_REALIZED_APY_SQL} AS realized_apy_30d,
                {BOUNDED_MOMENTUM_SQL} AS momentum_7d_30d
            FROM vault_dim d
            LEFT JOIN vault_metrics_latest m
              ON m.chain_id = d.chain_id AND m.vault_address = d.vault_address
            WHERE {_user_visible_filter_sql("d", include_retired=False, include_locked=True)}
              AND LOWER(COALESCE(d.token_symbol, '')) = LOWER(%(token_symbol)s)
              AND COALESCE(d.tvl_usd, 0.0) >= %(min_tvl_usd)s
              AND (COALESCE(m.points_count, 0) >= %(min_points)s OR {_locked_yvusd_filter_sql("d")})
              {rank_clause}
        )
    """
    with connect(row_factory=dict_row) as conn, conn.cursor() as cur:
        cur.execute(
            filtered_cte
            + """
            SELECT vault_address, chain_id, symbol, tvl_usd, aggregate_tvl_usd, est_apy,
                   realized_apy_30d, momentum_7d_30d
            FROM filtered
            ORDER BY realized_apy_30d DESC NULLS LAST, tvl_usd DESC
            """,
            params,
        )
        all_rows = cur.fetchall()

    apys = [float(r["realized_apy_30d"]) for r in all_rows if r["realized_apy_30d"] is not None]
    best_apy = max(apys) if apys else None
    worst_apy = min(apys) if apys else None
    weighted_den = sum(float(r["aggregate_tvl_usd"] or 0.0) for r in all_rows if r["realized_apy_30d"] is not None)
    weighted_num = sum(
        float(r["aggregate_tvl_usd"] or 0.0) * float(r["realized_apy_30d"])
        for r in all_rows
        if r["realized_apy_30d"] is not None
    )
    summary = {
        "vaults": len(all_rows),
        "chains": len({r["chain_id"] for r in all_rows}),
        "total_tvl_usd": sum(float(r["aggregate_tvl_usd"] or 0.0) for r in all_rows),
        "best_realized_apy_30d": best_apy,
        "worst_realized_apy_30d": worst_apy,
        "realized_spread_30d": (best_apy - worst_apy) if (best_apy is not None and worst_apy is not None) else None,
        "weighted_realized_apy_30d": (weighted_num / weighted_den) if weighted_den > 0 else None,
    }
    return {
        "token_symbol": token_symbol.upper(),
        "identity": "exact_token_symbol",
        "filters": {
            "universe": universe,
            "min_tvl_usd": min_tvl_usd,
            "min_points": min_points,
            "max_vaults": max_vaults,
        },
        "realized_apy_policy": {"kind": "bounded", "min": APY_MIN, "max": APY_MAX},
        "summary": summary,
        "rows": all_rows[:limit],
    }
