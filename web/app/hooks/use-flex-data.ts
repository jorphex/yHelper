"use client";

import { queryOptions, useInfiniteQuery, useQuery, useQueryClient, type QueryFunctionContext } from "@tanstack/react-query";
import { useEffect } from "react";
import { apiUrl } from "../lib/api";
import { fetchJson } from "../lib/fetch-json";

type FlexStatus = "active" | "deprecated" | "unendorsed";

type FlexFreshness = {
  data_state: "ready" | "delayed" | "unavailable";
  indexed_through: string | null;
  age_seconds: number | null;
  stale_after_seconds: number;
  block_number: number | null;
  reconciliation_verdict: "ok" | "mismatch" | "unavailable" | null;
  reconciliation_checked_at: string | null;
};

type FlexMarketMetrics = {
  collateral_raw: string;
  collateral: number;
  collateral_usd: number;
  debt_raw: string;
  debt: number;
  debt_usd: number;
  deposits_raw: string;
  deposits: number;
  deposits_usd: number;
  idle_liquidity_raw: string;
  idle_liquidity: number;
  idle_liquidity_usd: number;
  utilization: number;
  lender_apr: number;
  average_borrow_rate: number;
};

export type FlexMarket = {
  chain_id: 1;
  label: string;
  status: FlexStatus;
  endorsement_status: "endorsed" | "unendorsed";
  contract_version: "1.0.0" | "1.1.0";
  deployment_block: number;
  deployment_time: string;
  collateral_token: { address: string; symbol: string; decimals: number };
  borrow_token: { address: string; symbol: string; decimals: number };
  addresses: {
    market: string;
    lender: string;
    collateral_token: string;
    borrow_token: string;
    price_oracle: string;
    auction: string;
  };
  metrics: FlexMarketMetrics | null;
  collateral_yield?: { apr: number; asset_symbol: string; observed_at: string; source?: "pps" | "oracle_price" } | null;
  has_market_peg?: boolean;
  latest_block_number: number | null;
  latest_block_time: string | null;
};

type FlexSummary = {
  markets: { total: number; active: number; deprecated: number; unendorsed: number };
  collateral_usd: number;
  debt_usd: number;
  deposits_usd: number;
  idle_liquidity_usd: number;
  utilization: number | null;
  weighted_lender_apr: number | null;
  weighted_average_borrow_rate: number | null;
};

export type FlexMarketsResponse = {
  freshness: FlexFreshness;
  summary: FlexSummary;
  rows: FlexMarket[];
};

export type FlexHistoryPoint = {
  sampled_at: string;
  block_number: number;
  block_time: string;
  collateral_usd: number;
  debt_usd: number;
  deposits_usd: number;
  idle_liquidity_usd: number;
  utilization: number;
  lender_apr: number;
  average_borrow_rate: number;
  collateral_price_in_borrow_token: number;
  collateral_apr?: number | null;
};

export type FlexMarketPeg = {
  asset_symbol: string;
  usdc_per_token: number;
  pool_address: string;
  block_number: number;
  block_time: string;
  history?: Array<{ block_number: number; block_time: string; usdc_per_token: number }>;
  stats?: {
    min_30d: number;
    max_30d: number;
    avg_30d: number;
    max_drop_30d: number;
    points: number;
  } | null;
};

export type FlexEventsSummary = {
  redemptions: {
    count: number;
    total_debt: number;
    largest_debt: number | null;
    highest_annual_rate: number | null;
    last_at: string | null;
  };
  liquidations: {
    count: number;
    partial_count: number;
    full_count: number;
    total_debt: number;
    total_collateral: number;
    last_at: string | null;
  };
};

export type FlexMarketDetailResponse = {
  freshness: FlexFreshness;
  market: FlexMarket;
  risk: {
    minimum_debt_raw: string | null;
    minimum_debt: number | null;
    safe_ltv: number | null;
    maximum_ltv: number | null;
    maximum_penalty_ltv: number | null;
    minimum_liquidation_fee: number | null;
    maximum_liquidation_fee: number | null;
    minimum_annual_interest_rate: number | null;
    maximum_annual_interest_rate: number | null;
  };
  oracle: {
    address: string;
    description: string | null;
    collateral_price_in_borrow_token: number | null;
    borrow_token_usd_price: number | null;
  };
  events_summary?: FlexEventsSummary | null;
};

type FlexHistoryResponse = {
  market_address: string;
  freshness: FlexFreshness;
  coverage: {
    requested_start: string;
    first_point_at: string | null;
    latest_point_at: string | null;
    points: number;
    expected_points: number;
    coverage_ratio: number;
  };
  collateral_apr_source?: "pps" | "oracle_price" | null;
  points: FlexHistoryPoint[];
};

type FlexRedemptionPriorityPoint = {
  annual_interest_rate_raw: string;
  annual_interest_rate: number;
  redeemable_before_raw: string;
  redeemable_before: number;
};

export type FlexRedemptionPriorityResponse = {
  scope: { chain_id: 1; network: "ethereum"; source: "flex_ui_api" };
  market_address: string;
  borrow_token: { address: string; symbol: string; decimals: number };
  rate_scale: { one_pct_raw: string; unit: string };
  total_debt_raw: string | null;
  total_debt: number | null;
  idle_liquidity_raw: string | null;
  idle_liquidity: number | null;
  points: FlexRedemptionPriorityPoint[];
  source_url: string | null;
  freshness: {
    data_state: "ready" | "delayed" | "unavailable";
    source_block_number: number | null;
    source_block_time: string | null;
    source_age_seconds: number | null;
    fetched_at: string | null;
    fetched_age_seconds: number | null;
    stale_after_seconds: number;
    last_attempted_at: string | null;
    last_error: string | null;
  };
};

type FlexTroveHealthResponse = {
  scope: { chain_id: 1; network: "ethereum"; source: "flex_ui_api" };
  market_address: string;
  collateral_token: { address: string; symbol: string; decimals: number };
  borrow_token: { address: string; symbol: string; decimals: number };
  metrics: {
    active_troves: number;
    total_collateral_raw: string;
    total_collateral: number;
    total_debt_raw: string;
    total_debt: number;
    median_ltv: number | null;
    maximum_position_ltv: number | null;
    minimum_buffer_to_max_ltv: number | null;
    near_max_threshold: number;
    near_max_troves: number;
    debt_near_max_raw: string;
    debt_near_max: number;
    debt_near_max_share: number | null;
    largest_debt_share: number | null;
  } | null;
  freshness: FlexRedemptionPriorityResponse["freshness"];
};

type FlexActivityRow = {
  chain_id: 1;
  market_address: string;
  market_label: string;
  contract_version: string;
  block_number: number;
  block_time: string;
  tx_hash: string;
  log_index: number;
  event: string;
  actors: Record<string, string | number | boolean>;
  amounts: Record<string, string | number | boolean>;
  redemption?: { troves: number | null; highest_annual_rate: number | null } | null;
};

type FlexActivityResponse = {
  freshness: FlexFreshness;
  pagination: { limit: number; next_cursor: string | null };
  rows: FlexActivityRow[];
};

export type FlexPerformanceRow = {
  market_address: string;
  market_label: string;
  kind: "trove" | "lender_position" | "lender_pool";
  position_id: string | null;
  start_value_usd: number | null;
  end_value_usd: number | null;
  net_funding_usd: number | null;
  pnl_usd: number | null;
  is_complete: boolean;
  issue: string | null;
  trove?: {
    status: "open" | "dormant" | "closed" | "liquidated";
    opened_at: string;
    exited_at: string | null;
    borrow_token_symbol: string;
    upfront_fees: number;
    interest: number;
    collateral_pnl_usd?: number | null;
    borrow_cost_usd?: number | null;
  } | null;
};

type FlexPerformanceSide = {
  pnl_usd: number | null;
  end_value_usd: number | null;
  positions: number;
  covered_positions: number;
  rows: FlexPerformanceRow[];
};

export type FlexPerformanceResponse = {
  scope: {
    chain_id: 1;
    source: "ethereum_archive_rpc";
    address: string | null;
    ens_name?: string | null;
    market_status: "active" | "all";
  };
  period: { days: number; start_at: string; end_at: string; start_block: number; end_block: number };
  freshness: { data_state: "ready" | "delayed" };
  borrowers: FlexPerformanceSide;
  lenders: FlexPerformanceSide;
};

export const FLEX_PERIODS = [7, 30, 90] as const;
export type FlexPeriod = typeof FLEX_PERIODS[number];

function performanceOptions(address: string | null, days: FlexPeriod) {
  return {
    queryKey: ["flex-performance", address, days],
    queryFn: ({ signal }: QueryFunctionContext) => fetchJson<FlexPerformanceResponse>(apiUrl("/flex/performance", { address, days }), { signal, timeoutMs: 75_000 }),
    staleTime: 5 * 60_000,
    retry: false,
  };
}

export function useFlexPerformance(address: string | null, days: FlexPeriod, enabled: boolean) {
  const client = useQueryClient();
  const query = useQuery({
    ...performanceOptions(address, days), enabled,
    placeholderData: (previous, previousQuery) => previousQuery?.queryKey[1] === address ? previous : undefined,
  });
  useEffect(() => {
    if (!enabled || !query.isSuccess || query.isPlaceholderData) return;
    let cancelled = false;
    void (async () => {
      // Archive calculations are expensive; warm one period at a time after the visible result.
      for (const period of FLEX_PERIODS) {
        if (cancelled) break;
        if (period !== days) await client.prefetchQuery(performanceOptions(address, period));
      }
    })();
    return () => {
      cancelled = true;
      void client.cancelQueries({ queryKey: ["flex-performance", address], type: "inactive" });
    };
  }, [client, address, days, enabled, query.isSuccess, query.isPlaceholderData]);
  return query;
}

function marketOptions<T>(address: string | null, path = "", query?: { days: FlexPeriod; interval: "day" }) {
  return queryOptions({
    queryKey: ["flex-market", address, path, query],
    queryFn: ({ signal }) => fetchJson<T>(apiUrl(`/flex/markets/${address}${path}`, query), { signal }),
    enabled: Boolean(address),
  });
}

function marketResources(address: string | null) {
  return {
    detail: marketOptions<FlexMarketDetailResponse>(address),
    peg: { ...marketOptions<FlexMarketPeg | null>(address, "/peg"), retry: false },
    redemption: marketOptions<FlexRedemptionPriorityResponse>(address, "/redemption-priority"),
    health: marketOptions<FlexTroveHealthResponse>(address, "/trove-health"),
  };
}

function marketHistoryOptions(address: string | null, days: FlexPeriod) {
  return marketOptions<FlexHistoryResponse>(address, "/history", { days, interval: "day" });
}

export function useFlexMarketData(market: FlexMarket | null, days: FlexPeriod) {
  const address = market?.addresses.market ?? null;
  const { detail, peg, redemption, health } = marketResources(address);
  return {
    history: useQuery({
      ...marketHistoryOptions(address, days),
      placeholderData: (previous, query) => query?.queryKey[1] === address ? previous : undefined,
    }),
    detail: useQuery(detail),
    peg: useQuery({ ...peg, enabled: Boolean(market?.has_market_peg) }),
    redemptionPriority: useQuery({ ...redemption, refetchInterval: 5 * 60_000 }),
    troveHealth: useQuery({ ...health, refetchInterval: 5 * 60_000 }),
  };
}

export function useFlexMarketPreload(markets: FlexMarket[]) {
  const client = useQueryClient();
  const addresses = markets.map(market => market.addresses.market).join(",");
  const pegAddresses = markets.filter(market => market.has_market_peg).map(market => market.addresses.market).join(",");
  useEffect(() => {
    if (!addresses) return;
    const targets = addresses.split(",");
    const pegTargets = new Set(pegAddresses.split(","));
    for (const address of targets) {
      for (const days of FLEX_PERIODS) {
        void client.prefetchQuery(marketHistoryOptions(address, days));
      }
      const { detail, peg, redemption, health } = marketResources(address);
      void client.prefetchQuery(detail);
      void client.prefetchQuery(redemption);
      void client.prefetchQuery(health);
      if (pegTargets.has(address)) void client.prefetchQuery(peg);
    }
    return () => {
      for (const address of targets) void client.cancelQueries({ queryKey: ["flex-market", address], type: "inactive" });
    };
  }, [client, addresses, pegAddresses]);
}

export function useFlexMarkets() {
  return useQuery({
    queryKey: ["flex-markets", "all"],
    queryFn: ({ signal }) => fetchJson<FlexMarketsResponse>(apiUrl("/flex/markets", { status: "all" }), { signal }),
    staleTime: 60_000,
    refetchInterval: 5 * 60_000,
  });
}

export function useFlexActivity(filters: {
  market_address?: string;
  event?: string;
  trove_id?: string;
  after_block?: number;
  through_block?: number;
}) {
  return useInfiniteQuery({
    queryKey: ["flex-activity", filters],
    queryFn: ({ pageParam, signal }) => fetchJson<FlexActivityResponse>(apiUrl("/flex/activity", {
      limit: 12,
      cursor: pageParam || undefined,
      ...filters,
      group_redemptions: filters.event === "redemption" || undefined,
    }), { signal }),
    initialPageParam: "",
    getNextPageParam: (lastPage) => lastPage.pagination.next_cursor ?? undefined,
    staleTime: 60_000,
  });
}
