"use client";

import { VaultSourceNote } from "../components/source-notes";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { usePathname, useSearchParams } from "next/navigation";
import { TableSkeleton } from "../components/skeleton";
import { MarketFilter } from "../components/market-filter";
import { ProductHeader, Stat } from "../components/product";
import { MarketModeNav } from "../components/market-mode-nav";
import { ScatterPlot } from "../components/visuals/charts";
import { CHANGE_WINDOWS, changesOptions } from "../hooks/use-changes-data";
import { formatPct, formatPercentagePoints, formatRelativeAge, formatUsd, yearnVaultUrl } from "../lib/format";
import { marketScope, UNIVERSE_VALUES, universeLabel } from "../lib/universe";
import { queryChoice, replaceQuery } from "../lib/url";
import { MoverTable } from "./components";

function comparisonLabel(window: "24h" | "7d" | "30d"): string {
  if (window === "24h") return "24 hours vs preceding 24 hours";
  if (window === "30d") return "30 days vs preceding 30 days";
  return "7 days vs preceding 7 days";
}

const ageLabel = (seconds: number | null | undefined) => formatRelativeAge(seconds, "ago");

export function ChangesView() {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const [compact, setCompact] = useState(false);
  const query = { ...marketScope(searchParams), window: queryChoice(searchParams, "window", CHANGE_WINDOWS, "7d") };
  const updateQuery = (updates: Record<string, string | null>) => replaceQuery(pathname, searchParams, updates);

  useEffect(() => {
    const media = window.matchMedia("(max-width: 720px)");
    const update = () => setCompact(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);

  const { data, isLoading, error, refetch } = useQuery(changesOptions(query));
  if (error && !data) {
    return <div className="error-state"><h2>Markets are temporarily unavailable</h2><button className="button button-primary section-sm" onClick={() => refetch()}>Retry</button></div>;
  }

  const summary = data?.summary;
  const compared = summary?.vaults_with_change ?? 0;
  const totalTvl = summary?.tracked_tvl_usd ?? 0;
  const riserTvl = summary?.riser_tvl_usd ?? 0;
  const fallerTvl = summary?.faller_tvl_usd ?? 0;
  const neutralTvl = Math.max(0, totalTvl - riserTvl - fallerTvl);
  const breadth = [
    { label: "Strengthening", count: summary?.riser_vaults ?? 0, tvl: riserTvl, tone: "positive" },
    { label: "Weakening", count: summary?.faller_vaults ?? 0, tvl: fallerTvl, tone: "warning" },
    { label: "Unchanged", count: summary?.flat_vaults ?? 0, tvl: neutralTvl, tone: "muted" },
  ];

  const moverRows = [...(data?.movers?.risers ?? []), ...(data?.movers?.fallers ?? [])];
  const newestMetricAge = ageLabel(data?.freshness?.newest_comparison_age_seconds);
  const sharedAge = Boolean(newestMetricAge) && moverRows.every(row => ageLabel(row.age_seconds) === newestMetricAge);
  const currentComparisons = data?.freshness?.current_comparisons;
  const trackedComparisons = data?.freshness?.tracked_comparisons;
  const currentScopeNote = [
    newestMetricAge ? `Latest price per share (PPS) ${newestMetricAge}` : null,
    currentComparisons != null && trackedComparisons != null
      ? `${currentComparisons} of ${trackedComparisons} comparisons within the freshness window`
      : null,
  ].filter(Boolean).join(" · ");

  return (
    <div className="markets-surface">
      <ProductHeader title="Vault research">
        {summary && <>
          <Stat label="Compared TVL">{formatUsd(totalTvl)}</Stat>
          <Stat label="TVL-weighted change">{formatPercentagePoints(summary.tvl_weighted_delta)}</Stat>
        </>}
      </ProductHeader>
      <MarketModeNav active="changes" />
      <VaultSourceNote source={data?.source_freshness} />
      <section className="product-controls change-filters">
        <label><span className="filter-label">Window</span><select aria-label="Window" className="filter-control" value={query.window} onChange={(event) => updateQuery({ window: event.target.value })}><option value="24h">24 hours vs prior 24 hours</option><option value="7d">7 days vs prior 7 days</option><option value="30d">30 days vs prior 30 days</option></select></label>
        <MarketFilter market={query.market} universe={query.universe} minTvl={query.minTvl} onChange={(market) => updateQuery({ market })} />
        <label><span className="filter-label">Vault set</span><select aria-label="Vault set" className="filter-control" value={query.universe} onChange={(event) => updateQuery({ universe: event.target.value, min_tvl: null, min_points: null })}>{UNIVERSE_VALUES.map((universe) => <option key={universe} value={universe}>{universeLabel(universe)}</option>)}</select></label>
      </section>

      <div className="product-tools">
        <h2>{comparisonLabel(query.window)}</h2>
        {summary && <span>{compared} of {summary.vaults_eligible ?? 0} eligible vaults compared</span>}
        {currentScopeNote && <span>{currentScopeNote}</span>}
      </div>
      <section className="section section-lg">
        {isLoading ? <table className="decision-table" aria-label="Loading yield changes"><tbody><TableSkeleton rows={8} columns={6} /></tbody></table> : <>
          <MoverTable title="Yield increased" direction="strengthening" rows={data?.movers?.risers ?? []} universe={query.universe} market={query.market} window={query.window} compact={compact} sharedAge={sharedAge} />
          <MoverTable title="Yield decreased" direction="weakening" rows={data?.movers?.fallers ?? []} universe={query.universe} market={query.market} window={query.window} compact={compact} sharedAge={sharedAge} />
        </>}
      </section>
      <section className="detail-section"><h2 className="detail-title">Across vaults</h2>
        {compared > 0 && <>
          {(["count", "tvl"] as const).map(key => {
            const total = key === "count" ? compared : totalTvl;
            return total > 0 && <div className="breadth" key={key}>{key === "count" ? "Vaults" : "TVL"}
              <div className="meter-track" aria-hidden="true">{breadth.map(item => <span key={item.label} className={`meter-segment tone-${item.tone}`} style={{ width: item[key] / total * 100 + "%" }} />)}</div>
            </div>;
          })}
          <table className="product-table" aria-label="Yield direction">
            <thead><tr><th>Direction</th><th className="numeric">Vaults</th><th className="numeric">TVL</th></tr></thead>
            <tbody>{breadth.map(item => <tr key={item.label}>
              <td><span className={`meter-dot tone-${item.tone}`} /> {item.label}</td>
              <td className="numeric">{item.count}<small>{formatPct(item.count / compared, 0)}</small></td>
              <td className="numeric">{formatUsd(item.tvl)}{totalTvl > 0 && <small>{formatPct(item.tvl / totalTvl, 0)}</small>}</td>
            </tr>)}</tbody>
          </table>
        </>}
      </section>
      <section className="section section-lg market-scatter"><ScatterPlot title={`Current yield against ${query.window} change`} xLabel={`${query.window} change`} yLabel={`Current ${query.window} APY`} points={moverRows.filter((row) => row.delta_apy != null && row.realized_apy_window != null).map((row) => ({ id: `${row.chain_id}:${row.vault_address}`, x: row.delta_apy, y: row.realized_apy_window, size: row.tvl_usd, tone: (row.delta_apy ?? 0) > 0 ? "positive" : "negative", href: yearnVaultUrl(row.chain_id, row.vault_address), tooltip: `${row.symbol ?? row.vault_address}\nChange: ${formatPercentagePoints(row.delta_apy)}\nCurrent: ${formatPct(row.realized_apy_window)}\nTVL: ${formatUsd(row.tvl_usd)}` }))} xFormatter={(value) => formatPercentagePoints(value, 1)} yFormatter={(value) => formatPct(value, 1)} /><p className="muted viz-legend">Bubble size reflects TVL. Select a vault to open it.</p></section>


    </div>
  );
}
