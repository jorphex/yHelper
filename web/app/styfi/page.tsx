"use client";

import { useState } from "react";
import { ActivityTime, Guide, ProductHeader, ShareBar, Stat } from "../components/product";
import { StakingSourceNote } from "../components/source-notes";
import { TrendStrips } from "../components/visuals/panels";
import { ParticipationChart } from "../components/visuals/participation";
import { DataLoadError } from "../components/error-state";
import { useStYfiData } from "../hooks/use-styfi-data";
import { explorerAddressUrl, explorerTxUrl, formatPct, formatUtcMonthDay, shortHex, shortTime } from "../lib/format";
import { stakingAprBounds } from "../lib/staking-apr";
import { EpochRewards } from "./epochs";

const amount = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const historyDays = 122;
const yfi = (value?: number | null) => value == null ? "n/a" : amount.format(value);

function addThousandsSeparators(rawDigits: string): string {
  const digits = rawDigits.replace(/^0+(?=\d)/, "") || "0";
  return digits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

function formatRawAmount(raw: string | null | undefined, decimals: number | null | undefined, symbol: string | null | undefined): string {
  if (!raw) return "n/a";
  const digitsOnly = raw.replace(/\D/g, "");
  if (!digitsOnly) return "n/a";
  const resolvedDecimals = Math.max(0, decimals ?? 0);
  const padded = digitsOnly.padStart(resolvedDecimals + 1, "0");
  const wholeDigits = resolvedDecimals > 0 ? padded.slice(0, -resolvedDecimals) : padded;
  const fractionalDigits = resolvedDecimals > 0 ? padded.slice(-resolvedDecimals) : "";
  const whole = addThousandsSeparators(wholeDigits);
  const trimmedFraction = fractionalDigits.replace(/0+$/, "");
  let value = whole;
  if (trimmedFraction) {
    const visibleFraction = trimmedFraction.slice(0, 6);
    const hasMore = trimmedFraction.length > 6;
    value = `${whole}.${visibleFraction}${hasMore ? "…" : ""}`;
  }
  return symbol ? `${value} ${symbol}` : value;
}

export default function StYfiPage() {
  const [view, setView] = useState("Participation");
  const [days, setDays] = useState(30);
  const { data, isLoading, error, refetch } = useStYfiData({ days: historyDays, epochLimit: 12 });
  if (error && !data) return <DataLoadError onRetry={() => refetch()} />;

  const state = data?.current_reward_state;
  const apr = stakingAprBounds(state);
  const summary = data?.summary;
  const epoch = state?.epoch ?? summary?.reward_epoch;
  const start = data?.series?.epochs?.find(row => row.epoch === epoch)?.epoch_start;
  const updated = data?.freshness?.latest_snapshot_at;
  const snapshots = data?.series?.snapshots ?? [];
  const end = Date.parse(snapshots.at(-1)?.observed_at ?? "");
  const hasOlderHistory = Date.parse(snapshots[0]?.observed_at ?? "") < end - 30 * 86400000;
  const visible = snapshots.filter(row => Date.parse(row.observed_at ?? "") >= end - days * 86400000);
  const activity = data?.recent_activity ?? [];
  const sources = [
    ["stYFI", "styfi_staked"],
    ["Migrated veYFI", "migrated_yfi"],
    ["Liquid lockers", "liquid_lockers_staked"],
  ] as const;

  return <div className="product-view">
    <ProductHeader title="stYFI">
      {apr ? <>
        <Stat label="stYFI base APR">{formatPct(apr.base)}</Stat>
        <Stat label="Max with Vote Boost">{formatPct(apr.max)}</Stat>
        <Stat label="stYFIx APR">{formatPct(state?.styfix_current_apr)}</Stat>
      </> : <Stat label="stYFI APR">{isLoading ? "Loading…" : "Unavailable"}</Stat>}
    </ProductHeader>
    <nav className="product-tabs" aria-label="Staking views">
      {["Participation", "Epoch rewards", "Activity"].map(label => <button key={label} aria-pressed={view === label} onClick={() => setView(label)}>{label}</button>)}
      <a className="product-action" href="https://styfi.yearn.fi" target="_blank" rel="noopener noreferrer">Open stYFI ↗</a>
    </nav>
    <StakingSourceNote state={state} />
    <div className="product-tools">
      <span>Epoch {epoch ?? "n/a"}{start && ` · Started ${formatUtcMonthDay(start)}`}</span>
      {updated && <span>Updated {formatUtcMonthDay(updated)}, {shortTime(updated)}</span>}
      {(data?.freshness?.latest_snapshot_age_seconds ?? 0) > 3600 && <span>Participation updates delayed</span>}
      <Guide label="APR guide">APR uses settled rewards{state?.apr_reward_epoch != null && ` from epoch ${state.apr_reward_epoch}`}. Voting participation determines Vote Boost. The stYFIx rate includes its boost.</Guide>
    </div>
    {view === "Participation" && <section className="product-surface split-panel staking-panel">
      <div>
        <div className="product-tools">
          <h2>Tracked participation</h2>
          <div className="switches" role="group" aria-label="Participation range">
            {(hasOlderHistory ? [7, 30, historyDays] : [7, 30]).map(n => <button key={n} aria-pressed={days === n} onClick={() => setDays(n)}>{n}d</button>)}
          </div>
        </div>
        <div className="plot-value">{yfi(summary?.combined_staked)} <small>YFI · {formatPct(summary?.staked_share_supply)} of supply</small></div>
        {isLoading ? "Loading…" : <ParticipationChart key={days} snapshots={visible} />}
      </div>
      <div>
        <h2>Participation by source</h2>
        <p>{yfi(summary?.yfi_total_supply)} YFI total supply</p>
        <div className="staking-shares">{sources.map(([label, key]) => {
          const value = summary?.[key];
          return <div key={key}>
            <div className="plot-caption">{label}<span className="data-value">{yfi(value)} YFI</span></div>
            <ShareBar share={summary?.combined_staked && value != null ? value / summary.combined_staked : null} />
            {label === "stYFI" && summary?.styfix_staked != null && <small>Includes {yfi(summary.styfix_staked)} YFI in stYFIx</small>}
          </div>;
        })}</div>
        {summary?.net_flow_7d != null && <p>7d net flow · {summary.net_flow_7d > 0 ? "+" : ""}{yfi(summary.net_flow_7d)} YFI</p>}
        <Guide label="Source history">
          <TrendStrips title="Participation by source" items={[...sources, ["stYFIx", "styfix_staked"] as const].map(([label, key]) => ({
            id: key, label, points: visible.map(row => row[key]), note: label === "stYFIx" ? "Included in stYFI" : "",
          }))} valueFormatter={value => yfi(value) + " YFI"} deltaFormatter={value => (value > 0 ? "+" : "") + yfi(value) + " YFI"} />
        </Guide>
      </div>
    </section>}
    {view === "Epoch rewards" && (data ? <EpochRewards data={data} /> : "Loading…")}
    {view !== "Epoch rewards" && <section>
      <div className="product-tools">
        <h2>{view === "Participation" ? "Recent activity" : "Staking activity"}</h2>
        {view === "Participation" && activity.length > 3 && <button className="button-reset text-action" onClick={() => setView("Activity")}>View all activity</button>}
      </div>
      <table className="product-table staking-activity" aria-label="Staking activity">
        <thead><tr><th>UTC</th><th>Product</th><th>Action</th><th className="numeric">Amount</th><th>Account</th><th>Transaction</th></tr></thead>
        <tbody>{activity.slice(0, view === "Participation" ? 3 : undefined).map((row, i) => {
          const account = row.user_account && explorerAddressUrl(row.chain_id ?? 1, row.user_account);
          const tx = row.tx_hash && explorerTxUrl(row.chain_id ?? 1, row.tx_hash);
          return <tr key={row.tx_hash + ":" + i}>
            <td><ActivityTime value={row.block_time} previous={activity[i - 1]?.block_time} /></td>
            <td><strong>{row.product_label || "Unknown"}</strong></td>
            <td>{row.action_label || "Activity"}</td>
            <td className="numeric">{formatRawAmount(row.amount_raw, row.amount_decimals, row.amount_symbol)}</td>
            <td><small className="mobile-control">Account</small>{account ? <a aria-label={`Account ${row.user_account}`} href={account} target="_blank" rel="noreferrer">{shortHex(row.user_account)}</a> : shortHex(row.user_account)}</td>
            <td><small className="mobile-control">Transaction</small>{tx ? <a aria-label={`Transaction ${row.tx_hash}`} href={tx} target="_blank" rel="noreferrer">{shortHex(row.tx_hash)}</a> : shortHex(row.tx_hash)}</td>
          </tr>;
        })}</tbody>
      </table>
      {!activity.length && <p>{isLoading ? "Loading…" : "Recent activity is not available yet."}</p>}
    </section>}
  </div>;
}
