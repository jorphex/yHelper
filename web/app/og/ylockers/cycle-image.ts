import { NextResponse } from "next/server";
import { internalApiUrl } from "../../lib/api";
import { renderYlockerCycleImage, type YlockerCycleImageData } from "../../lib/ylocker-cycle-image";

type CycleSource = Partial<Record<keyof YlockerCycleImageData | "product" | "status" | "history_complete", unknown>>;

function isRewardAmount(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0;
}

function isVerifiedCycle(cycle: CycleSource | undefined, product: string, week: number): cycle is YlockerCycleImageData {
  return cycle?.history_complete === true
    && cycle.status === "finalized"
    && cycle.product === product
    && cycle.native_week === week
    && typeof cycle.product_label === "string" && cycle.product_label.trim().length > 0
    && typeof cycle.cycle_start === "string" && typeof cycle.cycle_end === "string"
    && Date.parse(cycle.cycle_end) > Date.parse(cycle.cycle_start)
    && typeof cycle.event_count === "number" && Number.isSafeInteger(cycle.event_count) && cycle.event_count >= 0
    && isRewardAmount(cycle.reward_shares) && isRewardAmount(cycle.value_crvusd_at_deposit)
    && (cycle.event_count > 0 || (cycle.reward_shares === 0 && cycle.value_crvusd_at_deposit === 0));
}

export async function getYlockerCycleImage({ product, nativeWeek }: { product: string; nativeWeek: string }) {
  const week = Number(nativeWeek);
  if (!/^(ycrv|yyb)$/.test(product) || !/^\d+$/.test(nativeWeek) || !Number.isSafeInteger(week)) {
    return NextResponse.json({ detail: "Image not found" }, { status: 404, headers: { "cache-control": "no-store" } });
  }
  let source: Response;
  try {
    source = await fetch(internalApiUrl(`/ylockers/rewards/${product}/cycles/${nativeWeek}`), { cache: "no-store", signal: AbortSignal.timeout(5000) });
  } catch {
    return NextResponse.json({ detail: "Image source unavailable" }, { status: 503, headers: { "cache-control": "no-store", "retry-after": "60" } });
  }
  if (!source.ok) {
    const status = source.status === 409 ? 409 : source.status === 404 ? 404 : 503;
    return NextResponse.json({ detail: status === 409 ? "Cycle is not finalized" : "Image not available" }, { status, headers: { "cache-control": "no-store", ...(status >= 500 || status === 409 ? { "retry-after": "60" } : {}) } });
  }
  const payload = await source.json().catch(() => null) as { cycle?: CycleSource } | null;
  const cycle = payload?.cycle;
  if (!isVerifiedCycle(cycle, product, week)) {
    return NextResponse.json({ detail: "Image source unavailable" }, { status: 503, headers: { "cache-control": "no-store", "retry-after": "60" } });
  }
  const response = await renderYlockerCycleImage(cycle);
  response.headers.set("content-type", "image/png");
  response.headers.set("cache-control", "public, max-age=86400, s-maxage=604800, immutable");
  response.headers.set("content-location", `/og/ylockers/v2/${product}/${nativeWeek}`);
  response.headers.set("content-disposition", "inline");
  response.headers.set("x-content-type-options", "nosniff");
  return response;
}
