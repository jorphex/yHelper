"use client";

import { TableSkeleton } from "../components/skeleton";
import { ShareBar } from "../components/product";
import { formatPct, formatUsd, vaultCountLabel } from "../lib/format";
import { marketLabel, type MarketKind } from "../lib/universe";
import { TvlTreemap } from "./components";
import type { BreakdownRow } from "../hooks/use-composition-data";

export function OverviewTab({
  isLoading,
  market,
  chainRows,
  marketRows,
  tokenRows,
}: {
  isLoading: boolean;
  market: MarketKind;
  chainRows: BreakdownRow[];
  marketRows: BreakdownRow[];
  tokenRows: BreakdownRow[];
}) {
  return (
    <>
      <section className="section section-lg">
        <div className="product-tools"><h2>Underlying assets</h2></div>
        <table className="product-table asset-table" aria-label="Underlying assets">
          <thead><tr><th>Asset</th><th className="numeric desktop-control">Vaults</th><th className="numeric">TVL</th><th className="numeric">Share</th></tr></thead>
          <tbody>{isLoading ? <TableSkeleton rows={7} columns={4} /> : tokenRows.map(row => (
            <tr key={row.token_symbol}>
              <td><strong>{row.token_symbol || "Unknown"}</strong><small className="mobile-control">{vaultCountLabel(row.vaults)}</small></td>
              <td className="numeric desktop-control">{row.vaults}</td>
              <td className="numeric">{formatUsd(row.tvl_usd)}</td>
              <td className="numeric"><div className="asset-share"><ShareBar share={row.share_tvl} />{formatPct(row.share_tvl)}</div></td>
            </tr>
          ))}</tbody>
        </table>
      </section>
      <section className="section section-lg market-composition-map">
        <TvlTreemap title={market === "all" ? "Composition map" : `${marketLabel(market)} composition map`} chains={chainRows} categories={market === "all" ? marketRows.map((row) => ({ ...row, category: row.category ? marketLabel(row.category as MarketKind) : "Other" })) : []} />
      </section>
    </>
  );
}
