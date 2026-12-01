# Yearn Wrapped reference

## Components

| Component | Responsibility |
| --- | --- |
| [`tools/positions.py`](tools/positions.py) | Chain-aware share ledger. |
| [`tools/recap.py`](tools/recap.py) | Version 1 recap payload. The builder runs independently of HTTP. |
| [`service.py`](service.py) | HTTP transport, payload caching, and build concurrency. |
| [`site/`](site/) | Wallet entry, ENS resolution, recap rendering, and image export. |

The browser gets recap data from the local service. Wallet discovery, wallet connection, and ENS resolution use their own providers. A wallet connection supplies an address without requesting a signature or transaction.

Compose binds the preview to `127.0.0.1:8767`, mounts the upstream cache, and joins the external `yhelper-net` network. Docker builds the browser bundles from the npm lockfile. The runtime contains the service, recap and ledger code, the site, and the cohort snapshot. Tests, development dependencies, local configuration, caches, and verification evidence stay outside the image. [Dockerfile](Dockerfile), [Compose configuration](compose.yaml).

## Payload

A version 1 payload contains `version`, `address`, `period`, `coverage`, and `cards`. Field names, units, nulls, and per-card `isComplete` flags are part of the contract. A year-to-date recap ends at build time. A completed year ends at its final second. First activity and tenure can precede the year. [Sample payload](site/assets/sample-recap.json).

The indexer scope covers Ethereum (1), Base (8453), Arbitrum (42161), Polygon (137), and Katana (747474). V2 history and pricing can have gaps. Each recap covers one address. The configured upstreams require no consumer API key and can rate-limit requests.

| Source | Use |
| --- | --- |
| Yearn Envio GraphQL | Transfer events reconstruct balances. Deposit and Withdraw events supply flow counts and underlying amounts. |
| yearn.fi holdings portfolio with `timeframe=all` | `balance.dataPoints` provides daily USD portfolio values. `growth.vaults[].metadata` provides token metadata. A history endpoint supplies a fallback when the portfolio response lacks `balance`. |
| Kong daily PPS | Humanized vault price per share (PPS). |
| Kong TVL timeseries with `components=priceUsd` | Historical underlying-asset USD prices. |
| CoinGecko ETH market chart | Market context independent of the wallet. The deck omits unavailable context. |

[Yearn Envio event model](https://github.com/yearn/yearn-envio), [Yearn holdings code](https://github.com/yearn/yearn.fi/tree/main/apps/yearn/src/server/lib/holdings), [Kong timeseries code](https://github.com/yearn/kong/tree/main/packages/web/app/api/rest/timeseries).

### Share ledger

A position key pairs the chain with the lowercase vault address. Payload rows retain both `chainId` and `vault`. The ledger derives balances from transfers, including mints, burns, and received shares. Adding Deposit shares would count mints twice. The ledger nets transfers at the same timestamp before sampling, so self-transfers leave position intervals unchanged.

The ledger seeds opening balances from pre-year transfers. A positive opening position counts even without activity during the year. Closed intervals end at the exit. Open intervals extend to the recap boundary. Deposit counts track explicit Deposit events.

Cross-asset `assetsDeposited` and `assetsWithdrawn` are null. Use `depositsBySymbol` and `withdrawalsBySymbol` for the amounts by asset. A missing decimals value leaves the amount absent and the ledger incomplete.

### Valuation and coverage

Estimated annual vault yield integrates held shares multiplied by daily PPS changes, valued at contemporaneous underlying prices. The estimate excludes pre-year gains. It measures vault yield. Intraday flows, prices, and execution can change personal investment returns.

For a timestamp, the builder uses the latest PPS or asset price at or before that time, up to two days old. It leaves values unknown when observations or decimals are missing. Wallet growth ratios supply no asset prices.

Peak values use changes in balances, PPS, and prices, including observations immediately before exits. The builder ranks multiple vaults only with complete, comparable pricing. It can identify a lone unpriced vault without a monetary ranking. Received shares count toward that selection.

Withdrawal estimates assume the exited shares stayed deposited. They compare PPS at exit and at the recap boundary, then value the difference at the boundary's underlying price. `forgoneUsd` has an aggregate only when all included vaults are priced. `isComplete` also requires coverage of every withdrawal. Native amounts stay per vault and aggregate `forgoneAssets` is null.

`coverage.incomplete` records gaps in source data. Missing metadata, PPS, or prices indicate missing coverage. Portfolio values and curves require usable yearn.fi balance history. Lifetime growth supplies metadata and cannot replace annual coverage.

### Cohort comparisons

`data/medians.json` records medians for a sample of recent depositors, based on annual transfer-ledger metrics. It records the sample size, date, time window, and exclusions. The default cohort window is 45 days. The sample excludes wallets whose history reaches the query cap. The builder accepts a snapshot that matches the recap year and ledger version 2. The values describe the sampled active wallets.

### Cards and image exports

The data determines which cards appear. Subjects include identity, first activity, vaults, chains, home base, deposits and exits, withdrawal estimates, portfolio value, annual yield, holding streaks, activity rhythm, year chapters, curves, market context, verdict, and summary. The deck can omit a monetary card or show a non-monetary state when its data is unavailable.

Quips contain `text` and `tone`. The frontend validates the payload and renders quips as text. The only valid `src` value is `assets/sample-recap.json`. A failed wallet lookup shows an error.

Slides and 1200 × 630 PNGs use the same final values, logo, chart scales, semantic colors, and material qualifiers. The ETH PNG uses a larger labeled chart with its headline and two supporting facts. [Shared chart logic](site/charts.js).

The identity card disables copy, save, and post in both the controls and their handlers. Other exports omit the raw address. Captions link to the app base path without wallet parameters. Financial details in an export may still identify a wallet. The summary leads with eligible estimated yield, longest hold, or vault count, in that order, and includes counts and period context.

## Startup and replay

| Stage | Behavior |
| --- | --- |
| Landing reveal | The UI and background appear together. Graphics have 2.5 seconds from the inline bootstrap to render a first frame. After 900 ms, ready graphics can reveal without waiting for fonts. The reveal selects a static background or system font for the rest of the page load if either asset is still missing. |
| Browser bundles | The page preloads the hero and its shared scene chunk. WalletConnect initializes after presentation. A click shares any initialization in progress and requests accounts. |
| Navigation to replay | The landing page covers the screen before navigation, with an 800 ms fallback or 260 ms under reduced motion. Replay consumes the session flag once and skips its usual body entrance. |
| Replay reveal | Cached data gets 120 ms to arrive before the cover starts to clear. The replay page also schedules an independent 900 ms release. Cached data can reveal the finished deck directly. |
| Loader | Graphics download concurrently. WebGL preparation waits for the arrival fade. A Yearn mark fills the 200 px loader slot until the 3D animation is ready. Graphics have an eight-second limit. A visible loader renders through its exit fade and releases resources when the fade ends. A completed recap disposes of any graphics that arrive late. |

## HTTP

`GET /api/recap` requires `address` as `0x` followed by 40 hexadecimal digits. The optional `year` parameter accepts 2026 and defaults to 2026. The browser resolves ENS names before calling the API. `GET /health` confirms process liveness.

| Status | Meaning |
| --- | --- |
| 200 | Version 1 payload, including coverage flags. |
| 400 | Missing or malformed address. |
| 404 | No indexed history on supported chains, including history before the recap year. |
| 422 | Invalid or unsupported year. |
| 502 | Required upstream failure, invalid result, pagination cap, or expired build budget. |
| 503 | Queue or capacity limit. The response includes `Retry-After: 5`. |

The service caches results by lowercase address and year. Requests for the same key share a build. Service responses include `X-Recap-Cache` with `MISS`, `HIT`, `COALESCED`, or `BUSY`. The service sends `Cache-Control: no-store` on those responses. The preview proxy sets cache headers for validation errors and static files. One worker shares the cache and capacity limits across all requests.

| Environment variable | Default | Use |
| --- | --- | --- |
| `YEARN_WRAPPED_TTL` | 900 seconds | Successful payload cache duration. |
| `YEARN_WRAPPED_EMPTY_TTL` | 60 seconds | Empty-history cache duration. |
| `YEARN_WRAPPED_MAX_ENTRIES` | 128 | Cached entries. |
| `YEARN_WRAPPED_MAX_BYTES` | 32 MiB | Cached response body bytes. |
| `YEARN_WRAPPED_CONCURRENT_BUILDS` | 2 | Concurrent builds. |
| `YEARN_WRAPPED_MAX_PENDING` | 8 | Total active and queued keys. |
| `YEARN_WRAPPED_QUEUE_TIMEOUT` | 30 seconds | Maximum wait for a build slot. |
| `YEARN_WRAPPED_BUILD_TIMEOUT` | 180 seconds | Shared wall time for a build, including retries and optional reads. |
| `YEARN_WRAPPED_ROOT_PATH` | Empty | Proxy mount path. |

Upstream overrides are `YEARN_WRAPPED_GRAPHQL_URL`, `YEARN_WRAPPED_YEARNFI_URL`, `YEARN_WRAPPED_KONG_URL`, `YEARN_WRAPPED_MARKET_URL`, and `YEARN_WRAPPED_UPSTREAM_CACHE_DIR`.

A build holds its slot until the worker exits. Each build uses up to four threads for vault series. A required read can take up to three attempts with per-request timeouts up to 45 seconds. Optional reads can leave incomplete fields. Exceeding the overall budget fails the build.

Yearn and Kong disk cache entries live for six hours. Market data uses a daily key and a 24-hour cache. Writes are atomic. A corrupt entry counts as a cache miss. At most once per five minutes, a build prunes the cache toward seven days of retention, 512 files, and 128 MiB. The limits apply at prune time.
