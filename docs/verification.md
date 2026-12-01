# Verify yHelper changes

Run these commands from the repository root. You need uv and Python 3.12 for API and worker checks, and Node.js and npm for the dashboard checks. The [web Dockerfile](../web/Dockerfile) uses Node.js 20.

## Run Python checks

Install the API and worker dependencies for the test run.

```bash
PYTHONPATH=.:api:worker uv run --no-project --python 3.12 \
	--with-requirements api/requirements.txt --with-requirements worker/requirements.txt \
	--with pytest pytest api/tests worker/tests
```

## Run service scenarios

Use a local PostgreSQL database where your role can create and drop schemas. Set `FLEX_TEST_DATABASE_URL` to that database. If the variable is unset, the scripts use the connection settings in the root `.env`.

Run the script for the behavior you changed. Each script uses loopback fixtures and creates an isolated PostgreSQL schema. Flex performance simulates an archive RPC on loopback.

```bash
uv run --no-project --python 3.12 \
	--with-requirements api/requirements.txt --with-requirements worker/requirements.txt \
	--with httpx python api/tests/e2e_vault_history.py
```

Replace `api/tests/e2e_vault_history.py` with the script path for another scenario. Look for the result under `reports/`.

| Script | Coverage | Output directory |
| --- | --- | --- |
| [`api/tests/e2e_flex_performance.py`](../api/tests/e2e_flex_performance.py) | Flow-adjusted borrower and lender returns against archive history. | `reports/flex-performance/` |
| [`api/tests/e2e_rates.py`](../api/tests/e2e_rates.py) | Verified staking ranges, Vote Boost, unavailable sources, net vault estimates, and locked-vault accounting. | `reports/rate-fixes/` |
| [`api/tests/e2e_vault_history.py`](../api/tests/e2e_vault_history.py) | APY windows, missing points, stored fallback, caching, and concurrent requests. | `reports/vault-detail/` |
| [`worker/tests/e2e_resilience.py`](../worker/tests/e2e_resilience.py) | Repeated upstream failures, SQL timeout recovery, heartbeat races, reconnects, and credential redaction in diagnostics. Outbound notifications are disabled. | `reports/worker-resilience-fix/` |
| [`worker/tests/e2e_efficiency.py`](../worker/tests/e2e_efficiency.py) | Corrected and unchanged data, daily repair, discovery restarts, partial deployments, hourly gaps, epoch rollover, retention, and retry isolation. Webhook fixtures use loopback. | `reports/worker-efficiency-e2e/` |
| [`worker/tests/e2e_networking.py`](../worker/tests/e2e_networking.py) | Contiguous harvest catchup, SQL and subscribe deadlines, retry throttling, and API responsiveness during slow duplicate archive reads. | `reports/network-resilience-fix/` |
| [`worker/tests/e2e_http_deadlines.py`](../worker/tests/e2e_http_deadlines.py) | HTTP and TLS transfer deadlines and archive-slot recovery using a local certificate authority. | `reports/http-deadline-fix/` |

## Check the dashboard in Chromium

The full suite needs a local API on port 8000 with indexed Flex markets, history, and activity. For a new stack, set `FLEX_SYNC_ENABLED=1` in `.env`. Set `ETH_RPC_URL` to an Ethereum archive RPC in the same file. Start Compose and wait for the worker to backfill Flex history.

1. Install the web dependencies and run lint and build.

   ```bash
   npm --prefix web ci
   npm --prefix web run lint
   YHELPER_API_PROXY_TARGET=http://127.0.0.1:8000 npm --prefix web run build
   ```

2. Start the production build on port 3020. `YHELPER_API_INTERNAL_URL` gives server-rendered images access to the local API.

   ```bash
   YHELPER_API_INTERNAL_URL=http://127.0.0.1:8000 npm --prefix web run start -- --hostname 127.0.0.1 --port 3020
   ```

3. In another terminal, use the [test database settings](#run-service-scenarios) and generate both browser fixtures. Expect `reports/flex-performance/api-results.json` and `reports/rate-fixes/api-results.json`.

	```bash
	uv run --no-project --python 3.12 \
		--with-requirements api/requirements.txt --with httpx \
		python api/tests/e2e_flex_performance.py
	uv run --no-project --python 3.12 \
		--with-requirements api/requirements.txt --with-requirements worker/requirements.txt \
		--with httpx python api/tests/e2e_rates.py
	```

4. Run the browser suite. If Playwright's browser is missing, run `npm --prefix web exec -- playwright install chromium`. To reuse installed Chromium, set `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` to its executable path.

   ```bash
   YHELPER_TEST_URL=http://127.0.0.1:3020 npm --prefix web run test:ui
   ```

The suite covers navigation with failing sources, vault search across API pages, exact report accounting, responsive layout, and keyboard controls.

For a single spec, add `-- <spec-file> --trace on`. Use `vault-history.spec.ts` for vault navigation, chart inspection, responsive layout, and period caching. Use `network-resilience.spec.ts` for browser cancellation and deadlines.

For an interactive development server in place of the production build, run the following command.

```bash
YHELPER_API_PROXY_TARGET=http://127.0.0.1:8000 \
	YHELPER_API_INTERNAL_URL=http://127.0.0.1:8000 \
	npm --prefix web run dev -- --hostname 127.0.0.1 --port 3020
```

## Smoke-test a running deployment

Pass the dashboard origin to the smoke script. The script checks routes through the web proxy and reports the HTTP status of each one.

```bash
python3 scripts/post_deploy_smoke.py --base-url http://127.0.0.1:3010
```

If you need to rebuild only the web service in a local Compose stack, run the following command.

```bash
docker compose up -d --build yhelper-web
```
