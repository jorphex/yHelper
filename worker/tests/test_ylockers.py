from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, Mock, patch

from worker import eth, ylockers
from worker.config import EVENT_TOPIC_REWARD_DEPOSITED, YLOCKER_CHAIN_ID, YLOCKER_PRODUCTS
from worker.ylockers import WEEK_SECONDS, _decode_reward_event, _replace_window


def _topic(value: int) -> str:
    return f"0x{value:064x}"


def _address_topic(address: str) -> str:
    return f"0x{address.removeprefix('0x').lower():0>64}"


def _log(*, product: str = "ycrv", depositor: str, shares_raw: int = 2_000_000_000_000_000_001) -> dict[str, object]:
    return {
        "address": YLOCKER_PRODUCTS[product]["distributor"],
        "topics": [EVENT_TOPIC_REWARD_DEPOSITED, _topic(10), _address_topic(depositor)],
        "blockNumber": "0x100",
        "logIndex": "0x2",
        "transactionHash": "0x" + "22" * 32,
        "blockHash": "0x" + "33" * 32,
        "data": f"0x{shares_raw:064x}",
    }


class YlockerEventTests(unittest.TestCase):
    def test_decode_uses_native_cycle_bounds_and_event_block_integer_pps(self) -> None:
        start_time = int(datetime(2026, 8, 6, tzinfo=UTC).timestamp())
        depositor = next(iter(YLOCKER_PRODUCTS["ycrv"]["official_depositors"]))
        row = _decode_reward_event(
            product="ycrv",
            distributor=YLOCKER_PRODUCTS["ycrv"]["distributor"],
            official_depositors={depositor},
            start_time=start_time,
            log=_log(depositor=depositor),
            block={"timestamp": hex(start_time + WEEK_SECONDS * 10 + 123)},
            # Deliberately fractional PPS: integer arithmetic must truncate only
            # the final raw-asset result, never convert through a float.
            pps_raw=1_500_000_000_000_000_001,
        )

        assert row is not None
        self.assertEqual(row["native_week"], 10)
        self.assertEqual(row["cycle_start"], datetime(2026, 10, 15, tzinfo=UTC))
        self.assertEqual(row["cycle_end"], datetime(2026, 10, 22, tzinfo=UTC))
        self.assertEqual(row["block_time"], datetime.fromtimestamp(start_time + WEEK_SECONDS * 10 + 123, UTC))
        self.assertEqual(row["reward_shares_raw"], 2_000_000_000_000_000_001)
        self.assertEqual(row["pps_raw"], 1_500_000_000_000_000_001)
        self.assertEqual(row["reward_assets_raw"], 3_000_000_000_000_000_003)

    def test_decode_classifies_only_allowlisted_depositors_as_official(self) -> None:
        official = next(iter(YLOCKER_PRODUCTS["yyb"]["official_depositors"]))
        outsider = "0x" + "ab" * 20
        kwargs = {
            "product": "yyb",
            "distributor": YLOCKER_PRODUCTS["yyb"]["distributor"],
            "start_time": 0,
            "block": {"timestamp": "0x1"},
            "pps_raw": 10**18,
        }
        official_row = _decode_reward_event(
            official_depositors={official}, log=_log(product="yyb", depositor=official), **kwargs
        )
        outsider_row = _decode_reward_event(
            official_depositors={official}, log=_log(product="yyb", depositor=outsider), **kwargs
        )
        assert official_row is not None
        assert outsider_row is not None
        self.assertIs(official_row["is_official"], True)
        self.assertIs(outsider_row["is_official"], False)

    def test_malformed_event_is_ignored(self) -> None:
        row = _decode_reward_event(
            product="ycrv",
            distributor=YLOCKER_PRODUCTS["ycrv"]["distributor"],
            official_depositors=set(),
            start_time=0,
            log={"topics": []},
            block={"timestamp": "0x1"},
            pps_raw=10**18,
        )
        self.assertIsNone(row)


class YlockerCoverageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = MagicMock()
        self.finalized_at = datetime(2026, 11, 30, 15, tzinfo=UTC)
        self.config = YLOCKER_PRODUCTS["ycrv"]
        self.depositor = next(iter(self.config["official_depositors"]))
        self.log = {**_log(depositor=self.depositor), "blockNumber": hex(750)}
        self.stored_deposit = (
            self.log["transactionHash"], 2, 750, self.log["blockHash"],
            "ycrv", self.config["distributor"], 10, self.depositor, 2_000_000_000_000_000_001,
        )
        self.legacy = {
            "metadata_chain_id": YLOCKER_CHAIN_ID,
            "metadata_distributor": self.config["distributor"],
            "start_time": int(datetime(2025, 1, 2, tzinfo=UTC).timestamp()),
        }
        self.state = Mock(return_value=(950, self.legacy))
        self.find_block = Mock(return_value=700)
        self.logs = Mock(return_value=[])
        self.replace = Mock(return_value=0)
        self.write_state = Mock()
        self.enterContext(patch.multiple(
            ylockers,
            YLOCKER_BLOCK_SPAN=100,
            YLOCKER_REPLAY_BLOCKS=10,
            _sync_state=self.state,
            _find_block_at_or_after=self.find_block,
            _eth_call_uint_for_chain=Mock(return_value=self.legacy["start_time"]),
            _eth_get_logs_for_chain=self.logs,
            _replace_window=self.replace,
            _upsert_sync_state=self.write_state,
        ))

    def _sync(self, finalized_block: int = 1000) -> None:
        ylockers._sync_product(
            self.conn, product="ycrv", config=self.config,
            finalized_block=finalized_block, finalized_at=self.finalized_at,
        )

    def test_initial_backfill_preserves_the_configured_start_without_deposits(self) -> None:
        self.state.return_value = (None, {})
        with patch.object(ylockers, "YLOCKER_BACKFILL_DAYS", 28):
            self._sync()
        start = int((self.finalized_at - timedelta(days=28)).timestamp())
        self.find_block.assert_called_once_with(YLOCKER_CHAIN_ID, start)
        self.assertEqual(self.logs.call_args_list[0].kwargs["from_block"], 700)
        self.assertEqual(self.write_state.call_args.kwargs["payload"]["indexed_from"], start)

    def test_legacy_replay_only_publishes_coverage_after_success(self) -> None:
        self.logs.side_effect = [[], RuntimeError("indexing interrupted")]
        with patch.object(ylockers, "YLOCKER_BACKFILL_DAYS", 180):
            with self.assertRaisesRegex(RuntimeError, "indexing interrupted"):
                self._sync()
            self.conn.commit.assert_not_called()
            self.write_state.assert_not_called()

            self.logs.side_effect = None
            self.logs.reset_mock()
            self._sync()
            self.conn.commit.assert_called_once()
        start = int((self.finalized_at - timedelta(days=180)).timestamp())
        self.assertEqual([call.args for call in self.find_block.call_args_list], [(YLOCKER_CHAIN_ID, start)] * 2)
        self.assertEqual(self.logs.call_args_list[0].kwargs["from_block"], 700)
        self.assertEqual(self.write_state.call_args.kwargs["payload"]["indexed_from"], start)

        self.state.return_value = (1000, {**self.legacy, "indexed_from": start})
        self.logs.reset_mock()
        self.find_block.reset_mock()
        self._sync(finalized_block=1100)
        self.find_block.assert_not_called()
        self.assertEqual(self.logs.call_args_list[0].kwargs["from_block"], 991)
        self.assertEqual(self.write_state.call_args.kwargs["payload"]["indexed_from"], start)

    def test_an_invalid_log_aborts_before_replacing_the_window(self) -> None:
        for changes in (
            {"topics": []},
            {"address": YLOCKER_PRODUCTS["yyb"]["distributor"]},
            {"topics": ["0x" + "11" * 32, _topic(10), _address_topic(self.depositor)]},
            {"transactionHash": "0x"},
            {"transactionHash": "0x" + "z" * 64},
        ):
            with self.subTest(changes=changes):
                self.logs.side_effect = [[{**self.log, **changes}]]
                with patch.object(ylockers, "_eth_get_block_for_chain", return_value=self._header()):
                    with self.assertRaisesRegex(ValueError, "Invalid yLocker deposit log"):
                        self._sync()
        self.replace.assert_not_called()
        self.write_state.assert_not_called()
        self.conn.commit.assert_not_called()

    def _header(self, block_hash: str = "0x" + "33" * 32) -> dict[str, object]:
        return {"number": hex(750), "hash": block_hash, "timestamp": hex(int(self.finalized_at.timestamp()))}

    def test_fork_log_aborts_before_replacing_the_window(self) -> None:
        self.logs.side_effect = [[self.log], [], [], []]
        with patch.object(ylockers, "_eth_get_block_for_chain", return_value=self._header("0x" + "44" * 32)):
            with self.assertRaisesRegex(ValueError, "canonical block"):
                self._sync()
        self.replace.assert_not_called()
        self.write_state.assert_not_called()

    def test_omitted_canonical_deposit_aborts_before_replacing_the_window(self) -> None:
        self.replace.side_effect = _replace_window
        cursor = self.conn.cursor.return_value.__enter__.return_value
        cursor.fetchall.return_value = [self.stored_deposit]
        with patch.object(ylockers, "_eth_get_block_for_chain", return_value=self._header()):
            with self.assertRaisesRegex(ValueError, "Omitted canonical yLocker deposit"):
                self._sync()
        cursor.execute.assert_called_once()
        self.assertIn("SELECT", cursor.execute.call_args.args[0])
        self.write_state.assert_not_called()
        self.conn.commit.assert_not_called()

    def test_changed_canonical_deposit_aborts_before_replacing_the_window(self) -> None:
        self.logs.return_value = [{**self.log, "data": _topic(3 * 10**18)}]
        self.replace.side_effect = _replace_window
        cursor = self.conn.cursor.return_value.__enter__.return_value
        cursor.fetchall.return_value = [self.stored_deposit]
        with patch.object(ylockers, "_eth_get_block_for_chain", return_value=self._header()):
            with self.assertRaisesRegex(ValueError, "Changed canonical yLocker deposit"):
                self._sync()
        cursor.execute.assert_called_once()
        cursor.executemany.assert_not_called()
        self.write_state.assert_not_called()
        self.conn.commit.assert_not_called()

    def test_empty_window_can_remove_a_confirmed_orphan(self) -> None:
        self.replace.side_effect = _replace_window
        cursor = self.conn.cursor.return_value.__enter__.return_value
        orphan = (*self.stored_deposit[:3], "0x" + "44" * 32, *self.stored_deposit[4:])
        cursor.fetchall.side_effect = [[orphan], [], [], []]
        with patch.object(ylockers, "_eth_get_block_for_chain", return_value=self._header()):
            self._sync()
        self.assertIn("DELETE", cursor.execute.call_args_list[1].args[0])
        self.write_state.assert_called_once()

    def test_canonical_replay_replaces_the_same_deposit(self) -> None:
        self.logs.side_effect = [[self.log], [], [], []]
        self.replace.side_effect = _replace_window
        cursor = self.conn.cursor.return_value.__enter__.return_value
        cursor.fetchall.side_effect = [[self.stored_deposit], [], [], []]
        with patch.object(ylockers, "_eth_get_block_for_chain", return_value=self._header()) as read_header:
            self._sync()
        read_header.assert_called_once_with(YLOCKER_CHAIN_ID, 750)
        self.assertEqual(cursor.executemany.call_args.args[1][0]["tx_hash"], self.log["transactionHash"])
        self.write_state.assert_called_once()

    def test_strict_log_fetch_rejects_non_object_entries(self) -> None:
        request = dict(addresses=[self.config["distributor"]], from_block=700, to_block=799, topics=[])
        with (
            patch.object(eth, "_required_rpc_url", return_value="https://rpc.invalid"),
            patch.object(eth, "_eth_rpc_to_url", return_value=[None]),
        ):
            self.assertEqual(eth._eth_get_logs_for_chain(YLOCKER_CHAIN_ID, **request), [])
            with self.assertRaisesRegex(ValueError, "Invalid eth_getLogs entry"):
                eth._eth_get_logs_for_chain(YLOCKER_CHAIN_ID, strict=True, **request)


if __name__ == "__main__":
    unittest.main()
