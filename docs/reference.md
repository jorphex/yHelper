# yHelper reference

## Dashboard routes

| Route | Contents |
| --- | --- |
| `/` | Home links to staking, lending, rewards, and vault research. |
| `/styfi` | stYFI participation, reward components, activity, and epoch history. |
| `/flex` | Flex lending rates, borrowing capacity, position health, and borrower and lender performance. |
| `/reports` | Searchable vault accounting. `/reports?view=lockers` shows yCRV and yYB rewards. |
| `/markets` | Vault comparison, yield changes, and composition. |
| `/markets/vault/{chainId}/{address}` | Daily vault history. Back navigation restores the list filters. The header links to Yearn. |

`/momentum` redirects to `/markets?view=changes`. `/harvests` redirects to `/reports`. `/explore` and `/structure` remain available.

yHelper provides analytics. Wallet signing, transactions, stored portfolios, portfolio exports, investment advice, and automated allocation are outside its scope.

## Read API

The API exposes its full contract at `/openapi.json` on the API port. With the default web proxy, use the following routes through the dashboard origin.

| Endpoint | Result |
| --- | --- |
| `GET /health` | API process liveness. |
| `GET /api/overview-pulse` | Market overview. |
| `GET /api/discover` | Product inventory. |
| `GET /api/changes` | Comparable yield movers. Flat products may be absent. |
| `GET /api/composition` | Tracked TVL by market, chain, and asset. |
| `GET /api/vaults/{chain_id}/{vault_address}/history` | Daily vault TVL, price per share, and realized APY. |
| `GET /api/reports` | Vault accounting. |
| `GET /api/ylockers/rewards` | yLocker reward history. |
| `GET /api/styfi` | stYFI rewards and participation. |
| `GET /api/flex/performance` | Flex position returns over 7, 30, or 90 days. |
| `GET /api/meta/status` | Operational status. |
| `GET /api/meta/freshness` | Source freshness. |
| `GET /api/meta/coverage` | Data coverage. |
| `GET /api/meta/protocol-context` | Protocol TVL and source context. |

For verified yLocker reward images, the web route is `/og/ylockers/v2/{product}/{nativeWeek}`. The original route, `/og/ylockers/{product}/{nativeWeek}`, also returns the PNG. Both routes send `Cache-Control: no-store` and list the v2 URL in `Content-Location` on success. Copies cached before the policy change expire under the policy at the time of their request.

## Sources and measures

The worker stores catalog and price-per-share (PPS) history from Yearn Kong, protocol TVL from DefiLlama, and on-chain records from configured RPC and WebSocket endpoints. Chain sources cover activity, vault reports, yLocker rewards, Flex, and optional stYFI synchronization. Vault analytics use the maintained Yearn vault universe.

| TVL figure | Scope |
| --- | --- |
| DefiLlama parent TVL | The Yearn protocol total comparable to the Yearn website figure. |
| Kong vault TVL | Product catalog balances. Products can count the same capital. |
| Filtered analytics TVL | The vaults included in the selected scope. |

yLocker history covers deposits from Yearn's designated distributors to yCRV and yYB. Values reflect the crvUSD value at the time of deposit.

Locked yvUSD uses Kong's combined estimate for headline APY. Its realized returns require matching PPS timestamps for the locker and parent yvUSD. The product retains its own TVL. Its `aggregate_tvl_usd` is zero because the parent already counts that capital.

### Vault history

The history endpoint combines indexed metadata with up to 90 days of daily Kong observations. The API fetches earlier PPS points to warm up the first rolling 7-day APY window. Kong supplies TVL through label `tvl-c` and component `tvl`. It supplies humanized PPS through label `pps` and component `humanized`. The API annualizes returns on a 365-day basis and discards values outside the APY bounds.

The 7-, 30-, and 90-day views share one response. The realized APY headline uses the latest PPS date. If that point has no valid 7-day return, the headline shows `n/a`. The TVL headline uses the latest TVL date. The catalog's current estimated APY is a separate field.

Charts preserve missing dates. If Kong fails, the API can use stored PPS and previously cached observations. TVL comes from historical observations. The API reports the source of each series and the remaining `retry_after_seconds`. The age flag `history_delayed` can be true even when coverage is partial.

The API shares jobs for duplicate requests and runs up to two vault-history jobs per process. The cache holds 64 entries for up to five minutes for ready results or 15 seconds for other results. The endpoint uses existing metadata and PPS history.

### Flex performance

The overview covers active markets. Passing an Ethereum `address` to `GET /api/flex/performance` includes that address's troves and direct lender shares across all indexed markets. Lookup uses public chain history and creates no portfolio record. Results include period dates, source freshness, and the common indexed end block.

**Trove P&L · USD** measures the change in collateral value less accrued debt. It adjusts for collateral funding, borrowing proceeds, repayments, and closing withdrawals. The calculation includes capitalized fees, interest, redemptions, and liquidations. Borrowing uses nominal principal. Auction funding premiums and shortfalls require separate settlement reconciliation.

Lender P&L uses reported ERC-4626 value adjusted for deposits and withdrawals. Address views value incoming and outgoing share transfers as funding at the time of transfer. Pool totals include fee-recipient shares.

Both measures exclude gas, swap execution costs, assets outside Flex, and unreported lender interest. The API leaves totals unavailable for incomplete coverage, such as unsupported borrower versions, unreconciled history, invalid oracle prices, or auction withdrawals missing ERC-4626 settlement events. [Flex trove manager contract](https://github.com/flexmeow/flex-contracts/blob/master/src/trove_manager.vy), [Flex lender contract](https://github.com/flexmeow/flex-contracts/blob/master/src/lender/Lender.sol).

The dashboard's `pnl_days` parameter sets the **Performance** window. The `days` parameter sets the market history window. Both accept 7, 30, or 90 days and default to 30. The performance market filter scopes its rows. The market tabs select the terms, health, capacity, and history below.

The API requires an Ethereum archive RPC. Compose uses `FLEX_PERFORMANCE_RPC_URL` when set and falls back to `ETH_RPC_URL`. Credentials stay on the API server. Each build has a 60-second budget and a 1,600-call limit. The API batches reads and uses two dedicated threads with asynchronous waits. It shares bounded historical caches after verifying a chain and block anchor. Transfer queries stay within the requested period and can reuse complete historical windows.

The in-memory response cache holds 64 entries. Complete totals expire after five minutes, incomplete totals after one minute, and cached coverage errors after five seconds. One API worker shares these limits across all requests. Flex performance uses existing worker data and database tables.

## Services

Compose defines the services and settings in [`docker-compose.yml`](../docker-compose.yml). The [example environment](../.env.example) lists local configuration values.

| Service | Role | Default host binding |
| --- | --- | --- |
| `yhelper-postgres` | Persistent application data | `127.0.0.1:5432` |
| `yhelper-api` | FastAPI read API | `127.0.0.1:8000` |
| `yhelper-worker` | Ingestion, metrics, retention, and optional notifications | Host networking |
| `yhelper-web` | Next.js dashboard and API proxy | `127.0.0.1:3010` |

When `NEXT_PUBLIC_API_BASE_URL=/api`, Next.js proxies `/api/*` and `/health` to the API. The API and worker both build from the repository root to include `yhelper_shared`. In production, a shared edge serves the dashboard and Tailscale exposes the private API. Compose configures the application stack.

### Ingestion and retention

- One worker runs ingestion and owns the harvest WebSocket listeners. The worker starts cycles every 15 minutes by default (`WORKER_INTERVAL_SEC=900`). If a cycle overruns, the worker waits an interval before the next cycle. Schema setup runs at startup.
- Notification retries and alerts poll independently on a separate database connection. They wait at most one minute between passes. An in-flight guard prevents the retry loop and a live report from sending the same notification concurrently. The default retry cooldown is 120 seconds.
- Kong PPS refreshes an overlapping two-day window and merges it with stored history for realized APY. The worker repairs full history at startup, when a vault joins the history set, and each UTC day. Unchanged catalog and PPS rows retain their stored values. Ingestion metadata records fetch freshness. A catalog row's `last_seen_at` changes when its stored data changes.
- Flex discovery saves a replay cursor and reuses verified deployment, token, and risk data by contract identity. The worker refreshes endorsement, API labels, and live prices. It reuses completed hourly snapshots and fills gaps from the deployment boundary forward.
- stYFI refreshes the current and previous reward epochs each cycle and older epochs daily. Allocations cover staking, including stYFIx, migrated veYFI, liquid lockers, and Vote Boost. Unfinalized allocations stay pending. The next cycle refreshes historical rows without verified allocations. Cleanup retains the configured epoch lookback plus one boundary day, even if `STYFI_RETENTION_DAYS` is shorter.
- DefiLlama TVL refreshes hourly. The API flags it as stale after two hours or twice the worker interval, whichever is longer.
- Daily cleanup keeps 30 days of Flex reconciliation and protocol TVL diagnostics, with at least the latest record. It clears sent notification payloads older than 30 days and retains delivery identities and failed payloads. Flex events and snapshots have separate policies. Harvest retention defaults to unlimited.
- Docker rotates logs at 5 MiB and keeps three files per service. Log configuration applies when a container is created.

### Timeouts and recovery

| PostgreSQL limit | API default | Worker default |
| --- | --- | --- |
| Connection | 5 seconds | 5 seconds |
| Statement | 15 seconds | 60 seconds |
| Lock | 2 seconds | 5 seconds |
| Idle transaction | 90 seconds | 300 seconds |

Compose uses the shared `DB_CONNECT_TIMEOUT_SEC` and service-specific settings such as `API_DB_STATEMENT_TIMEOUT_MS` and `WORKER_DB_STATEMENT_TIMEOUT_MS`. The same prefixes apply to `LOCK_TIMEOUT_MS` and `IDLE_TRANSACTION_TIMEOUT_MS`. Direct processes use the `DB_` names. Values must be positive. The connection helper preserves existing DSN search-path options.

Read-only worker HTTP and RPC calls default to three attempts within a 65-second retry budget. The transport uses jitter and honors server retry delays within that budget. Batch retries resend only transient failures. Job logs count RPC operations, HTTP requests, and cache hits. Exhausted transport or throttling failures stop the affected read. Notification delivery uses its own persisted retry schedule.

The HTTP transport cancels overdue header and body reads, closes those streams, and reuses per-thread keepalive pools for other requests. Decoded responses are limited to 64 MiB for worker reads and 4 MiB for archive reads. Harvest catchup resumes from the last contiguous cursor with a bounded overlap and checkpoints completed windows. WebSocket observations leave the catchup cursor untouched.

Browser data requests time out after 25 seconds by default. Archive performance requests have a 75-second deadline. Leaving a screen cancels inactive requests.
