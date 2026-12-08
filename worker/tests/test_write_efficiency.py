from __future__ import annotations

import os
import unittest
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import psycopg
from psycopg.conninfo import make_conninfo

from worker import flex_api, harvests, kong, notifications, product_activity, ylockers
from worker.config import (
    DDL,
    JOB_KONG_PPS,
    JOB_KONG_SNAPSHOT,
    JOB_PRODUCT_ACTIVITY,
    JOB_PROTOCOL_TVL,
)


def _postgres_dsn() -> str | None:
    if os.getenv("DATABASE_URL"):
        return os.environ["DATABASE_URL"]
    for candidate in (
        "postgresql://yhelper:change_me@127.0.0.1:5432/yhelper",
        "postgresql://yhelper:yhelper@127.0.0.1:5432/yhelper",
    ):
        try:
            with psycopg.connect(candidate, connect_timeout=2) as conn:
                conn.execute("SELECT 1")
            return candidate
        except Exception:
            continue
    return None


class _CommitCountingConnection:
    """Wrap a psycopg connection to count explicit commits and transaction blocks."""

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn
        self.commits = 0
        self.transactions = 0

    def commit(self) -> None:
        self.commits += 1
        self._conn.commit()

    def transaction(self, *args, **kwargs):
        self.transactions += 1
        return self._conn.transaction(*args, **kwargs)

    def __getattr__(self, name: str):
        return getattr(self._conn, name)


class WorkerWriteEfficiencyTests(unittest.TestCase):
    base_dsn: str | None = None

    @classmethod
    def setUpClass(cls) -> None:
        cls.base_dsn = _postgres_dsn()
        if cls.base_dsn is None:
            raise unittest.SkipTest("PostgreSQL is not reachable for write-efficiency tests")

    def setUp(self) -> None:
        assert self.base_dsn is not None
        self.schema = f"write_eff_{uuid.uuid4().hex[:12]}"
        self.scoped_dsn = make_conninfo(self.base_dsn, options=f"-csearch_path={self.schema}")
        with psycopg.connect(self.base_dsn, autocommit=True) as conn:
            conn.execute(f"CREATE SCHEMA {self.schema}")
        with psycopg.connect(self.scoped_dsn, autocommit=True) as conn:
            conn.execute(DDL)
        self.conn = psycopg.connect(self.scoped_dsn)

    def tearDown(self) -> None:
        self.conn.close()
        assert self.base_dsn is not None
        with psycopg.connect(self.base_dsn, autocommit=True) as conn:
            conn.execute(f"DROP SCHEMA IF EXISTS {self.schema} CASCADE")

    def test_kong_ingestion_batches_transactions_and_skips_noop_metric_updates(self) -> None:
        kong.PPS_REPAIRS.clear()
        with self.conn.cursor() as cur:
            for idx in range(5):
                addr = f"0x{idx + 1:040x}"
                cur.execute(
                    """
                    INSERT INTO vault_dim (chain_id, vault_address, tvl_usd, active, raw)
                    VALUES (1, %s, 1000000, TRUE, '{}'::jsonb)
                    """,
                    (addr,),
                )
        self.conn.commit()

        base_ts = int(datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        series = [(base_ts - (30 - i) * 86400, 1.0 + i * 0.001) for i in range(31)]

        wrapped = _CommitCountingConnection(self.conn)
        with (
            patch.object(kong, "_fetch_kong_pps", return_value=series),
            patch.object(kong, "_fetch_kong_series", return_value=series[-3:]),
            patch.object(kong, "KONG_SLEEP_BETWEEN_REQ_MS", 0),
        ):
            _, stored_1, metrics_1 = kong._run_kong_ingestion(wrapped)
            self.assertEqual(stored_1, 5 * len(series))
            self.assertEqual(metrics_1, 5)
            # 1 (_insert_run) + 1 (preload read release) + 1 (batch write txn) + 1 (_complete_run)
            self.assertLessEqual(wrapped.commits + wrapped.transactions, 5)

            xmins_before = self.conn.execute(
                "SELECT vault_address, xmin::text FROM vault_metrics_latest ORDER BY vault_address"
            ).fetchall()
            pps_xmins_before = self.conn.execute(
                "SELECT SUM(xmin::text::bigint) FROM pps_timeseries"
            ).fetchone()[0]
            self.conn.commit()

            wrapped.commits = 0
            wrapped.transactions = 0
            _, stored_2, metrics_2 = kong._run_kong_ingestion(wrapped)
            self.assertEqual(stored_2, 0)
            self.assertEqual(metrics_2, 0)
            self.assertLessEqual(wrapped.commits + wrapped.transactions, 5)

            xmins_after = self.conn.execute(
                "SELECT vault_address, xmin::text FROM vault_metrics_latest ORDER BY vault_address"
            ).fetchall()
            pps_xmins_after = self.conn.execute(
                "SELECT SUM(xmin::text::bigint) FROM pps_timeseries"
            ).fetchone()[0]
            self.assertEqual(xmins_after, xmins_before)
            self.assertEqual(pps_xmins_after, pps_xmins_before)

    def test_alert_state_evaluation_batches_writes_and_skips_noop_updates(self) -> None:
        now = datetime.now(UTC)
        with self.conn.cursor() as cur:
            for job_name in (JOB_KONG_SNAPSHOT, JOB_KONG_PPS, JOB_PROTOCOL_TVL, JOB_PRODUCT_ACTIVITY):
                cur.execute(
                    """
                    INSERT INTO ingestion_runs (job_name, started_at, ended_at, status, records)
                    VALUES (%s, %s, %s, 'success', 1)
                    """,
                    (job_name, now - timedelta(minutes=2), now - timedelta(minutes=1)),
                )
        self.conn.commit()

        wrapped = _CommitCountingConnection(self.conn)
        with (
            patch.object(notifications, "ALERT_TELEGRAM_BOT_TOKEN", ""),
            patch.object(notifications, "ALERT_TELEGRAM_CHAT_ID", ""),
            patch.object(notifications, "ALERT_DISCORD_WEBHOOK_URL", ""),
        ):
            notifications._evaluate_alerts(wrapped)
            # 1 read-release commit + 1 batched transaction for all 4 alerts + prune.
            self.assertEqual(wrapped.commits, 1)
            self.assertEqual(wrapped.transactions, 1)

            xmins_before = self.conn.execute(
                "SELECT alert_key, xmin::text FROM alert_state ORDER BY alert_key"
            ).fetchall()
            self.assertEqual(len(xmins_before), 4)
            self.conn.commit()

            wrapped.commits = 0
            wrapped.transactions = 0
            notifications._evaluate_alerts(wrapped)
            xmins_after = self.conn.execute(
                "SELECT alert_key, xmin::text FROM alert_state ORDER BY alert_key"
            ).fetchall()
            self.assertEqual(xmins_after, xmins_before)

            # Direct SQL upsert with identical meaningful fields must also skip the update.
            notifications._upsert_alert_state(
                self.conn,
                alert_key=f"ingestion_stale:{JOB_KONG_SNAPSHOT}",
                job_name=JOB_KONG_SNAPSHOT,
                status="ok",
                threshold_seconds=notifications.ALERT_STALE_SECONDS,
                current_age_seconds=999,
                last_success_at=now - timedelta(minutes=1),
                last_fired_at=None,
                last_recovered_at=None,
                last_notified_at=None,
                notify_channels=[],
                notify_result={"attempted": [], "delivered": [], "errors": []},
            )
            xmins_after_direct = self.conn.execute(
                "SELECT alert_key, xmin::text FROM alert_state ORDER BY alert_key"
            ).fetchall()
            self.assertEqual(xmins_after_direct, xmins_before)

    def test_harvest_sync_state_skips_noop_updates_and_wss_live_churn(self) -> None:
        now = datetime.now(UTC)
        harvests._upsert_harvest_sync_state(
            self.conn,
            chain_id=1,
            cursor=100,
            observed_at=now,
            payload={
                "status": "wss_live",
                "contracts": 1,
                "wss_connected": True,
                "wss_heartbeat_at": now.isoformat(),
                "last_http_reconcile_at": now.isoformat(),
            },
        )
        xmin_before = self.conn.execute(
            "SELECT xmin::text FROM vault_harvest_sync_state WHERE chain_id = 1"
        ).fetchone()[0]
        self.conn.commit()

        # Re-upserting with identical cursor + payload must not rewrite the tuple.
        harvests._upsert_harvest_sync_state(
            self.conn,
            chain_id=1,
            cursor=100,
            observed_at=now + timedelta(seconds=30),
            payload={"status": "wss_live", "contracts": 1},
        )
        xmin_after = self.conn.execute(
            "SELECT xmin::text FROM vault_harvest_sync_state WHERE chain_id = 1"
        ).fetchone()[0]
        self.assertEqual(xmin_after, xmin_before)

        # Running _run_vault_harvests when WSS is healthy and reconcile is not due skips DB update.
        with (
            patch.object(harvests, "_rpc_url_for_chain", return_value="http://rpc"),
            patch.object(harvests, "_wss_url_for_chain", return_value="ws://rpc"),
            patch.object(harvests, "HARVEST_WSS_ENABLED", True),
        ):
            harvests._run_vault_harvests(self.conn, targets={1: {"0x" + "1" * 40: "3.0.4"}})
        xmin_after_run = self.conn.execute(
            "SELECT xmin::text FROM vault_harvest_sync_state WHERE chain_id = 1"
        ).fetchone()[0]
        self.assertEqual(xmin_after_run, xmin_before)

    def test_flex_redemption_priorities_commit_in_single_transaction(self) -> None:
        now = datetime.now(UTC)
        markets = [{"market_address": f"0x{idx + 1:040x}"} for idx in range(3)]
        with self.conn.cursor() as cur:
            for m in markets:
                cur.execute(
                    """
                    INSERT INTO flex_market_dim (
                        chain_id, market_address, registry_address, factory_address, contract_version,
                        implementation_address, deployment_block, deployment_time, deployment_tx_hash,
                        endorsement_status, market_status, lender_address, collateral_token_address,
                        collateral_token_symbol, collateral_token_decimals, borrow_token_address,
                        borrow_token_symbol, borrow_token_decimals, sorted_troves_address,
                        dutch_desk_address, auction_address, price_oracle_address, one_pct_raw
                    ) VALUES (
                        1, %s, '0x1', '0x1', '1.1.0', '0x1', 1, %s, '0x1', 'endorsed', 'active',
                        '0x1', '0x1', 'ETH', 18, '0x1', 'USDC', 6, '0x1', '0x1', '0x1', '0x1', 10000
                    )
                    """,
                    (m["market_address"], now),
                )
        self.conn.commit()

        def fake_payload(_url, params):
            return {
                "chain_id": 1,
                "addresses": {"trove_manager": params["trove_manager"]},
                "block_number": 100,
                "block_timestamp": int(now.timestamp()),
                "metrics": {
                    "total_debt": "1000",
                    "idle_liquidity": "500",
                    "redeemable_before_you": [],
                },
            }

        wrapped = _CommitCountingConnection(self.conn)
        with patch.object(flex_api, "_api_payload", side_effect=fake_payload):
            result = flex_api._sync_redemption_priorities(wrapped, markets)
        self.assertEqual(result, {"ready": 3, "failed": 0})
        self.assertEqual(wrapped.commits, 0)
        self.assertEqual(wrapped.transactions, 1)

    def test_product_activity_and_ylockers_skip_noop_updates(self) -> None:
        now = datetime.now(UTC)
        product_activity._upsert_product_activity_sync_state(
            self.conn,
            chain_id=1,
            cursor=500,
            observed_at=now,
            payload={"status": "up_to_date", "contracts": 5},
        )
        pa_xmin = self.conn.execute(
            "SELECT xmin::text FROM product_activity_sync_state WHERE chain_id = 1"
        ).fetchone()[0]
        self.conn.commit()
        product_activity._upsert_product_activity_sync_state(
            self.conn,
            chain_id=1,
            cursor=500,
            observed_at=now + timedelta(minutes=15),
            payload={"status": "up_to_date", "contracts": 5},
        )
        self.assertEqual(
            self.conn.execute(
                "SELECT xmin::text FROM product_activity_sync_state WHERE chain_id = 1"
            ).fetchone()[0],
            pa_xmin,
        )

        ylockers._upsert_sync_state(
            self.conn,
            product="ycrv",
            distributor="0x" + "a" * 40,
            cursor=500,
            observed_at=now,
            payload={"status": "up_to_date", "to_block": 500},
        )
        self.conn.commit()
        yl_xmin = self.conn.execute(
            "SELECT xmin::text FROM ylocker_reward_sync_state WHERE product = 'ycrv'"
        ).fetchone()[0]
        self.conn.commit()
        ylockers._upsert_sync_state(
            self.conn,
            product="ycrv",
            distributor="0x" + "a" * 40,
            cursor=500,
            observed_at=now + timedelta(minutes=15),
            payload={"status": "up_to_date", "to_block": 500},
        )
        self.conn.commit()
        self.assertEqual(
            self.conn.execute(
                "SELECT xmin::text FROM ylocker_reward_sync_state WHERE product = 'ycrv'"
            ).fetchone()[0],
            yl_xmin,
        )


if __name__ == "__main__":
    unittest.main()
