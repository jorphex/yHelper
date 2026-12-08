"""HTTP sources -> worker -> disposable PostgreSQL -> real API rate regression.

Run with uv, api/requirements.txt, worker/requirements.txt and --with httpx.
Failure modes: gross/net precedence, valid zero/negative estimates, wrong-kind
locker visibility, double-counted TVL, base-only APR mislabeled as total,
missing/stale price, unfinalized rewards, missing boost reads and empty proposals.
Composition keeps full totals under per-section limits and distinguishes zero
shares from missing coverage.
Locked yvUSD must remain a core product with a combined estimate and realized
return, never compare locker-only PPS, and never duplicate parent TVL. Missing
parent history must leave the estimate visible and realized returns unavailable.
Epoch allocations must include Vote Boost, preserve unknown migrated history,
retry unsynced epochs, and never report stYFIx as an independent main recipient.
"""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from math import copysign
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

import httpx
import psycopg
from eth_utils import keccak
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "reports/rate-fixes"
OUT.mkdir(parents=True, exist_ok=True)
NOW = int(time.time())
TODAY = NOW // 86400 * 86400
WAD, YEAR, EPOCH = 10**18, 365 * 86400, 14 * 86400
BASE = 160 * 100 * EPOCH * WAD // YEAR
STAKING = "0x95547ede56cf74b73dd78a37f547127dffda6113"
BOOST = "0xa139250bcb3880a97c75fd4287d5bf2a6caf98a3"
REWARD = "0xbe53a351b2ee341bdb0c8e2c61508e96b7b36204"
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
UNLOCKED = "0x696d02db93291651ed510704c9b286841d506987"
LOCKED = "0xaaafea48472f77563961cdb53291dedfb46f9040"
CRV = "0xbf319ddc2edc1eb6fdf9910e39b37be221c8805f"
MODE = "valid"
SOURCES = {
    "meta": {"timestamp": NOW, "epoch": 18, "blockNumber": 100},
    "global": {
        "yfi": {
            "priceCts": "200000",
            "priceStatus": "fresh",
            "priceStale": False,
            "priceSource": "chainlink:yfi-usd",
            "priceFeed": "0xA027702dbb89fbd58938e4324ac03B58d812b0E1",
            "priceUpdatedAt": NOW,
            "priceMaxAgeSeconds": 86400,
        },
        "rewards": {"pps": str(WAD)},
    },
    "styfi": {"current": {"aprBps": "800", "rewards": str(BASE)}, "projected": {"aprBps": "1100"}},
    "styfix": {"current": {"aprBps": "800", "rewards": str(BASE * 3 // 10)}, "projected": {"aprBps": "1100"}},
}
VAULTS = [
    {
        "address": address,
        "chainId": 1,
        "symbol": symbol,
        "apiVersion": "3.0.4",
        "kind": kind,
        "origin": "yearn",
        "inclusion": {"isYearn": True},
        "isHidden": False,
        "isRetired": False,
        "tvl": tvl,
        "asset": {"address": UNLOCKED if address == LOCKED else USDC, "symbol": "yvUSD" if address == LOCKED else "USDC", "decimals": 6},
        "performance": performance,
    }
    for address, symbol, kind, tvl, performance in [
        (
            UNLOCKED,
            "yvUSD",
            "Multi Strategy",
            1000,
            {"estimated": {"apy": 0.0602}, "oracle": {"apy": 0.0611, "netAPY": 0.0611}},
        ),
        (
            LOCKED,
            "Locked yvUSD",
            "None",
            400,
            {"estimated": {"apy": 0.0773}, "oracle": {"apy": 0.0156, "netAPY": 0.0156}},
        ),
        (
            CRV,
            "yvcrvUSD-2",
            "Multi Strategy",
            500,
            {"oracle": {"apy": 0.0696, "netAPY": 0.0625}},
        ),
    ]
]
SIGNATURES = {
    keccak(text=s)[:4].hex(): s
    for s in [
        "epoch()",
        "last_epoch()",
        "token()",
        "decimals()",
        "symbol()",
        "asset()",
        "convertToAssets(uint256)",
        "total_weight_cursor()",
        "total_weight_entries(uint256)",
        "components(address)",
        "rewards(address,uint256)",
        "packed_total_weights(uint256)",
        "num_proposals(uint256)",
        "weight(uint256,address)",
        "balanceOf(address)",
        "totalSupply()",
        "totalAssets()",
        "genesis()",
        "epoch_rewards(uint256)",
        "num_votes(uint256,address)",
    ]
}


class Upstream(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        data = json.loads(json.dumps(SOURCES))
        if MODE == "stale_price":
            data["global"]["yfi"]["priceUpdatedAt"] = NOW - 90000
        self.send(VAULTS if self.path == "/vaults" else data)

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if isinstance(request, dict) and "query" in request:
            variables = request["variables"]

            def points(address, humanized=False):
                if address == UNLOCKED and MODE == "no_parent":
                    return []
                return [
                    {
                        "time": TODAY - (119 - day) * 86400,
                        "value": (1 if humanized else 10**6) * (
                            1.02 ** (min(day, 112) / 365) * 1.04 ** (max(0, day - 112) / 365)
                            if address == LOCKED else 1.06 ** (day / 365)
                        ),
                    }
                    for day in range(120)
                    if TODAY - (119 - day) * 86400 >= (variables.get("timestamp") or variables.get("start") or 0)
                ]

            address = variables["address"]
            if "label" in variables:
                return self.send({"data": {"timeseries": points(address)}})
            return self.send({"data": {
                "pps": points(address, True),
                "tvl": [{"time": p["time"], "value": 400} for p in points(address, True)],
                "parentPps": points(UNLOCKED, True) if variables.get("includeParent") else None,
            }})

        def handle_rpc(item):
            method, params = item["method"], item["params"]
            if method == "eth_chainId":
                result = "0x1"
            elif method == "eth_getBlockByNumber":
                result = {"number": "0x64", "timestamp": hex(NOW), "hash": "0x" + "a" * 64}
            else:
                assert method == "eth_call" and params[1] in ("0x64", "latest")
                call = params[0]
                signature = SIGNATURES[call["data"][2:10]]
                if signature == "symbol()":
                    result = "0x" + f"{32:064x}{8:064x}" + b"yvUSDC-1".hex().ljust(64, "0")
                    return {"jsonrpc": "2.0", "id": item["id"], "result": result}
                arg = call["data"][10:]
                boost = BOOST[2:] in arg.lower()
                values = {
                    "epoch()": [18],
                    "last_epoch()": [17 if MODE == "unfinalized" else 18],
                    "token()": [int(REWARD, 16)],
                    "decimals()": [6 if call["to"].lower() == USDC else 18],
                    "asset()": [int(USDC, 16)],
                    "convertToAssets(uint256)": [10**6],
                    "total_weight_cursor()": [1, 0],
                    "total_weight_entries(uint256)": [17, 100 * WAD],
                    "components(address)": [1, 18, 6 if boost else 4, 1],
                    "rewards(address,uint256)": [BASE * 3 // 2 if boost else BASE],
                    "packed_total_weights(uint256)": [
                        (600 * WAD // 10**10) << (50 * (17 % 5))
                    ],
                    "num_proposals(uint256)": [0 if MODE == "no_proposals" else 6],
                    "num_votes(uint256,address)": [6],
                    "weight(uint256,address)": [60 * WAD],
                    "balanceOf(address)": [10 * WAD],
                    "totalSupply()": [10 * WAD],
                    "totalAssets()": [10 * WAD],
                    "genesis()": [TODAY - 18 * EPOCH],
                    "epoch_rewards(uint256)": [BASE * 9 // 2],
                }[signature]
                if MODE == "missing_boost" and boost:
                    return {
                        "jsonrpc": "2.0",
                        "id": item["id"],
                        "error": {"code": -32000, "message": "Unavailable"},
                    }
                result = "0x" + "".join(f"{v:064x}" for v in values)
            return {"jsonrpc": "2.0", "id": item["id"], "result": result}

        if isinstance(request, list):
            return self.send([handle_rpc(item) for item in request])
        self.send(handle_rpc(request))


def check_composition(client: httpx.Client, dsn: str) -> None:
    with psycopg.connect(dsn) as connection:
        connection.execute("""
            WITH added AS (
                INSERT INTO vault_dim (
                    chain_id, vault_address, token_symbol, tvl_usd, kind, version,
                    catalog_is_yearn, is_hidden, is_retired, raw
                )
                SELECT chain_id, '0x' || lpad(to_hex(chain_id), 40, '0'), token_symbol,
                       tvl_usd, 'Multi Strategy', '3.0.4', TRUE, FALSE, FALSE, '{}'::jsonb
                FROM (VALUES (10, 'WETH', 400), (100, 'WBTC', 200), (137, 'OTHER', 100),
                             (8453, 'NEGZERO', '-0'::double precision)) AS input(chain_id, token_symbol, tvl_usd)
                RETURNING chain_id, vault_address
            )
            INSERT INTO vault_metrics_latest (chain_id, vault_address, as_of)
            SELECT chain_id, vault_address, NOW() FROM added
            """)

    response = client.get("/api/composition", params={"universe": "raw", "top_n": 3})
    limited = response.raise_for_status().json()
    assert limited["summary"] == {"vaults": 6, "total_tvl_usd": 2200}
    assert [row["chain_id"] for row in limited["chains"]] == [1, 10, 100]
    assert [row["category"] for row in limited["categories"]] == ["stablecoins", "eth", "bitcoin"]
    assert [row["token_symbol"] for row in limited["tokens"]] == ["USDC", "WETH", "WBTC"]
    for section in ("chains", "categories", "tokens"):
        assert [row["share_tvl"] for row in limited[section]] == [1500 / 2200, 400 / 2200, 200 / 2200]

    response = client.get("/api/composition", params={"universe": "raw", "min_tvl_usd": 2201})
    empty = response.raise_for_status().json()
    assert empty["summary"] == {"vaults": 0, "total_tvl_usd": None}
    assert empty["chains"] == empty["categories"] == empty["tokens"] == []

    response = client.get("/api/composition", params={"universe": "raw"})
    full = response.raise_for_status().json()
    zero = next(row for row in full["tokens"] if row["token_symbol"] == "NEGZERO")
    assert zero["tvl_usd"] == 0 and copysign(1, zero["tvl_usd"]) == -1, zero
    assert zero["share_tvl"] == 0 and copysign(1, zero["share_tvl"]) == 1, zero


def main():
    global MODE
    spec = importlib.util.spec_from_file_location(
        "connection", ROOT / "api/tests/e2e_flex_performance.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    base_dsn = module.dsn()
    schema = "rates_e2e_" + uuid.uuid4().hex[:12]
    parts = urlsplit(base_dsn)
    query = parse_qs(parts.query)
    query["options"] = [f"-csearch_path={schema}"]
    scoped = urlunsplit(
        (
            parts.scheme,
            parts.netloc,
            parts.path,
            urlencode(query, doseq=True),
            parts.fragment,
        )
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    upstream = f"http://127.0.0.1:{server.server_port}"
    os.environ.update(
        DATABASE_URL=scoped,
        ETH_RPC_URL=upstream,
        STYFI_SITE_GLOBAL_DATA_URL=upstream + "/global-data",
        KONG_REST_VAULTS_URL=upstream + "/vaults",
        KONG_GQL_URL=upstream,
        KONG_MIN_TVL_USD="0",
        KONG_MAX_VAULTS="10",
    )
    sys.path.insert(0, str(ROOT / "worker"))
    from worker.config import DDL, UPSERT_SQL
    from worker.kong import _fetch_kong_snapshot, _normalize_kong_snapshot, _run_kong_ingestion
    from worker.styfi import _fetch_styfi_site_reward_state, _run_styfi_snapshot

    proc = None
    try:
        with psycopg.connect(base_dsn, autocommit=True) as connection:
            connection.execute(f"CREATE SCHEMA {schema}")
        with psycopg.connect(scoped, autocommit=True) as connection:
            connection.execute(DDL)
            connection.execute(
                "INSERT INTO styfi_epoch_stats (chain_id,epoch,epoch_start,reward_total_raw,reward_styfi_raw,reward_styfix_raw,reward_veyfi_raw,reward_liquid_lockers_raw) VALUES (1,7,NOW(),%s,%s,0,%s,%s)",
                (BASE * 9 // 2, BASE, BASE, BASE),
            )
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with (OUT / "api.log").open("w") as log:
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--lifespan",
                    "off",
                    "--port",
                    str(port),
                ],
                env={**os.environ, "PYTHONPATH": os.pathsep.join((str(ROOT / "api"), str(ROOT)))},
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}", timeout=20
            ) as client:
                for _ in range(100):
                    try:
                        if client.get("/health").status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.1)
                results = {}
                for mode in (
                    "valid",
                    "stale_price",
                    "unfinalized",
                    "missing_boost",
                    "no_proposals",
                ):
                    MODE = mode
                    state = _fetch_styfi_site_reward_state()
                    with psycopg.connect(scoped, autocommit=True) as connection:
                        connection.execute(
                            "INSERT INTO styfi_sync_state(stream_name,chain_id,payload) VALUES ('styfi_reward_epoch',1,%s) ON CONFLICT(stream_name) DO UPDATE SET payload=excluded.payload",
                            (
                                Jsonb(
                                    {
                                        "current_reward_state": state,
                                        "reward_token": {
                                            "address": REWARD,
                                            "symbol": "yvUSDC-1",
                                            "decimals": 18,
                                        },
                                    }
                                ),
                            ),
                        )
                    response = client.get(
                        "/api/styfi", params={"include_history": "false"}
                    )
                    assert response.status_code == 200, response.text
                    result = response.json()["current_reward_state"]
                    results[mode] = result
                    if mode == "valid":
                        assert abs(result["styfi_base_apr"] - 0.08) < 1e-7
                        assert abs(result["styfi_estimated_max_apr"] - 0.20) < 1e-7
                        assert abs(result["styfix_current_apr"] - 0.20) < 1e-7
                    elif mode == "no_proposals":
                        assert (
                            abs(result["styfi_max_apr"] - result["styfi_base_apr"])
                            < 1e-7
                        )
                    else:
                        assert (
                            result["styfi_estimated_max_apr"] is None
                            and result["styfix_current_apr"] is None
                        ), mode
                legacy = client.get("/api/styfi").json()
                old_epoch = next(e for e in legacy["series"]["epochs"] if e["epoch"] == 7)
                assert old_epoch["is_finalized"] is None and old_epoch["reward_vote_boost"] is None
                assert old_epoch["reward_styfi"] is None, "Unverified migrated rows must not look complete"
                MODE = "unfinalized"
                with psycopg.connect(scoped) as connection:
                    _run_styfi_snapshot(connection)
                pending_epochs = client.get("/api/styfi").json()
                pending = next(e for e in pending_epochs["series"]["epochs"] if e["epoch"] == 17)
                assert pending["is_finalized"] is False and pending["reward_vote_boost"] is None
                assert pending["reward_styfi"] is None and pending["reward_total"] > 0
                assert pending_epochs["component_split_latest_completed"]["epoch"] == 16
                MODE = "valid"
                with psycopg.connect(scoped) as connection:
                    _run_styfi_snapshot(connection)
                allocations = client.get("/api/styfi").json()
                completed = next(e for e in allocations["series"]["epochs"] if e["epoch"] == 17)
                assert completed["is_finalized"] is True and completed["reward_styfix"] is None
                assert abs(completed["reward_vote_boost"] - BASE * 3 / 2 / WAD) < 1e-8
                assert abs(sum(completed[k] for k in ("reward_styfi", "reward_veyfi", "reward_liquid_lockers", "reward_vote_boost")) - completed["reward_total"]) < 1e-8
                assert allocations["component_split_latest_completed"]["epoch"] == 17
                assert [e["component"] for e in allocations["component_split_latest_completed"]["rows"]] == ["Staking (includes stYFIx)", "Migrated veYFI", "Liquid lockers", "Vote Boost"]
                assert next(e for e in allocations["series"]["epochs"] if e["epoch"] == 7)["reward_vote_boost"] is not None, "Incomplete cached history must refresh without waiting a day"
                rows = _normalize_kong_snapshot(_fetch_kong_snapshot()[0])
                with (
                    psycopg.connect(scoped, autocommit=True) as connection,
                    connection.cursor() as cursor,
                ):
                    cursor.executemany(UPSERT_SQL, rows)
                    MODE = "valid"
                    _run_kong_ingestion(connection)
                response = client.get(
                    "/api/discover",
                    params={"universe": "raw", "min_tvl_usd": 0, "min_points": 0},
                )
                assert response.status_code == 200, response.text
                discover = response.json()
                assert len(discover["rows"]) == 3
                assert {r["vault_address"]: r["est_apy"] for r in discover["rows"]} == {
                    UNLOCKED: 0.0602, LOCKED: 0.0773, CRV: 0.0625,
                }
                response = client.get("/api/discover", params={"universe": "raw", "token_symbol": " uSdC ", "limit": 1})
                assert response.status_code == 200, response.text
                filtered = response.json()
                assert filtered["filters"]["token_symbol"] == "USDC"
                assert filtered["pagination"]["total"] == 2
                assert [row["vault_address"] for row in filtered["rows"]] == [UNLOCKED]
                assert filtered["summary"]["total_tvl_usd"] == 1500
                locked = next(r for r in discover["rows"] if r["symbol"] == "Locked yvUSD")
                expected_30d = 1.06 * 1.02 ** (23 / 30) * 1.04 ** (7 / 30) - 1
                assert abs(locked["realized_apy_30d"] - expected_30d) < 1e-8
                assert locked["aggregate_tvl_usd"] == 0
                assert discover["summary"]["total_tvl_usd"] == 1500, (
                    "A wrapper must not count its underlying TVL twice"
                )
                core = client.get("/api/discover", params={"universe": "core", "min_tvl_usd": 0}).json()
                assert any(r["vault_address"] == LOCKED for r in core["rows"])
                changes = client.get("/api/changes", params={"min_tvl_usd": 0}).json()
                assert changes["summary"]["vaults_with_change"] == 3
                assert changes["summary"]["tracked_tvl_usd"] == 1500
                mover = next(r for r in changes["movers"]["risers"] if r["vault_address"] == LOCKED)
                assert abs(mover["realized_apy_window"] - 0.1024) < 1e-8
                assert abs(mover["realized_apy_prev_window"] - 0.0812) < 1e-8
                assert mover["est_apy"] == 0.0773 and mover["aggregate_tvl_usd"] == 0
                with psycopg.connect(scoped, autocommit=True) as connection:
                    connection.execute("DELETE FROM pps_timeseries WHERE vault_address=%s", (UNLOCKED,))
                    MODE = "no_parent"
                    _run_kong_ingestion(connection)
                missing = client.get("/api/discover", params={"min_tvl_usd": 0}).json()
                missing_locked = next(r for r in missing["rows"] if r["vault_address"] == LOCKED)
                assert missing_locked["est_apy"] == 0.0773 and missing_locked["realized_apy_30d"] is None
                history_url = f"/api/vaults/1/{LOCKED}/history"
                missing_history = client.get(history_url).json()
                assert all(p["apy_7d"] is None and p["pps"] is None for p in missing_history["points"])
                with psycopg.connect(scoped, autocommit=True) as connection:
                    MODE = "valid"
                    _run_kong_ingestion(connection)
                time.sleep(16)  # Expire the real API's partial-history cooldown.
                history = client.get(history_url).json()
                assert history["pps_asset_symbol"] == "USDC"
                assert history["vault"]["token_symbol"] == "yvUSD"
                assert abs(history["points"][-1]["apy_7d"] - 0.1024) < 1e-8
                assert history["points"][-1]["pps"] > 1.02 ** (112 / 365) * 1.04 ** (7 / 365)
                check_composition(client, scoped)
                (OUT / "api-results.json").write_text(
                    json.dumps(
                        {"passed": True, "staking": results, "discover": discover, "core": core, "changes": changes, "missing_parent": missing_history, "locked_history": history, "epoch_allocations": allocations, "pending_allocations": pending_epochs, "legacy_allocations": legacy},
                        indent=2,
                    )
                    + "\n"
                )
                print("Rate HTTP/worker/PostgreSQL/API E2E passed")
    finally:
        if proc:
            proc.terminate()
            proc.wait(timeout=10)
        server.shutdown()
        with psycopg.connect(base_dsn, autocommit=True) as connection:
            connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")


if __name__ == "__main__":
    main()
