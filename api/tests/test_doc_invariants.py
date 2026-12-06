"""Executable contract checks replacing prose invariants from docs/reference.md."""
from __future__ import annotations

from pathlib import Path
import unittest

from app.main import app


DOCUMENTED_GET_ROUTES = {
    "/health",
    "/api/overview-pulse",
    "/api/discover",
    "/api/changes",
    "/api/composition",
    "/api/vaults/{chain_id}/{vault_address}/history",
    "/api/reports",
    "/api/ylockers/rewards",
    "/api/styfi",
    "/api/flex/performance",
    "/api/meta/status",
    "/api/meta/freshness",
    "/api/meta/coverage",
    "/api/meta/protocol-context",
}


class DocInvariantsTest(unittest.TestCase):
    def test_documented_read_api_routes_registered(self) -> None:
        paths = app.openapi()["paths"]
        registered = {path for path, ops in paths.items() if "get" in ops}
        missing = DOCUMENTED_GET_ROUTES - registered
        self.assertEqual(missing, set(), f"Missing documented GET routes: {sorted(missing)}")

    def test_legacy_web_redirects_configured(self) -> None:
        next_config = Path(__file__).resolve().parents[2] / "web" / "next.config.mjs"
        content = next_config.read_text(encoding="utf-8")
        self.assertIn('"/momentum"', content)
        self.assertIn('"/harvests"', content)
        self.assertIn('"/markets?view=changes"', content)
        self.assertIn('"/reports"', content)


if __name__ == "__main__":
    unittest.main()
