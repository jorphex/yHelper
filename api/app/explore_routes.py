from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Query
from psycopg.rows import dict_row

from app.analytics_service import (
    BOUNDED_MOMENTUM_SQL,
    BOUNDED_REALIZED_APY_SQL,
    _changes_base_cte,
    _composition_query,
)
from app.common import (
    _aggregate_tvl_sql,
    _kong_source_freshness,
    _locked_yvusd_filter_sql,
    _market_filter_sql,
    _market_group_sql,
    _rank_gate_filter_sql,
    _resolve_universe_gate,
    _user_visible_filter_sql,
)
from app.config import APY_MAX, APY_MIN
from app.db import connect
from app.models import ChangesResponse, CompositionResponse, DiscoverResponse

router = APIRouter()
WINDOW_SECONDS = {"24h": 86400, "7d": 7 * 86400, "30d": 30 * 86400}


@router.get("/api/discover", response_model=DiscoverResponse)
def discover(
    limit: int = Query(default=50, ge=1, le=250),
    offset: int = Query(default=0, ge=0),
    chain_id: int | None = Query(default=None),
    token_symbol: str | None = Query(default=None, min_length=1, max_length=64),
    market: Literal["all", "stablecoins", "eth", "bitcoin", "other"] = "all",
    universe: Literal["core", "extended", "raw"] = "core",
    min_tvl_usd: float | None = Query(default=None, ge=0.0),
    min_points: int | None = Query(default=None, ge=0),
    max_vaults: int | None = Query(default=None, ge=0),
    sort_by: Literal["tvl", "est_apy", "apy_30d", "momentum"] = "tvl",
    direction: Literal["asc", "desc"] = "desc",
) -> dict[str, object]:
    min_tvl_usd, min_points, max_vaults = _resolve_universe_gate(
        universe, min_tvl_usd=min_tvl_usd, min_points=min_points, max_vaults=max_vaults
    )
    token_symbol = (token_symbol or "").strip().upper() or None
    realized_apy_sql = BOUNDED_REALIZED_APY_SQL
    momentum_sql = BOUNDED_MOMENTUM_SQL
    locked_sql = _locked_yvusd_filter_sql("d")
    sort_sql = {
        "tvl": "COALESCE(d.tvl_usd, 0.0)",
        "est_apy": "d.est_apy",
        "apy_30d": realized_apy_sql,
        "momentum": momentum_sql,
    }[sort_by]
    order_sql = "ASC NULLS FIRST" if direction == "asc" else "DESC NULLS LAST"
    base_filters = [
        _user_visible_filter_sql("d", include_retired=False, include_locked=True),
        "COALESCE(d.tvl_usd, 0) >= %(min_tvl_usd)s",
        _market_filter_sql("d"),
    ]
    params: dict[str, object] = {
        "min_tvl_usd": min_tvl_usd,
        "min_points": min_points,
        "limit": limit,
        "offset": offset,
        "market": market,
    }
    if token_symbol:
        base_filters.append("LOWER(COALESCE(d.token_symbol, '')) = LOWER(%(token_symbol)s)")
        params["token_symbol"] = token_symbol
    rank_filter = _rank_gate_filter_sql("d", max_vaults=max_vaults, include_locked=True)
    if rank_filter:
        base_filters.append(rank_filter)
        params["max_vaults"] = max_vaults
    base_where = " AND ".join(base_filters)
    eligible_where = f"{base_where} AND (COALESCE(m.points_count, 0) >= %(min_points)s OR {locked_sql})"
    selected_where = eligible_where
    # Locked shares are already assets of the parent vault. Show the option,
    # without counting those assets twice in aggregate TVL or yield weights.
    owned_tvl = _aggregate_tvl_sql("d")
    selected_chain_cond = "d.chain_id = %(chain_id)s" if chain_id is not None else "TRUE"
    if chain_id is not None:
        selected_where += " AND d.chain_id = %(chain_id)s"
        params["chain_id"] = chain_id

    with connect(row_factory=dict_row) as conn, conn.cursor() as cur:
        cur.execute(
            f"""
            WITH base AS (
                SELECT
                    d.chain_id,
                    COALESCE(d.tvl_usd, 0.0) AS raw_tvl_usd,
                    {owned_tvl} AS owned_tvl_usd,
                    m.apy_30d AS raw_apy_30d,
                    {realized_apy_sql} AS realized_apy_30d,
                    (COALESCE(m.points_count, 0) >= %(min_points)s) AS has_points,
                    (COALESCE(m.points_count, 0) >= %(min_points)s OR {locked_sql}) AS is_eligible,
                    ((COALESCE(m.points_count, 0) >= %(min_points)s OR {locked_sql}) AND {selected_chain_cond}) AS is_selected
                FROM vault_dim d
                LEFT JOIN vault_metrics_latest m
                  ON m.chain_id = d.chain_id AND m.vault_address = d.vault_address
                WHERE {base_where}
            )
            SELECT
                GROUPING(chain_id) AS grp,
                chain_id,
                COUNT(*) AS visible_vaults,
                COUNT(*) FILTER (WHERE realized_apy_30d IS NOT NULL AND has_points) AS with_realized_apy,
                COUNT(*) FILTER (WHERE realized_apy_30d IS NULL OR NOT has_points) AS without_realized_apy,
                COUNT(*) FILTER (WHERE is_eligible) AS eligible_vaults,
                SUM(raw_tvl_usd) FILTER (WHERE is_eligible) AS eligible_raw_tvl_usd,
                COUNT(*) FILTER (WHERE is_selected) AS vaults,
                SUM(owned_tvl_usd) FILTER (WHERE is_selected) AS total_tvl_usd,
                MAX(realized_apy_30d) FILTER (WHERE is_selected) AS best_realized_apy_30d,
                MIN(realized_apy_30d) FILTER (WHERE is_selected) AS worst_realized_apy_30d,
                MAX(realized_apy_30d) FILTER (WHERE is_selected) - MIN(realized_apy_30d) FILTER (WHERE is_selected) AS realized_spread_30d,
                CASE
                    WHEN SUM(owned_tvl_usd) FILTER (WHERE is_selected AND raw_apy_30d IS NOT NULL) > 0
                    THEN SUM(owned_tvl_usd * realized_apy_30d)
                         FILTER (WHERE is_selected AND raw_apy_30d IS NOT NULL)
                         / SUM(owned_tvl_usd) FILTER (WHERE is_selected AND raw_apy_30d IS NOT NULL)
                    ELSE NULL
                END AS tvl_weighted_realized_apy_30d
            FROM base
            GROUP BY GROUPING SETS ((), (chain_id))
            """,
            params,
        )
        coverage: dict[str, object] = {}
        summary: dict[str, object] = {}
        chain_rows: list[tuple[float, int, int]] = []
        for row in cur.fetchall():
            if row["grp"] == 1:
                coverage = {
                    "visible_vaults": row["visible_vaults"],
                    "with_realized_apy": row["with_realized_apy"],
                    "without_realized_apy": row["without_realized_apy"],
                }
                summary = {
                    "vaults": row["vaults"],
                    "total_tvl_usd": row["total_tvl_usd"],
                    "best_realized_apy_30d": row["best_realized_apy_30d"],
                    "worst_realized_apy_30d": row["worst_realized_apy_30d"],
                    "realized_spread_30d": row["realized_spread_30d"],
                    "tvl_weighted_realized_apy_30d": row["tvl_weighted_realized_apy_30d"],
                }
            elif int(row["eligible_vaults"] or 0) > 0:
                chain_rows.append((float(row["eligible_raw_tvl_usd"] or 0.0), int(row["chain_id"]), int(row["eligible_vaults"])))
        chain_rows.sort(key=lambda item: (-item[0], item[1]))
        chains = [{"chain_id": cid, "vaults": count} for _, cid, count in chain_rows]
        total = int(summary.get("vaults", 0) or 0)
        cur.execute(
            f"""
            SELECT
                d.vault_address,
                d.chain_id,
                d.symbol,
                d.token_symbol,
                {_market_group_sql("d")} AS market,
                d.tvl_usd,
                {owned_tvl} AS aggregate_tvl_usd,
                d.est_apy,
                {realized_apy_sql} AS realized_apy_30d,
                {momentum_sql} AS momentum_7d_30d
            FROM vault_dim d
            LEFT JOIN vault_metrics_latest m
              ON m.chain_id = d.chain_id AND m.vault_address = d.vault_address
            WHERE {selected_where}
            ORDER BY {sort_sql} {order_sql}, d.tvl_usd DESC, d.chain_id, d.vault_address
            LIMIT %(limit)s OFFSET %(offset)s
            """,
            params,
        )
        rows = cur.fetchall()
        source_freshness = _kong_source_freshness(cur)

    visible = int(coverage.get("visible_vaults") or 0)
    covered = int(coverage.get("with_realized_apy") or 0)
    return {
        "source_freshness": source_freshness,
        "filters": {
            "universe": universe,
            "market": market,
            "chain_id": chain_id,
            "token_symbol": token_symbol,
            "min_tvl_usd": min_tvl_usd,
            "min_points": min_points,
            "max_vaults": max_vaults,
            "sort_by": sort_by,
            "direction": direction,
        },
        "realized_apy_policy": {"kind": "bounded", "min": APY_MIN, "max": APY_MAX},
        "pagination": {"limit": limit, "offset": offset, "total": total},
        "summary": summary,
        "coverage": {
            "visible_vaults": visible,
            "with_realized_apy": covered,
            "coverage_ratio": covered / visible if visible else None,
            "without_realized_apy": int(coverage.get("without_realized_apy") or 0),
        },
        "facets": {"chains": chains},
        "rows": rows,
    }


@router.get("/api/composition", response_model=CompositionResponse)
def composition(
    universe: Literal["core", "extended", "raw"] = "core",
    market: Literal["all", "stablecoins", "eth", "bitcoin", "other"] = "all",
    min_tvl_usd: float | None = Query(default=None, ge=0.0),
    min_points: int | None = Query(default=None, ge=0),
    max_vaults: int | None = Query(default=None, ge=0),
    top_n: int = Query(default=12, ge=3, le=50),
) -> dict[str, object]:
    min_tvl_usd, min_points, max_vaults = _resolve_universe_gate(
        universe, min_tvl_usd=min_tvl_usd, min_points=min_points, max_vaults=max_vaults
    )
    params: dict[str, object] = {
        "min_tvl_usd": min_tvl_usd,
        "min_points": min_points,
        "top_n": top_n,
        "market": market,
    }
    if max_vaults is not None:
        params["max_vaults"] = max_vaults
    with connect(row_factory=dict_row) as conn, conn.cursor() as cur:
        cur.execute(_composition_query(max_vaults=max_vaults), params)
        total, *groups = cur.fetchall()
        source_freshness = _kong_source_freshness(cur)

    total_tvl = total["tvl_usd"]
    sections: dict[str, list[dict]] = {"chains": [], "categories": [], "tokens": []}
    keys = {"chains": "chain_id", "categories": "category", "tokens": "token_symbol"}
    for row in groups:
        section = row["section"]
        key = keys[section]
        sections[section].append({
            key: row[key],
            "vaults": row["vaults"],
            "tvl_usd": row["tvl_usd"],
            # Preserve positive zero in the share when source TVL is -0.0.
            "share_tvl": (row["tvl_usd"] or 0.0) / total_tvl if total_tvl else None,
        })
    return {
        "source_freshness": source_freshness,
        "filters": {
            "universe": universe,
            "market": market,
            "min_tvl_usd": min_tvl_usd,
            "min_points": min_points,
            "max_vaults": max_vaults,
        },
        "summary": {"vaults": total["vaults"], "total_tvl_usd": total_tvl},
        **sections,
    }


@router.get("/api/changes", response_model=ChangesResponse)
def changes(
    window: Literal["24h", "7d", "30d"] = "7d",
    stale_threshold: Literal["auto", "24h", "7d", "30d"] = "auto",
    limit: int = Query(default=20, ge=1, le=80),
    universe: Literal["core", "extended", "raw"] = "core",
    market: Literal["all", "stablecoins", "eth", "bitcoin", "other"] = "all",
    min_tvl_usd: float | None = Query(default=None, ge=0.0),
    min_points: int | None = Query(default=None, ge=0),
    max_vaults: int | None = Query(default=None, ge=0),
) -> dict[str, object]:
    min_tvl_usd, min_points, max_vaults = _resolve_universe_gate(
        universe, min_tvl_usd=min_tvl_usd, min_points=min_points, max_vaults=max_vaults
    )
    window_seconds = WINDOW_SECONDS[window]
    threshold_seconds = 2 * window_seconds if stale_threshold == "auto" else WINDOW_SECONDS[stale_threshold]
    params: dict[str, object] = {
        "window_sec": window_seconds,
        "min_tvl_usd": min_tvl_usd,
        "min_points": min_points,
        "apy_min": APY_MIN,
        "apy_max": APY_MAX,
        "now_epoch": int(datetime.now(UTC).timestamp()),
        "market": market,
    }
    if max_vaults is not None:
        params["max_vaults"] = max_vaults
    base_cte = _changes_base_cte(max_vaults=max_vaults, filter_market=True)

    with connect(row_factory=dict_row) as conn, conn.cursor() as cur:
        cur.execute(
            base_cte
            + """
            SELECT
                n.vault_address,
                n.chain_id,
                n.symbol,
                n.token_symbol,
                n.tvl_usd,
                n.aggregate_tvl_usd,
                n.est_apy,
                n.realized_apy_window,
                n.realized_apy_prev_window,
                n.age_seconds
            FROM normalized n
            """,
            params,
        )
        all_rows = cur.fetchall()
        source_freshness = _kong_source_freshness(cur)

    risers_all: list[dict[str, object]] = []
    fallers_all: list[dict[str, object]] = []
    flat_vaults = 0
    tracked_tvl = 0.0
    riser_tvl = 0.0
    faller_tvl = 0.0
    weighted_delta_num = 0.0
    newest_age: int | None = None
    stale = 0
    tracked = 0
    for row in all_rows:
        if row["realized_apy_window"] is None or row["realized_apy_prev_window"] is None:
            continue
        tracked += 1
        agg_tvl = float(row["aggregate_tvl_usd"] or 0.0)
        delta = float(row["realized_apy_window"]) - float(row["realized_apy_prev_window"])
        tracked_tvl += agg_tvl
        weighted_delta_num += agg_tvl * delta
        age = row["age_seconds"]
        if age is not None:
            if newest_age is None or age < newest_age:
                newest_age = age
            if age > threshold_seconds:
                stale += 1
        if delta > 0:
            riser_tvl += agg_tvl
            risers_all.append({**row, "delta_apy": delta})
        elif delta < 0:
            faller_tvl += agg_tvl
            fallers_all.append({**row, "delta_apy": delta})
        else:
            flat_vaults += 1

    risers_all.sort(
        key=lambda r: (-float(r["delta_apy"]), -float(r["tvl_usd"] or 0.0), int(r["chain_id"]), str(r["vault_address"]))
    )
    fallers_all.sort(
        key=lambda r: (float(r["delta_apy"]), -float(r["tvl_usd"] or 0.0), int(r["chain_id"]), str(r["vault_address"]))
    )
    summary = {
        "vaults_eligible": len(all_rows),
        "vaults_with_change": tracked,
        "tracked_tvl_usd": tracked_tvl if tracked else None,
        "riser_vaults": len(risers_all),
        "faller_vaults": len(fallers_all),
        "flat_vaults": flat_vaults,
        "riser_tvl_usd": riser_tvl if risers_all else None,
        "faller_tvl_usd": faller_tvl if fallers_all else None,
        "tvl_weighted_delta": (weighted_delta_num / tracked_tvl) if tracked_tvl > 0 else None,
    }
    return {
        "source_freshness": source_freshness,
        "window": {"name": window, "stale_after_seconds": threshold_seconds},
        "realized_apy_policy": {"kind": "bounded", "min": APY_MIN, "max": APY_MAX},
        "summary": summary,
        "freshness": {
            "newest_comparison_age_seconds": newest_age,
            "current_comparisons": max(0, tracked - stale),
            "tracked_comparisons": tracked,
        },
        "movers": {
            "risers": risers_all[:limit],
            "fallers": fallers_all[:limit],
        },
    }
