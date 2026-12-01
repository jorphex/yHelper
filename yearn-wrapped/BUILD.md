# Build and verify Yearn Wrapped

Yearn Wrapped turns a wallet's 2026 Yearn activity into a slideshow with shareable images. See the [payload and service reference](REFERENCE.md) for accounting, HTTP behavior, and runtime limits. See the [design reference](DESIGN.md) for the landing page, deck, and exports.

## Run locally

Install uv, Python 3.12, and Node.js 24 with npm. Run the commands from `yearn-wrapped/`.

1. Install the locked dependencies and build the browser bundles.

   ```bash
   uv sync --frozen
   npm ci
   npm run build
   ```

2. Start the service on port 8768. If you need service overrides, export them in the shell first. Uvicorn needs explicit configuration to load a `.env` file.

   ```bash
   uv run uvicorn service:app --host 127.0.0.1 --port 8768
   ```

3. Open [the landing page](http://127.0.0.1:8768/). To see the deck with local fixture data, open the [sample recap](http://127.0.0.1:8768/replay.html?src=assets/sample-recap.json).

Rebuild after changes to the bundle source or lockfiles. `npm run build` writes WalletConnect and Three.js bundles to `site/vendor/`, which Git ignores. The service hosts both the browser files and `/api/recap`. A static server can show the sample deck after the bundles are built.

## Generate a recap file

To build a fresh payload from upstream data without running the local HTTP service, use the sample wallet or replace the address with one you want to inspect.

```bash
uv run python tools/recap.py 0xb9ed955fc3a389229a1873f631669a40c345f5f4 --year 2026 --out data
```

Find the resulting `recap-*.json` file in `data/`. See [generated data](data/README.md) for local files and committed fixtures.

## Verify with local fixtures

1. Run the Python checks from `yearn-wrapped/`. The Ruff command selects the project's correctness rules and ignores personal configuration. The HTTP, accounting, and deadline checks launch disposable local services and upstream fixtures.

   ```bash
   uv run --with ruff ruff check --isolated --select E4,E7,E9,F service.py tools tests
   uv run python tests/verify_http.py
   uv run python tests/verify_accounting.py
   uv run python tests/verify_deadline.py
   ```

2. Leave the local app running on port 8768. Install Playwright browsers and set the test URL. If a supported host lacks system libraries, use `npx playwright install-deps`. To reuse installed dependencies, set `CHROMIUM_PATH` or `PLAYWRIGHT_MODULE_PATH` as needed.

   ```bash
   npx playwright install chromium firefox
   export YEARN_WRAPPED_TEST_URL=http://127.0.0.1:8768/
   ```

3. Run the browser checks. The first two scripts need the priced fixtures from the accounting check. Review the JSON, screenshots, and traces under `data/verification/`.

   ```bash
   node tests/verify_fixes.cjs
   node tests/a11y-check.cjs
   node tests/verify_exports.cjs
   node tests/verify_startup.cjs
   node tests/verify_cold_startup.cjs
   node tests/verify_handoff.cjs
   node tests/verify_landing_motion.cjs
   node tests/verify_image_actions.cjs
   ```

| Check | Evidence and options |
| --- | --- |
| `verify_exports.cjs` | Saves slide and PNG pairs. Set `RECAP_FIXTURE`, `EXPORT_OUTPUT`, or `YEARN_WRAPPED_BROWSER=firefox` to change the run. |
| `verify_cold_startup.cjs` | Records cold desktop loads, refreshes, and constrained mobile loads. |
| `verify_handoff.cjs` | Records slow networks, CPU constraints, delayed graphics or data, failures, direct entry, and reduced motion. Set `HANDOFF_OUTPUT` or `HANDOFF_VARIANTS` to select output or cases. Use `HANDOFF_OBSERVE=1` to record without assertions. |
| `verify_landing_motion.cjs` | Freezes animation time to compare background pixels and symbol movement at different cursor positions. |

## Check live integrations

Start [the local service](#run-locally) on port 8768. Set the test URL in the terminal where you run the checks.

```bash
export YEARN_WRAPPED_TEST_URL=http://127.0.0.1:8768/
```

Run any of these checks when the corresponding external service is available.

- Run `node tests/verify_browser.cjs` to step through a real-address deck and its share actions.
- Run `node tests/verify_landing.cjs` to exercise the WalletConnect picker.
- Run `uv run python tests/verify_live.py` to check recap transport and caching with the wallet in the shipped sample.

To verify a deployed preview, set `YEARN_WRAPPED_TEST_URL` to the full prefix URL with a trailing slash and run `node tests/verify_preview.cjs`. The check covers prefix routing, indexing headers, and a wallet with live source coverage. Find deployment evidence under `data/preview/`.

## Regenerate brand or cohort assets

### Rebuild the lockup

1. Save the [official Yearn lockup SVG](https://presskit.yearn.fi/index/logo_black_background.svg) locally as `logo_black_background.svg`.
2. Pass its path to the lockup builder. The script uses the committed Aeonik Bold font.

   ```bash
   uv run --with fonttools --with uharfbuzz python tools/build_brand.py ./logo_black_background.svg
   ```

### Rebuild the symbol contour

Trace the contour from the committed Yearn PNG. Then check silhouette overlap and ring density.

```bash
uv run --with numpy --with pillow --with scipy --with shapely --with scikit-image python tools/trace_symbol.py
uv run --with shapely --with numpy --with pillow python tools/verify_symbol_contour.py
```

### Refresh cohort medians

To refresh `data/medians.json`, run `uv run python tools/medians.py --sample 160`. Review the resulting cohort metadata and exclusions before committing the snapshot. See [cohort comparisons](REFERENCE.md#cohort-comparisons) for the scope of the medians.

## Deploy a preview

The preview is accessible to anyone who has its URL. An unlisted route and search indexing headers leave access public.

1. Use a host with Docker Compose and an existing `yhelper-net` network. Create `data/cache/` and make it writable by container UID 1000.
2. In the local `.env`, set `YEARN_WRAPPED_ROOT_PATH` to the preview path without a trailing slash. For a new preview, use the path reserved for it at the edge.
3. Build and start the service.

   ```bash
   docker compose up -d --build
   ```

4. Configure the trusted reverse proxy. Redirect the bare prefix to the form with a trailing slash. Strip the prefix before forwarding to `127.0.0.1:8767`. Add `X-Robots-Tag: noindex, nofollow` and `Cache-Control: no-store` to all preview responses. Keep Uvicorn behind this proxy because it trusts forwarded headers.
5. Run the [deployed preview check](#check-live-integrations). Verify health, malformed-address handling, a real recap, assets, and return and share links through the prefix.

If you deploy on another domain, check the WalletConnect project configuration for that domain. The browser uses the project ID in [`site/main.js`](site/main.js).
