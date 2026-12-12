"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { DataLoadError } from "../components/error-state";
import { EmptyState } from "../components/empty-state";
import { ProductHeader, Stat } from "../components/product";
import { LockerRewards } from "../components/ylocker-rewards";
import { discoverOptions } from "../hooks/use-discover-data";
import { useReportData } from "../hooks/use-report-data";
import { chainLabel, shortHex } from "../lib/format";
import { queryInt, queryString, replaceQuery } from "../lib/url";
import { Amount, Ledger } from "./ledger";

function VaultReports() {
  const params = useSearchParams();
  const chainId = queryInt(params, "chain_id", null, { min: 1 });
  const vault = queryString(params, "vault_address");
  const meaningful = params.get("all") !== "1";
  const history = params.get("days") === "90";
  const limit = queryInt(params, "limit", 200, { min: 1, max: 200 });
  const byVault = params.get("by") !== "report";
  const update = (changes: Record<string, string | number | null>) => replaceQuery("/reports", params, changes);
  const { data, isLoading, error, refetch } = useReportData({
    days: 90, chainId, vaultAddress: vault || null, limit, meaningfulOnly: meaningful,
  });
  const catalog = useQuery({ ...discoverOptions({ universe: "core", market: "all", minTvl: 0, minPoints: 0, sort: "tvl", dir: "desc", chain: chainId }), enabled: !vault });
  const options = catalog.data?.rows ?? [];
  const draft = params.get("q") ?? "";
  const search = draft.trim().toLowerCase();
  const recent = data?.recent ?? [];
  // The API counts the same filter in the last 24 hours and orders recent rows newest first.
  const count = data?.trailing_24h?.report_count;
  const cutoff = Date.now() - 86_400_000;
  const windowRows = history ? recent : count == null
    ? recent.filter(row => row.block_time && Date.parse(row.block_time) >= cutoff)
    : recent.slice(0, count);
  const rows = !search || vault ? windowRows : windowRows.filter(row =>
    [row.vault_symbol, row.token_symbol, row.vault_address, row.strategy_address].some(value => value?.toLowerCase().includes(search)));
  const truncated = history || count == null ? windowRows.length === limit : count > recent.length;
  const href = (address: string, chain: number | null) => {
    const next = new URLSearchParams(params);
    if (address) {
      next.set("vault_address", address);
      if (chain) next.set("chain_id", String(chain));
      if (!chainId) next.set("from", "all");
    } else {
      next.delete("vault_address");
      if (params.get("from") === "all") next.delete("chain_id");
      next.delete("from");
    }
    return "/reports?" + next;
  };
  const first = rows[0];
  const oneAsset = vault && chainId && first && rows.every(row => row.chain_id === first.chain_id && row.vault_address === first.vault_address && row.token_symbol === first.token_symbol && row.token_decimals === first.token_decimals);
  const title = vault ? recent[0]?.vault_symbol || shortHex(vault) : "Vault reports";
  return <>
    {vault && <Link className="report-back" href={href("", null)}>← Vault reports</Link>}
    <ProductHeader title={title}>
      {oneAsset ? <>
        <Stat label="Result before fees"><Amount rows={rows} /></Stat>
        <Stat label="Fees"><Amount rows={rows} fee /> <small>{first.token_symbol}</small></Stat>
      </> : data && <>
        <Stat label={history || truncated ? "Reports shown" : "Reports · 24h"}>{rows.length}</Stat>
        <Stat label="Vaults">{new Set(rows.map(row => row.chain_id + row.vault_address)).size}</Stat>
        <Stat label="Strategies">{new Set(rows.map(row => row.chain_id + row.strategy_address)).size}</Stat>
      </>}
    </ProductHeader>
    <ReportsNav />
    <section className="product-controls report-filters" aria-label="Report filters">
      {!vault && <form className="report-search" onSubmit={event => {
        event.preventDefault();
        const matches = options.filter(row => row.symbol?.toLowerCase() === search || row.vault_address.toLowerCase() === search);
        if (matches.length === 1) update({ vault_address: matches[0].vault_address, chain_id: matches[0].chain_id, from: chainId ? null : "all" });
        else if (/^0x[a-f0-9]{40}$/.test(search)) update({ vault_address: search });
      }}>
        <input type="search" aria-label="Find a vault by name or address" className="filter-control" value={draft} list="report-vault-options" placeholder="Vault, asset or address"
          onChange={event => { update({ q: event.target.value }); }} />
        <button type="submit" className="button-reset">Find</button>
        <datalist id="report-vault-options">{options.map(row => <option key={row.chain_id + row.vault_address} value={row.vault_address} label={`${row.symbol || "Vault"} · ${chainLabel(row.chain_id)}`} />)}</datalist>
      </form>}
      {oneAsset && <strong>{rows.length} {rows.length === 1 ? "report" : "reports"}</strong>}
      {vault && chainId ? <span>{chainLabel(chainId)}</span> : <select className="filter-control" aria-label="Chain" value={chainId ?? ""} onChange={event => update({ chain_id: event.target.value || null })}>
        <option value="">All chains</option>
        {data?.available_chains?.map(row => <option key={row.chain_id} value={row.chain_id}>{row.chain_label || chainLabel(row.chain_id)}</option>)}
      </select>}
      <select className="filter-control" aria-label="Report scope" value={meaningful ? "results" : "all"} onChange={event => update({ all: event.target.value === "all" ? 1 : null })}>
        <option value="results">Reported results</option><option value="all">All updates</option>
      </select>
      <select className="filter-control" aria-label="History" value={history ? "90" : "1"} onChange={event => update({ days: event.target.value === "90" ? 90 : null })}>
        <option value="1">24 hours</option><option value="90">90 days</option>
      </select>
      <div className="switches" role="group" aria-label="Group reports">
        <button aria-pressed={byVault} onClick={() => update({ by: null })}>{vault && chainId ? "By minute" : "By vault"}</button>
        <button aria-pressed={!byVault} onClick={() => update({ by: "report" })}>By report</button>
      </div>
    </section>
    {truncated && <p className="plot-note">Only the latest {recent.length} reports are included. Totals may be partial.
      {limit < 200 && <button className="button-reset" onClick={() => update({ limit: null })}> Show up to 200</button>}</p>}
    {error && !data ? <DataLoadError onRetry={() => refetch()} /> : isLoading ? <p role="status">Loading reports…</p> : !rows.length ?
      <EmptyState title="No matching reports" description="Try a wider time range or include all accounting updates." /> :
      <Ledger rows={rows} byVault={byVault} detail={Boolean(vault && chainId)} href={row => href(row.vault_address, row.chain_id)} />}
    <p className="plot-note">Results are gains minus losses in each vault’s asset. Fees use the same unit.</p>
  </>;
}

function ReportsNav() {
  const lockers = useSearchParams().get("view") === "lockers";
  return <nav className="product-tabs" aria-label="Reports">
    <Link href="/reports?view=vaults" aria-current={!lockers ? "page" : undefined}>Vault reports</Link>
    <Link href="/reports?view=lockers" aria-current={lockers ? "page" : undefined}>Locker rewards</Link>
  </nav>;
}

export default function ReportsPage() {
  return useSearchParams().get("view") === "lockers" ? <LockerRewards><ReportsNav /></LockerRewards> : <VaultReports />;
}
