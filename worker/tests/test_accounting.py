from __future__ import annotations

import unittest

from worker.accounting import (
    _parse_nonnegative_decimal,
    _parse_yearn_components,
)


class ProtocolAccountingParserTests(unittest.TestCase):
    def test_numeric_parser_rejects_bool_missing_negative_and_nonfinite(self) -> None:
        for value in (True, None, -1, "NaN", "Infinity", "not-a-number"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                _parse_nonnegative_decimal(value, field="value")

    def test_required_components_cannot_silently_disappear(self) -> None:
        payload = [
            {
                "parentProtocol": "parent#yearn",
                "slug": "yearn-finance",
                "name": "Yearn Finance",
                "tvl": 140,
                "chainTvls": {"Ethereum": 140},
            }
        ]
        with self.assertRaisesRegex(ValueError, "yearn-curating"):
            _parse_yearn_components(payload)

    def test_duplicate_components_and_bad_chain_values_fail_snapshot(self) -> None:
        base = {
            "parentProtocol": "parent#yearn",
            "slug": "yearn-finance",
            "name": "Yearn Finance",
            "tvl": 140,
            "chainTvls": {"Ethereum": 140},
        }
        curating = {
            "parentProtocol": "parent#yearn",
            "slug": "yearn-curating",
            "name": "Yearn Curating",
            "tvl": 60,
            "chainTvls": {"Ethereum": 60},
        }
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            _parse_yearn_components([base, base, curating])
        invalid = {**curating, "chainTvls": {"Ethereum": -1}}
        with self.assertRaisesRegex(ValueError, "chainTvls"):
            _parse_yearn_components([base, invalid])


if __name__ == "__main__":
    unittest.main()
