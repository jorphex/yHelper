"use client";

import Link from "next/link";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { ShareBar } from "./components/product";
import { StakingSourceNote } from "./components/source-notes";
import { ParticipationChart } from "./components/visuals/participation";
import { useHomeData } from "./hooks/use-home-data";
import { formatPct, formatUsd, formatUtcMonthDay as date, shortTime, formatUsdCompact } from "./lib/format";
import { stakingAprBounds } from "./lib/staking-apr";

const rewardAmount = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const today = new Intl.DateTimeFormat("en-US", { dateStyle: "full", timeZone: "UTC" });

export default function HomePage() {
  const router = useRouter();
  const { data, isLoading } = useHomeData();
  const staking = data?.styfi;
  const stakingAge = staking?.freshness?.latest_snapshot_age_seconds;
  const state = staking?.current_reward_state;
  const stakingFresh = stakingAge != null && stakingAge < 3600 && state?.source_state !== "delayed";
  const apr = stakingFresh ? stakingAprBounds(state) : null;
  const flex = data?.flex;
  const active = flex?.rows.filter(row => row.status === "active") ?? [];
  const deposits = flex?.freshness.data_state === "ready" && active.length && active.every(row => row.metrics?.deposits_usd != null)
    ? active.map(row => ({ label: row.label, value: row.metrics!.deposits_usd })).sort((a, b) => b.value - a.value) : [];
  const total = deposits.reduce((sum, row) => sum + row.value, 0);
  const shares = deposits.length > 3 ? [...deposits.slice(0, 2), { label: "Other markets", value: deposits.slice(2).reduce((sum, row) => sum + row.value, 0) }] : deposits;
  const rewards = data?.rewards;
  const weeks = (rewards?.reporting_weeks ?? [])
    .filter(week => week.status === "finalized" && week.history_complete === true)
    .sort((a, b) => a.week_end.localeCompare(b.week_end));
  const latest = weeks.at(-1);
  const max = Math.max(1, ...weeks.map(week => week.total_crvusd_at_deposit));
  const [inspected, setInspected] = useState<number>();
  const week = weeks.find(row => row.calendar_week === inspected) ?? latest;
  return (
    <div className="home-page">
      <header className="home-header">
        <div><time suppressHydrationWarning>{today.format(new Date())}</time><h1 className="page-title">Yearn overview</h1></div>
      </header>
      <section className="home-research" aria-label="Vault research">
        <div className="plot-caption"><h2>Vault research</h2><Link href="/reports?view=vaults">Vault reports</Link></div>
        <form onSubmit={event => {
          event.preventDefault();
          const query = String(new FormData(event.currentTarget).get("q")).trim();
          router.push(query ? `/markets?universe=raw&q=${encodeURIComponent(query)}` : "/markets");
        }}>
          <input name="q" type="search" placeholder="Vault, asset or address" aria-label="Vault, asset or address" />
          <button type="submit">Find a vault</button>
        </form>
      </section>
      <section className="product-grid product-surface" aria-label="Explore Yearn products">
        <article className="product-entry">
          <h2><Link href="/styfi" aria-label="stYFI · View staking rewards">stYFI</Link></h2>
          <div className="product-snapshot">
            <div className="product-metric">{isLoading ? "Loading…" : apr ? <>{formatPct(apr.base)} <small>base APR</small></> : "Unavailable"}</div>
            <p>{apr ? `Up to ${formatPct(apr.max)} with Vote Boost` : !isLoading && !stakingFresh ? staking ? "Staking snapshot is delayed" : "Staking snapshot is unavailable" : "Staking rewards"}</p>
            {staking && <small>Epoch {state?.epoch ?? staking.summary?.reward_epoch ?? "n/a"} · {shortTime(staking.freshness?.latest_snapshot_at)}</small>}
            <StakingSourceNote state={state} />
          </div>
          {staking?.series?.snapshots && <ParticipationChart compact snapshots={staking.series.snapshots} />}
        </article>
        <article className="product-entry">
          <h2><Link href="/flex" aria-label="Flex · Explore lending markets">Flex</Link></h2>
          <div className="product-snapshot">
            <div className="product-metric" title={deposits.length ? formatUsd(total) + " deposited in active markets" : undefined}>{isLoading ? "Loading…" : deposits.length ? formatUsdCompact(total) : "Unavailable"}</div>
            <p>{deposits.length ? `${active.length} lending market${active.length === 1 ? "" : "s"}` : isLoading ? "Active lending markets" : flex?.freshness.data_state === "delayed" ? "Market snapshot is delayed" : "Market snapshot is unavailable"}</p>
            {flex?.freshness.indexed_through && <small>Updated {shortTime(flex.freshness.indexed_through)}</small>}
          </div>
          {total > 0 && <div className="mini">Share of deposits
            {shares.map(row => <div className="deposit-share" key={row.label}><span>{row.label}</span><ShareBar share={row.value / total} /><span>{formatPct(row.value / total, 0)}</span></div>)}
          </div>}
        </article>
        <article className="product-entry">
          <h2><Link href="/reports?view=lockers" aria-label="Locker rewards · View deposits">Locker rewards</Link></h2>
          <div className="product-snapshot">
            <div className="product-metric">{isLoading ? "Loading…" : latest ? <>{rewardAmount.format(latest.total_crvusd_at_deposit)} <small>crvUSD</small></> : "Unavailable"}</div>
            <p>{latest ? "yCRV + yYB at deposit value" : isLoading ? "Completed weekly deposits" : "Weekly snapshot is unavailable"}</p>
            {latest && <small>{date(latest.week_start)} – {date(latest.week_end)} · Full week (UTC){rewards?.freshness.status !== "fresh" && " · updates delayed"}</small>}
          </div>
          {latest && week && weeks.length >= 3 && <figure className="mini">
            <figcaption className="plot-caption">Weekly deposits<span>{weeks.length} weeks</span></figcaption>
            <ul className="product-reward-bars" role="list" aria-label="Completed weekly deposits in crvUSD, oldest first" onMouseLeave={() => setInspected(undefined)}>
              {weeks.map(row => <li key={row.calendar_week} style={{ height: `${row.total_crvusd_at_deposit / max * 100}%` }} className={week === row ? "selected" : ""}>
                <button onMouseEnter={() => setInspected(row.calendar_week)} onFocus={() => setInspected(row.calendar_week)} onClick={() => setInspected(row.calendar_week)} onBlur={() => setInspected(undefined)}>
                  <span className="sr-only">{date(row.week_start)}–{date(row.week_end)} UTC · {rewardAmount.format(row.total_crvusd_at_deposit)} crvUSD</span>
                </button>
              </li>)}
            </ul>
            <div className="plot-caption plot-dates">{inspected == null ? <>{date(weeks[0].week_start)}<span>{date(latest.week_end)}</span></> : `${date(week.week_start)} – ${date(week.week_end)} · ${rewardAmount.format(week.total_crvusd_at_deposit)} crvUSD`}</div>
          </figure>}
        </article>
      </section>
    </div>
  );
}
