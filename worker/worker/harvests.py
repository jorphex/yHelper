from __future__ import annotations

import json
import logging
import math
import threading
import time
from datetime import UTC, datetime, timedelta

import psycopg
import websocket
from psycopg.types.json import Json

from .config import (
    CHAIN_RPC_URLS,
    EVENT_TOPIC_STRATEGY_REPORTED_V2,
    EVENT_TOPIC_STRATEGY_REPORTED_V3,
    HARVEST_BACKFILL_DAYS,
    HARVEST_BLOCK_SPAN,
    HARVEST_BLOCK_SPAN_BY_CHAIN,
    HARVEST_WSS_CONNECT_TIMEOUT_SEC,
    HARVEST_WSS_ENABLED,
    HARVEST_WSS_HEARTBEAT_PERSIST_SEC,
    HARVEST_WSS_HEARTBEAT_SEC,
    HARVEST_WSS_RECONCILE_SEC,
    HARVEST_WSS_REPLAY_BLOCKS,
    HARVEST_WSS_SUBSCRIPTION_CHUNK,
    JOB_VAULT_HARVESTS,
)
from .db import connect
from .db_state import _complete_run, _insert_run
from .eth import (
    _chunked,
    _decode_uint256_words,
    _eth_block_number_for_chain,
    _eth_get_block_for_chain,
    _eth_get_logs_for_chain,
    _find_block_at_or_after,
    _hex_to_int,
    _rpc_url_for_chain,
    _topic_address,
    _wss_url_for_chain,
)
from .http import is_log_range_error
from .notifications import _notify_harvest_rows
from .redaction import redact


def _harvest_block_span_for_chain(chain_id: int) -> int:
    return max(1, HARVEST_BLOCK_SPAN_BY_CHAIN.get(chain_id, HARVEST_BLOCK_SPAN))
def _select_harvest_contracts(conn: psycopg.Connection) -> dict[int, dict[str, str]]:
    targets: dict[int, dict[str, str]] = {}
    supported_chain_ids = sorted(CHAIN_RPC_URLS)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT chain_id, vault_address, version
            FROM vault_dim
            WHERE
                COALESCE(TRIM(version), '') <> ''
                AND chain_id = ANY(%(supported_chain_ids)s)
            ORDER BY chain_id, vault_address
            """,
            {"supported_chain_ids": supported_chain_ids},
        )
        for chain_id, vault_address, version in cur.fetchall():
            if not vault_address or not version:
                continue
            chain_targets = targets.setdefault(int(chain_id), {})
            chain_targets[str(vault_address).lower()] = str(version)
    conn.commit()
    return {chain_id: mapping for chain_id, mapping in targets.items() if mapping}


def _harvest_sync_states(
    conn: psycopg.Connection,
    chain_ids: list[int],
) -> dict[int, tuple[int | None, dict[str, object], datetime | None]]:
    if not chain_ids:
        return {}
    states: dict[int, tuple[int | None, dict[str, object], datetime | None]] = {}
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT chain_id, cursor, payload, observed_at
            FROM vault_harvest_sync_state
            WHERE chain_id = ANY(%s)
            """,
            (chain_ids,),
        )
        for chain_id, cursor_value, payload_value, observed_at in cur.fetchall():
            payload = payload_value if isinstance(payload_value, dict) else {}
            cursor = int(cursor_value) if cursor_value is not None else None
            states[int(chain_id)] = (cursor, payload, observed_at)
    conn.commit()
    return states


def _harvest_sync_state(conn: psycopg.Connection, chain_id: int) -> tuple[int | None, dict[str, object], datetime | None]:
    return _harvest_sync_states(conn, [chain_id]).get(chain_id, (None, {}, None))


def _upsert_harvest_sync_state(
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
            INSERT INTO vault_harvest_sync_state (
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
                cursor = COALESCE(EXCLUDED.cursor, vault_harvest_sync_state.cursor),
                observed_at = EXCLUDED.observed_at,
                payload = COALESCE(vault_harvest_sync_state.payload, '{}'::jsonb) || EXCLUDED.payload,
                updated_at = NOW()
            WHERE vault_harvest_sync_state.cursor IS DISTINCT FROM COALESCE(EXCLUDED.cursor, vault_harvest_sync_state.cursor)
               OR (COALESCE(vault_harvest_sync_state.payload, '{}'::jsonb) || EXCLUDED.payload)
                  IS DISTINCT FROM COALESCE(vault_harvest_sync_state.payload, '{}'::jsonb)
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


def _parse_harvest_row(
    *,
    chain_id: int,
    vault_address: str,
    vault_version: str,
    log: dict[str, object],
    block_ts_cache: dict[int, int] | None = None,
) -> dict[str, object] | None:
    topics = log.get("topics")
    if not isinstance(topics, list) or not topics:
        return None
    topic0 = str(topics[0] or "").lower()
    strategy_address = _topic_address(topics, 1)
    if not strategy_address:
        return None
    values = _decode_uint256_words(log.get("data"))
    if topic0 == EVENT_TOPIC_STRATEGY_REPORTED_V3:
        if len(values) != 6:
            return None
        gain, loss, current_debt, _protocol_fees, total_fees, total_refunds = values
        debt_after = current_debt
        fee_assets = total_fees
        refund_assets = total_refunds
    elif topic0 == EVENT_TOPIC_STRATEGY_REPORTED_V2:
        if len(values) != 8:
            return None
        gain, loss, _debt_paid, _total_gain, _total_loss, total_debt, _debt_added, _debt_ratio = values
        debt_after = total_debt
        fee_assets = None
        refund_assets = None
    else:
        return None
    tx_hash = str(log.get("transactionHash", "")).lower()
    if not tx_hash:
        return None
    block_number = _hex_to_int(log.get("blockNumber"))
    log_index = _hex_to_int(log.get("logIndex"))
    block_timestamp = _hex_to_int(log.get("blockTimestamp"))
    if block_number is None or log_index is None:
        return None
    if block_timestamp is None:
        if block_ts_cache is not None and block_number in block_ts_cache:
            block_timestamp = block_ts_cache[block_number]
        else:
            block = _eth_get_block_for_chain(chain_id, block_number)
            block_timestamp = _hex_to_int(block.get("timestamp")) if isinstance(block, dict) else None
            if block_ts_cache is not None and block_timestamp is not None:
                block_ts_cache[block_number] = block_timestamp
    if block_timestamp is None:
        return None
    return {
        "chain_id": chain_id,
        "block_number": block_number,
        "block_time": datetime.fromtimestamp(block_timestamp, tz=UTC),
        "tx_hash": tx_hash,
        "log_index": log_index,
        "vault_address": vault_address,
        "vault_version": vault_version,
        "strategy_address": strategy_address,
        "gain": gain,
        "loss": loss,
        "debt_after": debt_after,
        "fee_assets": fee_assets,
        "refund_assets": refund_assets,
        "event_topic0": topic0,
        "raw_event": Json(log),
    }


def _upsert_vault_harvests(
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
            INSERT INTO vault_harvests (
                chain_id,
                block_number,
                block_time,
                tx_hash,
                log_index,
                vault_address,
                vault_version,
                strategy_address,
                gain,
                loss,
                debt_after,
                fee_assets,
                refund_assets,
                event_topic0,
                raw_event
            ) VALUES (
                %(chain_id)s,
                %(block_number)s,
                %(block_time)s,
                %(tx_hash)s,
                %(log_index)s,
                %(vault_address)s,
                %(vault_version)s,
                %(strategy_address)s,
                %(gain)s,
                %(loss)s,
                %(debt_after)s,
                %(fee_assets)s,
                %(refund_assets)s,
                %(event_topic0)s,
                %(raw_event)s
            )
            ON CONFLICT (chain_id, tx_hash, log_index) DO NOTHING
            """,
            rows,
        )
        inserted = cur.rowcount
    if commit:
        conn.commit()
    return inserted


def _harvest_wss_is_healthy(payload: dict[str, object], now: datetime) -> bool:
    if not HARVEST_WSS_ENABLED:
        return False
    if payload.get("wss_connected") is not True:
        return False
    heartbeat_interval = max(HARVEST_WSS_HEARTBEAT_SEC, HARVEST_WSS_HEARTBEAT_PERSIST_SEC)
    try:
        heartbeat = datetime.fromisoformat(payload.get("wss_heartbeat_at", ""))
        if heartbeat.tzinfo is None:
            heartbeat = heartbeat.replace(tzinfo=UTC)
        if not 0 <= (now - heartbeat).total_seconds() <= 3 * heartbeat_interval:
            return False
    except (TypeError, ValueError):
        return False
    connected_raw = payload.get("wss_connected_at")
    error_raw = payload.get("wss_last_error_at")
    if not isinstance(error_raw, str):
        return True
    if not isinstance(connected_raw, str):
        return True
    try:
        connected_at = datetime.fromisoformat(connected_raw)
        error_at = datetime.fromisoformat(error_raw)
    except ValueError:
        return True
    if connected_at.tzinfo is None:
        connected_at = connected_at.replace(tzinfo=UTC)
    if error_at.tzinfo is None:
        error_at = error_at.replace(tzinfo=UTC)
    return connected_at >= error_at


def _harvest_wss_reconcile_due(payload: dict[str, object], now: datetime) -> bool:
    last_reconcile_raw = payload.get("last_http_reconcile_at")
    if not isinstance(last_reconcile_raw, str):
        return True
    try:
        last_reconcile = datetime.fromisoformat(last_reconcile_raw)
    except ValueError:
        return True
    if last_reconcile.tzinfo is None:
        last_reconcile = last_reconcile.replace(tzinfo=UTC)
    return (now - last_reconcile) >= timedelta(seconds=HARVEST_WSS_RECONCILE_SEC)


def _harvest_http_start_block(
    *,
    chain_id: int,
    cursor: int | None,
) -> int:
    if cursor is None:
        backfill_start = int((datetime.now(UTC) - timedelta(days=HARVEST_BACKFILL_DAYS)).timestamp())
        return _find_block_at_or_after(chain_id, backfill_start)
    # Only the HTTP cursor proves contiguous coverage. A recent WSS report does
    # not prove that earlier reports survived a disconnect. Replay behind it.
    return max(0, cursor + 1 - HARVEST_WSS_REPLAY_BLOCKS)


class HarvestWssListener(threading.Thread):
    def __init__(self, chain_id: int, contracts: dict[str, str]):
        super().__init__(name=f"harvest-wss-{chain_id}", daemon=True)
        self.chain_id = chain_id
        self._lock = threading.Lock()
        self._contracts = dict(contracts)
        self._restart = threading.Event()
        self._stop_event = threading.Event()

    def update_contracts(self, contracts: dict[str, str]) -> None:
        with self._lock:
            if contracts == self._contracts:
                return
            self._contracts = dict(contracts)
        self._restart.set()

    def stop(self) -> None:
        self._stop_event.set()
        self._restart.set()

    def run(self) -> None:
        backoff = 1.0
        while not self._stop_event.is_set():
            wss_url = _wss_url_for_chain(self.chain_id)
            with self._lock:
                contracts = dict(self._contracts)
            if not wss_url or not contracts:
                self._stop_event.wait(1)
                continue
            try:
                self._run_session(wss_url=wss_url, contracts=contracts)
                backoff = 1.0
            except Exception as exc:
                if self._stop_event.is_set():
                    return
                if str(exc) == "contract_set_changed":
                    backoff = 1.0
                    continue
                logging.warning("Harvest WSS listener reconnect: chain=%s error=%s", self.chain_id, exc)
                try:
                    with connect() as conn:
                        _upsert_harvest_sync_state(
                            conn,
                            chain_id=self.chain_id,
                            cursor=None,
                            observed_at=datetime.now(UTC),
                            payload={
                                "wss_connected": False,
                                "wss_last_error": str(exc),
                                "wss_last_error_at": datetime.now(UTC).isoformat(),
                            },
                        )
                except Exception:
                    logging.exception("Harvest WSS failure state unavailable: chain=%s", self.chain_id)
                self._stop_event.wait(min(backoff, 30.0))
                backoff = min(backoff * 2, 30.0)

    def _run_session(self, *, wss_url: str, contracts: dict[str, str]) -> None:
        ws = websocket.create_connection(wss_url, timeout=HARVEST_WSS_CONNECT_TIMEOUT_SEC)
        try:
            with connect() as conn:
                subscription_id = 1
                for address_chunk in _chunked(sorted(contracts), HARVEST_WSS_SUBSCRIPTION_CHUNK):
                    ws.send(
                        json.dumps(
                            {
                                "jsonrpc": "2.0",
                                "id": subscription_id,
                                "method": "eth_subscribe",
                                "params": [
                                    "logs",
                                    {
                                        "address": address_chunk,
                                        "topics": [[EVENT_TOPIC_STRATEGY_REPORTED_V2, EVENT_TOPIC_STRATEGY_REPORTED_V3]],
                                    },
                                ],
                            }
                        )
                    )
                    self._await_subscription_ack(ws, conn, contracts, subscription_id)
                    subscription_id += 1
                now = datetime.now(UTC)
                last_heartbeat_write = now
                _upsert_harvest_sync_state(
                    conn,
                    chain_id=self.chain_id,
                    cursor=None,
                    observed_at=now,
                    payload={
                        "wss_connected": True,
                        "wss_connected_at": now.isoformat(),
                        "wss_heartbeat_at": now.isoformat(),
                        "wss_last_error": None,
                    },
                )
                ws.settimeout(HARVEST_WSS_HEARTBEAT_SEC)
                awaiting_heartbeat = False
                while not self._stop_event.is_set():
                    if self._restart.is_set():
                        self._restart.clear()
                        raise RuntimeError("contract_set_changed")
                    try:
                        opcode, frame = ws.recv_data_frame(control_frame=True)
                    except websocket.WebSocketTimeoutException:
                        if awaiting_heartbeat:
                            raise RuntimeError("harvest_wss_heartbeat_timeout") from None
                        ws.ping()
                        awaiting_heartbeat = True
                        continue
                    if opcode == websocket.ABNF.OPCODE_CLOSE:
                        raise RuntimeError("harvest_wss_peer_closed")
                    awaiting_heartbeat = False
                    updated = False
                    if opcode in (websocket.ABNF.OPCODE_TEXT, websocket.ABNF.OPCODE_BINARY):
                        updated = self._handle_wss_message(conn, contracts, frame.data)
                    if not updated:
                        heartbeat_at = datetime.now(UTC)
                        persist_interval = max(
                            HARVEST_WSS_HEARTBEAT_SEC,
                            HARVEST_WSS_HEARTBEAT_PERSIST_SEC,
                        )
                        if (heartbeat_at - last_heartbeat_write).total_seconds() >= persist_interval:
                            last_heartbeat_write = heartbeat_at
                            _upsert_harvest_sync_state(
                                conn, chain_id=self.chain_id, cursor=None, observed_at=heartbeat_at,
                                payload={"wss_connected": True, "wss_heartbeat_at": heartbeat_at.isoformat()},
                            )
        finally:
            try:
                ws.close()
            except Exception:
                pass

    def _await_subscription_ack(
        self,
        ws: websocket.WebSocket,
        conn: psycopg.Connection,
        contracts: dict[str, str],
        expected_id: int,
    ) -> None:
        deadline = time.monotonic() + HARVEST_WSS_CONNECT_TIMEOUT_SEC
        while not self._stop_event.is_set():
            if self._restart.is_set():
                self._restart.clear()
                raise RuntimeError("contract_set_changed")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("harvest_wss_subscribe_timeout")
            ws.settimeout(min(remaining, 1.0))
            try:
                opcode, frame = ws.recv_data_frame(control_frame=True)
            except websocket.WebSocketTimeoutException:
                continue
            if opcode == websocket.ABNF.OPCODE_CLOSE:
                raise RuntimeError("harvest_wss_peer_closed")
            if opcode not in (websocket.ABNF.OPCODE_TEXT, websocket.ABNF.OPCODE_BINARY):
                continue
            raw_message = frame.data
            message = json.loads(raw_message)
            if isinstance(message, dict) and message.get("id") == expected_id:
                if message.get("error"):
                    raise RuntimeError(f"harvest_wss_subscribe_error:{message['error']}")
                return
            self._handle_wss_payload(conn, contracts, message)
        raise RuntimeError("harvest_wss_stopped")

    def _handle_wss_message(
        self,
        conn: psycopg.Connection,
        contracts: dict[str, str],
        raw_message: object,
    ) -> bool:
        if isinstance(raw_message, bytes):
            raw_message = raw_message.decode("utf-8")
        message = json.loads(raw_message)
        return self._handle_wss_payload(conn, contracts, message)

    def _handle_wss_payload(
        self,
        conn: psycopg.Connection,
        contracts: dict[str, str],
        message: object,
    ) -> bool:
        if not isinstance(message, dict):
            return False
        params = message.get("params")
        if not isinstance(params, dict):
            return False
        result = params.get("result")
        if not isinstance(result, dict):
            return False
        vault_address = str(result.get("address", "")).lower()
        vault_version = contracts.get(vault_address)
        if not vault_version:
            return False
        row = _parse_harvest_row(
            chain_id=self.chain_id,
            vault_address=vault_address,
            vault_version=vault_version,
            log=result,
        )
        if row is None:
            return False
        inserted = _upsert_vault_harvests(conn, [row])
        if inserted > 0:
            _notify_harvest_rows(conn, [row])
        seen_at = datetime.now(UTC)
        _upsert_harvest_sync_state(
            conn,
            chain_id=self.chain_id,
            cursor=None,
            observed_at=seen_at,
            payload={
                "wss_connected": True,
                "wss_heartbeat_at": seen_at.isoformat(),
                "wss_last_seen_block": row["block_number"],
                "wss_last_seen_at": seen_at.isoformat(),
            },
        )
        return True


class HarvestWssManager:
    def __init__(self) -> None:
        self._listeners: dict[int, HarvestWssListener] = {}

    def refresh(self, targets: dict[int, dict[str, str]]) -> None:
        if not HARVEST_WSS_ENABLED:
            return
        for chain_id, contracts in targets.items():
            if not _wss_url_for_chain(chain_id):
                continue
            listener = self._listeners.get(chain_id)
            if listener is None:
                listener = HarvestWssListener(chain_id, contracts)
                self._listeners[chain_id] = listener
                listener.start()
            else:
                listener.update_contracts(contracts)
        stale_chain_ids = sorted(set(self._listeners) - set(targets))
        for chain_id in stale_chain_ids:
            listener = self._listeners.pop(chain_id)
            listener.stop()


def _run_vault_harvests(
    conn: psycopg.Connection,
    *,
    targets: dict[int, dict[str, str]] | None = None,
) -> int:
    started_at = datetime.now(UTC)
    run_id = _insert_run(conn, JOB_VAULT_HARVESTS, started_at)
    inserted_total = 0
    errors: list[str] = []
    try:
        if targets is None:
            targets = _select_harvest_contracts(conn)
        sync_states = _harvest_sync_states(conn, list(targets))
        for chain_id, contracts in targets.items():
            try:
                if not _rpc_url_for_chain(chain_id):
                    errors.append(f"{chain_id}:missing_rpc")
                    continue
                cursor, sync_payload, _ = sync_states.get(chain_id, (None, {}, None))
                now = datetime.now(UTC)
                notifications_primed = bool(sync_payload.get("notifications_primed")) if isinstance(sync_payload, dict) else False
                wss_url = _wss_url_for_chain(chain_id) if HARVEST_WSS_ENABLED else None
                wss_healthy = bool(wss_url) and _harvest_wss_is_healthy(sync_payload, now)
                should_reconcile = not bool(wss_url) or cursor is None or not wss_healthy or _harvest_wss_reconcile_due(sync_payload, now)
                if not should_reconcile:
                    if sync_payload.get("status") != "wss_live" or sync_payload.get("contracts") != len(contracts):
                        _upsert_harvest_sync_state(
                            conn,
                            chain_id=chain_id,
                            cursor=cursor,
                            observed_at=now,
                            payload={
                                "status": "wss_live",
                                "contracts": len(contracts),
                            },
                        )
                    continue
                latest_block = _eth_block_number_for_chain(chain_id)
                start_block = _harvest_http_start_block(
                    chain_id=chain_id,
                    cursor=cursor,
                )
                if start_block > latest_block:
                    _upsert_harvest_sync_state(
                        conn,
                        chain_id=chain_id,
                        cursor=latest_block,
                        observed_at=now,
                        payload={
                            "status": "up_to_date",
                            "contracts": len(contracts),
                            "last_http_reconcile_at": now.isoformat(),
                            "wss_connected": wss_healthy,
                            "notifications_primed": True if cursor is not None else notifications_primed,
                        },
                    )
                    continue
                logging.info(
                    "Vault harvest sync: chain=%s contracts=%s from_block=%s to_block=%s wss_healthy=%s",
                    chain_id,
                    len(contracts),
                    start_block,
                    latest_block,
                    wss_healthy,
                )
                chain_inserted = 0
                block_span = _harvest_block_span_for_chain(chain_id)
                max_block_span = block_span
                current_block = start_block
                addresses = sorted(contracts)
                block_ts_cache: dict[int, int] = {}
                while current_block <= latest_block:
                    end_block = min(latest_block, current_block + block_span - 1)
                    try:
                        window_rows: list[dict[str, object]] = []
                        for address_chunk in _chunked(addresses, 100):
                            logs = _eth_get_logs_for_chain(
                                chain_id,
                                addresses=address_chunk,
                                from_block=current_block,
                                to_block=end_block,
                                topics=[[EVENT_TOPIC_STRATEGY_REPORTED_V2, EVENT_TOPIC_STRATEGY_REPORTED_V3]],
                            )
                            for log in logs:
                                vault_address = str(log.get("address", "")).lower()
                                vault_version = contracts.get(vault_address)
                                if not vault_version:
                                    continue
                                row = _parse_harvest_row(
                                    chain_id=chain_id,
                                    vault_address=vault_address,
                                    vault_version=vault_version,
                                    log=log,
                                    block_ts_cache=block_ts_cache,
                                )
                                if row is None:
                                    continue
                                window_rows.append(row)
                    except Exception as window_exc:
                        conn.rollback()
                        if block_span <= 1 or not is_log_range_error(window_exc):
                            raise
                        next_block_span = max(1, block_span // 2)
                        logging.warning(
                            "Vault harvest log window retry: chain=%s from_block=%s to_block=%s span=%s next_span=%s error=%s",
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
                    with conn.transaction():
                        chain_inserted += _upsert_vault_harvests(conn, window_rows, commit=False)
                        if is_final_window:
                            _upsert_harvest_sync_state(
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
                                    "last_http_reconcile_at": datetime.now(UTC).isoformat(),
                                    "last_http_mode": "backfill" if cursor is None else ("catchup" if not wss_healthy else "reconcile"),
                                    "wss_connected": wss_healthy,
                                    "notifications_primed": True,
                                    "last_http_error": None,
                                },
                                commit=False,
                            )
                        else:
                            _upsert_harvest_sync_state(
                                conn,
                                chain_id=chain_id,
                                cursor=max(cursor or 0, end_block),
                                observed_at=datetime.now(UTC),
                                payload={"status": "catching_up", "contracts": len(contracts)},
                                commit=False,
                            )
                    if cursor is not None and notifications_primed and window_rows:
                        _notify_harvest_rows(conn, window_rows)
                    current_block = end_block + 1
                    if block_span < max_block_span:
                        block_span = min(max_block_span, block_span + math.ceil((max_block_span - block_span) / 2))
                inserted_total += chain_inserted
            except Exception as chain_exc:
                conn.rollback()
                errors.append(f"{chain_id}:{chain_exc}")
                _upsert_harvest_sync_state(
                    conn,
                    chain_id=chain_id,
                    cursor=None,
                    observed_at=datetime.now(UTC),
                    payload={
                        "status": "failed",
                        "contracts": len(contracts),
                        "last_http_error": str(chain_exc),
                        "last_http_error_at": datetime.now(UTC).isoformat(),
                    },
                )
                logging.exception("Vault harvest chain failed: chain=%s error=%s", chain_id, chain_exc)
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
            "Vault harvest sync complete: status=%s inserted=%s errors=%s",
            status,
            inserted_total,
            len(errors),
        )
        return inserted_total
    except Exception as exc:
        _complete_run(conn, run_id, "failed", inserted_total, json.dumps({"error": str(exc), "errors": errors}))
        logging.exception("Vault harvest sync failed: %s", exc)
        return inserted_total
