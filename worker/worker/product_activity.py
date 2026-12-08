from __future__ import annotations

import json
import logging
import math
from datetime import UTC, datetime, timedelta

import psycopg
from psycopg.types.json import Json

from .config import (
    CHAIN_RPC_URLS,
    EVENT_TOPIC_CLAIM,
    EVENT_TOPIC_DEPOSIT,
    EVENT_TOPIC_TRANSFER,
    EVENT_TOPIC_WITHDRAW,
    JOB_PRODUCT_ACTIVITY,
    PRODUCT_ACTIVITY_BACKFILL_DAYS,
    PRODUCT_ACTIVITY_BLOCK_SPAN,
    PRODUCT_ACTIVITY_BLOCK_SPAN_BY_CHAIN,
    PRODUCT_ACTIVITY_TOPICS,
    STYFI_ASSET_DECIMALS,
    STYFI_ASSET_SYMBOL,
    STYFI_CHAIN_ID,
    STYFI_CLAIM_IGNORED_ACCOUNTS,
    STYFI_CLAIM_SOURCES,
    STYFI_CONTRACTS,
    STYFI_EVENT_CONTRACTS,
    STYFI_PRODUCT_SYMBOLS,
    STYFI_REWARD_TOKEN_DEFAULT,
)
from .db_state import _complete_run, _insert_run
from .eth import (
    _chunked,
    _decode_uint256_words,
    _eth_block_number_for_chain,
    _eth_get_block_for_chain,
    _eth_get_logs_for_chain,
    _eth_get_transaction_receipt_for_chain,
    _find_block_at_or_after,
    _hex_to_int,
    _normalize_optional_address,
    _rpc_url_for_chain,
    _to_int_or_none,
    _topic_address,
)
from .http import is_log_range_error
from .notifications import _notify_styfi_activity_rows
from .redaction import redact


def _product_activity_block_span_for_chain(chain_id: int) -> int:
    return max(1, PRODUCT_ACTIVITY_BLOCK_SPAN_BY_CHAIN.get(chain_id, PRODUCT_ACTIVITY_BLOCK_SPAN))


def _product_activity_reward_token_meta(conn: psycopg.Connection) -> dict[str, object]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT payload
            FROM styfi_sync_state
            WHERE stream_name = 'styfi_reward_epoch'
            """,
        )
        row = cur.fetchone()
    conn.commit()
    payload = row[0] if row else {}
    reward_token = payload.get("reward_token") if isinstance(payload, dict) else {}
    if not isinstance(reward_token, dict):
        reward_token = {}
    symbol = str(reward_token.get("symbol") or STYFI_REWARD_TOKEN_DEFAULT["symbol"])
    decimals = _to_int_or_none(reward_token.get("decimals"))
    return {
        "address": _normalize_optional_address(reward_token.get("address") or STYFI_REWARD_TOKEN_DEFAULT["address"]),
        "symbol": symbol,
        "decimals": STYFI_REWARD_TOKEN_DEFAULT["decimals"] if decimals is None else decimals,
    }


def _product_activity_amount_payload(
    *,
    product_type: str,
    event_kind: str,
    data: object,
    reward_token_meta: dict[str, object],
) -> dict[str, object | None]:
    words, decimals, symbol = [], None, None
    if product_type in STYFI_PRODUCT_SYMBOLS:
        if event_kind == "claim":
            decimals, symbol = reward_token_meta["decimals"], reward_token_meta["symbol"]
        elif event_kind == "unstake":
            decimals, symbol = STYFI_ASSET_DECIMALS, STYFI_PRODUCT_SYMBOLS[product_type]
        elif event_kind in {"deposit", "withdraw"}:
            decimals, symbol = STYFI_ASSET_DECIMALS, STYFI_ASSET_SYMBOL
        if decimals is not None:
            words = _decode_uint256_words(data)
    return {
        "amount_raw": words[0] if words else None,
        "amount_decimals": decimals,
        "amount_symbol": symbol,
    }



def _select_product_activity_contracts(conn: psycopg.Connection) -> dict[int, dict[str, str]]:
    targets: dict[int, dict[str, str]] = {}
    supported_chain_ids = sorted(CHAIN_RPC_URLS)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT chain_id, vault_address
            FROM vault_dim
            WHERE
                version LIKE '3.%%'
                AND
                (active = TRUE OR COALESCE(tvl_usd, 0) > 0)
                AND chain_id = ANY(%(supported_chain_ids)s)
            ORDER BY chain_id, vault_address
            """,
            {"supported_chain_ids": supported_chain_ids},
        )
        for chain_id, vault_address in cur.fetchall():
            chain_targets = targets.setdefault(int(chain_id), {})
            chain_targets[str(vault_address).lower()] = "vault"
    conn.commit()
    ethereum_targets = targets.setdefault(STYFI_CHAIN_ID, {})
    ethereum_targets[STYFI_CONTRACTS["styfi"]] = "styfi"
    ethereum_targets[STYFI_CONTRACTS["styfix"]] = "styfix"
    return {chain_id: mapping for chain_id, mapping in targets.items() if mapping}


def _product_activity_accounts(
    *,
    product_type: str,
    event_kind: str,
    topics: list[object],
) -> tuple[str | None, str | None, str | None]:
    if event_kind in {"deposit", "withdraw"}:
        owner_topic = 2 if event_kind == "deposit" else 3
        return _topic_address(topics, 1), _topic_address(topics, owner_topic), "event_owner"
    if event_kind == "unstake" and product_type in STYFI_PRODUCT_SYMBOLS:
        from_account = _topic_address(topics, 1)
        to_account = _topic_address(topics, 2)
        if from_account and to_account == "0x0000000000000000000000000000000000000000":
            return from_account, from_account, "event_burn_from"
    return None, None, None


def _block_timestamp(chain_id: int, log: dict[str, object], block_number: int, block_ts_cache: dict[int, int]) -> int | None:
    ts = _hex_to_int(log.get("blockTimestamp"))
    if ts is not None:
        return ts
    if block_number not in block_ts_cache:
        block = _eth_get_block_for_chain(chain_id, block_number)
        fetched = _hex_to_int(block.get("timestamp")) if isinstance(block, dict) else None
        if fetched is None:
            return None
        block_ts_cache[block_number] = fetched
    return block_ts_cache[block_number]


def _product_activity_claim_rows(
    *,
    claim_logs: list[dict[str, object]],
    chain_id: int,
    reward_token_meta: dict[str, object],
    block_ts_cache: dict[int, int],
) -> list[dict[str, object]]:
    if not claim_logs:
        return []
    kept: dict[tuple[str, str, str], dict[str, object]] = {}
    for log in claim_logs:
        topics = log.get("topics")
        if not isinstance(topics, list) or not topics:
            continue
        product_contract = str(log.get("address", "")).lower()
        product_type = STYFI_CLAIM_SOURCES.get(product_contract)
        if not product_type:
            continue
        account = _topic_address(topics, 1)
        if not account or account in STYFI_CLAIM_IGNORED_ACCOUNTS:
            continue
        tx_hash = str(log.get("transactionHash", "")).lower()
        if not tx_hash:
            continue
        block_number = _hex_to_int(log.get("blockNumber"))
        log_index = _hex_to_int(log.get("logIndex"))
        if block_number is None or log_index is None:
            continue
        key = (tx_hash, account, product_type)
        existing = kept.get(key)
        if existing is not None and log_index >= int(existing["log_index"]):
            continue
        block_timestamp = _block_timestamp(chain_id, log, block_number, block_ts_cache)
        if block_timestamp is None:
            continue
        kept[key] = {
            "chain_id": chain_id,
            "block_number": block_number,
            "block_time": datetime.fromtimestamp(block_timestamp, tz=UTC),
            "tx_hash": tx_hash,
            "log_index": log_index,
            "product_type": product_type,
            "product_contract": product_contract,
            "event_kind": "claim",
            "event_topic0": EVENT_TOPIC_CLAIM,
            "tx_from": account,
            "user_account": account,
            "attribution_kind": "event_claim_tx_account",
            **_product_activity_amount_payload(
                product_type=product_type,
                event_kind="claim",
                data=log.get("data"),
                reward_token_meta=reward_token_meta,
            ),
        }
    return list(kept.values())


def _product_activity_cursors(conn: psycopg.Connection, chain_ids: list[int]) -> dict[int, int | None]:
    if not chain_ids:
        return {}
    cursors: dict[int, int | None] = {}
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT chain_id, cursor
            FROM product_activity_sync_state
            WHERE chain_id = ANY(%s)
            """,
            (chain_ids,),
        )
        for chain_id, value in cur.fetchall():
            cursors[int(chain_id)] = int(value) if value is not None else None
    conn.commit()
    return cursors


def _product_activity_cursor(conn: psycopg.Connection, chain_id: int) -> int | None:
    return _product_activity_cursors(conn, [chain_id]).get(chain_id)


def _upsert_product_activity_sync_state(
    conn: psycopg.Connection,
    *,
    chain_id: int,
    cursor: int | None,
    observed_at: datetime,
    payload: dict[str, object],
    commit: bool = True,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO product_activity_sync_state (
                chain_id,
                cursor,
                observed_at,
                payload,
                updated_at
            ) VALUES (
                %(chain_id)s,
                %(cursor)s,
                %(observed_at)s,
                %(payload)s,
                NOW()
            )
            ON CONFLICT (chain_id) DO UPDATE SET
                cursor = COALESCE(EXCLUDED.cursor, product_activity_sync_state.cursor),
                observed_at = EXCLUDED.observed_at,
                payload = EXCLUDED.payload,
                updated_at = NOW()
            WHERE product_activity_sync_state.cursor IS DISTINCT FROM COALESCE(EXCLUDED.cursor, product_activity_sync_state.cursor)
               OR product_activity_sync_state.payload IS DISTINCT FROM EXCLUDED.payload
            """,
            {
                "chain_id": chain_id,
                "cursor": cursor,
                "observed_at": observed_at,
                "payload": Json(redact(payload)),
            },
        )
    if commit:
        conn.commit()


def _upsert_product_interactions(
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
            INSERT INTO product_interactions (
                chain_id,
                block_number,
                block_time,
                tx_hash,
                log_index,
                product_type,
                product_contract,
                event_kind,
                event_topic0,
                tx_from,
                user_account,
                attribution_kind,
                amount_raw,
                amount_decimals,
                amount_symbol
            ) VALUES (
                %(chain_id)s,
                %(block_number)s,
                %(block_time)s,
                %(tx_hash)s,
                %(log_index)s,
                %(product_type)s,
                %(product_contract)s,
                %(event_kind)s,
                %(event_topic0)s,
                %(tx_from)s,
                %(user_account)s,
                %(attribution_kind)s,
                %(amount_raw)s,
                %(amount_decimals)s,
                %(amount_symbol)s
            )
            ON CONFLICT (chain_id, tx_hash, log_index) DO UPDATE SET
                amount_raw = COALESCE(product_interactions.amount_raw, EXCLUDED.amount_raw),
                amount_decimals = COALESCE(product_interactions.amount_decimals, EXCLUDED.amount_decimals),
                amount_symbol = COALESCE(product_interactions.amount_symbol, EXCLUDED.amount_symbol)
            WHERE (product_interactions.amount_raw IS NULL AND EXCLUDED.amount_raw IS NOT NULL)
               OR (product_interactions.amount_decimals IS NULL AND EXCLUDED.amount_decimals IS NOT NULL)
               OR (product_interactions.amount_symbol IS NULL AND EXCLUDED.amount_symbol IS NOT NULL)
            """,
            rows,
        )
        inserted = cur.rowcount
    if commit:
        conn.commit()
    return inserted


def _run_product_activity(conn: psycopg.Connection) -> tuple[int, int]:
    started_at = datetime.now(UTC)
    run_id = _insert_run(conn, JOB_PRODUCT_ACTIVITY, started_at)
    inserted_total = 0
    errors: list[str] = []
    try:
        targets = _select_product_activity_contracts(conn)
        reward_token_meta = _product_activity_reward_token_meta(conn)
        cursors_by_chain = _product_activity_cursors(conn, list(targets))
        for chain_id, contracts in targets.items():
            try:
                rpc_url = _rpc_url_for_chain(chain_id)
                if not rpc_url:
                    errors.append(f"{chain_id}:missing_rpc")
                    continue
                latest_block = _eth_block_number_for_chain(chain_id)
                cursor = cursors_by_chain.get(chain_id)
                if cursor is None:
                    backfill_start = int((datetime.now(UTC) - timedelta(days=PRODUCT_ACTIVITY_BACKFILL_DAYS)).timestamp())
                    start_block = _find_block_at_or_after(chain_id, backfill_start)
                else:
                    start_block = cursor + 1
                if start_block > latest_block:
                    _upsert_product_activity_sync_state(
                        conn,
                        chain_id=chain_id,
                        cursor=latest_block,
                        observed_at=datetime.now(UTC),
                        payload={"status": "up_to_date", "contracts": len(contracts)},
                    )
                    continue
                logging.info(
                    "Product activity sync: chain=%s contracts=%s from_block=%s to_block=%s",
                    chain_id,
                    len(contracts),
                    start_block,
                    latest_block,
                )
                chain_inserted = 0
                vault_addresses = sorted(address for address, product_type in contracts.items() if product_type == "vault")
                styfi_addresses = sorted(address for address in contracts if address in STYFI_EVENT_CONTRACTS)
                styfi_claim_addresses = sorted(STYFI_CLAIM_SOURCES) if chain_id == STYFI_CHAIN_ID else []
                query_groups = (
                    (vault_addresses, [[EVENT_TOPIC_DEPOSIT, EVENT_TOPIC_WITHDRAW]]),
                    (styfi_addresses, [[EVENT_TOPIC_DEPOSIT, EVENT_TOPIC_WITHDRAW, EVENT_TOPIC_TRANSFER]]),
                )
                block_ts_cache: dict[int, int] = {}
                max_block_span = _product_activity_block_span_for_chain(chain_id)
                block_span = max_block_span
                current_block = start_block
                while current_block <= latest_block:
                    end_block = min(latest_block, current_block + block_span - 1)
                    try:
                        window_rows: list[dict[str, object]] = []
                        for addresses, topics_filter in query_groups:
                            for address_chunk in _chunked(addresses, 100):
                                logs = _eth_get_logs_for_chain(
                                    chain_id,
                                    addresses=address_chunk,
                                    from_block=current_block,
                                    to_block=end_block,
                                    topics=topics_filter,
                                )
                                for log in logs:
                                    topics = log.get("topics")
                                    if not isinstance(topics, list) or not topics:
                                        continue
                                    topic0 = str(topics[0]).lower()
                                    event_kind = PRODUCT_ACTIVITY_TOPICS.get(topic0)
                                    if event_kind is None:
                                        continue
                                    product_contract = str(log.get("address", "")).lower()
                                    product_type = contracts.get(product_contract)
                                    if not product_type:
                                        continue
                                    event_sender, user_account, attribution_kind = _product_activity_accounts(
                                        product_type=product_type,
                                        event_kind=event_kind,
                                        topics=topics,
                                    )
                                    if not event_sender or not user_account or not attribution_kind:
                                        continue
                                    tx_hash = str(log.get("transactionHash", "")).lower()
                                    if not tx_hash:
                                        continue
                                    block_number = _hex_to_int(log.get("blockNumber"))
                                    log_index = _hex_to_int(log.get("logIndex"))
                                    if block_number is None or log_index is None:
                                        continue
                                    block_timestamp = _block_timestamp(chain_id, log, block_number, block_ts_cache)
                                    if block_timestamp is None:
                                        continue
                                    block_time = datetime.fromtimestamp(block_timestamp, tz=UTC)
                                    window_rows.append(
                                        {
                                            "chain_id": chain_id,
                                            "block_number": block_number,
                                            "block_time": block_time,
                                            "tx_hash": tx_hash,
                                            "log_index": log_index,
                                            "product_type": product_type,
                                            "product_contract": product_contract,
                                            "event_kind": event_kind,
                                            "event_topic0": topic0,
                                            "tx_from": event_sender,
                                            "user_account": user_account,
                                            "attribution_kind": attribution_kind,
                                            **_product_activity_amount_payload(
                                                product_type=product_type,
                                                event_kind=event_kind,
                                                data=log.get("data"),
                                                reward_token_meta=reward_token_meta,
                                            ),
                                        }
                                    )
                        if styfi_claim_addresses:
                            claim_logs = _eth_get_logs_for_chain(
                                chain_id,
                                addresses=styfi_claim_addresses,
                                from_block=current_block,
                                to_block=end_block,
                                topics=[[EVENT_TOPIC_CLAIM]],
                            )
                            window_rows.extend(
                                _product_activity_claim_rows(
                                    claim_logs=claim_logs,
                                    chain_id=chain_id,
                                    reward_token_meta=reward_token_meta,
                                    block_ts_cache=block_ts_cache,
                                )
                            )
                    except Exception as window_exc:
                        conn.rollback()
                        if block_span <= 1 or not is_log_range_error(window_exc):
                            raise
                        next_block_span = max(1, block_span // 2)
                        logging.warning(
                            "Product activity log window retry: chain=%s from_block=%s to_block=%s span=%s next_span=%s error=%s",
                            chain_id,
                            current_block,
                            end_block,
                            block_span,
                            next_block_span,
                            window_exc,
                        )
                        block_span = next_block_span
                        continue
                    is_final_window = end_block >= latest_block
                    if window_rows or is_final_window:
                        with conn.transaction():
                            if window_rows:
                                chain_inserted += _upsert_product_interactions(conn, window_rows, commit=False)
                            if is_final_window:
                                _upsert_product_activity_sync_state(
                                    conn,
                                    chain_id=chain_id,
                                    cursor=latest_block,
                                    observed_at=datetime.now(UTC),
                                    payload={
                                        "status": "success",
                                        "contracts": len(contracts),
                                        "from_block": start_block,
                                        "to_block": latest_block,
                                        "inserted": chain_inserted,
                                    },
                                    commit=False,
                                )
                    if chain_id == STYFI_CHAIN_ID and cursor is not None and window_rows:
                        styfi_rows = [row for row in window_rows if str(row.get("product_type")) in {"styfi", "styfix"}]
                        if styfi_rows:
                            _notify_styfi_activity_rows(conn, styfi_rows)
                    current_block = end_block + 1
                    if block_span < max_block_span:
                        block_span = min(max_block_span, block_span + math.ceil((max_block_span - block_span) / 2))
                logging.info(
                    "Product activity chain complete: chain=%s inserted=%s",
                    chain_id,
                    chain_inserted,
                )
                inserted_total += chain_inserted
            except Exception as chain_exc:
                conn.rollback()
                errors.append(f"{chain_id}:{chain_exc}")
                _upsert_product_activity_sync_state(
                    conn,
                    chain_id=chain_id,
                    cursor=None,
                    observed_at=datetime.now(UTC),
                    payload={"status": "failed", "contracts": len(contracts), "error": str(chain_exc)},
                )
                logging.exception("Product activity chain failed: chain=%s error=%s", chain_id, chain_exc)
                continue
        status = "partial_success" if errors else "success"
        _complete_run(
            conn,
            run_id,
            status,
            inserted_total,
            json.dumps({"inserted": inserted_total, "errors": errors}),
        )
        logging.info(
            "Product activity sync complete: status=%s inserted=%s errors=%s",
            status,
            inserted_total,
            len(errors),
        )
        return run_id, inserted_total
    except Exception as exc:
        _complete_run(
            conn,
            run_id,
            "failed",
            inserted_total,
            json.dumps({"error": str(exc), "inserted": inserted_total, "errors": errors}),
        )
        logging.exception("Product activity sync failed: %s", exc)
        return run_id, inserted_total


def _backfill_styfi_activity_amounts(conn: psycopg.Connection, *, limit: int = 500) -> int:
    reward_token_meta = _product_activity_reward_token_meta(conn)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                chain_id,
                tx_hash,
                log_index,
                product_type,
                event_kind,
                product_contract
            FROM product_interactions
            WHERE
                chain_id = %(chain_id)s
                AND product_type IN ('styfi', 'styfix')
                AND amount_raw IS NULL
                AND amount_symbol IS NULL
            ORDER BY block_time DESC, tx_hash DESC, log_index DESC
            LIMIT %(limit)s
            """,
            {"chain_id": STYFI_CHAIN_ID, "limit": limit},
        )
        pending = cur.fetchall()
    conn.commit()
    if not pending:
        return 0
    by_tx: dict[str, list[dict[str, object]]] = {}
    for chain_id, tx_hash, log_index, product_type, event_kind, product_contract in pending:
        by_tx.setdefault(str(tx_hash), []).append(
            {
                "chain_id": int(chain_id),
                "tx_hash": str(tx_hash),
                "log_index": int(log_index),
                "product_type": str(product_type),
                "event_kind": str(event_kind),
                "product_contract": str(product_contract).lower(),
            }
        )
    updates: list[dict[str, object]] = []
    for tx_hash, rows in by_tx.items():
        chain_id = int(rows[0]["chain_id"])
        try:
            receipt = _eth_get_transaction_receipt_for_chain(chain_id, tx_hash)
        except Exception as exc:
            logging.warning("stYFI amount backfill receipt fetch failed: tx=%s error=%s", tx_hash, exc)
            continue
        logs = receipt.get("logs")
        if not isinstance(logs, list):
            continue
        logs_by_index = {
            _hex_to_int(log.get("logIndex")): log
            for log in logs
            if isinstance(log, dict) and _hex_to_int(log.get("logIndex")) is not None
        }
        for row in rows:
            log = logs_by_index.get(int(row["log_index"]))
            if not isinstance(log, dict):
                updates.append(
                    {
                        "chain_id": chain_id,
                        "tx_hash": tx_hash,
                        "log_index": int(row["log_index"]),
                        "amount_raw": None,
                        "amount_decimals": None,
                        "amount_symbol": "",
                    }
                )
                continue
            payload = _product_activity_amount_payload(
                product_type=str(row["product_type"]),
                event_kind=str(row["event_kind"]),
                data=log.get("data"),
                reward_token_meta=reward_token_meta,
            )
            if payload["amount_raw"] is None and payload["amount_decimals"] is None and payload["amount_symbol"] is None:
                updates.append(
                    {
                        "chain_id": chain_id,
                        "tx_hash": tx_hash,
                        "log_index": int(row["log_index"]),
                        "amount_raw": None,
                        "amount_decimals": None,
                        "amount_symbol": "",
                    }
                )
                continue
            updates.append(
                {
                    "chain_id": chain_id,
                    "tx_hash": tx_hash,
                    "log_index": int(row["log_index"]),
                    "amount_raw": payload["amount_raw"],
                    "amount_decimals": payload["amount_decimals"],
                    "amount_symbol": payload["amount_symbol"],
                }
            )
    if not updates:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            """
            UPDATE product_interactions
            SET
                amount_raw = COALESCE(amount_raw, %(amount_raw)s),
                amount_decimals = COALESCE(amount_decimals, %(amount_decimals)s),
                amount_symbol = COALESCE(amount_symbol, %(amount_symbol)s)
            WHERE
                chain_id = %(chain_id)s
                AND tx_hash = %(tx_hash)s
                AND log_index = %(log_index)s
            """,
            updates,
        )
        updated = cur.rowcount
    conn.commit()
    if updated > 0:
        logging.info("stYFI activity amount backfill updated=%s pending=%s", updated, len(pending))
    return updated
