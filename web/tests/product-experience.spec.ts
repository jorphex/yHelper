import { expect, test } from "@playwright/test";

const address = `0x${"1".repeat(40)}`;
const transaction = `0x${"2".repeat(64)}`;
const vault = { vault_address: address, chain_id: 1, symbol: "Needle", token_symbol: "USDC", market: "stablecoins", tvl_usd: 2_000_000, est_apy: .05, realized_apy_30d: .04, momentum_7d_30d: .01 };
const catalog = { pagination: { total: 1, limit: 250, offset: 0 }, rows: [vault], facets: { chains: [{ chain_id: 1, vaults: 1 }] } };

test("Home keeps every destination available when sources fail", async ({ page }) => {
  const pulseRequests: string[] = [];
  page.on("request", (request) => { if (request.url().includes("overview-pulse")) pulseRequests.push(request.url()); });
  await page.route("**/api/**", (route) => route.fulfill({ status: 503, body: "Unavailable" }));
  await page.goto("/");
  await expect(page.getByText("Staking snapshot is unavailable")).toBeVisible();
  for (const name of ["stYFI · View staking rewards", "Flex · Explore lending markets", "Locker rewards · View deposits", "Vault reports"]) {
    await expect(page.getByRole("link", { name, exact: true })).toBeVisible();
  }
  await expect(page.getByRole("button", { name: "Find a vault" })).toBeVisible();
  expect(pulseRequests).toEqual([]);
});

test("Home distinguishes delayed snapshots from current rates", async ({ page }) => {
  await page.route("**/api/styfi?**", (route) => route.fulfill({ json: { summary: { reward_epoch: 15 }, current_reward_state: { styfi_current_apr: .1234 }, freshness: { latest_snapshot_age_seconds: 7200 } } }));
  await page.route("**/api/flex/markets?**", (route) => route.fulfill({ json: { freshness: { data_state: "delayed" }, rows: [], summary: {} } }));
  await page.route("**/api/ylockers/rewards?**", (route) => route.fulfill({ status: 503, body: "Unavailable" }));
  await page.goto("/");
  await expect(page.getByText("Staking snapshot is delayed")).toBeVisible();
  await expect(page.getByText("Market snapshot is delayed")).toBeVisible();
  await expect(page.getByText("12.34%", { exact: true })).toHaveCount(0);
});

test("Home charts fully indexed reward weeks in order and keeps the marks visible in forced colors", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 844 });
  await page.route("**/api/**", route => route.fulfill({ status: 503 }));
  await page.route("**/api/ylockers/rewards?**", route => {
    const params = new URL(route.request().url()).searchParams;
    expect(params.get("limit")).toBe("8");
    expect(params.get("include_events")).toBe("false");
    return route.fulfill({ json: {
      freshness: { status: "delayed" },
      reporting_weeks: [
        { calendar_week: 4, week_start: "2026-11-26T00:00:00Z", week_end: "2026-12-03T00:00:00Z", status: "awaiting_product_cycles", history_complete: false, total_crvusd_at_deposit: 9999 },
        { calendar_week: 2, week_start: "2026-11-12T00:00:00Z", week_end: "2026-11-19T00:00:00Z", status: "finalized", history_complete: true, total_crvusd_at_deposit: 2000 },
        { calendar_week: 3, week_start: "2026-11-19T00:00:00Z", week_end: "2026-11-26T00:00:00Z", status: "finalized", history_complete: true, total_crvusd_at_deposit: 1000 },
        { calendar_week: 1, week_start: "2026-11-05T00:00:00Z", week_end: "2026-11-12T00:00:00Z", status: "finalized", history_complete: true, total_crvusd_at_deposit: 0 },
        { calendar_week: 0, week_start: "2026-10-29T00:00:00Z", week_end: "2026-11-05T00:00:00Z", status: "finalized", history_complete: false, total_crvusd_at_deposit: 9000 },
        { calendar_week: -1, week_start: "2026-10-22T00:00:00Z", week_end: "2026-10-29T00:00:00Z", status: "finalized", total_crvusd_at_deposit: 0 },
      ],
    } });
  });
  await page.goto("/");
  await expect(page.locator(".product-metric").filter({ hasText: "1,000 crvUSD" })).toBeVisible();
  await expect(page.getByText(/Full week .*updates delayed/)).toBeVisible();
  const weeks = page.getByRole("list", { name: "Completed weekly deposits in crvUSD, oldest first" }).getByRole("listitem");
  await expect(weeks).toHaveText(["Nov 5–Nov 12 UTC · 0 crvUSD", "Nov 12–Nov 19 UTC · 2,000 crvUSD", "Nov 19–Nov 26 UTC · 1,000 crvUSD"]);
  const heights = await weeks.evaluateAll(items => items.map(item => item.getBoundingClientRect().height));
  expect(heights[0]).toBe(0);
  expect(heights[1]).toBeGreaterThan(20);
  expect(heights[2]).toBeCloseTo(heights[1] / 2, 1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);

  await page.setViewportSize({ width: 1440, height: 900 });
  for (const colorScheme of ["dark", "light"] as const) {
    await page.emulateMedia({ forcedColors: "active", colorScheme });
    const canvas = await page.locator("body").evaluate(body => getComputedStyle(body).backgroundColor);
    const bar = await weeks.last().evaluate(item => getComputedStyle(item).backgroundColor);
    expect(bar).not.toBe(canvas);
    for (const name of ["Yearn", "Powerglove"]) {
      const icon = await page.getByRole("link", { name, exact: true }).evaluate(link => {
        const style = getComputedStyle(link, "::after");
        return { background: style.backgroundColor, mask: style.maskImage };
      });
      expect(icon.background).not.toBe(canvas);
      expect(icon.mask).not.toBe("none");
    }
  }
});

test("Vault search includes later API pages and keeps its query in the URL", async ({ page }) => {
  await page.route("**/api/discover?**", (route) => {
    const offset = Number(new URL(route.request().url()).searchParams.get("offset") || 0);
    const rows = offset ? [vault] : Array.from({ length: 250 }, (_, i) => ({ ...vault, symbol: `Other${i}`, vault_address: `0x${i.toString(16).padStart(40, "0")}` }));
    return route.fulfill({ json: { ...catalog, pagination: { total: 251, limit: 250, offset }, rows } });
  });
  await page.goto("/markets");
  const input = page.getByRole("searchbox", { name: "Find by vault name, asset, or address" });
  await input.pressSequentially("Needle", { delay: 75 });
  await expect(page.getByRole("table", { name: "Vault comparison" }).locator("tbody tr")).toHaveCount(1);
  await expect(page.getByRole("link", { name: "View Needle performance" })).toBeVisible();
  await expect(page).toHaveURL(/q=Needle/);
  await page.reload();
  await expect(input).toHaveValue("Needle");
  await expect(page.getByRole("link", { name: "Reports", exact: true })).toHaveAttribute("href", new RegExp(`vault_address=${address}&chain_id=1`));
});

test("Reports shows verified calendar weeks and native cycles, including zero deposits", async ({ page }) => {
  const products = [{ product: "ycrv", value_crvusd_at_deposit: 0 }, { product: "yyb", value_crvusd_at_deposit: 0 }];
  const covered = { week_start: "2026-11-12T00:00:00Z", week_end: "2026-11-19T00:00:00Z", status: "finalized", history_complete: true, total_crvusd_at_deposit: 0, products };
  const partial = { ...covered, week_start: "2026-11-05T00:00:00Z", week_end: covered.week_start, history_complete: false };
  const cycle = { product: "ycrv", product_label: "yCRV", status: "finalized", value_crvusd_at_deposit: 0, reward_shares: 0, event_count: 0, events: [] };
  await page.route("**/api/ylockers/rewards?**", route => route.fulfill({ json: {
    freshness: { status: "fresh", indexed_through: "2026-11-20T00:00:00Z" },
    reporting_weeks: [{ ...covered, calendar_week: 2 }, { ...partial, calendar_week: 1 }],
    cycles: [
      { ...cycle, native_week: 2, cycle_start: covered.week_start, cycle_end: covered.week_end, history_complete: true },
      { ...cycle, native_week: 1, cycle_start: partial.week_start, cycle_end: partial.week_end, history_complete: false },
    ],
  } }));
  await page.goto("/reports?view=lockers");
  const weeks = page.getByRole("list", { name: "yLocker rewards, Thu to Thu UTC" }).getByRole("listitem");
  await expect(weeks).toHaveCount(1);
  await expect(weeks.first()).toHaveAttribute("aria-label", /Nov 12.*Total 0 crvUSD/);
  await page.getByRole("button", { name: "Locker cycles" }).click();
  const nativeCycles = page.locator(".ylocker-cycles-table tbody tr");
  await expect(nativeCycles).toHaveCount(1);
  await expect(nativeCycles.first()).toContainText("Week 2");
  await expect(nativeCycles.first()).toContainText("0 crvUSD");
});

test("Reports find a named vault and show exact accounting without rounding", async ({ page }) => {
  await page.route("**/api/discover?**", (route) => route.fulfill({ json: catalog }));
  await page.route("**/api/reports?**", (route) => route.fulfill({ json: {
    available_chains: [{ chain_id: 1, chain_label: "Ethereum" }],
    recent: [{ chain_id: 1, block_time: "2026-09-05T05:00:00Z", tx_hash: transaction, log_index: 0, vault_address: address, vault_symbol: "Needle", token_symbol: "TEST", token_decimals: 18, strategy_address: address, report_type: "realized_result", gain: "1234567890123456789", loss: "1", fee_assets: "123456789012345678", refund_assets: "0", debt_after: "900719925474099312345678901234567890" }],
  } }));
  await page.goto("/reports");
  await expect(page.getByText("No matching reports")).toBeVisible();
  await page.getByRole("combobox", { name: "History" }).selectOption("90");
  await expect(page.locator("#report-vault-options option")).toHaveCount(1);
  await page.getByRole("combobox", { name: "Find a vault by name or address" }).fill("Needle");
  await page.getByRole("button", { name: "Find", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`vault_address=${address}`));
  await expect(page).toHaveURL(/chain_id=1/);
  await page.getByRole("button", { name: /Accounting for Needle/ }).click();
  const evidence = page.getByRole("table", { name: "Vault strategy reports" }).locator(".expanded-cell");
  await expect(evidence).toContainText("1.234567890123456789 TEST");
  await expect(evidence).toContainText("0.000000000000000001 TEST");
  await expect(evidence).toContainText("900,719,925,474,099,312.34567890123456789 TEST");
  await expect(evidence.getByRole("link", { name: `View transaction ${transaction}` })).toHaveAttribute("href", `https://etherscan.io/tx/${transaction}`);
});

test("Invalid chain filters keep vault research and reports usable", async ({ page }) => {
  await page.route("**/api/**", route => {
    const url = new URL(route.request().url());
    if (url.searchParams.has("chain_id")) return route.fulfill({ status: 422 });
    if (url.pathname === "/api/discover") return route.fulfill({ json: catalog });
    if (url.pathname === "/api/reports") return route.fulfill({ json: { available_chains: [], recent: [] } });
    return route.fulfill({ status: 503 });
  });

  await page.goto("/markets?chain=1invalid");
  await expect(page.getByRole("link", { name: "View Needle performance" })).toBeVisible();
  await page.goto("/reports?chain_id=1invalid");
  await expect(page.getByRole("combobox", { name: "Find a vault by name or address" })).toBeVisible();
});

for (const width of [1440, 390]) {
  test(`Product pages reflow with visible evidence at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    for (const path of ["/", "/markets", "/markets?view=changes", "/markets?view=structure", "/reports", "/reports?view=lockers", "/styfi", "/flex"]) {
      await page.goto(path, { waitUntil: "networkidle" });
      await expect(page.locator("h1")).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), path).toBe(true);
      await expect(page.locator("main details")).toHaveCount(0);
      for (const section of await page.locator(".detail-section").all()) await expect(section).toBeVisible();
    }
    expect(errors).toEqual([]);
  });
}

test("Mobile navigation and Flex chart controls stay usable", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/flex", { waitUntil: "networkidle" });
  await expect(page.getByRole("navigation", { name: "Primary", exact: true })).not.toBeVisible();
  await page.getByRole("button", { name: "Open navigation" }).click();
  await expect(page.getByRole("navigation", { name: "Primary", exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Open navigation" })).toBeFocused();
  await page.getByRole("button", { name: "90 days", exact: true }).click();
  await expect(page).toHaveURL(/days=90/);
  const capacity = page.locator('.flex-redemption-section [tabindex="0"]').first();
  await expect(capacity).toBeVisible();
  await capacity.focus();
  await page.keyboard.press("ArrowRight");
  await expect(capacity).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("Home totals use active rows and disclose delayed staking prices", async ({ page }) => {
  await page.route("**/api/styfi?**", (route) => route.fulfill({ json: { current_reward_state: { epoch: 17, styfi_current_apr: .12, source_state: "ready", yfi_price_state: "delayed" }, freshness: { latest_snapshot_age_seconds: 10 } } }));
  await page.route("**/api/flex/markets?**", (route) => route.fulfill({ json: { freshness: { data_state: "ready" }, summary: { deposits_usd: 99000 }, rows: [
    { status: "active", label: "Active pair", metrics: { deposits_usd: 27000 } },
    { status: "unendorsed", metrics: { deposits_usd: 72000 } },
  ] } }));
  await page.route("**/api/ylockers/rewards?**", (route) => route.fulfill({ status: 503, body: "Unavailable" }));
  await page.goto("/");
  await expect(page.getByTitle("$27,000 deposited in active markets")).toBeVisible();
  await expect(page.getByText("1 lending market", { exact: true })).toBeVisible();
  await expect(page.getByText("APR uses a delayed YFI price.", { exact: true })).toBeVisible();
});

test("Research discloses upstream cache age and links only matched vault assessments", async ({ page }) => {
  const assessed = { ...vault, vault_address: "0xbe53a109b494e5c9f97b9cd39fe969be68bf6204", symbol: "yvUSDC-1" };
  const rows = [
    assessed,
    { ...assessed, chain_id: 8453, symbol: "Falling", momentum_7d_30d: -.02 },
    { ...vault, momentum_7d_30d: 0 },
    { ...vault, vault_address: `0x${"3".repeat(40)}`, symbol: "No history", momentum_7d_30d: null },
  ];
  await page.route("**/api/discover?**", (route) => route.fulfill({ json: { ...catalog, pagination: { ...catalog.pagination, total: rows.length }, rows, source_freshness: { state: "delayed", refreshed_at: "2026-09-30T00:00:00Z" } } }));
  await page.goto("/markets");
  await expect(page.getByText(/Vault data delayed/)).toBeVisible();
  await expect(page.getByRole("link", { name: /Risk assessment/ })).toHaveCount(1);
  await expect(page.getByRole("link", { name: /Risk assessment for yvUSDC-1/ })).toHaveAttribute("href", /yearn-yvusdc/);
  await expect(page.getByRole("table", { name: "Vault comparison" }).locator("tbody tr td:nth-child(6)"))
    .toHaveText(["+1.00 pp", "−2.00 pp", "0.00 pp", "n/a"]);
});

test("Flex renders known activity amounts alongside unknown events and missing amounts", async ({ page }) => {
  const market = {
    addresses: { market: address },
    label: "Fixture",
    status: "active",
    contract_version: "1.1.0",
    deployment_time: "2026-01-01T00:00:00Z",
    borrow_token: { symbol: "USDC", decimals: 6 },
    collateral_token: { symbol: "WETH", decimals: 18 },
    metrics: null,
  };
  const rows = [
    { event: "liquidation", amounts: { debt_raw: "12000000", collateral_raw: "2000000000000000000" } },
    { event: "auction_take", amounts: { take_raw: "500000000000000000" } },
    { event: "constructor", amounts: { debt_raw: "12000000" } },
    { event: "borrow", amounts: { debt_raw: "" } },
  ].map((row, log_index) => ({
    ...row, log_index, tx_hash: transaction, market_address: address,
    market_label: market.label, block_time: "2026-09-05T05:00:00Z",
  }));
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/flex/markets") return route.fulfill({ json: { freshness: { data_state: "ready" }, rows: [market] } });
    if (path === "/api/flex/activity") return route.fulfill({ json: { rows, pagination: { next_cursor: null } } });
    return route.fulfill({ status: 503 });
  });

  await page.goto("/flex");
  const activity = page.getByRole("table", { name: "Protocol activity" });
  for (const [label, amount] of [["Liquidated", "12 USDC"], ["Auction filled", "0.5 WETH"], ["constructor", "Not available"], ["Borrowed", "Not available"]]) {
    await expect(activity.getByRole("row").filter({ hasText: label }).getByRole("cell").last()).toHaveText(amount);
  }
});


test("WETH capacity follows its asset and lender rates are labelled as expected", async ({ page, request }) => {
  const response = await request.get("/api/flex/markets?status=active");
  const markets = await response.json();
  const market = markets.rows.find((row: { borrow_token: { symbol: string } }) => row.borrow_token.symbol === "WETH");
  expect(market).toBeTruthy();
  await page.route(`**/api/flex/markets/${market.addresses.market}/redemption-priority`, async route => {
    const capacity = await (await route.fetch()).json();
    const points = capacity.points.slice(-2).map((point: object, index: number) => ({
      ...point,
      annual_interest_rate: index === 0 ? 0.02 : 0.021,
    }));
    await route.fulfill({ json: { ...capacity, points } });
  });
  await page.route(`**/api/flex/markets/${market.addresses.market}/history?days=30&interval=day`, async route => {
    const response = await route.fetch();
    const history = await response.json();
    await route.fulfill({ json: { ...history, points: history.points.map((point: object) => ({
      ...point, lender_apr: 0, average_borrow_rate: 0,
    })) } });
  });
  await page.goto(`/flex?market=${market.addresses.market}`);
  const capacity = page.locator(".flex-redemption-section");
  await expect(capacity.getByText(/Estimated capacity = idle WETH/)).toBeVisible();
  await expect(capacity.locator(".flex-redemption-legend")).toContainText("Idle WETH");
  await expect(capacity.getByText(/Select a rate breakpoint/)).toBeVisible();
  await expect(capacity).not.toContainText("USDC");
  await expect(page.getByRole("columnheader", { name: "Expected lender APR" })).toBeVisible();
  await expect(page.getByRole("link", { name: /Risk assessment/ })).toHaveCount(0);
  await page.setViewportSize({ width: 560, height: 900 });
  const chart = capacity.getByRole("group", { name: /Estimated borrowing capacity/ });
  const rateTicks = chart.locator("svg > text:not(.flex-chart-axis-inset)");
  await expect(rateTicks.last()).toHaveText("2.1%");
  await page.evaluate(() => document.fonts.ready);
  await expect.poll(() => rateTicks.evaluateAll(labels =>
    labels.length > 1 && labels.slice(1).every((label, index) =>
      labels[index].getBoundingClientRect().right <= label.getBoundingClientRect().left,
    ),
  )).toBe(true);
  await chart.focus();
  await chart.press("Home");
  const tooltip = chart.locator(".flex-chart-tooltip");
  await expect(tooltip).toContainText("Idle WETH");
  await expect(tooltip).toContainText("Rate breakpoint");
  const bounds = (await chart.boundingBox())!;
  const popup = (await tooltip.boundingBox())!;
  expect(popup.x).toBeGreaterThanOrEqual(bounds.x - 1);
  expect(popup.x + popup.width).toBeLessThanOrEqual(bounds.x + bounds.width + 1);
  await expect(capacity.locator(".sr-only")).toContainText("idle WETH");
  await expect(page.getByRole("region", { name: "Rates", exact: true }).locator(".flex-chart-axis-inset")).toHaveText(["0%"]);
});

test("Vault reports group only matching units and UTC minutes and keep individual amounts", async ({ page }) => {
  const row = { chain_id: 1, block_time: "2026-12-12T06:00:12Z", vault_address: address, vault_symbol: "Needle",
    token_symbol: "USDC", token_decimals: 6, strategy_address: address, tx_hash: transaction,
    gain: "1234567", loss: "0", fee_assets: "0", refund_assets: "0", debt_after: "0" };
  const recent = [
    { ...row, log_index: 1 },
    { ...row, log_index: 2, gain: "0", loss: "100000", fee_assets: null },
    { ...row, log_index: 3, token_symbol: "WETH" },
    { ...row, log_index: 4, block_time: "2026-12-12T05:59:59Z" },
    { ...row, log_index: 5, block_time: "2026-12-10T05:59:59Z" },
  ];
  await page.route("**/api/reports?**", route => route.fulfill({ json: { recent, trailing_24h: { report_count: 4 } } }));
  await page.goto("/reports");
  const rows = page.getByRole("table", { name: "Vault strategy reports" }).locator("tbody tr");
  await expect(rows).toHaveCount(2);
  await expect(rows.first()).toContainText("+2.3691 USDC");
  await expect(rows.first()).toContainText("n/a");
  await rows.first().getByRole("link").click();
  await expect(rows).toHaveCount(3);
  await expect(rows.first()).toContainText("+1.1346 USDC");
  await page.getByRole("button", { name: /2 reports at/ }).click();
  await expect(rows).toHaveCount(5);
  await rows.nth(1).getByRole("button", { name: /Accounting/ }).click();
  await expect(rows.nth(2)).toContainText("1.234567 USDC");
  await page.getByRole("button", { name: "By report" }).click();
  await expect(rows).toHaveCount(4);
  await page.getByRole("combobox", { name: "History" }).selectOption("90");
  await expect(rows).toHaveCount(5);
});

test("Loop carry compares signed spreads on desktop and keeps exact figures on mobile", async ({ page }) => {
  const rows = [.07, .02].map((apr, index) => ({
    status: "active", label: "Pair " + index, addresses: { market: "0x" + String(index + 1).repeat(40) },
    collateral_yield: { apr }, metrics: { average_borrow_rate: .04, deposits_usd: 100, idle_liquidity: 5, idle_liquidity_usd: 5 },
    borrow_token: { symbol: "USDC" }, collateral_token: { symbol: "WETH" }, deployment_time: "2026-12-12T06:00:12Z",
  }));
  await page.route("**/api/**", route => route.fulfill({ status: 503 }));
  await page.route("**/api/flex/markets?**", route => route.fulfill({ json: { rows, freshness: { data_state: "ready" } } }));
  await page.goto("/flex");
  await page.getByRole("button", { name: "Loop carry" }).click();
  const table = page.getByRole("table", { name: "Loop carry comparison at 2x" });
  await expect(table.locator("tbody tr").first()).toContainText("+3.00 pp");
  await expect(table.locator("tbody tr").first()).toContainText("10.00%");
  await expect(table.locator("tbody tr").last()).toContainText("−2.00 pp");
  const marks = table.locator(".spread-scale b");
  const [positive, negative] = await marks.evaluateAll(nodes => nodes.map(n => n.getBoundingClientRect()));
  expect(positive.left).toBeCloseTo(negative.right, 1);
  await page.setViewportSize({ width: 320, height: 844 });
  await expect(marks.first()).toBeHidden();
  await expect(table.getByText("−2.00 pp")).toBeVisible();
  await table.getByRole("button", { name: "Details for Pair 1" }).click();
  await expect(table).toContainText("No payback");
  await expect(table.locator('tr[aria-current="true"]')).toContainText("Pair 0");
  await page.getByRole("button", { name: "5×" }).click();
  await expect(page.getByRole("table", { name: "Loop carry comparison at 5x" })).toContainText("19.00%");
});

test("Selecting a different UTC week closes previous evidence and keeps native events separate", async ({ page }) => {
  const products = [{ product: "ycrv", value_crvusd_at_deposit: 3, event_count: 1 }, { product: "yyb", value_crvusd_at_deposit: 0, event_count: 0 }];
  const week = { products, status: "finalized", history_complete: true, total_crvusd_at_deposit: 3 };
  const first = "2026-11-05T00:00:00Z", second = "2026-11-12T00:00:00Z", end = "2026-11-19T00:00:00Z";
  const events = [first, second].map((block_time, log_index) => ({ block_time, log_index, tx_hash: transaction, value_crvusd_at_deposit: 3, pps_at_deposit: 1, reward_shares: 3 }));
  await page.route("**/api/ylockers/rewards?**", route => route.fulfill({ json: {
    freshness: { status: "fresh" },
    reporting_weeks: [{ ...week, calendar_week: 2, week_start: second, week_end: end }, { ...week, calendar_week: 1, week_start: first, week_end: second }],
    cycles: [{ product: "ycrv", product_label: "yCRV", cycle_start: first, cycle_end: end, native_week: 42, history_complete: true, event_count: 2, events }],
  } }));
  await page.goto("/reports?view=lockers");
  const selected = page.getByRole("table", { name: "UTC weeks" }).locator("tr.selected");
  await selected.getByRole("button", { name: /Deposits for/ }).click();
  await expect(page.locator(".deposit-event")).toHaveCount(1);
  await page.getByRole("list", { name: /yLocker rewards/ }).getByRole("button").first().click();
  await expect(selected).toContainText("Nov 5");
  await expect(page.locator(".deposit-event")).toHaveCount(0);
  await page.getByRole("button", { name: "Locker cycles" }).click();
  await page.getByRole("button", { name: /Deposits for/ }).click();
  await expect(page.locator(".deposit-event")).toHaveCount(2);
});

test("Flex keeps newer markets on the same 30-day axis and shows mobile sort values", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 844 });
  const market = {
    status: "active", label: "New pair", addresses: { market: address },
    metrics: { deposits_usd: 100, idle_liquidity_usd: 20, idle_liquidity: 20, utilization: .8, lender_apr: .05 },
    borrow_token: { symbol: "USDC" }, collateral_token: { symbol: "WETH" }, deployment_time: "2026-12-06T00:00:00Z",
  };
  const points = Array.from({ length: 7 }, (_, i) => ({
    sampled_at: new Date(Date.UTC(2026, 11, 6 + i)).toISOString(), lender_apr: .02 + i * .005,
  }));
  await page.route("**/api/**", route => route.fulfill({ status: 503 }));
  await page.route("**/api/flex/markets?**", route => route.fulfill({ json: { rows: [market], freshness: { data_state: "ready" } } }));
  await page.route("**/history?**", route => route.fulfill({ json: {
    points, coverage: { requested_start: "2026-11-12T14:00:00Z", coverage_ratio: 1, expected_points: 7, points: 7 },
  } }));
  await page.goto("/flex");
  const table = page.getByRole("table", { name: "Markets", exact: true });
  const line = table.locator("polyline");
  await expect(line).toBeVisible();
  const fraction = await line.evaluate(el => el.getBoundingClientRect().width / el.closest("svg")!.getBoundingClientRect().width);
  expect(fraction).toBeCloseTo(6 / 30);
  await expect(table.getByText("7 samples")).toBeVisible();
  await page.getByLabel("Sort markets").selectOption("utilization:descending");
  await expect(table.getByText("Utilization 80.00%")).toBeVisible();
  await page.getByLabel("Sort markets").selectOption("idle_liquidity_usd:ascending");
  await expect(table.getByText("Idle liquidity $20")).toBeVisible();
});

test("Yield changes keeps TVL sorting available on mobile", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 844 });
  const risers = [1, 2].map(n => ({ ...vault, symbol: "Vault " + n, vault_address: "0x" + String(n).repeat(40), tvl_usd: n * 1e6, delta_apy: .1 / n }));
  await page.route("**/api/changes?**", route => route.fulfill({ json: { movers: { risers, fallers: [] } } }));
  await page.goto("/markets?view=changes");
  const first = page.locator(".movers").first().locator("tbody tr").first();
  await expect(first).toContainText("Vault 1");
  await page.getByRole("button", { name: /TVL/ }).first().click();
  await expect(first).toContainText("Vault 2");
});

test("Staking distinguishes zero rewards and labels the actual epoch start and history window", async ({ page }) => {
  const snapshots = ["2026-11-01", "2026-11-02", "2026-11-03", "2026-11-04", "2026-12-13"]
    .map((observed_at, i) => ({ observed_at, combined_staked: i + 1 }));
  const epochs = [{ epoch: 21, epoch_start: "2026-11-26T00:00:00Z", is_finalized: true, reward_total: 12, reward_styfi: 0 }];
  await page.route("**/api/styfi?**", route => route.fulfill({ json: {
    current_reward_state: { apr_reward_epoch: 21, styfi_current_reward: 0, styfix_current_reward: 0 },
    series: { snapshots, epochs },
  } }));
  await page.goto("/styfi");
  await page.getByRole("button", { name: "122d" }).click();
  await expect(page.getByRole("slider")).toHaveAttribute("aria-valuemax", "4");
  await expect(page.locator(".participation .plot-dates span")).toHaveText(["Nov 1", "Nov 15", "Nov 29", "Dec 13"]);
  await page.getByRole("button", { name: "Epoch rewards" }).click();
  await expect(page.locator(".epoch-heading")).toContainText("Started Nov 26");
  await expect(page.getByText(/No base rewards allocated/)).toBeVisible();
});
