from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime, timedelta

import psycopg
from psycopg.types.json import Json
from yhelper_shared.ylockers import MAX_YLOCKER_HISTORY_WEEKS, WEEK_SECONDS

from .config import (
    EVENT_TOPIC_REWARD_DEPOSITED,
    JOB_YLOCKER_REWARDS,
    YLOCKER_BACKFILL_DAYS,
    YLOCKER_BLOCK_SPAN,
    YLOCKER_CHAIN_ID,
    YLOCKER_PRODUCTS,
    YLOCKER_REPLAY_BLOCKS,
    YLOCKER_REWARD_TOKEN,
)
from .db_state import _complete_run, _insert_run
from .eth import (
    _eth_call_uint_for_chain,
    _eth_finalized_block_for_chain,
    _eth_get_block_for_chain,
    _eth_get_logs_for_chain,
    _find_block_at_or_after,
    _hex_to_int,
    _topic_address,
)
from .http import rpc_cache_hit
from .redaction import redact

# Include the partial week before the oldest full week served by the API.
LEGACY_COVERAGE_REPLAY_DAYS = (MAX_YLOCKER_HISTORY_WEEKS + 1) * 7
_HASH32 = re.compile(r"0x[0-9a-fA-F]{64}")


def _sync_state(conn: psycopg.Connection, product: str) -> tuple[int | None, dict[str, object]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT cursor, payload FROM ylocker_reward_sync_state WHERE product = %s",
            (product,),
        )
        row = cur.fetchone()
    if not row:
        return None, {}
    cursor, payload = row
    return (int(cursor) if cursor is not None else None), (payload if isinstance(payload, dict) else {})


def _upsert_sync_state(
    conn: psycopg.Connection,
    *,
    product: str,
    distributor: str,
    cursor: int | None,
    observed_at: datetime | None,
    payload: dict[str, object],
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO ylocker_reward_sync_state (
                product, chain_id, distributor_address, cursor, observed_at, payload, updated_at
            ) VALUES (%s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (product) DO UPDATE SET
                chain_id = EXCLUDED.chain_id,
                distributor_address = EXCLUDED.distributor_address,
                cursor = COALESCE(EXCLUDED.cursor, ylocker_reward_sync_state.cursor),
                observed_at = COALESCE(EXCLUDED.observed_at, ylocker_reward_sync_state.observed_at),
                payload = ylocker_reward_sync_state.payload || EXCLUDED.payload,
                updated_at = NOW()
            WHERE ylocker_reward_sync_state.chain_id IS DISTINCT FROM EXCLUDED.chain_id
               OR ylocker_reward_sync_state.distributor_address IS DISTINCT FROM EXCLUDED.distributor_address
               OR ylocker_reward_sync_state.cursor IS DISTINCT FROM COALESCE(EXCLUDED.cursor, ylocker_reward_sync_state.cursor)
               OR (ylocker_reward_sync_state.payload || EXCLUDED.payload) IS DISTINCT FROM ylocker_reward_sync_state.payload
            """,
            (
                product,
                YLOCKER_CHAIN_ID,
                distributor,
                cursor,
                observed_at,
                Json(redact(payload)),
            ),
        )


def _decode_reward_event(
    *,
    product: str,
    distributor: str,
    official_depositors: set[str],
    start_time: int,
    log: dict[str, object],
    block: dict[str, object],
    pps_raw: int,
) -> dict[str, object] | None:
    topics_raw = log.get("topics")
    topics = topics_raw if isinstance(topics_raw, list) else []
    if (
        len(topics) != 3
        or str(topics[0]).lower() != EVENT_TOPIC_REWARD_DEPOSITED
        or str(log.get("address") or "").lower() != distributor
    ):
        return None
    native_week = _hex_to_int(str(topics[1]))
    depositor = _topic_address(topics, 2)
    block_number = _hex_to_int(str(log.get("blockNumber") or ""))
    log_index = _hex_to_int(str(log.get("logIndex") or ""))
    block_ts = _hex_to_int(str(block.get("timestamp") or ""))
    tx_hash = str(log.get("transactionHash") or "").lower()
    block_hash = str(log.get("blockHash") or "").lower()
    data = str(log.get("data") or "")
    if (
        native_week is None
        or depositor is None
        or block_number is None
        or log_index is None
        or block_ts is None
        or _HASH32.fullmatch(tx_hash) is None
        or not block_hash.startswith("0x")
        or not data.startswith("0x")
    ):
        return None
    reward_shares_raw = int(data, 16)
    reward_scale = 10 ** int(YLOCKER_REWARD_TOKEN["decimals"])
    reward_assets_raw = reward_shares_raw * pps_raw // reward_scale
    cycle_start = datetime.fromtimestamp(start_time + native_week * WEEK_SECONDS, UTC)
    return {
        "chain_id": YLOCKER_CHAIN_ID,
        "product": product,
        "distributor_address": distributor,
        "block_number": block_number,
        "block_hash": block_hash,
        "block_time": datetime.fromtimestamp(block_ts, UTC),
        "tx_hash": tx_hash,
        "log_index": log_index,
        "native_week": native_week,
        "cycle_start": cycle_start,
        "cycle_end": cycle_start + timedelta(seconds=WEEK_SECONDS),
        "depositor_address": depositor,
        "is_official": depositor in official_depositors,
        "reward_shares_raw": reward_shares_raw,
        "pps_raw": pps_raw,
        "reward_assets_raw": reward_assets_raw,
        "raw_event": Json(log),
    }


def _reward_block(
    block_number: int, block_cache: dict[int, dict[str, object]]
) -> dict[str, object]:
    block = block_cache.get(block_number)
    if block is None:
        block = _eth_get_block_for_chain(YLOCKER_CHAIN_ID, block_number)
        block_hash = block.get("hash")
        if (
            _hex_to_int(str(block.get("number") or "")) != block_number
            or not isinstance(block_hash, str)
            or _HASH32.fullmatch(block_hash) is None
        ):
            raise ValueError(f"Invalid canonical block header at block {block_number}")
        block_cache[block_number] = block
    return block


def _replace_window(
    conn: psycopg.Connection,
    *,
    product: str,
    from_block: int,
    to_block: int,
    rows: list[dict[str, object]],
    block_cache: dict[int, dict[str, object]],
) -> int:
    received = {(row["tx_hash"], row["log_index"]): row for row in rows}
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT tx_hash, log_index, block_number, block_hash, product,
                   distributor_address, native_week, depositor_address, reward_shares_raw
            FROM ylocker_reward_events
            WHERE chain_id = %s AND (
                (product = %s AND block_number BETWEEN %s AND %s)
                OR (tx_hash, log_index) IN (SELECT * FROM unnest(%s::text[], %s::integer[]))
            )
            FOR UPDATE
            """,
            (
                YLOCKER_CHAIN_ID, product, from_block, to_block,
                [tx_hash for tx_hash, _ in received], [log_index for _, log_index in received],
            ),
        )
        stored = cur.fetchall()
        for tx_hash, log_index, block_number, block_hash, stored_product, distributor, week, depositor, shares in stored:
            if stored_product != product:
                raise ValueError(f"yLocker deposit at block {block_number}, log {log_index} belongs to {stored_product}")
            block_hash = block_hash.lower()
            # An incoming log at the same block position can repair a legacy row with an invalid hash.
            if _HASH32.fullmatch(tx_hash) is None and any(
                row["block_number"] == block_number and row["block_hash"] == block_hash and row["log_index"] == log_index
                for row in rows
            ):
                continue
            incoming = received.get((tx_hash, log_index))
            if incoming is not None and (incoming["block_number"], incoming["block_hash"]) == (block_number, block_hash):
                if (
                    incoming["distributor_address"], incoming["native_week"],
                    incoming["depositor_address"], incoming["reward_shares_raw"],
                ) != (distributor.lower(), week, depositor.lower(), shares):
                    raise ValueError(f"Changed canonical yLocker deposit at block {block_number}, log {log_index}")
                continue
            header = _reward_block(block_number, block_cache)
            if str(header["hash"]).lower() == block_hash:
                if incoming is not None:
                    raise ValueError(f"Conflicting canonical yLocker deposit at block {block_number}, log {log_index}")
                raise ValueError(f"Omitted canonical yLocker deposit at block {block_number}, log {log_index}")

        if stored:
            cur.execute(
                """
                DELETE FROM ylocker_reward_events
                WHERE chain_id = %s
                  AND (tx_hash, log_index) IN (SELECT * FROM unnest(%s::text[], %s::integer[]))
                """,
                (YLOCKER_CHAIN_ID, [row[0] for row in stored], [row[1] for row in stored]),
            )
        if rows:
            cur.executemany(
                """
                INSERT INTO ylocker_reward_events (
                    chain_id, product, distributor_address, block_number, block_hash, block_time,
                    tx_hash, log_index, native_week, cycle_start, cycle_end, depositor_address,
                    is_official, reward_shares_raw, pps_raw, reward_assets_raw, raw_event
                ) VALUES (
                    %(chain_id)s, %(product)s, %(distributor_address)s, %(block_number)s,
                    %(block_hash)s, %(block_time)s, %(tx_hash)s, %(log_index)s, %(native_week)s,
                    %(cycle_start)s, %(cycle_end)s, %(depositor_address)s, %(is_official)s,
                    %(reward_shares_raw)s, %(pps_raw)s, %(reward_assets_raw)s, %(raw_event)s
                )
                """,
                rows,
            )
    return len(rows)


def _sync_product(
    conn: psycopg.Connection,
    *,
    product: str,
    config: dict[str, object],
    finalized_block: int,
    finalized_at: datetime,
) -> int:
    distributor = str(config["distributor"]).lower()
    official_depositors = {str(value).lower() for value in config["official_depositors"]}
    cursor, state = _sync_state(conn, product)
    same_source = state.get("metadata_distributor") == distributor and state.get("metadata_chain_id") == YLOCKER_CHAIN_ID
    indexed_from = state.get("indexed_from") if same_source and cursor is not None else None
    from_block = max(0, cursor - YLOCKER_REPLAY_BLOCKS + 1) if cursor is not None else 0
    if not isinstance(indexed_from, int) or isinstance(indexed_from, bool):
        backfill_days = (
            YLOCKER_BACKFILL_DAYS if cursor is None else min(YLOCKER_BACKFILL_DAYS, LEGACY_COVERAGE_REPLAY_DAYS)
        )
        indexed_from = int((finalized_at - timedelta(days=backfill_days)).timestamp())
        backfill_block = _find_block_at_or_after(YLOCKER_CHAIN_ID, indexed_from)
        from_block = backfill_block if cursor is None else min(from_block, backfill_block)
    if from_block > finalized_block:
        _upsert_sync_state(
            conn,
            product=product,
            distributor=distributor,
            cursor=finalized_block,
            observed_at=finalized_at,
            payload={"status": "up_to_date", "to_block": finalized_block},
        )
        conn.commit()
        return 0

    start_time = state.get("start_time") if same_source else None
    if not isinstance(start_time, int) or isinstance(start_time, bool) or start_time <= 0:
        start_time = _eth_call_uint_for_chain(YLOCKER_CHAIN_ID, distributor, "START_TIME()")
    else:
        rpc_cache_hit()
    inserted = 0
    block_cache: dict[int, dict[str, object]] = {}
    pps_cache: dict[int, int] = {}
    current = from_block
    # A deposit can move across windows. Commit the replay and checkpoint together.
    while current <= finalized_block:
        end = min(finalized_block, current + YLOCKER_BLOCK_SPAN - 1)
        logs = _eth_get_logs_for_chain(
            YLOCKER_CHAIN_ID,
            addresses=[distributor],
            from_block=current,
            to_block=end,
            topics=[EVENT_TOPIC_REWARD_DEPOSITED],
            strict=True,
        )
        rows: list[dict[str, object]] = []
        for log in logs:
            block_number = _hex_to_int(str(log.get("blockNumber") or ""))
            if block_number is None or not current <= block_number <= end or log.get("removed") is True:
                raise ValueError(f"Invalid yLocker deposit log for blocks {current}–{end}")
            block = _reward_block(block_number, block_cache)
            if str(log.get("blockHash") or "").lower() != str(block["hash"]).lower():
                raise ValueError(f"yLocker deposit log disagrees with canonical block {block_number}")
            pps_raw = pps_cache.get(block_number)
            if pps_raw is None:
                pps_raw = _eth_call_uint_for_chain(
                    YLOCKER_CHAIN_ID,
                    str(YLOCKER_REWARD_TOKEN["address"]),
                    "pricePerShare()",
                    block_number=block_number,
                )
                pps_cache[block_number] = pps_raw
            row = _decode_reward_event(
                product=product,
                distributor=distributor,
                official_depositors=official_depositors,
                start_time=start_time,
                log=log,
                block=block,
                pps_raw=pps_raw,
            )
            if row is None:
                raise ValueError(f"Invalid yLocker deposit log at block {block_number}")
            rows.append(row)
        inserted += _replace_window(
            conn,
            product=product,
            from_block=current,
            to_block=end,
            rows=rows,
            block_cache=block_cache,
        )
        current = end + 1

    _upsert_sync_state(
        conn,
        product=product,
        distributor=distributor,
        cursor=finalized_block,
        observed_at=finalized_at,
        payload={
            "status": "success",
            "from_block": from_block,
            "to_block": finalized_block,
            "events_seen": inserted,
            "indexed_from": indexed_from,
            "start_time": start_time,
            "metadata_distributor": distributor,
            "metadata_chain_id": YLOCKER_CHAIN_ID,
        },
    )
    conn.commit()
    return inserted


def _run_ylocker_rewards(conn: psycopg.Connection) -> int:
    started_at = datetime.now(UTC)
    run_id = _insert_run(conn, JOB_YLOCKER_REWARDS, started_at)
    events_seen = 0
    errors: list[str] = []
    try:
        finalized = _eth_finalized_block_for_chain(YLOCKER_CHAIN_ID)
        finalized_block = _hex_to_int(str(finalized.get("number") or ""))
        finalized_ts = _hex_to_int(str(finalized.get("timestamp") or ""))
        if finalized_block is None or finalized_ts is None:
            raise ValueError("Finalized Ethereum block is missing its number or timestamp")
        finalized_at = datetime.fromtimestamp(finalized_ts, UTC)
        for product, config in YLOCKER_PRODUCTS.items():
            try:
                events_seen += _sync_product(
                    conn,
                    product=product,
                    config=config,
                    finalized_block=finalized_block,
                    finalized_at=finalized_at,
                )
            except Exception as exc:
                conn.rollback()
                errors.append(f"{product}:{exc}")
                _upsert_sync_state(
                    conn,
                    product=product,
                    distributor=str(config["distributor"]).lower(),
                    cursor=None,
                    observed_at=None,
                    payload={
                        "status": "failed",
                        "last_error": str(exc),
                        "last_error_at": datetime.now(UTC).isoformat(),
                    },
                )
                conn.commit()
                logging.exception("yLocker sync failed for %s", product)
        status = "partial_success" if errors else "success"
        _complete_run(conn, run_id, status, events_seen, json.dumps({"events_seen": events_seen, "errors": errors}))
        return events_seen
    except Exception as exc:
        conn.rollback()
        _complete_run(conn, run_id, "failed", events_seen, json.dumps({"error": str(exc), "errors": errors}))
        logging.exception("yLocker reward sync failed")
        return events_seen
