# yHelper

yHelper is a public Yearn analytics dashboard. Use it to compare vault yields, inspect vault accounting, track yLocker rewards, and review stYFI and Flex activity.

## Run yHelper locally

You need Docker with the Compose plugin. Run the commands from the repository root.

1. Create `.env` if you do not have one.

   ```bash
   test -e .env || cp .env.example .env
   ```

2. Configure yLocker sync in `.env`. The example enables yLocker sync and leaves `ETH_RPC_URL` blank. Choose one of these settings before starting the stack.

   - To sync yLocker rewards, set `ETH_RPC_URL` to an Ethereum RPC endpoint. The endpoint must support historical `eth_call` across the backfill window. `YLOCKER_BACKFILL_DAYS` defaults to 180 days.
   - To run without Ethereum RPC, set `YLOCKER_SYNC_ENABLED=0`.

   The example disables stYFI and Flex ingestion. Configure alerts as needed. If you change the database credentials, update `DATABASE_URL` and `WORKER_DATABASE_URL` too.
3. Build and start the stack.

   ```bash
   docker compose up --build
   ```

4. Open the dashboard at <http://localhost:3010>. The API liveness endpoint returns `{"status":"ok"}` at <http://127.0.0.1:8000/health>. For source freshness, query `GET /api/meta/freshness`.

## Develop and verify

```bash
# Python tests + lint
uv run --with ruff ruff check --select E4,E7,E9,F api/ worker/ yhelper_shared/
PYTHONPATH=.:api:worker uv run --no-project --python 3.12 \
  --with-requirements api/requirements.txt --with-requirements worker/requirements.txt \
  --with pytest pytest api/tests worker/tests

# Web typecheck + lint (includes CSS design guardrails) + build
cd web && npx tsc --noEmit && npm run lint && npm run build
```

API contract is published at `/openapi.json` on the API port. To build the Yearn Wrapped recap, see [yearn-wrapped/BUILD.md](yearn-wrapped/BUILD.md).
