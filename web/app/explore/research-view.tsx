"use client";

import { VaultSourceNote } from "../components/source-notes";
import { RiskAssessmentLink } from "../components/risk-assessment-link";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Fragment, useEffect, useRef, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { DataLoadError } from "../components/error-state";
import { MarketFilter } from "../components/market-filter";
import { MarketModeNav } from "../components/market-mode-nav";
import { EmptyState } from "../components/empty-state";
import { TableSkeleton } from "../components/skeleton";
import { ProductHeader, Stat, Guide } from "../components/product";
import { VaultLink } from "../components/vault-link";
import { compositionOptions } from "../hooks/use-composition-data";
import { discoverOptions } from "../hooks/use-discover-data";
import { chainLabel, formatUsdCompact, formatPct, formatPercentagePoints, formatUsd, vaultCountLabel } from "../lib/format";
import {
  marketLabel,
  marketScope,
  UNIVERSE_VALUES,
  universeLabel,
} from "../lib/universe";
import { queryChoice, queryInt, replaceQuery } from "../lib/url";
import { OverviewTab } from "../structure/overview-tab";

const SORT_COLUMNS = [
  { key: "tvl", label: "TVL", ariaLabel: "Sort by TVL" },
  { key: "est_apy", label: "Est. APY", ariaLabel: "Sort by estimated APY" },
  { key: "apy_30d", label: "Realized APY · 30d", mobileLabel: "30d APY", ariaLabel: "Sort by 30d realized APY" },
  { key: "momentum", label: "7d vs 30d", mobileLabel: "7d−30d", ariaLabel: "Sort by 7d versus 30d realized APY" },
] as const;
type VaultSortKey = typeof SORT_COLUMNS[number]["key"];
const SORT_VALUES = SORT_COLUMNS.flatMap(({ key }) => [`${key}:desc`, `${key}:asc`] as const);

export function VaultResearchView() {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const sortButtons = useRef<Partial<Record<VaultSortKey, HTMLButtonElement | null>>>({});
  const pendingSortFocus = useRef<VaultSortKey | null>(null);
  const query = {
    ...marketScope(searchParams),
    chain: queryInt(searchParams, "chain", null, { min: 1 }),
    search: searchParams.get("q") ?? "",
    limit: queryInt(searchParams, "limit", 30, { min: 10, max: 10000 }),
    sort: queryChoice(searchParams, "sort", SORT_VALUES, "tvl:desc"),
  };
  const showVaults = searchParams.get("view") !== "structure";

  const updateQuery = (updates: Record<string, string | number | null | undefined>) =>
    replaceQuery(pathname, searchParams, updates, pathname === "/markets" ? undefined : router);

  const [sort, direction] = query.sort.split(":");
  const sortKey = sort as VaultSortKey;
  const sortDirection = direction as "asc" | "desc";
  const toggleColumnSort = (key: VaultSortKey) => {
    const nextDirection = sortKey === key && sortDirection === "desc" ? "asc" : "desc";
    pendingSortFocus.current = key;
    updateQuery({ sort: `${key}:${nextDirection}` });
  };
  useEffect(() => {
    const key = pendingSortFocus.current;
    if (!key) return;
    pendingSortFocus.current = null;
    window.requestAnimationFrame(() => sortButtons.current[key]?.focus());
  }, [query.sort]);
  const { universe, market, minTvl, minPoints, chain } = query;
  const vaults = useQuery({ ...discoverOptions({ universe, market, minTvl, minPoints, sort, dir: direction, chain }), enabled: showVaults });
  const composition = useQuery({ ...compositionOptions({ universe, market, minTvl }), enabled: !showVaults });
  const activeQuery = showVaults ? vaults : composition;
  const { data, isLoading } = vaults;

  const search = query.search.trim().toLowerCase();
  const matchingRows = (data?.rows ?? []).filter((row) => !search || [row.symbol, row.token_symbol, row.vault_address].some((value) => value?.toLowerCase().includes(search)));
  const visibleRows = matchingRows.slice(0, query.limit);
  const coverage = data?.coverage?.coverage_ratio;
  const summary = data?.summary;
  const [showFilters, setShowFilters] = useState(false);
  const [expanded, setExpanded] = useState("");
  const advanced = query.market !== "all" || chain || universe !== "core";

  return (
    <div className="markets-surface">
      <ProductHeader title="Vault research">
        {!showVaults && composition.data ? <>
          <Stat label="Tracked TVL">{formatUsdCompact(composition.data.summary.total_tvl_usd)}</Stat>
          <Stat label="Vaults">{composition.data.summary.vaults}</Stat>
        </> : showVaults && summary && <>
          <Stat label="Tracked TVL"><span title={formatUsd(summary.total_tvl_usd)}>{formatUsdCompact(summary.total_tvl_usd)}</span></Stat>
          <Stat label="TVL-weighted 30d APY">{formatPct(summary.tvl_weighted_realized_apy_30d)}</Stat>
        </>}
      </ProductHeader>
      <MarketModeNav active={showVaults ? "vaults" : "structure"} />
      <VaultSourceNote source={activeQuery.data?.source_freshness} />
      <section className="product-controls" aria-label="Filter vaults">
        {showVaults && <>
          <input className="filter-control vault-search" type="search" aria-label="Find by vault name, asset, or address" value={query.search}
            placeholder="Vault, asset or address" onChange={event => updateQuery({ q: event.target.value || null, limit: null })} />
          <button className="button-reset mobile-control filter-control" aria-expanded={showFilters} aria-controls="vault-filters" onClick={() => setShowFilters(!showFilters)}>Filters{advanced ? " •" : ""} ⌄</button>
        </>}
        <div id="vault-filters" className={showVaults && !showFilters ? "closed" : ""}>
          <MarketFilter market={market} universe={universe} minTvl={minTvl} onChange={market => updateQuery({ market })} />
          {showVaults && <select aria-label="Chain" className="filter-control" value={chain ?? ""} onChange={event => updateQuery({ chain: event.target.value || null })}>
            <option value="">All chains</option>
            {(data?.facets?.chains ?? []).map(row => <option key={row.chain_id} value={row.chain_id}>{chainLabel(row.chain_id)}</option>)}
          </select>}
          <select aria-label="Vault set" className="filter-control" value={universe} onChange={event => updateQuery({ universe: event.target.value, min_tvl: null, min_points: null })}>
            {UNIVERSE_VALUES.map(value => <option key={value} value={value}>{universeLabel(value)}</option>)}
          </select>
          {showVaults && <select className="filter-control mobile-control" aria-label="Sort vaults" value={query.sort} onChange={event => updateQuery({ sort: event.target.value })}>
            {SORT_COLUMNS.flatMap(({ key, label }) => ["desc", "asc"].map(dir => <option key={key + dir} value={key + ":" + dir}>{label} {dir === "desc" ? "↓" : "↑"}</option>))}
          </select>}
        </div>
      </section>
      {activeQuery.error && !activeQuery.data ? <DataLoadError onRetry={() => activeQuery.refetch()} /> : showVaults ? (
        <section>
          <div className="product-tools">
            <h2 aria-label="Vault comparison">{isLoading ? "Loading…" : vaultCountLabel(matchingRows.length)}</h2>
            {search && <span>Text search only filters rows.</span>}
            {!search && <span className="mobile-control">{universe === "core" ? "Established" : "All tracked"} · {SORT_COLUMNS.find(c => c.key === sort)?.label} {direction === "desc" ? "↓" : "↑"}</span>}
            {universe === "raw" && <span>{formatPct(coverage, 0)} history coverage</span>}
            <Guide label="Yield guide">Estimated APY projects yield. Realized APY annualizes past earnings. The change compares 7-day and 30-day realized APY in percentage points. Choose All tracked vaults to include smaller vaults.</Guide>
          </div>
          {!isLoading && !matchingRows.length ? <EmptyState title="No vaults match this view" description="Try a different market, chain, or vault set." icon="filter" actionLabel="Reset filters" onAction={() => updateQuery({ market: "all", chain: null, universe: "raw", q: null })} /> : (
            <table className="product-table finder" aria-label="Vault comparison">
              <thead><tr>
                <th>Vault</th><th className="desktop-control">Chain</th>
                {SORT_COLUMNS.map(column => {
                  const active = column.key === sortKey;
                  const ascending = sortDirection === "asc";
                  return <th key={column.key} className={`numeric ${["tvl", "momentum"].includes(column.key) ? "desktop-control" : ""}`} aria-sort={active ? (ascending ? "ascending" : "descending") : "none"}>
                    <button ref={node => { sortButtons.current[column.key] = node; }} className="th-button" aria-label={column.ariaLabel} onClick={() => toggleColumnSort(column.key)}>
                      {"mobileLabel" in column ? <><span className="desktop-control">{column.label}</span><span className="mobile-control">{column.mobileLabel}</span></> : column.label}
                      {active && (ascending ? " ↑" : " ↓")}
                    </button>
                  </th>;
                })}
                <th><span className="desktop-control">Research</span></th>
              </tr></thead>
              <tbody>{isLoading ? <TableSkeleton rows={7} columns={7} /> : visibleRows.map(row => {
                const id = row.chain_id + ":" + row.vault_address;
                const open = expanded === id;
                const chainName = chainLabel(row.chain_id);
                const change = <span className={row.momentum_7d_30d ? row.momentum_7d_30d > 0 ? "text-positive" : "text-negative" : ""}>{formatPercentagePoints(row.momentum_7d_30d)}</span>;
                const actions = <>
                  <Link className="vault-report-link" href={`/reports?view=vaults&vault_address=${row.vault_address}&chain_id=${row.chain_id}`}>Reports</Link>
                  <RiskAssessmentLink chainId={row.chain_id} address={row.vault_address} label={row.symbol ?? row.vault_address} />
                </>;
                return <Fragment key={id}>
                  <tr>
                    <td><VaultLink chainId={row.chain_id} vaultAddress={row.vault_address} symbol={row.symbol} returnTo={`${pathname}?${searchParams.toString()}`} />
                      <small>{row.token_symbol || "Unknown"} · <span className="desktop-control">{marketLabel(row.market)}</span><span className="mobile-control">{chainName}</span></small></td>
                    <td className="desktop-control"><Link href={`/markets?view=vaults&market=${market}&universe=${universe}&chain=${row.chain_id}`}>{chainName}</Link></td>
                    <td className="numeric desktop-control">{formatUsd(row.tvl_usd)}</td>
                    <td className="numeric">{formatPct(row.est_apy)}</td>
                    <td className="numeric emphasis">{formatPct(row.realized_apy_30d)}</td>
                    <td className="numeric desktop-control">{change}</td>
                    <td><div className="desktop-control">{actions}</div>
                      <button className="button-reset mobile-control expand-toggle" aria-label={`Details for ${row.symbol || row.vault_address}`} aria-expanded={open} onClick={() => setExpanded(open ? "" : id)} />
                    </td>
                  </tr>
                  {open && <tr className="finder-more"><td colSpan={4} className="expanded-cell">
                    <div className="plot-caption">{marketLabel(row.market)} · {formatUsd(row.tvl_usd)} TVL <span>7d vs 30d {change}</span></div>
                    <div className="plot-caption">{actions}</div>
                  </td></tr>}
                </Fragment>;
              })}</tbody>
            </table>
          )}
          {matchingRows.length > visibleRows.length ? <button className="button button-ghost" onClick={() => updateQuery({ limit: query.limit + 30 })}>Show more vaults ({matchingRows.length - visibleRows.length} remaining)</button> : null}
        </section>
      ) : (
        <OverviewTab
          isLoading={composition.isLoading}
          market={query.market}
          chainRows={composition.data?.chains ?? []}
          marketRows={composition.data?.categories ?? []}
          tokenRows={composition.data?.tokens ?? []}
        />
      )}
    </div>
  );
}
