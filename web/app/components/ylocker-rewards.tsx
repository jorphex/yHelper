"use client";

import { Fragment, useState, type ReactNode } from "react";
import { EmptyState } from "./empty-state";
import { DataLoadError } from "./error-state";
import { Guide, ProductHeader, Stat } from "./product";
import { PeriodBars } from "./visuals/period-bars";
import { explorerTxUrl, formatUtcDateTime, formatUtcMonthDay as date, shortHex } from "../lib/format";
import { useYlockerRewards, type YlockerReportingWeek, type YlockerRewardCycle } from "../hooks/use-ylocker-rewards";

const number = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const amount = (value: number | null) => value == null ? "n/a" : number.format(value);
const modes = { both: "Both", ycrv: "yCRV", yyb: "yYB" };
type Mode = keyof typeof modes;

function value(week: YlockerReportingWeek, mode: Mode) {
  if (mode === "both") return week.total_crvusd_at_deposit;
  return week.products.find(row => row.product === mode)?.value_crvusd_at_deposit ?? null;
}

function Deposits({ cycles, week, expected }: { cycles: YlockerRewardCycle[]; week?: YlockerReportingWeek; expected: number }) {
  const events = cycles.flatMap(cycle => cycle.events.map(event => ({ ...event, product: cycle.product_label })))
    .filter(event => !week || (Date.parse(event.block_time) >= Date.parse(week.week_start) && Date.parse(event.block_time) < Date.parse(week.week_end)))
    .sort((a, b) => Date.parse(b.block_time) - Date.parse(a.block_time));
  return <tr><td className="expanded-cell" colSpan={6}>
    {events.length !== expected && <p>Showing {events.length} of {expected} indexed deposits.</p>}
    {events.length === 0 && expected === 0 && <p>No deposits this period.</p>}
    {events.map(event => {
      const tx = explorerTxUrl(1, event.tx_hash);
      return <dl className="expanded-data deposit-event" key={event.tx_hash + ":" + event.log_index}>
        <div><dt>{event.product}</dt><dd>{formatUtcDateTime(event.block_time)}</dd></div>
        <div><dt>Value at deposit</dt><dd>{amount(event.value_crvusd_at_deposit)} crvUSD</dd></div>
        <div><dt>yvcrvUSD-2 shares</dt><dd>{amount(event.reward_shares)}</dd></div>
        <div><dt>Price per share</dt><dd>{event.pps_at_deposit}</dd></div>
        <div><dt>Transaction</dt><dd>{tx ? <a href={tx} target="_blank" rel="noreferrer" aria-label={`View transaction ${event.tx_hash}`}>{shortHex(event.tx_hash)}</a> : "Unavailable"}</dd></div>
      </dl>;
    })}
  </td></tr>;
}

const cutoff = (time: string) => new Date(time).toISOString().slice(11, 19);

export function LockerRewards({ children }: { children: ReactNode }) {
  const { data, isLoading, error, refetch } = useYlockerRewards();
  const [expanded, setExpanded] = useState("");
  const [mode, setMode] = useState<Mode>("both");
  const [native, setNative] = useState(false);
  const [selected, setSelected] = useState<number>();
  const weeks = (data?.reporting_weeks ?? []).filter(week => week.status === "finalized" && week.history_complete === true)
    .sort((a, b) => b.calendar_week - a.calendar_week).slice(0, 12);
  const active = weeks.find(week => week.calendar_week === selected) ?? weeks[0];
  const cycles = (data?.cycles ?? []).filter(cycle => cycle.history_complete && (mode === "both" || cycle.product === mode));
  const cutoffs = new Map<string, Set<string>>();
  for (const cycle of cycles) {
    const times = cutoffs.get(cycle.product_label) ?? new Set<string>();
    times.add(cutoff(cycle.cycle_start)).add(cutoff(cycle.cycle_end));
    cutoffs.set(cycle.product_label, times);
  }
  const sum = weeks.every(week => value(week, mode) != null) ? weeks.reduce((total, week) => total + value(week, mode)!, 0) : null;
  const label = mode === "both" ? "yLocker" : modes[mode];
  const toggle = (key: string) => setExpanded(expanded === key ? "" : key);
  const range = (week: YlockerReportingWeek) => `${date(week.week_start)} – ${date(week.week_end)}`;

  return <>
    <ProductHeader title="Locker rewards">
      {weeks.length > 0 && <>
        <Stat label={`${weeks.length}-week total`}>{amount(sum)} <small>crvUSD</small></Stat>
        <Stat label="Weekly average">{amount(sum == null ? null : sum / weeks.length)} <small>crvUSD</small></Stat>
      </>}
    </ProductHeader>
    {children}
    {error && !data ? <DataLoadError onRetry={() => refetch()} /> : isLoading ? <p role="status">Loading locker rewards…</p> : <>
      <div className="product-tools locker-tools">
        <h2>Weekly deposits</h2>
        <span>Weeks start Thursday at 00:00 UTC</span>
        <div className="switches" role="group" aria-label="Locker">
          {(Object.keys(modes) as Mode[]).map(key => <button key={key} aria-pressed={mode === key} onClick={() => { setMode(key); setExpanded(""); }}>{modes[key]}</button>)}
        </div>
      </div>
      {data?.freshness.status !== "fresh" && <p role="status">{data?.freshness.status === "delayed" ? "Updates delayed" : "Updates unavailable"}</p>}
      {!active ? <EmptyState title="No fully indexed weeks yet" description="Weekly totals require complete data for both lockers." /> :
        <section className="product-surface split-panel locker-chart">
          <div><PeriodBars periods={[...weeks].reverse().map(week => ({
            id: week.calendar_week, label: date(week.week_start), value: value(week, mode),
            description: `${range(week)} UTC. Total ${amount(value(week, mode))} crvUSD at deposit.`,
          }))} label={`${label} rewards, Thu to Thu UTC`} selected={active.calendar_week}
            onSelect={id => {
              setSelected(id);
              if (!native && expanded !== String(id)) setExpanded("");
            }} /></div>
          <div aria-live="polite">
            <span>{range(active)}</span>
            <div className="plot-value">{amount(value(active, mode))} <small>crvUSD</small></div>
            {mode === "both" && <><div className="plot-caption">yCRV <span className="data-value">{amount(value(active, "ycrv"))}</span></div>
              <div className="plot-caption">yYB <span className="data-value">{amount(value(active, "yyb"))}</span></div></>}
          </div>
        </section>}
      <div className="product-tools locker-tools">
        <h2>History</h2>
        <div className="switches">
          <button aria-pressed={!native} onClick={() => { setNative(false); setExpanded(""); }}>UTC weeks</button>
          <button aria-pressed={native} onClick={() => { setNative(true); setExpanded(""); }}>Locker cycles</button>
        </div>
        <Guide label="Week guide">All values use crvUSD at deposit. UTC weeks combine deposits by timestamp. Locker cycles follow each product’s own cutoff.
          {data?.freshness.indexed_through && ` Indexed through ${formatUtcDateTime(data.freshness.indexed_through)}.`}</Guide>
      </div>
      {native ? <>
        <div className="cutoffs">{[...cutoffs].map(([product, times]) => times.size === 1 && <span key={product}>{product} cutoff · {[...times][0]} UTC</span>)}</div>
        {!cycles.length ? <p>No fully indexed cycles yet.</p> : <table className="product-table locker-table ylocker-cycles-table">
          <thead><tr><th>Locker</th><th>Week</th><th className="numeric">Value at deposit</th><th className="numeric desktop-control">yvcrvUSD-2 shares</th><th className="numeric desktop-control">Deposits</th><th aria-label="Details" /></tr></thead>
          <tbody>{cycles.map(cycle => {
            const key = cycle.product + ":" + cycle.native_week;
            const varying = cutoffs.get(cycle.product_label)?.size !== 1;
            return <Fragment key={key}>
              <tr>
                <td><strong>{cycle.product_label}</strong></td>
                <td><button className="button-reset" aria-expanded={expanded === key} onClick={() => toggle(key)}>Week {cycle.native_week}</button>
                  <small>{date(cycle.cycle_start)} – {date(cycle.cycle_end)}</small>
                  {varying && <small>{cutoff(cycle.cycle_start)} – {cutoff(cycle.cycle_end)} UTC</small>}</td>
                <td className="numeric">{amount(cycle.value_crvusd_at_deposit)} crvUSD</td>
                <td className="numeric desktop-control">{amount(cycle.reward_shares)}</td>
                <td className="numeric desktop-control">{cycle.event_count}</td>
                <td><button className="button-reset expand-toggle" aria-expanded={expanded === key} aria-label={`Deposits for ${cycle.product_label} week ${cycle.native_week}`} onClick={() => toggle(key)} /></td>
              </tr>
              {expanded === key && <Deposits cycles={[cycle]} expected={cycle.event_count} />}
            </Fragment>;
          })}</tbody>
        </table>}
      </> : weeks.length > 0 && <table className="product-table locker-table" aria-label="UTC weeks">
        <thead><tr><th>Week · UTC</th><th className="numeric desktop-control">Deposits</th>
          {mode === "both" && <><th className="numeric desktop-control">yCRV</th><th className="numeric desktop-control">yYB</th></>}
          <th className="numeric">Total · crvUSD</th><th aria-label="Details" /></tr></thead>
        <tbody>{weeks.map(week => {
          const key = String(week.calendar_week);
          const deposits = week.products.filter(product => mode === "both" || mode === product.product).reduce((sum, product) => sum + product.event_count, 0);
          const open = () => { setSelected(week.calendar_week); toggle(key); };
          return <Fragment key={key}>
            <tr className={active === week ? "selected" : ""}>
              <td><button className="button-reset" aria-expanded={expanded === key} onClick={open}><strong>{range(week)}</strong></button></td>
              <td className="numeric desktop-control">{deposits}</td>
              {mode === "both" && <><td className="numeric desktop-control">{amount(value(week, "ycrv"))}</td><td className="numeric desktop-control">{amount(value(week, "yyb"))}</td></>}
              <td className="numeric"><strong>{amount(value(week, mode))}</strong></td>
              <td><button className="button-reset expand-toggle" aria-expanded={expanded === key} aria-label={`Deposits for ${range(week)}`} onClick={open} /></td>
            </tr>
            {expanded === key && <Deposits cycles={cycles} week={week} expected={deposits} />}
          </Fragment>;
        })}</tbody>
      </table>}
    </>}
  </>;
}
