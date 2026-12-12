"use client";

import { useQuery } from "@tanstack/react-query";
import { apiUrl } from "../lib/api";
import { fetchJson } from "../lib/fetch-json";
import type { StYfiResponse } from "./use-styfi-data";
import type { FlexMarketsResponse } from "./use-flex-data";
import type { YlockerRewardsResponse } from "./use-ylocker-rewards";

// Keep each destination usable when another product's source is unavailable.
async function optionalJson<T>(url: string, signal?: AbortSignal): Promise<T | null> {
  try {
    return await fetchJson<T>(url, { signal, timeoutMs: 8_000 });
  } catch {
    return null;
  }
}

async function fetchHomeData(signal?: AbortSignal) {
  const [styfi, flex, rewards] = await Promise.all([
    optionalJson<StYfiResponse>(apiUrl("/styfi", { days: 30, epoch_limit: 3 }), signal),
    optionalJson<FlexMarketsResponse>(apiUrl("/flex/markets", { status: "active" }), signal),
    optionalJson<YlockerRewardsResponse>(apiUrl("/ylockers/rewards", { limit: 8, include_events: false }), signal),
  ]);
  return { styfi, flex, rewards };
}

export function useHomeData() {
  return useQuery({ queryKey: ["home-products"], queryFn: ({ signal }) => fetchHomeData(signal), refetchInterval: 5 * 60_000, staleTime: 60_000 });
}
