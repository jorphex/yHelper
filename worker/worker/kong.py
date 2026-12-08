from __future__ import annotations

import json
import logging
import time
from datetime import UTC, date, datetime, timedelta

import psycopg

from .config import (
    DB_CLEANUP_ENABLED,
    DB_CLEANUP_MIN_INTERVAL_SEC,
    HARVEST_RETENTION_DAYS,
    INGESTION_RUN_RETENTION_DAYS,
    JOB_KONG_PPS,
    JOB_KONG_SNAPSHOT,
    KONG_GQL_URL,
    KONG_MAX_VAULTS,
    KONG_MIN_TVL_USD,
    KONG_PPS_ANCHOR_SLACK_DAYS,
    KONG_PPS_LIMIT,
    KONG_PPS_LOOKBACK_DAYS,
    KONG_PPS_QUERY,
    KONG_REST_VAULTS_URL,
    KONG_SLEEP_BETWEEN_REQ_MS,
    KONG_TIMEOUT_SEC,
    LOCKED_YVUSD_ADDRESS,
    PPS_RETENTION_DAYS,
    PRODUCT_ACTIVITY_RETENTION_DAYS,
    STYFI_EPOCH_LENGTH_SEC,
    STYFI_EPOCH_LOOKBACK,
    STYFI_RETENTION_DAYS,
    STYFI_SNAPSHOT_RETENTION_DAYS,
    UPSERT_SQL,
    YVUSD_ADDRESS,
)
from .db_state import _assert_snapshot_size_guard, _complete_run, _insert_run
from .eth import _first_present, _normalize_vault, _to_int_or_none
from .http import request

LAST_CLEANUP_AT: datetime | None = None
# A restart repairs history once; later ticks fetch a small overlapping tail.
PPS_REPAIRS: dict[tuple[int, str], tuple[date, int]] = {}


def _fetch_kong_snapshot() -> tuple[list[dict], dict[str, object]]:
    response = request(
        "GET",
        KONG_REST_VAULTS_URL,
        timeout=KONG_TIMEOUT_SEC,
        headers={"Accept": "application/json", "User-Agent": "yHelper/0.1"},
    )
    payload = response.json()
    if not isinstance(payload, list):
        raise ValueError("Kong REST vault response is not a list")
    vaults = [vault for vault in payload if isinstance(vault, dict)]
    if len(vaults) != len(payload):
        raise ValueError("Kong REST vault response contains non-object records")
    return vaults, {
        "refreshed_at": response.headers.get("X-Last-Refresh"),
        "fetched_at": datetime.now(UTC).isoformat(),
    }


def _normalize_kong_snapshot(vaults: list[dict]) -> list[dict]:
    rows_by_identity: dict[tuple[int, str], dict] = {}
    numeric_failures = {"tvl_usd": 0, "est_apy": 0}
    for vault in vaults:
        raw_address = _first_present(vault, ("address", "vaultAddress", "vault_address"))
        vault_address = str(raw_address or "").strip().lower()
        raw_chain_id = _first_present(vault, ("chainID", "chainId", "chain_id"))
        chain_id = _to_int_or_none(raw_chain_id)
        if not vault_address or not chain_id:
            raise ValueError("Kong REST record is missing a valid chain ID or vault address")
        if str(vault.get("origin") or "") != "yearn":
            raise ValueError(f"Kong REST record has unexpected origin for {chain_id}:{vault_address}")
        if not isinstance(vault.get("isHidden"), bool) or not isinstance(vault.get("isRetired"), bool):
            raise ValueError(f"Kong REST record is missing lifecycle flags for {chain_id}:{vault_address}")
        inclusion = vault.get("inclusion")
        if not isinstance(inclusion, dict):
            raise ValueError(f"Kong REST record has invalid inclusion metadata for {chain_id}:{vault_address}")
        if "isYearn" in inclusion and not isinstance(inclusion.get("isYearn"), bool):
            raise ValueError(f"Kong REST record has invalid inclusion.isYearn for {chain_id}:{vault_address}")
        row, parse_failures = _normalize_vault(vault, vault_address=vault_address, chain_id=chain_id)
        for field in parse_failures:
            numeric_failures[field] += 1
        identity = (chain_id, vault_address)
        if identity in rows_by_identity:
            raise ValueError(f"Kong REST snapshot contains duplicate identity {chain_id}:{vault_address}")
        rows_by_identity[identity] = row

    rows = list(rows_by_identity.values())
    if any(numeric_failures.values()):
        raise ValueError(
            "Kong REST snapshot contains malformed numeric values "
            f"(tvl_usd={numeric_failures['tvl_usd']}, est_apy={numeric_failures['est_apy']})"
        )
    if not rows:
        raise ValueError("Kong REST snapshot contains no vaults")
    return rows


def _store_snapshot(conn: psycopg.Connection, vaults: list[dict]) -> int:
    rows = _normalize_kong_snapshot(vaults)
    _assert_snapshot_size_guard(
        conn,
        normalized_count=len(rows),
        payload_count=len(vaults),
        skipped_missing_identity=0,
    )

    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE vault_dim SET active = FALSE
                   WHERE active AND NOT EXISTS (
                       SELECT 1 FROM unnest(%s::integer[], %s::text[]) AS incoming(chain_id, address)
                       WHERE incoming.chain_id = vault_dim.chain_id AND incoming.address = vault_dim.vault_address
                   )""",
                ([row["chain_id"] for row in rows], [row["vault_address"] for row in rows]),
            )
            cur.executemany(UPSERT_SQL, rows)

    return len(rows)


def _select_kong_vaults(conn: psycopg.Connection) -> list[tuple[int, str]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT chain_id, vault_address
            FROM vault_dim
            WHERE active = TRUE AND tvl_usd >= %s
            ORDER BY tvl_usd DESC NULLS LAST, chain_id, vault_address
            LIMIT %s
            """,
            (KONG_MIN_TVL_USD, KONG_MAX_VAULTS),
        )
        return [(int(row[0]), str(row[1])) for row in cur.fetchall()]


def _utc_midnight_epoch_days_ago(days_ago: int) -> int:
    safe_days = max(0, days_ago)
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return int((midnight - timedelta(days=safe_days)).timestamp())


def _fetch_kong_series(
    *,
    chain_id: int,
    vault_address: str,
    limit: int | None,
    timestamp: int | None,
) -> list[tuple[int, float]]:
    variables = {
        "label": "pps",
        "chainId": chain_id,
        "address": vault_address,
        "component": "raw",
        "limit": limit,
        "timestamp": timestamp,
    }
    response = request(
        "POST",
        KONG_GQL_URL,
        json={"query": KONG_PPS_QUERY, "variables": variables},
        timeout=KONG_TIMEOUT_SEC,
    )
    payload = response.json()
    if payload.get("errors"):
        raise ValueError(f"Kong errors: {payload['errors']}")
    timeseries = (payload.get("data") or {}).get("timeseries") or []
    out: list[tuple[int, float]] = []
    for point in timeseries:
        try:
            t = int(point.get("time"))
            v = float(point.get("value"))
        except (TypeError, ValueError):
            continue
        out.append((t, v))
    out.sort(key=lambda x: x[0])
    return out


def _fetch_kong_pps(chain_id: int, vault_address: str) -> list[tuple[int, float]]:
    target_lookback_days = max(0, KONG_PPS_LOOKBACK_DAYS)
    candidate_days: list[int] = [target_lookback_days]
    for delta in range(1, KONG_PPS_ANCHOR_SLACK_DAYS + 1):
        candidate_days.append(target_lookback_days + delta)
        candidate_days.append(max(0, target_lookback_days - delta))
    unique_days: list[int] = []
    for value in candidate_days:
        if value not in unique_days:
            unique_days.append(value)

    best_partial: list[tuple[int, float]] = []
    for days_ago in unique_days:
        points = _fetch_kong_series(
            chain_id=chain_id,
            vault_address=vault_address,
            limit=KONG_PPS_LIMIT,
            timestamp=_utc_midnight_epoch_days_ago(days_ago),
        )
        if len(points) >= 2:
            return points
        if len(points) > len(best_partial):
            best_partial = points

    # Fallback path: pull full history if anchored snapshots did not return enough points.
    points = _fetch_kong_series(chain_id=chain_id, vault_address=vault_address, limit=None, timestamp=None)
    if points:
        trimmed = points[-KONG_PPS_LIMIT:] if KONG_PPS_LIMIT > 0 else points
        if len(trimmed) >= len(best_partial):
            return trimmed
    return best_partial


def _upsert_pps_rows(
    conn: psycopg.Connection,
    rows: list[dict[str, object]],
    *,
    commit: bool = True,
) -> int:
    if not rows:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO pps_timeseries (vault_address, chain_id, ts, pps_raw, fetched_at)
            VALUES (%(vault_address)s, %(chain_id)s, %(ts)s, %(pps_raw)s, NOW())
            ON CONFLICT (chain_id, vault_address, ts) DO UPDATE SET
                pps_raw = EXCLUDED.pps_raw,
                fetched_at = NOW()
            WHERE pps_timeseries.pps_raw IS DISTINCT FROM EXCLUDED.pps_raw
            """,
            rows,
        )
        changed = cur.rowcount
    if commit:
        conn.commit()
    return changed


def _upsert_pps_points(conn: psycopg.Connection, chain_id: int, vault_address: str, points: list[tuple[int, float]]) -> int:
    if not points:
        return 0
    rows = [
        {
            "vault_address": vault_address,
            "chain_id": chain_id,
            "ts": t,
            "pps_raw": v,
        }
        for t, v in points
    ]
    return _upsert_pps_rows(conn, rows, commit=True)


def _load_stored_pps(
    conn: psycopg.Connection,
    keys: list[tuple[int, str]],
) -> dict[tuple[int, str], list[tuple[int, float]]]:
    if not keys:
        return {}
    chain_ids = [chain_id for chain_id, _ in keys]
    addresses = [address for _, address in keys]
    stored: dict[tuple[int, str], list[tuple[int, float]]] = {}
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT r.chain_id, r.vault_address, p.ts, p.pps_raw
            FROM (
                SELECT DISTINCT chain_id, vault_address
                FROM unnest(%s::integer[], %s::text[]) AS t(chain_id, vault_address)
            ) r
            JOIN LATERAL (
                SELECT ts, pps_raw
                FROM pps_timeseries
                WHERE chain_id = r.chain_id AND vault_address = r.vault_address
                ORDER BY ts DESC
                LIMIT %s
            ) p ON TRUE
            """,
            (chain_ids, addresses, KONG_PPS_LIMIT),
        )
        for chain_id, address, ts, value in cur.fetchall():
            stored.setdefault((int(chain_id), str(address)), []).append((int(ts), float(value)))
    return stored


def _fetch_pps_for_target(
    chain_id: int,
    address: str,
    stored: list[tuple[int, float]],
    today: date,
) -> tuple[list[tuple[int, float]], list[dict[str, object]], tuple[date, int] | None]:
    repaired, count = PPS_REPAIRS.get((chain_id, address), (None, 0))
    full = repaired != today or len(stored) < min(2, count)
    points = (
        _fetch_kong_pps(chain_id, address)
        if full
        else _fetch_kong_series(
            chain_id=chain_id,
            vault_address=address,
            limit=KONG_PPS_LIMIT,
            timestamp=_utc_midnight_epoch_days_ago(2),
        )
    )
    stored_map = dict(stored)
    pending_rows = [
        {
            "vault_address": address,
            "chain_id": chain_id,
            "ts": t,
            "pps_raw": v,
        }
        for t, v in points
        if stored_map.get(t) != v
    ]
    repair_entry = (today, len(points)) if full else None
    # Retain long-window anchors and let new/corrected upstream points win.
    stored_map.update(points)
    return sorted(stored_map.items())[-KONG_PPS_LIMIT:], pending_rows, repair_entry


def _apy_for_window(points: list[tuple[int, float]], days: int) -> float | None:
    if len(points) < 2:
        return None
    latest_t, latest_v = points[-1]
    if latest_v <= 0:
        return None
    target_t = latest_t - days * 86400
    base_t, base_v = points[0]
    for t, v in points:
        if t >= target_t and v > 0:
            base_t, base_v = t, v
            break
    if base_v <= 0 or latest_v <= 0 or latest_t <= base_t:
        return None
    window_days = (latest_t - base_t) / 86400
    if window_days < 1:
        return None
    ratio = latest_v / base_v
    if ratio <= 0:
        return None
    return ratio ** (365 / window_days) - 1


def _compute_metrics(chain_id: int, vault_address: str, points: list[tuple[int, float]]) -> dict | None:
    if not points and (chain_id != 1 or vault_address != LOCKED_YVUSD_ADDRESS):
        return None
    apy_7d = _apy_for_window(points, 7)
    apy_30d = _apy_for_window(points, 30)
    apy_90d = _apy_for_window(points, 90)
    momentum = None
    if apy_7d is not None and apy_30d is not None:
        momentum = apy_7d - apy_30d
    return {
        "vault_address": vault_address,
        "chain_id": chain_id,
        "as_of": datetime.now(UTC),
        "points_count": len(points),
        "last_point_time": datetime.fromtimestamp(points[-1][0], tz=UTC) if points else None,
        "apy_7d": apy_7d,
        "apy_30d": apy_30d,
        "apy_90d": apy_90d,
        "momentum_7d_30d": momentum,
    }


def _upsert_metrics(
    conn: psycopg.Connection,
    rows: list[dict],
    *,
    commit: bool = True,
) -> int:
    if not rows:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO vault_metrics_latest (
                vault_address,
                chain_id,
                as_of,
                points_count,
                last_point_time,
                apy_7d,
                apy_30d,
                apy_90d,
                momentum_7d_30d
            ) VALUES (
                %(vault_address)s,
                %(chain_id)s,
                %(as_of)s,
                %(points_count)s,
                %(last_point_time)s,
                %(apy_7d)s,
                %(apy_30d)s,
                %(apy_90d)s,
                %(momentum_7d_30d)s
            )
            ON CONFLICT (chain_id, vault_address) DO UPDATE SET
                as_of = EXCLUDED.as_of,
                points_count = EXCLUDED.points_count,
                last_point_time = EXCLUDED.last_point_time,
                apy_7d = EXCLUDED.apy_7d,
                apy_30d = EXCLUDED.apy_30d,
                apy_90d = EXCLUDED.apy_90d,
                momentum_7d_30d = EXCLUDED.momentum_7d_30d
            WHERE vault_metrics_latest.points_count IS DISTINCT FROM EXCLUDED.points_count
               OR vault_metrics_latest.last_point_time IS DISTINCT FROM EXCLUDED.last_point_time
               OR vault_metrics_latest.apy_7d IS DISTINCT FROM EXCLUDED.apy_7d
               OR vault_metrics_latest.apy_30d IS DISTINCT FROM EXCLUDED.apy_30d
               OR vault_metrics_latest.apy_90d IS DISTINCT FROM EXCLUDED.apy_90d
               OR vault_metrics_latest.momentum_7d_30d IS DISTINCT FROM EXCLUDED.momentum_7d_30d
            """,
            rows,
        )
        changed = cur.rowcount
    if commit:
        conn.commit()
    return changed


def _cleanup_old_data(conn: psycopg.Connection) -> dict[str, int]:
    deleted_pps = 0
    deleted_runs = 0
    deleted_styfi_snapshots = 0
    deleted_styfi_epochs = 0
    deleted_product_interactions = 0
    deleted_vault_harvests = 0
    with conn.cursor() as cur:
        if PPS_RETENTION_DAYS > 0:
            cutoff_ts = int(
                (datetime.now(UTC) - timedelta(days=PPS_RETENTION_DAYS)).timestamp()
            )
            cur.execute("DELETE FROM pps_timeseries WHERE ts < %s", (cutoff_ts,))
            deleted_pps = cur.rowcount
        if STYFI_SNAPSHOT_RETENTION_DAYS > 0:
            cur.execute(
                "DELETE FROM styfi_snapshots WHERE observed_at < NOW() - (%s * INTERVAL '1 day')",
                (STYFI_SNAPSHOT_RETENTION_DAYS,),
            )
            deleted_styfi_snapshots = cur.rowcount
        if STYFI_RETENTION_DAYS > 0:
            cur.execute(
                "DELETE FROM styfi_epoch_stats WHERE epoch_start < NOW() - (%s * INTERVAL '1 day')",
                (
                    max(
                        STYFI_RETENTION_DAYS,
                        STYFI_EPOCH_LOOKBACK * STYFI_EPOCH_LENGTH_SEC // 86400 + 1,
                    ),
                ),
            )
            deleted_styfi_epochs = cur.rowcount
        if INGESTION_RUN_RETENTION_DAYS > 0:
            cur.execute(
                "DELETE FROM ingestion_runs WHERE started_at < NOW() - (%s * INTERVAL '1 day')",
                (INGESTION_RUN_RETENTION_DAYS,),
            )
            deleted_runs = cur.rowcount
        if PRODUCT_ACTIVITY_RETENTION_DAYS > 0:
            cur.execute(
                "DELETE FROM product_interactions WHERE block_time < NOW() - (%s * INTERVAL '1 day')",
                (PRODUCT_ACTIVITY_RETENTION_DAYS,),
            )
            deleted_product_interactions = cur.rowcount
        if HARVEST_RETENTION_DAYS > 0:
            cur.execute(
                "DELETE FROM vault_harvests WHERE block_time < NOW() - (%s * INTERVAL '1 day')",
                (HARVEST_RETENTION_DAYS,),
            )
            deleted_vault_harvests = cur.rowcount
        # Diagnostic payloads are disposable; event history and delivery identities are not.
        cur.execute("""DELETE FROM flex_reconciliations WHERE checked_at < NOW() - INTERVAL '30 days'
                       AND id <> (SELECT id FROM flex_reconciliations ORDER BY checked_at DESC, id DESC LIMIT 1)""")
        diagnostics = {"flex_reconciliations": cur.rowcount}
        cur.execute("""UPDATE notification_deliveries SET payload = '{}'::jsonb, last_error = NULL
                       WHERE status = 'sent' AND delivered_at < NOW() - INTERVAL '30 days'
                         AND (payload <> '{}'::jsonb OR last_error IS NOT NULL)""")
        diagnostics["sent_notification_payloads"] = cur.rowcount
        cur.execute("""DELETE FROM protocol_tvl_snapshots WHERE observed_at < NOW() - INTERVAL '30 days'
                       AND id <> (SELECT id FROM protocol_tvl_snapshots ORDER BY observed_at DESC, id DESC LIMIT 1)""")
        diagnostics["protocol_tvl_snapshots"] = cur.rowcount
    conn.commit()
    return {
        "pps_timeseries": deleted_pps,
        "styfi_snapshots": deleted_styfi_snapshots,
        "styfi_epoch_stats": deleted_styfi_epochs,
        "ingestion_runs": deleted_runs,
        "product_interactions": deleted_product_interactions,
        "vault_harvests": deleted_vault_harvests,
        **diagnostics,
    }


def _maybe_cleanup_old_data(conn: psycopg.Connection) -> None:
    global LAST_CLEANUP_AT
    if not DB_CLEANUP_ENABLED:
        return
    now = datetime.now(UTC)
    if LAST_CLEANUP_AT is not None:
        elapsed = max(0, int((now - LAST_CLEANUP_AT).total_seconds()))
        if elapsed < DB_CLEANUP_MIN_INTERVAL_SEC:
            return
    result = _cleanup_old_data(conn)
    LAST_CLEANUP_AT = now
    if any(value > 0 for value in result.values()):
        logging.info("DB cleanup changed rows: %s", result)
    else:
        logging.info("DB cleanup check completed; no rows removed")


def _run_kong_snapshot_ingestion(conn: psycopg.Connection) -> tuple[int, int]:
    started_at = datetime.now(UTC)
    run_id = _insert_run(conn, JOB_KONG_SNAPSHOT, started_at)
    try:
        vaults, source_freshness = _fetch_kong_snapshot()
        stored = _store_snapshot(conn, vaults)
        _complete_run(conn, run_id, "success", stored, json.dumps({"source_freshness": source_freshness}))
        logging.info("Kong vault snapshot success: stored %s vault records", stored)
        return run_id, stored
    except Exception as exc:
        _complete_run(conn, run_id, "failed", 0, json.dumps({"error": str(exc)}))
        logging.exception("Kong vault snapshot failed: %s", exc)
        return run_id, 0


def _run_kong_ingestion(conn: psycopg.Connection) -> tuple[int, int, int]:
    started_at = datetime.now(UTC)
    run_id = _insert_run(conn, JOB_KONG_PPS, started_at)
    pps_rows_stored = 0
    metrics_rows = 0
    errors: list[str] = []
    try:
        targets = _select_kong_vaults(conn)
        target_keys = set(targets)
        for key in list(PPS_REPAIRS):
            if key not in target_keys:
                PPS_REPAIRS.pop(key)
        if not targets:
            _complete_run(conn, run_id, "success", 0, json.dumps({"note": "no eligible vaults"}))
            return run_id, 0, 0
        preload_keys = list(targets)
        if (1, LOCKED_YVUSD_ADDRESS) in target_keys and (1, YVUSD_ADDRESS) not in target_keys:
            preload_keys.append((1, YVUSD_ADDRESS))
        stored_pps = _load_stored_pps(conn, preload_keys)
        # Release the read transaction before network calls.
        conn.commit()

        today = datetime.now(UTC).date()
        pending_pps_rows: list[dict[str, object]] = []
        pending_repairs: dict[tuple[int, str], tuple[date, int]] = {}
        merged_by_key: dict[tuple[int, str], list[tuple[int, float]]] = {}
        metric_payload: list[dict] = []
        locked_points = None
        for chain_id, vault_address in targets:
            try:
                points, pps_rows, repair_entry = _fetch_pps_for_target(
                    chain_id,
                    vault_address,
                    stored_pps.get((chain_id, vault_address), []),
                    today,
                )
                if repair_entry is not None:
                    pending_repairs[(chain_id, vault_address)] = repair_entry
                if not points:
                    continue
                pending_pps_rows.extend(pps_rows)
                merged_by_key[(chain_id, vault_address)] = points
                if chain_id == 1 and vault_address == LOCKED_YVUSD_ADDRESS:
                    locked_points = points
                    computed = None
                else:
                    computed = _compute_metrics(chain_id, vault_address, points)
                if computed:
                    metric_payload.append(computed)
            except Exception as exc:
                if len(errors) < 10:
                    errors.append(f"{chain_id}:{vault_address}:{exc}")
            if KONG_SLEEP_BETWEEN_REQ_MS > 0:
                time.sleep(KONG_SLEEP_BETWEEN_REQ_MS / 1000)
        if locked_points is not None:
            # Keep raw locker PPS intact; its realized return also earns parent PPS.
            # Run after all refreshes so target ordering cannot select stale parents.
            parent_points = merged_by_key.get(
                (1, YVUSD_ADDRESS),
                stored_pps.get((1, YVUSD_ADDRESS), []),
            )
            parent = {int(ts): float(value) for ts, value in parent_points if value > 0}
            combined = [(ts, value * parent[ts]) for ts, value in locked_points if ts in parent and value > 0]
            computed_locked = _compute_metrics(1, LOCKED_YVUSD_ADDRESS, combined)
            if computed_locked:
                metric_payload.append(computed_locked)
        if pending_pps_rows or metric_payload:
            with conn.transaction():
                pps_rows_stored = _upsert_pps_rows(conn, pending_pps_rows, commit=False)
                metrics_rows = _upsert_metrics(conn, metric_payload, commit=False)
        PPS_REPAIRS.update(pending_repairs)
        summary = {"targets": len(targets), "points": pps_rows_stored, "metrics": metrics_rows, "errors": errors}
        _complete_run(conn, run_id, "success", pps_rows_stored, json.dumps(summary))
        logging.info(
            "Kong ingestion success: targets=%s points=%s metrics=%s errors=%s",
            len(targets),
            pps_rows_stored,
            metrics_rows,
            len(errors),
        )
        return run_id, pps_rows_stored, metrics_rows
    except Exception as exc:
        _complete_run(conn, run_id, "failed", pps_rows_stored, json.dumps({"error": str(exc), "errors": errors}))
        logging.exception("Kong ingestion failed: %s", exc)
        return run_id, pps_rows_stored, metrics_rows
