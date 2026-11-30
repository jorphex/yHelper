"use client";

import Link from "next/link";
import { StakingSourceNote } from "./components/source-notes";
import { useHomeData } from "./hooks/use-home-data";
import { formatUsd, formatUtcDateTime } from "./lib/format";
import { stakingAprRange } from "./lib/staking-apr";

const rewardAmount = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });

export default function HomePage() {
  const { data, isLoading } = useHomeData();
  const staking = data?.styfi;
  const stakingAge = staking?.freshness?.latest_snapshot_age_seconds;
  const stakingFresh = stakingAge != null && stakingAge < 3600 && staking?.current_reward_state?.source_state !== "delayed";
  const flex = data?.flex;
  const activeMarkets = flex?.rows.filter((row) => row.status === "active") ?? [];
  const activeDeposits = activeMarkets.every((row) => row.metrics?.deposits_usd != null)
    ? activeMarkets.reduce((sum, row) => sum + (row.metrics?.deposits_usd ?? 0), 0) : null;
  const rewards = data?.rewards;
  const completedWeeks = (rewards?.reporting_weeks ?? [])
    .filter((week) => week.status === "finalized" && week.history_complete === true)
    .sort((a, b) => a.week_end.localeCompare(b.week_end));
  const latestWeek = completedWeeks.at(-1);
  const maxWeeklyReward = Math.max(1, ...completedWeeks.map(week => week.total_crvusd_at_deposit));
  const date = (value: string) => new Date(value).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

  return (
    <div className="home-page">
      <header className="page-header home-header">
        <div className="scope-label">Your guide to Yearn</div>
        <h1 className="page-title">Yearn,<br /><em className="page-title-accent">made clearer</em></h1>
        <nav className="home-shortcuts" aria-label="Product shortcuts"><Link href="/styfi">stYFI</Link><Link href="/flex">Flex</Link><Link href="/reports?view=lockers">Locker rewards</Link></nav>
      </header>

      <section className="product-grid" aria-label="Explore Yearn products">
        <article className="product-entry">
          <div className="scope-label">YFI staking</div>
          <h2><Link href="/styfi">stYFI <span aria-hidden="true">↗</span></Link></h2>
          <p>Staking rewards and participation.</p>
          <div className="product-snapshot" aria-live="polite">
            <span className="product-metric">{isLoading ? "Loading…" : stakingFresh ? stakingAprRange(staking?.current_reward_state) : "Check rewards"}</span>
            <span>{stakingFresh ? `stYFI APR range · Epoch ${staking?.current_reward_state?.epoch ?? staking?.summary?.reward_epoch ?? "unavailable"}` : isLoading ? "Staking rewards" : staking ? "Staking snapshot is delayed" : "Staking snapshot is unavailable"}</span>
            {stakingFresh && staking?.freshness?.latest_snapshot_at ? <time dateTime={staking.freshness.latest_snapshot_at}>Updated {formatUtcDateTime(staking.freshness.latest_snapshot_at)}</time> : null}
          </div>
          <StakingSourceNote state={staking?.current_reward_state} />
          <Link className="button button-primary" href="/styfi">View staking rewards</Link>
        </article>

        <article className="product-entry">
          <div className="scope-label">Lending & borrowing</div>
          <h2><Link href="/flex">Flex <span aria-hidden="true">↗</span></Link></h2>
          <p>Lending rates and borrowing capacity.</p>
          <div className="product-snapshot" aria-live="polite">
            <span className="product-metric">{isLoading ? "Loading…" : flex?.freshness.data_state === "ready" ? `${activeMarkets.length} ${activeMarkets.length === 1 ? "market" : "markets"}` : "Explore Flex"}</span>
            <span>{flex?.freshness.data_state === "ready" ? `${formatUsd(activeDeposits)} deposited in active markets` : isLoading ? "Active lending markets" : flex?.freshness.data_state === "delayed" ? "Market snapshot is delayed" : "Market snapshot is unavailable"}</span>
            {flex?.freshness.data_state === "ready" && flex.freshness.indexed_through ? <time dateTime={flex.freshness.indexed_through}>Updated {formatUtcDateTime(flex.freshness.indexed_through)}</time> : null}
          </div>
          <Link className="button button-primary" href="/flex">Explore lending markets</Link>
        </article>

        <article className="product-entry">
          <div className="scope-label">Rewards & activity</div>
          <h2><Link href="/reports?view=lockers">Rewards & reports <span aria-hidden="true">↗</span></Link></h2>
          <p>Locker rewards and vault reports.</p>
          <div className="product-snapshot" aria-live="polite">
            <span className="product-metric">{isLoading ? "Loading…" : latestWeek ? `${rewardAmount.format(latestWeek.total_crvusd_at_deposit)} crvUSD` : "Follow rewards"}</span>
            <span>{latestWeek ? `yCRV + yYB deposits · ${date(latestWeek.week_start)}–${date(latestWeek.week_end)} UTC` : isLoading ? "Completed weekly deposits" : "Weekly snapshot is unavailable"}</span>
            <span className="product-provenance">{latestWeek ? `Value at deposit · completed week${rewards?.freshness.status !== "fresh" ? " · updates delayed" : ""}` : "Browse reward history and vault accounting"}</span>
            {completedWeeks.length >= 3 ? (
              <figure className="product-reward-history" aria-live="off">
                <ul className="product-reward-bars" role="list" aria-label="Completed weekly deposits in crvUSD, oldest first">
                  {completedWeeks.map(week => {
                    const label = `${date(week.week_start)}–${date(week.week_end)} UTC · ${rewardAmount.format(week.total_crvusd_at_deposit)} crvUSD`;
                    return <li key={week.calendar_week} style={{ height: `${week.total_crvusd_at_deposit / maxWeeklyReward * 100}%` }}>
                      <span className="sr-only">{label}</span>
                    </li>;
                  })}
                </ul>
                <figcaption>{completedWeeks.length}-week deposit history</figcaption>
              </figure>
            ) : null}
          </div>
          <div className="product-actions"><Link className="button button-primary" href="/reports?view=lockers">View locker rewards</Link><Link className="text-link" href="/reports?view=vaults">Vault reports →</Link></div>
        </article>
      </section>

      <section className="home-research" aria-labelledby="research-title">
        <div><h2 id="research-title">Looking into a vault?</h2><p>Compare vault yields and recent changes.</p></div>
        <Link href="/markets" className="button button-secondary">Find a vault</Link>
      </section>
    </div>
  );
}
