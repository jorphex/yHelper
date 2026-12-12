"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useState } from "react";
import { VaultLink } from "../components/vault-link";
import { chainLabel, compactChainLabel, formatPct, formatPercentagePoints, formatRelativeAge, formatUsdCompact } from "../lib/format";
import { sortIndicator, sortRows, toggleSort, type SortState } from "../lib/sort";
import type { MarketKind, UniverseKind } from "../lib/universe";
import type { ChangeRow, WindowKey } from "../hooks/use-changes-data";

type MoverSortKey = "vault" | "chain" | "tvl" | "current" | "previous" | "delta";

const compactAge = (seconds: number | null) => formatRelativeAge(seconds, "old");

export function MoverTable({ title, rows, universe, market, window, compact, sharedAge, direction }: { title: string; rows: ChangeRow[]; universe: UniverseKind; market: MarketKind; window: WindowKey; compact: boolean; sharedAge: boolean; direction: "strengthening" | "weakening" }) {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const [sort, setSort] = useState<SortState<MoverSortKey>>({ key: "delta", direction: direction === "weakening" ? "asc" : "desc" });
  const [expanded, setExpanded] = useState(false);
  const sortedRows = sortRows(rows, sort, {
    vault: (row) => row.symbol ?? row.vault_address,
    chain: (row) => chainLabel(row.chain_id),
    tvl: (row) => row.tvl_usd ?? Number.NEGATIVE_INFINITY,
    current: (row) => row.realized_apy_window ?? Number.NEGATIVE_INFINITY,
    previous: (row) => row.realized_apy_prev_window ?? Number.NEGATIVE_INFINITY,
    delta: (row) => row.delta_apy ?? Number.NEGATIVE_INFINITY,
  });
  const visibleRows = expanded ? sortedRows : sortedRows.slice(0, 5);
  return (
    <>
      <div className="product-tools">
        <h2>{title}</h2>
        {rows.length > 1 && <button className="mobile-control button-reset" onClick={() => setSort(toggleSort(sort, "tvl"))}>
          Sort by TVL {sortIndicator(sort, "tvl")}
        </button>}
      </div>
      <table className="product-table movers"><thead><tr>
        <th aria-sort={sort.key === "vault" ? (sort.direction === "asc" ? "ascending" : "descending") : "none"}><button className="th-button" onClick={() => setSort(toggleSort(sort, "vault"))}>Vault {sortIndicator(sort, "vault")}</button></th>
        <th className="desktop-control" aria-sort={sort.key === "chain" ? (sort.direction === "asc" ? "ascending" : "descending") : "none"}><button className="th-button" onClick={() => setSort(toggleSort(sort, "chain"))}>Chain {sortIndicator(sort, "chain")}</button></th>
        <th className="numeric desktop-control" aria-sort={sort.key === "tvl" ? (sort.direction === "asc" ? "ascending" : "descending") : "none"}><button className="th-button" onClick={() => setSort(toggleSort(sort, "tvl"))}>TVL {sortIndicator(sort, "tvl")}</button></th>
        <th className="numeric" data-mobile-label="Current" aria-sort={sort.key === "current" ? (sort.direction === "asc" ? "ascending" : "descending") : "none"}><button className="th-button" onClick={() => setSort(toggleSort(sort, "current"))}><span className="desktop-control">Current </span>{window} APY {sortIndicator(sort, "current")}</button></th>
        <th className="numeric desktop-control" aria-sort={sort.key === "previous" ? (sort.direction === "asc" ? "ascending" : "descending") : "none"}><button className="th-button" onClick={() => setSort(toggleSort(sort, "previous"))}>Prior {window} APY {sortIndicator(sort, "previous")}</button></th>
        <th className="numeric" data-mobile-label="Change" aria-sort={sort.key === "delta" ? (sort.direction === "asc" ? "ascending" : "descending") : "none"}><button className="th-button" onClick={() => setSort(toggleSort(sort, "delta"))}>Change {sortIndicator(sort, "delta")}</button></th>
      </tr></thead><tbody>
        {sortedRows.length === 0 ? <tr><td colSpan={6} className="muted">No {title.toLowerCase()} in this window.</td></tr> : visibleRows.map((row) => {
          const metricAge = compactAge(row.age_seconds);
          return <tr key={`${title}:${row.chain_id}:${row.vault_address}`}><td><VaultLink chainId={row.chain_id} vaultAddress={row.vault_address} symbol={row.symbol} returnTo={`${pathname}?${searchParams.toString()}`} />{!sharedAge && metricAge ? <div className="market-row-meta">PPS {metricAge}</div> : null}<div className="mobile-control market-row-meta">{compactChainLabel(row.chain_id, compact)} · {formatUsdCompact(row.tvl_usd)}</div></td><td className="desktop-control"><Link className="market-link-secondary" href={`/markets?view=vaults&chain=${row.chain_id}&universe=${universe}&market=${market}`}>{compactChainLabel(row.chain_id, compact)}</Link></td><td className="numeric desktop-control">{formatUsdCompact(row.tvl_usd)}</td><td className="numeric">{formatPct(row.realized_apy_window)}</td><td className="numeric desktop-control">{formatPct(row.realized_apy_prev_window)}</td><td className="numeric"><span className={(row.delta_apy ?? 0) > 0 ? "text-positive" : "text-negative"}>{formatPercentagePoints(row.delta_apy)}</span></td></tr>;
        })}
      </tbody></table>
      {sortedRows.length > 5 ? <button className="button button-ghost section-sm" onClick={() => setExpanded((value) => !value)}>{expanded ? "Show fewer" : `Show all ${sortedRows.length}`}</button> : null}
    </>
  );
}
