"use client";

import { useQuery } from "@tanstack/react-query";
import { apiUrl } from "../lib/api";
import { fetchJson } from "../lib/fetch-json";

const REPORT_REFRESH_MS = 3 * 60_000;

type ReportResponse = {
  trailing_24h?: {
    report_count?: number | null;
    vault_count?: number | null;
    strategy_count?: number | null;
  } | null;
  available_chains?: Array<{ chain_id: number; chain_label?: string | null }> | null;
  recent?: Array<{
    chain_id: number;
    chain_label?: string | null;
    block_time: string | null;
    tx_hash: string;
    log_index: number;
    vault_address: string;
    vault_symbol?: string | null;
    token_symbol?: string | null;
    token_decimals?: number | null;
    vault_version?: string | null;
    strategy_address: string;
    strategy_name?: string | null;
    report_type?: "realized_result" | "accounting_update";
    gain?: string | null;
    loss?: string | null;
    debt_after?: string | null;
    fee_assets?: string | null;
    refund_assets?: string | null;
  }> | null;
} | null;

export type Report = NonNullable<NonNullable<ReportResponse>["recent"]>[number];

type ReportQuery = {
  days?: number;
  chainId?: number | null;
  vaultAddress?: string | null;
  limit?: number;
  meaningfulOnly?: boolean;
};

export function useReportData(query: ReportQuery) {
  const params = {
    days: query.days ?? 90,
    chain_id: query.chainId ?? null,
    vault_address: query.vaultAddress ?? null,
    limit: query.limit ?? 50,
    meaningful_only: query.meaningfulOnly ?? false,
  };
  return useQuery({
    queryKey: ["reports", params.days, params.chain_id, params.vault_address, params.limit, params.meaningful_only],
    queryFn: ({ signal }) => fetchJson<ReportResponse>(apiUrl("/reports", params), { signal }),
    refetchInterval: REPORT_REFRESH_MS,
    staleTime: 30_000,
  });
}
